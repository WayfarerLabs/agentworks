"""Atomic target-user reconciliation for Agentworks Git credentials."""

from __future__ import annotations

import gzip
import io
import tarfile
from typing import TYPE_CHECKING

from agentworks.errors import ExternalError
from agentworks.execution.requests import Bytes, DiscardOutput, NoInput, Script, Shell
from agentworks.vms.home_layout import GIT_CREDENTIAL_STATE_DIR, RELEASED_GIT_CREDENTIAL_FILES

if TYPE_CHECKING:
    from agentworks.execution.access import VMAccess
    from agentworks.git_credentials.state import UserCredentialState


_LAUNCHER = """#!/bin/sh
# Managed by Agentworks. Holds one credential generation for this request.
parent="$HOME/@STATE_DIR@"
root="$HOME/@STATE_DIR@/git-credentials"
if [ -L "$parent" ] || [ ! -d "$parent" ]; then
    echo "agentworks: Git credential state is unavailable; reinitialize this user" >&2
    exit 1
fi
exec 7<"$parent" || {
    echo "agentworks: Git credential state is unavailable; reinitialize this user" >&2
    exit 1
}
if ! flock -s -w 10 7; then
    echo "agentworks: Git credential state is busy; retry the Git operation" >&2
    exit 1
fi
if [ -L "$root" ] || [ ! -d "$root" ]; then
    exec 7<&-
    echo "agentworks: Git credential state is unavailable; reinitialize this user" >&2
    exit 1
fi
exec 6<"$root" || {
    exec 7<&-
    echo "agentworks: Git credential state is unavailable; reinitialize this user" >&2
    exit 1
}
if [ -L "$root/lock" ] || [ ! -f "$root/lock" ] || \
        [ "$(stat -c %h -- "$root/lock" 2>/dev/null)" != 1 ]; then
    exec 6<&- 7<&-
    echo "agentworks: Git credential state is unavailable; reinitialize this user" >&2
    exit 1
fi
exec 9<>"$root/lock" || {
    exec 6<&- 7<&-
    echo "agentworks: Git credential state is unavailable; reinitialize this user" >&2
    exit 1
}
if ! flock -s -w 10 9; then
    exec 6<&- 7<&-
    echo "agentworks: Git credential state is busy; retry the Git operation" >&2
    exit 1
fi
if [ -L "$parent" ] || [ ! "$parent" -ef /proc/self/fd/7 ] || \
        [ -L "$root" ] || [ ! "$root" -ef /proc/self/fd/6 ] || \
        [ -L "$root/lock" ] || [ ! "$root/lock" -ef /proc/self/fd/9 ] || \
        [ "$(stat -Lc %h -- /proc/self/fd/9 2>/dev/null)" != 1 ]; then
    exec 9>&- 6<&- 7<&-
    echo "agentworks: Git credential state is unavailable; reinitialize this user" >&2
    exit 1
fi
exec 6<&- 7<&-
if [ ! -x "$root/current/dispatch" ]; then
    exec 9>&-
    echo "agentworks: Git credential state is incomplete; reinitialize this user" >&2
    exit 1
fi
exec env -u BASH_ENV -u ENV -u SHELLOPTS -u BASH_XTRACEFD -u PS4 \
    "$root/current/dispatch" "$@"
""".replace("@STATE_DIR@", GIT_CREDENTIAL_STATE_DIR)


def _add_tar_directory(archive: tarfile.TarFile, name: str) -> None:
    info = tarfile.TarInfo(name)
    info.type = tarfile.DIRTYPE
    info.mode = 0o700
    info.mtime = 0
    info.uid = 0
    info.gid = 0
    archive.addfile(info)


def _add_tar_file(archive: tarfile.TarFile, name: str, content: bytes, mode: int) -> None:
    info = tarfile.TarInfo(name)
    info.size = len(content)
    info.mode = mode
    info.mtime = 0
    info.uid = 0
    info.gid = 0
    archive.addfile(info, io.BytesIO(content))


def _state_archive(state: UserCredentialState) -> bytes:
    """Return a deterministic gzip tarball for one private staged state."""
    raw = io.BytesIO()
    with (
        gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as compressed,
        tarfile.open(fileobj=compressed, mode="w") as archive,
    ):
        _add_tar_file(archive, "launch", _LAUNCHER.encode(), 0o700)
        _add_tar_directory(archive, "generation")
        _add_tar_file(archive, "generation/config.gitconfig", state.include_content.encode(), 0o600)
        _add_tar_file(archive, "generation/dispatch", state.dispatcher_script.encode(), 0o700)
        if state.stored_credential_files:
            _add_tar_directory(archive, "generation/stored")
            for relative, content in state.stored_credential_files:
                _add_tar_file(archive, f"generation/{relative}", content, 0o600)
        if state.managed_helper_files:
            _add_tar_directory(archive, "generation/helpers")
            for relative, content in state.managed_helper_files:
                _add_tar_file(archive, f"generation/{relative}", content, 0o700)
    return raw.getvalue()


