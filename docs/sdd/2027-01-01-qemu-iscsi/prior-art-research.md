# Evidence and open questions

## Repository precedents

- The [VM platform contract](../../../cli/agentworks/capabilities/vm_platform/base.py) defines
  retained failures, placement metadata and lifecycle retry behavior. Reuse that contract.
- The [Proxmox implementation](../../../cli/agentworks/plugins/proxmox/guest_agent.py) uses a guest
  agent. Keep the shared [root script protocol](../../../cli/agentworks/execution/root_script.py)
  and replace the transport with a private host socket.

## Disposable pilot outside the shipped CLI

A private QEMU build with Apple hardware acceleration and native iSCSI booted an ARM64 Trixie guest
from a 12 GiB TrueNAS logical unit. The host wrote the image directly. A checksum stored under the
workspace root verified a file under home after a clean power off and fresh launch. A prototype
executed a root script through SSH and the guest agent, recovered a deliberate nonzero exit status
and read guest SSH host keys.

The pilot demonstrates feasibility on one host. It does not establish production readiness. A
restricted guest could still use the control channel while selected private destinations were
unreachable, but the pilot never joined a tailnet. A small synchronous write test took about 17 ms
per transcript flush at the median on spinning disks. Evaluate representative workloads before
recommending a storage tier.

## Assumptions rejected

An interactive SSH connectivity check cannot establish durable storage access. The pilot lost
connectivity after logout in two detached sessions. A user launch job could not reach the server
even initially. A separate web request reproduced the failure independently of the hypervisor.
[Apple's local network privacy guidance](https://developer.apple.com/documentation/technotes/tn3179-understanding-local-network-privacy)
suggests a hypothesis. The cause and supported supervision mechanism remain open.

A clean reboot provides no evidence of safe storage loss handling. Test competing initiators,
interruption and recovery before allowing real workloads. No storage fencing mechanism has yet
passed those tests.
