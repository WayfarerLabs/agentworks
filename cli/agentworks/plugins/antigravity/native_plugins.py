"""Reconcile native personal plugins against observed package and account identity."""

from __future__ import annotations

import json
from contextlib import contextmanager, suppress
from dataclasses import asdict, dataclass
from functools import cache
from importlib.resources import files
from typing import TYPE_CHECKING, Annotated
from uuid import uuid4

from pydantic import AfterValidator, Field, ValidationError

from agentworks import output
from agentworks.capabilities.harness_integration.settings import parse_settings
from agentworks.errors import AgentworksError, UserAbort
from agentworks.execution import cancellation
from agentworks.execution.files import Absent, Directory, guest_path
from agentworks.execution.requests import Bytes, CaptureOutput, DiscardOutput, PythonProgram
from agentworks.harness_setup.identity import destination_id
from agentworks.harness_setup.model import NativeClaim
from agentworks.package_sources import DEFAULT_CAPTURE_LIMITS
from agentworks.plugins.antigravity.plugin_requests import PluginRequest, account_request, plugin_name
from agentworks.schema import AgwModel

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence

    from agentworks.capabilities.harness_integration.setup import UserSetupInvocation


_Hash = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
_Name = Annotated[str, AfterValidator(plugin_name)]


class Origin(AgwModel):
    version: Annotated[int, Field(ge=1, le=1)]
    request: PluginRequest
    destination_id: _Hash


class Snapshot(AgwModel):
    name: _Name
    digest: _Hash


class Observation(AgwModel):
    enabled: bool | None
    digest: _Hash | None
    imported: bool
    configured: bool

    @property
    def absent(self) -> bool:
        return self.digest is None and self.enabled is None and not self.imported and not self.configured

    def matches(self, digest: str | None) -> bool:
        return digest is not None and self.digest == digest and self.enabled is not None and self.imported


class Unverified(Exception):
    """A native operation or observation could not establish its postcondition."""


@cache
def _program() -> str:
    sources = [
        files(__package__).joinpath(module + ".py").read_text(encoding="utf-8")
        for module in ("plugin_tree", "plugin_catalog", "plugin_guest")
    ]
    # Each guest module retains its own future annotations on older system Pythons.
    return "\n".join(f"exec({source!r})" for source in sources) + "\nmain()\n"


@dataclass
class Guest:
    call: UserSetupInvocation
    scratch: str

    def run(self, op: str, **params: object) -> object:
        cancellation.checkpoint()
        limits = DEFAULT_CAPTURE_LIMITS
        request = {
            "op": op,
            "home": self.call.home,
            "environment": self.call.request_environment(),
            "scratch": self.scratch,
            "limits": asdict(limits),
            **params,
        }
        try:
            result = self.call.access.run(
                PythonProgram(
                    _program(),
                    login=True,
                    interactive=True,
                    env=self.call.request_environment(),
                    stdin=Bytes(json.dumps(request).encode()),
                    log_streams=False,
                    deadline=limits.seconds + 10,
                ),
                stdout=CaptureOutput(16384),
                stderr=DiscardOutput(),
            )
            # A confirmed staging creation must reach its cleanup scope even
            # when cancellation arrived as the guest acknowledged the directory.
            if op != "start":
                cancellation.checkpoint()
            if result.require_completed(self.call.access.vm_name) == 0:
                (line,) = (line[11:] for line in result.stdout.splitlines() if line.startswith(b"AGW_PLUGIN="))
                return json.loads(line)
        except UserAbort:
            raise
        except (AgentworksError, ValueError):
            pass
        cancellation.checkpoint()
        raise Unverified(
            f"Antigravity plugin {op} could not be verified. Inspect the account's native plugins and retry."
        )

    @contextmanager
    def staging(self) -> Iterator[None]:
        self.run("start")
        try:
            cancellation.checkpoint()
            yield
        except BaseException:
            # Cleanup must not mask a failed checkpoint or cancellation.
            with cancellation.shield(), suppress(Unverified, UserAbort):
                self.run("finish")
            raise
        else:
            try:
                with cancellation.shield():
                    self.run("finish")
            finally:
                cancellation.checkpoint()

    def observe(self, name: str) -> Observation:
        try:
            return Observation.model_validate(self.run("observe", name=name))
        except ValidationError:
            raise Unverified(f"Invalid native inventory for Antigravity plugin {name!r}.") from None

    def capture(self, source: str, slot: int) -> Snapshot:
        try:
            return Snapshot.model_validate(self.run("capture", source=source, slot=slot))
        except (ValidationError, Unverified):
            if source.startswith("https://"):
                check = "Check the guest account's non-interactive Git access and the repository's native manifest."
            elif source.startswith(("/", "./", "../", "~/")):
                check = "Check the guest directory, its native manifest, package limits and file types."
            else:
                check = "Check the public catalog entry, archive checksum, native manifest and package limits."
            raise Unverified(f"Could not capture and validate Antigravity plugin request {slot + 1}. {check}") from None

    def mutate(self, op: str, name: str, digest: str, slot: int | None = None) -> tuple[bool, Observation]:
        try:
            status = self.run(op, name=name, digest=digest, slot=slot)
        except Unverified:
            # An unacknowledged request may have invoked the native command.
            return False, self.observe(name)
        if type(status) is not int:
            raise Unverified(f"Could not confirm the preconditions for {op} of {name!r}. Inspect the plugin and retry.")
        return status == 0, self.observe(name)


