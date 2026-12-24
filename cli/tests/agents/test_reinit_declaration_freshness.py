"""Fresh selected declarations fence actual reinit authority and cached values."""

from __future__ import annotations

from dataclasses import replace
from threading import Barrier, Event, Thread, get_ident
from typing import TYPE_CHECKING

import pytest

from agentworks.agents import initializer, manager
from agentworks.agents.manager import _reinit_batch
from agentworks.agents.manager._reinit import prepare_candidate
from agentworks.capabilities.secret_backend.env_var import _EnvVarClient
from agentworks.errors import StateError
from agentworks.orchestration.batch import dispatch as original_dispatch
from agentworks.plugins.proxmox.platform import ProxmoxPlatform
from agentworks.resources.graph import Readiness
from tests.agents.test_reinit_batch import REFUSE
from tests.agents.test_reinit_batch import config as config
from tests.agents.test_reinit_batch import fleet as fleet
from tests.agents.test_reinit_batch import outcomes as outcomes
from tests.conftest import ManifestDoc, write_manifests
from tests.declared_files._apply_support import applying_no_files
from tests.orchestrated_fixtures import proxmox_site

pytestmark = pytest.mark.windows

if TYPE_CHECKING:
    from collections.abc import Callable

    from agentworks.config import Config


@pytest.fixture
def declarations(config):
    docs = [
        proxmox_site(),
        ManifestDoc("git-credential", "gh", {"provider": {"name": "github", "source": {"mode": "secret"}}}),
        ManifestDoc("agent-template", "default", {"git_credentials": ["gh"]}),
        ManifestDoc("admin-template", "default", {"git_force_safe_directory": False}),
        ManifestDoc("agent-template", "unrelated", {"shell": "bash"}),
    ]
    write_manifests(config.source_path.parent, *docs)
    return docs


def _edit(config: Config, docs: list[ManifestDoc], kind: str, name: str, **changes: object) -> None:
    changed = [
        replace(doc, spec={**doc.spec, **changes}) if (doc.kind, doc.name) == (kind, name) else doc for doc in docs
    ]
    write_manifests(config.source_path.parent, *changed)


def _after_common(monkeypatch: pytest.MonkeyPatch, change: Callable[[], None]) -> None:
    def dispatch(*args, **kwargs):
        change()
        return original_dispatch(*args, **kwargs)

    monkeypatch.setattr(_reinit_batch, "dispatch", dispatch)


@pytest.mark.parametrize("edit", ["admin", "endpoint", "tls"])
def test_selected_declaration_drift_refuses_before_worker_provider_or_guest_io(
    db, config, fleet, declarations, monkeypatch, outcomes, edit
):
    from agentworks.vms import manager as vms

    caller = get_ident()
    prepare = vms.prepare_vm_runtime
    observed, apis, effects = [], [], []

    def provider(*args, **kwargs):
        observed.append(get_ident())
        assert get_ident() == caller, "changed declarations reached worker provider preparation"
        return prepare(*args, **kwargs)

    def api(*args):
        apis.append(True)
        raise StateError("unexpected API construction")

    def change():
        if edit == "admin":
            _edit(config, declarations, "admin-template", "default", git_force_safe_directory=True)
        else:
            site = dict(declarations[0].spec["platform"])
            site.update({"api_url": "https://other:8006"} if edit == "endpoint" else {"verify_ssl": False})
            _edit(config, declarations, "vm-site", "proxmox", platform=site)

    monkeypatch.setattr(vms, "prepare_vm_runtime", provider)
    monkeypatch.setattr(ProxmoxPlatform, "_build_api", api)
    monkeypatch.setattr(initializer, "create_agent_on_vm", applying_no_files(lambda *a, **kw: effects.append(True)))
    _after_common(monkeypatch, change)
    with pytest.raises(StateError):
        manager.reinit_agents(db, config, names=["first"], jobs=1, yes=True, interaction=REFUSE)
    assert observed == [caller] and not apis and not effects
    assert outcomes[0].status == "failed" and outcomes[0].log_path is None


def test_fresh_held_comparison_refuses_edit_during_actual_native_acquisition(
    db, config, fleet, declarations, monkeypatch, outcomes
):
    from agentworks.native_locks import EntityKind, _sets
    from agentworks.vms import manager as vms

    caller = get_ident()
    acquiring, changed = Event(), Event()
    errors, provider_calls, effects = [], [], []
    open_entity, prepare = _sets._open_entity_lock, vms.prepare_vm_runtime

    def edit():
        try:
            assert acquiring.wait(10)
            _edit(config, declarations, "admin-template", "default", git_force_safe_directory=True)
        except BaseException as error:
            errors.append(error)
        finally:
            changed.set()

    def open_lock(path, entity):
        handle = open_entity(path, entity)
        if get_ident() != caller and entity.kind is EntityKind.ACCOUNT:
            acquiring.set()
            assert changed.wait(10)
        return handle

    def provider(*args, **kwargs):
        provider_calls.append(get_ident())
        assert get_ident() == caller
        return prepare(*args, **kwargs)

    editor = Thread(target=edit)
    editor.start()
    monkeypatch.setattr(_sets, "_open_entity_lock", open_lock)
    monkeypatch.setattr(vms, "prepare_vm_runtime", provider)
    monkeypatch.setattr(initializer, "create_agent_on_vm", applying_no_files(lambda *a, **kw: effects.append(True)))
    try:
        with pytest.raises(StateError):
            manager.reinit_agents(db, config, names=["first"], jobs=1, yes=True, interaction=REFUSE)
    finally:
        changed.set()
        editor.join(timeout=10)
    assert acquiring.is_set() and not errors and not editor.is_alive()
    assert provider_calls == [caller] and not effects and outcomes[0].status == "failed"


