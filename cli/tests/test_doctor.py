"""Tests for the doctor health check API."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast

import pytest

from agentworks.capabilities.secret_backend import (
    BlockReason,
    FailureReason,
    IndeterminateReason,
    PreviewAvailable,
    PreviewBlocked,
    PreviewFailed,
    PreviewIndeterminate,
    PreviewMissing,
    TtyInteractionAccess,
)
from agentworks.doctor import (
    HealthCheck,
    HealthGroup,
    HealthReport,
    InstanceStateHealthFact,
    InstanceStateHealthFactType,
    Status,
    _secret_check,
    health_report_data,
)
from agentworks.secrets.preview import (
    AggregateNoCandidate,
    AggregatePreview,
    ResolutionPreview,
    SourcePreviewAttempt,
)

if TYPE_CHECKING:
    from collections.abc import Callable


def _first_projected_check(report: HealthReport) -> dict[str, object]:
    """Return the single check from a one-group, one-check report."""
    data = health_report_data(report)
    groups = cast("list[dict[str, object]]", data["groups"])
    checks = cast("list[dict[str, object]]", groups[0]["checks"])
    return checks[0]


def test_health_group_convenience_methods() -> None:
    g = HealthGroup("test")
    g.ok("check1", "all good")
    g.info("check2", "not applicable")
    g.warn("check3", "might be a problem")
    g.fail("check4", "broken")

    assert len(g.checks) == 4
    assert g.checks[0].status == Status.OK
    assert g.checks[1].status == Status.INFO
    assert g.checks[2].status == Status.WARN
    assert g.checks[3].status == Status.FAIL
    assert [status.value for status in Status] == ["ok", "info", "warn", "fail"]


def test_health_report_counts() -> None:
    report = HealthReport()

    g1 = HealthGroup("group1")
    g1.ok("a")
    g1.ok("b")
    g1.info("c")
    report.groups.append(g1)

    g2 = HealthGroup("group2")
    g2.warn("d")
    g2.fail("e")
    g2.ok("f")
    report.groups.append(g2)

    assert report.ok_count == 3
    assert report.info_count == 1
    assert report.warn_count == 1
    assert report.fail_count == 1
    assert report.has_failures is True


def test_health_report_no_failures() -> None:
    report = HealthReport()
    g = HealthGroup("clean")
    g.ok("all good")
    g.info("fyi")
    report.groups.append(g)

    assert report.has_failures is False
    assert report.fail_count == 0
    assert report.warn_count == 0


def test_health_check_message_optional() -> None:
    check = HealthCheck(name="test", status=Status.OK)
    assert check.message is None

    check_with_msg = HealthCheck(name="test", status=Status.WARN, message="details")
    assert check_with_msg.message == "details"


def test_machine_output_serializes_the_same_health_check_facts() -> None:
    """Human and JSON renderers consume one presentation-neutral check."""
    report = HealthReport()
    group = HealthGroup("Configuration")
    group.fail("Config", "configuration did not load", hint="fix the config")
    report.groups.append(group)

    check = _first_projected_check(report)

    assert check["message"] == "configuration did not load"
    assert check["hint"] == "fix the config"
    assert "note" not in check


def test_machine_output_serializes_value_free_instance_state_fact() -> None:
    report = HealthReport(
        groups=[
            HealthGroup(
                "Database",
                [
                    HealthCheck(
                        "VM 'box' SSH identity",
                        Status.FAIL,
                        "does not match recorded identity",
                        instance_state=InstanceStateHealthFact(
                            fact_type=InstanceStateHealthFactType.LIFECYCLE_COMPARISON,
                            instance_kind="vm",
                            instance_name="box",
                            record_type="applied-state",
                            record_key="ssh-identity",
                            payload_version=1,
                            recorded_at="2026-08-29T12:00:00Z",
                            comparison="drift",
                            owner_exists=True,
                        ),
                    )
                ],
            )
        ]
    )

    fact = cast("dict[str, object]", _first_projected_check(report)["instance_state"])

    assert fact == {
        "fact_type": "lifecycle-comparison",
        "instance_kind": "vm",
        "instance_name": "box",
        "record_type": "applied-state",
        "record_key": "ssh-identity",
        "payload_version": 1,
        "recorded_at": "2026-08-29T12:00:00Z",
        "comparison": "drift",
        "owner_exists": True,
    }


def _resolution_preview(result: AggregatePreview) -> ResolutionPreview:
    if isinstance(result, AggregateNoCandidate):
        return ResolutionPreview("token", result, None, None, ())
    return ResolutionPreview(
        "token",
        result,
        "source",
        None,
        (SourcePreviewAttempt("source", None, result),),
    )


@pytest.mark.parametrize(
    ("result", "expected"),
    [
        (PreviewAvailable(), Status.OK),
        (PreviewMissing(), Status.WARN),
        (PreviewIndeterminate(IndeterminateReason.OPERATOR_INPUT_REQUIRED), Status.OK),
        (PreviewIndeterminate(IndeterminateReason.OPERATOR_IMPACT_LIMITED), Status.INFO),
        (PreviewBlocked(BlockReason.TTY_UNAVAILABLE), Status.WARN),
        (PreviewFailed(FailureReason.EXTERNAL), Status.FAIL),
        (AggregateNoCandidate(), Status.WARN),
    ],
)
def test_secret_check_classifies_every_preview_variant(
    result: AggregatePreview,
    expected: Status,
) -> None:
    preview = _resolution_preview(result)

    check = _secret_check("token", preview)

    assert check.status is expected
    assert check.secret_preview is preview
    assert (check.hint is None) is isinstance(result, PreviewIndeterminate)


def test_config_exception_becomes_one_shared_health_fact(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    from agentworks import config, doctor
    from agentworks.errors import ConfigError

    marker = "secret://credentials/production"
    config_path = tmp_path / "config.toml"
    config_path.write_text("[operator]\n")
    monkeypatch.setattr(config, "CONFIG_PATH", config_path)

    def fail_load_config(**_kwargs: object):
        raise ConfigError(f"backend rejected {marker}", hint=f"fix {marker}")

    monkeypatch.setattr(config, "load_config", fail_load_config)

    config_group, _config, _registry = doctor._check_config()
    report = HealthReport(groups=[config_group])
    rendered = health_report_data(report)

    groups = cast("list[dict[str, object]]", rendered["groups"])
    checks = cast("list[dict[str, object]]", groups[0]["checks"])
    config_check = next(check for check in checks if check["name"] == "Config")
    assert config_check["message"] == f"backend rejected {marker}"
    assert config_check["hint"] == f"fix {marker}"


def test_fresh_init_shaped_config_reaches_doctors_own_ssh_key_checks(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A fresh-init-shaped config (valid ``[operator]`` section, but
    pointing at SSH key paths that do not exist) must load rather than
    abort, so doctor's own purpose-built SSH-key checks run. Those
    checks are strictly better than the generic missing-file issue the
    loader itself records: they also cover readability and (for the
    private key) permissions.

    Before this class of issue was workload-gated, the ``ConfigError``
    load_config raised aborted the whole load, so ``_check_config``
    returned ``config=None`` before ever reaching ``_check_ssh_key``,
    and the report's Configuration group carried only the generic
    ``Config`` failure. Structural, not wording: this checks which named
    checks exist and their status, not any message text.
    """
    from agentworks import config, doctor

    config_path = tmp_path / "config.toml"
    config_path.write_text(
        f"""\
[operator]
ssh_public_key = "{(tmp_path / "id_ed25519.pub").as_posix()}"
ssh_private_key = "{(tmp_path / "id_ed25519").as_posix()}"
"""
    )
    monkeypatch.setattr(config, "CONFIG_PATH", config_path)

    config_group, loaded_config, _registry = doctor._check_config()

    assert loaded_config is not None
    checks_by_name = {check.name: check for check in config_group.checks}
    assert checks_by_name["SSH public key"].status is Status.FAIL
    assert checks_by_name["SSH private key"].status is Status.FAIL


