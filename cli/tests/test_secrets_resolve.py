"""Core source-first resolution and provider-aware preview behavior."""

from __future__ import annotations

import base64
import concurrent.futures
from collections.abc import Iterator, Mapping
from contextlib import AbstractContextManager
from pathlib import Path
from typing import ClassVar, Literal, cast

import pytest
from pydantic import BaseModel

from agentworks.capabilities.secret_backend import (
    BackendBlocked,
    BackendFailed,
    BackendMissing,
    BackendPreview,
    BackendResolution,
    BackendResolved,
    BlockReason,
    FailureReason,
    IndeterminateReason,
    InteractionBroker,
    LookupDescription,
    LookupDisposition,
    OperatorImpact,
    PreviewAvailable,
    PreviewFailed,
    PreviewIndeterminate,
    PreviewIntent,
    ResolutionIntent,
    SecretClientIntent,
    SecretLookupRequest,
    SecretSourceClient,
    TtyInteractionAccess,
)
from agentworks.capabilities.secret_backend.base import SecretBackend
from agentworks.errors import StateError, UserAbort
from agentworks.resources.graph import Readiness
from agentworks.schema import AgwModel, AgwRootModel, CapabilityBlock
from agentworks.secrets import SecretDecl, SecretSourceDecl
from agentworks.secrets.outcomes import ResolutionStatus
from agentworks.secrets.preview import PreviewStatus, preview_batch
from agentworks.secrets.resolve import ActiveSource, ResolutionBatch, _SourceContextDriver, resolve_batch


class _Config(AgwModel):
    name: Literal["fixture"]


class _Mapping(AgwRootModel[str]):
    pass


class _Client:
    preview_results: ClassVar[dict[str, BackendPreview]] = {}
    resolution_results: ClassVar[dict[str, BackendResolution]] = {}
    calls: ClassVar[list[tuple[str, ...]]] = []

    def __init__(self, interaction_broker: InteractionBroker | None = None) -> None:
        self.interaction_broker = interaction_broker

    def preview(self, requests: tuple[SecretLookupRequest, ...]) -> Mapping[str, BackendPreview]:
        self.calls.append(tuple(request.name for request in requests))
        return {request.name: self.preview_results[request.name] for request in requests}

    def resolve(self, requests: tuple[SecretLookupRequest, ...]) -> Mapping[str, BackendResolution]:
        self.calls.append(tuple(request.name for request in requests))
        return {request.name: self.resolution_results[request.name] for request in requests}


class _BackendContext(AbstractContextManager[SecretSourceClient]):
    def __init__(
        self,
        client: _Client,
        broker: InteractionBroker | None,
        phase: Literal["enter", "cleanup"] | None,
    ) -> None:
        self._client = client
        self._broker = broker
        self._phase = phase

    def _request(self) -> None:
        assert self._broker is not None
        self._broker.request_secret("a")

    def __enter__(self) -> SecretSourceClient:
        if self._phase == "enter":
            self._request()
        return self._client

    def __exit__(self, *_args: object) -> None:
        if self._phase == "cleanup":
            self._request()


class _Backend(SecretBackend):
    name = "fixture"
    description = "fixture"
    contract_version = 3
    config_model: ClassVar[type[AgwModel]] = _Config
    mapping_model = _Mapping
    supports_tty_interaction = False
    client_type: ClassVar[type[_Client]] = _Client
    factory_calls: ClassVar[list[tuple[SecretClientIntent, TtyInteractionAccess, InteractionBroker | None]]] = []
    factory_error: ClassVar[Exception | None] = None
    broker_lifecycle_phase: ClassVar[Literal["factory", "enter", "cleanup"] | None] = None

    @classmethod
    def backend_readiness(cls) -> Readiness:
        return Readiness.ready()

    @classmethod
    def describe_lookup(cls, secret_name: str, mapping: BaseModel | None) -> LookupDescription:
        return LookupDescription(LookupDisposition.CANDIDATE, f"id:{secret_name}")

    @classmethod
    def create_client(
        cls,
        *,
        config: AgwModel,
        intent: SecretClientIntent,
        tty_access: TtyInteractionAccess,
        interaction_broker: InteractionBroker | None,
    ) -> AbstractContextManager[SecretSourceClient]:
        cls.factory_calls.append((intent, tty_access, interaction_broker))
        if cls.broker_lifecycle_phase == "factory":
            assert interaction_broker is not None
            interaction_broker.request_secret("a")
        if cls.factory_error is not None:
            raise cls.factory_error
        context_phase = cls.broker_lifecycle_phase if cls.broker_lifecycle_phase in {"enter", "cleanup"} else None
        return _BackendContext(cls.client_type(interaction_broker), interaction_broker, context_phase)


def _source(
    name: str,
    *,
    client_type: type[_Client],
    ready: bool = True,
    supports_tty: bool = False,
    factory_error: Exception | None = None,
    broker_lifecycle_phase: Literal["factory", "enter", "cleanup"] | None = None,
) -> ActiveSource:
    backend = cast(
        "type[_Backend]",
        type(
            f"{name.title()}Backend",
            (_Backend,),
            {
                "name": name,
                "client_type": client_type,
                "supports_tty_interaction": supports_tty,
                "factory_calls": [],
                "factory_error": factory_error,
                "broker_lifecycle_phase": broker_lifecycle_phase,
            },
        ),
    )
    config_model = cast(
        "type[AgwModel]",
        type(
            f"{name.title()}Config",
            (AgwModel,),
            {"__annotations__": {"name": Literal[name]}},  # type: ignore[valid-type]
        ),
    )
    backend.config_model = config_model
    readiness = Readiness.ready() if ready else Readiness.blocked("not ready")
    return ActiveSource(
        source=SecretSourceDecl(name=name, backend=CapabilityBlock.of(name)),
        backend_class=backend,
        config=config_model.model_validate({"name": name}),
        readiness=readiness,
    )


def _decl(name: str) -> SecretDecl:
    return SecretDecl(name=name, description=name)


def test_actual_resolution_is_one_source_first_pass_with_missing_fallthrough() -> None:
    class First(_Client):
        resolution_results = {"a": BackendMissing(), "b": BackendResolved("first-b")}
        calls = []

    class Second(_Client):
        resolution_results = {"a": BackendResolved("second-a")}
        calls = []

    batch = resolve_batch(
        [_decl("a"), _decl("b")],
        [_source("first", client_type=First), _source("second", client_type=Second)],
        tty_access=TtyInteractionAccess.DISABLED,
        interaction_broker=None,
    )
    assert batch.complete_or_raise() == {"a": "second-a", "b": "first-b"}
    assert First.calls == [("a", "b")]
    assert Second.calls == [("a",)]


