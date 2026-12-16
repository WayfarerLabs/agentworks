"""What Agentworks keeps and writes in an account's home, the admin's or an agent's, as paths relative to it.

A dotfiles destination may not be, hold, or lie inside any path in
:data:`MANAGED` (``sources.normalize_destination``), since replacing it would
replace what Agentworks put there. A declared account file may not be, hold,
or lie inside any path in :data:`SETUP_WRITTEN` (``declared_files.paths``).
This module imports nothing, so any writer can use it.
"""

AGENTWORKS_PROFILE = ".agentworks-profile.sh"
"""The login profile fragment (``vms.initializer.shell_env``)."""

AGENTWORKS_RC = ".agentworks-rc.sh"
"""The interactive rc fragment (``vms.initializer.shell_env``)."""

SSH_DIR = ".ssh"
"""The directory of ``authorized_keys`` (``vms.initializer.ssh_keys``)."""

AGENTWORKS_STATE_DIR = ".agentworks"
"""Agentworks' own state directory: the git credential state, and integrations' own files under ``<integration>/``."""

GIT_CREDENTIAL_STATE_DIR = AGENTWORKS_STATE_DIR
"""The directory of the git credential state (``git_credentials``), rendered into its scripts and config.

Its include path is deployed into every account's ``~/.gitconfig``, so
changing it means retiring the old include as well, as
``git_credentials.reconcile`` retires the paths of earlier layouts.
"""

AGENTWORKS_ARTIFACTS = ".agentworks-artifacts"
"""The directory of user and session artifacts (``artifacts.session``, ``harness_integration.shell``)."""

MISE_CONFIG_DIR = ".config/mise"
"""The directory of the mise config and lockfile (``vms.initializer.mise``).

Not in :data:`MANAGED`: dotfiles may own or override the mise config. For
the admin and every agent alike, initialization writes the config before the
dotfiles sync and fetches the lockfile and installs after it
(``docs/guides/mise.md``).
"""

MISE_CONFIG = f"{MISE_CONFIG_DIR}/config.toml"
"""The mise config initialization writes from ``mise_packages`` (``vms.initializer.mise``)."""

MISE_LOCKFILE = f"{MISE_CONFIG_DIR}/mise.lock"
"""Where initialization publishes the account's ``mise_lockfile`` (``vms.initializer.mise``)."""

PROFILE_FILE = ".profile"
"""A login profile that sources :data:`AGENTWORKS_PROFILE` (``vms.initializer.shell_env.source_files``)."""

BASHRC_FILE = ".bashrc"
"""bash's rc file, which sources both Agentworks fragments."""

ZPROFILE_FILE = ".zprofile"
"""zsh's login profile, which sources :data:`AGENTWORKS_PROFILE` for a zsh account."""

ZSHRC_FILE = ".zshrc"
"""zsh's rc file, which sources :data:`AGENTWORKS_RC` for a zsh account."""

BASH_PROFILE_FILE = ".bash_profile"
"""A bash login profile that gets the profile source line only where it already exists."""

BASH_LOGIN_FILE = ".bash_login"
"""A bash login profile that gets the profile source line only where it already exists."""

GIT_GLOBAL_CONFIG = ".gitconfig"
"""The account's global Git config, which ``git config --global`` writes (``git_config``,
``git_credentials.reconcile``)."""

RELEASED_GIT_CREDENTIAL_FILES = (
    ".git-credentials",
    ".agentworks-git-cred-helper.sh",
    ".agentworks-git-scopes.gitconfig",
    ".agentworks-git-cred-warn.sh",
)
"""The files earlier releases' Git credential setup kept in the home, in this order: the store,
the helper, the scopes include and the warning script.

Credential reconciliation (``git_credentials.reconcile``) removes the last three on
every run, and the store while the released helper is registered.
"""

MANAGED = (AGENTWORKS_PROFILE, AGENTWORKS_RC, SSH_DIR, AGENTWORKS_STATE_DIR, AGENTWORKS_ARTIFACTS)
"""The paths every account's dotfiles destination may not be, hold, or lie inside."""

SETUP_WRITTEN = (
    *MANAGED,
    PROFILE_FILE,
    BASHRC_FILE,
    ZPROFILE_FILE,
    ZSHRC_FILE,
    BASH_PROFILE_FILE,
    BASH_LOGIN_FILE,
    GIT_GLOBAL_CONFIG,
    MISE_CONFIG,
    MISE_LOCKFILE,
    *RELEASED_GIT_CREDENTIAL_FILES,
)
"""Every path core setup rewrites or removes in an account's home without consulting a ``files``
record, and the trees Agentworks keeps there. A path a later change starts rewriting belongs here.

:data:`MANAGED` alone stays the dotfiles destination's rule, since dotfiles may own the rc files and the
mise config.
"""
