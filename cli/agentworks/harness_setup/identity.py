"""Native setup placement identity shared by dispatch and ownership checks."""

from __future__ import annotations

import hashlib
import json
from typing import TYPE_CHECKING

from agentworks.errors import AgentworksError, StateError
from agentworks.execution.requests import Command
from agentworks.harness_setup.outcomes import sanitize_setup_error

if TYPE_CHECKING:
    from agentworks.db import VMRow
    from agentworks.execution.access import VMAccess


def destination_id(vm: VMRow, access: VMAccess, *, location: str | None = None, username: str | None = None) -> str:
    """Fingerprint actual native placement and its owning VM generation.

    Native filesystem identity distinguishes a recreated user home or workspace.
    This contains no env or resolved secret values and performs only probes.
    """

    def observe(argv: tuple[str, ...]) -> str:
        try:
            result = access.run(Command(argv, deadline=15))
            status = result.require_completed(access.vm_name)
        except AgentworksError as error:
            sanitize_setup_error(error)
            raise
        value = result.stdout.decode("utf-8", "replace").strip() if status == 0 else ""
        if not value or "\n" in value:
            raise StateError(
                "native setup could not establish the destination identity",
                hint="Check the VM identity file and the destination directory, then retry this operation.",
            )
        return value

    machine = observe(("cat", "/etc/machine-id"))
    directory = None
    if location is not None:
        directory = observe(("stat", "-Lc", "%d:%i:%u", "--", location))
    payload = (vm.name, vm.site, vm.created_at, vm.platform_metadata, machine, username, location, directory)
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