def test_registered_conformance_and_resolution_share_the_exact_backend_name_boundary() -> None:
    from agentworks.capabilities.conformance import conformance_error
    from agentworks.capabilities.descriptor import descriptor_for

    class Client(_Client):
        resolution_results = {"a": BackendResolved("value")}

    source = _source("conforming", client_type=Client)
    assert conformance_error(descriptor_for("secret-backend"), source.backend_class) is None
    batch = resolve_batch(
        [_decl("a")],
        [source],
        tty_access=TtyInteractionAccess.DISABLED,
        interaction_broker=None,
    )
    assert batch.complete_or_raise() == {"a": "value"}


def test_blocked_source_falls_through_and_is_retained_on_exhaustion() -> None:
    class Blocked(_Client):
        resolution_results = {"a": BackendBlocked(BlockReason.TTY_UNAVAILABLE)}
        calls = []

    class Missing(_Client):
        resolution_results = {"a": BackendMissing()}
        calls = []

    outcome = resolve_batch(
        [_decl("a")],
        [
            _source("promptish", client_type=Blocked, supports_tty=True),
            _source("missing", client_type=Missing),
        ],
        tty_access=TtyInteractionAccess.UNAVAILABLE,
        interaction_broker=None,
    ).outcomes[0]
    assert outcome.status is ResolutionStatus.BLOCKED
    assert outcome.reason is BlockReason.TTY_UNAVAILABLE


@pytest.mark.parametrize(
    ("definitive", "status"),
    [
        (PreviewAvailable(), PreviewStatus.AVAILABLE),
        (PreviewFailed(FailureReason.LOOKUP_REJECTED), PreviewStatus.FAILED),
    ],
    ids=("available", "failed"),
)
def test_preview_uses_later_definitive_result_and_retains_attempt_evidence(
    definitive: BackendPreview,
    status: PreviewStatus,
) -> None:
    class First(_Client):
        preview_results = {"a": PreviewIndeterminate(IndeterminateReason.OPERATOR_IMPACT_LIMITED)}
        calls = []

    class Second(_Client):
        preview_results = {"a": definitive}
        calls = []

    preview = preview_batch(
        [_decl("a")],
        [_source("first", client_type=First), _source("second", client_type=Second)],
        impact=OperatorImpact.NONE,
        tty_access=TtyInteractionAccess.UNAVAILABLE,
        interaction_broker=None,
    )["a"]
    assert preview.status is status
    assert [attempt.source for attempt in preview.attempts] == ["first", "second"]


@pytest.mark.parametrize("reason", list(IndeterminateReason))
def test_allow_preview_rejects_every_indeterminate_reason_as_backend_protocol_failure(
    reason: IndeterminateReason,
) -> None:
    class Client(_Client):
        preview_results = {"a": PreviewIndeterminate(reason)}

    preview = preview_batch(
        [_decl("a")],
        [_source("fixture", client_type=Client, supports_tty=True)],
        impact=OperatorImpact.ALLOW,
        tty_access=TtyInteractionAccess.AVAILABLE,
        interaction_broker=_Broker(),
    )["a"]
    assert preview.status is PreviewStatus.FAILED
    assert preview.reason == FailureReason.BACKEND_PROTOCOL.value


def test_exact_result_map_is_validated_before_any_value_is_copied() -> None:
    class Incomplete(_Client):
        def resolve(self, requests: tuple[SecretLookupRequest, ...]) -> Mapping[str, BackendResolution]:
            return {"a": BackendResolved("must-not-escape")}

    batch = resolve_batch(
        [_decl("a"), _decl("b")],
        [_source("fixture", client_type=Incomplete)],
        tty_access=TtyInteractionAccess.DISABLED,
        interaction_broker=None,
    )
    assert [outcome.status for outcome in batch.outcomes] == [ResolutionStatus.FAILED, ResolutionStatus.FAILED]
    assert "must-not-escape" not in repr(batch)


def test_false_mapping_is_excluded_before_backend_call() -> None:
    class Client(_Client):
        resolution_results = {"a": BackendResolved("unused")}
        calls = []

    decl = SecretDecl(name="a", description="a", backend_mappings={"fixture": False})
    outcome = resolve_batch(
        [decl],
        [_source("fixture", client_type=Client)],
        tty_access=TtyInteractionAccess.AVAILABLE,
        interaction_broker=None,
    ).outcomes[0]
    assert outcome.reason is BlockReason.NO_ATTEMPTABLE_SOURCE
    assert Client.calls == []


class _Broker:
    def __init__(self, value: str = "broker-value") -> None:
        self.calls: list[str] = []
        self.value = value

    def request_secret(self, name: str, /) -> str:
        self.calls.append(name)
        return self.value


@pytest.mark.parametrize(
    ("supports_tty", "access"),
    [(supports_tty, access) for supports_tty in (False, True) for access in TtyInteractionAccess],
)
def test_operator_input_required_is_accepted_only_with_available_tty_capability(
    supports_tty: bool,
    access: TtyInteractionAccess,
) -> None:
    class Client(_Client):
        preview_results = {"a": PreviewIndeterminate(IndeterminateReason.OPERATOR_INPUT_REQUIRED)}

    preview = preview_batch(
        [_decl("a")],
        [_source("fixture", client_type=Client, supports_tty=supports_tty)],
        impact=OperatorImpact.NONE,
        tty_access=access,
        interaction_broker=None,
    )["a"]
    accepted = supports_tty and access is TtyInteractionAccess.AVAILABLE
    assert preview.status is (PreviewStatus.INDETERMINATE if accepted else PreviewStatus.FAILED)
    assert preview.reason == (
        IndeterminateReason.OPERATOR_INPUT_REQUIRED.value if accepted else FailureReason.BACKEND_PROTOCOL.value
    )


