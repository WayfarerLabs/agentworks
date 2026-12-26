"""Session preparation, private publication, and lifecycle-owned cleanup."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from typing import TYPE_CHECKING
from uuid import uuid4

from agentworks import output
from agentworks.artifacts.application import (
    ArtifactApplication,
    ArtifactDeferral,
    OwnedArtifactFile,
    SessionArtifactContext,
)
from agentworks.artifacts.publication import publish_artifacts, validate_application
from agentworks.artifacts.reporting import report_applied, report_deferrals
from agentworks.artifacts.session_paths import session_publication_roots
from agentworks.artifacts.state import CapturedArtifacts, write_capture
from agentworks.errors import StateError
from agentworks.execution.files import guest_path
from agentworks.execution.requests import Script, Shell
from agentworks.harness_setup.inputs import SetupInputs
from agentworks.harness_setup.model import NativeSetupState, SetupRecord
from agentworks.harness_setup.state import read_native_setup, replace_setup_record, write_native_setup
from agentworks.linux_users import managed_home
from agentworks.owner_setup.outcomes import Redactor, sanitize_setup_diagnostic
from agentworks.schema import CapabilityConfig
from agentworks.vms.home_layout import AGENTWORKS_ARTIFACTS

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping, Sequence

    from agentworks.db import Database, SessionRow, VMRow, WorkspaceRow
    from agentworks.execution.access import VMAccess
    from agentworks.resources.registry import Registry
    from agentworks.secrets.orchestration import SecretTarget
    from agentworks.sessions.templates import ResolvedSessionTemplate


@dataclass(frozen=True)
class PreparedSessionArtifacts:
    context: SessionArtifactContext
    capture: CapturedArtifacts
    setup_inputs: SetupInputs
    unresolved_routes: frozenset[str] = frozenset()
    unavailable_reasons: tuple[str, ...] = ()


HOME_PROBE = Script('printf "%s" "$HOME"', Shell.SH)
"""What reads the actual session user's home: ``HOME`` is the passwd entry's in every request."""


def _session_artifact_home(access: VMAccess) -> str:
    """The actual session user's home, which publication and cleanup work beneath."""
    result = access.run(HOME_PROBE)
    if result.require_completed(access.vm_name) != 0:
        raise StateError("could not determine the session artifact home")
    return guest_path(result.stdout.decode("utf-8", "replace"))


def prepare_session_artifacts(
    db: Database,
    registry: Registry,
    *,
    name: str,
    template: ResolvedSessionTemplate,
    vm: VMRow,
    workspace: WorkspaceRow,
    agent_name: str | None,
    access: VMAccess,
    environment: dict[str, str],
    secret_target: SecretTarget,
    linux_user: str,
    declared: CapturedArtifacts,
    emitted_hints: Sequence[tuple[str, Mapping[str, str]]],
    session_uuid: str | None = None,
    redactions: Iterable[str] = (),
) -> PreparedSessionArtifacts:
    """Compose the launch's artifact inputs and report ancestor state before runtime teardown.

    ``declared`` is the capture of the session's own artifacts, taken before
    its features ran, so a source that cannot be read refuses the launch
    before any feature acts. ``emitted_hints`` is what those features
    emitted, each feature with its hints. They join that capture before
    ancestor routes do, so routing, the session context, staging and the
    stored capture all hold them.
    """
    from agentworks.artifacts.routing import session_artifacts
    from agentworks.feature_setup.hints import capture_with_emitted_hints
    from agentworks.harness_setup.readiness import _applicable_evidence

    capture = capture_with_emitted_hints(declared, emitted_hints)
    routed = session_artifacts(db, registry, vm, workspace, agent_name, template.harness_integration, capture.inputs)
    for facet in routed.active_facets:
        if facet == "session":
            continue
        evidence = _applicable_evidence(
            db,
            registry,
            template.harness_integration,
            facet,
            vm=vm,
            workspace=workspace,
            agent_name=agent_name,
            access=access,
        )
        if not evidence.current:
            output.warn(
                f"Artifact placement via {template.harness_integration} at "
                f"{evidence.owner_kind}/{evidence.owner_name} is {evidence.status}. "
                f"{evidence.remediation} Continuing with existing placement."
            )
    # The actual launch user's home is an identity, never a workspace-derived path.
    home = managed_home(linux_user)
    prior = read_native_setup(db, "session", name)
    if routed.inputs or any(item.artifact_files for item in prior.records):
        home = _session_artifact_home(access)
    identity = session_uuid or str(uuid4())
    run_id = str(uuid4())
    context = SessionArtifactContext(
        inputs=routed.inputs,
        home=home,
        directory=f"{home}/{AGENTWORKS_ARTIFACTS}/session/{identity}/{run_id}",
        session_uuid=identity,
        run_id=run_id,
        ancestor_files=routed.ancestor_files,
        environment=dict(environment),
        redactor=Redactor(redactions),
    )
    setup_inputs = SetupInputs(
        "session",
        name,
        "session",
        {template.harness_integration: CapabilityConfig.model_validate(template.harness_integration_config)},
        secret_target,
        template.artifacts,
        capture,
    )
    return PreparedSessionArtifacts(
        context,
        capture,
        setup_inputs,
        routed.unresolved_routes,
        tuple(sanitize_setup_diagnostic(reason) for reason in routed.unavailable_reasons),
    )