def _render_home_layout(script: str) -> str:
    """``script`` with the home layout's names in place of their placeholders.

    The released credential files come from ``home_layout``, where declared
    account files are refused at them, so the two cannot drift.
    """
    store, helper, scopes, warn = RELEASED_GIT_CREDENTIAL_FILES
    for placeholder, value in (
        ("@STATE_DIR@", GIT_CREDENTIAL_STATE_DIR),
        ("@RELEASED_STORE@", store),
        ("@RELEASED_HELPER@", helper),
        ("@RELEASED_SCOPES@", scopes),
        ("@RELEASED_WARN@", warn),
    ):
        script = script.replace(placeholder, value)
    return script


_RECONCILE_SCRIPT = _render_home_layout(r"""set -Eeu
trap 'exit 29' ERR
parent="$HOME/@STATE_DIR@"
root="$HOME/@STATE_DIR@/git-credentials"
stage="$root/.stage"
current_tmp="$root/.current.new"
desired='@DESIRED@'
umask 077
if [ -L "$parent" ] || { [ -e "$parent" ] && [ ! -d "$parent" ]; }; then
    exit 20
fi
mkdir -p "$parent"
exec 7<"$parent"
if ! flock -x -w 30 7; then
    exit 21
fi
if [ -L "$parent" ] || [ ! "$parent" -ef /proc/self/fd/7 ]; then
    exec 7<&-
    exit 20
fi
if [ -L "$root" ] || { [ -e "$root" ] && [ ! -d "$root" ]; }; then
    rm -f "$root"
fi
mkdir -p "$root"
chmod 700 "$root"
exec 6<"$root"
if [ -L "$root/lock" ] || [ -d "$root/lock" ]; then
    rm -rf "$root/lock"
elif [ -e "$root/lock" ] && [ ! -f "$root/lock" ]; then
    rm -f "$root/lock"
elif [ -f "$root/lock" ] && [ "$(stat -c %h -- "$root/lock")" != 1 ]; then
    rm -f "$root/lock"
fi
if [ ! -e "$root/lock" ]; then
    : >"$root/lock"
fi
chmod u+rw "$root/lock"
exec 9<>"$root/lock"
if ! flock -x -w 30 9; then
    exec 6<&- 7<&-
    exit 22
fi
if [ -L "$parent" ] || [ ! "$parent" -ef /proc/self/fd/7 ] || \
        [ -L "$root" ] || [ ! "$root" -ef /proc/self/fd/6 ] || \
        [ -L "$root/lock" ] || [ ! "$root/lock" -ef /proc/self/fd/9 ] || \
        [ "$(stat -Lc %h -- /proc/self/fd/9 2>/dev/null)" != 1 ]; then
    exec 9>&- 6<&- 7<&-
    exit 23
fi
: > /proc/self/fd/9
chmod 600 /proc/self/fd/9
exec 6<&- 7<&-

remove_config_value() {
    key=$1
    value=$2
    if git config --global --fixed-value --unset-all "$key" "$value" >/dev/null 2>&1; then
        return 0
    else
        rc=$?
        [ "$rc" -eq 5 ] || exit 25
    fi
}

remove_owned_path() {
    owned_path=$1
    if [ -L "$owned_path" ] || [ -d "$owned_path" ]; then
        rm -rf -- "$owned_path"
    else
        rm -f -- "$owned_path"
    fi
}

# The released store is owned only when its exact Agentworks helper
# registration is present at the start of this reconciliation. Record that
# witness before cleanup because removing an absent config value succeeds.
legacy_store_owned=0
if git config --global --fixed-value --get-all credential.helper \
        '!~/@RELEASED_HELPER@' >/dev/null 2>&1; then
    legacy_store_owned=1
else
    rc=$?
    [ "$rc" -eq 1 ] || exit 25
fi

# Clean abandoned staging and disable every known Agentworks registration
# before changing material. A failure after this point leaves authentication
# absent, never an older credential newly reachable.
rm -rf "$stage" "$current_tmp"
if [ "$legacy_store_owned" -eq 1 ]; then
    remove_owned_path "$HOME/@RELEASED_STORE@"
fi
remove_owned_path "$HOME/@RELEASED_HELPER@"
remove_owned_path "$HOME/@RELEASED_SCOPES@"
remove_owned_path "$HOME/@RELEASED_WARN@"
remove_config_value credential.helper '!~/@RELEASED_HELPER@'
remove_config_value include.path '~/@RELEASED_SCOPES@'
remove_config_value include.path '~/@STATE_DIR@/git-credentials/current/config.gitconfig'

if [ "$desired" = "empty" ]; then
    rm -rf "$root/launch" "$root/current"
    rm -rf "$root/generations" "$stage"
    exit 0
fi

# Normalize the two exact Agentworks-owned activation paths before comparing
# or replacing them. Never follow a persisted symlink outside this root, and
# never let mv reinterpret an owned directory as a destination container.
if [ -L "$root/launch" ] || [ -d "$root/launch" ]; then
    rm -rf "$root/launch"
elif [ -e "$root/launch" ] && [ ! -f "$root/launch" ]; then
    rm -f "$root/launch"
fi
current_target=$(readlink "$root/current" 2>/dev/null || true)
case "$current_target" in
    generations/generation.??????)
        current_suffix=${current_target#generations/generation.}
        case "$current_suffix" in
            *[!A-Za-z0-9]*) rm -rf "$root/current" ;;
            *)
                if [ -L "$root/$current_target" ] || [ ! -d "$root/$current_target" ]; then
                    rm -rf "$root/current"
                fi
                ;;
        esac
        ;;
    *) rm -rf "$root/current" ;;
esac
if [ -L "$root/generations" ] || { [ -e "$root/generations" ] && [ ! -d "$root/generations" ]; }; then
    rm -rf "$root/generations"
fi

mkdir -p "$stage" "$root/generations"
chmod 700 "$stage" "$root/generations"
if ! tar -xzf - -C "$stage"; then
    rm -rf "$stage"
    exit 24
fi

if [ ! -f "$root/launch" ] || ! cmp -s "$stage/launch" "$root/launch"; then
    mv -Tf "$stage/launch" "$root/launch"
    chmod 700 "$root/launch"
else
    rm -f "$stage/launch"
fi

changed=1
if [ -d "$root/current" ] && diff -qr "$stage/generation" "$root/current" >/dev/null 2>&1; then
    changed=0
fi
if [ "$changed" -eq 1 ]; then
    generation=$(mktemp -d "$root/generations/generation.XXXXXX")
    rmdir "$generation"
    mv "$stage/generation" "$generation"
    chmod 700 "$generation"
    ln -s "generations/${generation##*/}" "$current_tmp"
    mv -Tf "$current_tmp" "$root/current"
else
    rm -rf "$stage/generation"
fi
rm -rf "$stage"

git config --global --add include.path '~/@STATE_DIR@/git-credentials/current/config.gitconfig' || exit 25

active=$(readlink -f "$root/current")
for candidate in "$root/generations"/*; do
    [ -d "$candidate" ] || continue
    [ "$candidate" = "$active" ] || rm -rf "$candidate"
done
""")


