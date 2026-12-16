"""The guest file program: every file operation core performs on a managed VM.

``files.Files`` sends this file's source as a ``PythonProgram`` whose arguments
are the operation's name and one JSON object of parameters. Content travels on
stdin, never as an argument, and so does every parameter an argument cannot
carry (``SEALED``): a content digest and length, or a batch too large for one argument.
stdin starts with one JSON line of them, then the content. The operation log
records arguments, so none of them ever reaches it. ``write`` replaces a file
whatever it holds; every other mutation is conditional on what its caller
observed. The exit status is the answer (the ``EXIT_*`` constants). stdout
carries nothing but ``read``'s bytes or one JSON line: ``stat``'s or
``observe``'s report, or the identity ``[dev, ino, ctime_ns]`` of the file a
``write`` or ``write_if`` published. stderr carries a traceback for status 1.

Every path component is opened relative to its parent without following links,
so nothing is read or written through a symbolic link anywhere on the path. Every
mutating operation holds one VM-wide lock (``LOCK_PATH``) from its walk to its
last system call; the readers (``read``, ``stat`` and ``observe``) take none,
since a rename replaces a file whole. Writers that bypass the lock are out of
scope: the program is consistent among Agentworks operations, not a defense
against a hostile account.

Plain syntax and the standard library only, as for agw-launch: the guest's
python3 may be any release a supported Debian ships. It has no import-time effect,
and the modules that exist only on POSIX are imported inside ``main``, so the
workstation can import it anywhere.
"""

from __future__ import annotations

import contextlib
import errno
import hashlib
import json
import os
import stat
import sys
import time
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable

LOCK_PATH = "/run/lock/agentworks-files.lock"
"""The one lock file every mutating operation of every identity takes."""

LOCK_WAIT_SECONDS = 30.0
"""How long a mutating operation waits for the lock before ``EXIT_LOCK_TIMEOUT``."""

EXIT_CONFLICT = 2
"""The destination does not hold what ``expected`` says."""
EXIT_ROOT_RETAINED = 3
"""``prune_empty_parents`` kept a verified-empty root whose parent will not release it."""
EXIT_UNSUITABLE = 4
"""A link, or the wrong type, at the destination or a parent."""
EXIT_DENIED = 5
"""``EACCES``, ``EPERM`` or ``EROFS``."""
EXIT_CORRUPT_INPUT = 6
"""Content (``write``'s or ``write_if``'s) did not arrive as sent: its size or SHA-256 differs from the parameters."""
EXIT_LOCK_TIMEOUT = 7
"""The lock was not acquired within its wait."""
EXIT_ABSENT = 8
"""``read`` of a file that, or a parent of which, does not exist."""

if sys.platform != "win32":
    # The flags exist only on POSIX; the workstation imports this module for its
    # constants on any platform, and the program itself runs only on the guest.
    _TRAVERSE = getattr(os, "O_PATH", os.O_RDONLY) | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    _OPEN_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    _OPEN_FILE = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC
_TEMPORARY_PREFIX = ".agentworks-tmp-"


SEALED = {
    "write_if": ("expected", "size", "sha256"),
    "write": ("size", "sha256"),
    "remove_if": ("expected",),
    "observe": ("paths", "forbidden"),
}
"""The parameters each operation takes from stdin's first line rather than its arguments.

They are those an argument cannot carry: content digests and lengths, which the
operation log must not hold, since a secret's digest identifies it and its length
narrows it, and ``observe``'s batches, which have no size of their own while
each argument has a cap.
"""

Params = dict[str, Any]
"""One operation's decoded JSON parameters, its ``SEALED`` ones included (an operation that takes content
gets it as ``data``)."""


class _Exit(Exception):
    def __init__(self, status: int) -> None:
        super().__init__(status)
        self.status = status


def _classify(error: OSError) -> int:
    """The status for a refused path, or re-raise anything else as status 1."""
    if error.errno in (errno.ELOOP, errno.ENOTDIR):
        return EXIT_UNSUITABLE
    if error.errno in (errno.EACCES, errno.EPERM, errno.EROFS):
        return EXIT_DENIED
    raise error


