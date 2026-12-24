"""Provider-aware, value-free secret description behavior."""

from __future__ import annotations

from pathlib import Path
from textwrap import dedent

import pytest

from agentworks.bootstrap import build_registry
from agentworks.capabilities.secret_backend import (
    IndeterminateReason,
    OperatorImpact,
    PreviewAvailable,
    TtyInteractionAccess,
)
from agentworks.config import load_config
from agentworks.secrets.inspect import (
    SecretDescription,
    StaticResolution,
    StaticResolutionCategory,
    describe_secret,
    render_secret_description,
    secret_description_data,
)
from agentworks.secrets.preview import AggregateNoCandidate, PreviewStatus, ResolutionPreview, SourcePreviewAttempt
from tests.conftest import CapturedOutput, ManifestDoc, write_manifests


def test_json_v1_static_resolution_categories_remain_frozen() -> None:
    assert tuple(category.value for category in StaticResolutionCategory) == (
        "attemptable",
        "refused-interaction",
        "unavailable",
    )


def test_secret_description_rejects_unsafe_name_independently_of_preview() -> None:
    preview = ResolutionPreview(
        name="safe-preview-name",
        result=AggregateNoCandidate(),
        source=None,
        identifier=None,
        attempts=(),
    )

    with pytest.raises(ValueError):
        SecretDescription(
            name="unsafe\nname",
            kind="secret",
            origin=None,
            description="test secret",
            hint=None,
            encoding=None,
            references=(),
            used_by=(),
            source_mappings=(),
            resolution=StaticResolution(
                category=StaticResolutionCategory.UNAVAILABLE,
                source=None,
                identifier=None,
                skipped_not_ready=(),
            ),
            preview=preview,
        )


def _configured_secret(tmp_path: Path, *, encoding: str | None = None) -> tuple[object, object]:
    public_key = tmp_path / "id.pub"
    private_key = tmp_path / "id"
    public_key.write_text("ssh-ed25519 X")
    private_key.write_text("private")
    config_path = tmp_path / "config.toml"
    config_path.write_text(
        dedent(
            f"""\
            [operator]
            ssh_public_key = "{public_key.as_posix()}"
            ssh_private_key = "{private_key.as_posix()}"

            [secret_config]
            sources = ["env-var", "prompt"]
            """
        )
    )
    write_manifests(
        tmp_path,
        ManifestDoc(
            "secret",
            "api-key",
            description="API key",
            spec={"backend_mappings": {"env-var": "TEST_API_KEY"}, "encoding": encoding},
        ),
    )
    config = load_config(config_path, warn_issues=False)
    return config, build_registry(config)


