# Using AWS with Agentworks

The opt-in `aws` plugin provides the `aws-ec2` VM platform and the `aws-secrets-manager` secret
backend. Enable it with `[plugins] system = ["aws"]`.

## Secrets Manager

Declare a source in your resources directory and add its name to `[secret_config].sources` in the
desired precedence order:

```yaml
apiVersion: agentworks/v1
kind: secret-source
metadata:
  name: work-aws
spec:
  backend:
    name: aws-secrets-manager
    region: us-east-1
    profile: work
```

The backend checks the native SDK credential hooks it uses. An incompatible installed SDK fails
authentication before an unchecked credential path can run.

`profile` is optional. Authentication follows the native AWS credential chain, including native
explicit-profile precedence and role source profiles. Keep bootstrap credentials in the native AWS
mechanisms; this source never resolves its own bootstrap credentials through another declared
secret.

In a secret's `spec.backend_mappings`, select a name or complete ARN:

```yaml
backend_mappings:
  work-aws: application/token
```

A table with `name` may add `version_id` or `version_stage`, exclusively. Without either, AWS reads
`AWSCURRENT`. To follow a credential rotated into a new secret item, use an exclusive tags-only
table:

```yaml
backend_mappings:
  work-aws:
    tags:
      application: build-bot
      credential: token
```

Tags match every exact key/value pair, including case, whitespace, Unicode and empty values. Keys
contain 1 to 128 characters, values up to 256; at most 50 pairs are accepted. Control and format
characters are refused. The backend enumerates all pages without prefix filters and excludes planned
deletions. It chooses the unique newest matching item by `CreatedDate`, then reads that item's
`AWSCURRENT`. Equal newest times across distinct items fail. Version creation, modification and
rotation timestamps do not rank items.

Only a complete successful listing with no match is ordinary absence. A failed listing or selected
read, including deletion between listing and read, fails without trying an older item. Preview shows
the selected complete ARN without the value. AWS listing may omit changes from the preceding five
minutes; selection reflects the observed listing and is not an atomic rotation snapshot.

Grant `secretsmanager:ListSecrets` on `Resource: "*"` for tag selection. Grant
`secretsmanager:GetSecretValue` separately on the intended secret ARNs and, where required,
`kms:Decrypt` on the relevant key. A direct address requires no listing permission. Do not paste
credential values into configuration or logs.

`SecretString` and SDK binary bytes must be whole valid UTF-8 without NUL. Empty and multiline
values are preserved; JSON is returned whole. Binary payloads receive no second base64 decoding.
File declarations use this same resolver and the existing declaration encoding transform once, so a
changing selected ARN propagates through normal applied-file evidence.

Preview with operator impact `none` stops before a reached `credential_process` and reports
indeterminate. Allowed preview and resolution run that process with closed stdin, a finite timeout
and no inherited terminal. MFA prompts fail authentication for every intent; authenticate the native
profile ahead of time using supported cached credentials. Credential files must resolve to regular
files; descriptor aliases, pipes and devices are refused. HTTP phases and retries are finite,
without a total source-wide wall deadline.

