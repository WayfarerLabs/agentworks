"""Ordered setup dispatch with synchronous instance-state acknowledgements."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING, Literal, cast

from pydantic import ValidationError

from agentworks import output
from agentworks.artifacts.application import ArtifactApplication, ArtifactDeferral, ArtifactFile, ArtifactPublication
from agentworks.artifacts.git_excludes import reconcile_workspace_excludes
from agentworks.artifacts.model import ArtifactInputs
from agentworks.artifacts.publication import ROOT_FILE_DIRECTORIES, publish_artifacts, validate_application
from agentworks.artifacts.reporting import report_applied, report_deferrals
from agentworks.artifacts.state import read_captures, write_capture
from agentworks.capabilities.harness_integration import ensure_harness_integration_enabled, harness_integration_for
from agentworks.capabilities.harness_integration.setup import (
    SetupInvocation,
    UserSetupInvocation,
    VMSetupInvocation,
    WorkspaceSetupInvocation,
)
from agentworks.errors import ConfigError, ConnectivityError, ExternalError, StateError
from agentworks.harness_setup.identity import destination_id
from agentworks.harness_setup.model import NativeClaim, NativeSetupState, SetupRecord
from agentworks.harness_setup.outcomes import SetupFailure
from agentworks.harness_setup.state import read_native_setup, replace_setup_record, write_native_setup

if TYPE_CHECKING:
    from collections.abc import Callable

    from agentworks.artifacts.application import OwnedArtifactFile
    from agentworks.db import Database
    from agentworks.harness_setup.inputs import SetupInputs
    from agentworks.native_locks import LockRequest, NativeLockSet
    from agentworks.resources.registry import Registry


def setup_request(invocation: SetupInvocation) -> LockRequest:
    """The lock an owner's native setup needs: its account, its workspace, or for the VM facet the vm.

    A user facet's tool homes lie inside the account's home, so the account's
    exclusive covers them; the VM facet's files are VM-wide.
    """
    from agentworks.native_locks import LockRequest, account_entity, vm_entity, workspace_entity

    vm = invocation.vm.name
    if isinstance(invocation, UserSetupInvocation):
        return LockRequest(exclusive=(account_entity(vm, invocation.username),))
    if isinstance(invocation, WorkspaceSetupInvocation):
        return LockRequest(exclusive=(workspace_entity(vm, invocation.workspace_name),))
    return LockRequest(exclusive=(vm_entity(vm),))


class _SetupInfrastructureFailure(Exception):
    """Keep callback infrastructure failures outside the facet recovery boundary."""

    def __init__(self, original: Exception) -> None:
        self.original = original
        super().__init__()


def _artifact_stager(
    invocation: SetupInvocation,
    artifacts: ArtifactInputs,
    facet: Literal["vm", "user", "workspace", "session"],
    integration: str,
    previous: tuple[OwnedArtifactFile, ...],
    checkpoint_files: Callable[[tuple[OwnedArtifactFile, ...]], None],
    *,
    roots: tuple[str, ...],
    retain_origins: frozenset[str],
) -> tuple[Callable[[tuple[ArtifactFile, ...]], ArtifactPublication], dict[str, ArtifactFile]]:
    """Bind one facet's publication authority without exposing override arguments to its integration."""
    staged: dict[str, ArtifactFile] = {}
    ownership = previous

    def stage(files: tuple[ArtifactFile, ...]) -> ArtifactPublication:
        nonlocal ownership
        validate_application(ArtifactApplication(files=files), artifacts, facet, integration=integration)
        for file in files:
            if file.path in staged and staged[file.path] != file:
                raise StateError("integration staged conflicting artifact destinations")
            staged[file.path] = file
        origins = {origin for file in staged.values() for origin in file.origins}
        untouched = tuple(file for file in ownership if not origins.intersection(file.origins))
        selected = tuple(file for file in ownership if origins.intersection(file.origins))

        def checkpoint(owned: tuple[OwnedArtifactFile, ...]) -> None:
            nonlocal ownership
            checkpoint_files((*untouched, *owned))
            ownership = (*untouched, *owned)

        return publish_artifacts(
            invocation.files,
            tuple(staged.values()),
            selected,
            checkpoint,
            roots=roots,
            group=invocation.linux_group if isinstance(invocation, WorkspaceSetupInvocation) else "",
            root=isinstance(invocation, VMSetupInvocation),
            retain_origins=retain_origins,
            reserved=invocation.reserved,
        )

    return stage, staged