def validate_session_application(
    application: object, context: SessionArtifactContext, *, integration: str
) -> ArtifactApplication:
    result = validate_application(application, context.inputs, "session", integration=integration)
    if result.artifacts_dir is not None and result.artifacts_dir != context.directory:
        raise StateError("session artifact directory must identify its private run directory")
    ancestors = {item.path.casefold() for item in context.ancestor_files}
    if any(item.path.casefold() in ancestors for item in result.files):
        raise StateError("session artifacts conflict with an ancestor artifact destination")
    session_publication_roots(
        result.files,
        home=context.home,
        session_uuid=context.session_uuid,
        directory=context.directory,
        run_id=context.run_id,
    )
    report_deferrals(
        context.inputs, integration=integration, owner="session facet", deferred=result.deferred, terminal=True
    )
    return result


def stage_session_artifacts(
    db: Database,
    name: str,
    integration: str,
    access: VMAccess,
    prepared: PreparedSessionArtifacts,
    application: ArtifactApplication,
) -> None:
    """Publish the prospective run while retaining files the old runtime can use."""
    context = prepared.context
    state = read_native_setup(db, "session", name)
    session_publication_roots(
        (file for record in state.records for file in record.artifact_files),
        home=context.home,
        session_uuid=context.session_uuid,
        directory=f"{context.home}/{AGENTWORKS_ARTIFACTS}/session/{context.session_uuid}",
    )
    if not context.inputs and not application.files and not state.records and not prepared.unavailable_reasons:
        return
    previous = next((item for item in state.records if item.integration == integration), None)
    retained = () if previous is None else previous.artifact_files
    current = SetupRecord(
        component="session",
        integration=integration,
        destination_id=hashlib.sha256(context.directory.encode()).hexdigest(),
        declaration=prepared.setup_inputs.declaration(integration, prepared.setup_inputs.activations[integration]),
        artifact_inputs=tuple(item.identity for item in context.inputs.items())
        + tuple(sorted(prepared.unresolved_routes)),
        artifact_files=retained,
        deferred=(
            *application.deferred,
            *(
                ArtifactDeferral(
                    input_id=identity,
                    destination="session",
                    reason=(
                        "The recorded upstream route has no readable captured content; this input was not delivered."
                    ),
                )
                for identity in sorted(prepared.unresolved_routes)
            ),
        ),
        incomplete_reasons=prepared.unavailable_reasons,
    )

    def checkpoint(files: tuple[OwnedArtifactFile, ...]) -> None:
        nonlocal state, current
        owned = {file.path: file for file in retained}
        owned.update((file.path, file) for file in files)
        current = current.model_copy(update={"artifact_files": tuple(owned.values())})
        state = replace_setup_record(state, current)
        write_native_setup(db, "session", name, state, operation="session-prepare")

    checkpoint(())
    roots = session_publication_roots(
        application.files,
        home=context.home,
        session_uuid=context.session_uuid,
        directory=context.directory,
        run_id=context.run_id,
    )
    published = publish_artifacts(access.files(), application.files, (), checkpoint, roots=roots)
    if published.skipped:
        current = current.model_copy(update={"skipped": published.skipped})
        state = replace_setup_record(state, current)
        write_native_setup(db, "session", name, state, operation="session-prepare")
        whole_files = {file.path for file in application.files if not file.generated_section}
        conflict = next((item for item in published.skipped if item.path in whole_files), None)
        if conflict is not None:
            raise StateError(
                f"Session artifact publication could not apply '{conflict.path}': {conflict.reason}",
                hint="Existing content was retained; inspect the destination before retrying.",
            )
    report_applied(
        context.inputs,
        integration=integration,
        owner=f"session '{name}'",
        deferred=application.deferred,
        skipped=published.skipped,
    )