_RECONCILE_FAILURES = {
    20: (
        "Git credential state could not be established safely; "
        f"reinitialize this user after repairing ~/{GIT_CREDENTIAL_STATE_DIR}"
    ),
    21: "timed out establishing Git credential state; retry user initialization",
    22: "timed out reconciling Git credential state; retry user initialization",
    23: "Git credential lock identity changed; retry user initialization",
    24: "the staged Git credential state was rejected; retry user initialization",
    25: (
        "Git credential configuration could not be updated; "
        "inspect this user's global Git config and retry initialization"
    ),
    29: "Git credential state could not be reconciled; retry user initialization",
}
_RECONCILE_UNEXPECTED = "Git credential reconciliation failed unexpectedly; retry user initialization"


RECONCILE_DEADLINE = 90
"""Seconds the reconcile script may take, its two lock waits of 30 seconds included."""


def _reconcile_request(state: UserCredentialState) -> Script:
    """The one request that converges ``state``: the script under bash, the material as its stdin.

    Bash whatever the account's shell, with no startup file, since the script
    traps ``ERR``. The archive holds credential material, so it travels only
    as the request's input, which no log record, error or ``repr`` holds.
    """
    desired = "present" if state.has_credentials else "empty"
    return Script(
        _RECONCILE_SCRIPT.replace("@DESIRED@", desired),
        Shell.BASH,
        stdin=Bytes(_state_archive(state)) if state.has_credentials else NoInput(),
        deadline=RECONCILE_DEADLINE,
    )


def reconcile_user_git_credentials(access: VMAccess, state: UserCredentialState) -> None:
    """Converge all Agentworks-owned Git credential state for ``access``'s identity.

    Both streams are discarded, since a command can reflect its stdin; the
    exit status is the whole answer, mapped to a message that holds no value.
    An outcome that is not a completion raises its typed error.
    """
    result = access.run(_reconcile_request(state), stdout=DiscardOutput(), stderr=DiscardOutput())
    status = result.require_completed(access.vm_name)
    if status != 0:
        raise ExternalError(_RECONCILE_FAILURES.get(status, _RECONCILE_UNEXPECTED))