@pytest.mark.parametrize(
    ("intent", "supports_tty", "access", "broker_expected"),
    [
        (PreviewIntent(OperatorImpact.NONE), True, TtyInteractionAccess.AVAILABLE, False),
        (PreviewIntent(OperatorImpact.ALLOW), True, TtyInteractionAccess.AVAILABLE, True),
        (ResolutionIntent(), True, TtyInteractionAccess.AVAILABLE, True),
        (ResolutionIntent(), True, TtyInteractionAccess.DISABLED, False),
        (ResolutionIntent(), False, TtyInteractionAccess.AVAILABLE, False),
    ],
    ids=("preview-none", "preview-allow", "resolution-available", "resolution-disabled", "non-tty"),
)
def test_factory_receives_exact_intent_access_and_least_authority_broker(
    intent: PreviewIntent | ResolutionIntent,
    supports_tty: bool,
    access: TtyInteractionAccess,
    broker_expected: bool,
) -> None:
    class Client(_Client):
        preview_results = {"a": PreviewAvailable()}
        resolution_results = {"a": BackendResolved("value")}

        def _request_if_authorized(self) -> None:
            if self.interaction_broker is not None:
                self.interaction_broker.request_secret("a")

        def preview(self, requests: tuple[SecretLookupRequest, ...]) -> Mapping[str, BackendPreview]:
            self._request_if_authorized()
            return super().preview(requests)

        def resolve(self, requests: tuple[SecretLookupRequest, ...]) -> Mapping[str, BackendResolution]:
            self._request_if_authorized()
            return super().resolve(requests)

    source = _source("authority", client_type=Client, supports_tty=supports_tty)
    broker = _Broker("sentinel-provider-value")
    if isinstance(intent, PreviewIntent):
        preview_batch(
            [_decl("a")],
            [source],
            impact=intent.impact,
            tty_access=access,
            interaction_broker=broker,
        )
    else:
        resolve_batch(
            [_decl("a")],
            [source],
            tty_access=access,
            interaction_broker=broker,
        )
    [(received_intent, received_access, received_broker)] = cast("type[_Backend]", source.backend_class).factory_calls
    assert received_intent == intent
    assert type(received_intent) is type(intent)
    assert received_access is access
    assert (received_broker is not None) is broker_expected
    assert broker.calls == (["a"] if broker_expected else [])
    if received_broker is not None:
        with pytest.raises(StateError) as error:
            received_broker.request_secret("a")
        assert broker.calls == ["a"]
        assert "sentinel-provider-value" not in str(error.value)


@pytest.mark.parametrize("preview", [False, True], ids=("resolution", "preview"))
def test_source_turn_broker_rejects_cross_name_without_delegating(preview: bool) -> None:
    class Client(_Client):
        preview_results = {"a": PreviewAvailable()}
        resolution_results = {"a": BackendResolved("unused")}

        def _request_other_name(self) -> None:
            assert self.interaction_broker is not None
            self.interaction_broker.request_secret("other")

        def preview(self, requests: tuple[SecretLookupRequest, ...]) -> Mapping[str, BackendPreview]:
            self._request_other_name()
            return super().preview(requests)

        def resolve(self, requests: tuple[SecretLookupRequest, ...]) -> Mapping[str, BackendResolution]:
            self._request_other_name()
            return super().resolve(requests)

    class Later(_Client):
        preview_results = {"other": PreviewAvailable()}
        resolution_results = {"other": BackendResolved("later")}

    source = _source("scoped", client_type=Client, supports_tty=True)
    later = _source("later", client_type=Later)
    broker = _Broker("sentinel-provider-value")
    declarations = [
        _decl("a"),
        SecretDecl(name="other", description="other", backend_mappings={"scoped": False}),
    ]
    if preview:
        result = preview_batch(
            declarations,
            [source, later],
            impact=OperatorImpact.ALLOW,
            tty_access=TtyInteractionAccess.AVAILABLE,
            interaction_broker=broker,
        )["a"]
        assert result.status is PreviewStatus.FAILED
        assert result.reason == FailureReason.BACKEND_PROTOCOL.value
        rendered = repr(result)
    else:
        outcome = resolve_batch(
            declarations,
            [source, later],
            tty_access=TtyInteractionAccess.AVAILABLE,
            interaction_broker=broker,
        ).outcomes[0]
        assert outcome.status is ResolutionStatus.FAILED
        assert outcome.reason is FailureReason.BACKEND_PROTOCOL
        rendered = repr(outcome)
    assert broker.calls == []
    assert "sentinel-provider-value" not in rendered


@pytest.mark.parametrize("preview", [False, True], ids=("resolution", "preview"))
def test_missing_required_broker_propagates_as_core_state_error(preview: bool) -> None:
    class Client(_Client):
        preview_results = {"a": PreviewAvailable()}
        resolution_results = {"a": BackendResolved("unused")}

    source = _source("broker-required", client_type=Client, supports_tty=True)
    with pytest.raises(StateError):
        if preview:
            preview_batch(
                [_decl("a")],
                [source],
                impact=OperatorImpact.ALLOW,
                tty_access=TtyInteractionAccess.AVAILABLE,
                interaction_broker=None,
            )
        else:
            resolve_batch(
                [_decl("a")],
                [source],
                tty_access=TtyInteractionAccess.AVAILABLE,
                interaction_broker=None,
            )


@pytest.mark.parametrize("preview", [False, True], ids=("resolution", "preview"))
def test_backend_state_error_is_normalized_and_retained_broker_is_revoked_after_failure(preview: bool) -> None:
    class Client(_Client):
        preview_results = {"a": PreviewAvailable()}
        resolution_results = {"a": BackendResolved("unused")}

    source = _source(
        "factory-failure",
        client_type=Client,
        supports_tty=True,
        factory_error=StateError("backend factory failed"),
    )
    broker = _Broker("sentinel-provider-value")
    if preview:
        result = preview_batch(
            [_decl("a")],
            [source],
            impact=OperatorImpact.ALLOW,
            tty_access=TtyInteractionAccess.AVAILABLE,
            interaction_broker=broker,
        )["a"]
        assert result.reason == FailureReason.UNEXPECTED.value
    else:
        outcome = resolve_batch(
            [_decl("a")],
            [source],
            tty_access=TtyInteractionAccess.AVAILABLE,
            interaction_broker=broker,
        ).outcomes[0]
        assert outcome.reason is FailureReason.UNEXPECTED
    [(_intent, _access, retained_broker)] = cast("type[_Backend]", source.backend_class).factory_calls
    assert retained_broker is not None
    with pytest.raises(StateError) as error:
        retained_broker.request_secret("a")
    assert broker.calls == []
    assert "sentinel-provider-value" not in str(error.value)


@pytest.mark.parametrize("phase", ["factory", "enter", "cleanup"])
def test_broker_rejects_use_outside_the_selected_method(
    phase: Literal["factory", "enter", "cleanup"],
) -> None:
    class Client(_Client):
        resolution_results = {"a": BackendResolved("resolved")}

    source = _source(
        f"broker-{phase}",
        client_type=Client,
        supports_tty=True,
        broker_lifecycle_phase=phase,
    )
    broker = _Broker("sentinel-provider-value")
    outcome = resolve_batch(
        [_decl("a")],
        [source],
        tty_access=TtyInteractionAccess.AVAILABLE,
        interaction_broker=broker,
    ).outcomes[0]

    if phase == "cleanup":
        assert outcome.status is ResolutionStatus.RESOLVED
    else:
        assert outcome.reason is FailureReason.BACKEND_PROTOCOL
    [(_intent, _access, retained_broker)] = cast("type[_Backend]", source.backend_class).factory_calls
    assert retained_broker is not None
    with pytest.raises(StateError) as error:
        retained_broker.request_secret("a")
    assert broker.calls == []
    assert "sentinel-provider-value" not in str(error.value)