class TestCompletionChecks:
    """Relevance-aware staleness reporting in `_check_completions`."""

    def _stamped(self, path, version: str):
        path.write_text(f"# agentworks-completion-version: {version}\n")
        return path

    def test_unavailable_shell_reports_info_not_warn(self, tmp_path, monkeypatch) -> None:
        """A stale completion file for a shell that isn't on this machine
        (e.g. zsh on Windows) should be an info note, not a warning."""
        from agentworks import doctor

        f = self._stamped(tmp_path / "_agentworks", "v-old")
        monkeypatch.setattr(doctor, "_get_completion_paths", lambda: [("zsh", [f])])
        monkeypatch.setattr(doctor, "_shell_available", lambda name: False)

        g = doctor._check_completions("v-new")

        assert len(g.checks) == 1
        assert g.checks[0].status == Status.INFO
        message = g.checks[0].message
        assert message is not None and "not found on this machine" in message

    def test_stale_available_shell_still_warns(self, tmp_path, monkeypatch) -> None:
        from agentworks import doctor

        f = self._stamped(tmp_path / "agentworks", "v-old")
        monkeypatch.setattr(doctor, "_get_completion_paths", lambda: [("bash", [f])])
        monkeypatch.setattr(doctor, "_shell_available", lambda name: True)

        g = doctor._check_completions("v-new")

        assert g.checks[0].status == Status.WARN
        message = g.checks[0].message
        assert message is not None and "stale" in message

    def test_up_to_date_available_shell_is_ok(self, tmp_path, monkeypatch) -> None:
        from agentworks import doctor

        f = self._stamped(tmp_path / "agentworks", "v-cur")
        monkeypatch.setattr(doctor, "_get_completion_paths", lambda: [("bash", [f])])
        monkeypatch.setattr(doctor, "_shell_available", lambda name: True)

        g = doctor._check_completions("v-cur")

        assert g.checks[0].status == Status.OK

    def test_shell_available_maps_powershell_to_pwsh(self, monkeypatch) -> None:
        """On systems where only `pwsh` exists (not `powershell`), the
        powershell shell should still count as available. Also pins the
        symmetric case: `powershell` on PATH without `pwsh` should also
        count (Windows-native Windows PowerShell)."""
        from agentworks import doctor

        def only(installed: str) -> Callable[[str], str]:
            def resolve(name: str) -> str:
                if name != installed:
                    raise FileNotFoundError(name)
                return f"/x/{name}"

            return resolve

        monkeypatch.setattr("agentworks.programs.resolve_program", only("pwsh"))
        assert doctor._shell_available("powershell") is True
        assert doctor._shell_available("zsh") is False

        monkeypatch.setattr("agentworks.programs.resolve_program", only("powershell"))
        assert doctor._shell_available("powershell") is True


