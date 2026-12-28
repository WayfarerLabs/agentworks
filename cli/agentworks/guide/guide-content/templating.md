---
description: Use managed user and resource context in fields that support interpolation.
index-order: 46
---

# Runtime templating

Use `${agw:NAME}` references to make reusable configuration follow its consuming user or resource.
For example, this env declaration follows the target user's home directory:

```yaml
env:
  TOOL_CONFIG_DIR: "${agw:user_home_dir}/.config/tool"
```

## Find a supported field

Interpolation is opt-in for each configuration field. `agw resource explain` and
`agw resource sample` identify interpolated values, including individual list elements. Use the
reference for the component being configured:

```sh
agw resource explain session-template
agw resource explain harness-integration/shell
agw resource explain harness-integration/codex
agw resource explain user-install-command
```

The invocation supplies the facts it knows. A session knows its workspace; VM and user setup do not
acquire workspace or session context just because a reference asks for it. An unavailable value
produces a located error. Rendering does not read the workstation's environment or the target user's
shell variables.

<!-- agw:include path="_guide_sources/docs/arch/runtime-context.md" heading="Context values" -->

## Inspect before use

`agw env show --session NAME` previews the env that session's next launch gets, without a VM
connection. The values are the ones each scope last applied, those its features emitted included,
with the session's own current declaration. It keeps secrets redacted and does not inspect a running
process's environment. Use the command's `--help` for other resource selections.

An `env` or `files` edit reaches a VM, workspace or agent only when it is applied, by
`agw vm reinit`, `agw workspace repair` or `agw agent reinit`. A session applies its own `env` each
time it launches. The describe commands list the `env` and `files` changes that are waiting, and
`agw env show` lists the `env` ones. Both name the command that applies them, which also runs the
rest of the scope's setup.

Changing a reusable template affects every resource that uses it once each is applied. Inspect its
inherited values and affected resources before editing it; retaining the current configuration is a
valid choice. Rendering this guide performs none of those operations.

<!-- agw:include path="_guide_sources/docs/arch/runtime-context.md" heading="Syntax and literal text" -->

<!-- agw:include path="_guide_sources/docs/arch/runtime-context.md" heading="Secrets" -->

<!-- agw:include path="_guide_sources/docs/arch/runtime-context.md" heading="Commands and shell quoting" -->

<!-- agw:include path="_guide_sources/docs/arch/runtime-context.md" heading="Installer PATH contributions" -->

## Declared files

`files` sits beside `env` on a VM, admin, agent or workspace template and writes whole files at that
scope. A key is an absolute path for the VM, a path relative to the home for the admin or an agent,
and a path relative to the workspace root for a workspace. Each entry holds exactly one of `text`,
`secret` or `source`, and optionally the file's `mode`:

```yaml
files:
  .config/tool/config.toml:
    text: |
      endpoint = "https://tool.example.invalid"
  .config/tool/token: { secret: tool-token }
  bin/tool: { source: "file::~/team/bin/tool", mode: "0755" }
```

- `text` is literal: it takes no `${agw:...}` references, and nothing in it is expanded.
- `text` and `source` content is not secret: a VM file is world-readable, Agentworks records the
  content's digest in its database, and a workspace file travels in `vm backup` archives. Declare
  anything private as a `secret`.
- `mode` is a quoted octal string such as `"0755"`, permission bits only, that lets the file's owner
  read it. Without it a file takes its scope's mode: a VM file is 0644 and a VM secret file 0600, an
  admin or agent file 0600, and a workspace file 0660. A secret file's mode grants its group and
  others nothing, and a workspace file's must be one the workspace's ACL keeps, `"0660"` or
  `"0770"`, say.
- Owners are fixed by scope: root for a VM file, the account and its primary group for an admin or
  agent file, and the admin in the workspace's group for a workspace file.
- Applying the files warns, naming the paths, when it changes the mode or owner of an existing file
  that was not as last applied, or writes a file from an executable source that declares no `mode`;
  applying a changed `mode` draws no warning. Each warning says to declare a `mode`: in the
  template, or in an instance spec given to a create command, `agw agent reinit --spec` or
  `agw vm reinit --admin-spec`, whose entry for a key replaces the template's whole entry. A spec
  given to a reinit replaces the whole stored spec, so build it from the spec you authored and
  restate the rest of it. `agw agent describe NAME --output json` (or
  `agw vm describe NAME --output json` for the admin) shows the stored spec as a reference, not as a
  spec to pass back: it shows each `text` entry's digest in place of its content.
- A workspace takes no `secret` entry, since its group shares the file. Use `env`, or declare the
  file on an agent or the admin.
- A file already at a declared path with the same content is adopted: Agentworks records it as its
  own and removes it with its declaration. A file with other content there is refused before
  anything is written.
- Workspace files are not excluded from Git, unlike workspace artifacts. A written file the
  workspace's clone does not ignore draws a warning naming it, since Git can commit it.

`agw resource explain <kind>` gives each scope's path rules. `agw vm describe`, `agw agent describe`
and `agw workspace describe` compare the declarations with what was last applied, changing nothing.
`agw vm reinit` applies the VM's and the admin's files, `agw agent reinit` an agent's, and
`agw workspace repair` a workspace's, writing, rewriting or removing files on the VM to match the
declarations; leaving a changed declaration unapplied until the operator wants it is a valid choice.
Rendering this guide performs none of those operations.