class _Walk:
    """The open directories of one path, from ``/`` down.

    ``opened`` holds, for each directory entered, the descriptor of the directory
    containing it and its name. ``parent`` is the deepest open directory, and
    ``name`` the last component. ``complete`` is false when a parent was missing
    and nothing created it; ``parent`` is then the last directory that exists.
    """

    def __init__(self, path: str, *, create_mode: int | None = None, gid: int = -1) -> None:
        self.opened: list[tuple[int, str]] = []
        self.complete = True
        components = path.split("/")[1:]
        self.name = components[-1]
        self.parent = os.open("/", _TRAVERSE)
        try:
            for component in components[:-1]:
                try:
                    child = os.open(component, _TRAVERSE, dir_fd=self.parent)
                except FileNotFoundError:
                    if create_mode is None:
                        self.complete = False
                        return
                    child = self.open_or_make(component, create_mode, gid)
                self.opened.append((self.parent, component))
                self.parent = child
        except BaseException:
            # ``observe`` walks many paths in one process, so a refused walk must not leak.
            self.close()
            raise

    def entered(self) -> list[int]:
        """The descriptors of the directories entered below ``/``, outermost first."""
        return [descriptor for descriptor, _ in self.opened[1:]] + ([self.parent] if self.opened else [])

    def open_or_make(self, component: str, mode: int, gid: int) -> int:
        """The directory ``component`` of ``parent``, made with ``mode`` (and group ``gid``) when absent."""
        try:
            os.mkdir(component, 0o700, dir_fd=self.parent)
        except FileExistsError:
            return os.open(component, _TRAVERSE, dir_fd=self.parent)
        child = os.open(component, _OPEN_DIRECTORY, dir_fd=self.parent)
        if gid != -1:
            os.fchown(child, -1, gid)
        os.fchmod(child, mode)
        return child

    def close(self) -> None:
        os.close(self.parent)
        for descriptor, _ in self.opened:
            os.close(descriptor)


def _open_regular(parent: int, name: str) -> int | None:
    """A regular file opened without following a link, ``None`` if absent; anything else is unsuitable."""
    try:
        descriptor = os.open(name, _OPEN_FILE, dir_fd=parent)
    except FileNotFoundError:
        return None
    except OSError as error:
        if error.errno == errno.ENXIO:  # a socket, or a device with nothing behind it
            raise _Exit(EXIT_UNSUITABLE) from None
        raise
    if not stat.S_ISREG(os.fstat(descriptor).st_mode):
        os.close(descriptor)
        raise _Exit(EXIT_UNSUITABLE)
    return descriptor


def _digest(descriptor: int) -> str:
    digest = hashlib.sha256()
    while chunk := os.read(descriptor, 256 * 1024):
        digest.update(chunk)
    return digest.hexdigest()


def _lock(path: str, wait: float) -> int | None:
    """The lock's descriptor, held, or ``None`` when ``wait`` passed first.

    A lock file that cannot be opened (a link, a denial) raises: only a writer
    outside Agentworks can make it so, which is out of scope, so it is status 1.
    """
    import fcntl

    try:
        descriptor = os.open(path, _OPEN_FILE)
    except FileNotFoundError:
        try:
            # protected_regular refuses an O_CREAT open of another identity's file in a sticky
            # directory, even for root; with O_EXCL the kernel reports EEXIST first.
            descriptor = os.open(path, _OPEN_FILE | os.O_CREAT | os.O_EXCL, 0o644)
            os.fchmod(descriptor, 0o644)
        except FileExistsError:
            descriptor = os.open(path, _OPEN_FILE)
    deadline = time.monotonic() + wait
    while True:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return descriptor
        except BlockingIOError:
            if time.monotonic() >= deadline:
                os.close(descriptor)
                return None
            time.sleep(0.05)


def _read(params: Params) -> int:
    walk = _Walk(params["path"])
    try:
        if not walk.complete:
            return EXIT_ABSENT
        descriptor = _open_regular(walk.parent, walk.name)
        if descriptor is None:
            return EXIT_ABSENT
        try:
            while chunk := os.read(descriptor, 256 * 1024):
                sys.stdout.buffer.write(chunk)
        finally:
            os.close(descriptor)
        sys.stdout.buffer.flush()
        return 0
    finally:
        walk.close()