def test_default_impact_goes_as_far_as_possible_without_prompting(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config, registry = _configured_secret(tmp_path)
    monkeypatch.delenv("TEST_API_KEY", raising=False)
    monkeypatch.setattr(
        "agentworks.output.prompt_secret",
        lambda *args, **kwargs: pytest.fail("zero-impact describe prompted"),
    )
    description = describe_secret(
        config,  # type: ignore[arg-type]
        registry,  # type: ignore[arg-type]
        "api-key",
        impact=OperatorImpact.NONE,
        tty_access=TtyInteractionAccess.AVAILABLE,
    )
    assert description.preview.status is PreviewStatus.INDETERMINATE
    assert [attempt.source for attempt in description.preview.attempts] == ["env-var", "prompt"]


def test_allow_impact_gets_definitive_preview_without_returning_the_value(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config, registry = _configured_secret(tmp_path)
    monkeypatch.delenv("TEST_API_KEY", raising=False)
    monkeypatch.setattr("agentworks.output.prompt_secret", lambda *args, **kwargs: "sentinel-value")
    description = describe_secret(
        config,  # type: ignore[arg-type]
        registry,  # type: ignore[arg-type]
        "api-key",
        impact=OperatorImpact.ALLOW,
        tty_access=TtyInteractionAccess.AVAILABLE,
    )
    assert description.preview.status is PreviewStatus.AVAILABLE
    assert "sentinel-value" not in repr(description)
    assert "sentinel-value" not in repr(secret_description_data(description))


def test_json_v1_reports_prompt_input_requirement_as_the_preview_reason(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config, registry = _configured_secret(tmp_path)
    monkeypatch.delenv("TEST_API_KEY", raising=False)
    data = secret_description_data(
        describe_secret(
            config,  # type: ignore[arg-type]
            registry,  # type: ignore[arg-type]
            "api-key",
            impact=OperatorImpact.NONE,
            tty_access=TtyInteractionAccess.AVAILABLE,
        )
    )
    secret = data["secret"]
    assert isinstance(secret, dict)
    resolution = secret["resolution"]
    assert isinstance(resolution, dict)
    preview = resolution["preview"]
    assert isinstance(preview, dict)
    assert preview["reason"] == IndeterminateReason.OPERATOR_INPUT_REQUIRED.value
    attempts = preview["attempts"]
    assert isinstance(attempts, list)
    prompt_attempt = attempts[-1]
    assert isinstance(prompt_attempt, dict)
    assert prompt_attempt["reason"] == IndeterminateReason.OPERATOR_INPUT_REQUIRED.value


def test_json_v1_static_fields_remain_and_provider_preview_is_nested(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config, registry = _configured_secret(tmp_path)
    monkeypatch.setenv("TEST_API_KEY", "discarded")
    data = secret_description_data(
        describe_secret(
            config,  # type: ignore[arg-type]
            registry,  # type: ignore[arg-type]
            "api-key",
            impact=OperatorImpact.NONE,
            tty_access=TtyInteractionAccess.DISABLED,
        )
    )
    secret = data["secret"]
    assert isinstance(secret, dict)
    source_mappings = secret["source_mappings"]
    assert isinstance(source_mappings, list)
    first_mapping = source_mappings[0]
    assert isinstance(first_mapping, dict)
    assert first_mapping["would_attempt"] is True
    resolution = secret["resolution"]
    assert isinstance(resolution, dict)
    assert set(("category", "source", "identifier", "skipped_not_ready", "preview")) <= set(resolution)
    preview = resolution["preview"]
    assert isinstance(preview, dict)
    assert preview["status"] == "available"


@pytest.mark.parametrize("encoding", [None, "base64"])
def test_encoding_inspection_is_value_free(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, encoding: str | None
) -> None:
    config, registry = _configured_secret(tmp_path, encoding=encoding)
    plaintext = "encoding-inspection-private"
    delivered = "ZW5jb2RpbmctaW5zcGVjdGlvbi1wcml2YXRl"
    monkeypatch.setenv("TEST_API_KEY", plaintext)
    monkeypatch.setattr(
        "agentworks.capabilities.secret_backend.env_var._EnvVarClient.resolve",
        lambda *_args: pytest.fail("inspection resolved a value"),
    )
    description = describe_secret(
        config,  # type: ignore[arg-type]
        registry,  # type: ignore[arg-type]
        "api-key",
        impact=OperatorImpact.NONE,
        tty_access=TtyInteractionAccess.DISABLED,
    )
    data = secret_description_data(description)
    assert description.encoding == encoding
    assert isinstance(data["secret"], dict)
    assert data["secret"]["encoding"] == encoding
    assert description.preview.status is PreviewStatus.AVAILABLE
    assert plaintext not in repr(description) + repr(data)
    assert delivered not in repr(description) + repr(data)


def test_selected_provider_item_reaches_human_and_json_describe(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    captured_output: CapturedOutput,
) -> None:
    config, registry = _configured_secret(tmp_path)
    selected = PreviewAvailable("agent--build-bot--20261211")
    preview = ResolutionPreview(
        "api-key", selected, "env-var", "TEST_API_KEY", (SourcePreviewAttempt("env-var", "TEST_API_KEY", selected),)
    )
    monkeypatch.setattr("agentworks.secrets.inspect.preview_batch", lambda *args, **kwargs: {"api-key": preview})
    description = describe_secret(
        config,  # type: ignore[arg-type]
        registry,  # type: ignore[arg-type]
        "api-key",
        impact=OperatorImpact.NONE,
        tty_access=TtyInteractionAccess.DISABLED,
    )

    data = secret_description_data(description)
    secret = data["secret"]
    assert isinstance(secret, dict)
    resolution = secret["resolution"]
    assert isinstance(resolution, dict)
    assert resolution["preview"] == {
        "status": "available",
        "source": "env-var",
        "identifier": "TEST_API_KEY",
        "selected_identifier": "agent--build-bot--20261211",
        "attempts": [
            {
                "source": "env-var",
                "identifier": "TEST_API_KEY",
                "status": "available",
                "selected_identifier": "agent--build-bot--20261211",
            }
        ],
    }

    render_secret_description(description)
    preview_lines = [line for line in captured_output.detail if "agent--build-bot--20261211" in line]
    assert len(preview_lines) == 2
