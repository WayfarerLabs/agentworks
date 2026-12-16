"""Declared files: the ``files`` tables of the VM, admin, agent and workspace declarations.

``entry`` holds the declaration model, its edges and each entry's fixed mode,
``paths`` the key rules each scope checks at load, ``record`` the codec of the
applied set a scope records in its ``files`` slice, ``prepare`` the plan,
source capture and redactions a command prepares before its lock, ``places``
where each scope's files land and the places its keys may not reach,
``apply`` the step that applies them under the lock, ``permissions`` the
permissions that step assumes and the warnings it gives, and ``inspection`` the
describe comparison and the pending-change warning. Kept apart from
``execution.files``, the guest file client that writes them.
"""