@pytest.mark.parametrize("preview", [False, True], ids=("resolution", "preview"))
def test_broker_rejects_use_during_selected_method_lookup(preview: bool) -> None:
    class Client(_Client):
        preview_results = {"a": PreviewAvailable()}
        resolution_results = {"a": BackendResolved("unused")}
        calls: ClassVar[list[tuple[str, ...]]] = []
        lookups: ClassVar[list[str]] = []

        def __getattribute__(self, name: str) -> object:
            if name in {"preview", "resolve"}:
                type(self).lookups.append(name)
                broker = object.__getattribute__(self, "interaction_broker")
                assert broker is not None
                broker.request_secret("a")
            return super().__getattribute__(name)

    source = _source("dispatch", client_type=Client, supports_tty=True)
    broker = _Broker("sentinel-provider-value")
    if preview:
        result = preview_batch(
            [_decl("a")],
            [source],
            impact=OperatorImpact.ALLOW,
            tty_access=TtyInteractionAccess.AVAILABLE,
            interaction_broker=broker,
        )["a"]
        assert result.status is PreviewStatus.FAILED
        assert result.reason == FailureReason.BACKEND_PROTOCOL.value
        rendered = repr(result)
        expected_lookup = "preview"
    else:
        outcome = resolve_batch(
            [_decl("a")],
            [source],
            tty_access=TtyInteractionAccess.AVAILABLE,
            interaction_broker=broker,
        ).outcomes[0]
        assert outcome.status is ResolutionStatus.FAILED
        assert outcome.reason is FailureReason.BACKEND_PROTOCOL
        rendered = repr(outcome)
        expected_lookup = "resolve"

    assert Client.lookups == [expected_lookup]
    assert Client.calls == []
    assert broker.calls == []
    assert "sentinel-provider-value" not in rendered


class _ExitContext(AbstractContextManager[SecretSourceClient]):
    def __init__(self, *, cleanup_error: BaseException | None = None, exit_result: object = False) -> None:
        self.cleanup_error = cleanup_error
        self.exit_result = exit_result

    def __enter__(self) -> SecretSourceClient:
        return _Client()

    def __exit__(self, *args: object) -> bool:
        if self.cleanup_error is not None:
            raise self.cleanup_error
        return cast("bool", self.exit_result)


class _ProtectedExit(BaseException):
    pass


class _HostileTruth:
    def __init__(self, error: BaseException) -> None:
        self.error = error

    def __bool__(self) -> bool:
        raise self.error


@pytest.mark.parametrize(
    "cleanup_error",
    [
        UserAbort("cleanup"),
        concurrent.futures.CancelledError(),
        KeyboardInterrupt(),
        SystemExit(),
        GeneratorExit(),
        _ProtectedExit(),
    ],
    ids=("user-abort", "cancelled", "keyboard", "system-exit", "generator-exit", "other-base"),
)
def test_cleanup_protected_exit_propagates_by_identity_without_a_primary(
    cleanup_error: BaseException,
) -> None:
    with (
        pytest.raises(type(cleanup_error)) as caught,
        _SourceContextDriver(_ExitContext(cleanup_error=cleanup_error), source_name="fixture"),
    ):
        pass
    assert caught.value is cleanup_error


def test_cleanup_preserves_primary_over_failure_and_suppression(monkeypatch: pytest.MonkeyPatch) -> None:
    warnings: list[str] = []
    monkeypatch.setattr("agentworks.secrets.resolve.output.warn", warnings.append)
    primary = RuntimeError("primary")
    for context in (
        _ExitContext(cleanup_error=RuntimeError("cleanup")),
        _ExitContext(cleanup_error=UserAbort("cleanup")),
        _ExitContext(exit_result=True),
        _ExitContext(exit_result=_HostileTruth(RuntimeError("truthiness"))),
        _ExitContext(exit_result=_HostileTruth(UserAbort("truthiness"))),
        _ExitContext(exit_result=_HostileTruth(_ProtectedExit())),
    ):
        with pytest.raises(RuntimeError) as caught, _SourceContextDriver(context, source_name="fixture"):
            raise primary
        assert caught.value is primary
    assert len(warnings) == 6

    primary_abort = UserAbort("primary")
    with (
        pytest.raises(UserAbort) as caught_abort,
        _SourceContextDriver(_ExitContext(cleanup_error=RuntimeError("cleanup")), source_name="fixture"),
    ):
        raise primary_abort
    assert caught_abort.value is primary_abort
    assert len(warnings) == 7


def test_ordinary_cleanup_failure_warns_without_raising(monkeypatch: pytest.MonkeyPatch) -> None:
    warnings: list[str] = []
    monkeypatch.setattr("agentworks.secrets.resolve.output.warn", warnings.append)
    with _SourceContextDriver(_ExitContext(cleanup_error=RuntimeError("native")), source_name="fixture"):
        pass
    assert len(warnings) == 1


def test_ordinary_cleanup_truthiness_failure_warns_without_raising(monkeypatch: pytest.MonkeyPatch) -> None:
    warnings: list[str] = []
    monkeypatch.setattr("agentworks.secrets.resolve.output.warn", warnings.append)
    with _SourceContextDriver(
        _ExitContext(exit_result=_HostileTruth(RuntimeError("native"))),
        source_name="fixture",
    ):
        pass
    assert len(warnings) == 1


def test_ordinary_warning_emission_failure_is_best_effort_without_a_primary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail_warning(_message: str) -> None:
        raise RuntimeError("warning sink failure")

    monkeypatch.setattr("agentworks.secrets.resolve.output.warn", fail_warning)
    with _SourceContextDriver(_ExitContext(cleanup_error=RuntimeError("cleanup")), source_name="fixture"):
        pass


@pytest.mark.parametrize(
    "warning_error",
    [
        UserAbort("warning"),
        concurrent.futures.CancelledError(),
        KeyboardInterrupt(),
        SystemExit(),
        GeneratorExit(),
        _ProtectedExit(),
    ],
    ids=("user-abort", "cancelled", "keyboard", "system-exit", "generator-exit", "other-base"),
)
def test_warning_emission_protected_exit_propagates_by_identity_without_a_primary(
    monkeypatch: pytest.MonkeyPatch,
    warning_error: BaseException,
) -> None:
    def fail_warning(_message: str) -> None:
        raise warning_error

    monkeypatch.setattr("agentworks.secrets.resolve.output.warn", fail_warning)
    with (
        pytest.raises(type(warning_error)) as caught,
        _SourceContextDriver(_ExitContext(cleanup_error=RuntimeError("cleanup")), source_name="fixture"),
    ):
        pass
    assert caught.value is warning_error


