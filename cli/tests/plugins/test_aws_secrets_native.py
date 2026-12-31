"""Actual native credential chains in fresh processes with synthetic inputs."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import cast

import pytest

pytestmark = pytest.mark.skipif(os.name != "posix", reason="isolated POSIX credential-chain fixture")

SCRIPT = """
import json, sys
from contextlib import ExitStack
from agentworks.plugins.aws.secrets_auth import _CheckedSession
with ExitStack() as resources:
    try:
        session = _CheckedSession(resources, sys.argv[1] == "allow", sys.argv[2] or None)
        session.guard_credentials("us-east-1")
        credentials = session.get_credentials()
        frozen = credentials.get_frozen_credentials() if credentials else None
        result = {"method": credentials.method if credentials else None,
                  "key": frozen.access_key if frozen else None}
    except Exception as error:
        result = {"error": type(error).__name__}
    result["remaining"] = sys.stdin.read()
    print(json.dumps(result))
"""


def native(
    tmp_path: Path,
    config: str = "",
    credentials: str = "",
    *,
    profile: str = "",
    allow: bool = False,
    extra: dict[str, str] | None = None,
    script: str = SCRIPT,
) -> dict:
    (tmp_path / "config").write_text(config)
    (tmp_path / "credentials").write_text(credentials)
    environment = {
        "HOME": str(tmp_path),
        "PATH": os.defpath,
        "AWS_CONFIG_FILE": str(tmp_path / "config"),
        "AWS_SHARED_CREDENTIALS_FILE": str(tmp_path / "credentials"),
        "BOTO_CONFIG": str(tmp_path / "missing-boto"),
        "AWS_EC2_METADATA_DISABLED": "true",
        **(extra or {}),
    }
    # A regular redirected stdin also passes native os.path.isfile checks.
    stdin = tmp_path / "input"
    stdin.write_text("synthetic-stdin-marker")
    with stdin.open() as stream:
        result = subprocess.run(
            [sys.executable, "-c", script, "allow" if allow else "none", profile],
            env=environment,
            stdin=stream,
            capture_output=True,
            text=True,
            timeout=20,
            check=True,
        )
    return cast("dict", json.loads(result.stdout))


def test_native_environment_precedes_profiles_but_explicit_profile_wins(tmp_path: Path):
    credentials = "[work]\naws_access_key_id = profile-key\naws_secret_access_key = profile-secret\n"
    env = {"AWS_ACCESS_KEY_ID": "environment-key", "AWS_SECRET_ACCESS_KEY": "environment-secret"}
    assert native(tmp_path, credentials=credentials, extra=env)["key"] == "environment-key"
    assert native(tmp_path, credentials=credentials, extra=env, profile="work")["key"] == "profile-key"


def test_missing_native_process_hook_fails_authentication_before_process(tmp_path: Path):
    script = """
import json
from contextlib import ExitStack
from botocore.credentials import ProcessProvider
from agentworks.plugins.aws.secrets_auth import _CheckedSession
from agentworks.plugins.aws.secrets import _provider_failure
with ExitStack() as resources:
    session = _CheckedSession(resources, False, "work")
    provider = ProcessProvider("work", lambda: session.full_config)
    del provider._popen
    try:
        session._guard([provider])
        provider.load()
    except Exception as exc:
        print(json.dumps({"error":type(exc).__name__, "reason":_provider_failure(exc, reading_value=False).reason}))
"""
    result = native(tmp_path, config="[profile work]\ncredential_process=unreachable\n", script=script)
    assert result == {"error": "CredentialRetrievalError", "reason": "authentication"}


@pytest.mark.parametrize("provider_name", ["shared-credentials-file", "config-file"])
def test_native_providers_recheck_selected_file_after_full_config(tmp_path: Path, provider_name: str):
    script = """
import json, os
from contextlib import ExitStack
from pathlib import Path
from agentworks.plugins.aws.secrets_auth import _CheckedSession
with ExitStack() as resources:
    session = _CheckedSession(resources, False, "work")
    session.guard_credentials("us-east-1")
    provider = session.get_component("credential_provider").get_provider(PROVIDER)
    path = Path(os.environ[VARIABLE])
    path.unlink()
    path.symlink_to("/dev/stdin")
    try:
        provider.load()
    except Exception as exc:
        print(json.dumps({"error":type(exc).__name__}))
