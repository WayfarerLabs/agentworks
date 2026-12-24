"""What core setup writes in a workspace, as paths relative to its root.

A declared workspace file may not be, hold, or lie inside any path in
:data:`SETUP_WRITTEN` (``declared_files.paths``). This module imports nothing.
"""

SETUP_WRITTEN = (".git/config", ".git/info/exclude")
"""Every path core setup rewrites in a workspace without consulting a ``files`` record.

The clone's ``.git/config`` takes its Git identity at create and at every
repair (``workspaces.backends.vm``, ``workspaces.manager.repair``), and its
``.git/info/exclude`` takes the artifact exclusions at create and again at
rehome (``artifacts.git_excludes``, ``harness_setup.cleanup``). Both are
written through Git, so no writer names them. Other paths under ``.git``
stay allowed. A path a later change starts rewriting belongs here.
"""
