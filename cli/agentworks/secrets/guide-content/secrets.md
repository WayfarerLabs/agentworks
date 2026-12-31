---
description: Configure and verify named secrets without exposing their values.
index-order: 70
---

# Secret handling

Secret resources declare names and source mappings. A `secret-source` selects one `secret-backend`
implementation. Settings and `backend_mappings` name sources, not backend implementations. Registry
inspection exposes declarations and readiness, never resolved values.

Agentworks synthesizes the `env-var` and `prompt` sources, so the simple case needs no source
manifest. Use `agw resource sample secret-source` to start a source manifest and
`agw resource explain secret-backend/NAME` for its implementation contract. Use
`agw secret describe NAME` for a provider-aware, value-free preview. Use
`agw resource explain secret` for declaration fields, including optional delivery encoding, and
`agw resource sample secret` for a manifest to adapt.

The optional `onepassword` plugin supplies the 1Password backend, the `azure` plugin supplies Azure
Key Vault, and `macos-keychain` supplies native macOS file-keychain generic passwords. Enable the
selected plugin, declare its source, and map each secret to that source's lookup.
`agw resource explain secret-backend/onepassword` and
`agw resource explain secret-backend/azure-keyvault` show the current fields.
`agw resource explain secret-backend/macos-keychain` describes its explicit service/account lookup
and optional keychain path; omission selects the native default, never the full search list. Use
`agw guide show concept-azure` for Azure documentation links.

Both `agw secret describe NAME` and `agw secret verify NAME...` default to no operator impact. A
backend may still read a provider value and safely discard it when it can do so without operator
action. Use either command's `--allow-interaction` only when previewing those exact names is covered
by the operator's instruction, and state the possible prompt, biometric, app, browser, device, or
renewed-authentication effect first. The flag permits backend-classified operator action and makes
the answer definitive; it never returns the value. If declined, keep the no-impact result and do not
inspect the sources broadly.

For macOS Keychain, allowed preview and resolution can unlock a keychain or persist an access grant
for the executing Python interpreter, potentially allowing other scripts using it. Ending the
operation does not undo grants or lock a shared keychain again. Zero-impact preview suppresses
native UI and can remain indeterminate. This backend reads traditional file-keychain generic
passwords; Apple Passwords, iCloud/data-protection items and Internet passwords are separate stores.

Global `--non-interactive` is independent: it only disables TTY interaction, even if a terminal is
present. It does not disable presentation or out-of-band provider work. It is not an unattended
fail-fast mode, so app authentication may request approval and wait for the source timeout. Use
`env-var` or provider authentication known to be unattended, such as supported 1Password service
account or Connect credentials, for unattended work.

An `env` entry `{secret: NAME}` takes effect when its VM, workspace, agent or session is applied,
which records the secret's name and never its value. Each shell and session launch then resolves the
current value, so rotating a value needs no further step. Naming a different secret is an `env`
change, which waits until that resource is applied. `agw env show` lists the secret names in use.

A `files` entry `{secret: NAME}` on a VM, admin or agent template writes the secret's value to a
file and keeps it there at rest for the life of that scope, while an `env` secret's value is never
persisted to disk. A feature can keep such a file too, for a secret named in its config:
`agw resource explain feature/NAME` says which fields do. A workspace takes no secret file, since
its group shares its files. The `files` record holds the secret's name, the identity of the file
written and, for a lookup that selects a provider item (a 1Password or Azure Key Vault tag lookup),
that item's name or ID, never the value or a digest of it. A rotated secret is therefore not shown
as a pending change. `agw vm describe` and `agw agent describe` show the recorded item as
`last_selected_identifier`: what the last application read, not what matches now. `agw vm reinit`
writes the current value of the VM's and the admin's secret files, and `agw agent reinit` an
agent's. A VM secret file is 0600 by default and root's alone, and a declared mode stays owner-only,
so a secret every agent needs is declared on each agent, for example on an agent template they
share. `agw guide show concept-templating` covers declaring files.

Never display, log, or retain a resolved secret. Pass it only to the authorized sink. Secret values
may contain structured multiline text; source verification proves resolvability, not suitability for
every sink. Each sink enforces its own shape.