Use `agw resource explain secret-backend/aws-secrets-manager` for source and mapping fields. See the
AWS documentation for
[GetSecretValue](https://docs.aws.amazon.com/secretsmanager/latest/apireference/API_GetSecretValue.html)
and
[ListSecrets](https://docs.aws.amazon.com/secretsmanager/latest/apireference/API_ListSecrets.html).

## Amazon EC2

Agentworks provisions Debian VMs on Amazon EC2 through the opt-in `aws` system plugin. Each
`aws-ec2` VM site targets one region and may name a subnet. If no subnet is configured, Agentworks
uses a default subnet in the region's default VPC.

## Enable and authenticate the platform

Enable the plugin in `~/.config/agentworks/config.toml`:

```toml
[plugins]
system = ["aws"]
```

Ambient authentication uses the normal boto3 credential chain. An explicit access-key site names the
secret containing its secret access key and never falls back to ambient credentials:

```yaml
apiVersion: agentworks/v1
kind: vm-site
metadata:
  name: ec2-dev
spec:
  platform:
    name: aws-ec2
    region: us-east-1
    auth:
      mode: access-key
      access_key_id: AKIAEXAMPLE
      access_key_secret: aws-secret-access-key
```

Add `subnet_id` when the site should use a particular subnet. Add `assume_role_arn` under `auth`
when the access key should assume a role. That source identity then needs `sts:AssumeRole`, and the
destination role trust policy must admit it.

## IAM permissions

The selected identity needs these actions for the complete shipped lifecycle:

```text
ec2:AuthorizeSecurityGroupIngress
ec2:CreateSecurityGroup
ec2:CreateTags
ec2:DeleteSecurityGroup
ec2:DescribeImages
ec2:DescribeInstances
ec2:DescribeInstanceTypes
ec2:DescribeSecurityGroups
ec2:DescribeSubnets
ec2:RevokeSecurityGroupIngress
ec2:RunInstances
ec2:StartInstances
ec2:StopInstances
ec2:TerminateInstances
ssm:GetParameter
```

`ssm:GetParameter` is used only to resolve Debian's public AMI parameter. Describe actions normally
need `Resource: "*"`; scope them with region conditions where appropriate. `RunInstances` must be
allowed for every resource type in the actual request, including the Debian AMI, subnet, security
group, instance, network interface, and EBS volume. The request also tags the instance, volume, and
security group with `agentworks:vm`, which is why `ec2:CreateTags` is required.

Agentworks does not use Elastic IPs, instance profiles, snapshots, or explicit volume deletion. It
therefore needs no Elastic IP actions, `iam:PassRole`, snapshot actions, or `ec2:DeleteVolume` for
the shipped request. An account whose selected AMI or EBS encryption defaults use a customer-managed
KMS key may also require the KMS actions that key policy and EBS encryption require.

## Safety checks

Before creating resources, `vm create` uses STS to bind the VM to the selected 12-digit AWS account.
Credential, permission, transport, and invalid-response failures stop there. Agentworks does not use
IAM policy simulation; each EC2 operation remains authoritative.

Before opening an SSH ingress tuple, Agentworks uses EC2's exact-request `DryRun` to verify that it
can revoke the tuple. Only `DryRunOperation` is positive evidence; every other result stops before
the route opens. A failed explicit delete keeps the VM row so the operator can correct IAM and retry
`agw vm delete`.

## Network and cleanup model

Each VM receives one Agentworks-owned security group. Its empty ingress set is the deny baseline.
Agentworks opens TCP/22 only to the detected operator IPv4 address plus `operator.ssh_allow_cidrs`,
and only while an operation needs it. Create opens a bootstrap allow and revokes it once create has
reached the VM over Tailscale and checked it, or when the create fails or is interrupted. After
that, every script Agentworks runs over the VM's public address (`vm recover`, `vm rekey`, and the
Tailscale logout at `vm delete`) and every `vm shell --platform` session opens its own allow and
revokes it when that script or session ends, and then revokes the bootstrap allow too if create
could not (create warns naming its tuples when that happens). Every one of these allows, create's
bootstrap allow included, is also removed when the command is ended on macOS and Linux by `SIGTERM`
or `SIGHUP`, or on Windows by Ctrl-Break; an interrupted create rolls back as it does on Ctrl-C.
Closing the console window on Windows may start that cleanup, but Windows ends the process within
seconds, so it cannot be relied on to finish: end the command with Ctrl-C or Ctrl-Break instead, and
delete a rule a closed window left behind from the VM's firewall in the provider's console. Each
operation revokes only the tuples it opened.

`agw vm delete <name>` refreshes the STS identity and refuses an account mismatch. It reads the
recorded instance and security group, verifies their `agentworks:vm` ownership and recorded
association before termination, then waits for termination and deletes the group after its network
interface detaches. An account-bound instance that is already absent needs no termination. An absent
legacy instance remains ambiguous, so Agentworks retains its row.

Create rollback never accepts `NotFound` for a newly returned provider ID as proof of cleanup. It
retries the exact termination or group deletion because the resource may still be propagating. If
AWS never positively accepts cleanup, Agentworks retains the VM row in failed state with its known
account, region, instance, group, and ownership identifiers. Retry `agw vm delete <name>` after
provider permissions or availability recover; that explicit path also handles a retained row whose
create stopped after creating only the security group. If any create request may have succeeded but
did not return its provider ID, inspect instances and security groups in the site-selected account
and region. Act only on an instance with both the exact `agentworks:vm` tag and the known security
group association: terminate that verified instance manually, then use `agw vm delete <name>` to
remove the retained group. Agentworks can only target provider IDs it received.

Rows created before account binding carry no account ID. Agentworks deletes one only when the live
instance's ID, ownership tag, and security-group association prove that the current account owns the
target. An already-absent legacy target is intentionally ambiguous, so Agentworks retains the row
instead of risking a wrong-account orphan; once you have checked the account yourself,
`agw vm delete --force <name>` removes the row.