def commit_session_artifacts(
    db: Database,
    name: str,
    integration: str,
    access: VMAccess,
    prepared: PreparedSessionArtifacts,
    application: ArtifactApplication,
) -> None:
    """After old runtime teardown, retire obsolete runs and record the new inputs."""
    context = prepared.context
    state = read_native_setup(db, "session", name)
    roots = session_publication_roots(
        (file for record in state.records for file in record.artifact_files),
        home=context.home,
        session_uuid=context.session_uuid,
        directory=f"{context.home}/{AGENTWORKS_ARTIFACTS}/session/{context.session_uuid}",
    )
    desired = {file.path for file in application.files}
    for record in tuple(state.records):
        keep = tuple(
            item for item in record.artifact_files if item.path in desired and record.integration == integration
        )
        obsolete = tuple(item for item in record.artifact_files if item not in keep)

        def checkpoint(
            files: tuple[OwnedArtifactFile, ...],
            record: SetupRecord = record,
            keep: tuple[OwnedArtifactFile, ...] = keep,
        ) -> None:
            nonlocal state
            updated = record.model_copy(update={"artifact_files": (*keep, *files)})
            state = replace_setup_record(state, updated)
            write_native_setup(db, "session", name, state, operation="session-start")

        remaining = publish_artifacts(
            access.files(),
            (),
            obsolete,
            checkpoint,
            roots=roots,
        )
        updated = record.model_copy(
            update={
                "artifact_files": (*keep, *remaining.files),
                "complete": record.integration == integration and not prepared.unavailable_reasons,
                "pending_cleanup": record.integration != integration and bool(remaining.files),
            }
        )
        state = replace_setup_record(state, updated)
    state = NativeSetupState(
        records=tuple(item for item in state.records if item.integration == integration or item.artifact_files)
    )
    if state.records:
        write_native_setup(db, "session", name, state, operation="session-start")
    if prepared.setup_inputs.artifacts or state.records:
        write_capture(db, "session", name, "session", prepared.capture, operation="session-start")
    db.set_session_run_id(name, context.run_id)


def cleanup_session_artifacts(db: Database, session: SessionRow, access: VMAccess) -> None:
    """Remove known private files before dropping their ownership evidence."""
    state = read_native_setup(db, "session", session.name)
    if not any(item.artifact_files for item in state.records):
        return
    home = _session_artifact_home(access)
    roots = session_publication_roots(
        (file for record in state.records for file in record.artifact_files),
        home=home,
        session_uuid=session.session_uuid,
        directory=f"{home}/{AGENTWORKS_ARTIFACTS}/session/{session.session_uuid}",
    )
    for record in tuple(state.records):

        def checkpoint(files: tuple[OwnedArtifactFile, ...], record: SetupRecord = record) -> None:
            nonlocal state
            state = replace_setup_record(state, record.model_copy(update={"artifact_files": files}))
            write_native_setup(db, "session", session.name, state, operation="session-delete")

        remaining = publish_artifacts(
            access.files(),
            (),
            record.artifact_files,
            checkpoint,
            roots=roots,
        )
        if remaining.files:
            raise StateError("modified session artifacts remain; inspect them before deleting their ownership record")
