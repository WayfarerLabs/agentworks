# Inputs to the lifetime decision

- The
  [earlier session cgroup snapshot](../2026-09-12-transport-improv/inputs/session-cgroups-frd-2c406948.md)
  preserves the earlier requirements, including caller identity and compatibility questions. Treat
  it as historical input. Reconcile each requirement with the operator before design signoff.
- The [transport reset](../2026-10-20-transport-take2/frd.md#rulings-superseded-or-handed-on)
  assigns containment to a follow-up. Preserve the option of different protection profiles without
  building a generic framework in the experiment.
- [Next Steps](../2026-08-04-next-steps/target-state.md#observability-destinations-5-and-6)
  distinguishes session from run. Use that distinction for every lookup and stop.
- Debian's [systemd-run](https://manpages.debian.org/trixie/systemd/systemd-run.1.en.html) documents
  the asynchronous service and synchronous scope launch paths. The experiment must account for this
  difference when disconnecting the client.
- [Service lifetime](https://www.freedesktop.org/software/systemd/man/latest/systemd.service.html),
  [scope lifetime](https://www.freedesktop.org/software/systemd/man/latest/systemd.scope.html) and
  [kill policy](https://www.freedesktop.org/software/systemd/man/latest/systemd.kill.html) explain
  why losing the main process may have different effects. Check installed versions.
- The [kernel cgroup v2 interface](https://docs.kernel.org/admin-guide/cgroup-v2.html) exposes
  recursive population and subtree termination. An empty group says nothing about whether every
  intended process was originally included. A missing unit alone proves neither.

The unanswered question is which launch boundary preserves the Agentworks terminal contract and
provides reliable cleanup on supported guests. Documentation alone cannot resolve it.
