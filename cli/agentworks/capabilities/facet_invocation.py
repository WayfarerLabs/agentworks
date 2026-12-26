"""What core hands a setup facet operation (vm, user, workspace), whichever capability kind implements it."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from agentworks import output
from agentworks.owner_setup.outcomes import Redactor

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from agentworks.db import VMRow
    from agentworks.execution.access import VMAccess
    from agentworks.execution.files import Files


@dataclass(frozen=True, kw_only=True)
class FacetInvocation:
    """Core supplies execution, the scope's environment, and the activation's own secrets.

    ``access`` runs requests as the identity being set up (the admin for VM,
    admin and workspace setup, the agent for its own), and ``files`` is that
    access's file operations under setup's per-request bound; use it for
    every file operation. Report an entry that cannot converge without
    failing unrelated setup entries; core retains incomplete evidence and
    reports the owning repair operation.

    ``secrets`` holds only this activation's own config secrets.
    ``redactor`` redacts every secret the operation resolved or its log
    registered, ``secrets`` always among them, without exposing the values:
    sanitize any guest text an error or warning quotes with it
    (``probe_native`` takes it).

    ``reserved`` holds the absolute paths of the owner's declared files,
    which its files step has already written when setup runs. Leave them
    alone: the operator declared their content, and nothing repairs one
    before the owner's next setup. A session launch has none.
    """

    vm: VMRow
    access: VMAccess
    files: Files
    report_incomplete: Callable[[str], None] = field(default=output.warn, repr=False)
    environment: Mapping[str, str] = field(default_factory=dict, repr=False)
    secrets: Mapping[str, str] = field(default_factory=dict, repr=False)
    redactor: Redactor = field(default_factory=Redactor, repr=False, compare=False)
    reserved: frozenset[str] = field(default_factory=frozenset, repr=False)

    def __post_init__(self) -> None:
        # Narrowing ``secrets`` for an activation never narrows what is redacted.
        object.__setattr__(self, "redactor", self.redactor.including(self.secrets.values()))

    def request_environment(self, local: Mapping[str, str] | None = None) -> dict[str, str]:
        """The ``env`` for a request: this invocation's ``environment``, with ``local`` added over it.

        ``AGENTWORKS_*`` names carry core's identity values, so ``local`` can
        neither override nor add one: each keeps core's value or is absent.
        """
        overrides = {name: value for name, value in (local or {}).items() if not name.startswith("AGENTWORKS_")}
        return {**self.environment, **overrides}