@pytest.mark.parametrize(
    "warning_error",
    [
        RuntimeError("warning"),
        UserAbort("warning"),
        concurrent.futures.CancelledError(),
        KeyboardInterrupt(),
        SystemExit(),
        GeneratorExit(),
        _ProtectedExit(),
    ],
    ids=("ordinary", "user-abort", "cancelled", "keyboard", "system-exit", "generator-exit", "other-base"),
)
def test_body_primary_wins_over_every_warning_emission_failure(
    monkeypatch: pytest.MonkeyPatch,
    warning_error: BaseException,
) -> None:
    def fail_warning(_message: str) -> None:
        raise warning_error

    monkeypatch.setattr("agentworks.secrets.resolve.output.warn", fail_warning)
    primary = RuntimeError("primary")
    with (
        pytest.raises(RuntimeError) as caught,
        _SourceContextDriver(_ExitContext(cleanup_error=RuntimeError("cleanup")), source_name="fixture"),
    ):
        raise primary
    assert caught.value is primary


@pytest.mark.parametrize(
    "truthiness_error",
    [
        UserAbort("cleanup"),
        concurrent.futures.CancelledError(),
        KeyboardInterrupt(),
        SystemExit(),
        GeneratorExit(),
        _ProtectedExit(),
    ],
    ids=("user-abort", "cancelled", "keyboard", "system-exit", "generator-exit", "other-base"),
)
def test_cleanup_truthiness_protected_exit_propagates_by_identity_without_a_primary(
    truthiness_error: BaseException,
) -> None:
    with (
        pytest.raises(type(truthiness_error)) as caught,
        _SourceContextDriver(
            _ExitContext(exit_result=_HostileTruth(truthiness_error)),
            source_name="fixture",
        ),
    ):
        pass
    assert caught.value is truthiness_error


@pytest.mark.parametrize(
    "backend_error",
    [UserAbort("abort"), concurrent.futures.CancelledError(), KeyboardInterrupt(), GeneratorExit()],
    ids=("user-abort", "cancelled", "keyboard", "generator-exit"),
)
def test_describe_lookup_protected_exits_propagate_by_identity(backend_error: BaseException) -> None:
    source = _source("describe", client_type=_Client)

    def describe(cls: type[_Backend], secret_name: str, mapping: BaseModel | None) -> LookupDescription:
        raise backend_error

    source.backend_class.describe_lookup = classmethod(describe)  # type: ignore[method-assign,assignment]
    with pytest.raises(type(backend_error)) as caught:
        resolve_batch(
            [_decl("a")],
            [source],
            tty_access=TtyInteractionAccess.UNAVAILABLE,
            interaction_broker=None,
        )
    assert caught.value is backend_error


def test_ordinary_describe_lookup_exception_is_text_free_backend_protocol() -> None:
    source = _source("describe", client_type=_Client)

    def describe(cls: type[_Backend], secret_name: str, mapping: BaseModel | None) -> LookupDescription:
        raise RuntimeError("provider-native sentinel")

    source.backend_class.describe_lookup = classmethod(describe)  # type: ignore[method-assign,assignment]
    outcome = resolve_batch(
        [_decl("a")],
        [source],
        tty_access=TtyInteractionAccess.UNAVAILABLE,
        interaction_broker=None,
    ).outcomes[0]
    assert outcome.reason is FailureReason.BACKEND_PROTOCOL
    assert "provider-native sentinel" not in repr(outcome)


@pytest.mark.parametrize("variant", ["wrong-type", "forged-fields"])
def test_malformed_lookup_description_is_backend_protocol(variant: str) -> None:
    source = _source("describe", client_type=_Client)

    def describe(cls: type[_Backend], secret_name: str, mapping: BaseModel | None) -> LookupDescription:
        if variant == "wrong-type":
            return object()  # type: ignore[return-value]
        forged = object.__new__(LookupDescription)
        object.__setattr__(forged, "disposition", "candidate")
        object.__setattr__(forged, "identifier", "fixture")
        return forged

    source.backend_class.describe_lookup = classmethod(describe)  # type: ignore[method-assign,assignment]
    outcome = resolve_batch(
        [_decl("a")],
        [source],
        tty_access=TtyInteractionAccess.UNAVAILABLE,
        interaction_broker=None,
    ).outcomes[0]
    assert outcome.reason is FailureReason.BACKEND_PROTOCOL


class _SingleReadMapping(Mapping[str, BackendResolution]):
    def __init__(self, result: BackendResolution) -> None:
        self.result = result
        self.reads = 0

    def __iter__(self) -> Iterator[str]:
        return iter(("a",))

    def __len__(self) -> int:
        return 1

    def __getitem__(self, key: str) -> BackendResolution:
        assert key == "a"
        self.reads += 1
        if self.reads != 1:
            raise RuntimeError("backend mapping was consumed after snapshot")
        return self.result


def test_backend_mapping_is_snapshotted_once_before_core_consumption() -> None:
    returned = _SingleReadMapping(BackendResolved("value"))

    class Client(_Client):
        def resolve(self, requests: tuple[SecretLookupRequest, ...]) -> Mapping[str, BackendResolution]:
            return returned

    batch = resolve_batch(
        [_decl("a")],
        [_source("snapshot", client_type=Client)],
        tty_access=TtyInteractionAccess.DISABLED,
        interaction_broker=None,
    )
    assert batch.complete_or_raise() == {"a": "value"}
    assert returned.reads == 1


def test_lazy_mapping_failure_becomes_backend_protocol() -> None:
    class LazyFailure(Mapping[str, BackendResolution]):
        def __iter__(self) -> Iterator[str]:
            raise RuntimeError("lazy provider text")

        def __len__(self) -> int:
            return 1

        def __getitem__(self, key: str) -> BackendResolution:
            raise AssertionError("iteration must fail first")

    class Client(_Client):
        def resolve(self, requests: tuple[SecretLookupRequest, ...]) -> Mapping[str, BackendResolution]:
            return LazyFailure()

    outcome = resolve_batch(
        [_decl("a")],
        [_source("lazy", client_type=Client)],
        tty_access=TtyInteractionAccess.DISABLED,
        interaction_broker=None,
    ).outcomes[0]
    assert outcome.reason is FailureReason.BACKEND_PROTOCOL
    assert "lazy provider text" not in repr(outcome)


def test_mapping_snapshot_preserves_user_abort_by_identity() -> None:
    abort = UserAbort("abort")

    class ProtectedMapping(Mapping[str, BackendResolution]):
        def __iter__(self) -> Iterator[str]:
            raise abort

        def __len__(self) -> int:
            return 1

        def __getitem__(self, key: str) -> BackendResolution:
            raise AssertionError("iteration must abort first")

    class Client(_Client):
        def resolve(self, requests: tuple[SecretLookupRequest, ...]) -> Mapping[str, BackendResolution]:
            return ProtectedMapping()

    with pytest.raises(UserAbort) as caught:
        resolve_batch(
            [_decl("a")],
            [_source("protected", client_type=Client)],
            tty_access=TtyInteractionAccess.DISABLED,
            interaction_broker=None,
        )
    assert caught.value is abort