@pytest.mark.parametrize("ordinary", [True, False])
def test_terminal_declaration_drift_preserves_completed_effect_but_never_reports_success(
    db, config, fleet, declarations, monkeypatch, outcomes, ordinary
):
    effects = []

    def apply(*args, **kwargs):
        effects.append(kwargs["agent_name"])
        _edit(config, declarations, "admin-template", "default", git_force_safe_directory=True)

    monkeypatch.setattr(initializer, "create_agent_on_vm", applying_no_files(apply))
    with pytest.raises(StateError):
        if ordinary:
            manager.reinit_agent(db, config, name="first", spec='{"shell":"bash"}', interaction=REFUSE)
        else:
            manager.reinit_agents(db, config, names=["first"], jobs=1, yes=True, interaction=REFUSE)
    assert effects == ["first"] and db.get_agent("first") is not None
    if ordinary:
        assert db.instance_state.get_desired_overlay("agent", "first") is not None
    else:
        assert outcomes[0].status == "failed" and outcomes[0].log_path is not None


@pytest.mark.parametrize("edit", ["parent", "add", "remove"])
def test_composition_and_dependency_edits_refuse_while_unrelated_resource_is_not_a_dependency(
    db, config, fleet, declarations, monkeypatch, outcomes, edit
):
    declarations.append(ManifestDoc("agent-template", "parent", {"shell": "bash"}))
    declarations[2] = replace(declarations[2], spec={"inherits": ["parent"], "git_credentials": ["gh"], "shell": "zsh"})
    write_manifests(config.source_path.parent, *declarations)
    effects = []

    def change():
        if edit == "parent":
            # The child overrides this field; selected ancestry remains a
            # conservative input even when the effective child is unchanged.
            _edit(config, declarations, "agent-template", "parent", shell="dash")
        elif edit == "add":
            _edit(config, declarations, "agent-template", "default", env={"ADDED": {"secret": "new-dependency"}})
        else:
            _edit(config, declarations, "agent-template", "default", git_credentials=[])

    monkeypatch.setattr(initializer, "create_agent_on_vm", applying_no_files(lambda *a, **kw: effects.append(True)))
    _after_common(monkeypatch, change)
    with pytest.raises(StateError):
        manager.reinit_agents(db, config, names=["first"], jobs=1, yes=True, interaction=REFUSE)
    assert not effects and outcomes[0].status == "failed" and outcomes[0].log_path is None


@pytest.mark.parametrize("edit", ["unrelated", "metadata"])
def test_unrelated_valid_or_presentation_edits_do_not_refuse_target(
    db, config, fleet, declarations, monkeypatch, outcomes, edit
):
    effects = []

    def change():
        if edit == "unrelated":
            _edit(config, declarations, "agent-template", "unrelated", shell="zsh")
        else:
            write_manifests(
                config.source_path.parent,
                *(replace(doc, description="Changed metadata") for doc in reversed(declarations)),
            )

    _after_common(monkeypatch, change)
    monkeypatch.setattr(
        initializer, "create_agent_on_vm", applying_no_files(lambda *a, **kw: effects.append(kw["agent_name"]))
    )
    manager.reinit_agents(db, config, names=["first"], jobs=1, yes=True, interaction=REFUSE)
    assert effects == ["first"] and outcomes[0].status == "success"


def test_ordinary_held_guard_refuses_drift_after_resolution_and_retains_accepted_intent(
    db, config, fleet, declarations, monkeypatch
):
    from agentworks.secrets.resolver import Resolver

    resolve = Resolver.resolve
    effects = []

    def boundary(resolver):
        resolve(resolver)
        _edit(config, declarations, "admin-template", "default", git_force_safe_directory=True)

    monkeypatch.setattr(Resolver, "resolve", boundary)
    monkeypatch.setattr(initializer, "create_agent_on_vm", applying_no_files(lambda *a, **kw: effects.append(True)))
    with pytest.raises(StateError):
        manager.reinit_agent(db, config, name="first", spec='{"shell":"bash"}', interaction=REFUSE)
    assert not effects and db.instance_state.get_desired_overlay("agent", "first") is not None


