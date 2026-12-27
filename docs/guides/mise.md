# Using mise with agentworks

[mise](https://mise.jdx.dev/) is a polyglot tool version manager that agentworks installs by default
on all VMs. It provides a unified way to install CLI tools (terraform, adr-tools, node, python,
etc.) with optional integrity verification via lockfiles.

## How it works

Agentworks handles three things:

1. **Installing mise** via apt (system-wide, available to all users)
2. **Shell activation** via per-user `.agentworks-rc.sh` (works for bash and zsh)
3. **Per-user tool setup** based on your agentworks config

Everything else (lockfile management, version resolution, backend selection) is delegated to mise
itself. Agentworks does not reinvent mise's integrity mechanisms.

## Quick start

Add packages to your admin template, as a YAML manifest in `~/.config/agentworks/resources/`:

```yaml
apiVersion: agentworks/v1
kind: admin-template
metadata:
  name: default
spec:
  mise_packages: [terraform@1.14.5, adr-tools@3.0.0]
```

Resource declarations in `config.toml` are not loaded at runtime. If you still have a classic
`[admin.config]` declaration, rewrite it as an admin-template manifest; see
[upgrading-to-0.14.md](upgrading-to-0.14.md).

Run `agw vm create <name>` or `agw vm reinit <name>` and the tools will be available.

## Config reference

The `mise_*` settings are available on the admin template (for the admin user) and on agent
templates (for agents). Mise is installed as a system package by default. Set `mise_enabled: false`
on the VM template to skip its apt repository and package, per-user configuration, installation,
activation, and managed shim PATH. Existing installations and tools remain on disk; native
[npm CLI packages](npm.md) are independent of this setting.

```bash
agw resource explain admin-template   # every field, with types and defaults
agw resource explain agent-template
```

The sections below cover what those field descriptions cannot: how the pieces combine, and what each
one is for.

### Agents

Agents default to nothing. They only get mise tools if explicitly configured in an agent template:

```yaml
apiVersion: agentworks/v1
kind: agent-template
metadata:
  name: default
spec:
  mise_packages: [terraform@1.14.5]
```

## Lockfiles

Mise lockfiles (`mise.lock`) contain per-platform checksums and URLs for tool versions. When a
lockfile is present, `mise install --locked` verifies downloads against it. This is mise's own
integrity mechanism, not something agentworks invented.

### Creating a lockfile

On any machine with mise installed:

```sh
# Write a mise.toml with your tools
cat > mise.toml << 'EOF'
[tools]
terraform = "1.14.5"
adr-tools = "3.0.0"
EOF

# Generate the lockfile
mise settings lockfile=true
mise lock

# The lockfile is now at mise.lock
cat mise.lock
```

Not all tools support checksums. Tools installed from GitHub source archives will have URLs but no
checksums in the lockfile. Tools with pre-built binary releases may have both. Check the generated
lockfile to see what your tools support.

### Providing a lockfile to agentworks

Point `mise_lockfile` at your lockfile using a local path or a [source reference](source-refs.md):

```yaml
spec:
  mise_packages: [terraform@1.14.5, adr-tools@3.0.0]
  mise_lockfile: ~/.config/agentworks/mise.lock
```

Or from a git repository:

```yaml
spec:
  mise_packages: [terraform@1.14.5, adr-tools@3.0.0]
  mise_lockfile: git::https://github.com/myorg/tool-locks.git//mise.lock?ref=v1.0
```

Git source references are fetched after git credentials are configured, so private repos work.

### Locked vs unlocked behavior

When a lockfile is present:

- Agentworks runs `mise install --locked`.
- If all packages are in the lockfile, everything is verified and installed.
- If some packages are missing from the lockfile:
  - **`mise_allow_unlocked: false`** (default): the install fails for those packages. You see which
    ones are missing.
  - **`mise_allow_unlocked: true`**: a warning is logged for the missing packages, and they are
    installed without verification.

When no lockfile is present, `mise install` runs without `--locked` (no verification).

## Sequencing

Understanding the init ordering matters if your dotfiles also configure mise. The order is the same
for the admin and for every agent:

1. **Mise config write.** When `mise_packages` is set, agentworks writes
   `~/.config/mise/config.toml` from it.
2. **Dotfiles sync.** Your dotfiles can override the mise config, or provide their own lockfile.
3. **Mise lockfile fetch.** If `mise_lockfile` is set, it is copied last, overriding anything the
   dotfiles put there.
4. **Mise install.** It runs with the final config and lockfile, whenever `mise_packages` or
   `mise_lockfile` is set or the home has a config (one your dotfiles supplied counts), and prunes
   on reinit as `mise_prune_on_reinit` says.
5. **npm packages.** Enabled native npm declarations install independently after the mise attempt.
6. **User install commands.** They run after both package installers, with mise's shims on their
   `PATH` (behind the install commands' own `path` entries), on a first create as on every reinit.

The profile that carries the shims is written before the first step, so the dotfiles installer and
the mise install see it too. If your dotfiles installer replaces `~/.profile`, Agentworks adds its
source line back before npm and the user install commands. Start a new login shell after
reinitialization to load changed managed profile settings.

This means:

- If your dotfiles provide a complete `~/.config/mise/config.toml`, you can omit `mise_packages`.
- If your dotfiles provide a `~/.config/mise/mise.lock` and you have no `mise_lockfile` set, the
  dotfiles lockfile is used as-is.
- If you set `mise_lockfile` explicitly, it always wins over a dotfiles-provided lockfile. This is
  intentional: an explicit lockfile in the agentworks config is a deliberate policy decision that
  should not be silently overridden by dotfiles.
- Agentworks never writes the config or the lockfile through a symbolic link. If your dotfiles
  install links `~/.config/mise/config.toml` (or the directory) into the checkout, the next reinit
  leaves it alone and warns while `mise_packages` is set: let the dotfiles own the config and drop
  `mise_packages`, or stop linking it.
- An explicit `mise_lockfile` that cannot be published, because its source cannot be read or a link
  or anything other than a regular file is at `~/.config/mise/mise.lock`, warns and skips that
  account's mise install and prune, since installing would use whatever lockfile, or none, is
  already there. Remove the link or let the dotfiles own the lockfile and drop `mise_lockfile`, then
  reinit.
- A git dotfiles checkout at `~/.config/mise` itself cannot be combined with `mise_packages`: the
  config write creates that directory first, so the clone then finds it in place and the sync fails.
  Let the dotfiles own the config and drop `mise_packages`, or check the dotfiles out elsewhere.

## Release age filtering

The `mise_minimum_release_age` setting filters out tool versions newer than the specified age. This
provides defense-in-depth against supply chain attacks on newly published versions.

```yaml
spec:
  mise_minimum_release_age: 7d # reject versions less than 7 days old
```

Supports relative durations (`7d`, `90d`, `6m`, `1y`) and absolute dates (`2024-06-01`). This only
affects fuzzy version requests (e.g., `latest`, `node@20`). Explicitly pinned versions (e.g.,
`terraform@1.14.5`) bypass the filter.

Agentworks writes the value to the account's mise configuration as mise's `minimum_release_age`. A
mise older than 2026.4.22 ignores that setting, so the filter does not apply; `agw vm reinit`
upgrades mise.

## Disabling mise activation

Mise is always installed as a system package. To disable shell activation (so mise tools are not
automatically available in shells), set `mise_activate: false` in your admin or agent template. The
`mise` binary will still be available but tools will not be on PATH unless explicitly invoked via
`mise exec`.