def _stat(params: Params) -> int:
    walk = _Walk(params["path"])
    try:
        observed: Params = {"kind": "absent", "mode": None, "digest": None}
        if walk.complete:
            try:
                metadata = os.stat(walk.name, dir_fd=walk.parent, follow_symlinks=False)
            except FileNotFoundError:
                metadata = None
            if metadata is not None and stat.S_ISDIR(metadata.st_mode):
                observed["kind"] = "directory"
            elif metadata is not None:
                if not stat.S_ISREG(metadata.st_mode):
                    return EXIT_UNSUITABLE
                descriptor = _open_regular(walk.parent, walk.name)
                if descriptor is not None:
                    try:
                        mode = stat.S_IMODE(os.fstat(descriptor).st_mode)
                        observed = {"kind": "file", "mode": mode, "digest": _digest(descriptor)}
                    finally:
                        os.close(descriptor)
        sys.stdout.write(json.dumps(observed) + "\n")
        sys.stdout.flush()
        return 0
    finally:
        walk.close()


def _destination_digest(parent: int, name: str) -> str | None:
    descriptor = _open_regular(parent, name)
    if descriptor is None:
        return None
    try:
        return _digest(descriptor)
    finally:
        os.close(descriptor)


def _temporary_name() -> str:
    """A fresh temporary name for one write, the same length whatever the destination's name.

    Nothing else proves a temporary file is a write's own, so each write
    creates its name exclusively and removes only that one. A write killed
    outright leaves its file behind for good: no later write can tell it
    from a file someone else named the same way.
    """
    return _TEMPORARY_PREFIX + os.urandom(12).hex()


def _write(params: Params) -> int:
    """Replace the file whatever it holds, with the requested mode and ownership; never through a link."""
    import pwd

    uid = -1 if params["owner"] is None else pwd.getpwnam(params["owner"]).pw_uid
    return _replace(params, uid=uid, expected=None, compare=False, preserve=False)


def _group_id(group: str | int | None) -> int:
    """The gid of ``group``, a name or already a gid; ``-1``, which leaves a file's group alone, for ``None``."""
    import grp

    if group is None:
        return -1
    return group if isinstance(group, int) else grp.getgrnam(group).gr_gid


def _write_if(params: Params) -> int:
    """Replace the file only while it still has digest ``expected`` (``None``: still absent)."""
    return _replace(params, uid=-1, expected=params["expected"], compare=True, preserve=params["preserve"])


def _replace(params: Params, *, uid: int, expected: str | None, compare: bool, preserve: bool) -> int:
    """Publish ``data`` at the path through a temporary sibling renamed over it.

    The temporary file stays 0600 and private to its writer through every
    check. Only after them, just before the rename, does it take its final
    owner and group, staying private to that owner, and then its final mode
    (after a preserved copy's extended attributes, ACLs included). So it grants
    nobody but its owner access until it carries the published file's
    metadata, and the destination never holds content without that metadata.
    ``compare`` checks the destination's digest against ``expected``; without
    it, an existing destination need only be a regular file.

    Once renamed, the published file's identity goes to stdout. The rename
    changes the file's change time, so the identity is read after it, through
    the descriptor that wrote the file rather than by its name.
    """
    gid = _group_id(params["group"])
    # A conditional write creates parents only for an absent destination: a missing one contradicts ``expected``.
    create_mode = params["parent_mode"] if not compare or expected is None else None
    walk = _Walk(params["path"], create_mode=create_mode, gid=gid)
    if not walk.complete:
        walk.close()
        return EXIT_CONFLICT
    parent = walk.parent
    temporary = _temporary_name()
    output = -1
    created = renamed = False
    try:
        # Exclusive: a name that is already taken is someone else's, and fails the write untouched.
        output = os.open(
            temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=parent
        )
        created = True
        view = memoryview(params["data"])
        while view:
            view = view[os.write(output, view) :]
        # Opening the destination is also its type check: a link or anything but a regular file is unsuitable.
        existing = _open_regular(parent, walk.name)
        try:
            if compare and (None if existing is None else _digest(existing)) != expected:
                return EXIT_CONFLICT
            if preserve and existing is not None:
                _copy_metadata(existing, output)
            else:
                # chown first: it clears set-id bits that fchmod then sets.
                if uid != -1 or gid != -1:
                    os.fchown(output, uid, gid)
                os.fchmod(output, params["mode"])
        finally:
            if existing is not None:
                os.close(existing)
        os.fsync(output)
        os.rename(temporary, walk.name, src_dir_fd=parent, dst_dir_fd=parent)
        renamed = True
        published = os.fstat(output)
        # The write is done once renamed; making the rename durable is best effort, not its outcome.
        with contextlib.suppress(OSError):
            directory = os.open(".", _OPEN_DIRECTORY, dir_fd=parent)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        sys.stdout.write(json.dumps(_identity(published)) + "\n")
        sys.stdout.flush()
        return 0
    finally:
        if output != -1:
            os.close(output)
        if created and not renamed:
            with contextlib.suppress(FileNotFoundError):
                os.unlink(temporary, dir_fd=parent)
        walk.close()