@pytest.mark.parametrize("preview", [False, True], ids=("resolution", "preview"))
@pytest.mark.parametrize(
    "protected_error",
    [concurrent.futures.CancelledError(), KeyboardInterrupt(), _ProtectedExit()],
    ids=("cancelled", "keyboard", "other-base"),
)
def test_mapping_snapshot_access_preserves_protected_exit_by_identity(
    preview: bool,
    protected_error: BaseException,
) -> None:
    class ProtectedAccessMapping(Mapping[str, object]):
        def __iter__(self) -> Iterator[str]:
            return iter(("a",))

        def __len__(self) -> int:
            return 1

        def __getitem__(self, key: str) -> object:
            raise protected_error

    returned = ProtectedAccessMapping()

    class Client(_Client):
        def preview(self, requests: tuple[SecretLookupRequest, ...]) -> Mapping[str, BackendPreview]:
            return cast("Mapping[str, BackendPreview]", returned)

        def resolve(self, requests: tuple[SecretLookupRequest, ...]) -> Mapping[str, BackendResolution]:
            return cast("Mapping[str, BackendResolution]", returned)

    with pytest.raises(type(protected_error)) as caught:
        if preview:
            preview_batch(
                [_decl("a")],
                [_source("protected-access", client_type=Client)],
                impact=OperatorImpact.NONE,
                tty_access=TtyInteractionAccess.UNAVAILABLE,
                interaction_broker=None,
            )
        else:
            resolve_batch(
                [_decl("a")],
                [_source("protected-access", client_type=Client)],
                tty_access=TtyInteractionAccess.DISABLED,
                interaction_broker=None,
            )
    assert caught.value is protected_error


class _ContextBoundMapping(Mapping[str, object]):
    def __init__(self, result: object) -> None:
        self.result = result
        self.active = True
        self.reads = 0

    def __iter__(self) -> Iterator[str]:
        if not self.active:
            raise RuntimeError("context is closed")
        return iter(("a",))

    def __len__(self) -> int:
        if not self.active:
            raise RuntimeError("context is closed")
        return 1

    def __getitem__(self, key: str) -> object:
        if not self.active:
            raise RuntimeError("context is closed")
        self.reads += 1
        return self.result


class _ContextBoundClient(_Client):
    def __init__(self, returned: _ContextBoundMapping) -> None:
        self.returned = returned

    def preview(self, requests: tuple[SecretLookupRequest, ...]) -> Mapping[str, BackendPreview]:
        return cast("Mapping[str, BackendPreview]", self.returned)

    def resolve(self, requests: tuple[SecretLookupRequest, ...]) -> Mapping[str, BackendResolution]:
        return cast("Mapping[str, BackendResolution]", self.returned)


class _ContextBoundContext(AbstractContextManager[SecretSourceClient]):
    def __init__(self, returned: _ContextBoundMapping, *, cleanup_error: BaseException | None = None) -> None:
        self.returned = returned
        self.cleanup_error = cleanup_error
        self.primary: BaseException | None = None

    def __enter__(self) -> SecretSourceClient:
        return _ContextBoundClient(self.returned)

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: object,
    ) -> None:
        del exc_type, traceback
        self.primary = exc
        self.returned.active = False
        if self.cleanup_error is not None:
            raise self.cleanup_error


def _install_context(source: ActiveSource, context: AbstractContextManager[SecretSourceClient]) -> None:
    def create_client(cls: type[_Backend], **kwargs: object) -> AbstractContextManager[SecretSourceClient]:
        del cls, kwargs
        return context

    source.backend_class.create_client = classmethod(create_client)  # type: ignore[method-assign,assignment]


@pytest.mark.parametrize("preview", [False, True], ids=("resolution", "preview"))
def test_context_local_lazy_mapping_is_snapshotted_before_context_exit(preview: bool) -> None:
    result: BackendResolution | BackendPreview = PreviewAvailable() if preview else BackendResolved("value")
    returned = _ContextBoundMapping(result)
    context = _ContextBoundContext(returned)
    source = _source("context-local", client_type=_Client)
    _install_context(source, context)

    if preview:
        projected = preview_batch(
            [_decl("a")],
            [source],
            impact=OperatorImpact.NONE,
            tty_access=TtyInteractionAccess.UNAVAILABLE,
            interaction_broker=None,
        )["a"]
        assert projected.status is PreviewStatus.AVAILABLE
    else:
        batch = resolve_batch(
            [_decl("a")],
            [source],
            tty_access=TtyInteractionAccess.DISABLED,
            interaction_broker=None,
        )
        assert batch.complete_or_raise() == {"a": "value"}

    assert returned.reads == 1
    assert returned.active is False
    with pytest.raises(RuntimeError):
        dict(returned)


@pytest.mark.parametrize("preview", [False, True], ids=("resolution", "preview"))
@pytest.mark.parametrize(
    "cleanup_error",
    [RuntimeError("cleanup"), UserAbort("cleanup"), _ProtectedExit()],
    ids=("ordinary-cleanup", "user-abort-cleanup", "protected-cleanup"),
)
def test_in_context_map_validation_is_primary_over_cleanup(
    preview: bool,
    cleanup_error: BaseException,
) -> None:
    result: BackendResolution | BackendPreview = PreviewAvailable() if preview else BackendResolved("value")
    returned = _ContextBoundMapping(result)
    context = _ContextBoundContext(returned, cleanup_error=cleanup_error)
    source = _source("invalid-context-local", client_type=_Client)
    _install_context(source, context)

    declarations = [_decl("a"), _decl("b")]
    if preview:
        projected = preview_batch(
            declarations,
            [source],
            impact=OperatorImpact.NONE,
            tty_access=TtyInteractionAccess.UNAVAILABLE,
            interaction_broker=None,
        )
        assert {item.status for item in projected.values()} == {PreviewStatus.FAILED}
        assert {item.reason for item in projected.values()} == {FailureReason.BACKEND_PROTOCOL.value}
    else:
        batch = resolve_batch(
            declarations,
            [source],
            tty_access=TtyInteractionAccess.DISABLED,
            interaction_broker=None,
        )
        assert {outcome.reason for outcome in batch.outcomes} == {FailureReason.BACKEND_PROTOCOL}

    assert context.primary is not None
    assert returned.active is False


class _EqualButHostileKey(str):
    comparisons = 0

    def __eq__(self, other: object) -> bool:
        type(self).comparisons += 1
        if type(self).comparisons > 1:
            raise RuntimeError("hostile repeated comparison")
        return str.__eq__(self, other)

    __hash__ = str.__hash__


