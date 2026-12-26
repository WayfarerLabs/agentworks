"""The env that features emitted for live owners, read from their feature setup records.

Both the ``SecretTarget`` a command collects secrets with and its
``compose_env`` call take these layers. VM and agent shell and exec, which
compose under no lock, give both the same read. Sessions and consoles read
again to compose, and refuse a record that changed in between: in their
check under the lock, or by the conflict ``compose_env`` raises. A target
keeps the layers apart from its authored tables, which alone feed
declaration hashes and placeholder validation.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from agentworks.env.merge import EmittedEnv

if TYPE_CHECKING:
    from collections.abc import Mapping

    from agentworks.db import Database
    from agentworks.db.instance_state import InstanceKind
    from agentworks.env.merge import EmittedScope, EmittedValue
    from agentworks.feature_setup.model import FeatureComponent, FeatureRecord


def emitted_scope_env(
    db: Database, kind: InstanceKind, name: str, component: FeatureComponent
) -> dict[str, EmittedValue]:
    """What one owner component's features emitted, later in declaration order winning."""
    from agentworks.feature_setup.state import read_feature_setup

    return read_feature_setup(db, kind, name).emitted_env(component)


def emitters(
    db: Database, *, vm: str, workspace: str | None = None, agent: str | None
) -> dict[EmittedScope, dict[str, FeatureRecord]]:
    """Per emitted layer of a shell, the record whose value wins for each env name.

    The shell is on ``vm``, in ``workspace`` when given, as ``agent`` or
    with ``None`` as the admin. An owner whose slice this release cannot
    read raises a ``StateError`` naming it: a site that composes fails
    closed instead of running without env the owner's setup relies on.
    """
    from agentworks.feature_setup.state import read_feature_setup

    on_vm = read_feature_setup(db, "vm", vm)
    return {
        "vm": on_vm.emitters("vm"),
        "workspace": {} if workspace is None else read_feature_setup(db, "workspace", workspace).emitters("workspace"),
        "user": on_vm.emitters("admin") if agent is None else read_feature_setup(db, "agent", agent).emitters("agent"),
    }


def emitted_layers(
    found: Mapping[EmittedScope, Mapping[str, FeatureRecord]],
    *,
    vm: str,
    workspace: str | None = None,
    agent: str | None,
) -> EmittedEnv:
    """The layers :func:`compose_env` takes, from what :func:`emitters` found for the same shell."""
    owners: dict[EmittedScope, tuple[str, str]] = {
        "vm": ("vm", vm),
        "user": ("vm", vm) if agent is None else ("agent", agent),
    }
    if workspace is not None:
        owners["workspace"] = ("workspace", workspace)
    layers: dict[EmittedScope, dict[str, EmittedValue]] = {
        scope: {name: record.emitted_env[name] for name, record in winners.items()} for scope, winners in found.items()
    }
    return EmittedEnv(**layers, owners=owners)


def emitted_env(db: Database, *, vm: str, workspace: str | None = None, agent: str | None) -> EmittedEnv:
    """The emitted layers for the shell :func:`emitters` describes."""
    found = emitters(db, vm=vm, workspace=workspace, agent=agent)
    return emitted_layers(found, vm=vm, workspace=workspace, agent=agent)