@dataclass(frozen=True)
class Desired:
    request: str
    name: str
    digest: str
    slot: int | None


class Plugins:
    def __init__(self, call: UserSetupInvocation, claims: tuple[NativeClaim, ...], generation: str) -> None:
        self.call = call
        self.claims = claims
        self.root = call.home + "/.gemini/config/plugins"
        self.generation = generation
        self.guest = Guest(call, "/tmp/agw-antigravity-" + uuid4().hex)

    def checkpoint(self, old: NativeClaim | None, new: NativeClaim | None = None) -> None:
        updated = tuple(claim for claim in self.claims if claim != old) + ((new,) if new else ())
        self.call.checkpoint(updated)
        self.claims = updated

    def owners(self) -> dict[str, NativeClaim]:
        """Validate persistent claims before they can address native or current-generation state."""
        by_request: dict[str, NativeClaim] = {}
        names: set[str] = set()
        obsolete: list[NativeClaim] = []
        try:
            for claim in self.claims:
                if claim.role != "plugin":
                    continue
                origin = Origin.model_validate(parse_settings((claim.source or "").encode(), format="json"))
                name = plugin_name(claim.identifier)
                if not claim.sha256 or not guest_path(claim.destination).endswith("/.gemini/config/plugins/" + name):
                    raise ValueError()
                if origin.destination_id != self.generation:
                    obsolete.append(claim)
                    continue
                source = account_request(origin.request, self.call.home)
                if claim.destination != self.root + "/" + name or name in names or source in by_request:
                    raise ValueError()
                names.add(name)
                by_request[source] = claim
        except UserAbort:
            raise
        except (AgentworksError, ValueError):
            raise Unverified(
                "Recorded native plugin ownership is unverifiable. Inspect the applied setup record."
            ) from None
        for claim in obsolete:
            self.checkpoint(claim)
            output.info(
                self.call.redactor.sanitize(
                    f"Released prior account ownership for Antigravity plugin {claim.identifier!r}. "
                    "Plugin content in the replacement account was preserved."
                )
            )
        return by_request

    def resolve(self, requests: Sequence[str], owners: dict[str, NativeClaim]) -> dict[str, Desired]:
        desired: dict[str, Desired] = {}
        try:
            sources = dict.fromkeys(account_request(request, self.call.home) for request in requests)
        except ValueError:
            raise Unverified("A guest plugin path could not be resolved safely against this account's home.") from None
        for slot, source in enumerate(sources):
            old = owners.get(source)
            if old is not None and self.directory_exists(old.destination):
                assert old.sha256 is not None
                entry = Desired(source, old.identifier, old.sha256, None)
            else:
                snapshot = self.guest.capture(source, slot)
                entry = Desired(source, snapshot.name, snapshot.digest, slot)
            if entry.name in desired:
                raise Unverified(f"Multiple Antigravity plugin requests resolve to {entry.name!r}; choose one source.")
            desired[entry.name] = entry
        return desired

    def withdraw(self, claim: NativeClaim, observed: Observation) -> None:
        name = claim.identifier
        success = True
        if not observed.absent:
            if not observed.matches(claim.sha256):
                raise Unverified(
                    f"Inspect plugin {name!r}, its import and configuration in Antigravity before retrying cleanup."
                )
            assert claim.sha256 is not None
            success, observed = self.guest.mutate("uninstall", name, claim.sha256)
        if not observed.absent:
            raise Unverified(
                f"Antigravity cleanup of {name!r} is incomplete. Inspect its package, import and plugin settings."
            )
        self.checkpoint(claim)
        if not success:
            raise Unverified(f"Antigravity reported an uninstall failure for {name!r}. Inspect native state and retry.")

    def converge(self, entry: Desired, owner: NativeClaim | None, same_source: bool) -> None:
        name = entry.name
        observed = self.guest.observe(name)
        if owner and not same_source:
            self.withdraw(owner, observed)
            owner = None
            observed = self.guest.observe(name)
        adoption = False
        success = True
        if observed.absent and entry.slot is not None:
            success, observed = self.guest.mutate("install", name, entry.digest, entry.slot)
        elif owner is None:
            adoption = True
        elif not observed.matches(owner.sha256):
            raise Unverified(
                f"Owned Antigravity plugin {name!r} changed. Inspect the installed package before retrying."
            )
        if not observed.matches(entry.digest) or (adoption and not observed.enabled):
            raise Unverified(
                f"Plugin {name!r} does not match the requested package and registration. Inspect it before retrying."
            )
        claim = NativeClaim(
            role="plugin",
            identifier=name,
            destination=self.root + "/" + name,
            sha256=entry.digest,
            source=Origin(version=1, request=entry.request, destination_id=self.generation).model_dump_json(),
        )
        if claim != owner:
            self.checkpoint(owner, claim)
        if adoption:
            output.info(
                self.call.redactor.sanitize(f"Adopted matching Antigravity plugin {name!r} in the selected account.")
            )
        if not success:
            raise Unverified(f"Antigravity reported an install failure for {name!r}. Inspect native state and retry.")
        if not observed.enabled:
            ok, enabled = self.guest.mutate("enable", name, entry.digest)
            if not (ok and enabled.enabled and enabled.matches(entry.digest)):
                raise Unverified(f"Complete native configuration for {name!r} in Antigravity's /plugin UI, then retry.")

    def directory_exists(self, path: str) -> bool:
        try:
            state = self.call.files.stat(path)
        except UserAbort:
            raise
        except AgentworksError:
            cancellation.checkpoint()
            raise Unverified("Could not verify the native plugin directory in this account.") from None
        cancellation.checkpoint()
        if isinstance(state, Absent):
            return False
        if not isinstance(state, Directory):
            raise Unverified("The native plugin destination is not a directory.")
        return True

    def apply(self, requests: Sequence[str]) -> None:
        owners = self.owners()
        if not requests and not owners:
            return
        self.directory_exists(self.root)
        with self.guest.staging():
            desired = self.resolve(requests, owners)
            by_name = {claim.identifier: claim for claim in owners.values()}
            # A moved source may now name a different package. Release its proven
            # absent old placement before recording the new one, so an interrupted
            # checkpoint never leaves two owners for the same request.
            for name, entry in desired.items():
                previous = owners.get(entry.request)
                if previous is not None and previous.identifier != name:
                    if not self.guest.observe(previous.identifier).absent:
                        raise Unverified("The previous plugin placement changed during repair. Inspect it and retry.")
                    self.checkpoint(previous)
                    del by_name[previous.identifier]
            for name, entry in desired.items():
                try:
                    self.converge(entry, by_name.get(name), owners.get(entry.request) == by_name.get(name))
                except Unverified as error:
                    self.call.report_incomplete(str(error))
            for name, claim in by_name.items():
                if name not in desired:
                    try:
                        self.withdraw(claim, self.guest.observe(claim.identifier))
                    except Unverified as error:
                        self.call.report_incomplete(str(error))


def apply_plugins(call: UserSetupInvocation, requests: Sequence[str]) -> tuple[NativeClaim, ...]:
    claims = call.prior.claims if call.prior else ()
    if not requests and not any(claim.role == "plugin" for claim in claims):
        return claims
    try:
        generation = destination_id(call.vm, call.access, location=call.home, username=call.username)
        cancellation.checkpoint()
    except UserAbort:
        raise
    except AgentworksError:
        cancellation.checkpoint()
        call.report_incomplete("Could not verify Antigravity's account generation. Inspect the account and retry.")
        return claims
    plugins = Plugins(call, claims, generation)
    try:
        plugins.apply(requests)
    except Unverified as error:
        call.report_incomplete(str(error))
    return plugins.claims
