# Native plugin research

Research date: 2026-12-07. Effort lead: `wf-agw-neon`.

## Inventory safety recheck, 2026-12-13

The configured backend report at `c828d286b` established two additional native boundaries: an
unrelated inventory row can omit `source`, and account-wide listing can delete an unrelated import
registration when that package directory is missing. The lead's isolated factual scout reproduced
both on released 1.5.25 and latest stable 1.5.30. The official ARM64 updater manifest reported
1.5.30; the downloaded archive matched its full SHA-512. The measured ELF SHA-256 was
`6c4c301c7aaf7387d9dfd79fdee3a6807b7a65834e99b9652be7162e063c29df`.
[Official release manifest](https://antigravity-cli-auto-updater-974169037036.us-central1.run.app/manifests/linux_arm64.json).

Across 52 native commands in seven fresh offline profiles, JSON list removed the stale unrelated
import on both releases while retaining its saved settings. Plain list did the same on 1.5.30. With
the entire personal plugin root missing, that release emitted an empty inventory and reduced the
import manifest to `{"imports":null}`. Positional target and `--name` list requests failed with the
native restriction to `--json`; `plugin inspect` was unavailable. There was no established
target-scoped native observation alternative.

Before each causal command, the scout restored the same stale-registration baseline. Direct install
of another package, enable, uninstall and validate preserved the unrelated registration on both
releases; disable did so on 1.5.30. A real directory at the registered name preserved the row even
with an absent, malformed or differently named manifest. A regular file or dangling symlink also
preserved the row but was absent from inventory; a working directory symlink was followed and
listed. A bounded no-follow real-directory proof is therefore deliberately more conservative than
the observed native presence check. It provides the smallest existing safe filesystem boundary
before enumeration without inspecting every unrelated package's contents or predicting native
manifest semantics. It does not prevent an external process changing a path after preflight.

A native-valid package without an import row produced a source-less inventory row and default
enabled state. A synthetic registered row with an omitted source label was also readable by native
list. Native uninstall of a different package retained that registration, file bytes and exact
settings while normalizing the omitted source field to an empty string. This is preserved
registration semantics, not byte-identical shared import-document representation. No non-string
source compatibility was measured, so the adapter retains refusal for present malformed persisted
field types while allowing an omitted unrelated label.

The scout removed all seven profiles and the downloaded archive; the lead independently checked that
no profiles, associated processes or mount references remained and verified the executable hash.
Only the public binary, synthetic evidence and reproduction harness remain in owned scratch. These
native facts do not establish current corrected-wheel, managed-account, SSH or actual-interrupt
acceptance.

## Starting point

The work starts at `442c17a1537dd738a9e6a4ee0390f8436fbf21b0`, the fetched `origin/main` tip and
Agentworks 0.21.0 release merge. The existing Antigravity adapter maps preferences and publishes
native customizations/MCP, but it has no native plugin declarations. The shared native-plugin
reconciler declares `NativeTool = Literal["codex", "claude"]` and contains their native settings
keys. Adding a third literal alone would not provide Antigravity semantics.

## Current official interface

Google documents native plugins as versioned units containing skills, MCP servers, custom agents,
rules and lifecycle hooks. Shell commands install, list, enable, disable, uninstall and validate
plugins. Installation accepts built-in official/partner marketplace selectors, a GitHub repository
URL or a local plugin directory. Marketplace installation requires a signed-in account. These are
native capabilities, not evidence that Agentworks already manages them.
[Plugin management](https://antigravity.google/docs/plugins/).

The documented CLI installation root is `~/.gemini/config/plugins/<plugin_name>/`. Native discovery
also supports workspace customization roots; that does not make the user-scoped shell installer a
workspace-scoped installer. `agy plugin list --json` is documented to expose installed names,
enabled state, versions, sources, paths and component names. Exact runtime fields and whether they
establish source identity still require observation.
[CLI commands and location](https://antigravity.google/docs/plugins/#cli-shell-subcommands-agy-plugin),
[customization discovery](https://antigravity.google/docs/customization-discovery/).

Native plugin installation and usability are separate. Required plugin configuration can leave an
installation disabled pending a native setup dialog; OAuth can require browser interaction when an
MCP connection starts. Agentworks must not promise usable tools from an installation checkpoint
alone or make provisioning wait for those interactions.
[Plugin credential setup](https://antigravity.google/docs/plugins/#mcp-tools-and-credential-setup).

## Do not rely on

- The Agentworks system plugin named `antigravity` is not native `agy` plugin management.
- Antigravity does not acquire Claude/Codex settings keys or scope behavior by sharing an adapter.
- Successful native command exit alone does not establish identity, enablement or safe ownership.
- A component list does not prove that its tools are authenticated or its hooks have run.
- Prior native CLI 1.5.20 research is not evidence for the current native release.
- Documentation of a JSON example is not a measured inventory protocol.
- No custom marketplace registration operation has been established for this adapter.

## Measured native protocol

The official Linux ARM64 and AMD64 updater manifests both reported 1.5.25. The scout downloaded the
ARM64 archive, matched its SHA-512 to the official manifest and measured the binary's version. Its
28 bounded commands ran in two fresh filesystem-isolated, offline profiles, with HOME unchanged,
synthetic packages and zero model or authentication calls. Initial namespace setup failures preceded
native execution and are not native test failures.

Local installation worked without sign-in and used the package manifest's name, not the source
directory name. The installed files were byte-for-byte copies. Native list returned name, enabled
state, version, installed path, component names and the source label `antigravity`. Installing a
different directory with the same manifest name silently replaced the package. The label and path
were unchanged. Therefore this inventory identifies a present package but does not establish its
original source.

Native metadata outside the installed package was `~/.gemini/config/import_manifest.json`, whose
import row contained name, source format, timestamp and component types. It did not record the
original path, URL, commit or digest. The generated plugin manifest likewise retained only authored
package metadata. A separate Claude-format fixture reported source `claude-code` and converted a
command into a skill. These source labels identify formats, not origin associations.

Disable/enable toggled state without removing files. Uninstall removed the installed copy and import
row while preserving sources; a repeated uninstall printed success despite absence. Shell list
omitted a synthetic workspace plugin, and uninstall left that workspace directory intact. Native
command success alone proves neither removal nor workspace management.

Native group help exposed no custom marketplace registration or install-scope flag. Arbitrary
marketplace names were rejected. A GitHub URL reached native Git clone, failed on offline DNS and
cleaned its clone directory. Successful GitHub acquisition, authenticated marketplace installation,
required-variable setup and native automatic updates were not established by this lane. The native
scout removed its binaries, fixtures and profiles; only its evidence report remains in session
scratch. Local protocol observations do not establish Agentworks backend coverage.
[Release manifest](https://antigravity-cli-auto-updater-974169037036.us-central1.run.app/manifests/linux_arm64.json),
[installer](https://antigravity.google/cli/install.sh).

An additional fresh-profile synthetic-variable probe confirmed that a plugin requiring MCP variables
installs disabled. With closed stdin, native enable returned exit 1 immediately, retained that
disabled state and directed the operator to the interactive plugin UI. Seeding explicitly synthetic
configuration did not bypass the native setup requirement. Uninstall removed the target's entire
plugin configuration object, including MCP variable values, package and import row. An unrelated
disabled plugin, its configuration/import row, and an unrelated configuration entry survived. No
session, MCP server or hook was launched. This supports recording a disabled install before
attempting enablement and documenting plugin-specific configuration removal on withdrawal.

## Source composition

### Public-catalog package resolution

The checksum-verified 1.5.25 binary embeds two first-party public package feeds as its default
marketplace mappings. Both were fetched without credentials: the official feed had 28 packages and
the partner feed 93. All observed entries contained a unique name, version and archive source object
with `type`, HTTPS URL and full SHA-256. All archive URLs used `www.gstatic.com`.
[Official package feed](https://www.gstatic.com/antigravity/plugins/marketplace.json),
[partner package feed](https://www.gstatic.com/antigravity/plugins-partners/marketplace.json).

The scout downloaded only Firebase and Stripe archives, verified their complete declared hashes and
read their root manifests without execution. Both manifest names and versions matched their feed
entries. Native read-only validation of the Stripe ZIP returned exit 0 with no findings and left the
isolated profile empty. Named selectors did not work as native validator inputs. Supported
help/reference/settings documentation did not expose a customization-root or staging override.

This establishes an input source for a bounded package snapshot, not proof of account-authenticated
selector installation or account-specific entitlements. The adapter will capture the published
archive, verify its digest and manifest, then use the same local-directory install path as other
snapshots. This resolves the pre-install identity gap without guessing a selector's manifest name or
copying account credentials. Feed locations and source schema are an explicit upstream seam;
unsupported or changed forms refuse before mutation. The feeds were observed as native defaults, not
documented as a stable external API. Product-native and backend acceptance remain separate.

The pinned-main code scout traced setup claim/checkpoint composition and existing native-plugin
conventions. Two observed composition points require deliberate handling: MCP defaults to the prior
claim tuple, so a later MCP checkpoint must receive updated plugin claims; Antigravity discovery's
current broad prior-claim root check must not conflate plugin state with unrelated artifact roles.
These are source observations, not reproduced native failures.

The native setup contract already provides a private per-user operation, explicit checkpoints,
source identity and optional SHA-256 claim metadata. No new database schema is indicated by these
findings. The installed package's version alone cannot replace identity or content evidence. A
bounded agy-specific ownership protocol must describe conservative handling of package changes and
unverifiable existing installations before implementation starts.

## Native directory creation and ownership

The configured backend tester reproduced a valid local package ownership failure on both macOS and
Windows controller routes to Lima, in admin and agent scopes. Native installation recreated `0755`
source directories as `0750` under the managed `umask 027`. File bytes matched, but stage/raw native
execute-bit hashes differed, so installation was not claimed and later withdrawal left it enabled.
The report is pinned to the first Ready head `207193d87`; it supplies measured backend evidence, not
authorization. The lead accepted it within the existing correction allowance.

Two isolated native matrices then used 48 commands on `agy` 1.5.25 across 16 cases. ACL-free
directories were created as `0755` under `022` and `0750` under `027`, independent of source mode.
An inherited default ACL also produced `0750` under `022`; that control refutes a prediction based
on umask alone. All 736 matched regular-file instances retained their full sampled modes, bytes and
types. Exact production capture shapes and independent directory-creation controls were included.
These observations do not infer the native copy implementation or promise future-version behavior.

The design therefore separates initial package equivalence from recorded physical ownership.
Normalize directory execute bits only when verifying an acknowledged fresh install, and preserve the
full actual installed raw fingerprint for later checks. Keep unowned adoption and unknown receipt
recovery conservative. Computing both hashes in the same existing walk avoids destination probes,
account-policy changes and new persisted fields.

## Sources and evidence quality

Round-one private checks confirmed two relevant source boundaries. GitHub owner/repository identity
is case insensitive, while Git URL-scoped settings and prefix rewrites can depend on the declared
path spelling. An offline rewrite witness selected a fixture mirror for a mixed-case declaration and
bypassed it after lowercasing. Keep the canonical ownership key separate from the acquisition URL;
this needs no new persistent state.
[GitHub repository identity](https://docs.github.com/en/rest/repos/repos#get-a-repository),
[Git URL configuration](https://git-scm.com/docs/git-config).

The documented Git LFS pointer format requires files below 1,024 bytes. Its on-disk decoder enforces
that limit and recognizes current and historical version headers with outer Unicode whitespace. The
checkout stream decoder also tolerates some padded input outside the documented format. The
adapter's completeness check follows the supported pointer format during its existing staged digest
pass; ordinary installed-tree observation continues to hash actual bytes for guarded cleanup. This
is a bounded completeness refusal, not a new Git LFS downloader.
[Pointer format](https://github.com/git-lfs/git-lfs/blob/main/docs/spec.md#the-pointer),
[pointer decoder](https://github.com/git-lfs/git-lfs/blob/main/lfs/pointer.go),
[checkout stream decoder](https://github.com/git-lfs/git-lfs/blob/main/commands/command_smudge.go).

| Source                             | Role                                           | Limits                                                                                    |
| ---------------------------------- | ---------------------------------------------- | ----------------------------------------------------------------------------------------- |
| Current main source at `442c17a15` | Authoritative existing Agentworks contracts    | Does not establish upstream native behavior                                               |
| Google's plugins documentation     | Primary documented native interface            | Runtime protocol and failure behavior still need measurement                              |
| Google's discovery documentation   | Primary documented native scope and precedence | Does not establish Agentworks ownership                                                   |
| Isolated native 1.5.25 scout       | Measured local lifecycle and metadata          | No authenticated marketplace or successful GitHub install; no Agentworks backend coverage |
| Git URL configuration              | Primary account routing behavior               | Offline witnesses do not test real credentials                                            |
| Git LFS pointer decoder            | Primary supported pointer-header behavior      | Does not establish Antigravity runtime or backend behavior                                |