def _copy_metadata(source: int, target: int) -> None:
    """Give ``target`` the owner, group, mode and extended attributes (ACLs included) of ``source``.

    Attributes come before the mode: the mode of a file with an ACL is that
    ACL's, so ``fchmod`` leaves the copied ACL as it is, and ``target`` never
    holds the mode without the ACL that narrows it. One the new file inherited
    from a default directory ACL is removed.
    """
    metadata = os.fstat(source)
    # chown first: it clears set-id bits that fchmod then sets.
    os.fchown(target, metadata.st_uid, metadata.st_gid)
    wanted, present = _attributes(source), _attributes(target)
    for key in present.keys() - wanted.keys():
        os.removexattr(target, key)
    for key, value in wanted.items():
        if present.get(key) != value:
            os.setxattr(target, key, value)
    os.fchmod(target, stat.S_IMODE(metadata.st_mode))


def _attributes(descriptor: int) -> dict[str, bytes]:
    """The extended attributes of ``descriptor``: none on a filesystem that keeps none.

    One removed between listing and reading (``ENODATA``) is left out.
    """
    try:
        keys = os.listxattr(descriptor)
    except OSError as error:
        if error.errno == errno.ENOTSUP:
            return {}
        raise
    attributes: dict[str, bytes] = {}
    for key in keys:
        try:
            attributes[key] = os.getxattr(descriptor, key)
        except OSError as error:
            if error.errno != errno.ENODATA:
                raise
    return attributes


def _identity(metadata: os.stat_result) -> list[int]:
    """A file's ``[dev, ino, ctime_ns]``: which file it is, and a change time anything changing it moves."""
    return [metadata.st_dev, metadata.st_ino, metadata.st_ctime_ns]


def _remove_if(params: Params) -> int:
    """Remove the file only while it has digest ``expected`` or, given an ``identity``, that identity instead."""
    walk = _Walk(params["path"])
    try:
        if not walk.complete:
            return EXIT_CONFLICT
        if params["identity"] is None:
            if _destination_digest(walk.parent, walk.name) != params["expected"]:
                return EXIT_CONFLICT
        elif _destination_identity(walk.parent, walk.name) != params["identity"]:
            return EXIT_CONFLICT
        os.unlink(walk.name, dir_fd=walk.parent)
        return 0
    finally:
        walk.close()


def _destination_identity(parent: int, name: str) -> list[int] | None:
    descriptor = _open_regular(parent, name)
    if descriptor is None:
        return None
    try:
        return _identity(os.fstat(descriptor))
    finally:
        os.close(descriptor)


def _ensure_directory(params: Params) -> int:
    """Create the directory, and its missing parents, with ``mode``.

    An existing directory is left as it is unless ``owner`` or ``group`` is
    given: then the directory, new or existing, is opened without following
    a link and given them (``fchown`` first, since it clears set-id bits) and
    ``mode`` through that descriptor.
    """
    import grp
    import pwd

    uid = -1 if params["owner"] is None else pwd.getpwnam(params["owner"]).pw_uid
    gid = -1 if params["group"] is None else grp.getgrnam(params["group"]).gr_gid
    walk = _Walk(params["path"], create_mode=params["mode"])
    try:
        os.close(walk.open_or_make(walk.name, params["mode"], -1))
        if uid == -1 and gid == -1:
            return 0
        directory = os.open(walk.name, _OPEN_DIRECTORY, dir_fd=walk.parent)
        try:
            os.fchown(directory, uid, gid)
            os.fchmod(directory, params["mode"])
        finally:
            os.close(directory)
        return 0
    finally:
        walk.close()