class TestRequiredToolsOpenSSHResolver:
    """The resolver's verdict follows tailscale's PATH presence row; ssh and scp have no row of their own."""

    def test_a_supported_client_is_reported_with_its_path_and_version(self, monkeypatch) -> None:
        from agentworks import doctor
        from agentworks.execution.client import SSHClient

        monkeypatch.setattr("agentworks.programs.resolve_program", lambda name: f"/usr/bin/{name}")
        monkeypatch.setattr("agentworks.execution.resolve_ssh", lambda: SSHClient("/opt/ssh/bin/ssh", (9, 9)))

        group = doctor._check_required_tools()

        assert [c.name for c in group.checks] == ["tailscale", "OpenSSH client"]
        verdict = group.checks[-1]
        assert verdict.status is Status.OK
        assert "/opt/ssh/bin/ssh" in (verdict.message or "")
        assert "9.9" in (verdict.message or "")

    def test_a_refusal_fails_the_row_and_carries_the_install_guidance(self, monkeypatch) -> None:
        from agentworks import doctor
        from agentworks.execution.errors import ClientUnsupported

        def refuse() -> None:
            raise ClientUnsupported("no supported OpenSSH client:\n  /usr/bin/ssh: OpenSSH 8.4 is too old")

        monkeypatch.setattr("agentworks.programs.resolve_program", lambda name: f"/usr/bin/{name}")
        monkeypatch.setattr("agentworks.execution.resolve_ssh", refuse)

        group = doctor._check_required_tools()

        verdict = group.checks[-1]
        assert verdict.status is Status.FAIL
        assert "/usr/bin/ssh" in (verdict.hint or "")
        # The presence row is independent of the verdict.
        assert group.checks[0].status is Status.OK

    def test_a_missing_tailscale_still_fails_its_presence_row(self, monkeypatch) -> None:
        from agentworks import doctor
        from agentworks.execution.errors import ClientUnsupported

        def refuse() -> None:
            raise ClientUnsupported("no supported OpenSSH client:\n  no OpenSSH client was found")

        def missing(name: str) -> str:
            raise FileNotFoundError(name)

        monkeypatch.setattr("agentworks.programs.resolve_program", missing)
        monkeypatch.setattr("agentworks.execution.resolve_ssh", refuse)

        group = doctor._check_required_tools()

        assert [c.status for c in group.checks] == [Status.FAIL] * 2


