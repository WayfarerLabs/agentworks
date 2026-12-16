"""Declared files: the ``files`` tables of the VM, admin, agent and workspace declarations.

``entry`` holds the declaration model and its edges, ``paths`` the key rules
each scope checks at load, and ``record`` the codec of the applied set a scope
records in its ``files`` slice. Kept apart from ``execution.files``, the guest
file client that writes them.
"""