def _prune_empty_parents(params: Params) -> int:
    root_depth = len(params["root"].split("/")[1:])
    walk = _Walk(params["path"])
    try:
        # opened[i] is (the directory holding component i, component i), and
        # opened[i + 1][0], or walk.parent for the last, is component i itself.
        chain = walk.opened
        for index in range(len(chain) - 1, root_depth - 2, -1):
            parent, component = chain[index]
            try:
                os.rmdir(component, dir_fd=parent)
            except FileNotFoundError:
                continue
            except OSError as error:
                # Not empty, or busy as a mount point: pruning stops here.
                if error.errno in (errno.ENOTEMPTY, errno.EEXIST, errno.EBUSY):
                    return 0
                if index == root_depth - 1 and error.errno in (errno.EACCES, errno.EPERM, errno.EROFS):
                    walked = chain[index + 1][0] if index + 1 < len(chain) else walk.parent
                    if _is_same_empty_directory(parent, component, walked):
                        return EXIT_ROOT_RETAINED
                raise
        return 0
    finally:
        walk.close()


def _is_same_empty_directory(parent: int, component: str, walked: int) -> bool:
    """Whether ``component`` is still the directory the walk opened, and empty."""
    check = os.open(component, _OPEN_DIRECTORY, dir_fd=parent)
    try:
        observed, held = os.fstat(check), os.fstat(walked)
        if (observed.st_dev, observed.st_ino) != (held.st_dev, held.st_ino):
            return False
        with os.scandir(check) as entries:
            return next(entries, None) is None
    finally:
        os.close(check)


def _observe(params: Params) -> int:
    """Report what is at each of ``paths``, which of ``forbidden`` each reaches, and who ``owner`` and ``group`` are.

    One JSON line: ``uid`` and ``gid``, the names resolved (``null`` for a
    name not given or unknown; with no ``group`` given, ``gid`` is the
    ``owner``'s primary group), and ``paths``, each path's state in order
    (:func:`_observe_path`). A forbidden place is known by the device and
    inode it has now, a link on the place itself followed; one that cannot
    be statted (missing, or unreachable) has none, so no path reaches it.
    It changes nothing and decides nothing: what a state or a reached place
    means for a path is its caller's.
    """
    import grp
    import pwd

    uid = gid = None
    if params["owner"] is not None:
        with contextlib.suppress(KeyError):
            account = pwd.getpwnam(params["owner"])
            uid = account.pw_uid
            if params["group"] is None:
                gid = account.pw_gid
    if params["group"] is not None:
        with contextlib.suppress(KeyError):
            gid = grp.getgrnam(params["group"]).gr_gid
    places: dict[tuple[int, int], list[int]] = {}
    for index, place in enumerate(params["forbidden"]):
        try:
            metadata = os.stat(place)
        except OSError:
            continue
        places.setdefault((metadata.st_dev, metadata.st_ino), []).append(index)
    report = {"uid": uid, "gid": gid, "paths": [_observe_path(path, places) for path in params["paths"]]}
    sys.stdout.write(json.dumps(report, separators=(",", ":")) + "\n")
    sys.stdout.flush()
    return 0


def _observe_path(path: str, places: dict[tuple[int, int], list[int]]) -> Params:
    """One path's state, read through ``_Walk`` and so never through a link.

    ``kind`` is ``absent`` (it, or a parent, is missing), ``directory``,
    ``file``, ``link`` (a link at it or at a parent), ``other`` (another file
    type at it, or anything but a directory where a parent belongs),
    ``denied`` (the observer may not look) or ``unreadable`` (any other error
    walking to it or reading it, its ``errno`` name in ``error``), so one
    path's refusal never fails the batch. An ``absent`` path also has
    ``missing_parents``, how many of its parent directories, the innermost
    ones, do not exist. A ``file`` also has ``mode``, ``uid``, ``gid`` and
    ``identity``, read before its ``digest``. ``reaches``
    lists, in order, the index of each place in ``places`` that is a
    directory the walk entered below ``/``, or is what is at the path; it is
    empty when the walk itself was refused.
    """
    try:
        walk = _Walk(path)
    except OSError as error:
        return {**_refused_state(path, error), "reaches": []}
    try:
        passed = [os.fstat(descriptor) for descriptor in walk.entered()]
        try:
            state, metadata = _destination_state(walk) if walk.complete else ({"kind": "absent"}, None)
        except _Exit:  # it became another file type after its type was read
            state, metadata = {"kind": "other"}, None
        except OSError as error:
            state, metadata = _refused_state(path, error), None
        if metadata is not None:
            passed.append(metadata)
        missing: Params = {}
        if state["kind"] == "absent":
            # The walk entered each parent that exists, outermost first, and stopped at the first missing one.
            missing["missing_parents"] = path.count("/") - 1 - len(walk.opened)
        reached = {index for seen in passed for index in places.get((seen.st_dev, seen.st_ino), ())}
        return {**state, **missing, "reaches": sorted(reached)}
    finally:
        walk.close()