# These probes share the operator config and database, so one worker owns them.
@pytest.mark.xdist_group(name="doctor-environment")
@pytest.mark.integration
def test_run_checks_returns_report() -> None:
    """Smoke test: run_checks returns a valid HealthReport with expected groups.

    Marked as integration because it probes the real environment (filesystem,
    subprocesses, database).
    """
    from agentworks.doctor import run_checks

    report = run_checks(tty_access=TtyInteractionAccess.UNAVAILABLE)

    assert isinstance(report, HealthReport)
    assert len(report.groups) >= 5  # python, tools, platforms, tailscale, config, db, completions

    group_names = [g.name for g in report.groups]
    assert "Python" in group_names
    assert "Required tools" in group_names
    assert "VM platforms" in group_names
    assert "Database" in group_names


def test_run_checks_rejects_non_exact_tty_access_before_health_work() -> None:
    from agentworks.doctor import run_checks
    from agentworks.errors import StateError

    with pytest.raises(StateError):
        run_checks(tty_access=cast("Any", "unavailable"))


@pytest.mark.xdist_group(name="doctor-environment")
@pytest.mark.integration
def test_run_checks_group_order_and_config_failure_placeholder(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Group order is a presentation choice decoupled from which checks
    need config: with config/registry unavailable, the report keeps its shape;
    the registry-dependent groups (VM platforms, VM sites, Secret backends,
    Secret sources, Secrets) each retain their presentation slot around the
    Configuration group that explains the failure and render a skipped pointer;
    silent absence would read as "no sites"/"no secret sources"/"no secrets".
    Every config-free group also renders in presentation order. VM platforms
    and Secret backends now read stored readiness off the graph (R11), so they
    too need the registry and skip cleanly in degraded mode. Integration for
    the same reason as the smoke test above: the config-free groups probe the
    real environment.
    """
    from agentworks import doctor

    failed = doctor.HealthGroup("Configuration")
    failed.fail("Config", "did not load")
    monkeypatch.setattr(doctor, "_check_config", lambda: (failed, None, None))

    report = doctor.run_checks(tty_access=TtyInteractionAccess.UNAVAILABLE)

    assert [g.name for g in report.groups] == [
        "System",
        "Python",
        "Required tools",
        "Tailscale",
        "System plugins",
        "VM platforms",
        "VM sites",
        "Configuration",
        "Secret backends",
        "Secret sources",
        "Secrets",
        "Database",
    ]
    for group_name in (
        "VM platforms",
        "System plugins",
        "VM sites",
        "Secret backends",
        "Secrets",
    ):
        placeholder = next(g for g in report.groups if g.name == group_name).checks
        assert len(placeholder) == 1, group_name
        assert placeholder[0].status is doctor.Status.INFO, group_name
        message = placeholder[0].message or ""
        assert "skipped" in message, group_name
        assert "Configuration" in message, group_name

    source_placeholder = next(g for g in report.groups if g.name == "Secret sources")
    assert source_placeholder.checks == [
        doctor.HealthCheck(
            name="Declared sources",
            status=doctor.Status.INFO,
            message="skipped (config or manifests unavailable; see the Configuration group)",
            hint=None,
        )
    ]


@pytest.mark.xdist_group(name="doctor-environment")
@pytest.mark.integration
def test_run_checks_secrets_group_skips_not_vanishes_when_config_broken(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression for #253: when config/manifests are unavailable, the
    Secrets group must render an explicit skipped-with-reason line rather
    than vanishing from the report entirely, matching the VM sites group.
    """
    from agentworks import doctor

    failed = doctor.HealthGroup("Configuration")
    failed.fail("Manifest", "kind: not-a-real-kind")
    monkeypatch.setattr(doctor, "_check_config", lambda: (failed, None, None))

    report = doctor.run_checks(tty_access=TtyInteractionAccess.UNAVAILABLE)

    secrets = next(g for g in report.groups if g.name == "Secrets")
    vm_sites = next(g for g in report.groups if g.name == "VM sites")
    # Secrets follows the VM sites skip pattern exactly.
    assert len(secrets.checks) == 1
    assert secrets.checks[0].status is doctor.Status.INFO
    assert secrets.checks[0].message == vm_sites.checks[0].message


def test_secret_check_names_the_selected_provider_item() -> None:
    selected = PreviewAvailable("agent--build-bot--20261211")
    preview = ResolutionPreview(
        "token", selected, "work-kv", "tags agent=build-bot", (SourcePreviewAttempt("work-kv", None, selected),)
    )

    check = _secret_check("token", preview)

    assert check.status is Status.OK
    assert check.message is not None
    assert "agent--build-bot--20261211" in check.message