class _HostileKeyMapping(Mapping[object, object]):
    def __init__(self, result: object) -> None:
        self.key = _EqualButHostileKey("a")
        self.result = result

    def __iter__(self) -> Iterator[object]:
        return iter((self.key,))

    def __len__(self) -> int:
        return 1

    def __getitem__(self, key: object) -> object:
        return self.result


@pytest.mark.parametrize("preview", [False, True], ids=("resolution", "preview"))
def test_equal_but_non_exact_stateful_result_key_is_rejected_without_comparison(preview: bool) -> None:
    _EqualButHostileKey.comparisons = 0
    result: BackendResolution | BackendPreview = PreviewAvailable() if preview else BackendResolved("value")
    returned = _HostileKeyMapping(result)

    class Client(_Client):
        def preview(self, requests: tuple[SecretLookupRequest, ...]) -> Mapping[str, BackendPreview]:
            return cast("Mapping[str, BackendPreview]", returned)

        def resolve(self, requests: tuple[SecretLookupRequest, ...]) -> Mapping[str, BackendResolution]:
            return cast("Mapping[str, BackendResolution]", returned)

    if preview:
        projected = preview_batch(
            [_decl("a")],
            [_source("hostile-key", client_type=Client)],
            impact=OperatorImpact.NONE,
            tty_access=TtyInteractionAccess.UNAVAILABLE,
            interaction_broker=None,
        )["a"]
        assert projected.reason == FailureReason.BACKEND_PROTOCOL.value
    else:
        outcome = resolve_batch(
            [_decl("a")],
            [_source("hostile-key", client_type=Client)],
            tty_access=TtyInteractionAccess.DISABLED,
            interaction_broker=None,
        ).outcomes[0]
        assert outcome.reason is FailureReason.BACKEND_PROTOCOL

    assert _EqualButHostileKey.comparisons == 0


@pytest.mark.parametrize(
    "result",
    [
        BackendBlocked(BlockReason.SOURCE_NOT_READY),
        BackendBlocked(BlockReason.BATCH_DOOMED),
        BackendFailed(FailureReason.BACKEND_PROTOCOL),
    ],
    ids=("core-source-block", "core-batch-doom", "core-only-failure"),
)
def test_backend_cannot_forge_core_owned_reasons(result: BackendResolution) -> None:
    class Client(_Client):
        resolution_results = {"a": result}

    outcome = resolve_batch(
        [_decl("a")],
        [_source("forged", client_type=Client, supports_tty=True)],
        tty_access=TtyInteractionAccess.UNAVAILABLE,
        interaction_broker=None,
    ).outcomes[0]
    assert outcome.reason is FailureReason.BACKEND_PROTOCOL


@pytest.mark.parametrize("encoding", [None, "base64"])
def test_forged_resolved_result_is_revalidated_before_value_copy(encoding: Literal["base64"] | None) -> None:
    forged = object.__new__(BackendResolved)
    object.__setattr__(forged, "value", "must-not-escape\0")

    class Client(_Client):
        resolution_results = {"a": forged}

    batch = resolve_batch(
        [SecretDecl(name="a", description="test", encoding=encoding)],
        [_source("forged", client_type=Client)],
        tty_access=TtyInteractionAccess.DISABLED,
        interaction_broker=None,
    )
    assert batch.outcomes[0].reason is FailureReason.BACKEND_PROTOCOL
    assert "must-not-escape" not in repr(batch)


def test_duplicate_declarations_use_the_first_mapping_in_preview_and_resolution() -> None:
    class Client(_Client):
        preview_results = {"a": PreviewAvailable()}
        resolution_results = {"a": BackendResolved("unused")}
        calls = []

    first = SecretDecl(name="a", description="first", backend_mappings={"duplicates": False})
    second = SecretDecl(name="a", description="second")
    preview = preview_batch(
        [first, second],
        [_source("duplicates", client_type=Client)],
        impact=OperatorImpact.NONE,
        tty_access=TtyInteractionAccess.UNAVAILABLE,
        interaction_broker=None,
    )["a"]
    outcome = resolve_batch(
        [first, second],
        [_source("duplicates", client_type=Client)],
        tty_access=TtyInteractionAccess.UNAVAILABLE,
        interaction_broker=None,
    ).outcomes[0]
    assert preview.status is PreviewStatus.BLOCKED
    assert outcome.reason is BlockReason.NO_ATTEMPTABLE_SOURCE
    assert Client.calls == []


@pytest.mark.parametrize(
    ("value", "encoded"),
    [
        ("secret", "c2VjcmV0"),
        ("", ""),
        ("  first\r\nsecond\n", "ICBmaXJzdA0Kc2Vjb25kCg=="),
        ("café", "Y2Fmw6k="),
        ("os-\udc80\udcff", "b3MtgP8="),
    ],
)
@pytest.mark.parametrize("source_name", ["first", "second"])
def test_encoding_is_source_independent_and_preserves_value_content(value: str, encoded: str, source_name: str) -> None:
    class Missing(_Client):
        resolution_results = {"a": BackendMissing(), "ordinary": BackendMissing()}

    class Found(_Client):
        resolution_results = {"a": BackendResolved(value), "ordinary": BackendResolved(value)}

    sources = [_source(source_name, client_type=Found)]
    if source_name == "second":
        sources.insert(0, _source("first", client_type=Missing))
    batch = resolve_batch(
        [SecretDecl(name="a", description="encoded", encoding="base64"), _decl("ordinary")],
        sources,
        tty_access=TtyInteractionAccess.DISABLED,
        interaction_broker=None,
    )
    assert batch.complete_or_raise() == {"a": encoded, "ordinary": value}
    assert all(outcome.source == source_name for outcome in batch.outcomes)


@pytest.mark.parametrize("first_encoded", [False, True])
def test_duplicate_declarations_use_first_delivery_encoding(first_encoded: bool) -> None:
    class Found(_Client):
        resolution_results = {"a": BackendResolved("secret")}
        calls = []

    batch = resolve_batch(
        [
            SecretDecl(name="a", description="first", encoding="base64" if first_encoded else None),
            SecretDecl(name="a", description="second", encoding=None if first_encoded else "base64"),
        ],
        [_source("found", client_type=Found)],
        tty_access=TtyInteractionAccess.DISABLED,
        interaction_broker=None,
    )
    assert batch.complete_or_raise() == {"a": "c2VjcmV0" if first_encoded else "secret"}
    assert Found.calls == [("a",)]


