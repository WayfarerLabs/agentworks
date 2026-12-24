"""Real local pipe cancellation drains batch-owned clients before values close."""

from __future__ import annotations

import sys
from concurrent.futures import wait as real_wait
from threading import Event, get_ident

import pytest

from agentworks.agents import initializer, manager
from agentworks.agents.manager import _reinit_batch
from agentworks.agents.manager._reinit_worker import execute_agent
from agentworks.execution import cancellation, client, envelope, pump, ssh_process
from agentworks.execution.access import Agent, VMAccess
from agentworks.execution.client import SSHClient
from agentworks.execution.requests import Command
from agentworks.execution.results import Unknown
from agentworks.orchestration import batch
from agentworks.secrets.resolver import Resolver
from tests.agents.test_reinit_batch import REFUSE
from tests.agents.test_reinit_batch import config as config
from tests.agents.test_reinit_batch import fleet as fleet
from tests.declared_files._apply_support import applying_no_files

pytestmark = pytest.mark.windows


@pytest.mark.parametrize("sink_failure", [False, True])
def test_real_cancellation_reaps_owned_clients_before_resolver_and_projections_close(
    db, config, fleet, monkeypatch, tmp_path, sink_failure
):
    # No request can reach a network client: build_argv below supplies a local
    # Python process implementing only the start-frame side of the real pump.
    db.insert_agent("third", "box", "agt-third", template="default")
    delivered = Event()
    children, nonces, ready, logs, attempted, finished, projections, outcomes, closes = (
        [],
        {},
        set(),
        [],
        [],
        [],
        [],
        [],
        [],
    )
    message, spawn, capture, close, execute = (
        envelope.message,
        ssh_process.spawn,
        pump.Capture.__call__,
        Resolver.close,
        execute_agent,
    )

    def framed(request, *, nonce, **kwargs):
        nonces[get_ident()] = nonce
        return message(request, nonce=nonce, **kwargs)

    def argv(*args, **kwargs):
        start = b"\x1e" + nonces[get_ident()].encode("ascii") + b" start\n"
        program = (
            "import sys,time\n"
            f"sys.stdout.buffer.write({start!r}); sys.stdout.buffer.flush()\n"
            f"sys.stderr.buffer.write({start!r}); sys.stderr.buffer.flush()\n"
            "sys.stdout.buffer.write(b'ready'); sys.stdout.buffer.flush(); time.sleep(30)\n"
        )
        return [getattr(sys, "_base_executable", sys.executable), "-c", program]

    def spawn_owned(*args, **kwargs):
        child = spawn(*args, **kwargs)
        children.append(child)
        return child

    def received(self, payload):
        result = capture(self, payload)
        if b"ready" in self.data:
            ready.add(get_ident())
            if len(ready) == 2:
                delivered.set()
        return result

    def wait(*args, **kwargs):
        assert delivered.wait(10)
        monkeypatch.setattr(batch, "wait", real_wait)
        raise KeyboardInterrupt

    def apply(vm, *args, **kwargs):
        name, user = kwargs["agent_name"], args[3]
        attempted.append(name)
        access = VMAccess(
            vm_name=vm.name,
            host=vm.tailscale_host,
            user=user,
            identity=Agent(name, user),
            identity_file=tmp_path / "key",
            log=lambda request, result: logs.append(result),
        )
        try:
            access.run(Command(("true",), deadline=10))
        finally:
            finished.append(name)

    def worker(work, **kwargs):
        projections.append(work.values)
        return execute(work, **kwargs)

    def close_resolver(resolver):
        assert len(finished) == 2 and all(child.poll() is not None for child in children)
        assert all(not projection for projection in projections)
        close(resolver)
        closes.append(True)

    def failed_notice(*args, **kwargs):
        raise OSError("output unavailable")

    monkeypatch.setattr(client, "resolve_ssh", lambda: SSHClient("unused-local-test-client", (9, 2)))
    monkeypatch.setattr(envelope, "message", framed)
    monkeypatch.setattr(ssh_process, "build_argv", argv)
    monkeypatch.setattr(ssh_process, "spawn", spawn_owned)
    monkeypatch.setattr(pump.Capture, "__call__", received)
    monkeypatch.setattr(pump, "_REAP_SECONDS", 10)
    monkeypatch.setattr(batch, "wait", wait)
    monkeypatch.setattr(initializer, "create_agent_on_vm", applying_no_files(apply))
    monkeypatch.setattr(_reinit_batch, "execute_agent", worker)
    monkeypatch.setattr(_reinit_batch, "render", lambda items: outcomes.extend(items))
    monkeypatch.setattr(Resolver, "close", close_resolver)
    if sink_failure:
        monkeypatch.setattr("agentworks.output.notice", failed_notice)
    with pytest.raises(KeyboardInterrupt):
        manager.reinit_agents(db, config, names=["first", "second", "third"], jobs=2, yes=True, interaction=REFUSE)
    assert sorted(attempted) == sorted(finished) == ["first", "second"]
    assert len(children) == 2 and all(child.returncode is not None for child in children)
    assert all(pipe is None or pipe.closed for child in children for pipe in (child.stdin, child.stdout, child.stderr))
    assert len(logs) == 2 and all(isinstance(result.completion, Unknown) for result in logs)
    assert [result.status for result in outcomes] == ["canceled", "canceled", "skipped"]
    assert closes == [True] and not cancellation.requested()