def _destination_state(walk: _Walk) -> tuple[Params, os.stat_result | None]:
    """The state at the end of a complete walk, and the metadata it was read from (``None``: absent)."""
    try:
        metadata = os.stat(walk.name, dir_fd=walk.parent, follow_symlinks=False)
    except FileNotFoundError:
        return {"kind": "absent"}, None
    if stat.S_ISLNK(metadata.st_mode):
        return {"kind": "link"}, metadata
    if stat.S_ISDIR(metadata.st_mode):
        return {"kind": "directory"}, metadata
    if not stat.S_ISREG(metadata.st_mode):
        return {"kind": "other"}, metadata
    descriptor = _open_regular(walk.parent, walk.name)
    if descriptor is None:
        return {"kind": "absent"}, None
    try:
        metadata = os.fstat(descriptor)
        state = {
            "kind": "file",
            "mode": stat.S_IMODE(metadata.st_mode),
            "uid": metadata.st_uid,
            "gid": metadata.st_gid,
            "identity": _identity(metadata),
            "digest": _digest(descriptor),
        }
        return state, metadata
    finally:
        os.close(descriptor)


def _refused_state(path: str, error: OSError) -> Params:
    """What refused a walk or a read of ``path``: ``denied``, its first component that is a ``link`` or ``other``,
    or ``unreadable`` naming the error.

    The kernel reports a link and a non-directory parent alike, so the
    components are read again, outermost first, to tell them apart; an
    error doing that makes the path ``unreadable`` too.
    """
    if error.errno in (errno.EACCES, errno.EPERM):
        return {"kind": "denied"}
    if error.errno in (errno.ELOOP, errno.ENOTDIR):
        components = path.split("/")[1:]
        try:
            for depth in range(1, len(components) + 1):
                mode = os.lstat("/" + "/".join(components[:depth])).st_mode
                if stat.S_ISLNK(mode):
                    return {"kind": "link"}
                if not stat.S_ISDIR(mode):
                    return {"kind": "other"}
        except OSError as again:
            error = again
        else:
            return {"kind": "other"}
    return {"kind": "unreadable", "error": errno.errorcode.get(error.errno or 0, f"errno {error.errno}")}


_READERS = {"read": _read, "stat": _stat, "observe": _observe}
_MUTATORS = {
    "write": _write,
    "write_if": _write_if,
    "remove_if": _remove_if,
    "ensure_directory": _ensure_directory,
    "prune_empty_parents": _prune_empty_parents,
}


def main(argv: list[str], *, lock_path: str = LOCK_PATH, lock_wait: float = LOCK_WAIT_SECONDS) -> int:
    """Run one operation, ``argv`` being its name and its JSON parameters, and return the exit status."""
    import signal

    def end(number: int, frame: object) -> None:
        raise SystemExit(128 + number)

    # Without a terminal no hangup arrives when the connection drops; a signal that does
    # arrive unwinds through each operation's cleanup and exits nonzero.
    signal.signal(signal.SIGHUP, end)
    signal.signal(signal.SIGTERM, end)
    operation, params = argv[0], json.loads(argv[1])
    if operation in SEALED:
        # The whole input arrives before anything is created, so a dropped connection
        # (a short stdin) publishes nothing.
        header, _, data = sys.stdin.buffer.read().partition(b"\n")
        sealed = json.loads(header)
        params.update((name, sealed[name]) for name in SEALED[operation])
        if "sha256" in SEALED[operation]:
            if len(data) != params["size"] or hashlib.sha256(data).hexdigest() != params["sha256"]:
                return EXIT_CORRUPT_INPUT
            params["data"] = data
    if operation in _READERS:
        return _status(_READERS[operation], params)
    mutate = _MUTATORS[operation]
    lock = _lock(lock_path, lock_wait)
    if lock is None:
        return EXIT_LOCK_TIMEOUT
    try:
        return _status(mutate, params)
    finally:
        os.close(lock)


def _status(operation: Callable[[Params], int], params: Params) -> int:
    """Run one operation on its path, classifying a refusal of that path."""
    try:
        return operation(params)
    except _Exit as done:
        return done.status
    except OSError as error:
        return _classify(error)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
