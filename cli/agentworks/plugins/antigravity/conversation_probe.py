"""Read exact recorded identity and SQLite resumability without native history scans."""

from __future__ import annotations

import json
import uuid
from typing import TYPE_CHECKING

from agentworks.errors import StateError
from agentworks.execution.requests import Bytes, PythonProgram
from agentworks.plugins.antigravity.recorder import RUNTIME

if TYPE_CHECKING:
    from agentworks.execution.access import VMAccess

INSPECTION = (
    RUNTIME
    + r"""
import pathlib
import sqlite3
import time
from contextlib import closing

def inspect_conversation(request, actual_home):
    status = 'invalid'
    conversation = request['conversation_id']
    try:
        home, session, run = request['home'], request['session_uuid'], request['run_id']
        if actual_home != home:
            status = 'home-mismatch'
        else:
            if run is not None:
                try:
                    fd = directory(session_directory(home, session) + '/' + run)
                    try:
                        observed = read_record(fd, session, run)['conversation_id']
                    finally:
                        os.close(fd)
                    if observed is not None:
                        conversation = observed
                except FileNotFoundError:
                    pass
            if conversation is None:
                status = 'absent'
            else:
                root = home + '/.gemini/antigravity-cli/conversations'
                try:
                    fd = directory(root)
                    try:
                        db_fd = os.open(conversation + '.db',
                                        os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
                        try:
                            if not stat.S_ISREG(os.fstat(db_fd).st_mode):
                                raise ValueError('invalid-database')
                        finally:
                            os.close(db_fd)
                    finally:
                        os.close(fd)
                except FileNotFoundError:
                    status = 'absent'
                else:
                    path = pathlib.Path(root, conversation + '.db')
                    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True, timeout=5)) as database:
                        deadline = time.monotonic() + 10
                        database.set_progress_handler(lambda: int(time.monotonic() > deadline), 10000)
                        rows = database.execute('SELECT cascade_id FROM trajectory_meta LIMIT 2').fetchall()
                        check = database.execute('PRAGMA quick_check(1)').fetchmany(2)
                        status = 'present' if rows == [(conversation,)] and check == [('ok',)] else 'invalid'
    except PermissionError:
        status = 'unreadable'
    except (OSError, ValueError, TypeError, RecursionError, sqlite3.Error):
        status = 'invalid'
    return {'status': status, 'conversation_id': conversation}
"""
)

_PROBE = (
    INSPECTION
    + "\nobserved = inspect_conversation(json.load(sys.stdin), os.environ.get('HOME'))\n"
    + "print('\\nAGW_ANTIGRAVITY_STATE=' + json.dumps(observed))\n"
)


def conversation_probe(
    *, home: str, session_uuid: str, run_id: str | None, conversation_id: str | None, environment: dict[str, str]
) -> PythonProgram:
    """Build a read-only request in the same login environment as native launch."""
    return PythonProgram(
        _PROBE,
        login=True,
        interactive=True,
        env=environment,
        stdin=Bytes(
            json.dumps(
                {"home": home, "session_uuid": session_uuid, "run_id": run_id, "conversation_id": conversation_id}
            ).encode()
        ),
        deadline=30,
    )


def resumable_conversation(
    access: VMAccess,
    *,
    home: str,
    session_uuid: str,
    run_id: str | None,
    conversation_id: str | None,
    environment: dict[str, str],
) -> str | None:
    """Only confirmed absence permits a fresh launch; every other probe failure refuses."""
    result = access.run(
        conversation_probe(
            home=home,
            session_uuid=session_uuid,
            run_id=run_id,
            conversation_id=conversation_id,
            environment=environment,
        )
    )
    status = result.require_completed(access.vm_name)
    lines = [
        line.removeprefix("AGW_ANTIGRAVITY_STATE=")
        for line in result.stdout.decode("utf-8", "replace").splitlines()
        if line.startswith("AGW_ANTIGRAVITY_STATE=")
    ]
    try:
        observed = json.loads(lines[0], object_pairs_hook=_unique_object) if status == 0 and len(lines) == 1 else None
        if not isinstance(observed, dict) or set(observed) != {"status", "conversation_id"}:
            raise ValueError
        outcome, identity = observed["status"], observed["conversation_id"]
        if identity is not None and (not isinstance(identity, str) or str(uuid.UUID(identity)) != identity):
            raise ValueError
        if outcome == "absent":
            return None
        if outcome == "present" and identity is not None and (run_id is not None or identity == conversation_id):
            return identity
    except (ValueError, TypeError, RecursionError):
        pass
    raise StateError(
        "Antigravity conversation state could not be verified safely; refusing to replace the session runtime.",
        hint="Check the launch user's private binding and native conversation database, then retry or use --force-new.",
    )


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate probe key")
        result[key] = value
    return result