def test_candidate_registry_inputs_are_coherent_and_only_structural_capture_omits_host_checks(
    db, config, fleet, declarations, monkeypatch
):
    from agentworks.bootstrap import load_request_registry
    from agentworks.secrets.resolver import Resolver
    from agentworks.vms import manager as vms

    builds, probes = [], []
    current_probe = True

    def build(settings, manifests=None, **kwargs):
        nonlocal current_probe
        current_probe = kwargs.get("probe_host_readiness", True)
        builds.append((manifests, current_probe))
        registry = load_request_registry(settings, manifests, **kwargs)
        if len(builds) == 1:
            _edit(config, declarations, "admin-template", "default", git_force_safe_directory=True)
        return registry

    def host(cls, settings):
        probes.append(current_probe)
        return Readiness.ready()

    monkeypatch.setattr("agentworks.bootstrap.load_request_registry", build)
    monkeypatch.setattr(ProxmoxPlatform, "not_ready", classmethod(host))
    monkeypatch.setattr(Resolver, "resolve", lambda *a: pytest.fail("candidate resolved sources"))
    monkeypatch.setattr(Resolver, "resolve_gate", lambda *a: pytest.fail("candidate resolved provider values"))
    monkeypatch.setattr(vms, "prepare_vm_runtime", lambda *a, **kw: pytest.fail("candidate prepared provider"))
    monkeypatch.setattr(vms, "activate_vm_runtime", lambda *a: pytest.fail("candidate activated VM"))
    monkeypatch.setattr(
        initializer, "create_agent_on_vm", applying_no_files(lambda *a, **kw: pytest.fail("candidate used guest"))
    )
    monkeypatch.setattr("agentworks.output.confirm", lambda *a: pytest.fail("candidate prompted"))
    before = db._conn.total_changes
    candidate = prepare_candidate(db, config, name="first")
    assert [enabled for _, enabled in builds] == [True, True, False]
    assert builds[0][0] is not None and all(manifests is builds[0][0] for manifests, _ in builds)
    assert probes and all(probes)
    assert candidate.registry.lookup("admin-template", "default").git_force_safe_directory is False
    fresh = prepare_candidate(db, config, name="first")
    assert fresh.registry.lookup("admin-template", "default").git_force_safe_directory is True
    assert candidate.declaration_inputs != fresh.declaration_inputs
    assert db._conn.total_changes == before


def test_batch_resolver_and_candidates_share_one_manifest_set_but_workers_load_fresh_ones(
    db, config, fleet, declarations, monkeypatch, outcomes
):
    from agentworks.bootstrap import load_request_registry

    caller = get_ident()
    builds = []
    reads: list[str] = []
    both = Barrier(2)
    source = _EnvVarClient.resolve

    def build(settings, manifests=None, **kwargs):
        builds.append((get_ident(), manifests))
        return load_request_registry(settings, manifests, **kwargs)

    def read(client, requests):
        reads.extend(request.name for request in requests)
        return source(client, requests)

    monkeypatch.setattr("agentworks.bootstrap.load_request_registry", build)
    monkeypatch.setattr(_EnvVarClient, "resolve", read)
    monkeypatch.setattr(initializer, "create_agent_on_vm", applying_no_files(lambda *a, **kw: both.wait(timeout=10)))
    manager.reinit_agents(db, config, names=["first", "second"], jobs=2, yes=True, interaction=REFUSE)
    common = [manifests for thread, manifests in builds if thread == caller]
    assert len(common) == 7 and common[0] is not None and all(manifests is common[0] for manifests in common)
    workers = {thread for thread, _ in builds if thread != caller}
    assert len(workers) == 2
    own_sets = []
    for worker in workers:
        sets = [manifests for thread, manifests in builds if thread == worker and manifests is not None]
        assert len(sets) == 3 and all(manifests is sets[0] for manifests in sets)
        assert sets[0] is not common[0]
        own_sets.append(sets[0])
    assert own_sets[0] is not own_sets[1]
    assert sorted(reads) == ["git-token-gh", "proxmox-token"]
    assert all(result.status == "success" for result in outcomes)


def test_structural_inputs_do_not_follow_changes_to_normal_host_readiness(db, config, fleet, declarations, monkeypatch):
    available = True
    probes = []

    def readiness(cls, settings):
        probes.append(available)
        return Readiness.ready() if available else Readiness.blocked("host tool absent")

    monkeypatch.setattr(ProxmoxPlatform, "not_ready", classmethod(readiness))
    before = prepare_candidate(db, config, name="first")
    available = False
    after = prepare_candidate(db, config, name="first")
    assert probes and True in probes and False in probes
    assert before.registry.graph.is_ready("vm-site", "proxmox")
    assert not after.registry.graph.is_ready("vm-site", "proxmox")
    assert before.declaration_inputs == after.declaration_inputs
