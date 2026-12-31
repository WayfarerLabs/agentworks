"""Bridges between an owner's setup plan and the harness inputs many tests build or read."""

from __future__ import annotations

from typing import TYPE_CHECKING

from agentworks.env.applied import EnvScopes, ScopeTable
from agentworks.owner_setup.lifecycle import OwnerSetupPlan

if TYPE_CHECKING:
    from agentworks.harness_setup.inputs import SetupInputs


def harness_plan(inputs: SetupInputs) -> OwnerSetupPlan:
    """A plan that runs only these harness inputs, for a test that built them directly over a VM without ``env``."""
    assert inputs.component != "session"
    scopes = None if inputs.kind == "vm" else EnvScopes(vm=ScopeTable({}))
    return OwnerSetupPlan(inputs.kind, inputs.name, inputs.component, None, inputs, scopes)


def harness_inputs(plan: OwnerSetupPlan | None) -> SetupInputs:
    """The harness part of a prepared plan, which the test expects to exist."""
    assert plan is not None and plan.harness is not None
    return plan.harness