@pytest.mark.parametrize("encoding", [None, "base64"])
def test_unencodable_secret_failure_does_not_retain_codec_exception_or_value(
    encoding: Literal["base64"] | None,
) -> None:
    from agentworks.errors import ExternalError

    value = "private-codec-marker\ud800"

    class Found(_Client):
        resolution_results = {"a": BackendResolved(value)}

    batch = resolve_batch(
        [SecretDecl(name="a", description="unencodable", encoding=encoding)],
        [_source("found", client_type=Found)],
        tty_access=TtyInteractionAccess.DISABLED,
        interaction_broker=None,
    )
    assert batch.outcomes[0].reason is FailureReason.MALFORMED_VALUE
    with pytest.raises(ExternalError) as failure:
        batch.complete_or_raise()
    assert failure.value.__context__ is None
    assert failure.value.__cause__ is None
    assert "private-codec-marker" not in repr(batch) + repr(batch.outcomes) + str(failure.value)


@pytest.mark.parametrize("gate_value", ["shared-private-token", ""])
def test_actual_gate_and_boundary_encode_once_and_register_delivered_values(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, gate_value: str
) -> None:
    from agentworks.config import Config
    from agentworks.execution.oplog import OperationLogFile
    from agentworks.harness_setup.outcomes import Redactor
    from agentworks.resources.registry import Registry
    from agentworks.secrets.policy import TtyInteractionPolicy
    from agentworks.secrets.resolver import Resolver
    from agentworks.sessions.tmux import _trim_captured_output

    class Found(_Client):
        resolution_results = {"gate": BackendResolved(gate_value), "workload": BackendResolved("boundary-private")}
        calls = []

    declarations = {name: SecretDecl(name=name, description=name, encoding="base64") for name in ("gate", "workload")}

    class Declared:
        def lookup(self, kind: str, name: str) -> SecretDecl:
            assert kind == "secret"
            return declarations[name]

    sources = [_source("found", client_type=Found)]
    monkeypatch.setattr("agentworks.secrets.resolve.active_sources", lambda *_args: sources)
    resolver = Resolver(cast("Config", object()), cast("Registry", Declared()), interaction=TtyInteractionPolicy.REFUSE)
    delivered = base64.b64encode(gate_value.encode()).decode()
    assert resolver.resolve_gate("gate") == delivered
    assert resolver.resolve_gate("gate") == delivered
    assert resolver.get("gate") == delivered
    resolver.register_name("gate")
    resolver.register_name("workload")
    resolver.resolve()
    resolver.resolve()
    assert Found.calls == [("gate",), ("workload",)]
    values = resolver.values
    assert values == {"gate": delivered, "workload": "Ym91bmRhcnktcHJpdmF0ZQ=="}
    monkeypatch.setattr("agentworks.execution.oplog.LOG_DIR", tmp_path)
    logger = OperationLogFile("encoding", "boundary", redactions=tuple(values.values()))
    diagnostic = "harmless-prefix " + values["workload"] + " " + delivered + " harmless-suffix"
    try:
        logger.log_error(diagnostic)
        assert logger.redactions == tuple(value for value in values.values() if value)
        surfaces = (
            logger.path.read_text(),
            Redactor(logger.redactions).sanitize(diagnostic),
            _trim_captured_output(diagnostic, redactions=values.values()),
        )
        for surface in surfaces:
            for value in filter(None, values.values()):
                assert value not in surface
            assert "harmless-prefix" in surface and "harmless-suffix" in surface
    finally:
        logger.close()
        resolver.close()


def test_partial_reveal_encodes_success_without_losing_independent_failure() -> None:
    from agentworks.secrets.policy import TtyInteractionPolicy
    from agentworks.secrets.resolve import resolve_partial_for_reveal

    class Found(_Client):
        resolution_results = {"a": BackendResolved("secret"), "b": BackendFailed(FailureReason.CONNECTIVITY)}

    result = resolve_partial_for_reveal(
        [SecretDecl(name=name, description=name, encoding="base64") for name in ("a", "b")],
        [_source("found", client_type=Found)],
        interaction=TtyInteractionPolicy.REFUSE,
    )
    assert result.values == {"a": "c2VjcmV0"}
    assert result.outcomes[0].status is ResolutionStatus.RESOLVED
    assert result.outcomes[1].reason is FailureReason.CONNECTIVITY
    assert "c2VjcmV0" not in repr(result) + repr(result.outcomes)


def test_preview_normalization_carries_the_selected_identifier() -> None:
    class Client(_Client):
        preview_results = {"a": PreviewAvailable("item-7")}

    preview = preview_batch(
        [_decl("a")],
        [_source("fixture", client_type=Client)],
        impact=OperatorImpact.NONE,
        tty_access=TtyInteractionAccess.DISABLED,
        interaction_broker=None,
    )["a"]
    assert preview.status is PreviewStatus.AVAILABLE
    assert preview.identifier == "id:a"
    assert preview.selected_identifier == "item-7"
    assert [attempt.result for attempt in preview.attempts] == [PreviewAvailable("item-7")]


@pytest.mark.parametrize("forged", ["item\x1b[2J", "", 5])
def test_forged_selected_identifier_is_backend_protocol(forged: object) -> None:
    result = PreviewAvailable()
    object.__setattr__(result, "selected_identifier", forged)

    class Client(_Client):
        preview_results = {"a": result}

    preview = preview_batch(
        [_decl("a")],
        [_source("fixture", client_type=Client)],
        impact=OperatorImpact.NONE,
        tty_access=TtyInteractionAccess.DISABLED,
        interaction_broker=None,
    )["a"]
    assert preview.status is PreviewStatus.FAILED
    assert preview.reason == FailureReason.BACKEND_PROTOCOL.value
    assert preview.selected_identifier is None
    assert "\x1b" not in repr(preview)


def _resolve_one(result: BackendResolved) -> ResolutionBatch:
    class Client(_Client):
        resolution_results = {"a": result}

    return resolve_batch(
        [_decl("a")],
        [_source("fixture", client_type=Client)],
        tty_access=TtyInteractionAccess.DISABLED,
        interaction_broker=None,
    )


def test_resolution_carries_the_selected_identifier_beside_the_value() -> None:
    batch = _resolve_one(BackendResolved("value-a", "item-7"))
    assert batch.complete_or_raise() == {"a": "value-a"}
    assert batch.selected_identifiers == {"a": "item-7"}
    assert _resolve_one(BackendResolved("value-a")).selected_identifiers == {}


@pytest.mark.parametrize("forged", ["item\x1b[2J", "", 5])
def test_forged_selected_identifier_fails_the_resolution_as_backend_protocol(forged: object) -> None:
    result = BackendResolved("value-a")
    object.__setattr__(result, "selected_identifier", forged)

    batch = _resolve_one(result)

    [outcome] = batch.outcomes
    assert outcome.reason is FailureReason.BACKEND_PROTOCOL
    assert batch.selected_identifiers == {}
