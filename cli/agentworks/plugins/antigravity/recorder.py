"""Versioned, target-side conversation recording and native title forwarding."""

from __future__ import annotations

import json
import shlex
from typing import TYPE_CHECKING

from agentworks.vms.home_layout import AGENTWORKS_STATE_DIR

if TYPE_CHECKING:
    from agentworks.execution.access import VMAccess

SUPPORT_TAIL = f"{AGENTWORKS_STATE_DIR}/antigravity/record-conversation-v1.py"

# Shared by the installed helper and the read-only probe. The target needs
# only stdlib Python; none of its native settings or history returns here.
RUNTIME = r"""
import json
import os
import stat
import subprocess
import sys
import uuid

DIRECTORY_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
TRAVERSE_FLAGS = getattr(os, 'O_PATH', os.O_RDONLY) | os.O_DIRECTORY | os.O_NOFOLLOW


def canonical_uuid(value):
    return isinstance(value, str) and str(uuid.UUID(value)) == value


def directory(path, create=False, readable=False):
    # Looking up a known child needs search permission, not directory listing.
    # Preparation explicitly opens its owned leaf for fchmod and listdir.
    fd = os.open('/', TRAVERSE_FLAGS)
    try:
        components = path.split('/')[1:]
        for index, part in enumerate(components):
            if not part or part in ('.', '..'):
                raise ValueError('invalid-directory')
            if create:
                try:
                    os.mkdir(part, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            flags = DIRECTORY_FLAGS if readable and index == len(components) - 1 else TRAVERSE_FLAGS
            next_fd = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = next_fd
        return fd
    except BaseException:
        os.close(fd)
        raise


def session_directory(home, session):
    return home + '/.agentworks/antigravity/' + session


def valid_record(value, session, run):
    return (isinstance(value, dict)
            and set(value) == {'version', 'session_uuid', 'run_id', 'conversation_id'}
            and type(value['version']) is int and value['version'] == 1
            and value['session_uuid'] == session and value['run_id'] == run
            and (value['conversation_id'] is None or canonical_uuid(value['conversation_id'])))


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('duplicate-key')
        result[key] = value
    return result


def read_record(fd, session, run):
    record_fd = os.open('binding.json', os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
    with os.fdopen(record_fd, 'rb') as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError('invalid-record')
        data = stream.read(4097)
    if len(data) > 4096:
        raise ValueError('invalid-record')
    value = json.loads(data, object_pairs_hook=unique_object)
    if not valid_record(value, session, run):
        raise ValueError('invalid-record')
    return value


def write_record(fd, session, run, conversation):
    name = '.binding-' + str(uuid.uuid4()) + '.tmp'
    temporary = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
    try:
        with os.fdopen(temporary, 'w', encoding='utf-8') as stream:
            json.dump({'version': 1, 'session_uuid': session, 'run_id': run,
                       'conversation_id': conversation}, stream)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
        try:
            existing = os.stat('binding.json', dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            pass
        else:
            if not stat.S_ISREG(existing.st_mode):
                raise ValueError('invalid-record')
        os.replace(name, 'binding.json', src_dir_fd=fd, dst_dir_fd=fd)
    finally:
        try:
            os.unlink(name, dir_fd=fd)
        except FileNotFoundError:
            pass


def prepare(home, session, run):
    path = session_directory(home, session)
    session_fd = directory(path, create=True, readable=True)
    try:
        os.fchmod(session_fd, 0o700)
        try:
            os.mkdir(run, 0o700, dir_fd=session_fd)
        except FileExistsError:
            pass
        run_fd = os.open(run, DIRECTORY_FLAGS, dir_fd=session_fd)
        try:
            os.fchmod(run_fd, 0o700)
            try:
                read_record(run_fd, session, run)
            except FileNotFoundError:
                write_record(run_fd, session, run, None)
        finally:
            os.close(run_fd)
        for old in os.listdir(session_fd):
            if old == run:
                continue
            try:
                if not canonical_uuid(old):
                    continue
                old_fd = os.open(old, DIRECTORY_FLAGS, dir_fd=session_fd)
                try:
                    read_record(old_fd, session, old)
                    if os.listdir(old_fd) != ['binding.json']:
                        continue
                    os.unlink('binding.json', dir_fd=old_fd)
                finally:
                    os.close(old_fd)
                os.rmdir(old, dir_fd=session_fd)
            except (OSError, ValueError, TypeError, RecursionError):
                # An unknown or concurrently written entry is not ours to prune.
                continue
    finally:
        os.close(session_fd)


def record(home, session, run, payload):
    value = json.loads(payload, object_pairs_hook=unique_object)
    conversation = value.get('conversation_id') if isinstance(value, dict) else None
    if not canonical_uuid(conversation):
        return
    fd = directory(session_directory(home, session) + '/' + run)
    try:
        read_record(fd, session, run)
        write_record(fd, session, run, conversation)
    finally:
        os.close(fd)


def original_title(home, payload):
    try:
        with open(home + '/.gemini/antigravity-cli/settings.json', 'rb') as stream:
            settings = json.load(stream)
        title = settings.get('title') if isinstance(settings, dict) else None
        if (not isinstance(title, dict) or title.get('enabled', True) is False
                or title.get('type', 'command') != 'command'):
            return
        command = title.get('command')
        if not isinstance(command, str) or not command:
            return
        # Native title commands use sh -c and receive this exact JSON on stdin.
        subprocess.run(['sh', '-c', command], input=payload, check=False)
    except (OSError, ValueError, TypeError, RecursionError):
        # Native title failures do not interrupt the interactive workload.
        pass


def callback(home, session, run, payload):
    try:
        record(home, session, run, payload)
    except (OSError, ValueError, TypeError, RecursionError):
        pass
    original_title(home, payload)


def main():
    try:
        operation, home, session, run = sys.argv[1:]
        if os.environ.get('HOME') != home or not canonical_uuid(session) or not canonical_uuid(run):
            raise ValueError('invalid-invocation')
        if operation == 'prepare':
            prepare(home, session, run)
        elif operation == 'record':
            callback(home, session, run, sys.stdin.buffer.read())
        else:
            raise ValueError('invalid-operation')
    except (OSError, ValueError, TypeError, RecursionError):
        print('Antigravity conversation support could not prepare its private state.', file=sys.stderr)
        return 1
    return 0
"""


def recorder_script() -> bytes:
    """The same versioned helper is installed for every launch."""
    return (RUNTIME + "\nraise SystemExit(main())\n").encode()


def support_path(home: str) -> str:
    return f"{home}/{SUPPORT_TAIL}"


def install_recorder(access: VMAccess, *, home: str) -> None:
    """Atomically publish the required support helper, refusing unsafe links."""
    access.files().write(support_path(home), recorder_script(), mode=0o700, parent_mode=0o700)


def helper_argv(operation: str, *, home: str, session_uuid: str, run_id: str) -> list[str]:
    return ["/usr/bin/python3", support_path(home), operation, home, session_uuid, run_id]


def title_settings(*, home: str, session_uuid: str, run_id: str) -> str:
    """Only the recorder command is transported; native title settings stay remote."""
    command = shlex.join(helper_argv("record", home=home, session_uuid=session_uuid, run_id=run_id))
    return json.dumps({"title": {"type": "command", "enabled": True, "command": command}})