def run_setup(
    db: Database,
    registry: Registry,
    inputs: SetupInputs,
    invocation: SetupInvocation,
    *,
    operation: str,
    failures: list[SetupFailure],
    buffered: bool = False,
    held: NativeLockSet,
    log_warning: Callable[[str], None] | None = None,
) -> NativeSetupState:
    """Run desired integration activations, then retire removed activations in prior order.

    ``log_warning`` writes to the operation log, which records each failed
    integration's reason.

    A fresh owner's caller buffers and commits this result with its owner row.
    It must already have refused native residue and own failed-create rollback.
    Existing owners checkpoint confirmed ownership changes before another can run.
    Recoverable integration failures retain that prefix and join the command's
    failure collection; shared infrastructure failures and cancellation abort.

    Setup runs under its owner's lock (:func:`setup_request`), in the
    caller's ``held`` set, which must cover it; it acquires nothing.
    """
    from agentworks.artifacts.routing import RoutingResult, inactive_destination, setup_artifacts

    expected = {"vm": VMSetupInvocation, "user": UserSetupInvocation, "workspace": WorkspaceSetupInvocation}
    if not isinstance(invocation, expected[inputs.facet]):
        raise StateError("native setup invocation does not match its facet")
    facet = cast('Literal["vm", "user", "workspace"]', inputs.facet)
    remediation = (
        f"Inspect workspace '{inputs.name}' before deciding whether to recreate it; no workspace reinit is available."
        if inputs.component == "workspace"
        else f"Run 'agw {'agent' if inputs.component == 'agent' else 'vm'} reinit {inputs.name}'."
    )

    held.require(setup_request(invocation), database_path=db.path)
    # Validate and bind the complete activation map before its first mutation.
    bound = {}
    for name, selected in inputs.activations.items():
        ensure_harness_integration_enabled(registry, name)
        implementation = harness_integration_for(name)
        bound[name] = implementation.for_setup(
            owner_kind=inputs.kind, owner_name=inputs.name, facet=facet, config=selected.config
        )

    for integration in bound.values():
        if any(ref.name not in invocation.secrets for ref in integration.config_secret_refs()):
            raise StateError("native setup received an unresolved config secret")

    state = read_native_setup(db, inputs.kind, inputs.name)
    previous_capture = read_captures(db, inputs.kind, inputs.name).get(inputs.component)
    local_origins = {
        item.origin_identity
        for capture in (previous_capture, inputs.artifact_snapshot)
        if capture is not None
        for item in capture.inputs.items()
    }
    if inputs.artifact_snapshot is not None and not buffered:
        write_capture(db, inputs.kind, inputs.name, inputs.component, inputs.artifact_snapshot, operation=operation)
    prior = {record.integration: record for record in state.records if record.component == inputs.component}
    fallback: tuple[ArtifactDeferral, ...] = ()
    if not inputs.activations and inputs.artifact_snapshot is not None and inputs.artifact_snapshot.inputs:
        fallback = tuple(
            ArtifactDeferral(
                input_id=item.identity,
                destination=inactive_destination(inputs.facet),
                reason="no activated harness integrations",
            )
            for item in inputs.artifact_snapshot.inputs.items()
        )
    if not inputs.activations and not prior:
        _report_fallback(inputs, fallback)
        return state
    location = (
        invocation.home
        if isinstance(invocation, UserSetupInvocation)
        else invocation.root
        if isinstance(invocation, WorkspaceSetupInvocation)
        else None
    )
    destination = destination_id(
        invocation.vm,
        invocation.access,
        location=location,
        username=invocation.username if isinstance(invocation, UserSetupInvocation) else None,
    )
    desired = inputs.activations

    def persist(value: NativeSetupState) -> None:
        if not buffered:
            write_native_setup(db, inputs.kind, inputs.name, value, operation=operation)

    def checkpoint_state(value: NativeSetupState) -> None:
        try:
            persist(value)
        except Exception as error:
            raise _SetupInfrastructureFailure(error) from error

    for name in (*desired, *(name for name in prior if name not in desired)):
        previous = prior.get(name)
        block = desired.get(name)
        if (
            block is None
            and previous is not None
            and not previous.claims
            and not previous.artifact_files
            and not previous.pending_cleanup
            and not previous.incomplete_reasons
        ):
            state = NativeSetupState(
                records=tuple(
                    record
                    for record in state.records
                    if (record.component, record.integration) != (inputs.component, name)
                )
            )
            persist(state)
            continue
        if block is None:
            assert previous is not None
            try:
                ensure_harness_integration_enabled(registry, name)
                integration = harness_integration_for(name).for_setup(
                    owner_kind=inputs.kind, owner_name=inputs.name, facet=facet, config=None
                )
            except (ConfigError, StateError):
                pending = previous.model_copy(update={"complete": False, "pending_cleanup": True})
                state = replace_setup_record(state, pending)
                persist(state)
                output.warn(f"Native cleanup for {name} remains pending; enable its integration and retry setup.")
                continue
            if not integration.implements_setup(facet) and not previous.claims and not previous.artifact_files:
                state = NativeSetupState(
                    records=tuple(
                        record
                        for record in state.records
                        if (record.component, record.integration) != (inputs.component, name)
                    )
                )
                persist(state)
                continue
            declaration = previous.declaration
        else:
            integration = bound[name]
            declaration = inputs.declaration(name, block)

        routing = (
            RoutingResult(ArtifactInputs())
            if block is None
            else setup_artifacts(db, registry, inputs, invocation.vm, name)
        )
        artifacts = routing.inputs

        current = SetupRecord(
            component=inputs.component,
            integration=name,
            destination_id=destination,
            declaration=declaration,
            artifact_inputs=None if previous is None else previous.artifact_inputs,
            deferred=() if previous is None else previous.deferred,
            claims=() if previous is None else previous.claims,
            artifact_files=()
            if previous is None or previous.destination_id != destination
            else previous.artifact_files,
        )
        state = replace_setup_record(state, current)
        persist(state)

        def checkpoint(claims: tuple[NativeClaim, ...]) -> None:
            nonlocal current, state
            # Plugin output crosses the registered capability boundary.
            try:
                current = SetupRecord.model_validate({**current.model_dump(), "claims": claims})
            except ValidationError:
                raise StateError("integration returned malformed native claim metadata") from None
            state = replace_setup_record(state, current)
            checkpoint_state(state)

        def checkpoint_files(files: tuple[OwnedArtifactFile, ...]) -> None:
            nonlocal current, state
            current = current.model_copy(update={"artifact_files": files})
            state = replace_setup_record(state, current)
            checkpoint_state(state)

        def report_incomplete(reason: str, *, integration_name: str = name) -> None:
            nonlocal current, state
            if not isinstance(reason, str) or not reason.strip():
                raise StateError("integration returned an invalid incomplete-setup reason")
            try:
                reason = invocation.redactor.sanitize(reason) or "Integration reported incomplete setup."
            except Exception as error:
                raise _SetupInfrastructureFailure(error) from error
            if reason not in current.incomplete_reasons:
                current = current.model_copy(update={"incomplete_reasons": (*current.incomplete_reasons, reason)})
                state = replace_setup_record(state, current)
                checkpoint_state(state)
            try:
                output.warn(
                    f"Native setup for {inputs.component}/{inputs.name} via {integration_name}: "
                    f"{reason.rstrip('.')}. "
                    f"Resolve the reported conflict before retrying. {remediation}"
                )
            except Exception as error:
                raise _SetupInfrastructureFailure(error) from error

        scoped_secrets = {ref.name: invocation.secrets[ref.name] for ref in integration.config_secret_refs()}
        retained_origins = (
            frozenset(
                origin for file in current.artifact_files for origin in file.origins if origin not in local_origins
            )
            | frozenset(
                claim.source
                for claim in current.claims
                if claim.source is not None and claim.source not in local_origins
            )
            if routing.retain_previous
            else frozenset()
        )
        roots = ROOT_FILE_DIRECTORIES if location is None else (location,)
        stage_artifacts, staged = _artifact_stager(
            invocation,
            artifacts,
            inputs.facet,
            name,
            current.artifact_files,
            checkpoint_files,
            roots=roots,
            retain_origins=retained_origins,
        )
        call = replace(
            invocation,
            prior=None if previous is None else previous.model_copy(update={"artifact_files": current.artifact_files}),
            checkpoint=checkpoint,
            report_incomplete=report_incomplete,
            secrets=scoped_secrets,
            artifacts=artifacts,
            retain_artifact_origins=retained_origins,
            stage_artifacts=stage_artifacts,
        )
        try:
            if isinstance(call, VMSetupInvocation):
                application = integration.vm_init(call)
            elif isinstance(call, UserSetupInvocation):
                application = integration.user_init(call)
            elif isinstance(call, WorkspaceSetupInvocation):
                application = integration.workspace_init(call)
            application = validate_application(
                application, artifacts, inputs.facet, integration=name, previous=current.artifact_files
            )
            for file in application.files:
                if file.path in staged and staged[file.path] != file:
                    raise StateError("integration returned a conflicting staged artifact destination")
                staged[file.path] = file
            application = replace(application, files=tuple(staged.values()))
            publication = publish_artifacts(
                call.files,
                application.files,
                current.artifact_files,
                checkpoint_files,
                roots=roots,
                group=call.linux_group if isinstance(call, WorkspaceSetupInvocation) else "",
                root=isinstance(call, VMSetupInvocation),
                retain_origins=retained_origins | application.retain_file_origins,
                reserved=call.reserved,
            )
            if isinstance(call, WorkspaceSetupInvocation):
                reconcile_workspace_excludes(
                    call.access,
                    call.root,
                    name,
                    publication.files,
                    current.claims,
                    checkpoint,
                    group=call.linux_group,
                    report_incomplete=report_incomplete,
                    redactor=call.redactor,
                    shared_paths=application.shared_paths,
                    reserved=call.reserved,
                )
        except _SetupInfrastructureFailure as error:
            raise error.original from None
        except (ConfigError, StateError, ExternalError, ConnectivityError) as error:
            reason = invocation.redactor.sanitize(str(error)).strip() or type(error).__name__
            hint = invocation.redactor.sanitize(f"{error.hint} {remediation}" if error.hint else remediation)
            current = current.model_copy(
                update={
                    "complete": False,
                    "pending_cleanup": block is None,
                    "incomplete_reasons": (*current.incomplete_reasons, reason),
                }
            )
            state = replace_setup_record(state, current)
            persist(state)
            failures.append(SetupFailure(inputs.kind, inputs.name, facet, name, reason, hint))
            if log_warning is not None:
                log_warning(f"Setup failed for {inputs.kind}/{inputs.name} facet={facet} integration={name}: {reason}")
            continue
        owned = publication.files
        artifact_inputs = tuple(item.identity for item in artifacts.items())
        current_ids = set(artifact_inputs)
        deferred_by_id: dict[str, ArtifactDeferral] = {}
        if routing.retain_previous and previous is not None:
            retained_ids = routing.unresolved_routes or frozenset(item.input_id for item in previous.deferred)
            deferred_by_id.update(
                (item.input_id, item)
                for item in previous.deferred
                if item.input_id in retained_ids and item.input_id not in current_ids
            )
        # These IDs belong to recorded upstream routes, not to readable
        # integration inputs. Core forwards their metadata only after the
        # integration's known-input application has been validated.
        if routing.unresolved_routes:
            unresolved_reason = invocation.redactor.sanitize(
                " ".join(routing.unavailable_reasons)
                or "The recorded upstream input has no readable captured content; repair its owning setup.",
            )
            deferred_by_id.update(
                (
                    identity,
                    ArtifactDeferral(
                        input_id=identity,
                        destination=inactive_destination(inputs.facet),
                        reason=unresolved_reason,
                    ),
                )
                for identity in sorted(routing.unresolved_routes)
            )
        deferred_by_id.update((item.input_id, item) for item in application.deferred)
        deferred = tuple(deferred_by_id.values())
        artifact_inputs = tuple(dict.fromkeys((*artifact_inputs, *deferred_by_id)))
        current = current.model_copy(
            update={
                "artifact_files": owned,
                # Acknowledge the known inputs actually supplied to this
                # invocation. Unknown incoming routing is inspected lazily;
                # it is not a permanent failure of this owner's local setup.
                "artifact_inputs": artifact_inputs,
                "deferred": deferred,
                "skipped": publication.skipped,
            }
        )
        if block is None:
            if current.claims or current.artifact_files or current.incomplete_reasons:
                current = current.model_copy(update={"pending_cleanup": True})
                state = replace_setup_record(state, current)
                output.warn(f"Native cleanup for {name} remains pending; read diagnostics before retrying setup.")
            else:
                state = NativeSetupState(
                    records=tuple(
                        record
                        for record in state.records
                        if (record.component, record.integration) != (inputs.component, name)
                    )
                )
        else:
            settled_paths = {file.path for file in application.files} | {item.path for item in publication.skipped}
            pending_files = any(item.path not in settled_paths for item in owned)
            current = current.model_copy(
                update={
                    "complete": not pending_files and not current.incomplete_reasons and not publication.skipped,
                    "pending_cleanup": pending_files,
                }
            )
            state = replace_setup_record(state, current)
        persist(state)
        if block is not None and not pending_files:
            report_applied(
                artifacts,
                integration=name,
                owner=f"{inputs.component}/{inputs.name}",
                deferred=application.deferred,
                skipped=publication.skipped,
            )
            report_deferrals(
                artifacts,
                integration=name,
                owner=f"{inputs.component}/{inputs.name}",
                deferred=application.deferred,
            )
    if fallback and not any(record.pending_cleanup for record in state.records if record.component == inputs.component):
        _report_fallback(inputs, fallback)
    return state


def _report_fallback(inputs: SetupInputs, deferred: tuple[ArtifactDeferral, ...]) -> None:
    if deferred and inputs.artifact_snapshot is not None:
        report_deferrals(
            ArtifactInputs(local=inputs.artifact_snapshot.inputs),
            integration="core fallback",
            owner=f"{inputs.component}/{inputs.name}",
            deferred=deferred,
        )
