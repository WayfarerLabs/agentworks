"""``RealizationLog``: the record unwind reads backwards.

The minimal shared plan-state in the model, and deliberately a list,
not a Plan class: what has been realized, in order. It is
COMMAND-LOCAL, instantiated by the orchestrator at the top of its
mutation phase; it lives on no context, no node, and no global (it is
the production form of the closure locals today's rollback blocks
capture).

Rollback split: nodes contribute their own ``teardown`` op (delete
what my realizing mutation made); the orchestrator owns WHEN, via this
log: reverse realization order, best-effort, and the original error is
never masked (the caller re-raises it after the unwind; a failed
teardown only warns). Non-rollbackable windows stay pinned per command
by its orchestrator, by simply not calling :meth:`unwind` there.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from agentworks import output
from agentworks.errors import AgentworksError, UserAbort

if TYPE_CHECKING:
    from agentworks.harness_setup.outcomes import Redactor
    from agentworks.orchestration.node import CreatableNode


class RealizationLog:
    """Ordered record of realized nodes; appended on
    :meth:`mark_realized`, read backwards on :meth:`unwind`.

    ``redactor`` covers the command's resolved secrets, which a failed
    teardown's error may quote.
    """

    def __init__(self, redactor: Redactor) -> None:
        self._redactor = redactor
        self._realized: list[CreatableNode] = []

    @property
    def realized(self) -> tuple[CreatableNode, ...]:
        """The realized nodes, in realization order."""
        return tuple(self._realized)

    def mark_realized(self, node: CreatableNode) -> None:
        """Flip ``node`` to realized and record it, called by the
        orchestrator immediately after the node's bespoke realizing
        mutation succeeds. Bookkeeping only: the mutation itself is
        orchestrator choreography, already done by the time this runs.
        """
        node.mark_realized()
        self._realized.append(node)

    def unwind(self) -> None:
        """Tear down every realized node, reverse realization order.

        Best-effort with today's rollback discipline: a failed
        teardown WARNS and the unwind continues (it must never mask
        the original error the caller is about to re-raise);
        ``UserAbort`` is the exception to the exception, re-raised and
        never swallowed. Every ATTEMPTED node is dropped from the
        record whether or not its teardown succeeded: a failed
        teardown is warned about (the warning names what survived),
        never retried. Only a ``UserAbort``-interrupted node, and
        whatever realized beneath it, stays recorded for a later call.
        """
        while self._realized:
            node = self._realized[-1]
            try:
                node.teardown()
            except UserAbort:
                raise
            except Exception as exc:
                warning = f"rollback: teardown of {node.key} failed: {self._redactor.sanitize(str(exc))}"
                if isinstance(exc, AgentworksError) and exc.hint:
                    warning += f"\n{self._redactor.sanitize(exc.hint)}"
                output.warn(warning)
            self._realized.pop()