""".replace("PROVIDER", repr(provider_name)).replace(
        "VARIABLE",
        repr("AWS_SHARED_CREDENTIALS_FILE" if provider_name == "shared-credentials-file" else "AWS_CONFIG_FILE"),
    )
    result = native(tmp_path, config="[profile work]\n", script=script)
    assert result == {"error": "OSError"}


@pytest.mark.parametrize(
    "tokens,expected_calls,expected_type",
    [
        (["A", "A"], 2, "BackendFailed"),
        (["A", "B", "A"], 3, "BackendFailed"),
        (["A", "B"], 3, "BackendMissing"),
    ],
)
def test_real_sdk_pagination_bounds_cycles_without_exhaustion(
    tmp_path: Path, tokens: list[str], expected_calls: int, expected_type: str
):
    script = """
import json
from contextlib import ExitStack
from botocore.stub import Stubber
from agentworks.plugins.aws.secrets_auth import _CheckedSession
from agentworks.plugins.aws.secrets import _AwsSecretsClient
from agentworks.plugins.aws.secrets_config import AwsSecretsSourceConfig, AwsSecretsMapping
from agentworks.capabilities.secret_backend import ResolutionIntent, SecretLookupRequest
with ExitStack() as resources:
    session = _CheckedSession(resources, False, None)
    session.guard_credentials("us-east-1")
    sdk = session.create_client("secretsmanager", region_name="us-east-1")
    calls = []
    sdk.meta.events.register("before-parameter-build.secrets-manager.ListSecrets", lambda **kw: calls.append(1))
    with Stubber(sdk) as stub:
        previous = None
        for token in TOKENS + [None]:
            expected = {"IncludePlannedDeletion":False}
            if previous is not None:
                expected["NextToken"] = previous
            response = {}
            if token is not None:
                response["NextToken"] = token
            stub.add_response("list_secrets", response, expected)
            previous = token
        config = AwsSecretsSourceConfig(name="aws-secrets-manager",region="us-east-1")
        client = _AwsSecretsClient(config,ResolutionIntent())
        client._sdk_client = sdk
        result = client.resolve((SecretLookupRequest("token",AwsSecretsMapping.model_validate({"tags":{"app":""}})),))
        print(json.dumps({"type":type(result["token"]).__name__,"calls":len(calls)}))
""".replace("TOKENS", repr(tokens))
    result = native(
        tmp_path, script=script, extra={"AWS_ACCESS_KEY_ID": "synthetic", "AWS_SECRET_ACCESS_KEY": "synthetic"}
    )
    assert result == {"type": expected_type, "calls": expected_calls}


def test_native_config_nested_sections_and_shared_credential_precedence(tmp_path: Path):
    result = native(
        tmp_path,
        config=(
            "[profile work]\naws_access_key_id=config-key\naws_secret_access_key=config-secret\n"
            "s3=\n  addressing_style=path\n"
        ),
        credentials="[work]\naws_access_key_id=shared-key\naws_secret_access_key=shared-secret\n",
        profile="work",
    )
    assert result["method"] == "shared-credentials-file"
    assert result["key"] == "shared-key"


@pytest.mark.parametrize("allow", [False, True])
def test_real_native_process_parser_with_closed_input(tmp_path: Path, allow: bool):
    process = tmp_path / "process.py"
    process.write_text(
        'import json,sys\nassert sys.stdin.read() == ""\n'
        'print(json.dumps({"Version":1,"AccessKeyId":"process-key","SecretAccessKey":"process-secret"}))\n'
    )
    result = native(
        tmp_path,
        config=f"[profile work]\ncredential_process = {sys.executable} {process}\n",
        profile="work",
        allow=allow,
    )
    if allow:
        assert result["method"] == "custom-process"
        assert result["key"] == "process-key"
    else:
        assert result["error"] == "OperatorImpactRequired"
    assert result["remaining"] == "synthetic-stdin-marker"


def test_real_native_credential_process_sigint_reaps_child(tmp_path: Path):
    process = tmp_path / "interrupting_process.py"
    pid_file = tmp_path / "child-pid"
    process.write_text(
        "import os,signal,sys,time\nfrom pathlib import Path\n"
        "Path(sys.argv[1]).write_text(str(os.getpid()))\n"
        "time.sleep(0.15)\nos.kill(os.getppid(), signal.SIGINT)\ntime.sleep(30)\n"
    )
    script = """
