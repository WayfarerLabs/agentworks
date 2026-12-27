# Changelog

## [0.22.0](https://github.com/WayfarerLabs/agentworks/compare/v0.21.0...v0.22.0) (2026-12-27)


### ⚠ BREAKING CHANGES

* **sessions:** {{session_name}} and {{workspace_name}} are no longer substituted. Use ${agw:session_name} and ${agw:workspace_name}.
* **workspaces:** agw workspace copy is removed. Use Git, or agw vm scp -r or agw agent scp -r with --workspace, to duplicate a working tree. Existing copied workspaces are unchanged. See docs/guides/upgrading-to-0.22.md.
* **secrets:** 1Password values now keep the carriage returns op writes, which earlier releases turned into line feeds, and op output is always read as UTF-8. Values that are not valid UTF-8 fail as malformed-value instead of unexpected, and failures with undecodable error text now report their actual reason. See docs/guides/upgrading-to-0.22.md.
* **secrets:** An Azure Key Vault read refused for a missing permission now reports the reason permission-denied instead of lookup-rejected, in the JSON output of agw secret describe and agw doctor and in human output; scripts that match lookup-rejected to detect denied access should match permission-denied as well. Status and exit codes are unchanged. See docs/guides/upgrading-to-0.22.md.
* **workspaces:** Workspace declarations no longer accept tmuxinator; remove the field from manifests and instance specs. Stored settings migrate automatically, and named consoles replace generated workspace projects.
* **completion:** Bash completions require the standard bash-completion library loaded in the executing shell. The CLI remains usable without completions, and Zsh completions keep their existing behavior.
* **vm:** VM create, reinit and rekey enable subnet-route acceptance by default; use --no-accept-routes to disable it. VM create and rekey request the bare VM name unless --hostname-prefix is supplied, so existing MagicDNS clients may need updating.
* **completion:** Generated Bash completions require compopt (Bash 4.0 or newer). Open a newer Bash or use Zsh for completions. The CLI itself remains usable from older Bash.

### Features

* **cli:** add vm and agent scp commands ([8bb1dfd](https://github.com/WayfarerLabs/agentworks/commit/8bb1dfdc0014ff12045adee0084a7463195168e7))
* **cli:** copy files through managed VM and agent accounts ([5a3abe2](https://github.com/WayfarerLabs/agentworks/commit/5a3abe2c93a7cb6ec012fd46d10ff7ffd7f2db9c))
* compare a declared set with its applied record, kind-neutrally ([eae898c](https://github.com/WayfarerLabs/agentworks/commit/eae898cab76141317bdd00e08121d11565f31d57))
* declared files on VM, account and workspace templates ([8530cdb](https://github.com/WayfarerLabs/agentworks/commit/8530cdb3056f41e1d489d1b48b073b2fe37c35ae))
* **execution:** add an operator network-latency allowance to remote deadlines ([fa22cbe](https://github.com/WayfarerLabs/agentworks/commit/fa22cbec9368fbc0367cb769bfc685998ab920db)), refs [#1045](https://github.com/WayfarerLabs/agentworks/issues/1045)
* **execution:** observe a batch of paths in one request ([831efdf](https://github.com/WayfarerLabs/agentworks/commit/831efdf38687d3b26d7a57615c2e4dc98b48450b))
* **execution:** report the identity of a written file and remove by it ([5b38524](https://github.com/WayfarerLabs/agentworks/commit/5b385249b1472db01c1896ff3d69cc33fb2bdbc2))
* **files:** apply a component's declared files under the lock ([1a775e4](https://github.com/WayfarerLabs/agentworks/commit/1a775e4bb2f2dab2de64fc6f00001f62340e5848))
* **files:** apply a workspace's declared files in workspace create and session create ([a25ba3e](https://github.com/WayfarerLabs/agentworks/commit/a25ba3e00ab2a034c70bba0f709ad696745ce1d8))
* **files:** apply a workspace's declared files in workspace repair ([c1160f6](https://github.com/WayfarerLabs/agentworks/commit/c1160f687b5e9d285f41b5137bd07e248e1b9e78))
* **files:** apply an agent's declared files in agent create, reinit and session create ([06aae66](https://github.com/WayfarerLabs/agentworks/commit/06aae666fd064411ec9bff2dcdc30cc5cf52cf66))
* **files:** apply the VM's and the admin's declared files in vm create and reinit ([511ec0c](https://github.com/WayfarerLabs/agentworks/commit/511ec0c57a21203ca5b95e2e28874c0c918c339a))
* **files:** carry a source's executable bit and capture a batch's sources once ([878e3e6](https://github.com/WayfarerLabs/agentworks/commit/878e3e6097b31c3cc12382c6da7ad46f7ca6e9fe))
* **files:** compare declared files with their record in describe ([d2719b8](https://github.com/WayfarerLabs/agentworks/commit/d2719b834f0d4acf398b7e8f720b8cbfe55464e9))
* **files:** declare a file's mode per entry ([71974c4](https://github.com/WayfarerLabs/agentworks/commit/71974c47a8f223ba7a5fb0eea8d616235f556963))
* **files:** declare files on the VM, admin, agent and workspace templates ([39f9406](https://github.com/WayfarerLabs/agentworks/commit/39f9406ec6c008d1960492a26d932d8e21dce99e))
* **files:** guard an agent's dotfiles checkout outside its home ([c8feb3a](https://github.com/WayfarerLabs/agentworks/commit/c8feb3ab07e09785e43e070d02e089a6e20d1d1a))
* **files:** keep a declared tmuxinator project through vm reinit ([8adaf52](https://github.com/WayfarerLabs/agentworks/commit/8adaf522de333bd3734e1fe59b8415e9d08e11ec))
* **files:** keep harness setup off an owner's declared files ([6c6eebe](https://github.com/WayfarerLabs/agentworks/commit/6c6eebe83e11ed2b7a5600c87552f4a50c4e2164))
* **files:** name each path the files step writes, adopts and removes ([b76d7b5](https://github.com/WayfarerLabs/agentworks/commit/b76d7b56eb2f36f2f40abad5db62a23bf33f19e9))
* **files:** name the missing parents of an absent observed path ([91b23e5](https://github.com/WayfarerLabs/agentworks/commit/91b23e5393fd7e87464b1ef7b3ec306730495bd6))
* **files:** prepare a component's declared files before its lock ([a9cac22](https://github.com/WayfarerLabs/agentworks/commit/a9cac2233db8169aeb8eacf2d4444a6f5f9d4e05))
* **files:** record a scope's applied files ([ac92087](https://github.com/WayfarerLabs/agentworks/commit/ac9208743f4c7140aabf1148d0ef0aafbc74389a))
* **files:** record which provider secret a file came from ([54ba3ad](https://github.com/WayfarerLabs/agentworks/commit/54ba3adcd229599fdfd35a210d8496c4d6eeb3fd))
* **files:** record which provider secret a tag lookup selected ([35b5afd](https://github.com/WayfarerLabs/agentworks/commit/35b5afd6a18b84f412d7efb1970fae899cdc59dd)), refs [#1079](https://github.com/WayfarerLabs/agentworks/issues/1079)
* **files:** warn of pending files where a command composes a scope ([60424f1](https://github.com/WayfarerLabs/agentworks/commit/60424f1be05f7fc6425d6364a4bdf7a05a07d856))
* **files:** warn wherever the files step assumes permissions ([712d41f](https://github.com/WayfarerLabs/agentworks/commit/712d41f502418cb38fb6ed8f032a8e63da4b5aa9))
* integrate native Antigravity plugin management ([cba271b](https://github.com/WayfarerLabs/agentworks/commit/cba271b0ffff8b023dbe995f0620e1aa1214b941))
* look up Key Vault secrets by tags ([14e8401](https://github.com/WayfarerLabs/agentworks/commit/14e840110c607c2ebb45a0fb6f6e575ec9d67d0f)), refs [#1075](https://github.com/WayfarerLabs/agentworks/issues/1075)
* manage native Antigravity plugins ([c84ddbd](https://github.com/WayfarerLabs/agentworks/commit/c84ddbde8b86ccbdbf7bd55e1b4e860e43145006))
* manage native Antigravity user plugins ([ff70c2c](https://github.com/WayfarerLabs/agentworks/commit/ff70c2ce59de56a6aa7dd95ce71bac28066d52b4))
* name the secret a Key Vault tag lookup selected in previews ([3e82636](https://github.com/WayfarerLabs/agentworks/commit/3e82636b4088251c3f130526031968655672e130)), refs [#1075](https://github.com/WayfarerLabs/agentworks/issues/1075)
* **onepassword:** look up an item by its tags ([bbcfd93](https://github.com/WayfarerLabs/agentworks/commit/bbcfd93db561de8fc85335e6b827b650460105c4))
* **onepassword:** record which item a secret file came from ([b343b0e](https://github.com/WayfarerLabs/agentworks/commit/b343b0e4abe4ff9eb80152e90b7c7bb7e9a810ed))
* **onepassword:** record which item a secret file came from ([011867a](https://github.com/WayfarerLabs/agentworks/commit/011867a49ebad1554e534b9393142f86c8cf939c)), refs [#1078](https://github.com/WayfarerLabs/agentworks/issues/1078) [#1079](https://github.com/WayfarerLabs/agentworks/issues/1079)
* **output:** warn once per key per request, and mark batch workers ([73e69b6](https://github.com/WayfarerLabs/agentworks/commit/73e69b6fb046ef8e67602a8b4b7b4636f20fa198))
* **secrets:** add per-secret base64 delivery encoding ([58c646a](https://github.com/WayfarerLabs/agentworks/commit/58c646a8042545ee0a74b0297d93e7b4b94958bb))
* **secrets:** add per-secret base64 delivery encoding ([438538a](https://github.com/WayfarerLabs/agentworks/commit/438538a9f38b6cbe25322d17a280d58224b9d9a1))
* **secrets:** look up 1Password items by tags ([5b8491e](https://github.com/WayfarerLabs/agentworks/commit/5b8491e33d06be936f511d22bdf0138452cb0ce3)), refs [#1078](https://github.com/WayfarerLabs/agentworks/issues/1078)
* **secrets:** look up Azure Key Vault secrets by tags ([cbf894b](https://github.com/WayfarerLabs/agentworks/commit/cbf894b70f3c122a94be319e06cbe9c88b7aff91))
* **secrets:** report a denied permission as its own failure ([7b3c54c](https://github.com/WayfarerLabs/agentworks/commit/7b3c54c1bd400b1616dde42d56abbd7b6cc14fbd)), refs [#1075](https://github.com/WayfarerLabs/agentworks/issues/1075)
* **sessions:** remove the {{session_name}} and {{workspace_name}} placeholders ([85d009e](https://github.com/WayfarerLabs/agentworks/commit/85d009eaf532a267db5e72c2b3d52a773faa7342))
* **templates:** rename mise_install_before to mise_minimum_release_age ([0a3d4fd](https://github.com/WayfarerLabs/agentworks/commit/0a3d4fd415aec589652d4e31b851032b707426e9))
* **templates:** rename mise_install_before to mise_minimum_release_age ([196a48d](https://github.com/WayfarerLabs/agentworks/commit/196a48d249dff766217037a20379027d00eadc17)), refs [#843](https://github.com/WayfarerLabs/agentworks/issues/843)
* **vm:** configure Tailscale routes and node names ([07c8dc2](https://github.com/WayfarerLabs/agentworks/commit/07c8dc2e3a10aee1de398721114fb8e55311ec8c))
* **vms:** let Windows back up VMs with instance specs ([b65fbea](https://github.com/WayfarerLabs/agentworks/commit/b65fbea69f0bb37b967fd9010f846d6dc079eb4c))
* **vms:** let Windows back up VMs with instance specs ([edba9b6](https://github.com/WayfarerLabs/agentworks/commit/edba9b6b218ab9452096070f3a76d65d95e29c9b))
* warn of a composed scope's pending applied-set changes ([d40f263](https://github.com/WayfarerLabs/agentworks/commit/d40f26321a30fc04086a7bcaa896e7bbcaf1d804))
* **workspaces:** remove workspace copy ([3912f8b](https://github.com/WayfarerLabs/agentworks/commit/3912f8b8318bc1ce934ac25aaad2911b0e486fe1)), refs [#1089](https://github.com/WayfarerLabs/agentworks/issues/1089) [#1048](https://github.com/WayfarerLabs/agentworks/issues/1048)
* **workspaces:** retire tmuxinator compatibility ([f8be888](https://github.com/WayfarerLabs/agentworks/commit/f8be888ee2724ae6a1cbbaadb9ed77d94cf51f42))
* **wsl2:** warn about short idle timeouts during create ([c421608](https://github.com/WayfarerLabs/agentworks/commit/c4216082ef096c68f825a7801a4edee6074578a1))
* **wsl2:** warn about short idle timers during create ([cab4186](https://github.com/WayfarerLabs/agentworks/commit/cab418661902d15039168d08f1287559918e605d))


### Bug Fixes

* activate the user facet in the bundled example agent templates ([d2343d3](https://github.com/WayfarerLabs/agentworks/commit/d2343d3985cd65ec1705d7f7831952fa04fb60ac))
* activate the user facet in the bundled example agent templates ([c615bba](https://github.com/WayfarerLabs/agentworks/commit/c615bba1e34c3d0e728a13ea800905a563f0949c))
* **agent:** classify each line of the batch reinit summary by its outcome ([e4aa489](https://github.com/WayfarerLabs/agentworks/commit/e4aa4890d1fa0e83fba80df3fe98823ff75ed181))
* **agent:** classify each line of the batch reinit summary by its outcome ([d06b003](https://github.com/WayfarerLabs/agentworks/commit/d06b003a4d5c2f4c2128db4179fc4e60d8d9d0fa))
* **agent:** count warnings from every stage of a batch reinit ([9688b65](https://github.com/WayfarerLabs/agentworks/commit/9688b654af863ae2ec1554fd42e73f2cc269740f))
* **antigravity:** preserve unrelated plugin registrations during setup ([024ef3e](https://github.com/WayfarerLabs/agentworks/commit/024ef3e68e20e7a90bd676d465b0961ce41af869))
* **azure:** clearer errors and docs for Key Vault tag lookups ([323a168](https://github.com/WayfarerLabs/agentworks/commit/323a168d08b71d505ee426de119eb82c8693bfaf))
* **cli:** allow credential lookup with read-only state ([5fded3b](https://github.com/WayfarerLabs/agentworks/commit/5fded3bbc18461dd71cf63f717153d0063f2f0f3))
* **cli:** coordinate named-workspace file copies ([c49060e](https://github.com/WayfarerLabs/agentworks/commit/c49060ea1550a9c1b55957884490963f86e822de))
* **cli:** exclude upload staging from recursive copies ([bc83cc6](https://github.com/WayfarerLabs/agentworks/commit/bc83cc6fd261f27462ef8f5e7414b1132e9fafb9))
* **cli:** keep vm create's log free of secrets and its failures traceable ([4f47200](https://github.com/WayfarerLabs/agentworks/commit/4f472000272d2901a5555fcd4ec40e2487218176))
* **cli:** mark every post-join rekey failure as unsafe to rerun ([db4aba1](https://github.com/WayfarerLabs/agentworks/commit/db4aba1738807ddc213ed3f982475c755a0ecab6)), refs [#1045](https://github.com/WayfarerLabs/agentworks/issues/1045)
* **cli:** read credential helper lock without write access ([9ed2d0d](https://github.com/WayfarerLabs/agentworks/commit/9ed2d0d8b1f71e1943a0a132e6a1e9ce93a66b89))
* **cli:** redact the rollback warnings of a failed agent or workspace create ([65f7958](https://github.com/WayfarerLabs/agentworks/commit/65f79584e81c7cc2dcfee25064aa81529737f9e7))
* **cli:** refuse colliding copy destination identities ([c9a227c](https://github.com/WayfarerLabs/agentworks/commit/c9a227cebe539ad168140314642511a3b1e5113a))
* **cli:** show a coordinator fault in the target's summary line ([d4f78bd](https://github.com/WayfarerLabs/agentworks/commit/d4f78bd2d9d3c4195752fdb19d7146a5357e0e44))
* **codex:** let sessions with writable_dirs resume ([f7dc7bd](https://github.com/WayfarerLabs/agentworks/commit/f7dc7bd8439b632bde4d7c02879d734f3a9d2596)), refs [#1047](https://github.com/WayfarerLabs/agentworks/issues/1047)
* **completion:** align Bash prerequisites and loading guidance ([3417eea](https://github.com/WayfarerLabs/agentworks/commit/3417eeaabdced6c0dfae5b7072500e177b82065f))
* **completion:** require compopt for Bash completions ([c4b4831](https://github.com/WayfarerLabs/agentworks/commit/c4b483105d90e69d0a3970994e45118425d9f400))
* **completion:** require the standard Bash completion loader ([e9f57d8](https://github.com/WayfarerLabs/agentworks/commit/e9f57d86afc66543fa1c45627d44a70db4fb27e0))
* **config:** announce when mise_install_before is removed ([8526d25](https://github.com/WayfarerLabs/agentworks/commit/8526d2553f32b28b93d54431917d07464b02045a))
* **console:** give up on a session check that gets no answer ([bd121b0](https://github.com/WayfarerLabs/agentworks/commit/bd121b039a3f3d92857726e4ee68bc8e5fefe354))
* **console:** run a window's session check without a terminal ([1f5bf54](https://github.com/WayfarerLabs/agentworks/commit/1f5bf54d7a4561526d83db556ecc60393be52f67))
* **console:** run a window's session check without a terminal ([1a3d2a9](https://github.com/WayfarerLabs/agentworks/commit/1a3d2a9876280886f63aab1105bad6573f8a2043))
* **errors:** redact failed rollbacks and notes on errors ([1a1282b](https://github.com/WayfarerLabs/agentworks/commit/1a1282b3d45ef07ca7604ae7391a898985c3816e))
* **errors:** redact failed rollbacks and notes on errors ([694fdd6](https://github.com/WayfarerLabs/agentworks/commit/694fdd69660135fc9212ec69ee66bcfc13fc2f53))
* **errors:** redact session rollback warnings and keep the remedy ([a3d544d](https://github.com/WayfarerLabs/agentworks/commit/a3d544d16d8607bfe2fb398a62229b71a8107b75))
* **execution:** bound copy metadata and classify failures ([da6346d](https://github.com/WayfarerLabs/agentworks/commit/da6346df0cd57b732e50ff3c351bac8c6d0af434))
* **execution:** bound the reachability wait by time ([6068c07](https://github.com/WayfarerLabs/agentworks/commit/6068c07d70b22e32b81224eef91627c97521b1da)), refs [#1045](https://github.com/WayfarerLabs/agentworks/issues/1045)
* **execution:** classify malformed gzip copy failures ([957c73c](https://github.com/WayfarerLabs/agentworks/commit/957c73c955d1fbaf2282bff6f862607c85e644d2))
* **execution:** clean up clients after failed pipe session startup ([99a7ef4](https://github.com/WayfarerLabs/agentworks/commit/99a7ef4057cc8773b782817ffffcd78a2a841556))
* **execution:** clean up clients after failed pipe session startup ([7fbdecb](https://github.com/WayfarerLabs/agentworks/commit/7fbdecbeb0973abbb96638f47c2dddd702b8dd3a))
* **execution:** confirm a late answer at full length ([92bc370](https://github.com/WayfarerLabs/agentworks/commit/92bc370af2e7a46b1f13ba27224a09042d186f5c)), refs [#1045](https://github.com/WayfarerLabs/agentworks/issues/1045)
* **execution:** handle Windows copy guards and test fixtures ([bad45a2](https://github.com/WayfarerLabs/agentworks/commit/bad45a216ccdcae7f9032de142078e545468689a))
* **execution:** hold the boot budget and keep completion working under the latency allowance ([6f6aa8f](https://github.com/WayfarerLabs/agentworks/commit/6f6aa8f54963b5cc494c6d3d252d9dfa408a5a8e)), refs [#1045](https://github.com/WayfarerLabs/agentworks/issues/1045)
* **files:** converge account files to the account's primary group ([90e38aa](https://github.com/WayfarerLabs/agentworks/commit/90e38aa0a479914f8ba2e072b75820438d38ff45))
* **files:** converge VM files a package installation replaced ([7e21b28](https://github.com/WayfarerLabs/agentworks/commit/7e21b287e56515e82042a451596dd08946e6fbc7))
* **files:** hold declared keys to Linux's name and path lengths ([6647563](https://github.com/WayfarerLabs/agentworks/commit/664756380711377e6c546ec4f9cd1c4a7186c19c))
* **files:** keep workspace delete and rehome's Git exclusions off declared files ([83d2819](https://github.com/WayfarerLabs/agentworks/commit/83d281949438ea624a15701086ea2f283a6caa44))
* **files:** leave an unavailable declaration's issue to its slot ([a0304c6](https://github.com/WayfarerLabs/agentworks/commit/a0304c6308e87242b12f60ed3b8824afb09b5432))
* **files:** name the refused key in an inline instance spec ([446a167](https://github.com/WayfarerLabs/agentworks/commit/446a1679d2291b1d02ebc0035f4f668dbe5299ac))
* **files:** refuse a declared mode its owner cannot read ([8b2a944](https://github.com/WayfarerLabs/agentworks/commit/8b2a9449ebadd7d8188413471ce9e4b7e3d9f4b1))
* **files:** refuse a version-1 record that names a selected identifier ([ff999d3](https://github.com/WayfarerLabs/agentworks/commit/ff999d3be554f0719e3810aef15b4452ad76021f)), refs [#1079](https://github.com/WayfarerLabs/agentworks/issues/1079)
* **files:** refuse a workspace's Git exclusions at a declared file ([3ddff60](https://github.com/WayfarerLabs/agentworks/commit/3ddff608f9f8c5c9abbe399c7790ae4796e46df5))
* **files:** refuse secret files whose selected identifiers were not handed over ([1684d71](https://github.com/WayfarerLabs/agentworks/commit/1684d71f41b47ad9c1c5b9627201b1e15fe8fdd8)), refs [#1079](https://github.com/WayfarerLabs/agentworks/issues/1079)
* **files:** report a path observe cannot read as that path's state ([a982e69](https://github.com/WayfarerLabs/agentworks/commit/a982e6997967ae91712b623a1cecb2e4a4b662c3))
* **files:** reserve the account databases from VM files ([d8016cd](https://github.com/WayfarerLabs/agentworks/commit/d8016cd82825e2059d4a542bfb787ebc7b7a406a))
* **files:** run the workspace ignore check with Git's fsmonitor off ([145165e](https://github.com/WayfarerLabs/agentworks/commit/145165e29b543c2edd0b34d47a13d3330d4c0490))
* **files:** seal a write's content length with its digest ([da5b353](https://github.com/WayfarerLabs/agentworks/commit/da5b3539fdc6bbd4116eed1f74ceee5e014b1571))
* **files:** warn only of permission changes nobody declared ([0083bd0](https://github.com/WayfarerLabs/agentworks/commit/0083bd097c3351868713be742e851e69dcbd2187))
* **files:** write a secret that is not valid UTF-8 as its own bytes ([f349cc2](https://github.com/WayfarerLabs/agentworks/commit/f349cc24b0b3c72ef35e93200225b51ff0a96ad6))
* **files:** write a secret that is not valid UTF-8 as its own bytes ([6b2809b](https://github.com/WayfarerLabs/agentworks/commit/6b2809bd04b531475ea7ce32b990c1f6bcb2e8e5)), refs [#1095](https://github.com/WayfarerLabs/agentworks/issues/1095)
* give Key Vault tag lookups one error path ([7ea5457](https://github.com/WayfarerLabs/agentworks/commit/7ea5457b15a2e7ab4c6edf49b62854a4c1a70dce)), refs [#1075](https://github.com/WayfarerLabs/agentworks/issues/1075)
* guard native plugin replacement and cancellation ([93527e0](https://github.com/WayfarerLabs/agentworks/commit/93527e01d662f79b0982ad67ecd1c1f5e3c9d6da))
* keep a command's own error when its log cannot close ([6dc6ffa](https://github.com/WayfarerLabs/agentworks/commit/6dc6ffaf9418dad15b05a1c90309197bbabb429b))
* keep resolved secrets out of five more commands' errors and logs ([01b5628](https://github.com/WayfarerLabs/agentworks/commit/01b5628d1167e6cf12a0952963281e9eeb10d901))
* keep resolved secrets out of five more commands' errors and logs ([9756dae](https://github.com/WayfarerLabs/agentworks/commit/9756dae46d8c3ff8f8b5647acc06880ad0a26af5))
* **manifests:** escape every located manifest error in one place ([5c122d2](https://github.com/WayfarerLabs/agentworks/commit/5c122d2f2caa047688601d3a46afa7fc47345a6f)), refs [#1075](https://github.com/WayfarerLabs/agentworks/issues/1075)
* **manifests:** escape file paths and refused names in config errors ([053d869](https://github.com/WayfarerLabs/agentworks/commit/053d8692b8f09f041d571e3e76c4112386b10bef)), refs [#1075](https://github.com/WayfarerLabs/agentworks/issues/1075)
* **output:** keep a shared scope's pending warning off one batch target ([0063019](https://github.com/WayfarerLabs/agentworks/commit/00630197d0674607a74217e0817ab011ca73850e))
* preserve native plugin ownership across equivalent requests and cancellation ([c097320](https://github.com/WayfarerLabs/agentworks/commit/c097320add92b95f0a1ef67740c1064c48f1d7f1))
* **proxmox:** give every guest-agent root script the network-latency allowance ([8aff3d8](https://github.com/WayfarerLabs/agentworks/commit/8aff3d88066ae28527d132e9072ea93bb2edf3df)), refs [#1045](https://github.com/WayfarerLabs/agentworks/issues/1045)
* reject ambiguous native plugin directory traversal ([db02ac2](https://github.com/WayfarerLabs/agentworks/commit/db02ac205cbe2cd5b5ea7cd535a1a5dfc9c2433e))
* require the secrets to redact, and keep a dropped cause's type once ([e8edb90](https://github.com/WayfarerLabs/agentworks/commit/e8edb90e5889188aad430c81442764c3e5f084b8))
* retain Git transport spelling and native checkpoint errors ([7857a12](https://github.com/WayfarerLabs/agentworks/commit/7857a12c4459dc75484d4e0561aaaf59b3f2a76b))
* **schema:** escape operator-written text in config errors ([f26f1c5](https://github.com/WayfarerLabs/agentworks/commit/f26f1c543341b1dc334d1af81abaac25f60b9a3d)), refs [#1075](https://github.com/WayfarerLabs/agentworks/issues/1075)
* **schema:** keep the addressed arm's errors when arms share a key ([3aab3d0](https://github.com/WayfarerLabs/agentworks/commit/3aab3d002c35a82fc9e5ff0b69a7a31eaa9c01be)), refs [#1075](https://github.com/WayfarerLabs/agentworks/issues/1075)
* **schema:** never drop a structural arm's reports it cannot attribute ([b58a850](https://github.com/WayfarerLabs/agentworks/commit/b58a8506aee6f35ae4ab61d2560a7b7ed20520fc)), refs [#1075](https://github.com/WayfarerLabs/agentworks/issues/1075)
* **schema:** refuse an empty secret name at config load ([23d8871](https://github.com/WayfarerLabs/agentworks/commit/23d8871c1ff8660b7cc0314951e74cb7fc50ce0d))
* **schema:** refuse an empty secret name at config load ([25a9e3c](https://github.com/WayfarerLabs/agentworks/commit/25a9e3c6731f881825c584c6739473c25deed050)), refs [#1072](https://github.com/WayfarerLabs/agentworks/issues/1072)
* **schema:** refuse an unfloored secret marker on a mapping key too ([8da625b](https://github.com/WayfarerLabs/agentworks/commit/8da625bbb1e42e2c237d962b1881dea1e05c8f59))
* **schema:** reject empty resource reference names at load ([7e7e820](https://github.com/WayfarerLabs/agentworks/commit/7e7e820fa12af9ce6a856016581b1c277aae949c))
* **schema:** reject empty resource reference names at load ([ddfb8cc](https://github.com/WayfarerLabs/agentworks/commit/ddfb8cc190a4da63cee7d39935cc346f0d6d845d))
* **schema:** say which keys of a structural union conflict ([ef81b13](https://github.com/WayfarerLabs/agentworks/commit/ef81b1392df9156aed286fdef470b82b3a7e7a1c)), refs [#1075](https://github.com/WayfarerLabs/agentworks/issues/1075)
* **scp:** bind download placement to the requested source ([7949195](https://github.com/WayfarerLabs/agentworks/commit/7949195ae4a3ab69448d9a04b7497e9add5ed5ea))
* **scp:** preflight downloads and quote legacy filename candidates ([7ad2ee1](https://github.com/WayfarerLabs/agentworks/commit/7ad2ee16920a7fee95fe36c87e2fa3dea8d2094e))
* **scp:** preserve directory-only download intent ([d35cca5](https://github.com/WayfarerLabs/agentworks/commit/d35cca5cf9bbfa79d3e9cb92ff85b4a5b66fad05))
* **scp:** preserve Windows inheritance and preflight upload roots ([c74616b](https://github.com/WayfarerLabs/agentworks/commit/c74616b0cf913e4abf48826f2dc934aea902a64b))
* **scp:** reject inconsistent file sizes and invalid local parents ([b48a712](https://github.com/WayfarerLabs/agentworks/commit/b48a712d4e24b239ebece34775f9020fb25acc16))
* **secrets:** deliver 1Password values with their line endings ([abfaaf0](https://github.com/WayfarerLabs/agentworks/commit/abfaaf0d6230582d55a659ade9e0eb5245cb0c4e)), refs [#1078](https://github.com/WayfarerLabs/agentworks/issues/1078)
* **secrets:** list 1Password items uncached and decode op output as UTF-8 ([38d5fbb](https://github.com/WayfarerLabs/agentworks/commit/38d5fbbb8934471638eb1fa00f78e5647d3c8dd7)), refs [#1078](https://github.com/WayfarerLabs/agentworks/issues/1078)
* **secrets:** redact undecodable secret bytes in captured guest output ([5697820](https://github.com/WayfarerLabs/agentworks/commit/5697820275957d3da64208193f7fdac788e8c376))
* **session:** end the relay at once when nobody reads its terminal ([d450761](https://github.com/WayfarerLabs/agentworks/commit/d450761a5f80893a3c4b9568b26587eaa8fcfca7)), refs [#1049](https://github.com/WayfarerLabs/agentworks/issues/1049)
* **session:** keep sessions running when a console closes ([6f642a8](https://github.com/WayfarerLabs/agentworks/commit/6f642a82b6297a90067d9e759871ce5ea91da8f2))
* **session:** keep sessions running when a console closes ([00f250e](https://github.com/WayfarerLabs/agentworks/commit/00f250e543f28a62b2072db7b1eb01309d4dc378)), refs [#1049](https://github.com/WayfarerLabs/agentworks/issues/1049)
* **sessions:** classify each batch summary line by its outcome ([a35e3ad](https://github.com/WayfarerLabs/agentworks/commit/a35e3ad7e5f604a2b3c34225402031dc2f6c3595))
* **sessions:** classify each batch summary line by its outcome ([190e17e](https://github.com/WayfarerLabs/agentworks/commit/190e17e337d51ecfff241a44a5cfd4a3afd224a4))
* **sessions:** redact launch errors of any type ([3c34ef3](https://github.com/WayfarerLabs/agentworks/commit/3c34ef3e346e0f59d09e7be27e6a977794a63579))
* **sessions:** redact launch errors of any type ([0ee192f](https://github.com/WayfarerLabs/agentworks/commit/0ee192fa21b489d90c3dea8943c6a32f24cfd76a)), refs [#1096](https://github.com/WayfarerLabs/agentworks/issues/1096)
* **templates:** accept a former field name in stored VM specs and the schema ([a637b74](https://github.com/WayfarerLabs/agentworks/commit/a637b746a2019a9780281320a7018a481c0db0e3))
* **tests:** type Tailscale fixture boundaries explicitly ([cb7463c](https://github.com/WayfarerLabs/agentworks/commit/cb7463cbf0ccf2a3fb266f7365daacb707fb7446))
* verify native-created plugin directory permissions after install ([f350727](https://github.com/WayfarerLabs/agentworks/commit/f350727bd72ae191689512372ec96bcde5e322a3))
* **vm:** distinguish Tailscale identity in cleanup guidance ([17bbaf6](https://github.com/WayfarerLabs/agentworks/commit/17bbaf6b2a3efddd711d93fbfafa75d21fc799ce))
* **vm:** hide resolved secrets in the errors of a failed vm create ([f849f2d](https://github.com/WayfarerLabs/agentworks/commit/f849f2d6a265bf09327910407e048ceb152be198))
* **vm:** hide resolved secrets in the errors of a failed vm create ([0ce60d8](https://github.com/WayfarerLabs/agentworks/commit/0ce60d8142f7ad7a3989817ae402e9196445d74d))
* **vms:** fit the rekey's failure guidance to its key and keep a key repair ([4fc4c0b](https://github.com/WayfarerLabs/agentworks/commit/4fc4c0ba55d2cbe11fbf86df7ed4418c7ca11f0c)), refs [#1045](https://github.com/WayfarerLabs/agentworks/issues/1045)
* **vms:** give a spent-key rekey failure the rekey's own guidance ([c9fb623](https://github.com/WayfarerLabs/agentworks/commit/c9fb623d3f7179b4021df8d075634a260344122a)), refs [#1045](https://github.com/WayfarerLabs/agentworks/issues/1045)
* **vms:** keep a spent rekey key from local and pending-logout replays ([c30cdd2](https://github.com/WayfarerLabs/agentworks/commit/c30cdd2f802497a445d7027deed32841cbccf227)), refs [#1045](https://github.com/WayfarerLabs/agentworks/issues/1045)
* **vms:** keep removal advice, cleanup and lost logout records from undoing a rekey's guidance ([bc1ebe5](https://github.com/WayfarerLabs/agentworks/commit/bc1ebe51f22494294c2523df008125d0c178817a)), refs [#1045](https://github.com/WayfarerLabs/agentworks/issues/1045)
* **vms:** let recover rejoin a node that kept its Tailscale settings ([234417d](https://github.com/WayfarerLabs/agentworks/commit/234417dface7844989c9900bae1389ce15589e3a)), refs [#1102](https://github.com/WayfarerLabs/agentworks/issues/1102)
* **vms:** look before acting when a rekey's outcome is unknown ([44ec94d](https://github.com/WayfarerLabs/agentworks/commit/44ec94d12b6bb8050e6e0e2e67895208a49059b1)), refs [#1045](https://github.com/WayfarerLabs/agentworks/issues/1045)
* **vms:** look first on every unread rekey address and type all database failures ([a43f77a](https://github.com/WayfarerLabs/agentworks/commit/a43f77a1b91c213157057a837f8091e129a2043a)), refs [#1045](https://github.com/WayfarerLabs/agentworks/issues/1045)
* **vms:** name the read failure when settle's logout fails ([fad2f63](https://github.com/WayfarerLabs/agentworks/commit/fad2f630a3f8700b73f1dd953b878e8abd9b4445)), refs [#1045](https://github.com/WayfarerLabs/agentworks/issues/1045)
* **vm:** write mise's minimum_release_age instead of install_before ([6c89ef2](https://github.com/WayfarerLabs/agentworks/commit/6c89ef2537f1af53a392ae357b8fa9c42ae85ac3))
* **vm:** write mise's minimum_release_age instead of install_before ([bd6f5de](https://github.com/WayfarerLabs/agentworks/commit/bd6f5de7d55104c4daea11c9cc6477e5d3225cc7)), refs [#1017](https://github.com/WayfarerLabs/agentworks/issues/1017) [#843](https://github.com/WayfarerLabs/agentworks/issues/843)
* **workspace:** correct retained-directory cleanup guidance ([a777ee5](https://github.com/WayfarerLabs/agentworks/commit/a777ee5719a61cd92cab30394e93d7f9ff90cbf1))
* **workspace:** correct retained-directory cleanup guidance ([58f52d3](https://github.com/WayfarerLabs/agentworks/commit/58f52d3a3e84fc612b8fc1450e4f60173d3309c0))
* **workspace:** refuse repair of the resolved filesystem root ([2374dc6](https://github.com/WayfarerLabs/agentworks/commit/2374dc6db34e820a34a660628762769bf275a634))
* **workspaces:** claim creation names across VMs ([54e4abe](https://github.com/WayfarerLabs/agentworks/commit/54e4abe6f4067112c563ce6b68c8f44b112cad76))
* **workspaces:** claim creation names across VMs ([af6eedb](https://github.com/WayfarerLabs/agentworks/commit/af6eedb0b7b3d367fd6ba402a63526e1faacf79c))
* **workspaces:** identify blocked settings migrations ([a8fd83e](https://github.com/WayfarerLabs/agentworks/commit/a8fd83e57865fe651d69b9bc7dab6ac9a1dad0b0))
* **workspaces:** isolate oversized stored JSON integers ([cc2ba69](https://github.com/WayfarerLabs/agentworks/commit/cc2ba69ff6b44272b6820f9a715909731e31d693))
* **workspaces:** preserve readable state during retirement ([323a15b](https://github.com/WayfarerLabs/agentworks/commit/323a15b7d799adb728add9e5437382f185fc4f3c))
* **workspaces:** qualify repair when tree steps fail ([db73f96](https://github.com/WayfarerLabs/agentworks/commit/db73f962e9024c521a0391bf74a63d89bf01ea61))
* **workspaces:** refuse stale legacy removal paths ([e98173d](https://github.com/WayfarerLabs/agentworks/commit/e98173d81d36403b8e89ac2e3f03ecae19382fed))
* **workspaces:** simplify failed-VM recovery hint ([3843d5b](https://github.com/WayfarerLabs/agentworks/commit/3843d5b44d6c90ee344d798f7de67e6c75ee8d74))
* **workspaces:** suggest reinit after failed initialization ([d7a7b68](https://github.com/WayfarerLabs/agentworks/commit/d7a7b68508a25de2ea237a2e9e02086133d55c22))
* **workspaces:** suggest reinit after failed initialization ([aef3bb7](https://github.com/WayfarerLabs/agentworks/commit/aef3bb79df6dae6cbbd6c850764545e460d5dea3))
* **wsl2:** align idle advisory with WSL configuration parsing ([ea0eb77](https://github.com/WayfarerLabs/agentworks/commit/ea0eb778690de4ec4b71395e40e3629fd0db6078))
* **wsl2:** parse indented timer keys independently ([69814ec](https://github.com/WayfarerLabs/agentworks/commit/69814ec876f9bd5dc6a615d80477b49f85dcec30))
* **wsl2:** reject malformed idle configuration boundaries ([646ee49](https://github.com/WayfarerLabs/agentworks/commit/646ee49b217c3badef30daa95f4f1fa3cf40c0c0))


### Reverts

* **files:** leave workspace delete and rehome's Git exclusions unreserved ([1f99d8d](https://github.com/WayfarerLabs/agentworks/commit/1f99d8dbfc513c9a0983a3fbaffa411db4821821))


### Documentation

* a failed session launch leaves no traceback ([7d167aa](https://github.com/WayfarerLabs/agentworks/commit/7d167aad96e8b0e223df1939fa939ad520dd93e1))
* **capabilities:** describe declared reference carrier floor ([c0627d3](https://github.com/WayfarerLabs/agentworks/commit/c0627d388418bb897421aa6964284c37742bd7a5))
* **cli:** clarify workspace copy coordination limits ([49d1f71](https://github.com/WayfarerLabs/agentworks/commit/49d1f712477ee0f5bc846e746c91dc2fc2b4a53d))
* **cli:** narrow where a failed session create leaves its traceback ([190ca5c](https://github.com/WayfarerLabs/agentworks/commit/190ca5cc8c44e168330271bd080f90ca622243b1))
* **cli:** place workspace options before exec names ([75ef04e](https://github.com/WayfarerLabs/agentworks/commit/75ef04e337067fc2d7fc90fc80193b419fc200e5))
* **cli:** place workspace options before exec names ([bf02cca](https://github.com/WayfarerLabs/agentworks/commit/bf02ccaadd766c0219aea609cdaca859963b0ada))
* **codex:** say when Codex ignores writable_dirs ([7a89113](https://github.com/WayfarerLabs/agentworks/commit/7a89113c7bf10817b0986c80a71d9cdc3f1a7add))
* **completion:** explain Bash requirement during upgrades ([4425517](https://github.com/WayfarerLabs/agentworks/commit/4425517071c7584473fd3e3527a582ab2ac1000d))
* **console:** explain how to restart consoles from earlier releases ([935ceba](https://github.com/WayfarerLabs/agentworks/commit/935ceba7cec92133f9f4530c3158a19bf4418964)), refs [#1049](https://github.com/WayfarerLabs/agentworks/issues/1049)
* **console:** keep sessions through the upgrade with any key table ([034b977](https://github.com/WayfarerLabs/agentworks/commit/034b97729156ac9cdebd15dbc4bea07cdbfaf3d0)), refs [#1049](https://github.com/WayfarerLabs/agentworks/issues/1049)
* **declarations:** remove retired doctor compatibility claim ([cf24508](https://github.com/WayfarerLabs/agentworks/commit/cf24508e6bb721edb8ca31e329a132141142ef16))
* **files:** document a declared file's mode ([a1904d8](https://github.com/WayfarerLabs/agentworks/commit/a1904d84187de124697571ed9a51bfc3b9bf3931))
* **files:** document the owner-readable mode and the quieter warning ([2c0c812](https://github.com/WayfarerLabs/agentworks/commit/2c0c812db0eee933b4829d51e21fa15771564956))
* **files:** name the inspection module in the package docstring ([dd8b673](https://github.com/WayfarerLabs/agentworks/commit/dd8b673b12797ce44ae7307011f04b340a76bffd))
* **files:** name the skeleton directories a VM secret file may not lie in ([3e9ecc7](https://github.com/WayfarerLabs/agentworks/commit/3e9ecc7b9e529eab517da44fd40a590135ff5c8c))
* **files:** rebuild a reinit spec from the authored spec, not describe ([2ae6eaf](https://github.com/WayfarerLabs/agentworks/commit/2ae6eaf889715149b8287be404c5a795176568d2))
* **files:** say that text and source file content is not secret ([367c74a](https://github.com/WayfarerLabs/agentworks/commit/367c74ae6417c27700367479aacb0f2c2c622dfb))
* **files:** say where the files step warns about permissions ([23cce3e](https://github.com/WayfarerLabs/agentworks/commit/23cce3e28dcc9b1571e480fad0d9f42c7e25d748))
* **files:** teach declared files in the CLI README and guide topics ([920bee7](https://github.com/WayfarerLabs/agentworks/commit/920bee78717fc26cfcef8c46bcdfd12ef3559482))
* **guide:** keep file copies within operator-requested paths ([1a3a1bd](https://github.com/WayfarerLabs/agentworks/commit/1a3a1bd941827372d019702a41eaee0ef4c4bf4f))
* **guide:** word the resource show note to merge with the Key Vault section ([23e1d59](https://github.com/WayfarerLabs/agentworks/commit/23e1d59db34b322db4b42767ea18e27c7e81b409)), refs [#1078](https://github.com/WayfarerLabs/agentworks/issues/1078) [#1079](https://github.com/WayfarerLabs/agentworks/issues/1079)
* **orchestration:** state the teardown contracts precisely ([92a6f8f](https://github.com/WayfarerLabs/agentworks/commit/92a6f8f33549bb90cc4282382f009c6002eadb20))
* say what a redacted traceback keeps ([61a63d4](https://github.com/WayfarerLabs/agentworks/commit/61a63d49a8a6dc3a7f7f03d616b515108e7b308a))
* say where a redacted traceback really goes ([d232c1a](https://github.com/WayfarerLabs/agentworks/commit/d232c1a95c99701ded6dbf7f76572eb235978027))
* say which failures get a redacted traceback ([a75daf4](https://github.com/WayfarerLabs/agentworks/commit/a75daf43b0941cac5c9f957840970fac31cc27d1))
* **schema:** say which secret field shapes get the empty-name floor ([c57ef88](https://github.com/WayfarerLabs/agentworks/commit/c57ef88111935a22b1c6e9b35d4df7e19cce1449))
* **schema:** scope reference constraint guarantees ([d631b68](https://github.com/WayfarerLabs/agentworks/commit/d631b6854596f2d3adc87632c1a13dfbcdec5f00))
* scope the sample config's secrets-at-rest claim to env ([c9880ec](https://github.com/WayfarerLabs/agentworks/commit/c9880ec49763cd183bd98d6a20cbfa3f1a7cf46a))
* **scp:** keep copy help to one sentence ([c3863f9](https://github.com/WayfarerLabs/agentworks/commit/c3863f9bc15f7697b91e5ffeaf5e0790f9314c46))
* **scp:** state the stable destination requirement ([1811356](https://github.com/WayfarerLabs/agentworks/commit/18113567f6baa0e512d1c920b9ed9b228e54d53d))
* **sdd:** lock the native lock hierarchy ([63bf5b1](https://github.com/WayfarerLabs/agentworks/commit/63bf5b1cfc42b0f48ada72907559b187a5fb263f))
* **secrets:** add the 0.22 upgrade note for denied Key Vault reads ([5a66fe8](https://github.com/WayfarerLabs/agentworks/commit/5a66fe88910aa37c2702b547bd25085153879d29)), refs [#1075](https://github.com/WayfarerLabs/agentworks/issues/1075)
* **secrets:** align how an unsafe resolved identifier fails ([92a463c](https://github.com/WayfarerLabs/agentworks/commit/92a463c4e4d5fbda15df1a2782bbb1277c242e73)), refs [#1075](https://github.com/WayfarerLabs/agentworks/issues/1075)
* **secrets:** correct how an unsafe selected identifier fails ([ad93e58](https://github.com/WayfarerLabs/agentworks/commit/ad93e586e90af030169e00f962b5c6c899c2a566)), refs [#1075](https://github.com/WayfarerLabs/agentworks/issues/1075)
* **secrets:** correct the malformed-value hint and tag lookup notes ([7eb49c9](https://github.com/WayfarerLabs/agentworks/commit/7eb49c951587292e41822f301c639e5c2453bba6)), refs [#1078](https://github.com/WayfarerLabs/agentworks/issues/1078)
* **secrets:** document describe encoding metadata ([3bba690](https://github.com/WayfarerLabs/agentworks/commit/3bba69057d88c2f168363224599a77e93bd8de28))
* **secrets:** drop two leftover uses of name for the selected identifier ([52db712](https://github.com/WayfarerLabs/agentworks/commit/52db7121e81a1746a49f1f6363412a0c4f46520e)), refs [#1078](https://github.com/WayfarerLabs/agentworks/issues/1078) [#1079](https://github.com/WayfarerLabs/agentworks/issues/1079)
* state the optional-addition version rule once ([f4c70ad](https://github.com/WayfarerLabs/agentworks/commit/f4c70ad0d1c82f92489dea8c0c67a45740f69d60)), refs [#1075](https://github.com/WayfarerLabs/agentworks/issues/1075)
* **tests:** clarify VM hold coverage ([9cd5d83](https://github.com/WayfarerLabs/agentworks/commit/9cd5d831f3f33678ec3de5fb584784aeb1b383ac))
* **vm:** clarify Tailscale device cleanup identity ([fd1c1cf](https://github.com/WayfarerLabs/agentworks/commit/fd1c1cf431a055469d8457629c2acad843c7497a))
* **vms:** say a Windows backup is private only on a drive with access rules ([79357c3](https://github.com/WayfarerLabs/agentworks/commit/79357c3b5f99f0316f36a7d6058c3c318856fb0e))
* **vms:** state who can open a Windows backup once ([1ea5643](https://github.com/WayfarerLabs/agentworks/commit/1ea56432bf3cce68a7fbb796863450e3d8f01f73))
* **workspaces:** make the copy replacement steps work, and tidy what copy left ([b51f675](https://github.com/WayfarerLabs/agentworks/commit/b51f67525dd5e5b528bcb1f6a8e800b15b79170e))

## [0.21.0](https://github.com/WayfarerLabs/agentworks/compare/v0.20.2...v0.21.0) (2026-12-01)


### Features

* add Antigravity interactive session harness ([a96426d](https://github.com/WayfarerLabs/agentworks/commit/a96426dd5684d4cefeb3958bf838fcebfd5e7667))
* add bounded lifecycle batch dispatch core ([b5ab2f7](https://github.com/WayfarerLabs/agentworks/commit/b5ab2f7d084c6ce3b7abaefd06a3c73d6cff47d7))
* **agent:** expose reinit batch CLI and completion grammar ([54889e2](https://github.com/WayfarerLabs/agentworks/commit/54889e283987bfce06d3491fdac34832873aeb6a))
* **agents:** extract bounded cached-value reinit batches ([33fbb51](https://github.com/WayfarerLabs/agentworks/commit/33fbb51faa85da8b83c97028de5740dad141d243))
* **cli:** distinguish target output in lifecycle batches ([fa12d2a](https://github.com/WayfarerLabs/agentworks/commit/fa12d2abd8e38b7507cb827e96ff5e807c9353c2))
* **cli:** integrate native npm into current initializers ([76f100b](https://github.com/WayfarerLabs/agentworks/commit/76f100b503bcbcaa9fb03a5daeb99a0474e29962))
* **cli:** support batch session reconciliation ([a40142b](https://github.com/WayfarerLabs/agentworks/commit/a40142b916aed3cf3e3bf112a38ccc177cfbb720))
* **db:** persist agent incarnation identities ([c9f7663](https://github.com/WayfarerLabs/agentworks/commit/c9f766331aab46d66b9f29b2903fe435fff255c1))
* implement Antigravity native setup roles ([667a4f3](https://github.com/WayfarerLabs/agentworks/commit/667a4f3c1fcaf77098ec65989112295b86e4022c))
* implement target-owned session lifecycle batches ([b5311eb](https://github.com/WayfarerLabs/agentworks/commit/b5311eb03c8839df2844f4629e86fed2bcc61a58))
* **session:** accept named lifecycle batches in the CLI ([88f5426](https://github.com/WayfarerLabs/agentworks/commit/88f5426aa665e3618a8519b52a143946f0947b77))


### Bug Fixes

* acknowledge lifecycle cancellation before drain ([dbf17fd](https://github.com/WayfarerLabs/agentworks/commit/dbf17fd7d83a186ad92eb749af07469cbe9cc649))
* **agents:** compose shared reinit with native npm setup ([0c4fbd8](https://github.com/WayfarerLabs/agentworks/commit/0c4fbd89a05ce9b76efafd14401de622bd16d71d))
* **agents:** fence reinit preparation and freeze held outcomes ([8e76cee](https://github.com/WayfarerLabs/agentworks/commit/8e76cee369762c0ea80527a89e0c012e894d3104))
* **agents:** fence selected authored reinit declarations ([e8243aa](https://github.com/WayfarerLabs/agentworks/commit/e8243aaee048028405d9fea97fe5bd69661ac0f4))
* **agents:** keep known batch failures nonzero on reporter exit ([e53e066](https://github.com/WayfarerLabs/agentworks/commit/e53e066a5674e9843e4dd7cb6c1489aae2c2a73a))
* **agents:** preserve held outcomes across cleanup failures ([47a718b](https://github.com/WayfarerLabs/agentworks/commit/47a718ba14f7a091b748716283d08776417f9ea1))
* **agents:** retain batch evidence after reporter exit failures ([d722a11](https://github.com/WayfarerLabs/agentworks/commit/d722a1170aad6a77cd0fffad9950658458e5dda3))
* **agents:** retain gate-admitted access routes ([2b474e5](https://github.com/WayfarerLabs/agentworks/commit/2b474e5f86eba8b465de50a03595ebdf0411e9f7))
* **agents:** snapshot local reinit setup inputs coherently ([c03907f](https://github.com/WayfarerLabs/agentworks/commit/c03907fcbe72ad0865c5ba3b6cd96654f873af7a))
* **cli:** make managed profile PATH application repeat safe ([5acbdf7](https://github.com/WayfarerLabs/agentworks/commit/5acbdf7ee3e7d46db0bf754840deba8ffc03a3ed))
* **cli:** preserve batch output at request and interrupt boundaries ([eda2499](https://github.com/WayfarerLabs/agentworks/commit/eda2499ac0d7a024fc0bc8295b92fa897e10be3a))
* **cli:** preserve batch reconcile validation and failure isolation ([7448411](https://github.com/WayfarerLabs/agentworks/commit/7448411ae375788bbdb82256f22d2b7cf10c7349))
* **cli:** quote PATH helper assignments for zsh glob options ([8195f35](https://github.com/WayfarerLabs/agentworks/commit/8195f35822028575fd05a28c3f609cb06d57e401))
* **cli:** recognize historical profile source lines ([8a569f7](https://github.com/WayfarerLabs/agentworks/commit/8a569f777a73248b4044c6353353cb9dbd91dc62))
* close batch ownership interrupt windows ([d31753e](https://github.com/WayfarerLabs/agentworks/commit/d31753ebef2759864e7646e9f76334dc34276a85))
* **db:** deduplicate workspace grants ([1d2bcaa](https://github.com/WayfarerLabs/agentworks/commit/1d2bcaa635c79cd6d83031f72bfb00fac6134d10))
* diagnose Antigravity launch-user artifact visibility ([2b80861](https://github.com/WayfarerLabs/agentworks/commit/2b80861287f5876dee833a79058c642ef780c6c9))
* **gcp:** keep power operation waits on the caller ([6737384](https://github.com/WayfarerLabs/agentworks/commit/6737384b317bf8970cd62e33c8d09cd57a4270c6))
* guard Antigravity setup and metadata boundaries ([6060070](https://github.com/WayfarerLabs/agentworks/commit/6060070b749478fe58cc5d8c16adb4592a0c270a))
* keep Antigravity additional arguments interactive ([65ce08b](https://github.com/WayfarerLabs/agentworks/commit/65ce08b21f760797a567914bbb184145d9ea29a6))
* open session workers through the current-schema safety boundary ([a33cba0](https://github.com/WayfarerLabs/agentworks/commit/a33cba081a143b3d2a23cf46569ced79fdbd100d))
* preserve session batch preparation evidence and spec consent fencing ([90c43ec](https://github.com/WayfarerLabs/agentworks/commit/90c43ecb3919eeade5e3e60568245d23770a696a))
* protect Antigravity controls across native flag spellings ([96081d6](https://github.com/WayfarerLabs/agentworks/commit/96081d670d1e5c97bd7c21b3600432a17a0e2043))
* report completed VM starts during common session preparation ([cfff93c](https://github.com/WayfarerLabs/agentworks/commit/cfff93cdbe754b098983654cee14570a91cf6380))
* **runtime:** align session registry fixture boundaries ([2348d47](https://github.com/WayfarerLabs/agentworks/commit/2348d4760d58074e4d5922097efb8afd639b6a34))
* **runtime:** fence stop preparation on authored inputs ([b4bd01b](https://github.com/WayfarerLabs/agentworks/commit/b4bd01b93b7bb1b4aaaa0840808caaf17be7f78e))
* **runtime:** preserve session batch inputs and held outcomes ([6846488](https://github.com/WayfarerLabs/agentworks/commit/684648834e2d8129aabce141be679e413c6342b0))
* sanitize unexpected common session failures and simplify progress ownership ([8311c73](https://github.com/WayfarerLabs/agentworks/commit/8311c73b8cbb80bd92c515a32797440ae8cc9790))
* **session:** avoid stopped-parent spec restart observation ([f504820](https://github.com/WayfarerLabs/agentworks/commit/f50482099b874d2f11305078e5e6df0c8397c0a2))
* **session:** block stopped parents before batch preparation ([1b043e1](https://github.com/WayfarerLabs/agentworks/commit/1b043e1f160d4d13071921460a712f6bcac22b21))
* **session:** detach raw preparation errors from sanitized failures ([deb9834](https://github.com/WayfarerLabs/agentworks/commit/deb9834d0dd588a418d9b41d4355f878e68e5ca2))
* shield batch cancellation publication during drain ([8c9f388](https://github.com/WayfarerLabs/agentworks/commit/8c9f38814b15194dbfa2691f18ef4efb3ac3ada1))
* traverse search-only Antigravity state ancestors ([b51e9aa](https://github.com/WayfarerLabs/agentworks/commit/b51e9aaa4c3b166c0ce11975fe3879d8e2d06ca0))
* validate stopped batch premises before releasing target authority ([b04ce12](https://github.com/WayfarerLabs/agentworks/commit/b04ce125e4bc673b44197243fbcdd28d05fb88f1))
* **workspace:** recheck VM usability under final locks ([14825e2](https://github.com/WayfarerLabs/agentworks/commit/14825e2c8aaad98e3513d3b33dd4639b47a48332))


### Documentation

* align npm guidance with current initialization ([3302f13](https://github.com/WayfarerLabs/agentworks/commit/3302f133e20eb3ea073c305a9a2244a928163a03))
* align stop orchestration with target-owned batches ([8ca21a8](https://github.com/WayfarerLabs/agentworks/commit/8ca21a88b3239e866ddd0ecdb7b27c03964a73c3))
* clarify under-held terminal validation reads ([ce37328](https://github.com/WayfarerLabs/agentworks/commit/ce37328ea4b4e0a6d60443f8030753d0fd9f89cb))
* **cli:** clarify failed terminator error precedence ([441859e](https://github.com/WayfarerLabs/agentworks/commit/441859e5f2e761663976a8e1b834856e324d12a3))
* **cli:** record batch output verification and failed-sink limits ([6e81355](https://github.com/WayfarerLabs/agentworks/commit/6e81355344f2a17a8f8a290ecc85aadcd8f10785))
* distinguish stop batches from ordinary named stop ([aa8f41f](https://github.com/WayfarerLabs/agentworks/commit/aa8f41f9dde560fc0155e00d7fc9fefba9b5f346))
* document Antigravity sessions and native setup ([e2c0280](https://github.com/WayfarerLabs/agentworks/commit/e2c0280f8215604a9148ab935eff25d484db136e))
* explain repeat-safe profile PATH updates ([a88b32b](https://github.com/WayfarerLabs/agentworks/commit/a88b32b08830cf0b3c636cd3eee6f9cc8ff04027))
* **sdd:** isolate declaration evidence from host readiness ([5d30c15](https://github.com/WayfarerLabs/agentworks/commit/5d30c153e0aa9588b0a0751ab7b3de7c5fc7a363))
* **workspace:** clarify VM usability check timing ([c39fd63](https://github.com/WayfarerLabs/agentworks/commit/c39fd634633a1cad4cd9f3b0023c815b4140baa1))

## [0.20.2](https://github.com/WayfarerLabs/agentworks/compare/v0.20.1...v0.20.2) (2026-11-29)


### Bug Fixes

* **agents:** grant only what grant-all passes are still due ([b167437](https://github.com/WayfarerLabs/agentworks/commit/b167437daa0fd546c464b410fae098d6f9ea19fd))
* **agents:** keep the grant row when the grant-all pass's group add fails ([9e0a1fe](https://github.com/WayfarerLabs/agentworks/commit/9e0a1fe789e8a937a1a97589ec2ed1fde0aabc55))
* **agents:** revert a grant row only while it still records that grant ([103006b](https://github.com/WayfarerLabs/agentworks/commit/103006b37bdc8ab4318c1178ef5ae1ac6dee5316))
* **agents:** revert only the grant row the grant-all pass inserted ([650eff3](https://github.com/WayfarerLabs/agentworks/commit/650eff349eda3716a18c5e8722f7b8293a484410))
* **agents:** roll back a grant-all pass's refused grant row ([734a240](https://github.com/WayfarerLabs/agentworks/commit/734a2405f800189969d83955cf18b98915818a08))
* **agents:** skip a workspace deleted during a grant-all pass ([3420d1c](https://github.com/WayfarerLabs/agentworks/commit/3420d1cceb5b26efc6d617e8eea0c859b1cab2f9))
* **agents:** tell a missing user from a gone group when joining one ([024f8a9](https://github.com/WayfarerLabs/agentworks/commit/024f8a9b2c6ae93f881c25a7cf9d74ef4780f9a4))
* **db:** end what a failed standalone write leaves open before a block ([d891b0f](https://github.com/WayfarerLabs/agentworks/commit/d891b0f4afb6a41f2be2c08dc98df75403151928))
* **db:** take the write lock when a write transaction begins ([6928267](https://github.com/WayfarerLabs/agentworks/commit/69282674d07d94626670bab4e5f6a46450570853)), closes [#985](https://github.com/WayfarerLabs/agentworks/issues/985)
* **native-locks:** bound holder process IDs and sweep exited holders' records ([1c6599a](https://github.com/WayfarerLabs/agentworks/commit/1c6599a43463cba6ac63c37988776b9813759022))
* **native-locks:** hold the account exclusive for bulk grant and revoke ([419e7fa](https://github.com/WayfarerLabs/agentworks/commit/419e7fac3553a6049be26df6558a0ed8ad2792da))
* **native-locks:** keep lock paths under Windows' 260-character limit ([d37aaae](https://github.com/WayfarerLabs/agentworks/commit/d37aaaee7d23a18f29c0907044a3daf5ceceeb1c)), closes [#986](https://github.com/WayfarerLabs/agentworks/issues/986)
* **native-locks:** report an unopenable lock file at the one place it fails ([b1c0d3a](https://github.com/WayfarerLabs/agentworks/commit/b1c0d3ae1705f196ea9ba4ab7b43d20c1418d35a)), closes [#986](https://github.com/WayfarerLabs/agentworks/issues/986)
* **workspaces:** compare the archived directory with / by inode ([267dc0c](https://github.com/WayfarerLabs/agentworks/commit/267dc0c671917b38689df93146f5cf78a88df730))
* **workspaces:** give the resolved-root refusals a recovery that works ([d30c9ff](https://github.com/WayfarerLabs/agentworks/commit/d30c9ff0ad35192f4c730238ad89d14b3d5d4e7e))
* **workspaces:** hold the directories a legacy path's lookup climbs out of ([2e039f8](https://github.com/WayfarerLabs/agentworks/commit/2e039f8da0b740733c5dfc26a63efc2042061e8a))
* **workspaces:** refuse a workspace path the guest resolves to the root ([7c2ba33](https://github.com/WayfarerLabs/agentworks/commit/7c2ba33c4aa4b72bf0c38395eb4dec7af198735a))


### Documentation

* **db:** say what a failed standalone write's leftover holds ([8917137](https://github.com/WayfarerLabs/agentworks/commit/891713752a30803babd07791be0d3b073ff49f13))
* **locks:** describe the root refusal, row-id revert and removal errors ([06081da](https://github.com/WayfarerLabs/agentworks/commit/06081daf3960aead83c0e7c08f35e6e5768446d2))
* **locks:** describe the simplified lock hierarchy ([2f549be](https://github.com/WayfarerLabs/agentworks/commit/2f549be37eba65830541576e399141392ee7f7a4))
* **locks:** limit the 0.19 interlock to the changes 0.19 guards ([6914c80](https://github.com/WayfarerLabs/agentworks/commit/6914c80b7e80fb4d3e8c599c7aa12f394468b6f6))
* **locks:** name 0.19 as the release that locks the whole VM ([d8fbd92](https://github.com/WayfarerLabs/agentworks/commit/d8fbd929a73c4ce06717091c06ae08731daa573a))
* **locks:** note process_alive's catch and the bulk grant row's lock ([2014c6e](https://github.com/WayfarerLabs/agentworks/commit/2014c6ec67de548a10fd804dd48efa2e2988da02))
* **locks:** qualify the older-agw exclusion for 0.20.0 and 0.20.1 ([b704a18](https://github.com/WayfarerLabs/agentworks/commit/b704a18c43f124dd04646680fe294f0b80764b33))
* **locks:** record the round 1 fixes in the design and the reference ([b81497f](https://github.com/WayfarerLabs/agentworks/commit/b81497f4dc7c507116699d9e3baa5d94d83bef4e))
* **native-locks:** state when the layout and lock-file errors hold ([ec8cd5f](https://github.com/WayfarerLabs/agentworks/commit/ec8cd5f994d69301ed632808bdf0454972a04ea8))
* **native-locks:** tidy the layout and acquisition docstrings ([2cbbeb8](https://github.com/WayfarerLabs/agentworks/commit/2cbbeb83793f6cfee15999935023ded348f41816))
* **sessions:** say which membership races a session's lock set admits ([ae4b39b](https://github.com/WayfarerLabs/agentworks/commit/ae4b39bbb0ec7e34bb0959d1facd49bb839968d0))

## [0.20.1](https://github.com/WayfarerLabs/agentworks/compare/v0.20.0...v0.20.1) (2026-11-28)

This is the first published 0.20 release. 0.20.0 was tagged but never reached PyPI, so every change since 0.19.0 is listed under [0.20.0](https://github.com/WayfarerLabs/agentworks/releases/tag/v0.20.0), including its breaking changes.

## [0.20.0](https://github.com/WayfarerLabs/agentworks/compare/v0.19.0...v0.20.0) (2026-11-28)

This version was tagged but never published to PyPI; its changes first ship in 0.20.1.


### ⚠ BREAKING CHANGES

* **harness:** a CLAUDE_CONFIG_DIR, CODEX_HOME or GROK_HOME override, or a default tool home linked, that resolves outside the account's home is no longer set up; move it inside the home or retire the integration first.
* **vms:** vm create refuses a VM name holding an underscore on every platform, which 0.19 accepted; existing VMs are unaffected.

### Features

* add Azure Key Vault ambient secret lookup ([599ebc1](https://github.com/WayfarerLabs/agentworks/commit/599ebc1216956829dc219532e426ae8954cf25d4))
* add Azure Key Vault secret backend ([c148f59](https://github.com/WayfarerLabs/agentworks/commit/c148f59f2f661a1bf5917b87942530c7f3459d00))
* **cli:** name the running command for native lock holders ([45e799f](https://github.com/WayfarerLabs/agentworks/commit/45e799ff6ff14d728eed65f0218e73afeec2a401))
* **consoles:** say how to restore a console's intent after a late refusal ([3eafef1](https://github.com/WayfarerLabs/agentworks/commit/3eafef10c69dabe06267d8d22d88b5467be9e175))
* **harness:** confine native tool homes to the account's HOME ([d552f8e](https://github.com/WayfarerLabs/agentworks/commit/d552f8e650b6680ef30fb12a64688686cd4a9ddf))
* **native-locks:** add the hierarchical native lock primitive ([8771aa9](https://github.com/WayfarerLabs/agentworks/commit/8771aa9932f9496cd6af8874ede49e172f0bebb6))
* **native-locks:** build lock sets from rows and walked workspace trees ([ea95902](https://github.com/WayfarerLabs/agentworks/commit/ea9590226e51b1802c7e43267e2cb7c922f2bae1))
* **native-locks:** lock what each operation changes and retire the VM-wide guard ([9374607](https://github.com/WayfarerLabs/agentworks/commit/937460717edd7265ed7abd726eebe047e60864bc))
* **native-locks:** walk stored workspace paths on the guest as the kernel does ([c49e79b](https://github.com/WayfarerLabs/agentworks/commit/c49e79be1d8d4bff267764b90df542259fe62b46))
* **output:** check held native locks before every prompt ([503de4e](https://github.com/WayfarerLabs/agentworks/commit/503de4e00bad5b0166d6b0744b48a707149027ec))
* **ssh-config:** serialize SSH config rebuilds per OS user ([2f6e321](https://github.com/WayfarerLabs/agentworks/commit/2f6e321386e51d46d42fe85a0b47a58e16442498))
* support explicit Key Vault service principals ([6fa0d8d](https://github.com/WayfarerLabs/agentworks/commit/6fa0d8da47f04f236f3343d0b1c5a2262981885c))
* **vm-platform:** let bounded calls share one deadline ([3bd3836](https://github.com/WayfarerLabs/agentworks/commit/3bd3836e2b0948a6a823b6c1175dcd2e67efec41))
* **vms:** say how to restore a VM's intent after a late refusal ([bc18be2](https://github.com/WayfarerLabs/agentworks/commit/bc18be2626247eed61da650e51aff063a8c58419))


### Bug Fixes

* **agents:** bind retained account recovery to its inspected home ([0f028c6](https://github.com/WayfarerLabs/agentworks/commit/0f028c6a681f2a9b8a5559986bd7406851a8858c))
* **agents:** keep the agent's row when its account removal fails ([2d5c3ca](https://github.com/WayfarerLabs/agentworks/commit/2d5c3ca80b7a12f3aa33bf01e3838a10686d339f))
* **agents:** reuse a free retained-home GID on account recovery ([b13c1ea](https://github.com/WayfarerLabs/agentworks/commit/b13c1ea92e4a627080ca090d083de738153f3238))
* **agents:** run the getent passwd probes without sudo, as main does ([54e64d4](https://github.com/WayfarerLabs/agentworks/commit/54e64d415a37de246310c2781210a8af3f438344))
* **agents:** say what to do when an account or membership removal fails ([2e7a839](https://github.com/WayfarerLabs/agentworks/commit/2e7a839fd36aa46c19e72c56bddd7b44af029d55))
* **agents:** tear down an agent's sessions as their rows are under the guard ([a94ab2f](https://github.com/WayfarerLabs/agentworks/commit/a94ab2f91b7140473b137b2dee98bb8b71e91466))
* **artifacts:** align reserved names and retain deferral guidance ([61610d9](https://github.com/WayfarerLabs/agentworks/commit/61610d96df11a75e0313bff5e0b1bea806efeeb2))
* **artifacts:** ignore historical reserved Claude skill observations ([4b7ff53](https://github.com/WayfarerLabs/agentworks/commit/4b7ff5367642bbdd1dcaba1b6b497a29e4e43c7e))
* **artifacts:** preserve applied owner in declared name collisions ([acbf027](https://github.com/WayfarerLabs/agentworks/commit/acbf02766f6a676c3035740e4da04f09703f0a93))
* **artifacts:** preserve established owners on declared name collisions ([27b215e](https://github.com/WayfarerLabs/agentworks/commit/27b215e9b534e08f00957bc51ae658cc8f09590b))
* **artifacts:** preserve native names and qualify deferred artifacts ([4ec19b9](https://github.com/WayfarerLabs/agentworks/commit/4ec19b94a8558f1d8690cae36e61b87757fb2490))
* **artifacts:** say a native home equal to HOME is not beneath it ([de65151](https://github.com/WayfarerLabs/agentworks/commit/de6515175729bc552c0a953c40391729a598523f))
* **artifacts:** scope prior file ownership to the current destination ([ecd0fd1](https://github.com/WayfarerLabs/agentworks/commit/ecd0fd1fe5fe56e41d386164241f475a0810ed77))
* **aws:** authorize through a single-send client and read throttling as refusal ([f97f3c0](https://github.com/WayfarerLabs/agentworks/commit/f97f3c04fb4ccff42c8f0569ffb1decda2536995))
* **aws:** bound each route call on the wall clock ([4268a19](https://github.com/WayfarerLabs/agentworks/commit/4268a19fb8368e5d622445178f9f8b055c30bd87))
* **aws:** count an SSH authorize as done only when EC2 answered its only send ([2a1c9b0](https://github.com/WayfarerLabs/agentworks/commit/2a1c9b058fed5f1887eba7eb028b91dad970c8d4))
* **aws:** resend a throttled SSH authorize a few times before failing ([de9ad2b](https://github.com/WayfarerLabs/agentworks/commit/de9ad2b37118d34ecb6bf48c2ef14971f58e5a47))
* **aws:** share one bound across each held removal ([67253a0](https://github.com/WayfarerLabs/agentworks/commit/67253a0c6bd0bf652c43745c61afd9cb99ddfa70))
* **aws:** warn after any EC2 authorize whose outcome is unknown ([c30a55e](https://github.com/WayfarerLabs/agentworks/commit/c30a55e393a459defb83eeb9541ed457fb164d63))
* **aws:** warn when an interrupted authorize may land after its revoke ([db1ab0d](https://github.com/WayfarerLabs/agentworks/commit/db1ab0d85420914b56ecc44b1c2dd64c08805a8d))
* **azure:** back off before the next poke after a retryable answer ([fee3569](https://github.com/WayfarerLabs/agentworks/commit/fee3569919041b9cb3b1078af7dd92c48ec52bf9))
* **azure:** bound a route's requests and send the poke's create once ([a120f8b](https://github.com/WayfarerLabs/agentworks/commit/a120f8b9c1abfc918b1116a6d4be1315dfaf3734))
* **azure:** bound each route call's wall time, its first request included ([8de8bb1](https://github.com/WayfarerLabs/agentworks/commit/8de8bb1094204e48838f0dea9253f026a618d018))
* **azure:** bound the address read and the operation wait on the shared wall bound ([4805182](https://github.com/WayfarerLabs/agentworks/commit/4805182d3a77c90ccd4890f9d69a2407f019904f))
* **azure:** fall back to the backoff on an unparsable Retry-After ([cdf42d1](https://github.com/WayfarerLabs/agentworks/commit/cdf42d18fc776a4baa26eca473d7fd778ba68bd7))
* **azure:** return a done operation's result however little bound is left ([ddaa7d5](https://github.com/WayfarerLabs/agentworks/commit/ddaa7d560a0532eb5afb887016765c207125d00f))
* bind a console's brief intent write to the console its preflight read ([fa8e253](https://github.com/WayfarerLabs/agentworks/commit/fa8e2531c13654c02b00a450b701fd5c26ad0187))
* bound catalog replacement fallback ([b748f66](https://github.com/WayfarerLabs/agentworks/commit/b748f66c1e2f6a8e45a71a11ce30ccf93203e879))
* budget Codex registrations separately from catalog entries ([301cb22](https://github.com/WayfarerLabs/agentworks/commit/301cb226f064bb93e33058beefcf55387bbb90db))
* budget native artifact renames and use delivered selectors ([bd36f84](https://github.com/WayfarerLabs/agentworks/commit/bd36f84f4c277544249bf5f7259b164acf77f451))
* budget native catalogs from guarded publication decisions ([ecf9ad8](https://github.com/WayfarerLabs/agentworks/commit/ecf9ad83e0d451b0c214af2b32e858f3c9e6eff9))
* budget verified overlapping native renames ([ac31a00](https://github.com/WayfarerLabs/agentworks/commit/ac31a0043c243afebbb86f9f13b3c376e44ebfd4))
* **claude:** ignore reserved native skill containers ([50f0958](https://github.com/WayfarerLabs/agentworks/commit/50f09585dc6bf885dd407c447e26b7c157eeaec2))
* **claude:** ignore reserved native skill storage ([380c4ca](https://github.com/WayfarerLabs/agentworks/commit/380c4ca5e18b07eac6fedea3e0b9fc088a75b972))
* **claude:** require an explicit transcript probe answer ([0980487](https://github.com/WayfarerLabs/agentworks/commit/09804875309478fe8a243cdf9ef1f187bd199130))
* **codex:** retain a resumable stored conversation binding ([431fb64](https://github.com/WayfarerLabs/agentworks/commit/431fb64c07e3ab280d2463a187855a4a4549b58b))
* compare a console's final set with the row its intent write left ([1b93a89](https://github.com/WayfarerLabs/agentworks/commit/1b93a899fd0b782eaa95381e51d487a7afa02212))
* compare console and vm power final sets with the admitted row and restore intent on a conflict ([734abde](https://github.com/WayfarerLabs/agentworks/commit/734abdea7206d5c9d0dbb508cc2a7f5b464d1d94))
* **config:** refuse an unprintable paths.vm_workspaces at load ([79a56cd](https://github.com/WayfarerLabs/agentworks/commit/79a56cd19771a77b0be20dbec5df511fa14849f9))
* **consoles:** ask console and session delete questions before the guard ([89f4941](https://github.com/WayfarerLabs/agentworks/commit/89f49414aabf064ce1470c14a320d59e9833b0c8))
* **consoles:** keep concurrent member changes in add-sessions and add-shell ([1ed4571](https://github.com/WayfarerLabs/agentworks/commit/1ed4571b77f05c140122a8e61ba30378a0f5c8e6))
* **consoles:** re-check the sessions console edits add or rebuild for ([9dbbef6](https://github.com/WayfarerLabs/agentworks/commit/9dbbef6cbe0e594cc26b5268f55eda097e1683a5))
* **consoles:** refuse a restore whose workspace moved before its guard ([a7750b7](https://github.com/WayfarerLabs/agentworks/commit/a7750b716f7d43a7baaf58d126aad2e409502336))
* **consoles:** refuse panes whose env needs a secret their command did not resolve ([39667aa](https://github.com/WayfarerLabs/agentworks/commit/39667aa4ebf0e83b3ff4630682a0b7b370321357))
* **consoles:** sync add-sessions and add-shell to the console as it is under the guard ([bc9a0c7](https://github.com/WayfarerLabs/agentworks/commit/bc9a0c73b9ed0392b581f8289d0c75c648e4c352))
* coordinate native writers and restore retained account IDs ([12878b1](https://github.com/WayfarerLabs/agentworks/commit/12878b1d03d7dfbdfb28a4e4d995a6574c04fbda))
* count physical proof members across applicable native catalogs ([2cacf76](https://github.com/WayfarerLabs/agentworks/commit/2cacf766babdf73a6b4fda2c6644567565635a88))
* **execution:** give every operation log a unique, exclusively created name ([92493f4](https://github.com/WayfarerLabs/agentworks/commit/92493f4b5a81066550cddaac736012cb67047293))
* **gcp,azure:** ask for ownership before deleting an unconfirmed route rule ([2692cc1](https://github.com/WayfarerLabs/agentworks/commit/2692cc1528cf5ccdf92de7f5ccb5677aa3395c4b))
* **gcp:** bound each route call on the wall clock ([d73522d](https://github.com/WayfarerLabs/agentworks/commit/d73522d0e58f7f29a638fd5c4b4f63f2a96596dd))
* **gcp:** catch only what reading a 403's error reasons can raise ([bbf4c0f](https://github.com/WayfarerLabs/agentworks/commit/bbf4c0f0143b18ba7694bc33c57fb61e668b6d0c))
* **gcp:** keep an unresolved insert until rollback sees its owned resource ([77f4b6e](https://github.com/WayfarerLabs/agentworks/commit/77f4b6eaaa22478b06c9f7372a403a9a35adffaa))
* **gcp:** keep the deny while an unresolved instance insert can still land ([c2cb996](https://github.com/WayfarerLabs/agentworks/commit/c2cb99688bcdc75b89d870412839996adc6b07e5))
* **gcp:** name an insert whose outcome stayed unknown, from the attempt itself ([5567b5c](https://github.com/WayfarerLabs/agentworks/commit/5567b5cb8e59f73b49b17384e457277991f00ddc))
* **gcp:** offer the deny's removal only once the named instance insert is done ([c1b5d28](https://github.com/WayfarerLabs/agentworks/commit/c1b5d28fe0304ece188f57b2d644d080f564691f))
* **gcp:** read a quota-reason 403 as a quota refusal ([017a921](https://github.com/WayfarerLabs/agentworks/commit/017a921e2dea8dcfa1df64b6f524ba936455567b))
* **gcp:** read the REST transport's 4xx refusals as definite ([ba82fe2](https://github.com/WayfarerLabs/agentworks/commit/ba82fe2c618895da7f12b6d52c6e26ab3ea17c50))
* **gcp:** report a call that ran out of its bound as such, not as unreachable ([a504fa8](https://github.com/WayfarerLabs/agentworks/commit/a504fa86a78652db27e5c8a8b4f895edb8802249))
* **gcp:** settle an insert on its owned ID and give abandoned cleanup the same steps ([68d13ad](https://github.com/WayfarerLabs/agentworks/commit/68d13ada3b1483055023f8f084148082ae1f401a))
* **gcp:** share one bound across each held removal and name an unconfirmed insert ([67c734a](https://github.com/WayfarerLabs/agentworks/commit/67c734a10ae4085432877115d2da57b04f7a1b3f))
* give restore words only while the entity that recorded the intent stands ([19ec8cd](https://github.com/WayfarerLabs/agentworks/commit/19ec8cd4288153c2ddcc14ebc074e897d756cf68))
* give restore words only while the intent a command recorded still stands ([85cf6d6](https://github.com/WayfarerLabs/agentworks/commit/85cf6d696d0d1f9761d8cbe2285f74d360b62dad))
* guard Azure credential file reads ([9c176e8](https://github.com/WayfarerLabs/agentworks/commit/9c176e824acfcd25be8f9bcb48270ef72c551b84))
* **guide:** accept runtime context references in release history ([aaa2a07](https://github.com/WayfarerLabs/agentworks/commit/aaa2a07ef327c6a11ae41589aa13e78ed7386943))
* **guide:** stop refusing template syntax in release history ([281e320](https://github.com/WayfarerLabs/agentworks/commit/281e320659335b8abff3d23d28418e1da3fe9bed))
* honor Azure secret preview interaction limits ([290abbf](https://github.com/WayfarerLabs/agentworks/commit/290abbf03211abb1dc6e2f40307e300597e70e01))
* inventory shared native catalogs once across logical scopes ([b89adc3](https://github.com/WayfarerLabs/agentworks/commit/b89adc3428d26b45743b75e6c1e960ffa15cc43f))
* **mise:** skip an account's install when its declared lockfile is not published ([b302ca8](https://github.com/WayfarerLabs/agentworks/commit/b302ca86dbc1bf228678c7cb533d7011f90b67b8))
* **native-locks:** keep a refusal a refusal whatever its holder records hold ([5068654](https://github.com/WayfarerLabs/agentworks/commit/5068654e12b4844a7dc0772fd5419ae651d290f6))
* **native-locks:** refuse a path that resolves to the root as a plain state error ([b4429f3](https://github.com/WayfarerLabs/agentworks/commit/b4429f3d1aab834bce9d3cd23d5268c6f4952d42))
* **native-locks:** refuse walk output whose names are not in normal form ([327d34b](https://github.com/WayfarerLabs/agentworks/commit/327d34b7f0c7cc3f6464c3a982b3eb196adbb0dd))
* **native-locks:** skip a holder record whose acquired time overflows a float ([b339d89](https://github.com/WayfarerLabs/agentworks/commit/b339d8905fa6400781dd207ed619a1dfab6fec7a))
* preserve cancellation during Azure file cleanup ([89756f4](https://github.com/WayfarerLabs/agentworks/commit/89756f41e4e9c910b26f652d85095f1865dc2ff5))
* preserve independent native setup and launch progress ([4c747fc](https://github.com/WayfarerLabs/agentworks/commit/4c747fc12e7f05ef6c52bbd740582133c667bdf5))
* preserve native artifact names at their owning scope ([ab5fcc6](https://github.com/WayfarerLabs/agentworks/commit/ab5fcc63c70b2bd8c2786daf9a6c7b6dcdba8e54))
* preserve retained account identity during reinit ([fb0f3c4](https://github.com/WayfarerLabs/agentworks/commit/fb0f3c4370d3bf535d62c2d6b20d22c43ad9be70))
* propagate new cancellation during Azure cleanup ([3782c27](https://github.com/WayfarerLabs/agentworks/commit/3782c276f6a7e587fbdebf88e07c417f5da37b5d))
* re-check a cleanup candidate's granters and use under the delete's lock set ([6b23f7f](https://github.com/WayfarerLabs/agentworks/commit/6b23f7f9d1bb5ca1e9088455389a80610255cf82))
* **recheck:** compare a VM's template bindings at every step-7 VM check ([52637a1](https://github.com/WayfarerLabs/agentworks/commit/52637a1f8581a6203ffd74c27e175040a9998e08))
* refuse setup and launches prepared from layers replaced before their final set ([f3506b6](https://github.com/WayfarerLabs/agentworks/commit/f3506b68689e18f28d752893207e4c2f30e1dfce))
* refuse to act on an unanswered remote presence probe ([#899](https://github.com/WayfarerLabs/agentworks/issues/899)) ([d7b8c7c](https://github.com/WayfarerLabs/agentworks/commit/d7b8c7ca4324fb2a41e9674b2ca0a525b166d5cd))
* run gated bodies on the VM row their gate admitted ([35a809c](https://github.com/WayfarerLabs/agentworks/commit/35a809ccfd0285d4aaf126a5fa6d782eb13c90e5))
* run gated create and access bodies on the VM row the gate admitted ([806c430](https://github.com/WayfarerLabs/agentworks/commit/806c4308ef12e4eb1b5371fdef937ebafb599738))
* **runtime-state:** a target whose rows went away fails alone ([0301f25](https://github.com/WayfarerLabs/agentworks/commit/0301f25b211ee48714a6850218b1c1bbc972dcd5))
* **runtime-state:** compare a target's layer with the one its definition was built from ([d1e4df2](https://github.com/WayfarerLabs/agentworks/commit/d1e4df24db37bc5bf9a28e80ec20625f3540ba40))
* **runtime-state:** look up a console's locked entity explicitly in the family re-check ([2d35cf2](https://github.com/WayfarerLabs/agentworks/commit/2d35cf27a55b0d3bf3e3ce3c192cbe21433c40ff))
* **runtime-state:** refuse a launch whose definition's rows changed before its final set ([42321a6](https://github.com/WayfarerLabs/agentworks/commit/42321a6c749cafc35df3e16e6ce4d4110cf22009))
* **secrets:** redact Python representations of trimmed aliases ([98cac94](https://github.com/WayfarerLabs/agentworks/commit/98cac9465854091d35c6ec34a8e98244b4c05564))
* **secrets:** redact values across enclosing Python quote contexts ([9f472b7](https://github.com/WayfarerLabs/agentworks/commit/9f472b777b3666fac5a11f63f0faaf4791e31e5c))
* **sessions:** bound each batch status row as root, outside its owner switch ([79078e6](https://github.com/WayfarerLabs/agentworks/commit/79078e6b11dbcbbe95a1c995dbf91abb8baa8c2b))
* **sessions:** bound each batch status row by root's kill alone ([52f6f60](https://github.com/WayfarerLabs/agentworks/commit/52f6f60c04470256116210ceab73a04eb16887c4))
* **sessions:** keep a cleanup candidate that gained a grant before its delete's guard ([d3731d9](https://github.com/WayfarerLabs/agentworks/commit/d3731d9cdf6bbc5370338616c7c0bc5318b8c9e5))
* **sessions:** kill each batch status row's process group from its own shell ([4406209](https://github.com/WayfarerLabs/agentworks/commit/440620904370b6f83d010afaf08e535afef4fd18))
* **sessions:** probe a restart's sessions before asking for consent ([4937e2a](https://github.com/WayfarerLabs/agentworks/commit/4937e2aa9d4dd31abb1eb58349e40a6f4bc27b8d))
* **sessions:** read a batch status client's stderr only as far as its field holds ([11fc8c9](https://github.com/WayfarerLabs/agentworks/commit/11fc8c9e8e021651f0171586a5d6d20253ceee1e))
* **sessions:** refuse a session create whose env needs a secret its resolve never asked for ([c494f3d](https://github.com/WayfarerLabs/agentworks/commit/c494f3d0a0764e1f26d32896659942ec3b07ed15))
* **sessions:** refuse a VM deleted before session create reloads it ([aa318ad](https://github.com/WayfarerLabs/agentworks/commit/aa318ad22813bf91644c28fa62351e8ed0e82761))
* **sessions:** report a cleanup delete refused as changed as kept ([5ee3b12](https://github.com/WayfarerLabs/agentworks/commit/5ee3b1217aeefe0d23548c04a28765c083bc8a28))
* **sessions:** say why cleanup's delete kept a workspace or agent ([3b36432](https://github.com/WayfarerLabs/agentworks/commit/3b364328c9f2c694efeee909815359f190ed3aae))
* **sessions:** take session create's and spec launch's guard after their prompts ([2aa7d8a](https://github.com/WayfarerLabs/agentworks/commit/2aa7d8a680cf72e0583d4916654b406b580a36e5))
* **sources:** refuse a git destination whose probe did not answer ([24b9a9b](https://github.com/WayfarerLabs/agentworks/commit/24b9a9b90f15d45415e8b3d30ce9b04446b4a0c6))
* ssh config and Remote Lima upload follow-ups to [#904](https://github.com/WayfarerLabs/agentworks/issues/904) ([ccb0e08](https://github.com/WayfarerLabs/agentworks/commit/ccb0e08c54bce0c8a1c159d675d4d68649c22a47))
* **ssh-config:** also match the line 0.19 read back with its CR as LF ([4695ba5](https://github.com/WayfarerLabs/agentworks/commit/4695ba55e5b29004a4150f4d16362b3b3d05029c))
* **ssh-config:** attribute only the marked Include line to an earlier release ([a7f49d7](https://github.com/WayfarerLabs/agentworks/commit/a7f49d78ddb0a446773f2becd74507e6b1224759))
* **ssh-config:** check the host-key store once per sync ([f9f5ef4](https://github.com/WayfarerLabs/agentworks/commit/f9f5ef41d86124e457dabae39e57d436d1706392))
* **ssh-config:** judge the whole-file shape on the config as found ([e07fb77](https://github.com/WayfarerLabs/agentworks/commit/e07fb77393fa4bc464f97aa0d63c983d8e1aaadd))
* **ssh-config:** let the read be the only check that the config exists ([07443c6](https://github.com/WayfarerLabs/agentworks/commit/07443c62cc1b58daa35ef19a0d2d8e5eb11f5616))
* **ssh-config:** match each earlier shape once and point the hint up the path ([e1cc27e](https://github.com/WayfarerLabs/agentworks/commit/e1cc27e577b59b000356b4c43ddabe8cdbfcd45a))
* **ssh-config:** name the directory the system refused and how to lift it ([de11b04](https://github.com/WayfarerLabs/agentworks/commit/de11b04ffd9c41d4ceb26be84342bfe757b25c76))
* **ssh-config:** refuse a config the user may not read with the retry hint ([1cd530d](https://github.com/WayfarerLabs/agentworks/commit/1cd530d76d948cbac629e55a131cd8f87c092596))
* **ssh-config:** refuse a directory the user may not create with the retry hint ([fc96b92](https://github.com/WayfarerLabs/agentworks/commit/fc96b929e5200e176fad55435c2425e8f0b84953))
* **ssh-config:** remove an earlier release's Include that ssh cannot read ([d00167f](https://github.com/WayfarerLabs/agentworks/commit/d00167f490f385f124e229801aa0317f8f7eba20))
* **ssh-config:** say the refused path, not every path, is unreadable ([28c39ea](https://github.com/WayfarerLabs/agentworks/commit/28c39eafd915ea2757c7b400c9bf5937c181fcc6))
* **ssh-config:** split the operator's config at LF alone ([abd72b4](https://github.com/WayfarerLabs/agentworks/commit/abd72b4a3876c21d7ddc079ea3db149f79a04868))
* **ssh-config:** take a run of markers above the line as one block, in one pass ([5bbc63d](https://github.com/WayfarerLabs/agentworks/commit/5bbc63def5281fc9967c4ca7ccb0da9a7ecac2a6))
* **ssh-config:** touch only the Include an earlier release wrote, matched whole ([0fa4c65](https://github.com/WayfarerLabs/agentworks/commit/0fa4c65a71f0b55775c6dfa160f34b8170f5be19))
* take agent and workspace delete's guard after their secrets ([680bcfd](https://github.com/WayfarerLabs/agentworks/commit/680bcfd686c39f0b422f447f8add166ae28ce633))
* take the native mutation guard in the mutators that skipped it ([96cfe46](https://github.com/WayfarerLabs/agentworks/commit/96cfe462e4f714757c0adcbae5f3ad491313b0b2))
* **vms:** compare reinit's inputs with what it resolved its declarations from ([e739d9c](https://github.com/WayfarerLabs/agentworks/commit/e739d9c4e3cc5895cc5d92ce27f7ed84a053a9d9))
* **vms:** give every VM-name refusal its reason ([f9db4af](https://github.com/WayfarerLabs/agentworks/commit/f9db4afe4075052fa4dbc966991c57ab72eaec9f))
* **vms:** give VM names their own validation message ([91adb6e](https://github.com/WayfarerLabs/agentworks/commit/91adb6e5e6a7e9e4295f56692cc1dde232bdc207))
* **vms:** open the native shell on, and name the forward to, the row the gate admitted ([2016c7b](https://github.com/WayfarerLabs/agentworks/commit/2016c7b19442fee8d66d8084d0ea936b5578d721))
* **vms:** refuse an underscore hostname at create on every platform ([863ace9](https://github.com/WayfarerLabs/agentworks/commit/863ace96c910776cbff5894d18eaa345f9bffb11))
* **vms:** refuse an underscore VM name before create asks anything ([dbec57f](https://github.com/WayfarerLabs/agentworks/commit/dbec57f7d370d6117923a84b652fe295f160d0a3))
* **vms:** resolve rekey's and recover's secrets before taking the guard ([b051814](https://github.com/WayfarerLabs/agentworks/commit/b051814376954b07e33accbe1a6211dfacb011f9))
* **vms:** resolve vm delete's secrets before taking the native mutation guard ([c927da3](https://github.com/WayfarerLabs/agentworks/commit/c927da30ded22d4595ffe0e44787f1df481f7186))
* **vms:** say a dotfiles checkout is unchanged only after a failure that answered ([9ee57fc](https://github.com/WayfarerLabs/agentworks/commit/9ee57fcb63c6e4d1da46dc23b744c0254da8895a))
* **vms:** say a failed dotfiles sync may have left the checkout in any state ([715e5f6](https://github.com/WayfarerLabs/agentworks/commit/715e5f6c5f87aa9b89f1aa67664bfd2020954437))
* **vms:** skip mise install when the lockfile check does not answer ([f05afc0](https://github.com/WayfarerLabs/agentworks/commit/f05afc004685d9378d8bfbb870b9dd8a3cafebd5))
* **vms:** take vm reinit's guard once its gate and secrets are done ([ace04da](https://github.com/WayfarerLabs/agentworks/commit/ace04da08e4c4579f729661c5185cca573cb7110))
* **vm:** validate admin sudo grants and repair their mode ([412fe03](https://github.com/WayfarerLabs/agentworks/commit/412fe03230518ef7c13016bd11d9a1f7d9206182))
* warn instead of failing when the SSH config rebuild follows a finished change ([8b26839](https://github.com/WayfarerLabs/agentworks/commit/8b26839620eb07fc687baf69ccc8a89bb1ef0b5f))
* **workspace:** report recovery state after rehome failures ([4d217a7](https://github.com/WayfarerLabs/agentworks/commit/4d217a7753f36249d5d4c8dbb2a836b2a28044d2))
* **workspaces:** ask the kernel whether a retirement path can be judged ([20ca44f](https://github.com/WayfarerLabs/agentworks/commit/20ca44f551f86e1db28c261c0497164d61ae5cc5))
* **workspaces:** bound the line number a retirement marker may carry ([803b042](https://github.com/WayfarerLabs/agentworks/commit/803b0429e5165b7202839be7c88a85eae4859637))
* **workspaces:** confirm a vacant workspace by name inside its parent ([28c7668](https://github.com/WayfarerLabs/agentworks/commit/28c766839bc0373e5b73ce7ce4b0950a46e4f47e))
* **workspaces:** handle a workspace's project by name inside it ([ca845f9](https://github.com/WayfarerLabs/agentworks/commit/ca845f9fbe934a2ceb9dd2a3f39b8ad0f481942a))
* **workspaces:** keep a workspace's row when its removal from the VM fails ([7395536](https://github.com/WayfarerLabs/agentworks/commit/739553607dc4655d082f8d7adf42da3c2bd39bff))
* **workspaces:** keep the parent traversal below the root and off dotdot paths ([76d35e2](https://github.com/WayfarerLabs/agentworks/commit/76d35e2ec1327630e95e7c631f3e1a5566dfbe4c))
* **workspaces:** make workspace group edits safe for concurrent writers ([e2371e0](https://github.com/WayfarerLabs/agentworks/commit/e2371e0870ebda2947607cfcf15449e37eecb9eb))
* **workspaces:** match a discovery link's exact target before removing it ([69afeb3](https://github.com/WayfarerLabs/agentworks/commit/69afeb30f988f6a660affbaaaf47bdf177dcc7ff))
* **workspaces:** name a workspace once however often it is reported ([08cb314](https://github.com/WayfarerLabs/agentworks/commit/08cb314718459251bfa8f3bfb21f475e62c31091))
* **workspaces:** name an unfinished workspace from the path that was sent ([7120214](https://github.com/WayfarerLabs/agentworks/commit/71202149c9ec64e06cf134133e152379df1dd2dd))
* **workspaces:** name the operation log in the rehome reservation warning ([bf0115f](https://github.com/WayfarerLabs/agentworks/commit/bf0115f216d41b0c341b5c951bfaf8637ce24550))
* **workspaces:** name vacant's loop variable so zsh does not tie it to PATH ([d8e741c](https://github.com/WayfarerLabs/agentworks/commit/d8e741cfb6910c834477a28caece3a8c8b40bd69))
* **workspaces:** observe before rehome's confirmation and re-check under its guard ([d650c88](https://github.com/WayfarerLabs/agentworks/commit/d650c884041bd1b5f29fc008fa8affe77bd0a200))
* **workspaces:** pass workspace paths to the project command as arguments ([6be9bd8](https://github.com/WayfarerLabs/agentworks/commit/6be9bd890157286e8e47c805ac0b09068d88ff4f))
* **workspaces:** refuse a relative HOME before entering any links directory ([7811aae](https://github.com/WayfarerLabs/agentworks/commit/7811aae2f1ea7e5c0eef52bc6efe187dc5e5c2dc))
* **workspaces:** refuse an occupied rehome target as occupied ([9501d59](https://github.com/WayfarerLabs/agentworks/commit/9501d59d06d0d838195979acfc405a8393e767c1))
* **workspaces:** refuse project input that something read before the script ([f4b6271](https://github.com/WayfarerLabs/agentworks/commit/f4b62717610f76a5eeba9b8af161925fd5636da8))
* **workspaces:** remove a deleted workspace by its normalized path ([0ea3adf](https://github.com/WayfarerLabs/agentworks/commit/0ea3adf94ca1c7ccb4916f2143aae31cd6403b8c))
* **workspaces:** remove the VS Code stub even when create's rollback cannot finish ([ea08efc](https://github.com/WayfarerLabs/agentworks/commit/ea08efc3b50faeb6d0ff5aa2c772ef508ebd2654))
* **workspaces:** report an authored tmuxinator key whatever its value ([a3d901a](https://github.com/WayfarerLabs/agentworks/commit/a3d901a79a931dc75387ef941a8791672195e2f3))
* **workspaces:** report the rest when the project command dies partway ([eae2440](https://github.com/WayfarerLabs/agentworks/commit/eae2440609e4157a3eccbd1494ef7e87ad91499f))
* **workspaces:** report the rest when the project command stops early ([ddd10d5](https://github.com/WayfarerLabs/agentworks/commit/ddd10d53f6a0a811ac5b41d2f201199faaf6a6d7))
* **workspaces:** resolve a workspace path exactly before checking what hides it ([c794f39](https://github.com/WayfarerLabs/agentworks/commit/c794f394a8a940528b7f26cdb20bafeb6a429af3))
* **workspaces:** say why a workspace path was skipped ([dac7bbc](https://github.com/WayfarerLabs/agentworks/commit/dac7bbce69d45296da6429f80b74dc45b98cac22))
* **workspaces:** skip a workspace path that is empty or relative ([ba72724](https://github.com/WayfarerLabs/agentworks/commit/ba72724bf5fdaf3cf39415c17a51d40541d2166d))
* **workspaces:** skip a workspace path the workstation cannot encode ([8e09a01](https://github.com/WayfarerLabs/agentworks/commit/8e09a0198124ecd0ea23baece1e32cb202e5bfc1))
* **workspaces:** skip workspace paths too long for the guest to look up ([1d0bfca](https://github.com/WayfarerLabs/agentworks/commit/1d0bfca56e8e31bfba15d1ecbc48dc73a09a4429))
* **workspaces:** trust the project run only when it read every path sent ([8fd329d](https://github.com/WayfarerLabs/agentworks/commit/8fd329d99fdb5c14b56b60416d69aa115b1737d4))
* **workspaces:** wait for the dpkg lock in workspace repair's acl install ([dcce34f](https://github.com/WayfarerLabs/agentworks/commit/dcce34fca6a3c7407d788ce99e82b72be24ece8a))
* **workspaces:** walk a workspace's ancestors by their exact bytes ([4753a95](https://github.com/WayfarerLabs/agentworks/commit/4753a95906c7e4234270ac6177b0795a549af9b6))
* **workspaces:** walk up a missing path in a loop rather than by recursion ([ebce30b](https://github.com/WayfarerLabs/agentworks/commit/ebce30b110c0bab96d419ee0b3ade06252de71f3))


### Documentation

* **agents:** say add_to_workspace_group creates its group with groupadd -f ([d5db5d0](https://github.com/WayfarerLabs/agentworks/commit/d5db5d0f9e6818062efdb99702bf27c14d4cb0a6))
* **artifacts:** explain Claude reserved skill locations ([0e4aa17](https://github.com/WayfarerLabs/agentworks/commit/0e4aa17e7a58e4916c93621c0553bd0b2e0d93f4))
* **azure:** say the poke's create is never retried, not sent once ([121b2bf](https://github.com/WayfarerLabs/agentworks/commit/121b2bf5c0a43f27a6d023fe6c88d90a3228d873))
* **azure:** say which route requests carry the per-call bounds ([2539613](https://github.com/WayfarerLabs/agentworks/commit/2539613f965e07f647ca3ac54cfdce7e0af0db02))
* clarify exported MCP artifact filenames ([dff0b76](https://github.com/WayfarerLabs/agentworks/commit/dff0b766f69fe7e2ff2125316c4102fb0ce37ab7))
* close Azure Key Vault implementation ([4b5a5ec](https://github.com/WayfarerLabs/agentworks/commit/4b5a5ec54914e04de71068e4f72c3c210eaef5ef))
* **config:** name format characters among those vm_workspaces refuses ([c3f4588](https://github.com/WayfarerLabs/agentworks/commit/c3f45886f9a364f965f01b4597c7255dc5451e41))
* describe operations locking what they change ([4db3ba1](https://github.com/WayfarerLabs/agentworks/commit/4db3ba1d80e1fd02b03134cac129a695f218e6a8))
* explain Azure Key Vault secret sources ([7eb100b](https://github.com/WayfarerLabs/agentworks/commit/7eb100b4558c45f45ac35fa935e023e9188ea1ac))
* explain Key Vault secret mapping syntax ([9e0735e](https://github.com/WayfarerLabs/agentworks/commit/9e0735ea047170328baf4f82abc3cde8bcd11ce2))
* fix complete Azure secret declaration example ([741f299](https://github.com/WayfarerLabs/agentworks/commit/741f29945c8a3be87eb3292e965711a3001bcb2f))
* **guide:** say reinit retires generated tmuxinator projects ([9adb254](https://github.com/WayfarerLabs/agentworks/commit/9adb254733a3936e2671dbd9b0aa84a9c29d8ffe))
* **guides:** drop the inaccurate locale example for unencodable paths ([3e48f99](https://github.com/WayfarerLabs/agentworks/commit/3e48f99f4bad99b2e091f5c117a28b6cc196f144))
* **guide:** trim the retired-project sentence to what an operator acts on ([7e6de10](https://github.com/WayfarerLabs/agentworks/commit/7e6de10f51388e3438dfbdf4f71fabdb7244336a))
* **guide:** warn against starting an old project before reinit ([a5944bb](https://github.com/WayfarerLabs/agentworks/commit/a5944bb8283cb2f171b365ce9c468855d3144cd3))
* **idempotency:** name provisioning as the writes made in place ([d722f4e](https://github.com/WayfarerLabs/agentworks/commit/d722f4e7303cff810898229f8d9b2d39e88c0811))
* name the VM row a command with no gate compares and runs on ([e573580](https://github.com/WayfarerLabs/agentworks/commit/e5735801a43852e9afaaf268a8e073fb7be241b1))
* **path-rendering:** list a path whose characters are the subject ([aecc3d1](https://github.com/WayfarerLabs/agentworks/commit/aecc3d167a26c2763b5aef6b5c9afbd13668e5e8))
* promote the lock operation sequence and named-slot binding ([d54053f](https://github.com/WayfarerLabs/agentworks/commit/d54053fadadc54f5691a87de0ceb1a50ee14909a))
* **recheck:** say which row vm_fields comes from ([4fb4a6b](https://github.com/WayfarerLabs/agentworks/commit/4fb4a6b9c044b7a6a52e462a8b8e1f263677587d))
* say "an authorize that EC2 throttled", and that rehome and repair share the hint ([f7812bc](https://github.com/WayfarerLabs/agentworks/commit/f7812bc176c6f2495e04b6d1e192c1f12f1fde22))
* say a second Ctrl-C requests abandonment and record round 5's routes ([859bae5](https://github.com/WayfarerLabs/agentworks/commit/859bae56af170a06d0582eeca05671a75d3dc1fc))
* say the managed entries name absolute paths, and what an apostrophe profile loses ([5efc750](https://github.com/WayfarerLabs/agentworks/commit/5efc7508b26502ebd3c58ea7df01d059ad179394))
* say what console_row_fields returns and who compares it ([580bcf6](https://github.com/WayfarerLabs/agentworks/commit/580bcf6b89e906cd0a7636fdd5d6f108e7b3338d))
* say which prompts still keep a VM family busy ([f167b0c](https://github.com/WayfarerLabs/agentworks/commit/f167b0cb77a4a36f2e4a2be44e8ec8a024f5d15c))
* scope the lock sequence docstring to what follows it ([71e8747](https://github.com/WayfarerLabs/agentworks/commit/71e8747c9312f056dbad9a1063f91c08649c0b84))
* **ssh-config:** give the true reason an earlier release's Include is removed ([cece657](https://github.com/WayfarerLabs/agentworks/commit/cece65758a59b0d9d8769e8de8de4262cd2d3761))
* **ssh-config:** say the refusal names the directory the failing call was given ([b04ed59](https://github.com/WayfarerLabs/agentworks/commit/b04ed59119556037ef9d59acab1ce06d837402cd))
* **ssh-config:** say what _verification_lines can still raise ([8c3bef7](https://github.com/WayfarerLabs/agentworks/commit/8c3bef773bf32e4eae7ee3e94f31190ec85da4a4))
* state the composed worst-case Ctrl-C hold of a cloud route ([88c401e](https://github.com/WayfarerLabs/agentworks/commit/88c401e60bfee1718bc1693d4f30821f040b7281))
* state the shared removal bound and each cloud's worst-case hold ([5af664b](https://github.com/WayfarerLabs/agentworks/commit/5af664b0b60aeeddced49863c60bf6698a39d19f))
* state the wall bound on every cloud's route calls ([2bdad7b](https://github.com/WayfarerLabs/agentworks/commit/2bdad7bd12454bfdeeea3a3f2691d20f3394efc9))
* **workspaces:** describe the first-line check and when names are dropped ([436891a](https://github.com/WayfarerLabs/agentworks/commit/436891a7052f0e854b9bf306b45b6c622cd8ba64))
* **workspaces:** keep the retirement module's promise in its docstring ([95723fc](https://github.com/WayfarerLabs/agentworks/commit/95723fc78c238ec68082dac57ed8122dc608d2d9))
* **workspaces:** say when the retirement warning covers every project ([ae88641](https://github.com/WayfarerLabs/agentworks/commit/ae88641e86dcfcce24007df73f394631f8acf30f))
* **workspaces:** say where by-name lookups happen and who carried projects ([59b03f2](https://github.com/WayfarerLabs/agentworks/commit/59b03f2e0109a133378e54c86fbdbf834feaa0d4))
* **workspaces:** separate a project command that cannot run from one that falls short ([33141e0](https://github.com/WayfarerLabs/agentworks/commit/33141e095c3808bf36bc64bb336698beaa1f46c4))
* **workspaces:** state the command-line limits in their own units ([0ca4a8a](https://github.com/WayfarerLabs/agentworks/commit/0ca4a8a888ed16e8eb4c817345442ea978511b3a))
* **workspaces:** tie the per-argument limit to a 4 KiB-page kernel ([64a03b4](https://github.com/WayfarerLabs/agentworks/commit/64a03b430556ac86d3611de3b32ea87201e843d4))
* wrap up the native lock hierarchy SDD ([1529d27](https://github.com/WayfarerLabs/agentworks/commit/1529d27713041333479df28d3f2e027ef3c9c92a))

## [0.19.0](https://github.com/WayfarerLabs/agentworks/compare/v0.18.0...v0.19.0) (2026-09-16)

Harness integrations can now configure the VM, user, and workspace that a session runs in, and
operators can declare reusable agent artifacts (hints, rules, skills, and agent personas) that those
integrations deliver natively.

### Upgrade notes

* **Guest helpers now use Python on the VM.** Most images already provide `python3`, so this is
  usually invisible. It is now part of the mandatory system packages installed during VM create and
  reinit, so it is guaranteed going forward. Minimal images may not have it, and an existing VM that
  lacks it can be brought up to date with `agw vm reinit <vm-name>`.
* **A database migration runs automatically.** Sessions gain a durable `session_uuid` and a
  per-launch `run_id`. Existing sessions receive a UUID on migration; they take their first `run_id`
  at their next managed launch. Session names remain the human key and stay reusable.

### ⚠ BREAKING CHANGES

* `agw session resume`, `agw console attach --recreate`, and `agw session list --no-status` are no
  longer accepted. These were the 0.18 compatibility shims for the aligned runnable grammar; use
  `agw session start`, `agw session restart`, and `list --status`, which they had been forwarding
  to.
* `agw session start --all` now starts only sessions observed as stopped. Recovering a broken
  session in bulk requires `--force`; `--force-new` still refuses running sessions.
* **`agw session restart` asks before replacing a session it positively detects as running**, named
  or batch. Pass `--yes` (`-y`) to proceed without the prompt; `--force` stays independent and
  remains limited to broken-state recovery. Scripts that restart live sessions need the new flag.

### Features

* **VMs, sessions, and consoles behave alike.** The runnable surface introduced in 0.18 is now the
  only one: `list`, `describe`, and `start`/`stop` are spelled the same for all three, with
  `restart` and `attach` where they apply, and `list --status` is the single opt-in for live runtime
  state everywhere. Status output is aligned and sorted, reports uptime for running runnables, and
  session lists name their target user. Bulk `--all` forms share one selection story: `session
  start --all` takes only stopped sessions, and `restart --all` confirms before replacing running
  ones. Inventory stays readable when a stored relationship is broken, so a damaged row no longer
  makes `list` unusable; focused operations and mutations remain strict.
* **Harness setup across resource facets.** VM, admin, agent, and workspace templates can activate
  harness integrations through a `harness_integrations` map keyed by integration name, with
  per-facet configuration. Claude and Codex install user marketplaces and plugins and map
  workstation settings files into their native user or project settings, with four merge policies
  (replace, merge-overwrite, merge-preserve, skip-existing). Inheritance is additive: omitting the
  map or `{}` inherits, and `codex: null` disables one integration while preserving the others.
  Sessions report required and recommended upstream prerequisites without performing setup.
* **Agent artifacts.** A new `artifact-bundle` resource declares hints, rules, skills, and agent
  personas; resources reference bundles through an `artifacts` block. Sources are workstation files
  or Git references (hints and rules may also be inline text), captured once into one normalized
  representation before native delivery. Git sources resolve to an immutable commit per operation.
  Claude, Codex, and Grok receive native placement; the shell integration publishes files for
  explicit workload use and does not claim to load them into model context.
* **Artifacts are delivered at native scopes.** Claude receives instructions, skills, and agent
  personas at machine scope; Codex receives skills there and its hints and rules in an
  Agentworks-generated section of the selected `AGENTS.md` (or an existing nonempty
  `AGENTS.override.md`). Reapplying replaces that generated section and preserves surrounding
  content, ownership, permissions, and extended attributes; malformed delimiters leave the file
  untouched, warn, and record a skip. Elevated native file access is confined to one core-owned
  allowlist: `/etc/claude-code`, `/etc/codex`, and `/opt/agentworks/artifacts`.
* **Shell publishes files directly** at every activated facet: `/opt/agentworks/artifacts` for the
  VM, the user's own directory at user scope, and a private run directory per session.
* **Native harness session delivery is off by default** for Claude, Codex, and Grok Build, enabled
  per integration through `enabled_workarounds`. An explicit empty list clears inherited opt-ins and
  an unrecognized name is a configuration error.
* **An artifact left unhandled does not prevent launch.** It warns with its owning resource, type,
  name, and reason, and is not reported as delivered. `agw artifact show` records the same
  deferrals, so they stay visible after the launch output is gone. Invalid input, unsafe
  publication, and ownership conflicts remain errors.
* **Harness versions are no longer gated.** Artifact delivery no longer rejects otherwise usable
  harness versions; an unrecognized version warns and continues.
* **`agw artifact show`** explains declarations and recorded delivery without applying anything.
* **Explicit launch policies.** `agw session start` and `agw session restart` accept mutually
  exclusive `--resume-only` and `--force-new`.
* **Bulk operations can filter by integration.** `--harness-integration` is accepted by
  `agw session list` and by the `--all` forms of `session stop`, `start`, and `restart`.
* **VM platforms execute natively.** Every version-1 VM platform now provides a native execution
  transport, so core bootstrap and recovery no longer depend on an overlay network being up.
  Proxmox executes through the QEMU Guest Agent. `vm shell --platform` remains limited to platforms
  offering a full interactive native transport, and points Proxmox users at console access instead.
* **`agw guide list` and `agw guide show` accept `--agent` and `--human` directly**, in addition to
  the existing group-level forms; a leaf `show` flag overrides the group selection.

### Fixes

* Inventory commands stay usable when a session's workspace or VM relationship is broken; focused
  operations and mutations remain strict.
* VM initialization failures now say what actually failed, including the path involved when a
  harness-owned settings path is refused.
* Mandatory system-package installation now fails initialization rather than warning and
  continuing, so later setup cannot proceed on a guest missing its prerequisites.
* Rule and agent persona frontmatter is validated: unsupported fields, duplicate or non-string
  keys, YAML aliases and anchors, and excessive nesting are refused rather than silently accepted.
* 1Password secret resolution handles timeouts more reliably, and its guidance now tells you to
  retry and then approve the request, which is the order the approval actually appears in.
* Console window order follows configuration again.

## [0.18.0](https://github.com/WayfarerLabs/agentworks/compare/v0.17.0...v0.18.0) (2026-09-05)


### ⚠ BREAKING CHANGES

* **cli:** plain session list becomes local; automation must add --status for live state. The hidden --no-status compatibility option remains in 0.18 and is removed in 0.19.
* **cli:** session resume is replaced by session start/restart, console attach no longer creates runtimes, and in-tree harness integrations use HarnessStart from their version-1 start method.

### Features

* **aws:** guard composite EC2 mutations ([4eb04fd](https://github.com/WayfarerLabs/agentworks/commit/4eb04fd4a86f5f23bae648f1aab82e885dbaef6c))
* **azure:** preflight VM create permissions ([8295499](https://github.com/WayfarerLabs/agentworks/commit/8295499e5e419b22cce3f7f20c332181369246e9))
* **cli:** clarify session and console lifecycle ([99caf47](https://github.com/WayfarerLabs/agentworks/commit/99caf47d89674ad7791d521a4303a436c31f16d1))
* **cli:** standardize runnable status inspection ([c212c25](https://github.com/WayfarerLabs/agentworks/commit/c212c25371f9da9a55f9bbe680e8dd953d8b8798))
* filter batch sessions by console ([42e19d3](https://github.com/WayfarerLabs/agentworks/commit/42e19d33cf303bb1d3177eda4ca828bce8147e5a))
* filter batch sessions by console ([0e56db4](https://github.com/WayfarerLabs/agentworks/commit/0e56db431a62b491c3b4cd1b88e408da664c71a1))
* standardize runnable status inspection ([5bc692b](https://github.com/WayfarerLabs/agentworks/commit/5bc692b9aa20749490493ac7f102ebfdcf9ec43c))
* **vm:** improve cloud permission failure handling ([3f97ea3](https://github.com/WayfarerLabs/agentworks/commit/3f97ea3cd357582ceb71c2c065ad23db8d08379d))
* **vm:** manage Debian upgrade checkpoints ([43ce4f7](https://github.com/WayfarerLabs/agentworks/commit/43ce4f7b57dc9755e187e90e76ae1328cfd738be))
* **vm:** support Debian Trixie release transitions ([4887284](https://github.com/WayfarerLabs/agentworks/commit/4887284e534bda2e61bd6aa5d6f9b14c7a4b32ca))


### Bug Fixes

* **aws:** bind VM deletion to account ownership ([de3ce0b](https://github.com/WayfarerLabs/agentworks/commit/de3ce0b39d608d48135dfab9af3e48b258b2e370))
* **aws:** persist reconciled delete identity ([c25222e](https://github.com/WayfarerLabs/agentworks/commit/c25222ec9aa38975be619e80821f0765f92634de))
* **aws:** persist termination acceptance ([48dd5d1](https://github.com/WayfarerLabs/agentworks/commit/48dd5d15e2f2954e4179a06ffc10e1fb31e157c9))
* **aws:** reconcile lost launch responses ([40c4263](https://github.com/WayfarerLabs/agentworks/commit/40c4263299b210ca1b9b8fe1c5a9deda44f96045))
* **aws:** require consecutive absence evidence ([e7f3c94](https://github.com/WayfarerLabs/agentworks/commit/e7f3c9445bcde64c196e73cb476e41e7ae4ac5b6))
* **aws:** require positive cleanup authorization ([99b9527](https://github.com/WayfarerLabs/agentworks/commit/99b95277fcc613dc8f1ae557bed1de8d14bb0466))
* **aws:** retain observed launch outcomes ([750a942](https://github.com/WayfarerLabs/agentworks/commit/750a9422e31efa72737f6460aa74488004953981))
* **aws:** retain unconfirmed create cleanup ([a09994a](https://github.com/WayfarerLabs/agentworks/commit/a09994a29954faf953f12ac70190cdb840242163))
* **aws:** simplify permission safety checks ([28deb14](https://github.com/WayfarerLabs/agentworks/commit/28deb14da3aa3c276c85a4a613d2a8661cdaa3f1))
* **checkpoints:** resume persisted provider recovery ([8d206a3](https://github.com/WayfarerLabs/agentworks/commit/8d206a335fa060a09309f2cd5f47b1768b4abf99))
* **cli:** align runnable status tables ([3e21f77](https://github.com/WayfarerLabs/agentworks/commit/3e21f77a24ad8eed6783f75b9d8836aa9b5f11b7))
* **cli:** bound session status transport payload ([3edd3f8](https://github.com/WayfarerLabs/agentworks/commit/3edd3f8d168e17227d91ea0e90160a22be06b477))
* **cli:** close remaining lifecycle probe gaps ([b320e55](https://github.com/WayfarerLabs/agentworks/commit/b320e55e8f5232e9249dfd2f217bda4b452ea4cc))
* **cli:** close status probe stdin ([c666b61](https://github.com/WayfarerLabs/agentworks/commit/c666b6184783c0abd0bce81cd49d4de2f780e091))
* **cli:** complete lifecycle review cleanup ([a654a69](https://github.com/WayfarerLabs/agentworks/commit/a654a694a0854bba0afbc9da6b872c58a21d8924))
* **cli:** distinguish forced fresh harness starts ([564cde0](https://github.com/WayfarerLabs/agentworks/commit/564cde0c7c9d6aa560fcb7541dfdd789c834cbf5))
* **cli:** distinguish tmux absence from probe failure ([d99835d](https://github.com/WayfarerLabs/agentworks/commit/d99835dacb4219d1f61533b6abce448a9cb8e064))
* **cli:** emit complete session status frames ([1c63956](https://github.com/WayfarerLabs/agentworks/commit/1c639563f6cda966c521a5e51f21873b60d62bde))
* **cli:** fail closed during session repair ([8efcc98](https://github.com/WayfarerLabs/agentworks/commit/8efcc98f6fbee2b796736c5c265eeb92aa1ac89d))
* **cli:** fail closed on lifecycle probes ([d193e48](https://github.com/WayfarerLabs/agentworks/commit/d193e48fd10a0fceef96219865e85768965f5203))
* **cli:** harden runnable status observation ([66895c1](https://github.com/WayfarerLabs/agentworks/commit/66895c103059ea5ea9b2c2f148dbbaa62462c4c4))
* **cli:** harden status inspection boundaries ([d35c7c3](https://github.com/WayfarerLabs/agentworks/commit/d35c7c3b9adfe7de615f16df102700c258e6f75f))
* **cli:** isolate remote Lima guest commands ([638fa01](https://github.com/WayfarerLabs/agentworks/commit/638fa0185983786eedc50f513fad20b602e0748c))
* **cli:** keep console nesting policy in one owner ([9c388fc](https://github.com/WayfarerLabs/agentworks/commit/9c388fc3f8783b0635cced0b4358643d21707ebc))
* **cli:** preserve durable lifecycle state ([4f7d70b](https://github.com/WayfarerLabs/agentworks/commit/4f7d70b1fb3097e54c437db686addf10046742cf))
* **cli:** preserve resume confirmation ([715d6d4](https://github.com/WayfarerLabs/agentworks/commit/715d6d445cda42867589f26070c4390945a58dd1))
* **cli:** quote exact tmux targets for zsh ([211edd0](https://github.com/WayfarerLabs/agentworks/commit/211edd0b2074d8517930172a23d1f6b8ceba5123))
* **cli:** recook the console before interactive prompts ([41022f4](https://github.com/WayfarerLabs/agentworks/commit/41022f4d680f7e831429229eedcc19acd0ee9c8d))
* **cli:** recook the console before interactive prompts ([1f2cf71](https://github.com/WayfarerLabs/agentworks/commit/1f2cf717645d96c326a5ca76fb88471ceaadc34e))
* **cli:** repair identity before console selection ([1081470](https://github.com/WayfarerLabs/agentworks/commit/1081470fa0ab315c3e0221da8142a87ad9b292a1))
* **cli:** sanitize lifecycle recovery output ([6565bd5](https://github.com/WayfarerLabs/agentworks/commit/6565bd58958052eedc0d0f628b044853554642b6))
* **cloud:** simplify permission diagnostics ([3468074](https://github.com/WayfarerLabs/agentworks/commit/3468074ff78cf2d674619e881ab5327e2b77717f))
* **console:** handle legacy running selection ([8ee85e0](https://github.com/WayfarerLabs/agentworks/commit/8ee85e03e9455aeffbf8078a2b4b5ed22d5cb95e))
* **db:** finish transaction-aware CRUD migration ([023c6d6](https://github.com/WayfarerLabs/agentworks/commit/023c6d62a9d63eeddd191f8052a8431b97bacc03))
* **db:** finish transaction-aware CRUD migration ([1873468](https://github.com/WayfarerLabs/agentworks/commit/18734687c574371948c5725a8b51e5b14dfe9540))
* **db:** preserve session runtime transaction atomicity ([41d0fea](https://github.com/WayfarerLabs/agentworks/commit/41d0fead9ce79d3e7c1fdc1e77921fd0bac51605))
* **lima:** bound VZ recovery to local placement ([8145c66](https://github.com/WayfarerLabs/agentworks/commit/8145c6620c4b238860b54270ce6b2277a06a7811))
* **lima:** harden VZ checkpoint recovery ([ce14938](https://github.com/WayfarerLabs/agentworks/commit/ce149385505080ab6def3b93cc395f277a038b54))
* **lima:** make VZ restore interruption safe ([1d0dced](https://github.com/WayfarerLabs/agentworks/commit/1d0dced3be09b4eb40f6f2e76b5298a4613d8444))
* **lima:** support VZ recovery checkpoints ([58c3f24](https://github.com/WayfarerLabs/agentworks/commit/58c3f24e720ca10d99accf609df182c5c781d444))
* **ssh:** drop forced -tt on Windows, close stdin with ssh -n ([c962f52](https://github.com/WayfarerLabs/agentworks/commit/c962f52043e9ea239197ad96d5a383f98db9164d))
* **ssh:** drop the Windows forced-tt default, close stdin with ssh -n ([9e6420a](https://github.com/WayfarerLabs/agentworks/commit/9e6420ac1329a678ad95f42d030a10f8e00d0b45)), closes [#361](https://github.com/WayfarerLabs/agentworks/issues/361)
* **ssh:** force -T for byte-exact stdin regardless of ssh config ([e9eb956](https://github.com/WayfarerLabs/agentworks/commit/e9eb9565a31eb17e40531029ac33988a754c38b6))
* **ssh:** force -T on every non-tty=True run() so config cannot inject a pty ([584ac5f](https://github.com/WayfarerLabs/agentworks/commit/584ac5f6e6a9731bca3e43aa8b8bf4c85f11f6a2))
* **tests:** isolate CLI request flags ([2f9c336](https://github.com/WayfarerLabs/agentworks/commit/2f9c3360b5eb0e543688330d3d0a5df85fa01d0a))
* **transport:** quote remote copy paths ([656fe44](https://github.com/WayfarerLabs/agentworks/commit/656fe4470dbf0b7d2a2efed82415ec3c7126c5ca))
* **transports:** close stdin on no-payload run across all transports ([3b8a736](https://github.com/WayfarerLabs/agentworks/commit/3b8a736243edc14acecb4dcab4cfa37c6369bc35))
* **vm:** address release feedback ([c73066b](https://github.com/WayfarerLabs/agentworks/commit/c73066ba13b2b86e31dc25febdbb07e740c7ae15))
* **vm:** bound retained delete handoffs ([1e8b278](https://github.com/WayfarerLabs/agentworks/commit/1e8b27820d12732492b04c64b68e0457236005d1))
* **vm:** fail closed across checkpoint providers ([b652a89](https://github.com/WayfarerLabs/agentworks/commit/b652a89bb87125d0bcdb4e1174085fb1f2151401))
* **vm:** fail closed at checkpoint shell boundaries ([8e095b1](https://github.com/WayfarerLabs/agentworks/commit/8e095b17c13448cbee9ad51f9f72af5bf0dbec2c))
* **vm:** harden managed checkpoint recovery ([c122c6b](https://github.com/WayfarerLabs/agentworks/commit/c122c6b3b6d715fea5fe6d5b83e7c45b410b38f7))
* **vm:** harden release-transition correction ([75b77e0](https://github.com/WayfarerLabs/agentworks/commit/75b77e0ac1bcf64a92c772b1f300b538a4eb0d57))
* **vm:** preserve checkpoint failure recovery ([951d061](https://github.com/WayfarerLabs/agentworks/commit/951d061be4090d6074adc8d98662dd98fdadb8da))
* **vm:** preserve provider authorization failures ([335df06](https://github.com/WayfarerLabs/agentworks/commit/335df06662a151aceaa9fb9430c47eae14b83853))
* **vm:** preserve retained state atomically ([1cf9148](https://github.com/WayfarerLabs/agentworks/commit/1cf91480752ac54b3ce55d240891166d647044fb))


### Documentation

* **apt:** explain ngrok Trixie suite mapping ([df56670](https://github.com/WayfarerLabs/agentworks/commit/df56670eceec6744cad2916b142396429cd6347f))
* **aws:** clarify manual recovery boundary ([ab41d33](https://github.com/WayfarerLabs/agentworks/commit/ab41d33965a93952a17b94cc45c56caaae928f96))
* **aws:** make manual launch recovery exact ([6b12d1e](https://github.com/WayfarerLabs/agentworks/commit/6b12d1e2bf386024af7e554a982c66c3a072ae8b))
* clarify console filter behavior ([12908cc](https://github.com/WayfarerLabs/agentworks/commit/12908cc0603459588c876daa3d95a50dc88857e2))
* correct lifecycle release sequencing ([986552b](https://github.com/WayfarerLabs/agentworks/commit/986552b591e703baa32d0bf5d83c6e1c9dccfb42))
* correct lifecycle release sequencing ([3863be0](https://github.com/WayfarerLabs/agentworks/commit/3863be06f1596c798dfe2e93e0ca7d5f0933a5ee))
* **gcp:** complete firewall permissions ([7edb041](https://github.com/WayfarerLabs/agentworks/commit/7edb041007548b4a308b80e6801670790b27d443))
* **ssh:** name the Win32-OpenSSH [#1338](https://github.com/WayfarerLabs/agentworks/issues/1338) race in the argv builder ([618ffbb](https://github.com/WayfarerLabs/agentworks/commit/618ffbb64992b4d4bb5d9f48cb0ff932a65cf45f))
* **vm-platform:** align detailed resource lifecycle ([a163afe](https://github.com/WayfarerLabs/agentworks/commit/a163afe0da962903a8b23eda6cae0ce5cb3ee832))
* **vm-platform:** clarify platform obligations ([3e211e0](https://github.com/WayfarerLabs/agentworks/commit/3e211e0a68927f70edd04033568dc5a79d2df498))
* **vm-platform:** keep obligations implementable ([6a59d86](https://github.com/WayfarerLabs/agentworks/commit/6a59d86c7d23ea6d03c765ee6ce0b00745d66a4a))
* **vm-platform:** qualify ingress recovery detail ([d78cdc0](https://github.com/WayfarerLabs/agentworks/commit/d78cdc01f45bda0165ec43badf76eb45d7212e54))
* **vm-platform:** qualify resource cleanup ([5f32bca](https://github.com/WayfarerLabs/agentworks/commit/5f32bcaf3750d7d840cf18fc87223d0605dde295))
* **vm-platform:** restore resource lifecycle obligation ([c0248e4](https://github.com/WayfarerLabs/agentworks/commit/c0248e4fc9400cc1867ae826073ebed94c72f2aa))
* **vm-platform:** restore resource lifecycle obligation ([3f15538](https://github.com/WayfarerLabs/agentworks/commit/3f155381ca4f20361c9f03f902f2432e9bd490ba))
* **vm-platform:** scope managed resource cleanup ([ba6b797](https://github.com/WayfarerLabs/agentworks/commit/ba6b797cca557b905358c4cd1aedb9ad385111bb))
* **vm-platform:** sharpen resource ownership terms ([f89c9d5](https://github.com/WayfarerLabs/agentworks/commit/f89c9d51b58cdd626f88d7481c1755850396af34))
* **vm-platform:** update capability obligations ([2e00526](https://github.com/WayfarerLabs/agentworks/commit/2e00526e58673f5c1be1c684833b954409037121))
* **vm:** align checkpoint JSON order ([16729c3](https://github.com/WayfarerLabs/agentworks/commit/16729c349b051586dfdf2d303c1c4ec17494ff8a))
* **vm:** align provider operation contracts ([2b69d9b](https://github.com/WayfarerLabs/agentworks/commit/2b69d9b566417ed768e6e925735a79a96ab6a018))
* **vm:** document cloud platform permissions ([54dc307](https://github.com/WayfarerLabs/agentworks/commit/54dc3077757ad0034c14760f47a664989a4c9e06))

## [0.17.0](https://github.com/WayfarerLabs/agentworks/compare/v0.16.0...v0.17.0) (2026-08-31)


### ⚠ BREAKING CHANGES

* **cli:** Git credential manifests now require a provider-owned structured `source`; rewrite released `provider.token` forms and follow `docs/guides/upgrading-to-0.17.md` before reinitializing users.
* **vm:** Existing VMs require one successful agw vm reinit NAME before ordinary Agentworks SSH operations proceed. If the installed key no longer works, use platform or provider recovery or recreate the VM.
* **schema:** harness-integration contract version 2 removes merge_config; third-party integrations must express merge behavior on their config model.

### Features

* **cli:** render instance descriptions as YAML ([9444c5f](https://github.com/WayfarerLabs/agentworks/commit/9444c5f47948229f4492ff438a0466fa26c17362))
* **cli:** render instance specs as YAML ([38b9110](https://github.com/WayfarerLabs/agentworks/commit/38b9110f3431dcc97016a923a8b4d59b3dc58be9))
* **cli:** support runtime Git identities ([60d8805](https://github.com/WayfarerLabs/agentworks/commit/60d88050414cfab343629c1cad5dbbd148036fe1))
* **cli:** support runtime Git identities ([15ba89e](https://github.com/WayfarerLabs/agentworks/commit/15ba89ecd26eb81166eb7dad5d0adfa30c7ce416))
* **console:** support indexed session additions ([261ca00](https://github.com/WayfarerLabs/agentworks/commit/261ca0092b0c9cefd8a92f288e7074cef35a6088))
* **schema:** add model-directed merge strategies ([2818de9](https://github.com/WayfarerLabs/agentworks/commit/2818de9c716e0e4edf1deb7b0ebee490eb0d8f62))
* **schema:** direct layer merging from models ([eab13fb](https://github.com/WayfarerLabs/agentworks/commit/eab13fb31f5e80229d7de2c5d63d66e3922e1e5a))
* **vm:** record applied SSH identity ([d551de5](https://github.com/WayfarerLabs/agentworks/commit/d551de510c12452774d0f89abde9826c204e0b74))
* **vm:** record applied SSH identity ([68961b7](https://github.com/WayfarerLabs/agentworks/commit/68961b788b6a7c861a6a0dd40d21f0ffa63a8921))


### Bug Fixes

* address merge strategy review feedback ([8073287](https://github.com/WayfarerLabs/agentworks/commit/80732870aca9190702d9bd65d00e9bb6d63fd254))
* **cli:** clarify lifecycle evidence inspection ([b426178](https://github.com/WayfarerLabs/agentworks/commit/b426178f799dabe7b2db4a5b5106380d1416705a))
* **cli:** complete doctor database counts ([8c9057c](https://github.com/WayfarerLabs/agentworks/commit/8c9057ceed5da37a0789fc44b7f8774813ccc406))
* **cli:** complete doctor database counts ([063ee6a](https://github.com/WayfarerLabs/agentworks/commit/063ee6ae1703a51ea38acbcc782d310f924a5226))
* **cli:** correct Git credential preparation ([59c105f](https://github.com/WayfarerLabs/agentworks/commit/59c105fb65ea2ff5a7079fdd7ec0f094c79dcac9))
* **cli:** degrade workspace and agent inspection ([167239c](https://github.com/WayfarerLabs/agentworks/commit/167239c15bf761651a2eec6d1d512ee25e68ccba))
* **cli:** harden credential reconciliation portability ([dbb7e0a](https://github.com/WayfarerLabs/agentworks/commit/dbb7e0ac98cd3e40ae2b5963ed1fd23418bc74aa))
* **cli:** keep instance records independent ([38a4539](https://github.com/WayfarerLabs/agentworks/commit/38a4539196486ba2aaab7dc7c87443cbc02e059f))
* **cli:** report healthy secret sources as ok ([d92dfd6](https://github.com/WayfarerLabs/agentworks/commit/d92dfd6f419faddcdae243a9cd6f1898c9e6a95e))
* **console:** preflight identity before secret prompts ([dc41c37](https://github.com/WayfarerLabs/agentworks/commit/dc41c3745cd9b0729efd289380f324903d9c8d57))
* **console:** preflight live changes before mutation ([69051b7](https://github.com/WayfarerLabs/agentworks/commit/69051b7d7ebf09ae2ddd3e5241f7b94fe34ed79b))
* **console:** preflight live changes before mutation ([863a733](https://github.com/WayfarerLabs/agentworks/commit/863a733a6958d586c7af0b0ad9ee403754394f1d))
* **console:** preserve typed concurrent add errors ([d9561ff](https://github.com/WayfarerLabs/agentworks/commit/d9561ff4ebabbc37b1b119531cd45b1129e7ae3d))
* **git-credentials:** check active GitHub identity ([11e1e62](https://github.com/WayfarerLabs/agentworks/commit/11e1e62ba31fad06d8aa9bb578c502f30974fa39))
* **git-credentials:** check target CLI readiness ([f72884f](https://github.com/WayfarerLabs/agentworks/commit/f72884fddc7cf847a84d472a3d21c0debc8df7a4))
* **git-credentials:** check target user commands ([b2f1dc9](https://github.com/WayfarerLabs/agentworks/commit/b2f1dc99272448db1fa681897d6a0ca026c55985))
* **vm:** surface SSH evidence upgrade boundary ([4bc0c79](https://github.com/WayfarerLabs/agentworks/commit/4bc0c797807ca1fb05bad8b57bed2e988d848d3e))


### Documentation

* **sdd:** clarify lifecycle evidence ([f870b90](https://github.com/WayfarerLabs/agentworks/commit/f870b9030b3b34fa7f718039253d3224dcac2638))
* **sdd:** prepare instance model closeout ([4237dde](https://github.com/WayfarerLabs/agentworks/commit/4237dde681a6d2f703bbc23a02003718f521cdc9))

## [0.16.0](https://github.com/WayfarerLabs/agentworks/compare/v0.15.0...v0.16.0) (2026-08-28)


### Features

* **cli:** add instance-specific spec overlays ([56f9687](https://github.com/WayfarerLabs/agentworks/commit/56f9687bf479454023009b6463616d3cef28d848))
* **cli:** add instance-specific spec overlays ([c3dcad6](https://github.com/WayfarerLabs/agentworks/commit/c3dcad66cdc9f72da31eae7c45218e8c0cbe8189))
* **db:** add typed instance state store ([97c3a76](https://github.com/WayfarerLabs/agentworks/commit/97c3a76de365feb9f2fd074c8e63c46752465063))
* **harnesses:** add fresh session workload inputs ([fa54d51](https://github.com/WayfarerLabs/agentworks/commit/fa54d517d75db0842248377d130196b57d49873b))
* **harnesses:** add fresh session workload inputs ([01f35f0](https://github.com/WayfarerLabs/agentworks/commit/01f35f0d81e7c25c866420a6563317bfe7e44ff2))
* **vm:** support admin instance specs ([75f3056](https://github.com/WayfarerLabs/agentworks/commit/75f3056ca0fbc233a833cfc5f0d6bf3de28cab22))


### Bug Fixes

* **azure:** adopt nested compute model properties ([88b2039](https://github.com/WayfarerLabs/agentworks/commit/88b20396ea0f0f1592a7058d7e3f39b708d5f5dc))
* **azure:** adopt nested compute model properties ([2f279d6](https://github.com/WayfarerLabs/agentworks/commit/2f279d6df0db0786448794d567815b4e2e3999c6))
* **azure:** adopt nested network model properties ([b1a835b](https://github.com/WayfarerLabs/agentworks/commit/b1a835b20cc81d8435b61052d464dc1e24f3e54b))
* **azure:** require the compute SDK that declares nested properties ([51fb120](https://github.com/WayfarerLabs/agentworks/commit/51fb12068843759c30e3a36df1f554b716538aa6))
* **cli:** address instance overlay review findings ([1eff589](https://github.com/WayfarerLabs/agentworks/commit/1eff5895ca74848a89d25b7e549ee23eeb45096b))
* **cli:** adjust session list column sizing ([fe3dd49](https://github.com/WayfarerLabs/agentworks/commit/fe3dd4982b9bb7ab9a1ccf229bed138529e175b9))
* **cli:** complete cloud identifier validation ([d9b26dd](https://github.com/WayfarerLabs/agentworks/commit/d9b26ddf9e43d6e79dbcda045207ab0653f27876))
* **cli:** explain instance spec layering ([7e795c9](https://github.com/WayfarerLabs/agentworks/commit/7e795c9701b4623728f4ce679f4c665846e6a876))
* **cli:** honor host separators in home paths ([1bdbb03](https://github.com/WayfarerLabs/agentworks/commit/1bdbb03d6fc16f360203f811ef8f9251144a03ea))
* **cli:** preserve instance overlay intent ([7e871da](https://github.com/WayfarerLabs/agentworks/commit/7e871da173290bc0b28c839b048e4a18570ac7ce))
* **cli:** reject blank cloud identifiers ([3bd58c3](https://github.com/WayfarerLabs/agentworks/commit/3bd58c32524d021410bade1cd87a795f59e93169))
* **cli:** reject trailing newlines in names ([5372bff](https://github.com/WayfarerLabs/agentworks/commit/5372bffa3d8d09d3a142e102a32f590c1e2fd211))
* **cli:** require name regexes to consume full input ([c5b8368](https://github.com/WayfarerLabs/agentworks/commit/c5b8368cc5ff8057a483d83845ddbc6f43d8c3f8))
* **cli:** stop offering an empty default at a secret prompt ([20b0808](https://github.com/WayfarerLabs/agentworks/commit/20b080804629948e63465a7c559c089b875fd16a))
* **cli:** stop offering an empty default at a secret prompt ([43a4e6b](https://github.com/WayfarerLabs/agentworks/commit/43a4e6b3191d036fc2906b41caf1b20392b7f089))
* **cli:** use platform separators in displayed host paths ([4c0a51f](https://github.com/WayfarerLabs/agentworks/commit/4c0a51fabf26174237dda4554f57ad43c08dd6d0))
* **cli:** widen session list mode column ([59f3079](https://github.com/WayfarerLabs/agentworks/commit/59f3079f0d251ef9b3b296cf8fb4a2abecd1eedc))
* **config:** reject blank cloud identifiers ([35cdf44](https://github.com/WayfarerLabs/agentworks/commit/35cdf44cb9371fef322bea65c265ed61e8454a00))
* **doctor:** retain declared checks without live state ([d22cb38](https://github.com/WayfarerLabs/agentworks/commit/d22cb38166a18c2f115189d497e2a0a985300462))
* **harnesses:** preserve workload inputs across launches ([4b60f27](https://github.com/WayfarerLabs/agentworks/commit/4b60f27b085348701a1d329d4995b345881a6f2e))
* **plugins:** allow trailing digits in plugin names ([681148b](https://github.com/WayfarerLabs/agentworks/commit/681148b75f1c42a7c9e216d683e286118319b44e))
* **plugins:** validate plugin identifiers ([9257461](https://github.com/WayfarerLabs/agentworks/commit/925746135b146733e7a6a5cd01319469d2c858d6))
* **resources:** keep create prechecks declaration-only ([f1e36ed](https://github.com/WayfarerLabs/agentworks/commit/f1e36ed470a46b000ab2ef12f83b65eae3e7dcbb))
* **resources:** preserve incomplete live state semantics ([6ad9bf2](https://github.com/WayfarerLabs/agentworks/commit/6ad9bf2e41e44ebd287b8ee641f3b9835ad1db1e))
* **resources:** publish live state before finalization ([b20a486](https://github.com/WayfarerLabs/agentworks/commit/b20a48657a8ad68b97af66d7b9527d1f5ee359d7))
* **secrets:** validate described secret names ([20e7b6e](https://github.com/WayfarerLabs/agentworks/commit/20e7b6e2740d0bde533ba31648a974f6e925ba2e))
* **secrets:** validate described secret names ([ce86b84](https://github.com/WayfarerLabs/agentworks/commit/ce86b843a73d132367429d8e493887e17154b4c5))
* **sessions:** explain retained created agents ([0547f81](https://github.com/WayfarerLabs/agentworks/commit/0547f8138272d320a45a4eb8adef713d5a69dfcb))
* **ssh:** refuse sensitive stdin over a forced TTY ([23a7419](https://github.com/WayfarerLabs/agentworks/commit/23a741954ca71e17c7b702b54186a779d6fee14f))
* **ssh:** refuse sensitive stdin over a forced TTY ([151be2d](https://github.com/WayfarerLabs/agentworks/commit/151be2d3c355c07ed46687520969a7279fc6cbe7))
* **ssh:** stop forwarding the Windows TTY default into stdin writes ([27abb9f](https://github.com/WayfarerLabs/agentworks/commit/27abb9fa07f7318dad93654410b7b3bb8b005941))
* **transports:** clean terminal restore on interactive detach ([dcc4eb7](https://github.com/WayfarerLabs/agentworks/commit/dcc4eb786feccfaed0b6277ab6824630307bbfa6))
* **transports:** clean terminal restore on interactive detach ([80c813d](https://github.com/WayfarerLabs/agentworks/commit/80c813db47f7d53818619710f8ffbcc54e51ce73))
* **transports:** decode child output as text mode did, and contain encode failures ([ea4a3a9](https://github.com/WayfarerLabs/agentworks/commit/ea4a3a9b1d631836da286ea734969c77385c551e))
* **transports:** deliver stdin to child processes byte-exact ([3d7c213](https://github.com/WayfarerLabs/agentworks/commit/3d7c213a811ea33cac0eb76ce86b9b809f54fad0))
* **transports:** deliver stdin to child processes byte-exact ([d1c614e](https://github.com/WayfarerLabs/agentworks/commit/d1c614e7efb2e1cf46ce971e46e0d1674d6f8433))
* **transports:** triage saga-lead review on terminal-restore ([69bcfde](https://github.com/WayfarerLabs/agentworks/commit/69bcfde9ed7764e31152a415c88d0c5ae1966957))
* **vm:** address paired overlay feedback ([d032e9f](https://github.com/WayfarerLabs/agentworks/commit/d032e9fbfefb7c4d1c080d671f9703d1c676e5fc))
* **vm:** evolve paired instance overlays ([cc47322](https://github.com/WayfarerLabs/agentworks/commit/cc47322f5e91072512975b3304d9d507d06e93e4))
* **vm:** prioritize stored schema evolution ([7883a89](https://github.com/WayfarerLabs/agentworks/commit/7883a8980e73c8d5822d29c6e00b11f486a2416f))
* **vms:** remove workspace files on VM delete ([96492ff](https://github.com/WayfarerLabs/agentworks/commit/96492ff4af938cb747dfb449554a116ae7dc36d3))


### Documentation

* **cli:** correct the plugin registration example and unblock ruff 0.16 ([1977739](https://github.com/WayfarerLabs/agentworks/commit/19777392357f488f995f12d4e8956f14a6f6e8e5))
* **git-credential:** separate top-level statements in the example ([a0c206f](https://github.com/WayfarerLabs/agentworks/commit/a0c206f250a7406cc9f0c9f06c28f585148c5a58))
* **guide:** plan onboarding choices up front ([e1db802](https://github.com/WayfarerLabs/agentworks/commit/e1db8029378f0d617788ea78f198a62c76b361ee))
* **guide:** plan onboarding choices up front ([c4116b9](https://github.com/WayfarerLabs/agentworks/commit/c4116b99eac45d862cb50b917e8a73d2b28d560d))
* **plugins:** show the real installed-module registration ([63fd298](https://github.com/WayfarerLabs/agentworks/commit/63fd298f77bb82bf5302f3444e05546a940de886))
* **vm:** explain artifact name grammar ([3f09201](https://github.com/WayfarerLabs/agentworks/commit/3f09201763ca73fdc11efc65f55f50468a2c6e38))

## [0.15.0](https://github.com/WayfarerLabs/agentworks/compare/v0.14.1...v0.15.0) (2026-08-25)

**Operators: read the [0.15 upgrade guide](https://github.com/WayfarerLabs/agentworks/blob/main/docs/guides/upgrading-to-0.15.md) before upgrading.** The breaking-change note below is addressed to secret-backend authors. This release also changes behavior you may be relying on without touching a backend: `agw doctor` can now exit nonzero from a provider or network condition, which turns a CI job that gates on it red; doctor, `agw secret describe`, and preflight now perform provider work where they previously performed none; `agw secret verify`'s output columns and vocabulary changed, so scripts parsing it will break; and global `--non-interactive` now means terminal input only, no longer controlling presentation and no longer implying an unattended fail-fast. The guide covers each with what to do about it.

### ⚠ BREAKING CHANGES

* **secrets:** Secret backends must declare contract_version 1, implement preview and resolve with tagged results, and declare exact TTY support. Replace prepare, would_attempt, external_operation_timeout, backend exceptions, and legacy runtime outcomes before upgrading.

### Features

* **console:** support indexed session reordering ([2f99d63](https://github.com/WayfarerLabs/agentworks/commit/2f99d630011a064d2fd787d3892994d667320ec6))
* **console:** support indexed session reordering ([a94c6cb](https://github.com/WayfarerLabs/agentworks/commit/a94c6cb9fa182e65e9d05b54daeb402892b654ac))
* **secrets:** rewrite backend preview contract ([b8f94fd](https://github.com/WayfarerLabs/agentworks/commit/b8f94fdace77324e613a40c92d340639ae23e9d9))
* **sessions:** list console associations in describe ([0a44b56](https://github.com/WayfarerLabs/agentworks/commit/0a44b569fd38def7d6bee7d3a86f856df6ffebb9))
* **sessions:** list console associations in describe ([252e749](https://github.com/WayfarerLabs/agentworks/commit/252e7498089d0cfcf6e32c0ba9bd4fab8e84049f))


### Bug Fixes

* **console:** make reorder placement explicit ([2c2a82e](https://github.com/WayfarerLabs/agentworks/commit/2c2a82edf778af1f3d32152a4d0f4493c1eb9cce))
* **doctor:** deduplicate indeterminate secret notes ([673d780](https://github.com/WayfarerLabs/agentworks/commit/673d780fbd210c6eb9601b7d7ced25a9842ffa03))
* **doctor:** distinguish prompt and skipped secret previews ([ac9b578](https://github.com/WayfarerLabs/agentworks/commit/ac9b578f025a00152d6f1ed6fe44f983c7e97a08))
* **doctor:** distinguish prompt from skipped previews ([3e90ab4](https://github.com/WayfarerLabs/agentworks/commit/3e90ab40608c47cec94468a2e13676994c3e3f9e))
* **doctor:** lead with secret source mapping ([b28adec](https://github.com/WayfarerLabs/agentworks/commit/b28adec82d2aadd05c4f1b790b5c8e4fa18b47ce))
* **doctor:** treat indeterminate secrets as healthy ([76cc2d2](https://github.com/WayfarerLabs/agentworks/commit/76cc2d268172ed46a6f17e72412f45e711692af3))
* **init:** make safe directory setup convergent ([3809beb](https://github.com/WayfarerLabs/agentworks/commit/3809bebdc6ab3150c572da4a8b0d0613839c456b))
* **init:** make safe directory setup convergent ([c56a865](https://github.com/WayfarerLabs/agentworks/commit/c56a865fe4bb2eb18bd86c7f21051d4347ab6bfb))
* **onboarding:** close integration review gaps ([8fbf71a](https://github.com/WayfarerLabs/agentworks/commit/8fbf71a4dc5b8b5932934537c55d0940d10d28c9))
* **secrets:** align preview contract invariants ([542a905](https://github.com/WayfarerLabs/agentworks/commit/542a90506e24d18e202cfb0a057167f11379ed71))
* **secrets:** clarify doctor mapping and parse app impact ([b2e8f74](https://github.com/WayfarerLabs/agentworks/commit/b2e8f74ec7505d23ac5768e9a3efc8c251bb97d4))
* **secrets:** close broker dispatch boundary ([0751b7c](https://github.com/WayfarerLabs/agentworks/commit/0751b7c0e705f999163ae69e553591af67e121a9))
* **secrets:** harden lazy backend boundaries ([504a151](https://github.com/WayfarerLabs/agentworks/commit/504a151879d1dfe8191b2603cd34089f1b5aa937))
* **secrets:** harden preview boundaries ([9bcc1bf](https://github.com/WayfarerLabs/agentworks/commit/9bcc1bf851475bf1180acd81234814bb3a4c8f3e))
* **secrets:** harden preview boundaries ([f8fa3d3](https://github.com/WayfarerLabs/agentworks/commit/f8fa3d31df6e9c745eeee0c024413b4afd06ba88))
* **secrets:** harden preview contract boundaries ([658ea81](https://github.com/WayfarerLabs/agentworks/commit/658ea8194d1cbb335cb394ed7e235a6fcd20d187))
* **secrets:** parse explicit app authentication impact ([061337a](https://github.com/WayfarerLabs/agentworks/commit/061337a87620a70be5b601a43fcc641eac4c4a04))
* **secrets:** preserve protected warning exits ([2a0b47f](https://github.com/WayfarerLabs/agentworks/commit/2a0b47feb26be2187507df6f6f4db7fd8cdfca9f))
* **secrets:** restore complete batch doom ([dda1f05](https://github.com/WayfarerLabs/agentworks/commit/dda1f055b5857a29cf45505d87ea984f857401d0))


### Documentation

* **cli:** correct Click dependency rationale ([c0d10bd](https://github.com/WayfarerLabs/agentworks/commit/c0d10bdfe68ea9167f50fc5612c2d3f1f49ffef9))
* **cli:** correct Click dependency rationale ([c292dfc](https://github.com/WayfarerLabs/agentworks/commit/c292dfcb801ef767df20c334a750504d420769d7))
* **guides:** add the 0.15 operator upgrade guide ([ed49ae3](https://github.com/WayfarerLabs/agentworks/commit/ed49ae3bebca56498ea8052db1ccc8dd5e9ac5b6))
* link the 0.15 upgrade guide from the surfaces it explains ([d01506b](https://github.com/WayfarerLabs/agentworks/commit/d01506ba610e4809532792d36b9abb75edc5bd34))

## [0.14.1](https://github.com/WayfarerLabs/agentworks/compare/v0.14.0...v0.14.1) (2026-08-19)


### Features

* **cli:** add eager --version flag to the root command ([16e8275](https://github.com/WayfarerLabs/agentworks/commit/16e82757fa6ba3b0e27790e2088b083c7302cc9e))
* **secrets:** name the likely cause of a onepassword timeout ([29f8828](https://github.com/WayfarerLabs/agentworks/commit/29f882836f3072b20a78d1769201fd7991f03c30))


### Bug Fixes

* **cli:** crash-free console output on legacy Windows codepages, LF machine output ([e247c42](https://github.com/WayfarerLabs/agentworks/commit/e247c429db1f4e3346b82de5eaabce077f179a44))
* **cli:** extend read-only config tolerance to graph show, address review ([a6b9df0](https://github.com/WayfarerLabs/agentworks/commit/a6b9df077478a8726bbadb372977dca21ebba807))
* **cli:** keep console output crash-free on legacy Windows codepages ([b92e87f](https://github.com/WayfarerLabs/agentworks/commit/b92e87fb2ef0a2daa86ea9eb6ca10b8f000152d9))
* **cli:** keep the agent list implicit-grant legend consistent with what renders ([d99f598](https://github.com/WayfarerLabs/agentworks/commit/d99f5985bbe1aa162952a373b740f698aaca16f5))
* **cli:** let resource kinds/list tolerate a missing operator SSH key ([0fb70d3](https://github.com/WayfarerLabs/agentworks/commit/0fb70d3746dee983b602cec0236c81acbaedf5d1))
* **cli:** let resource show tolerate a missing operator SSH key ([7ea28a9](https://github.com/WayfarerLabs/agentworks/commit/7ea28a91f02127e6d88f35ae3fe5998a8959e6bf))
* **cli:** onboarding ergonomics quick wins from the 0.14.0 field run ([05db55f](https://github.com/WayfarerLabs/agentworks/commit/05db55f0f1d44622ad7adebaf7b0fc8837eda546))
* **cli:** render agent list with the shared table formatter, explain the * marker ([f7a0d9e](https://github.com/WayfarerLabs/agentworks/commit/f7a0d9e0414c78c5de0648c1277181cf8b2c66d3))
* **cli:** resource edit tolerates workload-gated config issues ([e14a0f7](https://github.com/WayfarerLabs/agentworks/commit/e14a0f7f616ebe98125a10509b9a4f646b15d49c))
* **config:** read-only inspection commands tolerate missing SSH key files ([c01263d](https://github.com/WayfarerLabs/agentworks/commit/c01263d0c3685ea8af8096e37ce8056dfce6c9e5))
* **guide:** cross-reference the fence-widening duplicate, fix index verb ([0088129](https://github.com/WayfarerLabs/agentworks/commit/00881294ee6d1af355bba5a2b30ffef264d232c2))
* **guide:** disclose release-topic addresses in the index, fence-safe evidence ([a613afc](https://github.com/WayfarerLabs/agentworks/commit/a613afca3985366d8cb7bcbd77f6ce30d2231b36))
* **guide:** disclose the release-notes address form from the index ([c4e6e0f](https://github.com/WayfarerLabs/agentworks/commit/c4e6e0f9bc14d2de30fe17ace615bf4d43865411))
* **guide:** render release evidence fence-safe instead of markdown-escaped ([ac3e784](https://github.com/WayfarerLabs/agentworks/commit/ac3e784b298a09f6d1dbff9437da2facc92bb1b2))
* **secrets:** close the timeout guidance channel to a core-owned identifier set ([a67705d](https://github.com/WayfarerLabs/agentworks/commit/a67705d9f3d2b38111c6735cc19c37677f00eee3))
* **secrets:** make the describe resolution-preview summary conditional ([6ddcf48](https://github.com/WayfarerLabs/agentworks/commit/6ddcf481b19aed181180a316ffe8a54b9c350481))
* **secrets:** make the describe resolution-preview summary name the fall-through chain ([b517374](https://github.com/WayfarerLabs/agentworks/commit/b517374868bd9d7ae0de24fbda4963403a6a262e))
* **sessions:** write raw session-log capture as exact UTF-8 bytes ([97d22c5](https://github.com/WayfarerLabs/agentworks/commit/97d22c5fb12655a6fb5291df7c27f6d812a4453d))
* **sessions:** write the whole raw capture, not one write's worth ([da272ae](https://github.com/WayfarerLabs/agentworks/commit/da272ae6c7d50adeb7353012145a8a3eac546699))


### Documentation

* **cli:** add --version to the Global Options table ([cb94aa2](https://github.com/WayfarerLabs/agentworks/commit/cb94aa2cf0dc47e057d16150293e998f2dd5561b))


### Miscellaneous Chores

* **release:** cut the field-evidence fixes as patch release 0.14.1 ([48bcebf](https://github.com/WayfarerLabs/agentworks/commit/48bcebf70f3278c9dbebbb9344803f64f3870842))

## [0.14.0](https://github.com/WayfarerLabs/agentworks/compare/v0.13.0...v0.14.0) (2026-08-18)


### ⚠ BREAKING CHANGES

Before upgrading from 0.13, run `agw resource migrate --all` on 0.13 to perform the backed-up,
registry-verified conversion of legacy TOML resources; 0.14 removes that command, so the
automated migration path exists only before the upgrade.

* **config:** Before, legacy resource sections could trigger a tailored TOML migration error and some resource commands bypassed that refusal; legacy sibling capability fields and presence-selected platform fields also received bespoke rewrites. After, these inputs reach ordinary closed-world validation, and every config-dependent command requires a valid settings-only config.toml. Before upgrading, move each TOML resource into a YAML manifest, then remove all retired resource sections in one cutover. Fold provider, platform, backend, and harness configuration into their tagged tables; replace Azure service_principal with auth.mode service-principal, AWS credentials with auth.mode access-key, and Lima vm_host with placement.mode ssh. Use ambient or local modes for retired explicit-null selectors.
* **git-credential:** Git credential token acquisition keeps the version 2 secret arm, but v0.13 YAML manifests that wrote an outer `token: null` no longer load. Either omit `token` to keep the default secret name, or write `token: {mode: secret}`.
* **config:** `[secret_config].backends` is renamed to `sources`; the ordered precedence list always held source names. Rename the key in `config.toml`. Before: `[secret_config]` with `backends = ["env-var", "prompt"]`. After: `[secret_config]` with `sources = ["env-var", "prompt"]`.
* **env:** Env entries no longer accept the retired mappings that include the unused source as null. Remove the null companion field in each manifest. Before: `EDITOR: {value: vim, secret: null}`. After: `EDITOR: {value: vim}`. Before: `GITHUB_TOKEN: {value: null, secret: github-token}`. After: `GITHUB_TOKEN: {secret: github-token}`.

### Features

* add always-available Agentworks assistance ([cb00487](https://github.com/WayfarerLabs/agentworks/commit/cb00487f98f64a1d5b5a8af26e9acb1c4c74fe93))
* **claude:** add reasoning effort ([d83383d](https://github.com/WayfarerLabs/agentworks/commit/d83383d641c10857ea68ca40a512a09512fe5cc4))
* **claude:** add reasoning effort ([725b393](https://github.com/WayfarerLabs/agentworks/commit/725b393b5a9e83a91aafde6c0d10a8ff0a5bfbc1))
* **cli:** add Claude session preferences ([55eafb9](https://github.com/WayfarerLabs/agentworks/commit/55eafb94f1a3b9486b6f82a22d03add89f2bafa2))
* **cli:** add Claude session preferences ([2fe78ec](https://github.com/WayfarerLabs/agentworks/commit/2fe78ec94aaa459e3c7fd9b0a26ee08ffc3ccda1))
* **cli:** add focused resource show ([bc55961](https://github.com/WayfarerLabs/agentworks/commit/bc559611249cfa45aa2f0c3c725940afe5cd2521))
* **cli:** add focused resource show ([ef84629](https://github.com/WayfarerLabs/agentworks/commit/ef84629dc3a5cc4365a3793e8892d46696b65262))
* **cli:** add graph and resource access primitives ([bcc403d](https://github.com/WayfarerLabs/agentworks/commit/bcc403d670837033e2edc1d40266c4c6dda27749))
* **cli:** add graph inspection and clarify resource commands ([18ed4a7](https://github.com/WayfarerLabs/agentworks/commit/18ed4a7ae33f1a7cce5bd8abe37072f0d0444afa))
* **cli:** cut over resource graph grammar ([b22df51](https://github.com/WayfarerLabs/agentworks/commit/b22df51217fd7037007d03ad20ddb8eeb3459424))
* **cli:** expand focused resource show ([bc4ce49](https://github.com/WayfarerLabs/agentworks/commit/bc4ce49a8c6be83cb6af4a46c0cca17778fbfa48))
* **cli:** implement graph query service ([9c524dd](https://github.com/WayfarerLabs/agentworks/commit/9c524dd8c614ea808f9dd9549d83e714c307a46c))
* **codex:** add session preferences ([c2abe0c](https://github.com/WayfarerLabs/agentworks/commit/c2abe0c8a3ab683cf9a5dd2552042b0b9fe5c0be))
* **codex:** add session preferences ([7101556](https://github.com/WayfarerLabs/agentworks/commit/71015560415ee52171438d5072f9d27dfedc8328))
* **config:** remove retired compatibility rewrites ([ab0a630](https://github.com/WayfarerLabs/agentworks/commit/ab0a6303f6e3cba268f781af09348b1cc3b78bf5))
* **config:** rename secret source precedence key ([24442cf](https://github.com/WayfarerLabs/agentworks/commit/24442cf2ff8a09a8fc54565a2cbbd32ff79b0a0f))
* **env:** reject retired null companion entries ([7e9ca79](https://github.com/WayfarerLabs/agentworks/commit/7e9ca79f79ee6f22f218f5819114bf849db44c8d))
* **git-credential:** rename secret token acquisition mode ([345162e](https://github.com/WayfarerLabs/agentworks/commit/345162eda013ac07fd4bef172f0c370ac4628f09))
* **guide:** adopt noun verb command grammar ([093c545](https://github.com/WayfarerLabs/agentworks/commit/093c545b2c941fdc96f20efb1f7104c0c9fb383a))
* **guide:** derive index from concept shells ([0830cc2](https://github.com/WayfarerLabs/agentworks/commit/0830cc2744b68422244f657769c0a6dfb3d81fb8))
* **guide:** derive index from concept shells ([d9c06f6](https://github.com/WayfarerLabs/agentworks/commit/d9c06f6565f98d52b19e311557b2f626332862d7))
* **guide:** render the canonical manifesto ([e8f2594](https://github.com/WayfarerLabs/agentworks/commit/e8f25945d88a12b2bf4811b9ff71da173e01e728))
* **guide:** replace guide model with markdown shells ([d090044](https://github.com/WayfarerLabs/agentworks/commit/d090044652fa41514fa83a5fa5823a94895c1519))
* **guide:** replace typed topics with markdown shells ([4ac084c](https://github.com/WayfarerLabs/agentworks/commit/4ac084cdd9aa15dc7dcf4408fe94a70989f3c0ea))
* **guide:** share corrected assistance model ([1c93eea](https://github.com/WayfarerLabs/agentworks/commit/1c93eea5b23ff333477fee97a0c8d31334362690))
* **guide:** share one simple assistance model ([b84a813](https://github.com/WayfarerLabs/agentworks/commit/b84a813f7ffe975a19389077f441e3fb9ae86688))
* **guide:** simplify discovery into trail signs ([cc5bec8](https://github.com/WayfarerLabs/agentworks/commit/cc5bec832d5534b2046467d1d276cb832e86a9b3))
* **guide:** simplify onboarding discovery ([3afcef8](https://github.com/WayfarerLabs/agentworks/commit/3afcef816749e2d980c5d56405ee055c4e60fc23))
* **guide:** teach installer resource plugins ([b9aca08](https://github.com/WayfarerLabs/agentworks/commit/b9aca08db2c226064a9d4505f92494e65eb11a45))
* **plugins:** add Grok Build integration ([30f09ef](https://github.com/WayfarerLabs/agentworks/commit/30f09ef79ea41c3fb032f4e285915790e693aee7))
* **plugins:** add Grok Build integration ([703fb62](https://github.com/WayfarerLabs/agentworks/commit/703fb625dcecf72cef653a79eac7536db63e1114))
* **plugins:** move installer manifests to opt-in plugins ([e0d805d](https://github.com/WayfarerLabs/agentworks/commit/e0d805d5e9432594b750138f99e450697c2c64a0))
* **website:** add via Agent and Manual setup paths ([f47ff7d](https://github.com/WayfarerLabs/agentworks/commit/f47ff7ddb90bec1bbc6ec76af765fef70a3fab8c))


### Bug Fixes

* **claude:** keep effort values open ([197e5c4](https://github.com/WayfarerLabs/agentworks/commit/197e5c4ffd72023597493aae3c8a6a2fc2b0cbac))
* **claude:** keep reasoning effort values open ([04b163e](https://github.com/WayfarerLabs/agentworks/commit/04b163e2e1b03aa9f2f8200225b2c26408bc8af5))
* **claude:** validate reasoning effort values ([7b899f9](https://github.com/WayfarerLabs/agentworks/commit/7b899f95fc932bfffd9095cc334e7997b68e912d))
* **cli:** align focused resource show invariants ([4defbca](https://github.com/WayfarerLabs/agentworks/commit/4defbca1d25b7acf226458df34e7918bb7f0caf2))
* **cli:** clarify Claude settings precedence ([6fe4af4](https://github.com/WayfarerLabs/agentworks/commit/6fe4af4d127bc605ec8bfcbe041beae093c16e8c))
* **cli:** harden resource show Unicode output ([9ab4237](https://github.com/WayfarerLabs/agentworks/commit/9ab423714b23971b9ec7dfebed9d86a80deb28d1))
* **cli:** keep graph facts single-line ([6dba08e](https://github.com/WayfarerLabs/agentworks/commit/6dba08e30885025d2e0ea0ce74ddffd1e7e98ffa))
* **cli:** safely encode machine output Unicode ([ade9375](https://github.com/WayfarerLabs/agentworks/commit/ade93750f229f500bc27308c890cac27aa7f752e))
* **cli:** sanitize graph human output ([663c7b6](https://github.com/WayfarerLabs/agentworks/commit/663c7b61592a5c78ee8b75fa9f50aa2c30a96b45))
* **completion:** normalize guide positional context ([e50d559](https://github.com/WayfarerLabs/agentworks/commit/e50d559acbdefa6df9aaef4482a9fb0eb6d369b8))
* **config:** restore token null migration guidance ([45227f2](https://github.com/WayfarerLabs/agentworks/commit/45227f2197568753ae7103bfbdff7f612ed6c424))
* **db:** classify a busy state database as BUSY, not MALFORMED ([fe83aaf](https://github.com/WayfarerLabs/agentworks/commit/fe83aaf70417d4089a1e0a17c5e76320287a42f7))
* **db:** route the read-only constructor through the busy predicate ([ebe68b6](https://github.com/WayfarerLabs/agentworks/commit/ebe68b6645b3772ac2541fa4b22f4674f004670d))
* **guide:** bound remaining container edges ([7823d5b](https://github.com/WayfarerLabs/agentworks/commit/7823d5b11ce96de0d53054d502a17b9a99d57f27))
* **guide:** close fail-soft exception gaps ([3fd08e9](https://github.com/WayfarerLabs/agentworks/commit/3fd08e9a3097a241fe72dcf18996e3e4b8924665))
* **guide:** close final portability and saga gates ([802d24b](https://github.com/WayfarerLabs/agentworks/commit/802d24bec0f0126d1bbe20aef017b08405745b6d))
* **guide:** close final trail-sign gaps ([fedeefd](https://github.com/WayfarerLabs/agentworks/commit/fedeefd632e4fda9d048d3c7e2d3c658c929128b))
* **guide:** complete grammar review corrections ([cf4471b](https://github.com/WayfarerLabs/agentworks/commit/cf4471b8241323cf06467aa37438841809dd37d4))
* **guide:** complete reserved list contract ([61e1c3c](https://github.com/WayfarerLabs/agentworks/commit/61e1c3cb92b3e0b3c8e432f5f39d1db8bb1ab8b3))
* **guide:** finish assistance simplification ([cd7b19c](https://github.com/WayfarerLabs/agentworks/commit/cd7b19c17225ea6e1b42734937ec84a8bce03c68))
* **guide:** harden bounded markdown parsing ([712eda5](https://github.com/WayfarerLabs/agentworks/commit/712eda528f5478019eaeb204dbcbaa6cd0f9382e))
* **guide:** incorporate final simplification feedback ([0bbe588](https://github.com/WayfarerLabs/agentworks/commit/0bbe58840bf96fce1a264a8d89f1b76ea2e65d58))
* **guide:** isolate installer adapter failures ([62179a3](https://github.com/WayfarerLabs/agentworks/commit/62179a3184107c6ed1e1e12d6ebecdc377e081fb))
* **guide:** make front-door commands executable ([893cb3b](https://github.com/WayfarerLabs/agentworks/commit/893cb3b9e482f2fbeb4b8042759916f0a2bf9a3c))
* **guide:** preserve projection error boundary ([043b7f8](https://github.com/WayfarerLabs/agentworks/commit/043b7f8da5af3516c46a1685d976e58c9945871e))
* **guide:** preserve shell structure during expansion ([52ab781](https://github.com/WayfarerLabs/agentworks/commit/52ab781b4c76df716e57f38483d070398d918923))
* **guide:** require top-level shell directives ([32b1d7d](https://github.com/WayfarerLabs/agentworks/commit/32b1d7d1b2f50bb77e536e908f57b657c15c6404))
* **guide:** shift nested container headings ([999859b](https://github.com/WayfarerLabs/agentworks/commit/999859ba16877d8c984719aea28d8d8ded95298c))
* **guide:** shift nested container headings ([0e1a99b](https://github.com/WayfarerLabs/agentworks/commit/0e1a99b5189954f2d67458b7ea8d0254b8530101))
* **guide:** simplify assistance index ([5d82456](https://github.com/WayfarerLabs/agentworks/commit/5d824568e32c28d3bf7d276fdeaa82a2ec3ba78f))
* **guide:** unify mode ownership ([cb17875](https://github.com/WayfarerLabs/agentworks/commit/cb178751cf4634700e2894f8402ed129e6376213))
* **guide:** use safe plugin verification topics ([11ed089](https://github.com/WayfarerLabs/agentworks/commit/11ed08900c56dacb126eeae7e0bf95357081708d))
* **guide:** validate raw include path segments ([d8bb046](https://github.com/WayfarerLabs/agentworks/commit/d8bb046e2b93c3b5ae2d8a558b58a89324511518))
* **guide:** validate shell directives during discovery ([0bf8b39](https://github.com/WayfarerLabs/agentworks/commit/0bf8b393d96fa320d521e1b679a05b2c03a2a400))
* **guide:** verify installer plugin config ([2e1aa60](https://github.com/WayfarerLabs/agentworks/commit/2e1aa602d740a4607888f25d63754f655d7670b3))
* **json:** restore the stdout write loop the deletion removed ([1e5a638](https://github.com/WayfarerLabs/agentworks/commit/1e5a638213dd2c77d244997c79af7573104b7ea6))
* **packaging:** keep initial plugin version ([475c63f](https://github.com/WayfarerLabs/agentworks/commit/475c63fc9864f3f2b8c6e350abfde455d97319d0))
* **plugins:** close installer review gaps ([7d49bf6](https://github.com/WayfarerLabs/agentworks/commit/7d49bf62144ec6830fb48cf14d2b8ad5db882c9a))
* **plugins:** refuse an impl whose config_for is not callable ([1f0a81e](https://github.com/WayfarerLabs/agentworks/commit/1f0a81e9041afa34d56c2dae27ea542c05b45ccb))
* **plugins:** tighten Grok integration contracts ([92b81b0](https://github.com/WayfarerLabs/agentworks/commit/92b81b0332115846444d3fe1dbe9729125918c87))
* **secrets:** check interaction at preview's two published entry points ([9892610](https://github.com/WayfarerLabs/agentworks/commit/9892610d6cbf6b7537c98b1eb0c4e5ba492fbd25))
* **secrets:** check interaction where no policy can escape the check ([29c75f0](https://github.com/WayfarerLabs/agentworks/commit/29c75f0f033e6e18e70199f77068a17c7e39e554))
* **secrets:** check the policy where rejection still costs nothing ([ca4778f](https://github.com/WayfarerLabs/agentworks/commit/ca4778f4f753f9d92f8c3fd79d852da06b7ca49e))
* **secrets:** restore the source scrubs; the premise for deleting them was false ([cc7dc99](https://github.com/WayfarerLabs/agentworks/commit/cc7dc99108501770d8aa79990cde05516a94c5a3))
* **secrets:** screen the readiness reason; sink escaping cannot reach it ([fbdeec8](https://github.com/WayfarerLabs/agentworks/commit/fbdeec892f40a174e989c74e99768e7c5d2d72ad))
* **secrets:** validate interaction at the published service boundary ([9fab9e3](https://github.com/WayfarerLabs/agentworks/commit/9fab9e37016dc02fa8363c7eff42f43f2da80374))


### Documentation

* **capabilities:** drop a reserved field and correct two claims ([b1f366f](https://github.com/WayfarerLabs/agentworks/commit/b1f366f1ce91d192d24bd70b2817022ee7be581a))
* clarify workstation and workload placement ([972c391](https://github.com/WayfarerLabs/agentworks/commit/972c39157c0967764d949793dfbf7a7bcedd7990))
* clarify workstation and workload placement ([aba556d](https://github.com/WayfarerLabs/agentworks/commit/aba556d18640b224196661bc996298223cbdce03))
* **cli:** correct admin template usage ownership ([f3d62dc](https://github.com/WayfarerLabs/agentworks/commit/f3d62dc765eaa8bedf588066b475398d81786e45))
* **cli:** correct declaration trust boundary ([c418ee6](https://github.com/WayfarerLabs/agentworks/commit/c418ee6b0993ce4cf0bd66801511931f0f3709e3))
* **cli:** correct resource surface ownership ([4ed1ad4](https://github.com/WayfarerLabs/agentworks/commit/4ed1ad4d829ef8370496c966fb6888e8c79b2e58))
* **codex:** clarify config precedence ([0dd676a](https://github.com/WayfarerLabs/agentworks/commit/0dd676ad5155e69822e2f9b41eabf7d81d4aea4f))
* **codex:** consolidate extra args contract ([d78edca](https://github.com/WayfarerLabs/agentworks/commit/d78edca78a3e16de290a43cbbe39cc1222017a1e))
* **codex:** consolidate extra args contract ([afa6135](https://github.com/WayfarerLabs/agentworks/commit/afa613523108370727054d41db8fcaee958e6d72))
* **guide:** align concept voice and authoring ([c5e9ab2](https://github.com/WayfarerLabs/agentworks/commit/c5e9ab2bb753e6d4095d0eca7880a8bebe003881))
* **guide:** align review boundaries ([f30566a](https://github.com/WayfarerLabs/agentworks/commit/f30566a915fc99637aa41828a872b97c01988a48))
* **guide:** correct removed-topic signposts ([fa06c87](https://github.com/WayfarerLabs/agentworks/commit/fa06c8749e70bea4d8bd5d5b810771f41c71236d))
* **guide:** describe markdown shell ownership ([908ee68](https://github.com/WayfarerLabs/agentworks/commit/908ee6816b6bd4bb504a2e2e76c592bf7222fe2c))
* **guide:** distinguish guidance from authority ([7c7453d](https://github.com/WayfarerLabs/agentworks/commit/7c7453d999e43b9d78b2c5769b6fe60c0fdd50e0))
* **guide:** record index delivery ([20f6930](https://github.com/WayfarerLabs/agentworks/commit/20f69307d5e33091c32d91a056fecb3f119a03f3))
* **guide:** sharpen assistant and troubleshooting topics ([a98c1ac](https://github.com/WayfarerLabs/agentworks/commit/a98c1ac1f0c7e30150d7f7f3ccac42828a52ed06))
* **guide:** sharpen core concept teaching ([52a17d8](https://github.com/WayfarerLabs/agentworks/commit/52a17d866bd29be2fe41908b66aa6f00507d7e1a))
* **guide:** teach focused resource inspection ([763b0e0](https://github.com/WayfarerLabs/agentworks/commit/763b0e0e352392c63ca6dd642137115f52639a75))
* **guide:** teach focused resource inspection ([10dca6e](https://github.com/WayfarerLabs/agentworks/commit/10dca6e2d335fb74e9f80a5027a5847112e1e5a2))
* **plugins:** clarify disabled plugin publication ([cdff477](https://github.com/WayfarerLabs/agentworks/commit/cdff4773283c61d413ea88ba43e050cd65db28cf))
* **plugins:** correct installer manifest ownership ([811baf3](https://github.com/WayfarerLabs/agentworks/commit/811baf35d875eea0e1e2b02a7cad6ec79ba215bf))
* **rules:** finish the two loose ends the rule merge left ([51df926](https://github.com/WayfarerLabs/agentworks/commit/51df926bd0cfeb0df823b1ade8872bf3cd4a586b))
* **rules:** fix the review findings on the merged rule and its README ([0f4e2bf](https://github.com/WayfarerLabs/agentworks/commit/0f4e2bfc4c6c159adf7fe233b417506167831051))
* **rules:** merge the five collateral-sync rules into one ([6b86d59](https://github.com/WayfarerLabs/agentworks/commit/6b86d59cce756bdf48b55c04380699188bc1b3af))
* **rules:** wave 2 rule subtraction; seventeen rules become ten ([c528df5](https://github.com/WayfarerLabs/agentworks/commit/c528df51798fbb3cfccf1a7548262f89f35e97e5))
* **secrets:** name the boundary the surviving registration checks guard ([3e600b2](https://github.com/WayfarerLabs/agentworks/commit/3e600b290755d7f8dc9ab003b42f333e82052eee))
* **secrets:** one reason per site, and the em dashes go with it ([457f550](https://github.com/WayfarerLabs/agentworks/commit/457f5506d49445c42969eca7729a8f6f07907e13))

## [0.13.0](https://github.com/WayfarerLabs/agentworks/compare/v0.12.0...v0.13.0) (2026-08-04)


### ⚠ BREAKING CHANGES

* **orchestration:** `vm_template_node(tmpl, registry)` becomes `vm_template_node(tmpl)`, and `VMTemplateNode.__init__` drops its `registry` parameter.
* **orchestration:** the `Node` protocol gains `config_secret_refs()`, and `preflight_all` takes a required keyword-only `registry`. Out-of-tree node implementations must add the method (`return ()` unless the node holds config-secret references).
* **vm-platform:** `VMPlatform.native_transport`, `transient_route`, and `post_tailscale_ready` take a required `ctx: RunContext` parameter, and `agentworks.transports.native_transport` takes a required keyword-only `ctx`. Out-of-tree platforms must add the parameter. `gated_vm_boundary` yields a 3-tuple.
* **plugins:** the system-plugin opt-in config key is `[plugins].system`, not `[plugins].enabled`. (This supersedes the unreleased `[plugins].enabled` from earlier in this same branch; there is no released version with the old key.)
* **plugins:** Azure, Proxmox, 1Password, and Claude Code are now opt-in system plugins, disabled by default. Existing configs that use the azure-vm platform, the azdo (Azure DevOps) git-credential provider, the proxmox platform, the onepassword secret backend, the claude-code harness, or the az-cli / claude install-commands must add the matching plugin to [plugins] enabled to restore them, for example [plugins]\nenabled = ["azure", "proxmox", "onepassword", "claude"]. A resource referencing a not-enabled plugin's contribution is not-ready (or refused at use) with an "enable plugin <name>" hint, never a silent failure. The default local path (lima/wsl2 platforms, the shell harness, env-var/prompt secret backends, the github git-credential provider) is unaffected and needs no [plugins] entry.
* **env:** `agw env show --reveal-secrets` is removed; use `--resolve`.
* **registry:** two operator-facing deltas land. A vm-site naming an unknown platform (a typo, or an uninstalled plugin) is now a hard `build_registry` error instead of a silent self-disable (R9.2). An installed-but-host-unsupported platform (e.g. `wsl2` on Linux/macOS) now publishes a present, not-ready `vm-platform` row visible in `agw resource list`, where `publish_to` previously skipped it entirely (R9.5).

### Features

* **aws:** add the EC2 vm-platform with the deny-baseline exposure model ([69601eb](https://github.com/WayfarerLabs/agentworks/commit/69601eb262fec8c41b5c7c6e9b2301b82b36c25c))
* **aws:** drop the ami override; SSM Debian bookworm is the only image ([728dca7](https://github.com/WayfarerLabs/agentworks/commit/728dca76d784a0d34037e5874e8eb267476a6ac4))
* **aws:** EC2 vm-platform with the deny-baseline exposure model ([e53f824](https://github.com/WayfarerLabs/agentworks/commit/e53f82422690e6b3d62c4f2492d05e79b8272dcb))
* **azure:** invert to deny-by-default with ephemeral scoped SSH allows ([394140c](https://github.com/WayfarerLabs/agentworks/commit/394140cc69a4063fa1c4566e3339ab84cdd27661))
* **azure:** optional service-principal credentials via the secret system ([0cb4c4c](https://github.com/WayfarerLabs/agentworks/commit/0cb4c4c1064aa7247f74b9b56c4d6488283931e0))
* **azure:** optional service-principal credentials via the secret system ([3723f4e](https://github.com/WayfarerLabs/agentworks/commit/3723f4efef59ec72030f2acc1ed9e301226a3bec))
* **azure:** per-operation SSH allow rules and interrupt-safe securing ([65220fe](https://github.com/WayfarerLabs/agentworks/commit/65220fe6df27d2e2c57ce522014e3dbf7d71e047))
* **azure:** permanent public IP with deny-by-default NSG and ephemeral scoped SSH allows ([74d5dbf](https://github.com/WayfarerLabs/agentworks/commit/74d5dbf10f71ad335d48c412a1e4028dbabe649e))
* **codex:** add codex session harness plugin ([a3965d7](https://github.com/WayfarerLabs/agentworks/commit/a3965d7d8c9d86481f1c633abe556bb88530caed))
* **codex:** approvals_reviewer knob for the auto-mode story ([089f137](https://github.com/WayfarerLabs/agentworks/commit/089f137970281889374bfcf8252dac3c7899120b))
* **codex:** approvals_reviewer knob for the auto-mode story ([ec97a00](https://github.com/WayfarerLabs/agentworks/commit/ec97a002e434252bc8e9e4df76b3557cfb56b271))
* **codex:** codex session harness plugin, per-harness state namespacing, harness dev guide ([361459e](https://github.com/WayfarerLabs/agentworks/commit/361459e29e15c70a6baa04e5fb3582cdf96429dd))
* **codex:** network, writable_dirs, and web_search knobs; strict config by default ([1e74ed9](https://github.com/WayfarerLabs/agentworks/commit/1e74ed9733edc464ae842d5258682f9e53add08a))
* **codex:** network, writable_dirs, web_search knobs; strict config by default ([64befd0](https://github.com/WayfarerLabs/agentworks/commit/64befd0cca91e6aebb9cfa7f367038795aaf60ce))
* **codex:** notify-bound session resume with picker fallback ([fb801c5](https://github.com/WayfarerLabs/agentworks/commit/fb801c5e3ea0566f7ed3e19fd7f71f2a52bb074a))
* **config:** deprecate TOML-declared resources, strip them from the sample config ([e4cb8e7](https://github.com/WayfarerLabs/agentworks/commit/e4cb8e7d93d1eca2360121029f03ab6fcd4f11be))
* **config:** deprecate TOML-declared resources, strip them from the sample config ([9cbf07d](https://github.com/WayfarerLabs/agentworks/commit/9cbf07d2ed2710908f369358cd3f5ed800038657))
* **console:** offer to delete a console emptied by remove-sessions ([#265](https://github.com/WayfarerLabs/agentworks/issues/265)) ([33f3e81](https://github.com/WayfarerLabs/agentworks/commit/33f3e819a0ae8034ba1f4b760ccdc9b96f2584f1))
* **env:** remove the --reveal-secrets alias; --resolve is the only flag ([1e227da](https://github.com/WayfarerLabs/agentworks/commit/1e227da40d8751ab8b30b444db109bf9e5c40041))
* **env:** rename `env show --reveal-secrets` to `--resolve` (Phase 5, R9.8) ([6cd15e7](https://github.com/WayfarerLabs/agentworks/commit/6cd15e7838ae54d50171da59346b170c951b3315))
* **manifests:** accept the tagged capability config shape, deprecate the sibling pair ([7d14bf0](https://github.com/WayfarerLabs/agentworks/commit/7d14bf06a26579edb2ce57f3ea321d1651d62246))
* **manifests:** accept the tagged capability config shape, deprecate the sibling pair ([4f320d8](https://github.com/WayfarerLabs/agentworks/commit/4f320d815e9a54c8b5534802a7ba19de030338f3))
* **plugins:** add the system-plugin origin variant (Phase 1) ([499c57b](https://github.com/WayfarerLabs/agentworks/commit/499c57bbe4a816d159bc381d5d2595b4e97d7270))
* **plugins:** manifest present-but-disabled parity (Phase 7, R9) ([db1af7e](https://github.com/WayfarerLabs/agentworks/commit/db1af7e512ede8bcfddfbdff8283b02dc0c5d078))
* **plugins:** migrate 1Password (onepassword) to a system plugin (Phase 8) ([b8ebaf8](https://github.com/WayfarerLabs/agentworks/commit/b8ebaf8439ba9e6d5170d637879871c08d7de7b6))
* **plugins:** migrate Azure (azure-vm + azdo + az-cli) to a system plugin (Phase 11) ([0e93840](https://github.com/WayfarerLabs/agentworks/commit/0e93840105bffc0c47adf776a7fa06977f27d7d0))
* **plugins:** migrate Claude (claude-code harness + claude install-command) (Phase 9) ([5ba9615](https://github.com/WayfarerLabs/agentworks/commit/5ba9615528125a48f4da31373ef125c08c0aedb9))
* **plugins:** migrate Proxmox (proxmox vm-platform) to a system plugin (Phase 10) ([dc1bea3](https://github.com/WayfarerLabs/agentworks/commit/dc1bea342c76989e806ed532bffdff90a4b0690c))
* **plugins:** publish_plugins + build_registry wiring (Phase 5) ([098fe53](https://github.com/WayfarerLabs/agentworks/commit/098fe53c403590a17dcdfa298972fa951e52cf48))
* **plugins:** ship example agent-templates so the example sessions start out of the box ([454c42b](https://github.com/WayfarerLabs/agentworks/commit/454c42b5aa7a4567b9d796a84ac4171ffcc3eeaf))
* **plugins:** ship example session-templates with the claude and codex plugins ([8fb66cf](https://github.com/WayfarerLabs/agentworks/commit/8fb66cf935707a768e60aed558265ed39737bd7f))
* **plugins:** ship example session-templates with the claude and codex plugins ([4e470c1](https://github.com/WayfarerLabs/agentworks/commit/4e470c1f533767d9a058bd22c293db0199338f43))
* **plugins:** surfaces + docs, the final phase (Phase 6) ([3940093](https://github.com/WayfarerLabs/agentworks/commit/394009309c4d74f57a0ccbd1ad558b4e00ceaa27))
* **plugins:** the [plugins] config section (Phase 3) ([00388c7](https://github.com/WayfarerLabs/agentworks/commit/00388c7b2f67263ca1b4ad9358efad92f26b8309))
* **plugins:** the enablement producer + R14 four-kind gating (Phase 4) ([0efa2aa](https://github.com/WayfarerLabs/agentworks/commit/0efa2aa73383837c9efbe28fed8b1b6a81a962a4))
* **plugins:** the plugin framework, provable in isolation (Phase 2) ([ac7ce67](https://github.com/WayfarerLabs/agentworks/commit/ac7ce675edd9316985f208657eada5c1ee3e3f4e))
* **registry:** compute readiness as a dependency-ordered fold on the graph ([802a194](https://github.com/WayfarerLabs/agentworks/commit/802a194fb99a70316eafd3d72c5719f481d6762f))
* rename harness capability to harness integration ([e064c93](https://github.com/WayfarerLabs/agentworks/commit/e064c93a2f5e8782619cc1d7995c406bbd25707b))
* rename harness integration resource contract ([457d3d0](https://github.com/WayfarerLabs/agentworks/commit/457d3d0b9cb8a0ae0d856f0513f308455d8ad8a1))
* rename persisted harness integration state ([5ff3230](https://github.com/WayfarerLabs/agentworks/commit/5ff32306cfcf795035775b4aa7b2fb4b616242ab))
* **session:** offer cleanup of any now-empty workspace/agent on delete ([#266](https://github.com/WayfarerLabs/agentworks/issues/266)) ([1d3d6e0](https://github.com/WayfarerLabs/agentworks/commit/1d3d6e06689add35c5d6e806b7281454c15d5553))
* **sessions:** add resume command compatibility ([066010d](https://github.com/WayfarerLabs/agentworks/commit/066010dd6b0778dec96046815cf5f6547e91b830))
* **sessions:** capture a dead workload's output into the create error ([0da4e40](https://github.com/WayfarerLabs/agentworks/commit/0da4e40e5245678cfd6514de9f5f6501b86e48ed))
* **sessions:** capture a dead workload's output into the create error ([ab958a5](https://github.com/WayfarerLabs/agentworks/commit/ab958a50295a2ed8f3d16a0e37d6b09bbd04ae55))
* **sessions:** predict harness_config secrets in the preflight sweep ([67a2a72](https://github.com/WayfarerLabs/agentworks/commit/67a2a72053a5cfa68a3a497e35a4f6d36bd6db3b))
* **sessions:** predict harness_config secrets in the preflight sweep ([b3acddd](https://github.com/WayfarerLabs/agentworks/commit/b3acdddf0d553b3b9dd2014933280e7a52c6d067))
* **sessions:** rename restart to resume ([60fda89](https://github.com/WayfarerLabs/agentworks/commit/60fda8940b205ede3130ee68417603f47b4167b4))
* **transports:** report a dropped interactive connection ([5b0d7d3](https://github.com/WayfarerLabs/agentworks/commit/5b0d7d32028cdfa1e14c672ef2ab2a655dd3a47a))
* tweak codex sample manifests ([c2aaf3c](https://github.com/WayfarerLabs/agentworks/commit/c2aaf3c0365a55d207977d11d01c3760d132f096))
* tweak codex sample manifests ([187171a](https://github.com/WayfarerLabs/agentworks/commit/187171ae0722db26e9f2e02b4068e15798348197))


### Bug Fixes

* **agents:** reconcile workspace grants on agent reinit ([#280](https://github.com/WayfarerLabs/agentworks/issues/280)) ([282fa68](https://github.com/WayfarerLabs/agentworks/commit/282fa683703222d71a41dc8192be70e5f15767b4))
* **azure:** build ARM request bodies from typed SDK models, not raw dicts ([5cf6387](https://github.com/WayfarerLabs/agentworks/commit/5cf63879377d48dd9fc2cc0a789c5cab6d0fbf6c)), closes [#322](https://github.com/WayfarerLabs/agentworks/issues/322)
* **azure:** clamp the OS disk up to the image's minimum size ([fc0d10d](https://github.com/WayfarerLabs/agentworks/commit/fc0d10daeb79b96f1556f353a8555d11968d192a))
* **azure:** close the poke leak window and apply review polish ([17f5c92](https://github.com/WayfarerLabs/agentworks/commit/17f5c92c85195db3fe131490f5ee33c4d935b2ef))
* **azure:** delete the OS disk declaratively with the VM ([7a0bae5](https://github.com/WayfarerLabs/agentworks/commit/7a0bae5c1625da23b7f2f540be2eeb350db28d4a))
* **azure:** delete the OS disk declaratively with the VM ([3401125](https://github.com/WayfarerLabs/agentworks/commit/34011255a4351bce292175c11b2b90fbc7e4f7ad))
* **azure:** fail closed in the _vm_exists collision probe ([#364](https://github.com/WayfarerLabs/agentworks/issues/364)) ([406d8b6](https://github.com/WayfarerLabs/agentworks/commit/406d8b6292a471f7b7c1125f9c43904d562debd3))
* **azure:** fail closed in the _vm_exists collision probe ([#364](https://github.com/WayfarerLabs/agentworks/issues/364)) ([791d603](https://github.com/WayfarerLabs/agentworks/commit/791d603c7ead4696442c4a7b6f5053c78d3d1ccf))
* **azure:** harden the delete-verify classifier and quiet disk 404s ([4dea4e8](https://github.com/WayfarerLabs/agentworks/commit/4dea4e886af37ab7b2e8d45e6fe820624c3b2fd7))
* **azure:** keep the public IP and gate exposure with an NSG deny-all rule ([eb99a3f](https://github.com/WayfarerLabs/agentworks/commit/eb99a3f9950d4beb89d8db1e9d3f453801069144))
* **azure:** quiet azure-identity's credential-failure logging ([8bf3b94](https://github.com/WayfarerLabs/agentworks/commit/8bf3b94ab6e328677a36770770d9cfa273ba71d5)), closes [#309](https://github.com/WayfarerLabs/agentworks/issues/309)
* **azure:** quiet azure-identity's own credential-failure logging ([#309](https://github.com/WayfarerLabs/agentworks/issues/309)) ([159cee6](https://github.com/WayfarerLabs/agentworks/commit/159cee622808dea30d2487a8292e1acd0f490f37))
* **azure:** roll back partial resources when create is interrupted ([e87dc6b](https://github.com/WayfarerLabs/agentworks/commit/e87dc6b32b96607700d68d973099c848ed449d7c))
* **azure:** roll back partial resources when create is interrupted ([0129cfa](https://github.com/WayfarerLabs/agentworks/commit/0129cfa356e0d612946d0b477887bca7a8ee0df5))
* **azure:** roll back when a raw error escapes the bootstrap wait ([44d7057](https://github.com/WayfarerLabs/agentworks/commit/44d7057d65895a90513aa68cb9471aac943bb04c))
* **azure:** roll back when a raw error escapes the bootstrap wait ([a219491](https://github.com/WayfarerLabs/agentworks/commit/a219491a8a6b763c3bc592fa646d0f86a42e47c9))
* **azure:** type the service-principal constructor's validation errors ([8177bec](https://github.com/WayfarerLabs/agentworks/commit/8177becc5a55c7bd332d1cf2275d17117ccc7f44))
* **azure:** typed ARM models + clamp OS disk to image floor ([#322](https://github.com/WayfarerLabs/agentworks/issues/322)) ([6f039a1](https://github.com/WayfarerLabs/agentworks/commit/6f039a15c9e401f5442387374beb4e23324c1609))
* **azure:** verify the VM is gone before the delete claims success ([e665c07](https://github.com/WayfarerLabs/agentworks/commit/e665c07c888bd05083d9eacd6210bbcad78be8ca))
* **azure:** verify the VM is gone before the delete claims success ([5b77bb2](https://github.com/WayfarerLabs/agentworks/commit/5b77bb24e6bd5bdbd7c91b5214824e77990f2745))
* bind vm cap to the azure vnet sink and give sessions a socket-derived cap ([254c5c3](https://github.com/WayfarerLabs/agentworks/commit/254c5c3342f7bbda35ebbd269b2cf44ac8b8897c))
* **bootstrap:** make the operator-key install idempotent under per-boot re-exec ([#255](https://github.com/WayfarerLabs/agentworks/issues/255)) ([dd23035](https://github.com/WayfarerLabs/agentworks/commit/dd23035faa3a363d3a6ce0b06678d94ec4b6987d))
* **cli:** break the AGW_DEBUG feedback loop in the debug pre-callback ([012198b](https://github.com/WayfarerLabs/agentworks/commit/012198bb7432ff4f78680a92efdc46b7650f7632))
* **cli:** catch typer's vendored Abort at interactive prompts ([80a949c](https://github.com/WayfarerLabs/agentworks/commit/80a949c1b0e6a910ed2512346ad9de1f23da566d)), closes [#300](https://github.com/WayfarerLabs/agentworks/issues/300)
* **cli:** convert Ctrl-C at typer prompts to UserAbort (vendored-Abort mismatch) ([#300](https://github.com/WayfarerLabs/agentworks/issues/300)) ([a20e918](https://github.com/WayfarerLabs/agentworks/commit/a20e918b8ecc1254926e1de1533b141cacdc525b))
* **cli:** correct the escaped-Exit comment mechanism and pin Exit(0) ([4f8d894](https://github.com/WayfarerLabs/agentworks/commit/4f8d894051a8f5eb535e761c507df20548ba849f))
* **cli:** hard-error on unknown names in list/batch name filters ([43bec10](https://github.com/WayfarerLabs/agentworks/commit/43bec102f6e9167a78d2476652ebcc421dceeeed))
* **cli:** hard-error on unknown names in list/batch name filters ([36f6782](https://github.com/WayfarerLabs/agentworks/commit/36f67829f7b1fbe514a64e84b185f340f657d08c))
* **cli:** migrate deprecated YAML resume command ([855fb06](https://github.com/WayfarerLabs/agentworks/commit/855fb06b36eb0dd229519c9508892bd968ea8523))
* **cli:** render Click usage errors cleanly instead of a raw traceback ([#283](https://github.com/WayfarerLabs/agentworks/issues/283)) ([6352019](https://github.com/WayfarerLabs/agentworks/commit/6352019a4b23f07db22cc368ac29a3b0b8f0a94f))
* **cli:** render Click usage errors cleanly instead of a traceback ([fc0bae5](https://github.com/WayfarerLabs/agentworks/commit/fc0bae5d29c356bbebcd77be7e09b11b80e5dcac)), closes [#283](https://github.com/WayfarerLabs/agentworks/issues/283)
* **cli:** widen the top-level Exit/Abort catch to typer's vendored classes ([cee4ade](https://github.com/WayfarerLabs/agentworks/commit/cee4adea83458f59cb5f804509bc89de7ec04000))
* **cli:** widen the top-level Exit/Abort catch to typer's vendored classes ([ccd5351](https://github.com/WayfarerLabs/agentworks/commit/ccd53519590c587362aa9923fd20373bff12a7bb))
* **codex:** encode approvals_reviewer as a TOML basic string ([33c3af4](https://github.com/WayfarerLabs/agentworks/commit/33c3af4a3db64f17d46075e8b5a849ab11967784))
* **codex:** match the TUI client positively in the notify recorder ([2a11e8d](https://github.com/WayfarerLabs/agentworks/commit/2a11e8d2dab8ce310673241792efbd48b4b5e4d4))
* **codex:** notify-bound session resume, and lock the codex effort ([7173425](https://github.com/WayfarerLabs/agentworks/commit/7173425a47bb34486fc6d95bfd75e5413fe1ded5))
* **codex:** reconcile with [#351](https://github.com/WayfarerLabs/agentworks/issues/351) and address PR 360 review feedback ([d1eb3dd](https://github.com/WayfarerLabs/agentworks/commit/d1eb3dd1e1b09836971b9f85a083f3e8f797bca4))
* **codex:** run the installer non-interactively ([8b9de22](https://github.com/WayfarerLabs/agentworks/commit/8b9de22e998505843dcbad58007d01206a016c77))
* **config:** make the sample config settings-only ([224927e](https://github.com/WayfarerLabs/agentworks/commit/224927edb3a3eb5d43ea4d025eb945f433795aa6))
* **config:** make the sample config settings-only ([2d0bbc5](https://github.com/WayfarerLabs/agentworks/commit/2d0bbc57277c9ab63e04e79e2425d4826ea286f6))
* **config:** reject flat resume command manifests ([f93eff9](https://github.com/WayfarerLabs/agentworks/commit/f93eff9bd293b98464eb2c6b2021e44aada1466b))
* **config:** warn on a non-conforming git-credential name whose default secret would be invalid ([#308](https://github.com/WayfarerLabs/agentworks/issues/308)) ([e6c0239](https://github.com/WayfarerLabs/agentworks/commit/e6c023994183e9f8a3d67c5894036198b8d31f3b))
* **config:** warn on non-conforming operator secret names at load ([#279](https://github.com/WayfarerLabs/agentworks/issues/279)) ([b59bccb](https://github.com/WayfarerLabs/agentworks/commit/b59bccb4f8563ab401ed354ecce54c90906a8fbb))
* **console:** align remove-sessions --yes help with the sibling convention ([00625bb](https://github.com/WayfarerLabs/agentworks/commit/00625bbfaa5c16b0ff6dfc9d20b694d87b111727))
* **db:** keep migration-19 recovery hint on the pre-0.13.0 'session restart' spelling ([9a62bd1](https://github.com/WayfarerLabs/agentworks/commit/9a62bd14a2794153d34eff89935cbeb9466d7007))
* derive resource-name caps from real downstream limits ([60a5727](https://github.com/WayfarerLabs/agentworks/commit/60a57279aaf667fc0a67f68dee0d8f536f05b1f3))
* derive resource-name caps from real downstream limits ([ef60f19](https://github.com/WayfarerLabs/agentworks/commit/ef60f19da9a7940eb67d2e5730acc815d7183754))
* **docs:** close out the PR [#315](https://github.com/WayfarerLabs/agentworks/issues/315) validation review leftovers ([e0233b8](https://github.com/WayfarerLabs/agentworks/commit/e0233b82fda373e7b831e3fa13489a71522b23d8))
* **docs:** close out the PR [#315](https://github.com/WayfarerLabs/agentworks/issues/315) validation review leftovers ([8281da3](https://github.com/WayfarerLabs/agentworks/commit/8281da33725e8eb6d954027df6ca933139bcb458))
* **docs:** drop double dash in comment ([fb48e50](https://github.com/WayfarerLabs/agentworks/commit/fb48e50b6147d8ebcc32fd99d4a884edc63f8bbb))
* **doctor:** catch load-time ValidationError so the full report renders ([c55037c](https://github.com/WayfarerLabs/agentworks/commit/c55037c0350f8ce6b43b1c913456d0456a0544a6)), closes [#310](https://github.com/WayfarerLabs/agentworks/issues/310)
* **doctor:** move the System plugins group up, ahead of the VM stack ([d528402](https://github.com/WayfarerLabs/agentworks/commit/d528402d47f57e4f4d5223e6edeb288895302ded))
* **doctor:** render the full report on a config ValidationError ([#310](https://github.com/WayfarerLabs/agentworks/issues/310)) ([bfde86d](https://github.com/WayfarerLabs/agentworks/commit/bfde86d40fa2fc0b81819328207469e29c71f21a))
* harden resource migration recovery ([7d92c7b](https://github.com/WayfarerLabs/agentworks/commit/7d92c7b20f324d1bcf8d9f9dd8e366dee3487471))
* **harness:** namespace per-harness session state ([1fe4048](https://github.com/WayfarerLabs/agentworks/commit/1fe404817e9557152f5b4b69d7665d6aba47e1e5))
* **harness:** never launder invalid list entries through merge_config ([db12755](https://github.com/WayfarerLabs/agentworks/commit/db12755afa7963320f3dce5d0adf6ca5ef8849aa))
* **lima,wsl2:** address CodeQL and Copilot review findings ([6952f16](https://github.com/WayfarerLabs/agentworks/commit/6952f16555de7a26b24bf8d8a545bdb168536d3c))
* **lima,wsl2:** roll back partial instances when create fails or is interrupted ([db5aa7c](https://github.com/WayfarerLabs/agentworks/commit/db5aa7c392289dbade94e876bcc02ef8ae5a128f))
* **lima,wsl2:** roll back partial instances when create fails or is interrupted ([5e9a057](https://github.com/WayfarerLabs/agentworks/commit/5e9a0572c224a60a64c18e4c933f1abbe1578181))
* make bootstrap operator-key install idempotent ([5b0b9f7](https://github.com/WayfarerLabs/agentworks/commit/5b0b9f70ede6a28f80df4cdb5cb37978b239cf0d)), closes [#255](https://github.com/WayfarerLabs/agentworks/issues/255)
* **orchestration:** make the unresolvable-secret hint backend-agnostic ([69d7813](https://github.com/WayfarerLabs/agentworks/commit/69d781368c1d38d78cca8ae33291c227c84c29f4))
* **plugins:** address the PR review of the migration (doctor, list, guards, docs) ([679fea0](https://github.com/WayfarerLabs/agentworks/commit/679fea0c7b13d939024075bd1a73ca204b97b761))
* **plugins:** correct codex example approval_policy and posture wording ([340620d](https://github.com/WayfarerLabs/agentworks/commit/340620d914d74976bb33382cca187ae0efb52619))
* preserve CRLF during resource migration ([7d4bbb6](https://github.com/WayfarerLabs/agentworks/commit/7d4bbb6414d1fc6be3036e0cc4a133dff70a6ec1))
* preserve CRLF during resource migration ([73b2f89](https://github.com/WayfarerLabs/agentworks/commit/73b2f89ce6ebc51ee01a584ab3e5b5392f5001a7))
* **proxmox:** add the orphan backstop and escalation coverage ([3b180b5](https://github.com/WayfarerLabs/agentworks/commit/3b180b5dfbc1d675cf597275be479f0224c8974e))
* **proxmox:** pass force_tty on the provisioning transport ([93b0220](https://github.com/WayfarerLabs/agentworks/commit/93b0220dc8c2e4c76869bfa8723d1e9bf9c9ffc9))
* **proxmox:** pass force_tty on the provisioning transport ([1d04ff3](https://github.com/WayfarerLabs/agentworks/commit/1d04ff332dd8fbf76ca718fdb47e1fbf1f682ae6))
* **proxmox:** roll back the cloned VM when create fails or is interrupted ([b01b986](https://github.com/WayfarerLabs/agentworks/commit/b01b9863e6d4c4a4c8085e3e1c97fe7da0ca7e5c))
* **proxmox:** roll back the cloned VM when create fails or is interrupted ([a4090d3](https://github.com/WayfarerLabs/agentworks/commit/a4090d38600dfee7042d80b32cb64ea1491d1254))
* reconcile agent workspace grants on reinit ([34f4ca4](https://github.com/WayfarerLabs/agentworks/commit/34f4ca4fff4dafad2d7af22080929688f207f685)), closes [#280](https://github.com/WayfarerLabs/agentworks/issues/280)
* remove per-agent tmux socket dir on agent delete ([d766abc](https://github.com/WayfarerLabs/agentworks/commit/d766abc82bffff50e56012c4d1766e3f1259dbf9)), closes [#281](https://github.com/WayfarerLabs/agentworks/issues/281)
* remove the per-agent tmux socket dir on agent delete ([#281](https://github.com/WayfarerLabs/agentworks/issues/281)) ([82d9aee](https://github.com/WayfarerLabs/agentworks/commit/82d9aeec64a4b83e704295c10ed0e377a97a2617))
* **resources:** add file:line locator to the reserved-name collision error ([#277](https://github.com/WayfarerLabs/agentworks/issues/277)) ([51ac79e](https://github.com/WayfarerLabs/agentworks/commit/51ac79e76f7ed8f8d31744698978f3258c4f3ecb))
* **resources:** add the file:line locator to the reserved-name error ([7478319](https://github.com/WayfarerLabs/agentworks/commit/7478319d42af0152c9a46c2348dad50b89e69b9d))
* run the socket-dir removal before userdel on agent delete ([dc1dce8](https://github.com/WayfarerLabs/agentworks/commit/dc1dce8eb50b82093abc5a6a73453d84558204bd))
* **samples:** separate the claude-via-shell example and prettier-format the codex knob line ([330ac90](https://github.com/WayfarerLabs/agentworks/commit/330ac90177d61a75ae99cfa9f177551209cf75b0))
* **sdd:** capstone-review minors: stale method name, env-isolated test, lockfile path ([e40f185](https://github.com/WayfarerLabs/agentworks/commit/e40f185a97c84aad3bb215cd33ffb3c21b83e587))
* **session:** gate the empty-resource offer on a real TTY ([28e0053](https://github.com/WayfarerLabs/agentworks/commit/28e00538c889116bdd4cbdb1cbce672972653c28))
* **session:** guard workspace cleanup's grant cascade under --yes ([64ca1ec](https://github.com/WayfarerLabs/agentworks/commit/64ca1ecfc239545816fafe0a9d446ed40542b8e1))
* **sessions:** close resume review gaps ([7c744b9](https://github.com/WayfarerLabs/agentworks/commit/7c744b9d2a7d9ff3947cd57ce28d4be5bebcfeb8))
* **sessions:** finish resume terminology sweep ([11b151c](https://github.com/WayfarerLabs/agentworks/commit/11b151c92039d30d408df1cd55920ef291e88dbb))
* **sessions:** pin the real auto-declaration path in the sweep test ([160e05f](https://github.com/WayfarerLabs/agentworks/commit/160e05f763e10fcc0c41ff8c403891a57ebebff2))
* tear down on-VM residue on a mid-create workspace failure ([f9f2f3f](https://github.com/WayfarerLabs/agentworks/commit/f9f2f3f2c31014f2b7db18d3d5473d6d1011bf17)), closes [#262](https://github.com/WayfarerLabs/agentworks/issues/262)
* tolerate copied-workspace template in vm exec/shell and env show ([f8d9c30](https://github.com/WayfarerLabs/agentworks/commit/f8d9c309d1dececfb38c75dc0b92c3522b58de4f)), closes [#285](https://github.com/WayfarerLabs/agentworks/issues/285)
* tolerate the copied-workspace template in exec/shell and env show ([#285](https://github.com/WayfarerLabs/agentworks/issues/285)) ([76b3a62](https://github.com/WayfarerLabs/agentworks/commit/76b3a627b00a392738501df66a5bb731267c6f4d))
* **transports:** correct sanitize ordering and cover the platform paths ([a7aa1a4](https://github.com/WayfarerLabs/agentworks/commit/a7aa1a4dcbc2d3490cbcadf03d4a49b346c2f11f))
* **transports:** restore local terminal state after a dropped attach ([897248e](https://github.com/WayfarerLabs/agentworks/commit/897248ead774da6ecd80a48ce5ac92ded69329d7))
* **transports:** restore the local terminal after a dropped interactive attach ([a3a702f](https://github.com/WayfarerLabs/agentworks/commit/a3a702f11ea53db9ae7d57ef956114e5a2836060))
* **transports:** triage Copilot review on the terminal guard ([af2bcfe](https://github.com/WayfarerLabs/agentworks/commit/af2bcfe6641d47fa7ed4bce7fb604994e8b63553))
* validate legacy harness selectors ([f25857b](https://github.com/WayfarerLabs/agentworks/commit/f25857b70201413eb96feeb9637607054c8b6c4e))
* **vms:** announce the bootstrap route open and fix logout ordering ([3d916b2](https://github.com/WayfarerLabs/agentworks/commit/3d916b20fa55431a6a5fd9b2e047f1493d731207))
* **vms:** announce the bootstrap route open and fix logout ordering ([ebb2e6f](https://github.com/WayfarerLabs/agentworks/commit/ebb2e6fdf947e434717d1a2e3d0be9969d3f3763))
* warn on non-conforming git-credential names at config load ([04f87b8](https://github.com/WayfarerLabs/agentworks/commit/04f87b858080b70eaaf0535445de879ae7a59b1e)), closes [#308](https://github.com/WayfarerLabs/agentworks/issues/308)
* warn on non-conforming operator secret names at config load ([4db22e1](https://github.com/WayfarerLabs/agentworks/commit/4db22e18380a42a1ed8b97e4ba53be161e1fdd3e)), closes [#279](https://github.com/WayfarerLabs/agentworks/issues/279)
* warn on non-conforming vm-site token_secret names ([a6a504a](https://github.com/WayfarerLabs/agentworks/commit/a6a504aad2b52d8d98ed7f45217922917e92d796))
* **workspaces:** always close the copy log via finally ([fbf3ed5](https://github.com/WayfarerLabs/agentworks/commit/fbf3ed5053ec340356ebc0b4eefedc6cd6cc9ca3))
* **workspaces:** materialize grant_all rows when copying a workspace ([f1dda44](https://github.com/WayfarerLabs/agentworks/commit/f1dda447c117ef0b789481765c519f61d71a0459))
* **workspaces:** materialize grant_all rows when copying a workspace ([9ec5e7a](https://github.com/WayfarerLabs/agentworks/commit/9ec5e7a85d15722a0b62e8506c4870d1ccfdd46b))
* **workspaces:** roll back the group and directory on a mid-create failure ([#262](https://github.com/WayfarerLabs/agentworks/issues/262)) ([090565b](https://github.com/WayfarerLabs/agentworks/commit/090565ba57f710ad694f8060255d54aa520abc19))
* **wsl2:** cover the rename window in the atomic rootfs download ([44aa6ae](https://github.com/WayfarerLabs/agentworks/commit/44aa6ae0e9c0e3f17af91449f3dd3bb454bc4cff))


### Documentation

* add a "what each capability must provide" contract, above the break ([95c0edc](https://github.com/WayfarerLabs/agentworks/commit/95c0edc073f8e18d1bbbca0ebd0e3a81ac1bee6f))
* address review of the docs update ([c7c2c83](https://github.com/WayfarerLabs/agentworks/commit/c7c2c83c0e30566e33191f8f4fdb6191949bd267))
* address reviewer findings on the minting door and harness scope ([a9760d7](https://github.com/WayfarerLabs/agentworks/commit/a9760d78b9af55bfddfe0a3e87c664807a4a1c12))
* adjust capability docs to the aws-ec2 platform rename ([9513f2c](https://github.com/WayfarerLabs/agentworks/commit/9513f2cd8b08a6b7d395bb574548f19aedbc9beb))
* align migration terminology ([90d2047](https://github.com/WayfarerLabs/agentworks/commit/90d2047e3201dd985e7b8cd7b185635a38a3856b))
* apply review corrections to the capability docs ([32541b4](https://github.com/WayfarerLabs/agentworks/commit/32541b4c0d7d3fb2516bf7ad431f8fb0035e5aba))
* **aws:** document the ec2 platform and its deny-baseline exposure model ([47cb0e8](https://github.com/WayfarerLabs/agentworks/commit/47cb0e8ab0cce240cd3049214392e9e91f89063c))
* **aws:** reword the root-device rationale to the post-ami-pin reality ([19b1499](https://github.com/WayfarerLabs/agentworks/commit/19b1499f9ef1329c1d620541fe5fe7f1ae335c20))
* **aws:** sync the _backend_name_in_use asymmetry note; pin the error chain ([4679b74](https://github.com/WayfarerLabs/agentworks/commit/4679b7483615d05664141c2af5712b511e611e4c))
* **azure:** note the second-Ctrl-C repeat in the failure arm comment ([1b61f6d](https://github.com/WayfarerLabs/agentworks/commit/1b61f6dac4dc2f634be17148df20db0f4ecdc9e5))
* capability documentation cleanup for the release ([c309712](https://github.com/WayfarerLabs/agentworks/commit/c309712ccdb397557c7be5ce5214c84c2a776232))
* clarify credential and secret contracts ([0470f41](https://github.com/WayfarerLabs/agentworks/commit/0470f419bb2563793ac0497288a47c7c71f44c57))
* clarify CRLF preservation comment ([3414130](https://github.com/WayfarerLabs/agentworks/commit/3414130a7b16d4473d5f6d16657fe9ed30ccffc2))
* clarify the AGW_DEBUG restore fixture is the propagation vector ([#309](https://github.com/WayfarerLabs/agentworks/issues/309) review) ([1a36792](https://github.com/WayfarerLabs/agentworks/commit/1a367924820442ccaac4347e2b8db4b44cab459f))
* clarify the resolve-test scope and the YAML token_secret warn ([#279](https://github.com/WayfarerLabs/agentworks/issues/279) review) ([9b8a274](https://github.com/WayfarerLabs/agentworks/commit/9b8a2746770019af560e7f88e0b15f86b312bea5))
* **cli:** describe deprecated YAML migration ([21c8d3c](https://github.com/WayfarerLabs/agentworks/commit/21c8d3cd93f0dc8ea3b99bad84dd1aff05b6ef5f))
* **cli:** note the filter hard-error on workspace list and agent list ([77de0ce](https://github.com/WayfarerLabs/agentworks/commit/77de0ce8e4a8a5f16f6e0086568a7436e4b26440))
* correct the grant_all reconcile rationale and test docstring ([#280](https://github.com/WayfarerLabs/agentworks/issues/280) review) ([0027170](https://github.com/WayfarerLabs/agentworks/commit/0027170b44e4e88473dc52fb40d4d30781e35ab2))
* correct the service-principal guidance and three stale comments ([2af23a0](https://github.com/WayfarerLabs/agentworks/commit/2af23a0aa49dac0ba6c56ad2edb803d11769fac2))
* **db:** correct harness_state comment for the namespaced shape ([882ecee](https://github.com/WayfarerLabs/agentworks/commit/882eceef80230d3c7084f32578a96c16f1681b47))
* document resource migration safeguards ([6c586db](https://github.com/WayfarerLabs/agentworks/commit/6c586db73e60e1c2fbc2acda0b53ebc421a05b4a))
* finish attributing prediction to the operation sweep ([d0d39d1](https://github.com/WayfarerLabs/agentworks/commit/d0d39d1ec617b004411cd14bcf4a150d2042c1b7))
* git-credential and secret-backend docs, minting door, and resource markers ([9fb68ff](https://github.com/WayfarerLabs/agentworks/commit/9fb68ffe785884a587719b7cc3ce123426aec86f))
* **harness:** add developer guide for the harness capability ([c05ee15](https://github.com/WayfarerLabs/agentworks/commit/c05ee152ee1777d01f98f13e699ae53d10cbefcb))
* **harness:** apply review fixes and mark built-in vs plugin harnesses ([11e11f4](https://github.com/WayfarerLabs/agentworks/commit/11e11f42e23cbd982f038556665b9e87f00095ac))
* make the capability docs operator-first and extract the orchestration guide ([32d9878](https://github.com/WayfarerLabs/agentworks/commit/32d9878420c63d6cfcb5fa03929924f86fa9bd7a))
* **manifests:** clarify deprecation aggregation ([f629723](https://github.com/WayfarerLabs/agentworks/commit/f629723c7424a60bc499dbd816bc95837c6fc5e5))
* massive round of updates ([07deb75](https://github.com/WayfarerLabs/agentworks/commit/07deb75502f8beaf8f45ed7cf80787dbcce256de))
* move the per-capability contracts into the specific READMEs ([b2088b3](https://github.com/WayfarerLabs/agentworks/commit/b2088b30fc43975a63ab87e0d84227e120d01ea6))
* move the resolvability-prediction story to the preflight sweep ([5e86a15](https://github.com/WayfarerLabs/agentworks/commit/5e86a150bb7033235fc8552edeae76b3967bffba))
* operator-first documentation pass for the release ([abe3a8a](https://github.com/WayfarerLabs/agentworks/commit/abe3a8af9c788732c598a224fe912b0e333fa332))
* **plugins:** close out the system-plugins migration (lock, capstone, upgrade note) ([eea1b92](https://github.com/WayfarerLabs/agentworks/commit/eea1b92389bc83a44f835ec5a77b9474cd674ce7))
* **readme:** add aws-ec2 to the vm-platform kind row ([19753b4](https://github.com/WayfarerLabs/agentworks/commit/19753b47701d3e6cf3d51f13b7d5edff68188917))
* **readme:** add aws-ec2 to the vm-platform kind row ([1f39d00](https://github.com/WayfarerLabs/agentworks/commit/1f39d004a5f71d8943a52f31cfe41db093cfdf8f))
* remove double-dash punctuation ([314d1bd](https://github.com/WayfarerLabs/agentworks/commit/314d1bd1400db0d24184a1a2f25d970530f0dfeb))
* **sdd:** close out the system-plugins SDD (lock, capstone, docs promotion) ([07abe23](https://github.com/WayfarerLabs/agentworks/commit/07abe235f1e30c8b427b056c54c2d81fd3c9d50d))
* **secrets:** readiness vocabulary + not-ready-skip model; Phase 5 checkboxes ([5080cba](https://github.com/WayfarerLabs/agentworks/commit/5080cba0dee073bd039ecac681804c6379bcc2a5))
* **session:** point the factory docstrings at the drift guard's real name ([75d5a01](https://github.com/WayfarerLabs/agentworks/commit/75d5a01c298b6cd03a208eb9df11964c8a71cdf6))
* **sessions:** document resume transition ([dd0ed6c](https://github.com/WayfarerLabs/agentworks/commit/dd0ed6ce02b6ab90e0c77e51e34ac4597551ee90))
* **session:** the guard counts the session's own agent; grant-all exclusion noted ([0ec4946](https://github.com/WayfarerLabs/agentworks/commit/0ec49464793d9f5758fb98eeee64783142fca574))
* title-case the capability and orchestration doc headings ([da80f49](https://github.com/WayfarerLabs/agentworks/commit/da80f493d6a9e90e44021685374f46b73838e220))
* **vm-platform:** fold the host-control taxonomy into main's guide ([1e3cd9d](https://github.com/WayfarerLabs/agentworks/commit/1e3cd9de1de5d95d03dd1cd7488eb2e345834e7f))
* **workspaces:** describe repair's tolerance accurately in the env helper ([3317f3a](https://github.com/WayfarerLabs/agentworks/commit/3317f3a17178fb97fd1d2968106dea2abcdd02a8))


### Code Refactoring

* **orchestration:** move the vm-template's key prediction to the sweep too ([0017a3d](https://github.com/WayfarerLabs/agentworks/commit/0017a3dd3942187cc4056db7eb25741dffb3b9f1))
* **orchestration:** predict secret resolvability in the sweep, not in nodes ([3f150e4](https://github.com/WayfarerLabs/agentworks/commit/3f150e40c750c0a940a26bd8c2f2395204bdddcb))
* **plugins:** scope the opt-in to [plugins].system (not .enabled) ([bb5bc81](https://github.com/WayfarerLabs/agentworks/commit/bb5bc8145a927929f3bed871adeae4cf29d83b7d))
* **vm-platform:** thread RunContext through the transport hooks ([bacacfe](https://github.com/WayfarerLabs/agentworks/commit/bacacfe14e836c2bf79e6c9dc97ca81069ed147d))

### Curated session resume notes

#### Features

* **sessions:** add `agw session resume` as the canonical lifecycle command. It continues the same
  logical Agentworks session and, when durable state permits, the same Claude Code or Codex
  conversation.
* **harness-integration:** add `resume_command` as the canonical shell integration field. `agw
  resource migrate` rewrites the old field to the canonical YAML form.

#### Deprecations

* **sessions:** `agw session restart` remains as a one-release alias for `agw session resume`. It
  warns once per invocation unless `--no-deprecations` is set, and is removed in 0.14.0.
* **harness-integration:** `restart_command` continues to load in 0.13.0 with a suppressible
  deprecation warning. Replace it with `resume_command`; configurations that mix both names fail.
  The old field is removed in 0.14.0.

#### Downgrade notes

Configurations using `resume_command` require 0.13.0 or later. Before downgrading to 0.12.0, restore
`restart_command`; no stored-session data migration or rollback is needed.

## [0.12.0](https://github.com/WayfarerLabs/agentworks/compare/v0.11.0...v0.12.0) (2026-07-27)


### ⚠ BREAKING CHANGES

* **capabilities:** drop the resolver constructor parameter
* **capabilities:** power ops read the context; op-client bridge dies
* **workspaces:** retire workspace shell / console by deletion

### Features

* add --update-template to agent reinit ([c6d04c0](https://github.com/WayfarerLabs/agentworks/commit/c6d04c045d9f561b63ce19e60da153d04b2c8aa9))
* add --update-template to agent reinit ([6475c7e](https://github.com/WayfarerLabs/agentworks/commit/6475c7ea5d0204b08627d3475012fd18009cfc6f))
* **agents:** lift agent-op callers to AGENT-level operation scope ([4ca52dc](https://github.com/WayfarerLabs/agentworks/commit/4ca52dc6e49de1dbcc0c3802abc42cc4eb1af99b))
* **agents:** orchestrate agent create and reinit ([b284b88](https://github.com/WayfarerLabs/agentworks/commit/b284b88a1f30f14a7baa518dc275b62ffa0ad4a2))
* **agents:** orchestrate agent shell / exec onto the node model ([907ce26](https://github.com/WayfarerLabs/agentworks/commit/907ce26c0dd02211c0c57214273da5eb890e1cde))
* **agents:** orchestrate delete / grant / revoke onto the node model ([9734a29](https://github.com/WayfarerLabs/agentworks/commit/9734a290567f032677ec45af70bc14b183ed7839))
* **azure:** fail vm create at runup when resource group absent ([2a91ea4](https://github.com/WayfarerLabs/agentworks/commit/2a91ea45127f67594f7316cc1015f0d68b9ceffb))
* **azure:** show selected SKU at provisioning; validate the resource group ([36e4b90](https://github.com/WayfarerLabs/agentworks/commit/36e4b90c5d2169fb019bb9da7d34eeb001c25f08))
* **azure:** show selected VM SKU spec in provisioning line ([529055e](https://github.com/WayfarerLabs/agentworks/commit/529055e2b91eff52cf129b2d57277dc48963560f))
* **capabilities:** drop the resolver constructor parameter ([270e5b8](https://github.com/WayfarerLabs/agentworks/commit/270e5b852ac7d892fdeab16ebb71b1ada6bebdca))
* **capabilities:** land WORKSPACE operation-scope level rules ([16beca9](https://github.com/WayfarerLabs/agentworks/commit/16beca910205953981bf8560d1fd9d4556ea803d))
* **capabilities:** operation scope and run-context accessor methods ([58f888b](https://github.com/WayfarerLabs/agentworks/commit/58f888b72e500aeca9f834aa7e9ebaf2218a50d7))
* **capabilities:** power ops read the context; op-client bridge dies ([faa3cdd](https://github.com/WayfarerLabs/agentworks/commit/faa3cdde215ff903f6704a953290ac24dc085dbc))
* **capabilities:** the SESSION operation-scope level rules ([cc591a6](https://github.com/WayfarerLabs/agentworks/commit/cc591a64e1e84cf58b4d8f5ca6c47c80d1b95b98))
* **catalog:** thread declared_at into manifest catalog entries ([056955e](https://github.com/WayfarerLabs/agentworks/commit/056955ec0647709eebf5800554498a654eea58fd))
* **cli:** colorize output by role, handler-side (Phase 5, [#145](https://github.com/WayfarerLabs/agentworks/issues/145)) ([753b988](https://github.com/WayfarerLabs/agentworks/commit/753b9880f6f07fcdf9094945369ced8f96bc2634))
* **cli:** sweep remaining commands into the section model (Phase 4) ([f5bbb32](https://github.com/WayfarerLabs/agentworks/commit/f5bbb32e40249128633ea009a825c7c75ab58673))
* **consoles:** orchestrate the console attach paths onto the nodes ([2ad51c8](https://github.com/WayfarerLabs/agentworks/commit/2ad51c80796fef910975e51df607ae22db67ae62))
* **doctor:** colorize status labels via the STATUS role (Phase 7) ([8997238](https://github.com/WayfarerLabs/agentworks/commit/8997238da5ae549539f34c2a0107ba059f71a3d2))
* **harness:** introduce harness capability with shell and claude ([b5a6e91](https://github.com/WayfarerLabs/agentworks/commit/b5a6e91dab1582127c817d37166a743f7e9bfb65))
* **harness:** Phase 1 - harness capability package and shell ([d0bf1e2](https://github.com/WayfarerLabs/agentworks/commit/d0bf1e24f799624d12e0366dcaa63e718c20617c))
* **harness:** Phase 2 - claude-code built-in and harness-state blob ([86de4c6](https://github.com/WayfarerLabs/agentworks/commit/86de4c6a3f5abe1f6c9bc9092f24e301f7c9c3a6))
* **harness:** Phase 3 - swap the session node onto the harness ([f7cafa8](https://github.com/WayfarerLabs/agentworks/commit/f7cafa8b0b4778a8fffffc84d27ce3a24585cb54))
* **harness:** Phase 4 - the harness/harness_config template surface ([88d4a0e](https://github.com/WayfarerLabs/agentworks/commit/88d4a0effd939bd8a6728e4f8c140031fd10c1da))
* make metadata.description uniform across declarable resource kinds ([c48d095](https://github.com/WayfarerLabs/agentworks/commit/c48d095b7354553fa180acd240f8323f61e0b9b1))
* **orchestration:** node protocols, multi-root walk, preflight sweep ([bc7b506](https://github.com/WayfarerLabs/agentworks/commit/bc7b506e2d4e0092b0cb141079cc69c8ad6066cb))
* **orchestration:** realization log and skip-and-degrade policy ([1c594f3](https://github.com/WayfarerLabs/agentworks/commit/1c594f3a9ff027138986320661d1138895adc4c7))
* **orchestration:** secret union, central prediction, scoped reader ([b593c5c](https://github.com/WayfarerLabs/agentworks/commit/b593c5c599c10b437557103e8f52cf9e58c24c39))
* **orchestration:** the activation gate structure ([66a6045](https://github.com/WayfarerLabs/agentworks/commit/66a6045d7e625ec258bcd03f861695e5fd618d7c))
* **output:** add section-aware, role-based output model (Phase 1) ([1c1587a](https://github.com/WayfarerLabs/agentworks/commit/1c1587a247a7f9a5c5158ec6dbe08605222f0af2))
* renderer-owned CLI output (section-aware + color, [#211](https://github.com/WayfarerLabs/agentworks/issues/211) + [#145](https://github.com/WayfarerLabs/agentworks/issues/145)) ([da7384c](https://github.com/WayfarerLabs/agentworks/commit/da7384c391279c8768a77b6253a749c65e38772f))
* **secrets:** add onepassword secret backend ([0608213](https://github.com/WayfarerLabs/agentworks/commit/0608213e3df2da8151cb099da428a28342637a21))
* **secrets:** add onepassword secret backend ([bcae711](https://github.com/WayfarerLabs/agentworks/commit/bcae71112c732d5265f0a896034a8dfe91f1aef5))
* **secrets:** gate-to-boundary seeding on the resolver ([108fd67](https://github.com/WayfarerLabs/agentworks/commit/108fd676351607fd1e4e40f7a14b5d4ca249c74c))
* **session-harness:** deprecated-field notices + harness output polish ([30a3500](https://github.com/WayfarerLabs/agentworks/commit/30a3500f03bc6137cdf107e98a2b9afc7c00420c))
* **sessions:** convert _prepare_vm into a gated boundary span ([8da311c](https://github.com/WayfarerLabs/agentworks/commit/8da311c8bff90e725b411ea6dd114a62200b269c))
* **session:** show harness in list/describe; cap list columns at 20 ([fd100d1](https://github.com/WayfarerLabs/agentworks/commit/fd100d1a267a08d41e79e3b221a8c61c5aa8edb1))
* **session:** show harness in list/describe; cap list columns at 20 ([c8e21df](https://github.com/WayfarerLabs/agentworks/commit/c8e21df5a4bee18d8f7239b32ef9bbcaba56140f))
* **sessions:** nest session create/restart output in sections (Phase 3) ([58dd2e0](https://github.com/WayfarerLabs/agentworks/commit/58dd2e0bcbd44cf94091e79d865e56a0467233af))
* **sessions:** orchestrate session create ([0d1c3d8](https://github.com/WayfarerLabs/agentworks/commit/0d1c3d8d27fbd84a732c94a7a17a6afd9cda057d))
* **sessions:** orchestrate session restart ([dbab51b](https://github.com/WayfarerLabs/agentworks/commit/dbab51b9dfe2ff358647f1b31ad57634992a49e8))
* **sessions:** orchestrate the batch ops onto a multi-root boundary ([c4d64e5](https://github.com/WayfarerLabs/agentworks/commit/c4d64e52ecb277274cbf4f94e3ac6f25b1795c38))
* **sessions:** realization bodies and the session teardown ([1fe9cbd](https://github.com/WayfarerLabs/agentworks/commit/1fe9cbd02b7e7ec0b1383c100c696fef4484b5b3))
* **sessions:** session, agent, and workspace nodes with the fork ([70b1cfd](https://github.com/WayfarerLabs/agentworks/commit/70b1cfd599d5e8efc19097ef85f50c39eb64ba08))
* **session:** surface console cascade on session delete ([ba5a057](https://github.com/WayfarerLabs/agentworks/commit/ba5a057b82bfb22365569277893926b2d0e86129)), closes [#248](https://github.com/WayfarerLabs/agentworks/issues/248)
* **session:** surface console cascade on session delete ([#248](https://github.com/WayfarerLabs/agentworks/issues/248)) ([c9d096b](https://github.com/WayfarerLabs/agentworks/commit/c9d096b69e8b782bc45df672f70c8768f44bb0e0))
* **vm:** add admin-template selector for vm create ([73c60c9](https://github.com/WayfarerLabs/agentworks/commit/73c60c9c233f78c2ffed8bb309fd24889de16114))
* **vm:** admin-template selector (admin half of [#165](https://github.com/WayfarerLabs/agentworks/issues/165)) ([d3c65cc](https://github.com/WayfarerLabs/agentworks/commit/d3c65cce187d0bcb433311b757e76457bed33d70))
* **vms:** orchestrate add-git-credential through the node graph ([429e102](https://github.com/WayfarerLabs/agentworks/commit/429e102fc96954d6458405c8fbbfe3bc0ece7e41))
* **vms:** orchestrate backup_vm on gated_vm_boundary ([fbcd506](https://github.com/WayfarerLabs/agentworks/commit/fbcd506ebd32fa79f56ca5a870d90ba67ab93881))
* **vms:** orchestrate describe_vm on the no-gate composition root ([f4e9d4d](https://github.com/WayfarerLabs/agentworks/commit/f4e9d4d2155b4183ee9f76ff31bbd5ac46b3d1fb))
* **vms:** orchestrate port_forward_vm on gated_vm_boundary ([4da0d90](https://github.com/WayfarerLabs/agentworks/commit/4da0d90860493af6b439749e8d5761562bf32601))
* **vms:** orchestrate rekey_vm and retire preflight_vm_template ([08e70a5](https://github.com/WayfarerLabs/agentworks/commit/08e70a5c8622b3a199c33e7048aeccc28b03a08a))
* **vms:** orchestrate vm create and vm reinit ([cf82740](https://github.com/WayfarerLabs/agentworks/commit/cf827403646070a26a3b9982b372760fac0b4c45))
* **vms:** orchestrate vm shell / exec onto the node model ([94e6ce0](https://github.com/WayfarerLabs/agentworks/commit/94e6ce0a0267c2055677be3a60288b8396a63b06))
* **vms:** orchestrate vm start / stop / delete onto the node model ([ba4aa60](https://github.com/WayfarerLabs/agentworks/commit/ba4aa603afad4361f95d3276cdc1eb5b709cc56d))
* **vms:** vm-template and pending VM nodes ([0b6fe5e](https://github.com/WayfarerLabs/agentworks/commit/0b6fe5e6143142c402f096980baa34444043b865))
* **workspaces:** optional git identity on workspace templates ([cf0f14a](https://github.com/WayfarerLabs/agentworks/commit/cf0f14ad478703e131da8364d0ce5658fbe5a684))
* **workspaces:** optional git identity on workspace templates ([dbf5184](https://github.com/WayfarerLabs/agentworks/commit/dbf5184cdb79f60772bbd876954f2085fecc2d7c)), closes [#180](https://github.com/WayfarerLabs/agentworks/issues/180)
* **workspaces:** orchestrate copy onto sequential per-VM boundaries ([6e318cc](https://github.com/WayfarerLabs/agentworks/commit/6e318ccab88fbccd81b6664037878f4dac931150))
* **workspaces:** orchestrate reinit / rehome / delete onto the nodes ([282158c](https://github.com/WayfarerLabs/agentworks/commit/282158c94912293bdaea820f39a79a687a9290ca))
* **workspaces:** orchestrate workspace create onto the node model ([a8384af](https://github.com/WayfarerLabs/agentworks/commit/a8384af176dff7c6269352fda94cdb1343d36acb))
* **workspaces:** retire workspace shell / console by deletion ([13466d9](https://github.com/WayfarerLabs/agentworks/commit/13466d910be2a06309c701372e419171af9a9142))


### Bug Fixes

* address reviewer findings on the agent orchestrator range ([ae10d38](https://github.com/WayfarerLabs/agentworks/commit/ae10d387211232a240e48417b1eabb41a94a10ff))
* address reviewer findings on the DeclaredResource refactor ([294f400](https://github.com/WayfarerLabs/agentworks/commit/294f4000d6b84099f1b86e46f415c513d8877064))
* address reviewer findings on the session orchestrator range ([c696a94](https://github.com/WayfarerLabs/agentworks/commit/c696a9462822da704090863e89a3d409fd235f4e))
* address reviewer findings on the session-node range ([d8e5a59](https://github.com/WayfarerLabs/agentworks/commit/d8e5a59443c8cf5f96a1895747ee0b1ce0f27155))
* address reviewer findings on the tracer range ([f471d24](https://github.com/WayfarerLabs/agentworks/commit/f471d248fd98e244525a47f75fe49f51b89539bd))
* address reviewer findings on the vm create/reinit range ([59d2fa9](https://github.com/WayfarerLabs/agentworks/commit/59d2fa913d343f91401893cfead1ad495e554bd1))
* address reviewer findings on the vm lifecycle seam ([f7c77ac](https://github.com/WayfarerLabs/agentworks/commit/f7c77acfa6fc3d09f10af46f8432284a4f708991))
* address reviewer findings on the workspace lifecycle seam ([e9a2fe5](https://github.com/WayfarerLabs/agentworks/commit/e9a2fe5356edfa2487d2198b094f1ba58dfd40ff))
* address reviewer minors on the Phase 0 range ([128c700](https://github.com/WayfarerLabs/agentworks/commit/128c700afa6a33b18f1003b3432268b1ef2188a6))
* **agents:** enforce private primary group; correct umask rationale ([993ee3a](https://github.com/WayfarerLabs/agentworks/commit/993ee3ad903bc47fdf8adf3dcf89bbe93c4c9dbb))
* **agents:** make agent home directories private ([#228](https://github.com/WayfarerLabs/agentworks/issues/228)) ([48d9339](https://github.com/WayfarerLabs/agentworks/commit/48d93392fbe631cd400948497a10489295d1c863))
* **agents:** make agent home directories private (issue [#228](https://github.com/WayfarerLabs/agentworks/issues/228)) ([dd98246](https://github.com/WayfarerLabs/agentworks/commit/dd982461b11164ededf43a2b3f76e264efaeae25))
* **agents:** remove group membership on revoke-all for explicit grants ([6cc161c](https://github.com/WayfarerLabs/agentworks/commit/6cc161cd969b66741ddedd7efea434731623dd5f)), closes [#189](https://github.com/WayfarerLabs/agentworks/issues/189)
* **agents:** resolve git_force_safe_directory from the VM's admin-template ([6cb971a](https://github.com/WayfarerLabs/agentworks/commit/6cb971ab924bace2536de72b796042d026319b76))
* **agents:** route patched helpers through package in access.py ([f37ad6f](https://github.com/WayfarerLabs/agentworks/commit/f37ad6fc86603f8b5c4e96613c566c2d8207aeb9))
* **agent:** verify and report the true agent-user outcome on reinit ([#252](https://github.com/WayfarerLabs/agentworks/issues/252)) ([c052cf2](https://github.com/WayfarerLabs/agentworks/commit/c052cf26dc8cd2a7964642110c874936139559a7))
* **agent:** verify and report the true agent-user outcome on reinit ([#252](https://github.com/WayfarerLabs/agentworks/issues/252)) ([512ff85](https://github.com/WayfarerLabs/agentworks/commit/512ff8589aa65dd2e40221c4d7a0a0b418379bd7))
* **azure:** key SDK client caches by subscription id ([419cd3a](https://github.com/WayfarerLabs/agentworks/commit/419cd3a72d154ca1f0bb2591ffaa6d6c666f79b2))
* behavior bundle (typed template errors, sys.exit contract, [#189](https://github.com/WayfarerLabs/agentworks/issues/189), drop last_seen_at, session output) ([1a6ff53](https://github.com/WayfarerLabs/agentworks/commit/1a6ff53ff01e4810ce55c431dcc9980347a08c57))
* **branch:** restore files a stale-tree commit reverted from main ([2d9bace](https://github.com/WayfarerLabs/agentworks/commit/2d9bace7a8b66ab4f7125a150363d2414c81a8f0))
* **branch:** restore files the stale-tree force-push reverted; relocate the SDD note ([f91dbff](https://github.com/WayfarerLabs/agentworks/commit/f91dbff08e61648e885ff623fa844db2d62c367d))
* **cli:** move shell/attach exit decision to the CLI layer ([de32e30](https://github.com/WayfarerLabs/agentworks/commit/de32e3079312610f51ed2ebf9d995ba11f1dc881))
* **cli:** stop the confirm prompt leaking a mouse-tracking escape (Phase 2) ([0cb5f1a](https://github.com/WayfarerLabs/agentworks/commit/0cb5f1ac3891cf4a5a2800dcbf4d492cbb5018b1))
* **console:** align add-shell call order and add multi-add coverage ([6412436](https://github.com/WayfarerLabs/agentworks/commit/641243647c2c09bb443e81e6cf0a8006ca907a70))
* **console:** escalate on rebuild shell failure and honor pane-base-index in focus/layout ([76e83c8](https://github.com/WayfarerLabs/agentworks/commit/76e83c879a34f31028c2cc4c6a89e01895fd650d))
* **console:** keep add-shell/add-sessions in configured order ([e381fd9](https://github.com/WayfarerLabs/agentworks/commit/e381fd9d2ea3b987386bd7fc61c7a99214dc1487)), closes [#246](https://github.com/WayfarerLabs/agentworks/issues/246)
* **console:** keep add-shell/add-sessions in configured tmux order ([#246](https://github.com/WayfarerLabs/agentworks/issues/246)) ([031c447](https://github.com/WayfarerLabs/agentworks/commit/031c447eaa1af61471a5c427170ed15bd24f2a9d))
* **console:** make restore-session non-destructive when the session pane is killed ([fafec08](https://github.com/WayfarerLabs/agentworks/commit/fafec08ef90146af131ea273c11fbeaa9c8ea4d1))
* **console:** rebuild session window when the attach pane is killed ([977d32c](https://github.com/WayfarerLabs/agentworks/commit/977d32c7cef1fe5362dd25e28a878f07784426c3))
* **console:** refuse instead of rebuilding a window whose session pane died ([c059d43](https://github.com/WayfarerLabs/agentworks/commit/c059d43c62e382e268d3b6140ad56c30b34778ba))
* **consoles:** correct the over-claiming hoist record ([d4aaf2e](https://github.com/WayfarerLabs/agentworks/commit/d4aaf2e607730599c30ddd4576d3d989a144c215))
* **doctor:** document the degraded skip rows; hoist config_ready; drop internal-pin test ([d87ae29](https://github.com/WayfarerLabs/agentworks/commit/d87ae297a5318de4c0b90a51e4b6092dbde2ce00))
* **doctor:** render an explicit skip row for the degraded Secrets group ([#253](https://github.com/WayfarerLabs/agentworks/issues/253)) ([56412bb](https://github.com/WayfarerLabs/agentworks/commit/56412bb4269dd63735bb89ec1808d84331107e5a))
* **exec:** consume the -- end-of-options separator in vm/agent exec ([#250](https://github.com/WayfarerLabs/agentworks/issues/250)) ([2e2a1b3](https://github.com/WayfarerLabs/agentworks/commit/2e2a1b3e8d0aa563b9d825b3a2a603345d577462))
* **exec:** consume the `--` end-of-options separator in vm/agent exec ([#250](https://github.com/WayfarerLabs/agentworks/issues/250)) ([768d61f](https://github.com/WayfarerLabs/agentworks/commit/768d61f96caca9b119862d6b29c0068c3651df54))
* **exec:** hint names both recoveries for an un-separated dash token ([bbb2334](https://github.com/WayfarerLabs/agentworks/commit/bbb2334af2fdc23d2659b8f9b6efba63486dd8e5))
* give resource sample a clean error for capability kinds ([#276](https://github.com/WayfarerLabs/agentworks/issues/276)) ([0760d06](https://github.com/WayfarerLabs/agentworks/commit/0760d0660af0ef1bccf65d372480f3ffb3cbcd57))
* give resource sample a clean error for capability kinds ([#276](https://github.com/WayfarerLabs/agentworks/issues/276)) ([70d0fa7](https://github.com/WayfarerLabs/agentworks/commit/70d0fa7a6a000408697d613191cca1590a522941))
* give secret names their own length cap ([#275](https://github.com/WayfarerLabs/agentworks/issues/275)) ([85db642](https://github.com/WayfarerLabs/agentworks/commit/85db6423a1499d8123982b3cf5a43604601a19b6))
* give secret names their own length cap (253) ([c49de27](https://github.com/WayfarerLabs/agentworks/commit/c49de27bebb4a49e3df737eab69831ad3f91bdfd)), closes [#275](https://github.com/WayfarerLabs/agentworks/issues/275)
* **harness:** specify Claude Code in launch-note strings ([07d0afa](https://github.com/WayfarerLabs/agentworks/commit/07d0afae1b5e4e1db440727627fe01af79abd99b))
* hoist workspace validation ahead of the gate ([d0b2b6f](https://github.com/WayfarerLabs/agentworks/commit/d0b2b6fa3987d510fdf792444dc417c75095c278))
* **lima:** cap oversized subuid range and disable host mounts ([63d54eb](https://github.com/WayfarerLabs/agentworks/commit/63d54ebf0d7366b43999dfb7fa58dd8ea869896c))
* **lima:** cap oversized subuid range and disable host mounts ([6b43a70](https://github.com/WayfarerLabs/agentworks/commit/6b43a7095c01f0c13e4a8208ed46ceb814170a37))
* **lima:** make the subuid cap an atomic replace ([687276b](https://github.com/WayfarerLabs/agentworks/commit/687276b869580a2c6e0d14087586f7107a24d98a))
* **orchestration:** resolve gate repair secrets lazily ([f7f36b0](https://github.com/WayfarerLabs/agentworks/commit/f7f36b021efcdac6b9c6e7db75de9ae8f6c20245))
* **output:** correct section/role/result usage across commands ([c320808](https://github.com/WayfarerLabs/agentworks/commit/c3208082ac9e8f1488ebeced37d2a1edf33011fa))
* **output:** render initializer steps as info, not detail ([233991f](https://github.com/WayfarerLabs/agentworks/commit/233991f37bbe5b335837458a6640bf149ee1ea9c))
* re-export public module attrs missed by config/initializer splits ([97a4fc7](https://github.com/WayfarerLabs/agentworks/commit/97a4fc7270419164d8b6299f9c04ddedd740772d))
* render explicit skip row for degraded Secrets doctor group ([ae51aa2](https://github.com/WayfarerLabs/agentworks/commit/ae51aa2882d927b5c9d184d3c3e6604c4fd0aced)), closes [#253](https://github.com/WayfarerLabs/agentworks/issues/253)
* **resource:** carry entity_kind/entity_name on the sample kind errors ([50fdf5a](https://github.com/WayfarerLabs/agentworks/commit/50fdf5a7943d71c45f45419bee4b7300d3ba5fe0))
* **resource:** drop the sample-kind Choice so typos get the clean error too ([5ad6f28](https://github.com/WayfarerLabs/agentworks/commit/5ad6f28070b0a7e976b7d8b72a124bc14bec33ae))
* route workspace copy and rehome through the shared canonical ACL helper ([47d0932](https://github.com/WayfarerLabs/agentworks/commit/47d093216204a04a5c263162896a7817fb42caeb)), closes [#263](https://github.com/WayfarerLabs/agentworks/issues/263)
* route workspace copy and rehome through the shared canonical ACL helper ([#263](https://github.com/WayfarerLabs/agentworks/issues/263)) ([7df2835](https://github.com/WayfarerLabs/agentworks/commit/7df2835ef63345f48cf9d4eac00452d8316f880a))
* **sdd:** revert the locked-SDD edit; restore the [#263](https://github.com/WayfarerLabs/agentworks/issues/263) divergence note ([1d7d242](https://github.com/WayfarerLabs/agentworks/commit/1d7d2420963ee702f682b3ec1368ad57bbe5096c))
* **secrets:** cap the list view's NAME column; tighten the locked.md claim ([60b3db5](https://github.com/WayfarerLabs/agentworks/commit/60b3db5f16bf0644dfbfacaaafe118d078f5819b))
* **secrets:** drop onepassword op whoami sign-in pre-check ([02e089c](https://github.com/WayfarerLabs/agentworks/commit/02e089c93c483ccd5e4c7e4045bafbeec6d37315))
* **secrets:** fail before prompting when a secret is unresolvable ([1824964](https://github.com/WayfarerLabs/agentworks/commit/18249647689f95eb7d97bbf66fcc4a944ef60a83))
* **secrets:** fail before prompting when a secret is unresolvable ([baef673](https://github.com/WayfarerLabs/agentworks/commit/baef67344a961a24a0069769380d28d30e43c800))
* **secrets:** onepassword describe_lookup account-first format ([248ad28](https://github.com/WayfarerLabs/agentworks/commit/248ad2858f0059673e110ab49d86c7e62256381e))
* **secrets:** tighten onepassword not-found classification ([efb41ac](https://github.com/WayfarerLabs/agentworks/commit/efb41ac99fb679f28094ec8dbd898a7c4b6c532f))
* **secrets:** widen secret-list backend cell cap to 40 ([3dbccb3](https://github.com/WayfarerLabs/agentworks/commit/3dbccb3b5e6c49e6eba5d9ccb4fd8a81659c82e8))
* **sessions:** guard the batch gate's late-resolve to repair secrets ([102adcf](https://github.com/WayfarerLabs/agentworks/commit/102adcff5a7a4921d5989a7303db852e24900c0b))
* **ssh:** sanitize at the log sink; register agent-create redactions ([bc111be](https://github.com/WayfarerLabs/agentworks/commit/bc111be8b2ddfef459e30136fbd0f4c5bb9ae9bf))
* **teardown:** guard nested delete against a mismatched vm node ([5773027](https://github.com/WayfarerLabs/agentworks/commit/5773027ea816700075657aa303cfa44cc31be8a5))
* **templates:** raise typed NotFoundError for unknown templates ([b05447a](https://github.com/WayfarerLabs/agentworks/commit/b05447a9626c4faf17807638bc4dd7cb3cd9d163))
* **vm:** clean error when a VM's stored admin-template was removed ([ce777bd](https://github.com/WayfarerLabs/agentworks/commit/ce777bdeb43b1efbf22f27465ced35a442e88a5f))
* **vm:** move port-forward exit decision to the CLI layer ([9271bec](https://github.com/WayfarerLabs/agentworks/commit/9271bec25e659baf04af859f7419d8df15a40f0e))
* **vms:** address review on admin home hardening ([#231](https://github.com/WayfarerLabs/agentworks/issues/231)) ([523ecaf](https://github.com/WayfarerLabs/agentworks/commit/523ecafdac3a06f8910a033da7e5ad6c31a6c352))
* **vms:** harden admin home and reject vm_workspaces under /home ([#231](https://github.com/WayfarerLabs/agentworks/issues/231)) ([6b92e14](https://github.com/WayfarerLabs/agentworks/commit/6b92e14206127e2163a992064eff5e77587ee532))
* **vms:** harden the admin home; reject vm_workspaces under /home ([#231](https://github.com/WayfarerLabs/agentworks/issues/231)) ([1130006](https://github.com/WayfarerLabs/agentworks/commit/1130006f0edcd89c2e6c52c63780aac1a6631875))
* **vms:** warn once when tailscale binary is missing ([21f58f0](https://github.com/WayfarerLabs/agentworks/commit/21f58f0d56e8f12472d9b38616127a5f2a10ffbd))
* **vm:** truthful and platform-uniform Tailscale wording on vm start ([#251](https://github.com/WayfarerLabs/agentworks/issues/251)) ([aa8a554](https://github.com/WayfarerLabs/agentworks/commit/aa8a5540f4d8486100eb8020aa8bf92a6b2c05b2))
* **vm:** truthful, platform-uniform Tailscale wording on vm start ([#251](https://github.com/WayfarerLabs/agentworks/issues/251)) ([46ee679](https://github.com/WayfarerLabs/agentworks/commit/46ee679d8564bd9013d0e3b5598f79df5da478c1))
* **workspace:** deny other on workspace ACLs, default and access ([#254](https://github.com/WayfarerLabs/agentworks/issues/254)) ([5350571](https://github.com/WayfarerLabs/agentworks/commit/53505719745f5e086075bef1e107cb121b449232))
* **workspace:** deny other on workspace ACLs, default and access ([#254](https://github.com/WayfarerLabs/agentworks/issues/254)) ([93ee113](https://github.com/WayfarerLabs/agentworks/commit/93ee11351b63da5cfb95f1974666a228be3782f2))
* **workspace:** remove the Linux group on workspace delete ([#249](https://github.com/WayfarerLabs/agentworks/issues/249)) ([ae31233](https://github.com/WayfarerLabs/agentworks/commit/ae31233e073853ec97817e85f6e0201d02661412))
* **workspace:** remove the Linux group on workspace delete ([#249](https://github.com/WayfarerLabs/agentworks/issues/249)) ([bed7e4a](https://github.com/WayfarerLabs/agentworks/commit/bed7e4a46bb51d1a7aa03d77e38b307d639bfa7f))
* **workspace:** repair reports FIXED vs OK, unify create/repair ACL spec ([#247](https://github.com/WayfarerLabs/agentworks/issues/247)) ([a0d5b3e](https://github.com/WayfarerLabs/agentworks/commit/a0d5b3e0f9e6e77cc706a2f8648fad39fe7686b2))
* **workspace:** report FIXED vs OK and unify create/repair ACL spec ([#247](https://github.com/WayfarerLabs/agentworks/issues/247)) ([29cf717](https://github.com/WayfarerLabs/agentworks/commit/29cf71768225b74fd825350162f728bda9c509b3))
* **workspace:** report FIXED vs OK for always-applied repair steps ([993b7b9](https://github.com/WayfarerLabs/agentworks/commit/993b7b9f828fabd6ca2099032474ed2a69dc1fb4)), closes [#247](https://github.com/WayfarerLabs/agentworks/issues/247)
* **workspaces:** address Copilot review on git identity ([25f0961](https://github.com/WayfarerLabs/agentworks/commit/25f0961f6c32ccc40096398684b6f1cc06375b32))
* **workspaces:** pin git identity writes to --local ([212c581](https://github.com/WayfarerLabs/agentworks/commit/212c581db586126e923e572e23bd70d6823fd2aa))
* **workspace:** stop repair's parent traversal from fighting the permissions step ([d5f1489](https://github.com/WayfarerLabs/agentworks/commit/d5f148937459853354f168f671ae0bff85e501a9))
* **workspaces:** warn when the reinit git-repo probe fails unexpectedly ([afd4e7b](https://github.com/WayfarerLabs/agentworks/commit/afd4e7bef9b3c49c2dcf06178f1ed2b85152fa5e))
* **workspace:** warn on indeterminate ACL check; tighten repair tests ([31a8158](https://github.com/WayfarerLabs/agentworks/commit/31a8158522cd74a6bcf5823e2761472033e302af)), closes [#247](https://github.com/WayfarerLabs/agentworks/issues/247)


### Performance Improvements

* **azure:** cache credential and SDK clients per instance ([d537c09](https://github.com/WayfarerLabs/agentworks/commit/d537c0980516883f4fadbd12805538687e7ba00d))
* **azure:** cache credential and SDK clients per instance ([bed203a](https://github.com/WayfarerLabs/agentworks/commit/bed203af7d468763ae608caac774710a5e7b66c8))


### Documentation

* address Copilot prose feedback on the sweep ([9192c1f](https://github.com/WayfarerLabs/agentworks/commit/9192c1fc56c5849013947dc39d89dde119ba7ad1))
* **azure:** note runup's intentional fatal-on-reachability ([49d8e2d](https://github.com/WayfarerLabs/agentworks/commit/49d8e2d54a4b6ce413ce9fccf57f1d75a5cb1c69))
* **capabilities:** README reflects the completed resolver retirement ([e018f70](https://github.com/WayfarerLabs/agentworks/commit/e018f70971b4e5b9c8d88385854d8937debd15c0))
* correct ADR 0019 and the prompt-once claims to proven invariants ([0271e1a](https://github.com/WayfarerLabs/agentworks/commit/0271e1aa649419a8a0dc4f71bf3eb69e2bd8b6e5))
* correct the tmux socket description (per-session, not per-agent) ([a0a7cad](https://github.com/WayfarerLabs/agentworks/commit/a0a7cadda945937a44035aa901b169cc6a96b207))
* correct tmux socket description (per-session, not per-agent) ([aa68d11](https://github.com/WayfarerLabs/agentworks/commit/aa68d112291869147d3d13f6a00c770eb5d7bb68))
* cover bpf in the sysctl rationale, drop two dash imitations ([d3c13b5](https://github.com/WayfarerLabs/agentworks/commit/d3c13b57ddac2c07a4430ba590c11c925a08c040))
* **env,secrets:** inline remaining FRD refs in env/secrets ([9f10d48](https://github.com/WayfarerLabs/agentworks/commit/9f10d480e59b309d8c68c7ffda6486e7a03dce61))
* **env,secrets:** inline SDD-path and FRD/phase references ([80c8773](https://github.com/WayfarerLabs/agentworks/commit/80c8773b1ac45c81aac59b294b05864ad14acb09))
* **manifests:** builtin README lists the shipped built-in resources ([6815c68](https://github.com/WayfarerLabs/agentworks/commit/6815c68f9b6cc03169bd8b5e383572ac0f3024cb))
* **readme:** colon separator on the workspace-template bullet ([8f09a8c](https://github.com/WayfarerLabs/agentworks/commit/8f09a8c79fe1b9cbc69dff02f97ab030d8a5f2b1))
* **resources:** drop resource-manifests plan-phase labels ([31e12ed](https://github.com/WayfarerLabs/agentworks/commit/31e12eda62204fb0236fd9d47bd6028c85598cf3))
* **resources:** retire framework plan-phase and FRD labels ([6b4e567](https://github.com/WayfarerLabs/agentworks/commit/6b4e567dde8a07ba1bf0149460c7b555cbaf6c85))
* retire ephemeral SDD-path and FRD/phase references from permanent code ([6236e6d](https://github.com/WayfarerLabs/agentworks/commit/6236e6d49b7f36fcb322d2f2ffda6d738413991f))
* **sdd:** Phase 5 closeout - promote ADR 0020, sweeps, lock ([3551ad4](https://github.com/WayfarerLabs/agentworks/commit/3551ad435903a8173211e165a49d3fa4ed49fc55))
* **sdd:** promote output conventions and lock the SDD (Phase 6) ([5b936bd](https://github.com/WayfarerLabs/agentworks/commit/5b936bd51f1e3e0e1df54fbeb5ea5f8179dfaa60))
* **sdd:** record the workspace lifecycle seam and seam-4 riders ([388fd0c](https://github.com/WayfarerLabs/agentworks/commit/388fd0c21332b37bdd15e62dae42b6183c9e37bb))
* **sdd:** record the workspace-create migration ([fefc1b9](https://github.com/WayfarerLabs/agentworks/commit/fefc1b9280dcc036d36e38ae88646c2cccbd7e67))
* **secrets:** document onepassword backend ([df0b018](https://github.com/WayfarerLabs/agentworks/commit/df0b018fcc292336805c5de321f4af992b04ef89))
* **secrets:** note onepassword account path is doc-asserted ([20c9325](https://github.com/WayfarerLabs/agentworks/commit/20c932501d34a0d20c6bf4ac82b0762dc20b924a))
* **secrets:** onepassword op:// string or {account, reference} form ([ccc875d](https://github.com/WayfarerLabs/agentworks/commit/ccc875d349ebd8b638c7d1e8b139bca4562d77ce))
* **secrets:** reframe interactive and note the missing instance layer ([ae29061](https://github.com/WayfarerLabs/agentworks/commit/ae290619162c8f20aa4e7ecd009482766f9a13bb))
* **session:** record the --yes console decision in place, not via the PR ([dcac97e](https://github.com/WayfarerLabs/agentworks/commit/dcac97e1b81af62585246fcefe197d44e2b1a08f))
* **sessions,agents:** drop FRD R1/R2/R4 SDD citations ([56da921](https://github.com/WayfarerLabs/agentworks/commit/56da92161260c64be9639c4ed3c252df931584ce))
* staleness-scan fixes across operator and capability docs ([cda4713](https://github.com/WayfarerLabs/agentworks/commit/cda4713585aee2bb2df8f5a6f60bdbaeacbfe910))
* sweep residual catalog vocabulary after the dissolve-catalog refactor ([daa0b22](https://github.com/WayfarerLabs/agentworks/commit/daa0b22952ab2e891909cc30a43fdd84237d6cd8))
* update and clean up READMEs and architecture images ([e0e4b50](https://github.com/WayfarerLabs/agentworks/commit/e0e4b50850acef19665d07c3d19fa46e2f4df038))
* update stale module-path references after package splits ([dca1137](https://github.com/WayfarerLabs/agentworks/commit/dca11372af8dd9a693c83034bd68eef5d17d8256))
* update/cleanup readmes and images based on latest work ([68225a4](https://github.com/WayfarerLabs/agentworks/commit/68225a40a39eb71a249410cb4ec892ba1a4a0233))
* **vm-platform:** de-placeholder the platform author guide ([5141806](https://github.com/WayfarerLabs/agentworks/commit/51418061f5214384ded38f2234642f5aef949362))
* **vms,cli:** inline SDD refs in vm/manifest/cli surface ([8a9dd86](https://github.com/WayfarerLabs/agentworks/commit/8a9dd868f01d5b5adb629e03c572c73239e82115))
* **vms:** state hardening rationale inline, drop SDD refs ([49d2936](https://github.com/WayfarerLabs/agentworks/commit/49d293609c54c8a0cbf5c9f3f6f955ed40799dd0))

## [0.11.0](https://github.com/WayfarerLabs/agentworks/compare/v0.10.0...v0.11.0) (2026-07-17)


### ⚠ BREAKING CHANGES

* **vms:** name the proxmox secret proxmox-token
* **vms:** name the azure platform azure-vm
* **vms:** sites register unconditionally and self-disable
* **vms:** platforms self-report host support; rename lima-local
* **capabilities:** adopt the capability lifecycle for vm-platform
* **vms:** --site flag, vm-host removal, completions, doctor, migrate
* **vms:** system slug, R11 hostname, ssh-config naming, identity env
* **vms:** manager rewiring onto bound platforms (phase 3)
* **vms:** db migration to sites schema (phase 2)
* **vms:** vm-site/vm-platform kinds, protocol, registry, dispatch
* **secrets:** capability collapse -- backends ARE the capability
* **resources:** resource sample requires a kind or --all
* **resources:** unify kind/name display syntax on '/'
* **migrate:** require --all; summary-first dry-run
* **resources:** ban '/' in names; registry-proven, honest samples
* **secrets:** backends are the door (runtime-model LLD)

### Features

* **agents:** apply git-cred lifecycle + phases to agent init ([25bf9e6](https://github.com/WayfarerLabs/agentworks/commit/25bf9e69a97c8c7923c319511f94f742f83d2555))
* **capabilities:** add post-resolve verify() readiness stage ([84cb017](https://github.com/WayfarerLabs/agentworks/commit/84cb01787f5141c24cc2139b31d729dab5415e5e))
* **capabilities:** adopt the capability lifecycle for vm-platform ([aa767fc](https://github.com/WayfarerLabs/agentworks/commit/aa767fcb4a33098c148b8976cedd8c748474b3a9))
* **capabilities:** thread RunContext through preflight and runup ([decefa9](https://github.com/WayfarerLabs/agentworks/commit/decefa9a84949e2f0df5321bf5d5b91ff134740a))
* **catalog:** add ngrok apt source and package ([3f25469](https://github.com/WayfarerLabs/agentworks/commit/3f2546999324f175b472e753017bf1bbbaf82027))
* **catalog:** add ngrok apt source and package ([904dfff](https://github.com/WayfarerLabs/agentworks/commit/904dfff3c24dd0a7e98af5183a4c44438bd2ac48))
* **cli:** add `agw version` command ([6417f28](https://github.com/WayfarerLabs/agentworks/commit/6417f28f31e7473a75e5bef31788eb166bc89bbb))
* **cli:** add `agw version` command ([a011865](https://github.com/WayfarerLabs/agentworks/commit/a0118659678be90eb7665b39f0818ccbc1b84b84))
* **completion:** doctor shell relevance and completion uninstall ([f165b8f](https://github.com/WayfarerLabs/agentworks/commit/f165b8f84b13f4603c62e7daf3d50130fc949574))
* **config:** aggregate deprecation warnings; add --no-deprecations ([914e4f0](https://github.com/WayfarerLabs/agentworks/commit/914e4f07f3bcfc06f8aa0ae69f87cb70364e84cc))
* **config:** settings-only load_config; remediation commands don't nag ([8aa9a50](https://github.com/WayfarerLabs/agentworks/commit/8aa9a501675ada4bbb25dd5edf3bea846a95d557))
* **console:** carry agent-scope env and secrets across the add-shell sudo boundary ([86a8f68](https://github.com/WayfarerLabs/agentworks/commit/86a8f6892d474e3417fdfceb9466842af73060d5))
* **console:** carry agent-scope env/secrets across the add-shell sudo boundary ([3806f46](https://github.com/WayfarerLabs/agentworks/commit/3806f463935d69047cc7a23621234ced909a024b))
* **doctor:** skip stale warnings for shells not on this machine ([de49392](https://github.com/WayfarerLabs/agentworks/commit/de493925e653d0065ec05604740883b133ff4657))
* **git-credentials:** adopt the capability lifecycle ([0c8930b](https://github.com/WayfarerLabs/agentworks/commit/0c8930ba01f95f806a393579634e3ed27c3a576b))
* **git-credentials:** defer git runup to the write step ([fd142e3](https://github.com/WayfarerLabs/agentworks/commit/fd142e331e75776822ec39f09b74fae30179faf2))
* **git-credentials:** fine-grained PATs selected per repo ([22450c5](https://github.com/WayfarerLabs/agentworks/commit/22450c514b3d4cc30f55949cf3fe02d9f70126e6))
* **git-credentials:** helper owns get and survives rejection ([1d56f6f](https://github.com/WayfarerLabs/agentworks/commit/1d56f6f94cc182662d81f2108e63399a548ff513))
* **git-credentials:** provider-owned repo remote review ([ca8542b](https://github.com/WayfarerLabs/agentworks/commit/ca8542b7007b1d8a640ca84032c42b67106a66c6))
* **git-credentials:** repos scope field is a list ([8ffd250](https://github.com/WayfarerLabs/agentworks/commit/8ffd2501f5d29e780ae17bdacbcbad728bf9676f))
* **git-credentials:** verify tokens at provisioning entry and doctor ([e9626ec](https://github.com/WayfarerLabs/agentworks/commit/e9626ec78322c4bd0da7cb8f4ec8594c4d6c77b6))
* **lima:** mask broken SVE on Apple vz, add nested-virt opt-in ([caafb83](https://github.com/WayfarerLabs/agentworks/commit/caafb83c349a2c4c13ca3394040e0ac8553b7479))
* **manifests:** YAML resource manifests loader and publisher ([1216573](https://github.com/WayfarerLabs/agentworks/commit/1216573e283d66d5745f534fdc0e80e0e378db63))
* **migrate:** require --all; summary-first dry-run ([5ca8568](https://github.com/WayfarerLabs/agentworks/commit/5ca856802c356b806a4f464654e08b8def8b9ac2))
* **resources:** agw resource edit KIND/NAME opens the manifest ([c08113c](https://github.com/WayfarerLabs/agentworks/commit/c08113c2dad786a43eadcc7a1e3b5f7fb9f042a1))
* **resources:** agw resource migrate and agw resource sample (Phase 4) ([81c1280](https://github.com/WayfarerLabs/agentworks/commit/81c1280e99f5a240994af49f3f233748f6e74023))
* **resources:** ban '/' in names; registry-proven, honest samples ([c85f985](https://github.com/WayfarerLabs/agentworks/commit/c85f985bc1e191a1e64a4fe459abb03d69a6f321))
* **resources:** capability config-validation contract ([111af11](https://github.com/WayfarerLabs/agentworks/commit/111af115011d0e4a7ded6e8e3e39706884b6be9c))
* **resources:** git-credential adopts provider_config nesting too ([4f048b2](https://github.com/WayfarerLabs/agentworks/commit/4f048b2e6eb5d12f536809420e73367c0fdb6179))
* **resources:** per-kind category field and agw resource kinds ([043ab6b](https://github.com/WayfarerLabs/agentworks/commit/043ab6b3bbc6492ea063ec672802392c99764b3b))
* **resources:** Phase 5 -- deprecation warnings and doc promotions ([5409677](https://github.com/WayfarerLabs/agentworks/commit/540967713e142a180f3450773dbe4d755b4e010b))
* **resources:** resource edit works when the config is broken ([9213702](https://github.com/WayfarerLabs/agentworks/commit/9213702633a9b444e49e9aadf9899d4ed609d7f9))
* **resources:** resource sample requires a kind or --all ([4caf402](https://github.com/WayfarerLabs/agentworks/commit/4caf4025545e6c8efdeae6a44b31dbfa326d691e))
* **resources:** unify kind/name display syntax on '/' ([cd89245](https://github.com/WayfarerLabs/agentworks/commit/cd89245d98bc879a7cce01111cb2d00aec1a8562))
* **secrets:** capability collapse -- backends ARE the capability ([f4f754d](https://github.com/WayfarerLabs/agentworks/commit/f4f754d682a39e9603d7d4e0d99131bdd4211916))
* **secrets:** fold the env-chain resolve into the boundary pass ([96f0929](https://github.com/WayfarerLabs/agentworks/commit/96f0929ea377239a7938c16c191660d41d3a199b))
* **secrets:** nest provider-owned config under spec.provider_config ([f4885b5](https://github.com/WayfarerLabs/agentworks/commit/f4885b5676eda251c7756d1ed4ccbab6643bf38f))
* **secrets:** provider/backend split and registry-derived resolver ([df8dc06](https://github.com/WayfarerLabs/agentworks/commit/df8dc063614be802b1ccbcf300d0ec1cc2dea440))
* **vm-platform:** proxmox runup authenticates the API token ([8a72f98](https://github.com/WayfarerLabs/agentworks/commit/8a72f98a1f625cf1c47d00737eabb791fbcdfcbc))
* **vm:** delineate create/reinit into named lifecycle phases ([c33503d](https://github.com/WayfarerLabs/agentworks/commit/c33503dfee5591077c41beabd3ff727f7264e0a4))
* **vm:** drive vm create from templates; size Azure by spec ([cc056de](https://github.com/WayfarerLabs/agentworks/commit/cc056deb18eb1e13c70170c0190a9ddb137f170d))
* **vm:** drive vm create from templates; size Azure by spec ([91e695d](https://github.com/WayfarerLabs/agentworks/commit/91e695dd144007016179f9910fd89f3634e8844e))
* **vm:** run the platform provisioning runup before create ([262f9b6](https://github.com/WayfarerLabs/agentworks/commit/262f9b6fbf9a68077ccd75254baa5ff225c4a997))
* **vms:** --site flag, vm-host removal, completions, doctor, migrate ([7860625](https://github.com/WayfarerLabs/agentworks/commit/7860625c8fb08dafc7aba53c6b2b3a7105bfa273))
* **vms:** db migration to sites schema (phase 2) ([1fd300a](https://github.com/WayfarerLabs/agentworks/commit/1fd300a103702f5d4d32f0d8a4432d2d08b238b9))
* **vms:** manager rewiring onto bound platforms (phase 3) ([8902a2a](https://github.com/WayfarerLabs/agentworks/commit/8902a2abdc3f1f46455e430a2ba06fd01ca9bffa))
* **vms:** name the azure platform azure-vm ([7163379](https://github.com/WayfarerLabs/agentworks/commit/7163379e7f40c59fe7e664c077e3f5a8dc9ed391))
* **vms:** platforms self-report host support; rename lima-local ([dab4585](https://github.com/WayfarerLabs/agentworks/commit/dab4585ac91e40af426c4cd25722576ff89639bd))
* **vms:** reconcile the Apple-vz SVE mask on vm reinit ([41fe86a](https://github.com/WayfarerLabs/agentworks/commit/41fe86a2fbf823d6bfa5791d19a0ae5332d607d9))
* **vms:** sites register unconditionally and self-disable ([5e39456](https://github.com/WayfarerLabs/agentworks/commit/5e3945693512f0c2dd4d9f7beffeb39a46b50695))
* **vms:** system slug, R11 hostname, ssh-config naming, identity env ([50d248a](https://github.com/WayfarerLabs/agentworks/commit/50d248a93ed2f0962445f67283d2eaf3c80ccf2d))
* **vms:** vm-site/vm-platform kinds, protocol, registry, dispatch ([fd69f8a](https://github.com/WayfarerLabs/agentworks/commit/fd69f8a083a3bc3dfd571fc17e8a1d4dccccf5ba))
* YAML resource manifests and the config/resource/capability split ([f9f80bc](https://github.com/WayfarerLabs/agentworks/commit/f9f80bc2e2c1b1256fa3f6fd344bcd5070abbcf9))


### Bug Fixes

* address final whole-branch review findings ([78bc22c](https://github.com/WayfarerLabs/agentworks/commit/78bc22c1645552d37a19aec0624f772786bda8b0))
* address reviewer findings on the capability model branch ([61bf40b](https://github.com/WayfarerLabs/agentworks/commit/61bf40be585abbd8fcc88363fb106c42984a71bb))
* address the PR review's ruled items ([c66062b](https://github.com/WayfarerLabs/agentworks/commit/c66062bc44d5f98352edd4fbc8df0488e07d46db))
* **agents:** bind before the env resolve in shell/exec; guard all ops ([681c51d](https://github.com/WayfarerLabs/agentworks/commit/681c51d73df9a6b5fbd2a1979bb36428f07dc5ea))
* **agents:** one Initialization phase, no agent 'bootstrap' ([6a870e0](https://github.com/WayfarerLabs/agentworks/commit/6a870e09b05853bd112dff8a41699477f495637d))
* avoid assert for runtime contract enforcement ([5acf33d](https://github.com/WayfarerLabs/agentworks/commit/5acf33da7057e39504bc29faf47689efb4418cae))
* avoid unused var issue in tests ([435371a](https://github.com/WayfarerLabs/agentworks/commit/435371ac849d07cad7f98f68aedad814bfd894e5))
* **azure:** drop the credential probe; pin preflight's ceiling ([dfa58ec](https://github.com/WayfarerLabs/agentworks/commit/dfa58ec8365f691827a0884fa46eae2c38fee09a))
* close the final review's minors ([aba6d2a](https://github.com/WayfarerLabs/agentworks/commit/aba6d2ad0cc4483726e46916d5fb7d9f17624496))
* **completions:** unwrap typer's FuncParamType so Choices complete ([fd88180](https://github.com/WayfarerLabs/agentworks/commit/fd88180f3908ee15226e5c1c99dc9396f15aabd1))
* **config:** sharpen the deprecation warning's closing sentence ([923142a](https://github.com/WayfarerLabs/agentworks/commit/923142af9b5ad97dea308b113af744202e5a038e))
* **config:** suggest resource migrate before resource sample ([af0d4ad](https://github.com/WayfarerLabs/agentworks/commit/af0d4ad036eec7bdaaa077030f4c1544d90a7a14))
* **console:** probe sudo setenv before preserving pane env ([dc0573a](https://github.com/WayfarerLabs/agentworks/commit/dc0573ac983265707fb031b43cb144a31ab8d156))
* **docs,config:** address the Phase 5 review ([34e3610](https://github.com/WayfarerLabs/agentworks/commit/34e36103d91359dabd2bedf0bdc15383d20f0441))
* **doctor:** deprecation row reads as a sentence ([02361ef](https://github.com/WayfarerLabs/agentworks/commit/02361efc9ea37ef53c311505422941a4a8833308))
* **doctor:** manifest load failure no longer short-circuits report ([7dbe9b3](https://github.com/WayfarerLabs/agentworks/commit/7dbe9b34fd73fff21632e89f96bbb9e3c4c439dc))
* **doctor:** render Tailscale above the VM groups ([66dec06](https://github.com/WayfarerLabs/agentworks/commit/66dec06247d4bb170198effe4215a220736e7169))
* **doctor:** reorder groups, add a System header, colon-separate rows ([3cf175a](https://github.com/WayfarerLabs/agentworks/commit/3cf175abb7b4fe6c986ee13cf583cde0a1c6c42f))
* **doctor:** report every registry secret; drop vestigial groups ([ee6248d](https://github.com/WayfarerLabs/agentworks/commit/ee6248dc5c47b905cc624a9d8c3a881dd9485fb1))
* **doctor:** surface manifest issues as rows, not ambient warnings ([0b2c787](https://github.com/WayfarerLabs/agentworks/commit/0b2c787dd094123959f5cb4791d65f9f9d57906b))
* **doctor:** tidy one-line deprecation row; facts split from messages ([39a4cf2](https://github.com/WayfarerLabs/agentworks/commit/39a4cf244ebfac85f408a775374261fd463571ef))
* fix toml ignored github scope warnings ([c7de338](https://github.com/WayfarerLabs/agentworks/commit/c7de338540810a893cad1c9bc5109d2e34044018))
* **git-credentials:** address reviewer findings on the adoption ([1b6454d](https://github.com/WayfarerLabs/agentworks/commit/1b6454ddfaabc175c366ea5a2cae0cb448cd5056))
* **git-credentials:** close reviewer findings on the helper stack ([676fc3a](https://github.com/WayfarerLabs/agentworks/commit/676fc3a89df580d0bfbd7ccbe678d1e596a088aa))
* **git-credentials:** cover all materialization sites; warn helpers ([6383ee1](https://github.com/WayfarerLabs/agentworks/commit/6383ee19f687b9b8d685889750ec47297fbb5787))
* **git-credentials:** stop scoped credentials leaking out of scope ([5668810](https://github.com/WayfarerLabs/agentworks/commit/5668810037c4e82ad5ba012f66853d1d15bf8dda))
* **git-credentials:** warn helper needs the ! prefix git requires ([eee98af](https://github.com/WayfarerLabs/agentworks/commit/eee98afe33b53f6b92be65a2cc265c9a63cc3ede))
* **lima:** gate the SVE mask on SVE or SVE2, matched as whole words ([59ae963](https://github.com/WayfarerLabs/agentworks/commit/59ae963ff351f1f770e1c284bce6932e09a50d65))
* **lima:** probe the SVE sentinel without exceptions as control flow ([dc30357](https://github.com/WayfarerLabs/agentworks/commit/dc303577912c6e5c1372792d732e493589316d20))
* **manifests:** address Phase 2 reviewer findings ([84cdf8d](https://github.com/WayfarerLabs/agentworks/commit/84cdf8d1d013e1aff3819be0ae2c23d3cfd4da5a))
* **manifests:** clean error for unhashable YAML mapping keys ([9fee447](https://github.com/WayfarerLabs/agentworks/commit/9fee4472736677f3f297f0438ecd09fe8f506707))
* **manifests:** reject merge keys; pin files-first walk order ([9ec126e](https://github.com/WayfarerLabs/agentworks/commit/9ec126e1b1a764906a79e44674679c10850e2ce1))
* **migrate:** address the Phase 4 implementation review ([b56d4b0](https://github.com/WayfarerLabs/agentworks/commit/b56d4b0775f63ae43aa36bd56899e285db427fb9))
* **migrate:** anchor assignment-pattern location scan to column zero ([dafc9b2](https://github.com/WayfarerLabs/agentworks/commit/dafc9b2d712c79ef1a7cf593306eaae03ecbd257))
* **migrate:** point the secret-backend hint at --all ([1c5b813](https://github.com/WayfarerLabs/agentworks/commit/1c5b8130b7676602cea35a1b04ec08034517d780))
* **resources:** address Phase 0-1 reviewer findings ([89d16d4](https://github.com/WayfarerLabs/agentworks/commit/89d16d4a390b1e3b8c71e2ef102bcfe90632b514))
* **resources:** address Phase 3.5 review findings ([64cefac](https://github.com/WayfarerLabs/agentworks/commit/64cefacca2d5cbf82b12a47c642b1de4344f7d18))
* **resources:** final review fixes; provider_config cannot shadow spec ([fb97e04](https://github.com/WayfarerLabs/agentworks/commit/fb97e04ba44fab084220e63a24d45fe2f6af1883))
* **resources:** Phase 5.7 review fixes -- loads-today and lint blockers ([cefa61f](https://github.com/WayfarerLabs/agentworks/commit/cefa61f376077b932e0fb82209943deafccb988e))
* **sdd,secrets:** address broad whole-branch review findings ([b35e41c](https://github.com/WayfarerLabs/agentworks/commit/b35e41c2472889029b58e81c26b3e3ff718fe97f))
* **secrets:** address Phase 3 review findings ([aa497c2](https://github.com/WayfarerLabs/agentworks/commit/aa497c2b14580e862a81f19b015e5f20f917ff7f))
* **secrets:** address runtime-model review findings ([4dc6f84](https://github.com/WayfarerLabs/agentworks/commit/4dc6f84b2f012456dda6507579c248283e7cecfb))
* **secrets:** collapse review fixes -- doc-sync residue ([fe977d6](https://github.com/WayfarerLabs/agentworks/commit/fe977d68a3f95b470cb8e5ecc0460950af8ef7a5))
* **secrets:** finish import canonicalization; fix comment indent ([8fa7c2a](https://github.com/WayfarerLabs/agentworks/commit/8fa7c2a86424d4068ea8025abe9def651149cac3))
* **secrets:** prompt rejects any backend mapping ([7a53395](https://github.com/WayfarerLabs/agentworks/commit/7a53395860f76d8c0578291eaf9169a3024dcb1d))
* **tests:** make the sudoers promote-on-reject assertions non-vacuous ([9b37c68](https://github.com/WayfarerLabs/agentworks/commit/9b37c6878cc7a592ca9bea7a5e9cdf2a2d5fc194))
* **tests:** pre-import gate modules before stubbing bind_platform ([ccf4fca](https://github.com/WayfarerLabs/agentworks/commit/ccf4fca549375b39929822856e3b46ad2d14cfed))
* **vms:** a blank slug answer is final; the shared-backend nudge is gone ([5289e0b](https://github.com/WayfarerLabs/agentworks/commit/5289e0b78b2cb7c267af50fc738137697768c157))
* **vms:** bind before any prompt; degrade describe on preflight errors ([6088f0e](https://github.com/WayfarerLabs/agentworks/commit/6088f0e66122ad674a8068a0857dd5a9102da8a2))
* **vms:** close Copilot's three remaining substantive findings ([8b8a5b7](https://github.com/WayfarerLabs/agentworks/commit/8b8a5b7436ea3494720b74b81c5b865b95b63844))
* **vms:** close the azure-vm rename review round's findings ([34537e0](https://github.com/WayfarerLabs/agentworks/commit/34537e0a5307f94d57a4d55e9a04fa223ed7c06f))
* **vms:** close the disabled-model PR review round's findings ([726788d](https://github.com/WayfarerLabs/agentworks/commit/726788d6fb338e5ed3694f29d1a62a994d161c67))
* **vms:** close the disabled-model review round's minors ([cf605dc](https://github.com/WayfarerLabs/agentworks/commit/cf605dc8ef4159ce8a7e190a57d7a20bb7c4734e))
* **vms:** close the host-support review round's findings ([2073f61](https://github.com/WayfarerLabs/agentworks/commit/2073f61d027f620cf976889b43b7bfdc85ae453b))
* **vms:** describe skips the live SSH read on an observed-stopped VM ([accad3f](https://github.com/WayfarerLabs/agentworks/commit/accad3f9d6ecf1dd29f14c4427885404851341b8))
* **vms:** exact R11 hostname check in describe; pin blank-slug nudge ([b467f03](https://github.com/WayfarerLabs/agentworks/commit/b467f03cba98b54b908e8af47751f5f7aff2b260))
* **vms:** freeze v27 platform validation; correct reserved-name comment ([2cb7d6a](https://github.com/WayfarerLabs/agentworks/commit/2cb7d6adbc59281a05f5d58c18f5d8dc960da0bf))
* **vms:** guard custom-site creates; commit phase 1 SDD artifact edits ([e7e395d](https://github.com/WayfarerLabs/agentworks/commit/e7e395d1db6e8d8a803d69ff0d3486e2455e66c1))
* **vms:** manual-stop gate skips the ping and says what it means ([f74246a](https://github.com/WayfarerLabs/agentworks/commit/f74246ac523e1eae06e47fd97088765a5760e83e))
* **vms:** name the proxmox secret proxmox-token ([9d2f0c2](https://github.com/WayfarerLabs/agentworks/commit/9d2f0c244ccfc62bdc92e0946e39a5d5efd565f9))
* **vms:** phase 1 review round: R2 name rules, typed bridge, tests ([5b45dc9](https://github.com/WayfarerLabs/agentworks/commit/5b45dc9b94b29ca186e3ca97a7b879314f5ff876))
* **vms:** phase 2 review round: pre-DDL validation, stderr snippets ([f5d2f7c](https://github.com/WayfarerLabs/agentworks/commit/f5d2f7c910b317e4e0bcea96abe5b2a54db68326))
* **vms:** phase 3 review round: structural bind-once, gate fixes ([8d6417d](https://github.com/WayfarerLabs/agentworks/commit/8d6417dc05ee7226536022dde5ce7c808f27b2bd))
* **vms:** phase 3 round 2: delete hardening, one-pass nested creates ([c2db7bb](https://github.com/WayfarerLabs/agentworks/commit/c2db7bbaf1b07b355d12ceb6434392c13979c5dd))
* **vms:** phase 4 review round: prompt fidelity, nudge shape, rulings ([eb4aa18](https://github.com/WayfarerLabs/agentworks/commit/eb4aa18d957a97229d58a429462f7b9db9d8dca0))
* **vms:** phase 5 review round: pre-write guards, noun sweep ([a94eb20](https://github.com/WayfarerLabs/agentworks/commit/a94eb203365a87d10a09d09c3111c2029e46bd52))
* **vms:** surface remote limactl failures; never consume stale results ([fd22016](https://github.com/WayfarerLabs/agentworks/commit/fd220164a916e3e9e301338caa5cc21359e36966))


### Documentation

* **adr-0017:** scope the argv claim to the sudo argv, not the process table ([302fd05](https://github.com/WayfarerLabs/agentworks/commit/302fd05d36fb51a9563904a4db62ba7440e65833))
* **adr:** a resource is any registry entry; capabilities ARE resources ([95ef81a](https://github.com/WayfarerLabs/agentworks/commit/95ef81aa8f1f2b7f7e978f0e2b6fdef745aa284c))
* **azure-vm:** say "minimum by (cpus, memory)" not "sorts" ([62b02e8](https://github.com/WayfarerLabs/agentworks/commit/62b02e8178888dcfff9c218218f9155fae624569))
* **capabilities:** frame preflight/verify by intent, not template ([ca1534d](https://github.com/WayfarerLabs/agentworks/commit/ca1534d6fa42a3176b60c045334922c05bf8cc5f))
* **capabilities:** pin the preflight-early/runup-deferred model ([2b3ea8c](https://github.com/WayfarerLabs/agentworks/commit/2b3ea8cf88442cd9dcff7c2225b91869c769ea34))
* **capabilities:** promote capability model to capabilities/README.md ([f97d561](https://github.com/WayfarerLabs/agentworks/commit/f97d5610a07394ba99acf53577ff3e7c9bd2ae14))
* **capabilities:** record secret-backend open questions ([a4a65f0](https://github.com/WayfarerLabs/agentworks/commit/a4a65f0053e4cab7fe4d4f34793e3c81902cfe77))
* **capabilities:** runup-failure recommendation (retry vs rollback) ([d48bdbe](https://github.com/WayfarerLabs/agentworks/commit/d48bdbe63d8b88bed055f2353fd4ec82e169d6c4))
* conciseness pass -- dedupe, and general principles over specific ([e394601](https://github.com/WayfarerLabs/agentworks/commit/e39460137edd3a3476c2e4aec21a168c178f76af))
* correct git-cred selection narrative to match the helper ([dbcf7f1](https://github.com/WayfarerLabs/agentworks/commit/dbcf7f110bbede48e2462b1e5fb9e00ba9602abd))
* describe the destination; flatten inline capability selection ([e03ac56](https://github.com/WayfarerLabs/agentworks/commit/e03ac5617fee136643136b1c280c26bb1f8a612f))
* final-review polish -- locked.md accuracy, one docstring colon ([d14eee7](https://github.com/WayfarerLabs/agentworks/commit/d14eee79d57e260ef1d56c769968ca689b6715a9))
* fix staleness left by the same-day corrections ([3be566a](https://github.com/WayfarerLabs/agentworks/commit/3be566a58f40769fc6e5fee069316c881009fcdc))
* post-collapse batch review fixes ([5df388f](https://github.com/WayfarerLabs/agentworks/commit/5df388f8691867877c3d93c23c69d16e903f4f94))
* **resources:** polish kind descriptions ([0443261](https://github.com/WayfarerLabs/agentworks/commit/044326138d425ac81a82516ba6c8a0fcfb0dd53b))
* **sdd:** record phase 2 review round; complete collision hint ([d3290e1](https://github.com/WayfarerLabs/agentworks/commit/d3290e153eaa037b9685f5ccf12c4b8102d3e560))
* **tests:** sweep slash grammar into three test docstrings ([c65197f](https://github.com/WayfarerLabs/agentworks/commit/c65197f307daa43bd93f850a9fbecab6529fdc8c))
* **vms:** close the final review round's findings ([e4c8323](https://github.com/WayfarerLabs/agentworks/commit/e4c832389433ba436d0c974ebe1b245a7387cac6))
* **vms:** permanent docs, migration checkpoints, rollback carve-out ([0acf0b6](https://github.com/WayfarerLabs/agentworks/commit/0acf0b6a0a3ea9cf75fb5bef6d20c184188ee595))


### Code Refactoring

* **secrets:** backends are the door (runtime-model LLD) ([7f2c5a5](https://github.com/WayfarerLabs/agentworks/commit/7f2c5a57e64d8a3dc76a52397a77a68ab4aa2e81))

## [0.10.0](https://github.com/WayfarerLabs/agentworks/compare/v0.9.0...v0.10.0) (2026-07-02)


### Features

* **agents:** announce 'Creating agent...' before VM-side work ([d6d959b](https://github.com/WayfarerLabs/agentworks/commit/d6d959b4fe425bb874a5df7ccba9158d2d133e05))
* **cli:** add --admin filter to session stop and session restart ([098f1f8](https://github.com/WayfarerLabs/agentworks/commit/098f1f892d24529beca3b5c7aeb03a6554245c73))
* **cli:** add --agent filter to session stop and session restart ([c2857e5](https://github.com/WayfarerLabs/agentworks/commit/c2857e54d59d50c40996495c11e6a6811364fb58))
* **cli:** add --agent filter to session stop and session restart ([cc16b60](https://github.com/WayfarerLabs/agentworks/commit/cc16b60d9c8abc35a2d3ab5f016ddbf4e5475925))
* **cli:** add --names-only to remaining list commands ([57b1d5b](https://github.com/WayfarerLabs/agentworks/commit/57b1d5ba38068fa00bf62cf6d3319abeb4fe8fe3))
* **cli:** add --names-only to remaining list commands ([727673f](https://github.com/WayfarerLabs/agentworks/commit/727673f9c80b172f2122723773085c8cc3eb6918))
* **cli:** retire agw catalog commands (superseded by agw resource) ([fefb228](https://github.com/WayfarerLabs/agentworks/commit/fefb2286e2f309b2e3203160ce64cf1190805129))
* **resources:** bring apt_source into the Registry ([df23e7f](https://github.com/WayfarerLabs/agentworks/commit/df23e7f809c66cc267e51318a8092af5e8620bf5))
* **resources:** Phase 1d -- git credential tokens via framework ([9f18679](https://github.com/WayfarerLabs/agentworks/commit/9f1867994d5e08b5e914dfa59603e1d2db5378d2))
* **resources:** Phase 2a.0 -- framework foundations ([c461a1d](https://github.com/WayfarerLabs/agentworks/commit/c461a1d324dad86c22c5776b33235fe0ff111367))
* **resources:** Phase 2a.1 -- VMTemplateKind + TemplateRequirement ([ccef456](https://github.com/WayfarerLabs/agentworks/commit/ccef456ecd83e4221d0fe3c6ddc02c79b973c0cb))
* **resources:** Phase 2a.2 -- agent/workspace/session template kinds ([c369313](https://github.com/WayfarerLabs/agentworks/commit/c369313a3dcf0acb27251fe79af6fb4521e0cb73))
* **resources:** Phase 2a.3 -- plurify AdminTemplateKind ([4a9e620](https://github.com/WayfarerLabs/agentworks/commit/4a9e6203162a2cce2e511b8665949278862ba64b))
* **resources:** Phase 2b.0 -- catalog kinds + publisher ([f8a4d1e](https://github.com/WayfarerLabs/agentworks/commit/f8a4d1e134052a22ccc3cf2f4438d6caa09e581e))
* **resources:** Phase 2b.1+2b.2 -- provider + backend kinds ([b5af3d7](https://github.com/WayfarerLabs/agentworks/commit/b5af3d7231addbae3e106d08ecb6622b672353e8))
* **resources:** Phase 2c -- agw resource list/describe ([57c45bb](https://github.com/WayfarerLabs/agentworks/commit/57c45bbb98df1f4cf9a72fdff78aa2ff87fc0700))
* **resources:** Phase 3b+3c -- per-kind instances() hook + Used by ([7bd329b](https://github.com/WayfarerLabs/agentworks/commit/7bd329b9c7acf1b9d786750f1f683742a43e20f0))
* **resources:** resource registry framework, Phase 1 ([e87cef9](https://github.com/WayfarerLabs/agentworks/commit/e87cef9ba4da4351e04cc0aa3c05027dfceb8428))
* **resources:** Resource Registry Phases 2 + 3 ([5f9bd2e](https://github.com/WayfarerLabs/agentworks/commit/5f9bd2e972f5dbd995ea35273927a095b1ceb50f))
* **secret:** add --names-only flag, wire to shell completion ([c30f694](https://github.com/WayfarerLabs/agentworks/commit/c30f69432a1ebb130c1ec852ea662eab676468a8))
* **secret:** Phase 1e -- agw secret describe ([e130f24](https://github.com/WayfarerLabs/agentworks/commit/e130f24038d936ff1f9446f283d0f06dffa83803))
* **secrets:** list shows Description; describe shows structured Origin ([0fc978c](https://github.com/WayfarerLabs/agentworks/commit/0fc978cf630c6202a275dd89eb31bb7c8a3012e8))
* **secrets:** Phase 3c -- Used by section on agw secret describe ([bf20323](https://github.com/WayfarerLabs/agentworks/commit/bf2032362baaf77e7752ebe255a27d151107a750))
* **sessions:** announce rollback reason before delete-* messages ([a54a28c](https://github.com/WayfarerLabs/agentworks/commit/a54a28c0a543a76b1c6e6220a10cae6386cd23a2))
* **sessions:** announce start/restart before destructive work ([698ae1c](https://github.com/WayfarerLabs/agentworks/commit/698ae1c6ace665a96653350ccf0bb23e573edb8e))
* **sessions:** narrow workspace/mode prompts by known VM anchors ([e4ff554](https://github.com/WayfarerLabs/agentworks/commit/e4ff5545e5f9adb128a7ee1d2348392bf4147895))
* **sessions:** prompt for VM when no anchor pins it ([180254d](https://github.com/WayfarerLabs/agentworks/commit/180254d34616cf6b65df21a7f9713dd1c22ae035))
* **sessions:** prompt for workspace/mode with [Create new] option ([dac1761](https://github.com/WayfarerLabs/agentworks/commit/dac17611c5377c03e8dff80282b4ea64edf9f54e))
* **sessions:** require explicit mode flag (admin / agent / new-agent) ([46e763d](https://github.com/WayfarerLabs/agentworks/commit/46e763d6682c06c0eea93523174a51b72a83675f))
* **vms:** polish skel prompts with AGW prefix and mode color ([7e3a599](https://github.com/WayfarerLabs/agentworks/commit/7e3a599017fb4fff4df2fb6c5b87cd4393c7887d))
* **vms:** seed /etc/skel + admin home with bash/zsh defaults ([4bf9ca5](https://github.com/WayfarerLabs/agentworks/commit/4bf9ca5770f292579290fc5001060f6fac3b2885))
* **vms:** two-line prompt with AGW banner above Debian-stock prompt ([7bcd288](https://github.com/WayfarerLabs/agentworks/commit/7bcd28873d30910de2c22c6480e51e0b23634990))


### Bug Fixes

* **cli:** allow --vm alongside existing --workspace ([2c82914](https://github.com/WayfarerLabs/agentworks/commit/2c82914e86e247ef888c7b444198b116060199f8))
* **completions:** source template completers from Resource Registry ([bd10adf](https://github.com/WayfarerLabs/agentworks/commit/bd10adf552ae3d488dd6542e5303d07f148a4bdb))
* **deps:** declare click as a direct dependency ([0a0ed72](https://github.com/WayfarerLabs/agentworks/commit/0a0ed72e9255be243539445ef44233df5f9a2e95))
* **deps:** declare click as a direct dependency ([352c20b](https://github.com/WayfarerLabs/agentworks/commit/352c20b03e4107d6680ddb0b519c0c38523cb631))
* **resources:** apt_source reviewer minors ([e15af17](https://github.com/WayfarerLabs/agentworks/commit/e15af174832d9846e7e1d159cc47e6132dc2a4bd))
* **resources:** close last two vms/ prose stragglers from Phase 3a ([472c75a](https://github.com/WayfarerLabs/agentworks/commit/472c75a2bd613eceb66b2c2be7ba9cf962bf39f8))
* **resources:** Phase 1d reviewer fixes ([3415d03](https://github.com/WayfarerLabs/agentworks/commit/3415d03dd76d39d9c6018662185285bee48c009a))
* **resources:** Phase 2a.0 reviewer findings ([ef03f39](https://github.com/WayfarerLabs/agentworks/commit/ef03f393a585b57122606d5c9f91156e592300cd))
* **resources:** Phase 2a.1 reviewer findings ([4ff7cec](https://github.com/WayfarerLabs/agentworks/commit/4ff7cecae9f6f5305ef29bfc76c2d3fd71283811))
* **resources:** Phase 2a.2 reviewer minors ([640e895](https://github.com/WayfarerLabs/agentworks/commit/640e8955a011ff9c001b966e866786670678642a))
* **resources:** Phase 2a.3 reviewer minors ([c6073b4](https://github.com/WayfarerLabs/agentworks/commit/c6073b4fed4b9ad4fe355ea972cdd52d5da5e508))
* **resources:** Phase 2b reviewer findings ([1f4a571](https://github.com/WayfarerLabs/agentworks/commit/1f4a571c827964d1e1de26ab6dbf014a25d5b6ba))
* **resources:** Phase 2c reviewer findings ([ccff7d0](https://github.com/WayfarerLabs/agentworks/commit/ccff7d010a57c45f4c5c45c67c6bd083e7b7b6ca))
* **resources:** Phase 2c round-2 reviewer minors ([5db6527](https://github.com/WayfarerLabs/agentworks/commit/5db652745d723dd3d369d9ac7a172ca051c9f794))
* **resources:** Phase 3a reviewer findings ([33e5ccf](https://github.com/WayfarerLabs/agentworks/commit/33e5ccf6571cb61abdaca4d9cb2c3b51c8550905))
* **resources:** Phase 3a round-2 reviewer minors ([3aec6c0](https://github.com/WayfarerLabs/agentworks/commit/3aec6c00ee7be977e5b7a0cd1621ea557a74c6fd))
* **resources:** Phase 3b+3c reviewer findings ([a67665c](https://github.com/WayfarerLabs/agentworks/commit/a67665c1d7640ca256401f0dd664aacae9d62868))
* **secret:** Phase 1e reviewer fixes ([2f61d44](https://github.com/WayfarerLabs/agentworks/commit/2f61d4467760c1a56e8a209542796ff625e40c36))
* **secrets:** describe preview reflects runtime, log resolutions ([3bed182](https://github.com/WayfarerLabs/agentworks/commit/3bed1823972ffb2c79eb4ad42030f631aa09f211))
* **secrets:** Phase 3c reviewer minors ([29d9f99](https://github.com/WayfarerLabs/agentworks/commit/29d9f99cbf84877bcab2665c71c76aa863469823))
* **sessions:** apply reviewer feedback on PR [#146](https://github.com/WayfarerLabs/agentworks/issues/146) ([3e81cce](https://github.com/WayfarerLabs/agentworks/commit/3e81cce91ced5e7455136e1cbc3c299dd4892751))
* **sessions:** atomic create with ephemeral workspace/agent ([0951bed](https://github.com/WayfarerLabs/agentworks/commit/0951beda1af1a8be4333523b2ed2ad17a657c16e))
* **sessions:** atomic create with ephemeral workspace/agent ([d86e40f](https://github.com/WayfarerLabs/agentworks/commit/d86e40f956ea983d27f5355d8df3b11acc29cf45))
* **sessions:** drop bogus agent_name/new_agent mutex check ([94c6460](https://github.com/WayfarerLabs/agentworks/commit/94c6460c5bf8adaff1c2538cb4535d8f764973dd))
* **sessions:** honor explicit admin=True in mode-prompt gate ([a3a8e09](https://github.com/WayfarerLabs/agentworks/commit/a3a8e09a51dcd164c6451554f95858b7b431fe3d))
* **sessions:** make [Create new agent] prompt path actually work ([e2e1444](https://github.com/WayfarerLabs/agentworks/commit/e2e144496019ff991048ca1f6d9f9a292db201ed))
* **vms:** write skel seeds after apt to avoid conffile clobber ([64a3ce1](https://github.com/WayfarerLabs/agentworks/commit/64a3ce16d64268ab107ed88497575225c606e975))


### Documentation

* **completions:** explain the per-kind vs kinds sort-u asymmetry ([ceeedb9](https://github.com/WayfarerLabs/agentworks/commit/ceeedb9b14d3a87df0bf5aca9cf090354c52a73d))
* replace stale legacy env-var docs with framework convention ([ad7ee09](https://github.com/WayfarerLabs/agentworks/commit/ad7ee09ac0bbc0507d87d36c8d3c7bcdf6cc0dfd))
* **resources:** align agw resource list with --names-only convention ([c26583a](https://github.com/WayfarerLabs/agentworks/commit/c26583a26434f7a8c1e6dff082fdb472feef8a00))
* **resources:** align secret.instances() docstring with projection ([652e500](https://github.com/WayfarerLabs/agentworks/commit/652e500c616a6c5db747d6a3a528c033bc1a54b7))
* **sdd:** generalize auto-declared description polish to all kinds ([f925679](https://github.com/WayfarerLabs/agentworks/commit/f925679d984aa76da939b67cc53f9144ed198fc5))
* update _load_secret_backends docstring for Phase 2b.2 ([d82ef21](https://github.com/WayfarerLabs/agentworks/commit/d82ef2169be262916508cd0c5d51610434ca4317))
* **vms:** refine skel docstrings and harden ordering test ([1a55c44](https://github.com/WayfarerLabs/agentworks/commit/1a55c44ebbe834a4dc2ed3ec624607a0f53d4d3f))

## [0.9.0](https://github.com/WayfarerLabs/agentworks/compare/v0.8.0...v0.9.0) (2026-06-26)


### Features

* **cli:** reject exec commands that start with '-' ([7fec1db](https://github.com/WayfarerLabs/agentworks/commit/7fec1db3ee406a559f2c48119b454d631eed9055))
* **cli:** root vm/agent shell+exec in a workspace via --workspace ([90ca54c](https://github.com/WayfarerLabs/agentworks/commit/90ca54c95b09111416408e88b88071ac31408ad8))
* **cli:** root vm/agent shell+exec in a workspace via --workspace ([6226881](https://github.com/WayfarerLabs/agentworks/commit/62268814c6c4ac818bb5fe075a992126d26e2aee))
* **sessions:** validate template required_commands before launch ([2150ffa](https://github.com/WayfarerLabs/agentworks/commit/2150ffa866c43eacda7f616d59cb465557a8a050))
* **sessions:** validate template required_commands before launch ([e31295e](https://github.com/WayfarerLabs/agentworks/commit/e31295e5dc81908fad3da3cb421a4874fa35c374))


### Bug Fixes

* **sessions:** match pane's -lic on required-commands probe ([51c0ab0](https://github.com/WayfarerLabs/agentworks/commit/51c0ab0a4049c4a1909980e70df04be581709e25))
* **sessions:** reviewer-driven polish on required_commands ([ea8e340](https://github.com/WayfarerLabs/agentworks/commit/ea8e340a80b0eb6055f44c5c39e0729f33f2bd46))
* **ssh:** fence remote command from ssh client's option parser ([22b6269](https://github.com/WayfarerLabs/agentworks/commit/22b626923b6c6238a9f1d430dc4069ee1274700f))
* **ssh:** remove SSH ControlMaster from managed ssh config ([c4807bf](https://github.com/WayfarerLabs/agentworks/commit/c4807bf62c0cc3cb72428746b820df071fa79ae3))
* **ssh:** remove SSH ControlMaster from managed ssh config ([70cc157](https://github.com/WayfarerLabs/agentworks/commit/70cc157e8af3b13ac194583e4ca42616f7bc096a))

## [0.8.0](https://github.com/WayfarerLabs/agentworks/compare/v0.7.0...v0.8.0) (2026-06-24)


### Features

* **ssh:** enable SSH ControlMaster on managed Host blocks ([34d2b1c](https://github.com/WayfarerLabs/agentworks/commit/34d2b1ce4df3cc35a67a0c5a6cc50d4a41737fd9))


### Bug Fixes

* **sessions:** restart auto-migrates legacy default-server sessions ([7ddc8f2](https://github.com/WayfarerLabs/agentworks/commit/7ddc8f2dec6c1c0046511437b68e0ab916695ee1))
* **sessions:** restart auto-migrates legacy default-server sessions ([ffacd80](https://github.com/WayfarerLabs/agentworks/commit/ffacd80e8186b3e21050d93076dcf8ff448c6f7e))
* **sessions:** use surgical kill_session for legacy migration ([340d2e6](https://github.com/WayfarerLabs/agentworks/commit/340d2e6a751a32b4029be521bbb974cdffe3c36e))
* **vms:** reconcile SSH host-key preservation on reinit ([6cf8a9a](https://github.com/WayfarerLabs/agentworks/commit/6cf8a9a90b5ae03c3c7bf8b7994260dfa37605f2))

## [0.7.0](https://github.com/WayfarerLabs/agentworks/compare/v0.6.0...v0.7.0) (2026-06-24)


### Features

* **agents:** agent shell uses direct agent SSH ([edccd6f](https://github.com/WayfarerLabs/agentworks/commit/edccd6f4a66700afa372210b30eceb676cac16af))
* **agents:** authorized_keys + operator ssh config for agent users ([7991dc3](https://github.com/WayfarerLabs/agentworks/commit/7991dc37186c59542f8e18367831b7b9878ed13d))
* **agents:** typed error on pre-rollout agent SSH + reviewer cleanups ([edc5552](https://github.com/WayfarerLabs/agentworks/commit/edc555233acf30d10b8a98075db4f5c1c065cbc8))
* **cli:** AW_-prefixed env vars with legacy fallback ([ceb9e05](https://github.com/WayfarerLabs/agentworks/commit/ceb9e057f48eca5b230618d768aee0e777cb1636))
* **cli:** AW_-prefixed env vars with legacy fallback ([62617b9](https://github.com/WayfarerLabs/agentworks/commit/62617b97e5951fa91e89a718cad5babc8ea872d4))
* **doctor:** Secrets and Env health groups (Phase 5 - FRD R6) ([8a6dbf7](https://github.com/WayfarerLabs/agentworks/commit/8a6dbf750e8c628997a723168ab706d6eb668f45))
* **doctor:** summary row for configured secret backends ([0dd4fe9](https://github.com/WayfarerLabs/agentworks/commit/0dd4fe9fdb4faa5fde7ebfcd379ee3dda71f3ae8))
* **env:** `agw env show` command (Phase 5) ([06f25b6](https://github.com/WayfarerLabs/agentworks/commit/06f25b6505c96d30cdc7a2ec2cf7ef7ee4a97860))
* **env:** env package + secrets config loaders (Phase 2) ([9c61284](https://github.com/WayfarerLabs/agentworks/commit/9c61284a5efc89c2b751a1de9e4ea182ecc83a5b))
* **env:** env vars + pluggable secret backends (env-and-secrets SDD) ([fa67409](https://github.com/WayfarerLabs/agentworks/commit/fa67409b2ec7fa48807bffcfa9987dda057141a5))
* **env:** wire env+secrets prelude into session create/restart (Phase 3) ([91f32db](https://github.com/WayfarerLabs/agentworks/commit/91f32dbcf0e758f645e026da7cbb345e014b8614))
* **provisioning:** defensive 'ensure agentworks files sourced' step ([29128aa](https://github.com/WayfarerLabs/agentworks/commit/29128aa862bf88d1ac73ed63cccfd3737779eeb8))
* **secrets:** add agw secret list for backend mapping discovery ([048f189](https://github.com/WayfarerLabs/agentworks/commit/048f189e6474a7c9eaf2c4b51f0f6ba0f1779dce))
* **secrets:** add SecretMappingError for hard-miss backends ([29823e7](https://github.com/WayfarerLabs/agentworks/commit/29823e75234a05c548bcdd4a1cd14f9c3bf6c851))
* **secrets:** eager-prompting orchestration module (Phase 6.1) ([4d28390](https://github.com/WayfarerLabs/agentworks/commit/4d28390a94163083e483d073162554969cdb67c9))
* **secrets:** eager-resolve + env threading in vm/agent shell+exec (Phase 6.5) ([423512f](https://github.com/WayfarerLabs/agentworks/commit/423512f3c49634c723bb19473303426ded49aeb6))
* **secrets:** eager-resolve in agent create/reinit (Phase 6.4) ([691d7bd](https://github.com/WayfarerLabs/agentworks/commit/691d7bd24092ad44a48464e47f4e51865b500fce))
* **secrets:** eager-resolve in console build + restore_session (Phase 6.2b) ([e0690ca](https://github.com/WayfarerLabs/agentworks/commit/e0690ca6e65a904b8d953392a6d357fdb4b92580))
* **secrets:** eager-resolve in session + console paths (Phase 6.2) ([ae6e68d](https://github.com/WayfarerLabs/agentworks/commit/ae6e68d2e72f31293edd19317c4b1158a14b62f4))
* **secrets:** eager-resolve in vm create/reinit (Phase 6.3) ([41a9d43](https://github.com/WayfarerLabs/agentworks/commit/41a9d435e90b8c57048b485f00dd521ae98344a3))
* **secrets:** Phase 1 - secrets package foundations ([1a79952](https://github.com/WayfarerLabs/agentworks/commit/1a799521c75fc40b990f825381eec0cbc595ecf6))
* **secrets:** thread env through agent setup runners (Phase 6.4b) ([e92bb4b](https://github.com/WayfarerLabs/agentworks/commit/e92bb4bb76ac9161e3d59224377d68f4ad337fac))
* **secrets:** thread env through vm provisioning runners (Phase 6.3b) ([0e2ef33](https://github.com/WayfarerLabs/agentworks/commit/0e2ef334c4ca612c313a360ed830583b77c26fca))
* **sessions:** create agent-mode tmux sessions via direct agent SSH ([389141f](https://github.com/WayfarerLabs/agentworks/commit/389141f5f5a14549b7db8541a1f33144a0fe97ca))
* **ssh:** add agent_exec_target ExecTarget builder ([8452262](https://github.com/WayfarerLabs/agentworks/commit/8452262e0c985301a81dc12574cb165d2d3ba135))
* **vm:** expose provisioner shell via 'vm shell --provisioner' ([f2ee07f](https://github.com/WayfarerLabs/agentworks/commit/f2ee07f9b91fb2a2e3d18726f0ead6963552261e))
* **vms:** apply VM hardening at vm create + vm reinit ([81b6dcf](https://github.com/WayfarerLabs/agentworks/commit/81b6dcf235e382b6b6ce4ce2b91994d8c1ee28a5))
* **vms:** deploy VM-side env-and-secrets fragments (Phase 4) ([61238b0](https://github.com/WayfarerLabs/agentworks/commit/61238b01e2d6c32be205064e1c90d815d8335a1b))
* **vms:** detect tailscaled DNS latch and abort phase B with heal hint ([3b289c8](https://github.com/WayfarerLabs/agentworks/commit/3b289c8287a6782dafe083c2b77dc0457fb5ea8f))


### Bug Fixes

* **agents:** always write the agent's ~/.agentworks-rc.sh ([4c8f602](https://github.com/WayfarerLabs/agentworks/commit/4c8f602c8b3d81f7bab0bb89489142928a54c01a))
* **agents:** always write the agent's ~/.agentworks-rc.sh ([0f10e9c](https://github.com/WayfarerLabs/agentworks/commit/0f10e9c6e2c938db5d2d6f838060f51e586e1a9b))
* **agents:** rename stale ExecTarget annotation to Transport ([cd78049](https://github.com/WayfarerLabs/agentworks/commit/cd78049ceabd808909f2c5c4fc73c77b84c31847))
* **agents:** rename stale ExecTarget annotation to Transport ([86b0e89](https://github.com/WayfarerLabs/agentworks/commit/86b0e89cbf9a7611b85e42c4d0098aa35f534be9))
* **agents:** stop overwriting ~/.zshrc with a hardcoded PS1 ([c79a916](https://github.com/WayfarerLabs/agentworks/commit/c79a91623ad9ff2efc42d9b3ddf26c78022d3e71))
* **agents:** wrap claude/dotfiles commands in login shell for agent PATH ([0fa1cd5](https://github.com/WayfarerLabs/agentworks/commit/0fa1cd55fc756a27aee7cb77edbceeaaf617a50f))
* **agents:** wrap mise install/prune in login shell too ([aace97d](https://github.com/WayfarerLabs/agentworks/commit/aace97d2775d12afb8dd1690e5f191be7d059f10))
* **doctor:** simplify secret preview, honor prompt opt-out ([ba1f583](https://github.com/WayfarerLabs/agentworks/commit/ba1f5837e76cd85113ba9acb61ab4ac2777dc5a6))
* **env:** doctor.py legacy-aware credential check + both-set note + removal-timeline doc ([101c645](https://github.com/WayfarerLabs/agentworks/commit/101c6450039e56f685bc5023163d03329dce5664))
* **initializer:** identity-profile zsh mirror on fresh VMs ([c0cbd27](https://github.com/WayfarerLabs/agentworks/commit/c0cbd278588538dfedec0deb1561a6325cca4b6e))
* **logging:** route operation tracebacks to the per-op log ([bb7ea7e](https://github.com/WayfarerLabs/agentworks/commit/bb7ea7e3f2472f6a268bc77cb0b7f1aaf5c0ce87))
* **logging:** route operation tracebacks to the per-op log ([ec1ab02](https://github.com/WayfarerLabs/agentworks/commit/ec1ab02467e4e459210bf1dafe4f1b464115c5ba))
* **secrets:** PromptSource must respect backend_mappings.prompt=false ([bedb2ee](https://github.com/WayfarerLabs/agentworks/commit/bedb2ee6eb1655c9b0fd4ec651177bcfbbcabae0))
* **ssh:** coalesce SetEnv pairs into one -o argument ([94f54f8](https://github.com/WayfarerLabs/agentworks/commit/94f54f87364fc9942979ea86f313f05ed77a615a))
* **ssh:** dispatch interactive() across non-SSH transports ([3aa48a8](https://github.com/WayfarerLabs/agentworks/commit/3aa48a8dccd33e1596b5fbd60a83858b8fbd02a6))
* **ssh:** wrap remote-lima interactive in login shell for PATH ([3e4b83c](https://github.com/WayfarerLabs/agentworks/commit/3e4b83ce2450a07eef826ef38580d32dcbc44251))
* **transports:** default mid-create identity_file to operator key ([3b84132](https://github.com/WayfarerLabs/agentworks/commit/3b8413291240904c2463aad87e9645982c7921d3))
* **vm:** auto-attach/detach Azure public IP for 'vm shell --provisioner' ([a1621f9](https://github.com/WayfarerLabs/agentworks/commit/a1621f92fe7370502bdb71da96e802c1a0d15fe0))
* **vm:** point Proxmox provisioner-shell users at web UI serial console ([31d9045](https://github.com/WayfarerLabs/agentworks/commit/31d90458848a6341ee4690b309d7b148e2ed36bc))
* **vms:** announce DNS check before the lookup pauses ([f358898](https://github.com/WayfarerLabs/agentworks/commit/f3588986c3b6cefca8e6dc0701b9e010b7e9ff85))
* **vms:** order tailscaled after systemd-resolved to fix DNS race ([905d00a](https://github.com/WayfarerLabs/agentworks/commit/905d00a73087a0aa0c6fee385801ab40a2e2666b))
* **vms:** restore tailscale_host guard on exec_vm + round-2 review nits ([59c7d9a](https://github.com/WayfarerLabs/agentworks/commit/59c7d9a9cd47a76781ec6c140fbd72d53ea16948))
* **vms:** tailscaled DNS race fix and vm-shell provisioner flag ([dc147f8](https://github.com/WayfarerLabs/agentworks/commit/dc147f8a8d383eb0487051539cd492b896ea6805))
* **vms:** warn that heal kills SSH session over Tailscale ([8fb56b4](https://github.com/WayfarerLabs/agentworks/commit/8fb56b438ffee2140c74706d4cb5b33e7a48a24c))
* **vm:** warn instead of block on failed-init for 'vm shell' ([c84adff](https://github.com/WayfarerLabs/agentworks/commit/c84adfffd0b53e6bd012f5c0fc41401376af4434))


### Documentation

* address Copilot feedback on PR [#107](https://github.com/WayfarerLabs/agentworks/issues/107) (proper noun, EDITOR/VISUAL, doctor scope, tmux detach hint) ([b4ed925](https://github.com/WayfarerLabs/agentworks/commit/b4ed925beb62cccbcb732dc4244d5358cdd4a3f3))
* **env:** document env + secrets in sample config and READMEs (Phase 5) ([adc32d7](https://github.com/WayfarerLabs/agentworks/commit/adc32d71b43499bebcb2328c6b73a3f9317607a0))
* move walkthrough to cli/, collapse top-level Tmux subsections ([34dbcc2](https://github.com/WayfarerLabs/agentworks/commit/34dbcc2edd52520941805256a695d8eaa9311a4d))
* rename remaining env_var references to env-var ([7ec1af8](https://github.com/WayfarerLabs/agentworks/commit/7ec1af86bb3ad528da2fa13772910cbbf4976542))
* rewrite tmux detach hint to not overpromise on prefix override ([343f729](https://github.com/WayfarerLabs/agentworks/commit/343f72959f4dd7c92c97d9e89486bf01900091ec))
* **sample-config:** #toml comment convention for uncomment-in-place ([04d6803](https://github.com/WayfarerLabs/agentworks/commit/04d6803478f7988929643bf297215809da943f1d))
* **sample-config:** inline env tables with resources, lift secrets up ([06c1c61](https://github.com/WayfarerLabs/agentworks/commit/06c1c61a50993904880141a14c5e330744db327e))
* **sdd:** address phase-7 review (tradeoffs, sync-ssh-config, SSH-alias placement) ([8e1c9bd](https://github.com/WayfarerLabs/agentworks/commit/8e1c9bd9d7da3e99fdd891a3b8e85d3ab09b29d8))
* **sdd:** direct-user-ssh-access SDD ([ef1281f](https://github.com/WayfarerLabs/agentworks/commit/ef1281fb3ed1df7bf37f0eeb7252d3a9515c76d4))
* **sdd:** drop stale nerftools references from env-and-secrets SDD ([c2b9fc4](https://github.com/WayfarerLabs/agentworks/commit/c2b9fc469bfc487c9ef90c0de961c3841590fd56))
* **sdd:** lock env-and-secrets SDD ([672b7fa](https://github.com/WayfarerLabs/agentworks/commit/672b7fa953f4815138c50da0f66654caaee5d17c))
* **sdd:** phase 7 deliverables (two ADR drafts + cli/README SSH alias surface) ([c984705](https://github.com/WayfarerLabs/agentworks/commit/c984705546e8a029d8cca916f0231562c0c1c21b))
* **secrets:** clarify when PromptSource opt-out adds value ([6bc31bf](https://github.com/WayfarerLabs/agentworks/commit/6bc31bf8a14c01026aa1904f5d8dd7111fc2b92c))
* **secrets:** tighten _agent_secret_targets docstring (Phase 6.4 polish) ([5d6b9e2](https://github.com/WayfarerLabs/agentworks/commit/5d6b9e27e3f35a4216cbebf350a2ee866d50b4ae))
* tighten READMEs to project-vs-CLI split ([2021699](https://github.com/WayfarerLabs/agentworks/commit/2021699f4f09ec7fab9cdd51eb829e960df0c851))
* tighten tmux detach hint to two lines ([4b549ce](https://github.com/WayfarerLabs/agentworks/commit/4b549ce2f810e7c1f13ef8ea58616b17e4e22aef))

## [0.6.0](https://github.com/WayfarerLabs/agentworks/compare/v0.5.0...v0.6.0) (2026-06-06)


### Features

* **console:** aw-session-vertical layout + focus session pane on build ([6932505](https://github.com/WayfarerLabs/agentworks/commit/6932505f78d821d1ec2ddd45cc37d74f1cedccb5))
* **console:** aw-session-vertical layout + focus session pane on build ([aa8270c](https://github.com/WayfarerLabs/agentworks/commit/aa8270cdf31df6512e95c450606056f48a91202d))
* **vms:** wrap every VM-touching command in keep_vm_active ([8fa8e46](https://github.com/WayfarerLabs/agentworks/commit/8fa8e4600abc125d6f3e1fefc36202336de9c306))
* **wsl2:** bind keepalive subprocess to Win32 Job Object for orphan-proof cleanup ([08a4833](https://github.com/WayfarerLabs/agentworks/commit/08a4833481ce2146bc784cdfd83baece39b62542))
* **wsl2:** surface idle-shutdown prevention enter/exit on the keepalive ([f41e926](https://github.com/WayfarerLabs/agentworks/commit/f41e9263976b0267f2cbe1b400177a6dbfe8d937))


### Bug Fixes

* address Copilot review on PR [#95](https://github.com/WayfarerLabs/agentworks/issues/95) ([e45322d](https://github.com/WayfarerLabs/agentworks/commit/e45322db28b4ae9b0043699efcbbf84e4782dcc7))
* **ci:** make WSL2 keepalive code portable to the Linux CI runner ([9de3776](https://github.com/WayfarerLabs/agentworks/commit/9de377623c3207cc13330543394b3874dfeadf23))
* **ci:** satisfy lint-files and ruff on the WSL2 branch ([482646d](https://github.com/WayfarerLabs/agentworks/commit/482646dd42b7cd0d002ca2c4d836afe1bf2e90d4))
* **console:** focus session pane on restore-session no-op path too ([78dad70](https://github.com/WayfarerLabs/agentworks/commit/78dad70c7ea3905eb1ffe338011b9423c078a65e))
* **console:** hand-computed tmux layout string for exact aw-session-vertical geometry ([014613b](https://github.com/WayfarerLabs/agentworks/commit/014613ba058f4c30a8d48257eb7f00f7176209fc))
* **console:** pane-index sort + silent single-pane no-op + doc fixes ([b14ce2c](https://github.com/WayfarerLabs/agentworks/commit/b14ce2cd781733f72accf04c8e89d1e5eaf721aa))
* **wsl2:** address agentworks-reviewer feedback on PR [#95](https://github.com/WayfarerLabs/agentworks/issues/95) ([65c66cc](https://github.com/WayfarerLabs/agentworks/commit/65c66cc1b560ed660b56fa59b21fcf4c80003189))
* **wsl2:** close keepalive subprocess stderr PIPE on both exit paths ([4271772](https://github.com/WayfarerLabs/agentworks/commit/42717727e0940a043eb457383acfadf7a7c3613b))
* **wsl2:** rehabilitate broken provisioning and add platform-wide keepalive ([177edff](https://github.com/WayfarerLabs/agentworks/commit/177edffc56fa38ccb3c62b6f2e1379707dba966c))
* **wsl2:** tolerate already-dead keepalive subprocess + drop redundant local import ([67cc239](https://github.com/WayfarerLabs/agentworks/commit/67cc239ef3fbd2888ea498f6610d357f289837a3))


### Documentation

* **console:** clarify multi_console_layout module docstring re Config dep ([6031039](https://github.com/WayfarerLabs/agentworks/commit/6031039b95f08bb55bddab211a4a72cc33c8acb5))

## [0.5.0](https://github.com/WayfarerLabs/agentworks/compare/v0.4.0...v0.5.0) (2026-06-05)


### Features

* **cli:** add --admin filter to session list (mutex with --agent) ([ed8a48c](https://github.com/WayfarerLabs/agentworks/commit/ed8a48c1358700e65b218aedfb3cacb1cdae529e))
* **cli:** comma-separated multi-value filters on every list command ([b57a59b](https://github.com/WayfarerLabs/agentworks/commit/b57a59bbd5f3d0727bfc97428f5d36aa6563d6a1))
* **cli:** consistent filter flags on list commands + vm-host remove --yes ([a050eb0](https://github.com/WayfarerLabs/agentworks/commit/a050eb0281a118c48d25b08af980c3bd43e7297a))
* **cli:** consistent filter flags on list commands + vm-host remove --yes ([148a92b](https://github.com/WayfarerLabs/agentworks/commit/148a92b346b6b4e5c16d4128c1b4d96ad1977673))
* **console:** add reorder-sessions command + pluralize variadic verbs ([ebb5b0d](https://github.com/WayfarerLabs/agentworks/commit/ebb5b0d3c7abdf57c34270e657ca06c0dc557f49))
* **console:** add reorder-sessions command and pluralize variadic verbs ([ea677d2](https://github.com/WayfarerLabs/agentworks/commit/ea677d2d8a186ca991f34069f5c840a2cc8eabfc))


### Bug Fixes

* **cli:** address Copilot review feedback on PR [#90](https://github.com/WayfarerLabs/agentworks/issues/90) ([73c8305](https://github.com/WayfarerLabs/agentworks/commit/73c83058565102a4cae6fdf42ba80dfaa5a9b415))
* **completion:** drop _agw symlink so zsh autoloads completions for the agw alias ([71bc0db](https://github.com/WayfarerLabs/agentworks/commit/71bc0db25718ff475770c69e6116b3f363dd8aa0))
* **completion:** drop _agw symlink so zsh autoloads completions for the agw alias ([4d889fc](https://github.com/WayfarerLabs/agentworks/commit/4d889fcbb26f44219fedb93c4abce7cbb543c016))
* **console:** allow legacy 'ws--agent' session names when referenced in console specs ([74ce187](https://github.com/WayfarerLabs/agentworks/commit/74ce187d59e7604e3e34ce4c82bdace4921d246d))
* **console:** allow legacy 'ws--agent' session names when referenced in console specs ([62a9ab6](https://github.com/WayfarerLabs/agentworks/commit/62a9ab63287f664f10b6589f15c2a0093903be66))
* **console:** clean up tmux windows when member sessions are deleted ([9d31938](https://github.com/WayfarerLabs/agentworks/commit/9d31938dc0cafede4be2288e2193b61ea2431750))
* **console:** clean up tmux windows when member sessions are deleted ([482b482](https://github.com/WayfarerLabs/agentworks/commit/482b482dd303aad9d0a73e56e4e34d2e17ecc0bb))
* **console:** compact reorder when windows missing + bail on dup names ([73f74b0](https://github.com/WayfarerLabs/agentworks/commit/73f74b00e421fd7ed6d126eb8a4983a6866b8239))
* **console:** rename admin-shell window to --admin-- to prevent session collision ([4811b21](https://github.com/WayfarerLabs/agentworks/commit/4811b210215a6a563caf09df357b28c9b4a53d32))
* **console:** use leading-underscore placeholder so legacy '--' session names cannot collide ([6a18248](https://github.com/WayfarerLabs/agentworks/commit/6a18248822360a00d06cd8743d71f0c5aa223228))
* dont store unused host var ([f577bef](https://github.com/WayfarerLabs/agentworks/commit/f577bef5d0faf8960cb66465ebbbd1ea2cb1ac7a))
* improve comment for case when --force is set ([44f2597](https://github.com/WayfarerLabs/agentworks/commit/44f259734b829099b97b508c4431fa413f930fae))


### Documentation

* address reviewer feedback on PR [#81](https://github.com/WayfarerLabs/agentworks/issues/81) ([c9a8219](https://github.com/WayfarerLabs/agentworks/commit/c9a8219a58e7c34404fec3bc51cf9c541faf07ee))
* **cli:** apply final review polish to README and docstrings ([eb7483e](https://github.com/WayfarerLabs/agentworks/commit/eb7483eba9828ab2021ebf14e69b43bba2897be7))
* **cli:** fix _helpers.py docstring to use the current function names ([2a5a0ad](https://github.com/WayfarerLabs/agentworks/commit/2a5a0ad2f8f09cda8b351c4df7c7f00a52db5ce9))
* embrace agw as the everyday command across all operator-facing output ([c7e8f5a](https://github.com/WayfarerLabs/agentworks/commit/c7e8f5ad0c5adfaf5590c333dd571dab7c9d7ca3))
* embrace agw as the everyday command across all operator-facing output ([ccc1844](https://github.com/WayfarerLabs/agentworks/commit/ccc1844d948385d610bd15e9241e1c475454a03c))
* split project framing to top-level README; add dependabot config ([35f8556](https://github.com/WayfarerLabs/agentworks/commit/35f8556f583415b65cd76803ca85e822016a4c68))
* split project framing to top-level README; add dependabot config ([9ea91a1](https://github.com/WayfarerLabs/agentworks/commit/9ea91a1a088b9bfd54273517b3edf78c5c72ade2))
* sweep three more operator-facing agentworks-&gt;agw misses ([6e1c008](https://github.com/WayfarerLabs/agentworks/commit/6e1c0085dd1b4ffea073f2df2adc10657952f761))

## [0.4.0](https://github.com/WayfarerLabs/agentworks/compare/v0.3.0...v0.4.0) (2026-06-01)


### Features

* **console:** configurable layout and restore-session ([73bdf68](https://github.com/WayfarerLabs/agentworks/commit/73bdf681581825c8838398bc291839ddb8cbe82f))
* **console:** configurable layout and restore-session for accidental shell kills ([5d5ae48](https://github.com/WayfarerLabs/agentworks/commit/5d5ae487869ac31bb82bad21f1b9bc191e0aacae))


### Bug Fixes

* **console:** include console name in untagged-pane warnings and check set-option result ([a48adf8](https://github.com/WayfarerLabs/agentworks/commit/a48adf80dfb78bb6264918b55fef1072d5898b10))
* **console:** only mirror swap-pane into local map on success ([7f33652](https://github.com/WayfarerLabs/agentworks/commit/7f336525aa27ef4eedefd0d93c0c9a517e8c1f72))
* **console:** pass console name through _live_best_effort and refine restore-session error messages ([eec0b62](https://github.com/WayfarerLabs/agentworks/commit/eec0b62afb14cd946ccc9234ef19266f5340a6bd))
* **console:** restore-session raises on any partial split/tag failure ([97f72aa](https://github.com/WayfarerLabs/agentworks/commit/97f72aa32c65923ffe43ff844219b3e92ef0976d))
* **console:** shlex-quote cd-failure diagnostic and reword restore-session help ([c0fa16b](https://github.com/WayfarerLabs/agentworks/commit/c0fa16bda5c0de0348a998b27d9e4e5c8b711fb5))
* **console:** validate restore-session tag permutation, allowlist named_console, clean docstring and sample-config ([72d3815](https://github.com/WayfarerLabs/agentworks/commit/72d3815ea7ac6a84b13e8be175f9bc6e99a47d0d))


### Performance Improvements

* **console:** single-pass tag validation, in-memory reorder, warn on missing pane id ([c8f8362](https://github.com/WayfarerLabs/agentworks/commit/c8f8362cb6f07c45744650f5ee579fc8da605696))


### Documentation

* **console:** clarify reinit_workspace docstring on detection vs always-applied steps ([b7e548b](https://github.com/WayfarerLabs/agentworks/commit/b7e548bcf3396f3fa339551c0b93485209a20890))

## [0.3.0](https://github.com/WayfarerLabs/agentworks/compare/v0.2.1...v0.3.0) (2026-06-01)


### ⚠ BREAKING CHANGES

* split completion command into show/install with shell autodetection
* drop local workspaces; all workspaces are VM-scoped

### Features

* **cli:** add 'aw console' command group ([dc833bd](https://github.com/WayfarerLabs/agentworks/commit/dc833bdc55ee02bb8e36c24a5e0b08fb91bdd0e6))
* **cli:** Ctrl-C triggers per-op rollback; clean SIGINT exit ([0648b16](https://github.com/WayfarerLabs/agentworks/commit/0648b16f9d98c686c63a59eb1b2cac2cad9f8625))
* **cli:** Ctrl-C triggers per-op rollback; clean SIGINT exit ([03ab4d0](https://github.com/WayfarerLabs/agentworks/commit/03ab4d0cf7ea4a6a7287443e6e79af6b8b97242c))
* **cli:** ship 'agw' as a short-name alias for the agentworks binary ([c99c044](https://github.com/WayfarerLabs/agentworks/commit/c99c044ed0073308cc427aaa13f3cb31b82567f5))
* **completions:** wire console commands for zsh/bash/powershell ([6181cb7](https://github.com/WayfarerLabs/agentworks/commit/6181cb751cc633333eac39b7e10d802507ef313c))
* **consoles:** add --add-admin-shell flag for legacy vm-console behavior ([f337f38](https://github.com/WayfarerLabs/agentworks/commit/f337f38eba60b7dea78c315dcddf4e01f82940a4))
* **consoles:** add 'Waiting for session to restart...' status line ([8fc20a7](https://github.com/WayfarerLabs/agentworks/commit/8fc20a7bdbac58f1894e301688f7dbd82b7249b4))
* **consoles:** announce attach/build/rebuild path in console attach ([17d14aa](https://github.com/WayfarerLabs/agentworks/commit/17d14aa26451aa49ec5f7e592a8835c1d0c1c5d4))
* **consoles:** hold windows open indefinitely; silent poll with banner when session is down ([10c002c](https://github.com/WayfarerLabs/agentworks/commit/10c002c410646ebe97f678f824eec69c64c92339))
* **consoles:** infer --vm from sessions, add --all-running, fix variadic positional completions ([11c5742](https://github.com/WayfarerLabs/agentworks/commit/11c574210f00aed8e67ddef6ff91063dd46d9d5b))
* **consoles:** infer --vm from sessions, add --all-running, fix variadic positional completions ([6bf8308](https://github.com/WayfarerLabs/agentworks/commit/6bf8308f467f5359b23a748d0454d9de56287c43))
* **consoles:** show 'Waiting for session to restart...' after exit; use 'exited' ([780373b](https://github.com/WayfarerLabs/agentworks/commit/780373b6fe2e39a319c24a6f0bf6c61e73d14ca9))
* **consoles:** tmux orchestration with shell panes and live sync ([1ebc1b1](https://github.com/WayfarerLabs/agentworks/commit/1ebc1b19d27714bdbfc39eec1951ee8d460c7cd8))
* **db:** add consoles and console_sessions tables ([f255397](https://github.com/WayfarerLabs/agentworks/commit/f255397310f4e92cb96c82383a8c75baa211dfe0))
* named consoles with curated session lists ([d7a36c2](https://github.com/WayfarerLabs/agentworks/commit/d7a36c2d8d37fef835deb62f791794c690c26035))
* **sessions:** add multi_console core orchestration ([a0adfc8](https://github.com/WayfarerLabs/agentworks/commit/a0adfc8dbfea7485639b5fcdb34cdd68ddc8ecee))
* ship 'agw' as a short-name alias for the agentworks CLI ([32be51a](https://github.com/WayfarerLabs/agentworks/commit/32be51a29e9d34551aa45650b83522ef810d0096))
* support creating a new agent as part of session create ([f50b7a8](https://github.com/WayfarerLabs/agentworks/commit/f50b7a8b572199306532c75ac9a0530dd028c467))
* support creating a new agent as part of session create ([7502755](https://github.com/WayfarerLabs/agentworks/commit/7502755e72d345a664d7415214166453bd9db52b))


### Bug Fixes

* _rehome_partial_state_hint mentions partial-copy possibility ([d31e55a](https://github.com/WayfarerLabs/agentworks/commit/d31e55af665e4b7fff44ff4188926e0260887e62))
* accurate install path and dot-source wording in powershell script header ([cf8fa14](https://github.com/WayfarerLabs/agentworks/commit/cf8fa14b19d95b447b60bdef7a2f1773bda42524))
* clean up agent grants for local workspaces in migration 26 and drop now-dead defensive code ([78b2254](https://github.com/WayfarerLabs/agentworks/commit/78b225420692174276875c22fbbaf5b57b6264e4))
* **completions:** symlink bash completion under 'agw' so lazy-loading works ([9b32c82](https://github.com/WayfarerLabs/agentworks/commit/9b32c8293bb3d5284d82dabea1ab2b1ff32b58c9))
* **consoles:** detect probe failure on --all-running; update help/docstring ([b411955](https://github.com/WayfarerLabs/agentworks/commit/b411955c05425530fe746c925bf384d0ffb6a896))
* **consoles:** drop auto admin-shell window from named consoles ([44d9f37](https://github.com/WayfarerLabs/agentworks/commit/44d9f373fa130d2be2d74808f25eb7f57bb478c0))
* **consoles:** make placeholder window name collision-proof; warn on list-windows failure ([6d387e1](https://github.com/WayfarerLabs/agentworks/commit/6d387e1931fbd8bc3a0587caca1c4ff9f90d9f0c))
* **consoles:** retry attach loop with ~10s grace to survive session restart (closes [#51](https://github.com/WayfarerLabs/agentworks/issues/51)) ([98f4354](https://github.com/WayfarerLabs/agentworks/commit/98f43544b04c361cfbc3f17ac4eea16556f6e431))
* cspell -- Americanize 'normalises'/'Recognises' and allow 'delenv'/'autodetection' ([3432f7d](https://github.com/WayfarerLabs/agentworks/commit/3432f7db1578424be986076d31b3de66024ef856))
* point grant-recovery hints at the real CLI command ([a2c8189](https://github.com/WayfarerLabs/agentworks/commit/a2c81890f1fa87e149ba1b0c49f2a088643fd025))
* revert grant-all DB grant on Ctrl-C during group add ([cb7f15b](https://github.com/WayfarerLabs/agentworks/commit/cb7f15bde65c331a65b44144d85f020743be25c5))
* revert grant-all DB grant on Ctrl-C during the insert too ([1f52b5b](https://github.com/WayfarerLabs/agentworks/commit/1f52b5b6199009cbc47f436e7e7e6f96054c02fc))
* route group membership through stored linux_group, add migration 22 test ([d0f8dbb](https://github.com/WayfarerLabs/agentworks/commit/d0f8dbbcb80fd53c2495183a0c1542824ca434e7))
* **sessions:** stop creating duplicate console windows on restart; deprecate 'aw vm console' ([1874426](https://github.com/WayfarerLabs/agentworks/commit/18744269a34120568bd3d8aa1572db5cbf758f2c))
* surface --shell hint in doctor and call PowerShell wiring a dot-source line ([e3e1672](https://github.com/WayfarerLabs/agentworks/commit/e3e167270db22f8894cf9e45ff1c231ff4093351))


### Documentation

* **consoles:** clarify --vm selection matches existing CLI conventions ([8940709](https://github.com/WayfarerLabs/agentworks/commit/8940709138ad4f27a9ab2ea0309fd1923541f653))
* **consoles:** de-emphasize --vm in primary examples (auto-detected) ([d97e99a](https://github.com/WayfarerLabs/agentworks/commit/d97e99ac453512455f5c3e66fde0b8d3af262d43))
* **consoles:** soften restart comment and surface deprecation in vm --help ([b658c46](https://github.com/WayfarerLabs/agentworks/commit/b658c46b1a3b6c4c678c10061002e51ce96a162f))
* distinguish domain-error vs unexpected-error paths in --debug section ([065801e](https://github.com/WayfarerLabs/agentworks/commit/065801e33b55420080149a5ea67de03754d3d71f))
* name-positional examples in Getting Started and VM command table ([27fe300](https://github.com/WayfarerLabs/agentworks/commit/27fe3009cf43b9743f5bc84ba5adebf798e3c294))


### Code Refactoring

* drop local workspaces; all workspaces are VM-scoped ([e6236e6](https://github.com/WayfarerLabs/agentworks/commit/e6236e6c2969cd56efc9bd3cde35bfc37eceb9fc))
* split completion command into show/install with shell autodetection ([a6d1af4](https://github.com/WayfarerLabs/agentworks/commit/a6d1af4d8bfac4973765f99040f190fcc24dd9fc))

## [0.2.1](https://github.com/WayfarerLabs/agentworks/compare/v0.2.0...v0.2.1) (2026-05-27)


### Bug Fixes

* rename PyPI distribution to agentworks-cli ([3461823](https://github.com/WayfarerLabs/agentworks/commit/3461823a7f11d04fcdf1fd86dce76d6894659014))
* rename PyPI distribution to agentworks-cli ([8b4e0a9](https://github.com/WayfarerLabs/agentworks/commit/8b4e0a90808b5e7421e71d7fc9e52e95470daff9))

## [0.2.0](https://github.com/WayfarerLabs/agentworks/compare/v0.1.0...v0.2.0) (2026-05-27)


### Features

* add --no-status flag to task list for fast completions ([d025717](https://github.com/WayfarerLabs/agentworks/commit/d025717bdf9a2ef074850034a2ae463b27f82a85))
* add (mostly idempotent) agent reinit command to cli ([3c62062](https://github.com/WayfarerLabs/agentworks/commit/3c62062f7b0b4d57f922940e97bbdc64e201de17))
* add a proper claude plugin option for installing nerf tools ([b35b733](https://github.com/WayfarerLabs/agentworks/commit/b35b7338ac9891108fee017e3f91a8b28133e032))
* add agent exec command ([17dad70](https://github.com/WayfarerLabs/agentworks/commit/17dad70aaebb5fed0cff82a649d96792add803ac))
* add agent exec command for non-interactive remote execution as agent user ([1dabed9](https://github.com/WayfarerLabs/agentworks/commit/1dabed9d00773c9158af2317b033ae34b90c22be))
* add agent socket infrastructure and refactor task session creation ([ea95339](https://github.com/WayfarerLabs/agentworks/commit/ea95339e7220dcd17d4bec712a10f010ec1a7838))
* add agent templates ([f24fba6](https://github.com/WayfarerLabs/agentworks/commit/f24fba69e9d398d86fea6336f761676dabc469b6))
* add apt support for getting tenv via cloudsmith ([13678d2](https://github.com/WayfarerLabs/agentworks/commit/13678d2a785d00566a428aafac06ca85abf4c42f))
* add choose, pause, prompt_secret to output handler ([0ea9b28](https://github.com/WayfarerLabs/agentworks/commit/0ea9b28265a4eb3e7d530c5c89b5aff317dbee61))
* add claude code plugin for nerf tools ([6b977bc](https://github.com/WayfarerLabs/agentworks/commit/6b977bceb74d17f7979d386cbc42ec6c811a10f7))
* add claude_install flag and validate marketplace/plugin dependencies ([36dabd5](https://github.com/WayfarerLabs/agentworks/commit/36dabd5b2ea5ff6c8001181589ea61faf97c9969))
* add config edit command ([62cb1c8](https://github.com/WayfarerLabs/agentworks/commit/62cb1c888e43c89e503297166f5d7b1b3589a951))
* add config sync-vscode-workspaces command ([ce70a1a](https://github.com/WayfarerLabs/agentworks/commit/ce70a1a743d5a0f98bb32eef373c2821cb33770a))
* add decoupled warning mechanism with DI and migrate all callsites ([d98184b](https://github.com/WayfarerLabs/agentworks/commit/d98184b15a12207334caffd9fa7fb6409c53e29e))
* add hard timeout to run_detached and set 10min limit for Lima provisioning ([06e92ef](https://github.com/WayfarerLabs/agentworks/commit/06e92ef3f4420f458b3026c16f691e07478c1c9f))
* add INFO status for non-applicable checks, stop warning on missing platforms ([e078dc5](https://github.com/WayfarerLabs/agentworks/commit/e078dc51b9daaf7362aa788e05d7fadc6c210510))
* add liveness infrastructure -- PID checks, health checks, force kill (Phase 2) ([e341eb2](https://github.com/WayfarerLabs/agentworks/commit/e341eb213fd01c69eae537cd78d2a7da59b1ceb2))
* add mise support ([89ad43f](https://github.com/WayfarerLabs/agentworks/commit/89ad43f9d797e176fc41174e598f7f81d749b0a0))
* add nerf-specific env vars when nerf is installed ([78228ad](https://github.com/WayfarerLabs/agentworks/commit/78228adb8c6dbfe433b379f66b9c9dacc46ff786))
* add output.confirm for presentation-agnostic yes/no prompts ([f4fcef9](https://github.com/WayfarerLabs/agentworks/commit/f4fcef96d9399bdf8918e8216450f33eac7683bc))
* add output.prompt for string input collection ([a3223e4](https://github.com/WayfarerLabs/agentworks/commit/a3223e439f14b18126b346ae48804aa86df884b5))
* add output.warn DI mechanism and migrate all warning callsites ([339ad79](https://github.com/WayfarerLabs/agentworks/commit/339ad7949b88aa621a2dc8bcc9ba25baa9944631))
* add Proxmox VM provisioner ([4351ed1](https://github.com/WayfarerLabs/agentworks/commit/4351ed1924c5edf313be62d52c356f90eb633530))
* add Proxmox VM provisioner ([fa0b306](https://github.com/WayfarerLabs/agentworks/commit/fa0b306b75022af3db9d21d2a516bf726a69213c))
* add repo support for dotfiles ([d810535](https://github.com/WayfarerLabs/agentworks/commit/d81053599113dfe53159d7aedf63f282b764b0a7))
* add run_new method with sudo and tty parameters ([6a8309f](https://github.com/WayfarerLabs/agentworks/commit/6a8309f5b0fa4ca456cb37e54ce65f251c436c33))
* add session repair command for PID recovery (Phase 4) ([22f4404](https://github.com/WayfarerLabs/agentworks/commit/22f4404ca9743d379ef249e6a51fe7275b9b1eb7))
* add session restart-all command ([25e954e](https://github.com/WayfarerLabs/agentworks/commit/25e954e88e838bfb8a472ba1bc9ed24b0f297fd5))
* add ssh logging to lima provisioning ([f254894](https://github.com/WayfarerLabs/agentworks/commit/f2548943d2b9788111dbe2d0334d2822f64bbd94))
* add stale socket cleanup on vm reinit and agent reinit ([859318b](https://github.com/WayfarerLabs/agentworks/commit/859318bc00871a4d7f931e3ffb8d042c2c34a9a8))
* add starship user installer to catalog ([8b52275](https://github.com/WayfarerLabs/agentworks/commit/8b522755f4c0fe32cdbb37b2217d68a7d465afd1))
* add tasks ([61a9aa0](https://github.com/WayfarerLabs/agentworks/commit/61a9aa09483fe207b0ad8887b4327d30e8e8f4a8))
* add use-nerf-commands rule to nerf install ([1990fe8](https://github.com/WayfarerLabs/agentworks/commit/1990fe8ec0cb74aeed1102e857464936a4d93ce5))
* add uv user installer to catalog ([0803283](https://github.com/WayfarerLabs/agentworks/commit/080328375c29119c1ddd1f6c99309d16286ad97c))
* add vm backup command ([ad789ed](https://github.com/WayfarerLabs/agentworks/commit/ad789ed8fe5568808e297b1420a9f50c91799126))
* add vm exec command ([8d4b816](https://github.com/WayfarerLabs/agentworks/commit/8d4b816304a6c126c1dd3dd7dcf4d1724bee9e66))
* add vm exec command for non-interactive remote execution ([6cc26d5](https://github.com/WayfarerLabs/agentworks/commit/6cc26d51f9ea54c139569e9a3fce45549de2b313))
* add vm port-forward to cli ([db8e571](https://github.com/WayfarerLabs/agentworks/commit/db8e57168f82467b49f3642999dbafa9fcd5399d))
* add vm rekey command for switching Tailscale accounts ([bd8f1f1](https://github.com/WayfarerLabs/agentworks/commit/bd8f1f132cfa5b06f770c87926bcbe62e837850a))
* add warnings fixture for tests, migrate config.py to output.warn ([1a6fe15](https://github.com/WayfarerLabs/agentworks/commit/1a6fe153c9523812a95f0aa3c41bd3ad41a03282))
* add workspace and task describe commands ([558d1a9](https://github.com/WayfarerLabs/agentworks/commit/558d1a9459699c6371038d400c0e6ec733b77cce))
* add workspace rehome command to move on vm filesystem ([2295873](https://github.com/WayfarerLabs/agentworks/commit/229587311726b61dc8e0640de1ca7c648bd26c2f))
* align workspace shell/console with vm approach ([accf0f0](https://github.com/WayfarerLabs/agentworks/commit/accf0f0133cf85837f76cc7530d7cf976ba69633))
* allow creating workspace with task ([38c908c](https://github.com/WayfarerLabs/agentworks/commit/38c908c9b08ec2d5fbb1e5ab46045a384d1da190))
* batch stop/restart (--all, --all-stopped) with --vm/--workspace filters ([324d7ba](https://github.com/WayfarerLabs/agentworks/commit/324d7ba3058a981210f7949a14b431e2aa9f6237))
* Claude Code marketplace and plugin support in templates ([d82573a](https://github.com/WayfarerLabs/agentworks/commit/d82573ad53d4b5e7e5b81b2d4cdd6b9784a9d79e))
* clean up vm handling of agents and tasks ([fec6506](https://github.com/WayfarerLabs/agentworks/commit/fec65062bb97725d02bd1cf6d61bbca748a0295e))
* **cli:** add comment above Include directive in SSH config ([5441d33](https://github.com/WayfarerLabs/agentworks/commit/5441d337bd75732ba5ee5e5ba4b83a8fc66b2a5f))
* **cli:** add config sync-ssh-config command to rebuild SSH config on demand ([dd9b615](https://github.com/WayfarerLabs/agentworks/commit/dd9b615bd3f8158774d85165b162433c5ff8ab26))
* **cli:** add test field to install commands for skip-if-installed ([0255c45](https://github.com/WayfarerLabs/agentworks/commit/0255c458e4731735da38a9d92e6186bee3c3680b))
* **cli:** add test field to install commands for skip-if-installed checks ([47dab73](https://github.com/WayfarerLabs/agentworks/commit/47dab73546d6e1edfde0c4cc53e299eb05437059))
* **cli:** integrate nerf tools into VM init via config ([dfb26fd](https://github.com/WayfarerLabs/agentworks/commit/dfb26fdb563dac4920dada2b1d5298f1931483d3))
* **cli:** manage SSH config via config.d with configurable host prefix ([14a2880](https://github.com/WayfarerLabs/agentworks/commit/14a28800609c10473daea86122f27f5ec1098bcd))
* **cli:** move init to config init, add config sample ([88b9484](https://github.com/WayfarerLabs/agentworks/commit/88b94843d64c4b2345c3e85ec615f13de762ef9e))
* **cli:** move init to config init, add config sample ([96fad41](https://github.com/WayfarerLabs/agentworks/commit/96fad4187cb065d8c814dec5e5efed0b6ad766d4))
* **cli:** replace test with test_exec/test_file/test_dir, add fnm and unzip ([6f38492](https://github.com/WayfarerLabs/agentworks/commit/6f3849262bbd8890898079d691fd7c56b4fc613f))
* **cli:** replace test with test_exec/test_file/test_dir, add fnm and unzip ([968e471](https://github.com/WayfarerLabs/agentworks/commit/968e471134c6031d063c8b440990891c61ceeecb))
* **cli:** resilient provisioning with nohup detached execution ([6fe4cef](https://github.com/WayfarerLabs/agentworks/commit/6fe4cef516d93e6bb93bcf37b2382a82ca5c4b84))
* **cli:** resilient provisioning with nohup detached execution ([d9f06b3](https://github.com/WayfarerLabs/agentworks/commit/d9f06b353e542453bbd586e3c9993c15081b16e5))
* complete agents ([42f4e12](https://github.com/WayfarerLabs/agentworks/commit/42f4e12703bbf046166e371df7d874fb01f3bca3))
* default workspaces to /opt/agentworks with config option ([3bbc042](https://github.com/WayfarerLabs/agentworks/commit/3bbc042f67dfe980741b45ffb4acaa006d504098))
* detach Azure public IP after provisioning and poll for Tailscale stability ([0761ad9](https://github.com/WayfarerLabs/agentworks/commit/0761ad90b37a0e82c37c49c367a8cd544d14a17a))
* ditch rules as plugins don't support them ([03937e4](https://github.com/WayfarerLabs/agentworks/commit/03937e40401f187b8e4fad69cac9c7577151568f))
* drop cached status column, add PID column and SessionHealth enum (Phase 1) ([4687276](https://github.com/WayfarerLabs/agentworks/commit/4687276679ecd62f3a48a547f688925b00583ba1))
* enhancements to nerfctl grant capabilities including skill mapping for easy ux ([a2f23f6](https://github.com/WayfarerLabs/agentworks/commit/a2f23f6c2ef0e5f2b81017f96a8b696e23e0ca71))
* ensure logging across all operations ([90cd0c8](https://github.com/WayfarerLabs/agentworks/commit/90cd0c87bd0019b5f092dde6d3a4da528900f4f3))
* force explicit admin vs agent selection for new tasks ([6f899e9](https://github.com/WayfarerLabs/agentworks/commit/6f899e923f340974c0fd87622f1c9ef07fc67852))
* implement optional mise pruning and clarify idempotency ([f0162f7](https://github.com/WayfarerLabs/agentworks/commit/f0162f76c28b8c6306d22f21c6f92c6bc8447d8f))
* implement vm templates (lock og sdd) ([9e4ac61](https://github.com/WayfarerLabs/agentworks/commit/9e4ac6172b48e080bf74360fa395c35b303f04d5))
* improve vm backup with single zstd archive and reliable detached execution ([7b9d72a](https://github.com/WayfarerLabs/agentworks/commit/7b9d72a743a818b6ec6e685d10870b66d79d7ccd))
* improve vm backup with single zstd archive, progress reporting, and reliable detached execution ([21d6849](https://github.com/WayfarerLabs/agentworks/commit/21d6849a7a87f8cf72ab33be1d21083041549a36))
* improve vm describe with live resources ([9643e48](https://github.com/WayfarerLabs/agentworks/commit/9643e4827429f95d310ed5db1b5a4b198e4f3425))
* install nerfctl tools along with nerf commands ([1e6022c](https://github.com/WayfarerLabs/agentworks/commit/1e6022c7bcd13f4177cd82c9bf3c42af770f1230))
* integrate agent socket setup into VM init and agent provisioning ([dbc9399](https://github.com/WayfarerLabs/agentworks/commit/dbc939909cd11a8f191093d0de6420ff4fa7d2e5))
* migrate all session commands to health-based liveness model (Phase 3) ([bd56d71](https://github.com/WayfarerLabs/agentworks/commit/bd56d71fa088c43338fdd2faff7525e78ada4967))
* offer to delete auto-created workspace upon only task deletion ([ffb52c7](https://github.com/WayfarerLabs/agentworks/commit/ffb52c7fd03fabd49ee976bd2ac9b21f99283882))
* Phase 6 -- unified status model (has-session primary, boot_id, session type dispatch) ([4d7024f](https://github.com/WayfarerLabs/agentworks/commit/4d7024f89143f1502cf2368a5da69f5218ac385b))
* protect vm deletions based on tasks ([8f91cdc](https://github.com/WayfarerLabs/agentworks/commit/8f91cdce87925e2a299a03c684d6c91f59e219c0))
* robust ssh logging ([f9b715b](https://github.com/WayfarerLabs/agentworks/commit/f9b715bc915738f895bfe221c3bb2cb3464eb740))
* run agent tmux sessions as the agent user via per-task sockets ([9cc13f7](https://github.com/WayfarerLabs/agentworks/commit/9cc13f7ead4afab90b88a63e0bb3026ae93946dc))
* run dist-upgrade during bootstrap to keep base image current ([81d134b](https://github.com/WayfarerLabs/agentworks/commit/81d134b14ff9b8fdf363c4aac1853525e4ebaccc))
* set consistent VM hostname as &lt;platform&gt;--&lt;vm_name&gt; ([0473f13](https://github.com/WayfarerLabs/agentworks/commit/0473f1380e37c247e91875dee698ca056de641ef))
* show tasks and agents in vm describe ([97f53b4](https://github.com/WayfarerLabs/agentworks/commit/97f53b4965bbba2aefc149a0ce180b707198f1a0))
* support claude code marketplaces and plugins in admin and agent templates ([47f1c93](https://github.com/WayfarerLabs/agentworks/commit/47f1c938fc98e2d0cddbe126b43496d70b854dcf))
* task enhancements and fixes ([6761f82](https://github.com/WayfarerLabs/agentworks/commit/6761f82711d4321adff58565284a087693916c8f))
* task restart impl ([079aacf](https://github.com/WayfarerLabs/agentworks/commit/079aacf7b90722ad23ec2371104d1e3e41664c80))
* thread socket paths through task manager, console, and tmuxinator ([160e70d](https://github.com/WayfarerLabs/agentworks/commit/160e70de68a5c9e59077aa93a00499f82d2c981f))
* unified output module with handler protocol and exception hierarchy ([0c8bd05](https://github.com/WayfarerLabs/agentworks/commit/0c8bd054b4b904cb350132b9a62c05c95c3430ba))
* update nerf skills to reference nerf env vars ([7ce3996](https://github.com/WayfarerLabs/agentworks/commit/7ce3996e51c96f3d9742c1002c35fdf7f746257a))
* upgrade to nerftools 1.0.0 and use default plugin metadata ([4be19d2](https://github.com/WayfarerLabs/agentworks/commit/4be19d22deda4605c938de4eedf394d866ffdc3d))
* use consistent table formatting for workspaces vs tasks ([96530ed](https://github.com/WayfarerLabs/agentworks/commit/96530edaf25ddef6f13a4e89c7609242a2545ce0))
* use native provisioning and add swap support ([c393bd9](https://github.com/WayfarerLabs/agentworks/commit/c393bd9f7ecdbf842ee8569e92a0e42f1b04e211))
* verbose force-kill output (SIGTERM, escalation, socket cleanup) ([ec86990](https://github.com/WayfarerLabs/agentworks/commit/ec86990c5f9a081cbedbdf754cf3ab9a6d05ce53))
* verbose stop output (C-c, grace period, survivors, force-kill escalation) ([48a5ff1](https://github.com/WayfarerLabs/agentworks/commit/48a5ff14c022b8e9209b21966c936cd132e6b1c0))
* vm rekey prints env key detection, add --ignore-env flag ([675c41b](https://github.com/WayfarerLabs/agentworks/commit/675c41b669de7bfbbb8b5528180763344b43fbb0))
* warn about broken/unknown sessions at bottom of session list ([b82e9d0](https://github.com/WayfarerLabs/agentworks/commit/b82e9d0b3c1cf462f6af96b6a671dcb10a235ce2))
* warn when agent task is found on legacy default server ([4d68b2c](https://github.com/WayfarerLabs/agentworks/commit/4d68b2c6482ab45417d4fcbe59da190b8d3fa8db))
* workspace copy ([dde6c28](https://github.com/WayfarerLabs/agentworks/commit/dde6c28596e7b0145e81795d70bd622d374c5d10))
* workspace repair command ([52ab828](https://github.com/WayfarerLabs/agentworks/commit/52ab828a8de57f5bf4037257b2da1ccc89dd12a3))


### Bug Fixes

* add 10-minute timeout to dist-upgrade during bootstrap ([7513a62](https://github.com/WayfarerLabs/agentworks/commit/7513a621f080a2203b9da2fbe9f6303f9125e071))
* add get_warn_handler and restore previous handler in test fixture ([c605c29](https://github.com/WayfarerLabs/agentworks/commit/c605c29a4ceee349af902d2870b448826a8e01c9))
* add indent param to detail, Ctrl-C handling in confirm/prompt_secret ([260a7a3](https://github.com/WayfarerLabs/agentworks/commit/260a7a3b35fce52cf43974d2057ff8cbc3a77e62))
* add logger redaction and IP validation in _join_tailscale ([8dd5223](https://github.com/WayfarerLabs/agentworks/commit/8dd52235b6fa5c83903aad9b107d08e8d1c03507))
* add migration guard for legacy agent sessions without socket_path ([933c35c](https://github.com/WayfarerLabs/agentworks/commit/933c35c642658dd38f875433773f77e900f1b203))
* add SSH non-interactive options to vm exec ([33e8417](https://github.com/WayfarerLabs/agentworks/commit/33e84172b404fa0105aed995004d84610e026f7e))
* add success message for agent git safe.directory setup ([bf3649a](https://github.com/WayfarerLabs/agentworks/commit/bf3649aa0896edb35a15254f5ade60eac9b1b320))
* address 5 PR review items -- error context, EOF handling, progress API ([0065881](https://github.com/WayfarerLabs/agentworks/commit/0065881ddf67ef067cb91259041ea867594596a2))
* address Copilot PR review feedback ([f8442eb](https://github.com/WayfarerLabs/agentworks/commit/f8442ebe59bd4f1238753e7f2dab40ead73b1a7b))
* address Copilot review -- PID parsing, force_kill return, CLI validation, test patterns, rehome ([bee6665](https://github.com/WayfarerLabs/agentworks/commit/bee66657c5253be8bb5749f976141dca6f24ef0c))
* address PR feedback on Proxmox provisioner ([c4955fd](https://github.com/WayfarerLabs/agentworks/commit/c4955fddc07493fef3b29811b45046ee68482e92))
* address PR review - use custom for catalog sources, fix proxmox hasattr, align terminology ([8b208f4](https://github.com/WayfarerLabs/agentworks/commit/8b208f44864425ea6ef8f626ded486c38c2dd812))
* address PR review -- nohup ordering, auth key quoting, IP validation ([95c264d](https://github.com/WayfarerLabs/agentworks/commit/95c264dd7f76d4c1f2150a33a808c9f0d601e3e0))
* address PR review -- remove backward compat, guard division, raise on failure ([6a60510](https://github.com/WayfarerLabs/agentworks/commit/6a605107c5b0cd30d239745751ffbb96cc4170ff))
* address PR review -- robust find -exec, merge split imports ([02fd2ab](https://github.com/WayfarerLabs/agentworks/commit/02fd2abc4b21ad24a9c6ec09089da5c1c4500a89))
* address PR review -- safer return type, broader cspell glob ([8f86d56](https://github.com/WayfarerLabs/agentworks/commit/8f86d56db3db5e685fbf0a9ad093c532d6b30182))
* address PR review -- ValidationError, error context in exceptions, UserAbort on Ctrl-C ([c492952](https://github.com/WayfarerLabs/agentworks/commit/c49295271439d9947cf6eaf162518dbc0c47208d))
* address PR review -- WSL2 support, quiet flag, resilient output read, test ([5eb2b27](https://github.com/WayfarerLabs/agentworks/commit/5eb2b27cb4deaef5a756a164a13f72e4558c9ade))
* address PR review comments - catalog terminology, UserConfig alias, [user] section backward compat ([bca0451](https://github.com/WayfarerLabs/agentworks/commit/bca04519d401444ef2f783a57e9ac28665c3d0ce))
* address PR review feedback from Copilot ([89b0db6](https://github.com/WayfarerLabs/agentworks/commit/89b0db67e2ec5f5c8c65a3f46e3b151ed02cc42c))
* admin-mode health (session-ended vs BROKEN), sudo on tmux cmds, delete UNKNOWN handler, test annotations ([5567a2e](https://github.com/WayfarerLabs/agentworks/commit/5567a2ea8cf4b347e3e28e09fccf8305959fc8a5))
* allow empty message ([9387992](https://github.com/WayfarerLabs/agentworks/commit/9387992977981b335d8766c7b6866295c62128d2))
* allow for retries on tailscale echo test ([0ae2505](https://github.com/WayfarerLabs/agentworks/commit/0ae25052ff24b094f7982c99594b79a6f7ba89d9))
* allow inheriting from undefined default templates ([1fcb257](https://github.com/WayfarerLabs/agentworks/commit/1fcb257675468dfb6050198ba5acdb520a34fdcb))
* always verify SSH connectivity after rekey, not just with --wait-for-share ([48fb445](https://github.com/WayfarerLabs/agentworks/commit/48fb4456e82671bcc4b19fd46c97b51893a37cbd))
* attach logger to ExecTarget in _create_agent_on_vm, add migration tests ([d77dcb3](https://github.com/WayfarerLabs/agentworks/commit/d77dcb30b999ef43e888967bf3e96ffb7d652177))
* avoid redundant stdout.strip() calls in IP validation ([6d1cabf](https://github.com/WayfarerLabs/agentworks/commit/6d1cabfd711dd2fc9d535727efe9079f0b142c3b))
* avoid zsh brace parsing issue in ensure_agent_socket_root ([4f94915](https://github.com/WayfarerLabs/agentworks/commit/4f949154051dd4ace438f494c88c378d51d2f2d2))
* Azure admin_exec_target used stale config.user instead of config.operator ([89ae6ef](https://github.com/WayfarerLabs/agentworks/commit/89ae6ef495e61c67af8baa0355dd65fdb595e622))
* backfill socket_path on restart for migrated sessions ([de0ce3e](https://github.com/WayfarerLabs/agentworks/commit/de0ce3e08904ff07c209a920f1187aa5d70d5386))
* **backup:** address PR review - mktemp staging, kill on interrupt, proxy_jump, archived_paths in manifest, test coverage ([97e11a1](https://github.com/WayfarerLabs/agentworks/commit/97e11a1681e64c3e94ee06809eb009315a14f9ff))
* **backup:** create detached dir as admin so run_detached can scp wrapper script ([e08338d](https://github.com/WayfarerLabs/agentworks/commit/e08338d06d36a07828ca330df1651da676dbb1ca))
* **backup:** secure mktemp -d for run_detached base, rename scp_base_args public, assert success in force_tty test ([3f81ad2](https://github.com/WayfarerLabs/agentworks/commit/3f81ad2d8fbd474627d9fd5051c011c18dd52fc4))
* batch quoting, ensure_pid consistency, rehome strictness, admin PID safety, status-aware delete ([54f2761](https://github.com/WayfarerLabs/agentworks/commit/54f276184d1a2f4fb4a0b280246ed3fb404c24c9))
* batch status checks per VM (not per workspace) with parallel execution ([62a60f9](https://github.com/WayfarerLabs/agentworks/commit/62a60f9f5d83d6fe134174e325e74c65ec35f1d0))
* batch stop/restart error on unknown sessions after auto-repair ([34a37eb](https://github.com/WayfarerLabs/agentworks/commit/34a37eb3ea63e14950386e92aa424e9c63287300))
* be sure to logs timeouts ([fbc117a](https://github.com/WayfarerLabs/agentworks/commit/fbc117a656c1f3e5963fbc5674b7de9fc72dc4ab))
* best-effort PID capture (check=False), document PID reuse non-goal with math ([97d884c](https://github.com/WayfarerLabs/agentworks/commit/97d884c065b5ca2862bf3607c04f91d35ec51fde))
* boot_id truthiness -&gt; is not None, cache _get_boot_id per target ([37d547b](https://github.com/WayfarerLabs/agentworks/commit/37d547bea339c4026e3f146629611f25f981d6fa))
* broken session warning wording ([2ee5af0](https://github.com/WayfarerLabs/agentworks/commit/2ee5af02bf5f931c42cadf10e5c0e5feebfc9137))
* BrokenSessionError replaces string matching, require boot_id with positive PID ([604e4cc](https://github.com/WayfarerLabs/agentworks/commit/604e4ccc1d27b1bc83a22c3ca0335a6d96961478))
* catch ConfigError at top level for clean error output ([fbc60e6](https://github.com/WayfarerLabs/agentworks/commit/fbc60e6a84f1bba94fa83034ab40a08be89a5af3))
* check both socket and default server for legacy session migration ([b92ca8b](https://github.com/WayfarerLabs/agentworks/commit/b92ca8b6ee0019cffb838b904ec6b922e2c1e0fb))
* check for existing socket on session create and clean up or fail ([37af519](https://github.com/WayfarerLabs/agentworks/commit/37af5192e6963aeeee7a19fd40518e854345611c))
* check force_kill return in delete paths, fix UNKNOWN messages and list display, update docstring ([ee1c74d](https://github.com/WayfarerLabs/agentworks/commit/ee1c74daa3d5545c1eaadd96cfa3e1edc43150c0))
* check kill_session return in restart path ([e557adb](https://github.com/WayfarerLabs/agentworks/commit/e557adb1ca65fcd66abb87a897a94e920c8a4697))
* clean up agent socket after successful stop ([43fba5e](https://github.com/WayfarerLabs/agentworks/commit/43fba5ec38a0bae1258b9afeb7df7d5d14e8c515))
* clean up azure start/stop logic ([6b10ffb](https://github.com/WayfarerLabs/agentworks/commit/6b10ffb1182ff712bb792214ff41d8f2166db671))
* clean up failed init prompt ([7457d94](https://github.com/WayfarerLabs/agentworks/commit/7457d94cbb318948e6d6dc6bc37161fa44671336))
* clean up waiting for tailscale reconnect on azure public ip operations ([d7afe62](https://github.com/WayfarerLabs/agentworks/commit/d7afe6202a5ba99d9c5c91939f40be96ca2b7af3))
* **cli:** address PR feedback for resilient provisioning ([17c9ed5](https://github.com/WayfarerLabs/agentworks/commit/17c9ed531b5c461e88816b9d1be2a80e4e6581d8))
* **cli:** address PR review comments on test_exec/test_file/test_dir ([19bf95a](https://github.com/WayfarerLabs/agentworks/commit/19bf95acaaadbe0070cab35cc9678e353927ba59))
* **cli:** address PR review feedback for SSH config ([35917af](https://github.com/WayfarerLabs/agentworks/commit/35917aff00330cc721226c4ac98c5fa3cac3b170))
* **cli:** address second round of PR feedback ([bdbcde6](https://github.com/WayfarerLabs/agentworks/commit/bdbcde696670e32e8ffaeb82aa0e7372d81e6faa))
* **cli:** call nerftools Python API directly instead of subprocess ([281dc1a](https://github.com/WayfarerLabs/agentworks/commit/281dc1a0fdc868912ee6c8527bc6c8093fb0bed8))
* **cli:** check for limactl before local provisioning, suggest --vm-host ([4112cd7](https://github.com/WayfarerLabs/agentworks/commit/4112cd74f7b6d7118fc2fc11bb0996df24d7b0ea))
* **cli:** clean up provisioning console output, suppress verbose lima logs ([2b32db2](https://github.com/WayfarerLabs/agentworks/commit/2b32db2704d8aebbc0ea09ad59cd62d884e8e8a8))
* **cli:** co-locate config commands, fix trailing newline in sample output ([b6a4472](https://github.com/WayfarerLabs/agentworks/commit/b6a4472163795f376a648c0a434365bbfd557cae))
* **cli:** expand tilde to $HOME in test paths so shell expansion works ([49c42e8](https://github.com/WayfarerLabs/agentworks/commit/49c42e86a43225ad0e328c0d692e1e6d03479104))
* **cli:** fix nerf dir permissions and double-sudo on VM deploy ([70f586c](https://github.com/WayfarerLabs/agentworks/commit/70f586c3878b73bfc774e05b6bdfbbcf0b144017))
* **cli:** fix sudo escalation in nerf tools deploy ([f20249f](https://github.com/WayfarerLabs/agentworks/commit/f20249ffd91d43545d4452c36b65dc5a914c4432))
* **cli:** log full traceback on vm create errors for debugging ([96b0b91](https://github.com/WayfarerLabs/agentworks/commit/96b0b91aec98aa2b4b0126bade0259583a81eed9))
* **cli:** rebuild SSH config after DB delete so deleted VM is excluded ([2549c28](https://github.com/WayfarerLabs/agentworks/commit/2549c284c3f4a222e0cde6bbf926d9f28c65215a))
* **cli:** remove rsync dependency -- use copy_dir_to (tar+scp) for all dir transfers ([5624b6d](https://github.com/WayfarerLabs/agentworks/commit/5624b6d7cfaaa9e6cfc3ef622887252a39f61e40))
* **cli:** run test_exec checks in login shell so PATH additions are visible ([91be879](https://github.com/WayfarerLabs/agentworks/commit/91be87973714cb50220212f681a078fec6d2501c))
* **cli:** separate error handling for provisioning, init, and post-init ([7fc269b](https://github.com/WayfarerLabs/agentworks/commit/7fc269b1cd68de18b07db63103db334c061afcc2))
* **cli:** set +x on nerf scripts and add zsh PATH support ([2965636](https://github.com/WayfarerLabs/agentworks/commit/29656369fda7162cea58f0c8c29f73e0ee5aa721))
* **cli:** use Command result type for PS subcommand completions to suppress file fallback ([a55a463](https://github.com/WayfarerLabs/agentworks/commit/a55a463908a113866f316b132d49acdb64421e8d))
* **cli:** use forward slashes in SSH config paths for Windows compatibility ([019c8ed](https://github.com/WayfarerLabs/agentworks/commit/019c8ed0e0d1ac9d11cb6fc7a8eb03ab3a735ee1))
* **cli:** use interactive login shell for test_exec checks (-lic not -lc) ([a0136f1](https://github.com/WayfarerLabs/agentworks/commit/a0136f1ffeb60df9d511d6b881979ebb6b81f359))
* **cli:** use short timeout for install test checks, handle timeout gracefully ([ab04120](https://github.com/WayfarerLabs/agentworks/commit/ab04120bc0f34f12e69564f2976212ad3da5da84))
* **cli:** use tilde for home directory in SSH config paths ([b1f0696](https://github.com/WayfarerLabs/agentworks/commit/b1f06962b3ef9d62d8035681665a870964a60c0f))
* **cli:** warn on unexpected keys in vm.config and agent.config sections ([359874e](https://github.com/WayfarerLabs/agentworks/commit/359874ea74c1f9e9fd0e35b722cd97370a9aa715))
* compute socket_path before INSERT, add constraint tests ([9c22b40](https://github.com/WayfarerLabs/agentworks/commit/9c22b4090c52f46604207bdf4b7378c70b671cae))
* confirm before force-kill in delete, _get_boot_id returns None on failure, get_tmux_server_pid validates &gt; 0 ([edc466c](https://github.com/WayfarerLabs/agentworks/commit/edc466ce4f40700f369029ea0d12cd9c61b772f0))
* consistent singular labels in doctor summary ([f6d8df8](https://github.com/WayfarerLabs/agentworks/commit/f6d8df847d08d1ed93e5d53c957f46cb35cf76e0))
* Copilot round 2 -- auto-repair in batch paths, SSH logger, honest UNKNOWN on ambiguous recovery ([d121b06](https://github.com/WayfarerLabs/agentworks/commit/d121b0652f679aba6bcd3cf49bf0233392581bcb))
* correct E501 line-length on session restart-all workspace option ([8e7ab7c](https://github.com/WayfarerLabs/agentworks/commit/8e7ab7cd475e17daff19174418aa300b4f192797))
* correct missing force_tty logic ([b8b18b6](https://github.com/WayfarerLabs/agentworks/commit/b8b18b6a10db5d3b1f0889293ba75da36fea3bfc))
* decouple _check_completions from CLI import, mark smoke test as integration ([06b43fe](https://github.com/WayfarerLabs/agentworks/commit/06b43fe6a69b15f5ebee910b91732621c35616ac))
* delete uses prompts for running/unknown, --force only for BROKEN ([2eb9acb](https://github.com/WayfarerLabs/agentworks/commit/2eb9acb606963cea0214d81caeb74c193a06203d))
* derive socket path for migrated agent sessions with NULL socket_path ([0a1405e](https://github.com/WayfarerLabs/agentworks/commit/0a1405ee00d01eb19cfba37f02f8c72c2d77510c))
* detect SSH transport failure (returncode 255) in has-session checks ([025a057](https://github.com/WayfarerLabs/agentworks/commit/025a05781097fb1226387985b71b3861bed3a9dd))
* disable git safe directory failures by default ([aeaf101](https://github.com/WayfarerLabs/agentworks/commit/aeaf1015a35284101d376cc22f7ce617daae2f2a))
* distinguish unknown (NULL) from known-stopped (PID=-1) sessions ([13ebb20](https://github.com/WayfarerLabs/agentworks/commit/13ebb20433f15dcfbc783f664ea97eedfbb635e7))
* docstring inaccuracy ([6c89ef7](https://github.com/WayfarerLabs/agentworks/commit/6c89ef7efa8ae0b7481627bbb192461e559fa0c2))
* **doctor:** don't warn on false file perms for ssh key on windows ([8da3431](https://github.com/WayfarerLabs/agentworks/commit/8da3431aa3d438fe39864b9a9b69b8f6f01284e4))
* don't output log for successful reinit ([cf7d7df](https://github.com/WayfarerLabs/agentworks/commit/cf7d7dfa21d2d5777d214c39c4f36fc0b7aead2c))
* don't warn on missing socket dir on vm create (only reinit) ([dc3f529](https://github.com/WayfarerLabs/agentworks/commit/dc3f52935a3d4b8b360073b7e8daca839788a055))
* dont force tty for detached ops ([fd3f757](https://github.com/WayfarerLabs/agentworks/commit/fd3f7574862438f8a2aae810509ab437bc895dc7))
* ensure acl package is installed and delete workspaces as root ([8590dc7](https://github.com/WayfarerLabs/agentworks/commit/8590dc79a1e384d183508262e6dc6603670e3b1d))
* ensure existing apt sources are correct ([e10d4eb](https://github.com/WayfarerLabs/agentworks/commit/e10d4ebb999921171c934193b69c5d2d1ff9739d))
* ensure we are redacting secrets in vm reinit logs ([bd6688f](https://github.com/WayfarerLabs/agentworks/commit/bd6688f3b03c45301ae2a23dba1ca6a8e04364cd))
* ensure_pids_batch catches SSH errors per-VM, rehome wraps status check errors ([ac96ee1](https://github.com/WayfarerLabs/agentworks/commit/ac96ee130be3410682c661796078b74332fb17a3))
* explicitly remove tmux socket file on session delete ([bae1e88](https://github.com/WayfarerLabs/agentworks/commit/bae1e88031b5ad51bf5ae24f191642f47a4e1eb8))
* fix agent shell with workspace arg ([f27ea22](https://github.com/WayfarerLabs/agentworks/commit/f27ea22c810e6608f8f3b74a2154d3090078efca))
* fix comment on socket test ([86a5cc6](https://github.com/WayfarerLabs/agentworks/commit/86a5cc668cdb58b47330f71235ebbc827737996e))
* fix doctor for agent git creds ([e327c82](https://github.com/WayfarerLabs/agentworks/commit/e327c82525b1f4e3f066c2caf23170a66ffe12ca))
* fix inheritence to match adr ([5b46ba9](https://github.com/WayfarerLabs/agentworks/commit/5b46ba985a6fa1300ca04bb6d5732d15b4342fcb))
* fix nerf home and claude plugin permissions ([b30d20f](https://github.com/WayfarerLabs/agentworks/commit/b30d20f7ff02136ef9d50fef4387b6b87d948fd7))
* fix other windows character encoding issues ([1209f2e](https://github.com/WayfarerLabs/agentworks/commit/1209f2ed1dbf9c36b466244149610dbe33a8b62a))
* fix two rename bugs and deduplicate describe_session status reconciliation ([e9c5b55](https://github.com/WayfarerLabs/agentworks/commit/e9c5b55234185608c61ab3cc52c6963d3c592ffd))
* fix windows-specific test issues ([7bc8a9f](https://github.com/WayfarerLabs/agentworks/commit/7bc8a9f9260c6cba22f1eed04d7bc333941d0520))
* fix workspace copy and deletion ([736caab](https://github.com/WayfarerLabs/agentworks/commit/736caab534b97afdc68975fd022162a1120ac870))
* fix workspace rehome and create filesystem permissions ([628f355](https://github.com/WayfarerLabs/agentworks/commit/628f355a12b3c2e7a5cd58ffa894c812b97d7dce))
* fold tar failure context into BackupError instead of stdout detail ([3df0a9e](https://github.com/WayfarerLabs/agentworks/commit/3df0a9e29fc7e6b44632471c988f2176ecdd45c1))
* force an interactive shell for tasks ([d68dcd0](https://github.com/WayfarerLabs/agentworks/commit/d68dcd09e9c88ef9d616ff277d7f16a328d34c16))
* force task session to resize based on latest attached client ([71207ce](https://github.com/WayfarerLabs/agentworks/commit/71207ce183f9917d7976e44a74145339fb1e4068))
* force tty for windows ([e20d88b](https://github.com/WayfarerLabs/agentworks/commit/e20d88bdf747ef0ead04652d6d290fba94ef8bae))
* force utf8 encodings to avoid windows charset issues ([4917860](https://github.com/WayfarerLabs/agentworks/commit/491786020936f083c63fc80413aa7439e3d19437))
* fully decouple doctor from CLI, consolidate config error, CI-level test filtering ([feca4c5](https://github.com/WayfarerLabs/agentworks/commit/feca4c536d96838c406de96a87d5f993c504b6d5))
* guard all update_session_pid calls against None boot_id, remove stale comment ([177eebb](https://github.com/WayfarerLabs/agentworks/commit/177eebb56c30acdbf113d58ed5d402a8631477dd))
* handle EOF/Ctrl-C in default handler, ValidationError for choose, consistent output usage ([0b80513](https://github.com/WayfarerLabs/agentworks/commit/0b805137e2d5b5bc091d1985889f46134d98eedc))
* handle existing dotfiles clone on agent reinit ([0df9570](https://github.com/WayfarerLabs/agentworks/commit/0df9570d595dc584e13f9dc09a3e65cbae977870))
* hide stale PID in session describe (only show if current boot) ([004b9e1](https://github.com/WayfarerLabs/agentworks/commit/004b9e181b507f6a63a417c38a0272f26cfea40f))
* idempotently ensure that socket directories are in place for session ops ([5012a86](https://github.com/WayfarerLabs/agentworks/commit/5012a86d6d1dc3f86aee507edb463031c2efa0a4))
* include error in claude check warning, add sample config notes, add tests ([afd03a7](https://github.com/WayfarerLabs/agentworks/commit/afd03a7358b6bb7474aecaf3556cbaaec61db575))
* include exception in completions warning, align labels, exclude integration tests ([c20ecfa](https://github.com/WayfarerLabs/agentworks/commit/c20ecfaf86aa7fd707e5a9fc4de9ba26c2164a46))
* include info count in doctor summary ([742b8d8](https://github.com/WayfarerLabs/agentworks/commit/742b8d84903c9c12093ff88489e461ec08c56fd3))
* incorporate pr feedback ([0cc7026](https://github.com/WayfarerLabs/agentworks/commit/0cc702669e55fac48b786c9610c83a05cbe236e9))
* increase timeout and add retries for resource fetch ([b7e82d7](https://github.com/WayfarerLabs/agentworks/commit/b7e82d7d723d4322e44fe0a267f6caadb6686b33))
* kill agent socket sessions during workspace delete ([a17955b](https://github.com/WayfarerLabs/agentworks/commit/a17955bcc681a4f794e3e7d40719f08913c3a564))
* lingering unit test and lint errors ([3d4a90f](https://github.com/WayfarerLabs/agentworks/commit/3d4a90f3e78b59f75dcbcae71464786a3e32fdf4))
* load creds (inc. prompting) before creating agent, same as vm ([2ce2d63](https://github.com/WayfarerLabs/agentworks/commit/2ce2d63c6a9ce353eed1dc7c88f1728830fbd2cb))
* make all create commands consistent w.r.t. prompting for targets and non-interactive behavior ([7dfe803](https://github.com/WayfarerLabs/agentworks/commit/7dfe803c162bb070f6224732476a3e8b2af8f129))
* make run_detached fully SSH-resilient end-to-end ([ae9df9a](https://github.com/WayfarerLabs/agentworks/commit/ae9df9af6f939ae90fbf7c5c73264e801b0c460b))
* move ipaddress import to function/file top-level per convention ([5a2e5b3](https://github.com/WayfarerLabs/agentworks/commit/5a2e5b3adee54262f2559e30b025140c850e7c90))
* null boot_id triggers UNKNOWN and auto-repair (both pid + boot_id required) ([4691ef0](https://github.com/WayfarerLabs/agentworks/commit/4691ef0ac7a79f65edfdfdb41161654b8b934c37))
* only remove socket file after confirming tmux server has exited ([f154a72](https://github.com/WayfarerLabs/agentworks/commit/f154a72b766bd92fc9db91a60be5fcdcc6feb0fa))
* only remove socket when post-delete status is definitively STOPPED ([0e0aa9d](https://github.com/WayfarerLabs/agentworks/commit/0e0aa9d977c316f2cb07261fcd37a4fba54100c0))
* pass args directly to ssh instead of shlex.join ([07736cc](https://github.com/WayfarerLabs/agentworks/commit/07736ccb8b2d609aa8c21ed9364f2ae74e7b9fc3))
* PID validation, boot_id cache failures, kill_session return checks, stale terminology ([a58fe2c](https://github.com/WayfarerLabs/agentworks/commit/a58fe2c5a0c9a35aa72fe973e3cbf8f160d06974))
* PID_STOPPED excluded from unknown detection in batch stop/restart ([f11a99e](https://github.com/WayfarerLabs/agentworks/commit/f11a99e9de7a98c6e352344d5d614d99cbe93a67))
* PID_STOPPED is definitively stopped -- skip repair, show stopped not unknown ([ebd6403](https://github.com/WayfarerLabs/agentworks/commit/ebd64037f3df078ee9d6e9c92d10cdf42c4a643d))
* preserve arg quoting via shlex.join, pass single-string commands as-is ([9871835](https://github.com/WayfarerLabs/agentworks/commit/98718358a1a96e53fe92d8e9dfba1a85cd1d68c8))
* prevent cloud-init for regenerating ssh keys on vm stop/start ([7ce36de](https://github.com/WayfarerLabs/agentworks/commit/7ce36de3e878153ffca1fa21124571b12ecc8e90))
* properly handle multiple git creds per provider ([241c4cb](https://github.com/WayfarerLabs/agentworks/commit/241c4cb63bab0be7c4564d89173eadf97f8e9689))
* properly report config issues in doctor ([e8e9261](https://github.com/WayfarerLabs/agentworks/commit/e8e926126b78591529540d57b334167c2da52ef3))
* protect agent deletion and clean up task/agent tables ([e34ef6a](https://github.com/WayfarerLabs/agentworks/commit/e34ef6a3321dd7171ba71f453b801a23ea2268a6))
* raise ProxmoxAPIError on unexpected network-get-interfaces shape ([5e1983a](https://github.com/WayfarerLabs/agentworks/commit/5e1983acea205b8a32c3e8335666a5cf2b0c0d0f))
* recheck status after failed kill (race condition), check kill return in delete_session ([df9c3f4](https://github.com/WayfarerLabs/agentworks/commit/df9c3f40a9ad106c99144eed1fae0634e430c0f6))
* reconcile stopped tasks back to running when session is alive ([4f0428c](https://github.com/WayfarerLabs/agentworks/commit/4f0428c9591ea4a46973b8d17441f5b3b25fe938))
* record vm template in db and show in command output ([92eb8f5](https://github.com/WayfarerLabs/agentworks/commit/92eb8f53b891c26103f4c9bbc97f799938a4915a))
* rekey uses run_detached for resilient logout+rejoin on Azure ([fae1d7d](https://github.com/WayfarerLabs/agentworks/commit/fae1d7dd2eb5459462dccb86c00d536b5ec84548))
* rekey uses simple synchronous run, not run_detached ([03acbb2](https://github.com/WayfarerLabs/agentworks/commit/03acbb22340ee8e9dd51fd3554a8a4289594984d))
* reliable rekey sequence -- restart, logout, login, restart with stabilization pauses ([cdd7a00](https://github.com/WayfarerLabs/agentworks/commit/cdd7a004551b4379c01e6a860e391330983fed10))
* reliable rekey sequence for Azure and Lima VMs ([cef6a6b](https://github.com/WayfarerLabs/agentworks/commit/cef6a6bfa4c3c5dce104fbc132e07499f71dc6ca))
* remove ANSI escape codes from prompt_secret masking ([819511d](https://github.com/WayfarerLabs/agentworks/commit/819511d5e518c10e6b40563994b2b543c58c4ff8))
* remove boot_id cache, use sudo=True for socket rm, validate all PID values in DB, stale comment ([21f34ba](https://github.com/WayfarerLabs/agentworks/commit/21f34ba5e58d2ca03af39d6720082cbbead8a9f5))
* remove claude from sample user_install_commands, add config validation tests ([1d4a8ef](https://github.com/WayfarerLabs/agentworks/commit/1d4a8effc8d5b1577e87d4b4f064af0d5c602fe1))
* remove dead _effective_socket_path, fix ensure_pids_batch re-fetch and ambiguity, SSH error handling ([020cf6c](https://github.com/WayfarerLabs/agentworks/commit/020cf6c10a5cba220fe7c9fff5f453022010dc12))
* remove marketplace prior to installing for nerf claude plugin ([0810e30](https://github.com/WayfarerLabs/agentworks/commit/0810e3029dd10544436933b83a5165b3f52395fd))
* remove stale sample config, log claude check, add agent template test ([27cc6bc](https://github.com/WayfarerLabs/agentworks/commit/27cc6bce425e9bff8124841fed2da0bbb5d12eba))
* remove sudo from tmux session commands (BROKEN detection needs real permissions), fix kill propagation ([abd9719](https://github.com/WayfarerLabs/agentworks/commit/abd97192996b0e17f10607c1726c7c117b9d9e2c))
* rename catalog local vars to avoid ambiguous user terminology ([c90c269](https://github.com/WayfarerLabs/agentworks/commit/c90c2699b94206c1e5f83a2e0675a27605ac7feb))
* rename prompt_bool back to confirm, handle Ctrl-C in choose ([ff16620](https://github.com/WayfarerLabs/agentworks/commit/ff1662098e1e4016998fcb1985723f754e19e428))
* rename task to session in vm backup module ([2367962](https://github.com/WayfarerLabs/agentworks/commit/23679625918e580c81c3f024efe28e2fa7bf4b58))
* replace warnings.warn with stderr print for clean user-facing config warnings ([3f1cb41](https://github.com/WayfarerLabs/agentworks/commit/3f1cb41ae8e1f1d32eb9373459d9a658b1be06f6))
* resolve all pre-existing lint, type, spelling, and markdown errors ([234096f](https://github.com/WayfarerLabs/agentworks/commit/234096f2ed553a6bf2d87705f4ad2d9e90fcfb72))
* respect dotfiles ref on reinit pull path ([f002687](https://github.com/WayfarerLabs/agentworks/commit/f002687ff9be98563584bf1427c9c39da460b78d))
* restart --all is atomic -- cancel aborts entirely, not partial ([27afff2](https://github.com/WayfarerLabs/agentworks/commit/27afff2da27a82d670790fff3a479e56ea424dbc))
* restore indent=2 on backup archive path details ([2a32f0d](https://github.com/WayfarerLabs/agentworks/commit/2a32f0dbe11150bf6c69a29add787dc8934300a0))
* retry message wording, extract stabilize_secs constant ([f1a25e5](https://github.com/WayfarerLabs/agentworks/commit/f1a25e52de5209a70209d474dc63c44d93fe4e43))
* run tailscale logout on azure via nohup ([21bb259](https://github.com/WayfarerLabs/agentworks/commit/21bb259f9cd253948b024c97c467ed03b1a8c381))
* run task commands in a login shell ([cf98a40](https://github.com/WayfarerLabs/agentworks/commit/cf98a40c93d1681cb6409c47c1cc366b2ed729ea))
* separate --yes (skip prompts) from --force (kill broken) on restart ([caf17b6](https://github.com/WayfarerLabs/agentworks/commit/caf17b60ba29512c1a9eb2ecda3db685fdf8c63a))
* separate file and dir acls workspace repair and rehome ([608b4d5](https://github.com/WayfarerLabs/agentworks/commit/608b4d5c557d61deddfbb356dcaa06f5fb27d611))
* set SGID on workspace subdirectories for correct group inheritance ([016893b](https://github.com/WayfarerLabs/agentworks/commit/016893ba5444aa793faf1e959497d24f675cb87e))
* shell quoting, type validation, and consistent config issue reporting ([9b31d55](https://github.com/WayfarerLabs/agentworks/commit/9b31d557c4082baf1049a1df596802bfd21bb86e))
* show '-' for sessions with no status available (VM unreachable) ([0f92fb3](https://github.com/WayfarerLabs/agentworks/commit/0f92fb3f8dad10299d0219df088de8e851379f6d))
* show agent name in session list mode column ([789547f](https://github.com/WayfarerLabs/agentworks/commit/789547fb7c79facf807d971615055cb25f388d62))
* skip BROKEN without force, abort delete on unstoppable sessions, safe survivor check ([3725798](https://github.com/WayfarerLabs/agentworks/commit/3725798ad53feba22d0f9ce13b1d2b10bc6bd841))
* strict dispatch in batch_check_status, PID capture is best-effort (no orphaned sessions) ([dfe56d4](https://github.com/WayfarerLabs/agentworks/commit/dfe56d40f06bcc282ecadb5aac4e387f001b0775))
* stub Proxmox admin_exec_target with NotImplementedError ([1067c18](https://github.com/WayfarerLabs/agentworks/commit/1067c18e55f70cd4645c1b8f2b3c7bca86095085))
* sudo on socket existence check, tailor --force hint, validate socket path prefix before rm ([8b701a6](https://github.com/WayfarerLabs/agentworks/commit/8b701a6aab863ac408c15921f5037e023d8bb782))
* suppress legacy warning during stop and restart ([fd8d30d](https://github.com/WayfarerLabs/agentworks/commit/fd8d30d0bb4395d0352732b3ad5b66ca5611441d))
* supress socket dir warning on new stuff ([ead3e00](https://github.com/WayfarerLabs/agentworks/commit/ead3e0041f5f15d84c62171420fe54828d091a42))
* supress socket dir warning on new stuff ([df4d649](https://github.com/WayfarerLabs/agentworks/commit/df4d64952d3eb4b3ad7ee02c9c7ec94ba0068397))
* surface config issues as warnings via load_config(warn_issues=True) ([6cf4078](https://github.com/WayfarerLabs/agentworks/commit/6cf4078f7dbb62141b84a976ecf850678d0cea3e))
* type _check_config as Config, add doctor unit tests ([c4705e6](https://github.com/WayfarerLabs/agentworks/commit/c4705e6a768a13ef28b9055d29f5e7efe4d3e3ed))
* TyperHandler.choose re-prompts on invalid input instead of exiting ([e3e49df](https://github.com/WayfarerLabs/agentworks/commit/e3e49df6fd0d58dffc0c5b8a8173918545250274))
* UNKNOWN when boot_id unreadable (no unsafe BROKEN), batch boot_id handling, tests for edge cases ([6614db7](https://github.com/WayfarerLabs/agentworks/commit/6614db70e05e6486bdcfb3140fe3fcb228811bda))
* use /proc for PID liveness (no sudo needed), catch active-socket error in restart ([073d341](https://github.com/WayfarerLabs/agentworks/commit/073d341d664acf3214239590924200903683d129))
* use direct SSH subprocess and variadic args for vm exec ([e5ba383](https://github.com/WayfarerLabs/agentworks/commit/e5ba383f01ed844dc9de40198fc000c82168dec7))
* use double-dash separator in migration for collision safety and tmux compatibility ([e658c9e](https://github.com/WayfarerLabs/agentworks/commit/e658c9ebfeee6a0cfdbe62f0d0ac2537791e4e63))
* use force-confnew instead of force-confold for fresh VMs ([4ab92de](https://github.com/WayfarerLabs/agentworks/commit/4ab92de3e3b9debbece9d9587a53f114b0f964fc))
* use ipaddress.IPv4Address for strict IP validation in rekey and _join_tailscale ([3c3ddfc](https://github.com/WayfarerLabs/agentworks/commit/3c3ddfc7ed08b329a77007d436e0150ce3a5c2d8))
* use mode 2771 on socket root so agents can traverse to their own subdirectory ([034915d](https://github.com/WayfarerLabs/agentworks/commit/034915d2a64ee20af3a035006d709dfe51b6441d))
* use noninteractive apt and force-confold to prevent dpkg prompts ([f45bc5f](https://github.com/WayfarerLabs/agentworks/commit/f45bc5f7361aad4ac203906e200b240adcd33a87))
* use per-command sudo calls and add run_as_root_multi helper ([47b6d0e](https://github.com/WayfarerLabs/agentworks/commit/47b6d0e4582eb93df66c8503b2cd1f837cdb222e))
* use sudo -n su --login for correct agent shell environment ([0936e2a](https://github.com/WayfarerLabs/agentworks/commit/0936e2ac1b6c7aa88df008e95656d47f9e0648ee))
* use sudo for chmod on agent-owned socket after session creation ([36186b5](https://github.com/WayfarerLabs/agentworks/commit/36186b58ecb01371e49a2f0252c3290959707510))
* use sudo for has-session and sg for attach in console wrappers ([0e8ec79](https://github.com/WayfarerLabs/agentworks/commit/0e8ec79d7f414f94be6d42ff9e6bffd39643bf4b))
* use sudo for non-interactive tmux operations on agent sockets ([263450b](https://github.com/WayfarerLabs/agentworks/commit/263450bbaeb1b0c3bab6cb34ea59136252ea6761))
* use usermod to set shell and avoid password prompt ([172cceb](https://github.com/WayfarerLabs/agentworks/commit/172ccebd5001ea55438be7f011eda81450beb691))
* verify PID dead before socket cleanup, warn about unknown sessions in stop --all ([e840445](https://github.com/WayfarerLabs/agentworks/commit/e8404450f708b4a231973f8c5e9745b1260b0eb1))
* warn about unknown sessions in list output, suggest repair ([fc7a0a3](https://github.com/WayfarerLabs/agentworks/commit/fc7a0a33a99a4c22ca0dc3524bb1a04609cf2787))
* warn instead of fail when agent dotfiles pull has local changes ([a008341](https://github.com/WayfarerLabs/agentworks/commit/a008341f6f845234ed04e8860952d1671effd892))
* warn on usermod failure in ensure_agent_socket_root fast path ([b535ade](https://github.com/WayfarerLabs/agentworks/commit/b535ade14225e7ea03e975f1573ba6451a081d38))
* workspace repair bug regarding group ownership ([1666788](https://github.com/WayfarerLabs/agentworks/commit/166678897cee1b609db74d04543358a8a8dfa6d5))
* wrap compound shell commands in sh -c for sudo compatibility ([70e7fae](https://github.com/WayfarerLabs/agentworks/commit/70e7faed5e4e620e957b6e288ced7b5c4b1fd340))


### Performance Improvements

* batch C-c then single grace period for stop --all ([45e6315](https://github.com/WayfarerLabs/agentworks/commit/45e631545e59c4029365fcd75d30fb59ddda5659))


### Reverts

* remove sg/sudo workarounds from console wrappers ([76d8e10](https://github.com/WayfarerLabs/agentworks/commit/76d8e10717f2eb389441a229f576e87db8a6d853))


### Documentation

* add missing proxmox section to config reference in README ([cd8ba1f](https://github.com/WayfarerLabs/agentworks/commit/cd8ba1f4493337c105244c59493496cc49327a9d))
* add SSH to Tightly Integrated Tools section ([e70d82c](https://github.com/WayfarerLabs/agentworks/commit/e70d82c1ee4a72b6b6eff11e39af96d9cf8e53be))
* align all --force/--yes semantics in code, SDD, and help text ([51a99b5](https://github.com/WayfarerLabs/agentworks/commit/51a99b564dcf636f1848169b5e0251ebdbfebd47))
* comment explaining remaining typer.echo in session_logs ([4aacc64](https://github.com/WayfarerLabs/agentworks/commit/4aacc643c2b94d70f296d38b131c9a8ae46ccfd9))
* doc cleanup ([8ebca80](https://github.com/WayfarerLabs/agentworks/commit/8ebca80a1cd4680cb5a40ab0bf95b9a1507a03ea))
* explain C-c vs kill-session tradeoff in stop path ([4342fcf](https://github.com/WayfarerLabs/agentworks/commit/4342fcf24658c14263e9cded2c7d2b094ff930bf))
* generalize vm rekey description beyond account switching ([cecf7ab](https://github.com/WayfarerLabs/agentworks/commit/cecf7abe2eac3d52416ba52f36847329095aae70))
* improve readme with additional context ([1d1c5ca](https://github.com/WayfarerLabs/agentworks/commit/1d1c5ca2fcb26a35d2c375d4d921caac5b64bc48))
* move Tailscale and tmux content into Tightly Integrated Tools section ([a32c4b1](https://github.com/WayfarerLabs/agentworks/commit/a32c4b12864bb8792a420d2cc63cc255d6c59b3f))
* note typer.echo layering violation as future cleanup ([d922ad1](https://github.com/WayfarerLabs/agentworks/commit/d922ad1f506c8f7ed7de1cfe611b24620c3c67e9))
* **remote-exec:** document as_root preference and add timeout test ([c227746](https://github.com/WayfarerLabs/agentworks/commit/c2277462fad7cb1bc4d9a3817664757dbaf4eced))
* rewrite README and completions for task-to-session rename ([52e1883](https://github.com/WayfarerLabs/agentworks/commit/52e188300ae1b66e95ff45101bfde5474c0e81ed))
* update docs based on latest changes ([1f1a8ff](https://github.com/WayfarerLabs/agentworks/commit/1f1a8ff33e2a1a675d92ee16908fbd8c02380ba3))