import json, os, signal
from contextlib import ExitStack
from pathlib import Path
from agentworks.plugins.aws.secrets_auth import _CheckedSession
cancelled = False
with ExitStack() as resources:
    session = _CheckedSession(resources, True, "work")
    session.guard_credentials("us-east-1")
    try:
        session.get_credentials()
    except KeyboardInterrupt:
        cancelled = True
pid = int(Path("child-pid").read_text())
try:
    waited, _ = os.waitpid(pid, os.WNOHANG)
except ChildProcessError:
    reaped = True
else:
    reaped = False
    # Clean up a regression's owned child before reporting the failed invariant.
    if waited == 0:
        try:
            os.kill(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        os.waitpid(pid, 0)
print(json.dumps({"cancelled": cancelled, "reaped": reaped}))
"""
    # The fresh child process uses a synthetic working directory and environment.
    script = "import os\nos.chdir(" + repr(str(tmp_path)) + ")\n" + script
    result = native(
        tmp_path,
        config=f"[profile work]\ncredential_process = {sys.executable} {process} {pid_file}\n",
        profile="work",
        allow=True,
        script=script,
    )
    assert result == {"cancelled": True, "reaped": True}


@pytest.mark.parametrize(
    "variable", ["AWS_CONFIG_FILE", "AWS_SHARED_CREDENTIALS_FILE", "BOTO_CONFIG", "AWS_CREDENTIAL_FILE"]
)
@pytest.mark.parametrize("alias", ["/dev/stdin", "/proc/self/fd/0"])
def test_reached_native_file_loaders_never_consume_regular_stdin(tmp_path: Path, variable: str, alias: str):
    result = native(tmp_path, extra={variable: alias})
    assert result["error"] == "OSError"
    assert result["remaining"] == "synthetic-stdin-marker"


def test_deferred_web_identity_checks_actual_token_read(tmp_path: Path):
    result = native(
        tmp_path,
        extra={"AWS_WEB_IDENTITY_TOKEN_FILE": "/dev/stdin", "AWS_ROLE_ARN": "arn:aws:iam::123456789012:role/test"},
    )
    assert result["error"] == "OSError"
    assert result["remaining"] == "synthetic-stdin-marker"


def test_container_token_file_is_checked_before_metadata_http(tmp_path: Path):
    result = native(
        tmp_path,
        extra={
            "AWS_CONTAINER_CREDENTIALS_FULL_URI": "http://127.0.0.1:9/credentials",
            "AWS_CONTAINER_AUTHORIZATION_TOKEN_FILE": "/dev/stdin",
        },
    )
    assert result["error"] == "OSError"
    assert result["remaining"] == "synthetic-stdin-marker"


def test_native_mfa_prompt_is_refused_without_reading_terminal(tmp_path: Path):
    result = native(
        tmp_path,
        config=(
            "[profile work]\nrole_arn=arn:aws:iam::123456789012:role/test\n"
            "source_profile=base\nmfa_serial=arn:aws:iam::123456789012:mfa/test\n"
        ),
        credentials="[base]\naws_access_key_id=base-key\naws_secret_access_key=base-secret\n",
        profile="work",
        allow=True,
    )
    assert result["error"] == "CredentialRetrievalError"
    assert result["remaining"] == "synthetic-stdin-marker"


def test_nested_source_profile_process_keeps_impact_guard(tmp_path: Path):
    result = native(
        tmp_path,
        config=(
            "[profile work]\nrole_arn=arn:aws:iam::123456789012:role/test\n"
            "source_profile=base\n[profile base]\ncredential_process=unreachable-process\n"
        ),
        profile="work",
    )
    assert result["error"] == "OperatorImpactRequired"
    assert result["remaining"] == "synthetic-stdin-marker"


def test_native_sso_cache_loader_refuses_descriptor_alias(tmp_path: Path):
    cache = tmp_path / ".aws" / "sso" / "cache"
    cache.mkdir(parents=True)
    start = "https://synthetic.awsapps.com/start"
    (cache / (hashlib.sha1(start.encode()).hexdigest() + ".json")).symlink_to("/dev/stdin")
    result = native(
        tmp_path,
        config=(
            "[profile work]\nsso_start_url=" + start + "\nsso_region=us-east-1\n"
            "sso_account_id=123456789012\nsso_role_name=test\n"
        ),
        profile="work",
    )
    # Native JSONFileCache projects an unreadable present cache as KeyError.
    assert result["error"] == "KeyError"
    assert result["remaining"] == "synthetic-stdin-marker"


def test_named_sso_refresh_preserves_native_cache_serialization_and_reloads(tmp_path: Path):
    cache = tmp_path / ".aws" / "sso" / "cache"
    cache.mkdir(parents=True)
    token_file = cache / (hashlib.sha1(b"synthetic-session").hexdigest() + ".json")
    token_file.write_text(
        json.dumps(
            {
                "accessToken": "synthetic-old-token",
                "expiresAt": "2030-01-02T03:09:05Z",
                "refreshToken": "synthetic-refresh",
                "clientId": "synthetic-client",
                "clientSecret": "synthetic-client-secret",
                "registrationExpiresAt": "2031-01-01T00:00:00Z",
            }
        )
    )
    script = """
import json
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path
from botocore.stub import Stubber
from agentworks.plugins.aws.secrets_auth import _CheckedSession
now = datetime(2030, 1, 2, 3, 4, 5, tzinfo=UTC)
operations = []
for operation in range(2):
    with ExitStack() as resources:
        session = _CheckedSession(resources, False, "work")
        original = session.create_client
        def create(service, **kwargs):
            operations.append(service)
            client = original(service, **kwargs)
            stub = Stubber(client)
            if service == "sso-oidc" and operation == 0:
                stub.add_response("create_token", {
                    "accessToken":"synthetic-new-token", "expiresIn":3600, "refreshToken":"synthetic-new-refresh"}, {
                    "grantType":"refresh_token", "clientId":"synthetic-client",
                    "clientSecret":"synthetic-client-secret", "refreshToken":"synthetic-refresh"})
            elif service == "sso":
                stub.add_response("get_role_credentials", {"roleCredentials":{
                    "accessKeyId":"synthetic-access-key", "secretAccessKey":"synthetic-secret-key",
                    "sessionToken":"synthetic-session-token", "expiration":1924992000000}}, {
                    "roleName":"test", "accountId":"123456789012", "accessToken":"synthetic-new-token"})
            stub.activate()
            resources.callback(stub.deactivate)
            return client
        session.create_client = create
        session.guard_credentials("us-east-1")
        provider = session.get_component("credential_provider").get_provider("sso")
        provider._token_provider._now = lambda: now
        credentials = session.get_credentials().get_frozen_credentials()
        assert credentials.access_key == "synthetic-access-key"
        saved = json.loads(Path(TOKEN_PATH).read_text())
        assert saved["accessToken"] == "synthetic-new-token"
print(json.dumps({"expires":saved["expiresAt"], "registration":saved["registrationExpiresAt"],
                  "refresh":saved["refreshToken"], "operations":operations}))
""".replace("TOKEN_PATH", repr(str(token_file)))
    result = native(
        tmp_path,
        profile="work",
        script=script,
        config=(
            "[profile work]\nsso_session=synthetic-session\nsso_account_id=123456789012\nsso_role_name=test\n"
            "[sso-session synthetic-session]\nsso_start_url=https://synthetic.awsapps.com/start\nsso_region=us-east-1\n"
        ),
    )
    assert result == {
        "expires": "2030-01-02T04:04:05Z",
        "registration": "2031-01-01T00:00:00Z",
        "refresh": "synthetic-new-refresh",
        "operations": ["sso", "sso-oidc", "sso"],
    }


def test_real_sdk_service_payload_and_metadata_lifecycle(tmp_path: Path):
    script = """
import json
from contextlib import ExitStack
from botocore.stub import Stubber
from botocore.credentials import create_credential_resolver
from agentworks.plugins.aws.secrets_auth import _CheckedSession
from agentworks.plugins.aws.secrets import _value
closed = []
with ExitStack() as resources:
    session = _CheckedSession(resources, False, None)
    resolver = create_credential_resolver(session, region_name="us-east-1")
    for provider in resolver.providers:
        if provider.METHOD in ("container-role", "iam-role"):
            fetcher = provider._fetcher if provider.METHOD == "container-role" else provider._role_fetcher
            original = fetcher._session.close
            def close(method=provider.METHOD, original=original):
                closed.append(method)
                original()
            fetcher._session.close = close
    session._guard(resolver.providers)
    session.register_component("credential_provider", resolver)
    client = session.create_client("secretsmanager", region_name="us-east-1")
    with Stubber(client) as stub:
        stub.add_response("get_secret_value", {"SecretBinary": b"c2VjcmV0"}, {"SecretId": "token"})
        value = _value(client.get_secret_value(SecretId="token"))
        stub.assert_no_pending_responses()
    timeouts = [client.meta.config.connect_timeout, client.meta.config.read_timeout]
print(json.dumps({"value": value, "closed": sorted(closed), "timeouts": timeouts}))
"""
    result = native(
        tmp_path,
        extra={"AWS_ACCESS_KEY_ID": "synthetic-key", "AWS_SECRET_ACCESS_KEY": "synthetic-secret"},
        script=script,
    )
    assert result == {"value": "c2VjcmV0", "closed": ["container-role", "iam-role"], "timeouts": [10, 30]}


def test_native_sso_missing_role_during_signing_cannot_fall_through_resolver(tmp_path: Path):
    start = "https://synthetic.awsapps.com/start"
    cache = tmp_path / ".aws" / "sso" / "cache"
    cache.mkdir(parents=True)
    (cache / (hashlib.sha1(start.encode()).hexdigest() + ".json")).write_text(
        json.dumps(
            {
                "accessToken": "synthetic-sso-token",
                "expiresAt": "2099-01-01T00:00:00Z",
            }
        )
    )
    script = """
import json
from botocore.stub import Stubber
from agentworks.plugins.aws import secrets_auth
from agentworks.plugins.aws.secrets import AwsSecretsManagerBackend
from agentworks.plugins.aws.secrets_config import AwsSecretsSourceConfig
from agentworks.capabilities.secret_backend import TtyInteractionAccess
from agentworks.capabilities.secret_backend.env_var import EnvVarBackend, EnvVarSourceConfig
from agentworks.resources.graph import Readiness
from agentworks.schema import CapabilityBlock
from agentworks.secrets import SecretDecl, SecretSourceDecl
from agentworks.secrets.resolve import ActiveSource, resolve_batch
operations = []
def factory(*, region, profile, allow_process, resources):
    session = secrets_auth._CheckedSession(resources, allow_process, profile)
    original = session.create_client
    def create(service, **kwargs):
        client = original(service, **kwargs)
        if service == "sso":
            operations.append(service)
            stub = Stubber(client)
            stub.add_client_error("get_role_credentials", service_error_code="ResourceNotFoundException",
                                  expected_params={"roleName":"test", "accountId":"123456789012",
                                                   "accessToken":"synthetic-sso-token"})
            stub.activate()
            resources.callback(stub.deactivate)
        return client
    session.create_client = create
    session.guard_credentials(region)
    return session.create_client("secretsmanager", region_name=region)
secrets_auth.secrets_client = factory
config = AwsSecretsSourceConfig(name="aws-secrets-manager", region="us-east-1", profile="work")
source = ActiveSource(source=SecretSourceDecl(name="work", backend=CapabilityBlock.of(
    "aws-secrets-manager", region="us-east-1", profile="work")),
    backend_class=AwsSecretsManagerBackend, config=config, readiness=Readiness.ready())
fallback = ActiveSource(source=SecretSourceDecl(name="env-var", backend=CapabilityBlock.of("env-var")),
    backend_class=EnvVarBackend, config=EnvVarSourceConfig(name="env-var"), readiness=Readiness.ready())
batch = resolve_batch([SecretDecl(name="token", description="test", backend_mappings={"work":"token"})],
    [source, fallback], tty_access=TtyInteractionAccess.DISABLED, interaction_broker=None)
outcome = batch.outcomes[0]
print(json.dumps({"status":outcome.status, "reason":outcome.result.reason,
                  "source":outcome.source, "operations":operations}))
"""
    result = native(
        tmp_path,
        config=(
            "[profile work]\nsso_start_url=" + start + "\nsso_region=us-east-1\n"
            "sso_account_id=123456789012\nsso_role_name=test\n"
        ),
        extra={"AW_SECRET_TOKEN": "fallback-value"},
        script=script,
    )
    assert result == {"status": "failed", "reason": "lookup-rejected", "source": "work", "operations": ["sso"]}
