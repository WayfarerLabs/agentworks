"""Operation-owned native AWS credentials with checked file and process inputs.

The per-instance hooks below follow botocore 1.43.112. Native providers retain
their order, config parsing, identity selection and refresh logic. The adapter
changes only how reached file inputs, processes and MFA prompts are handled.
"""

from __future__ import annotations

import configparser
import io
import json
import os
import subprocess
from typing import TYPE_CHECKING, Any, cast

import boto3
from botocore.config import Config
from botocore.configloader import _parse_nested, build_profile_map
from botocore.credentials import (
    AssumeRoleProvider,
    AssumeRoleWithWebIdentityProvider,
    BotoProvider,
    ConfigProvider,
    ContainerProvider,
    InstanceMetadataProvider,
    OriginalEC2Provider,
    ProcessProvider,
    SharedCredentialProvider,
    SSOProvider,
    create_credential_resolver,
)
from botocore.exceptions import ConfigNotFound, ConfigParseError, CredentialRetrievalError
from botocore.session import Session
from botocore.tokens import SSOTokenProvider
from botocore.utils import JSONFileCache, parse_key_val_file_contents

from agentworks.capabilities.secret_backend.files import read_regular_file

if TYPE_CHECKING:
    from contextlib import ExitStack


class OperatorImpactRequired(Exception):
    """A reached native credential process needs operator impact permission."""


def _text_file(path: str) -> str:
    # Match native open(path): locale encoding and universal newlines.
    with io.TextIOWrapper(io.BytesIO(read_regular_file(path))) as stream:
        return stream.read()


def _raw_config(path: str | None, parse_subsections: bool = True) -> dict[str, Any]:
    if path is None:
        return {}
    expanded = os.path.expanduser(os.path.expandvars(path))
    try:
        text = _text_file(expanded)
    except FileNotFoundError:
        raise ConfigNotFound(path=expanded) from None
    parser = configparser.RawConfigParser()
    try:
        parser.read_string(text)
        parsed: dict[str, Any] = {}
        for section in parser.sections():
            parsed[section] = {}
            for option in parser.options(section):
                value: Any = parser.get(section, option)
                if parse_subsections and value.startswith("\n"):
                    value = _parse_nested(value)
                parsed[section][option] = value
        return parsed
    except (configparser.Error, UnicodeError, ValueError):
        raise ConfigParseError(path=expanded) from None


def _config(path: str) -> dict[str, Any]:
    return cast("dict[str, Any]", build_profile_map(_raw_config(path)))


class _CheckedCache(JSONFileCache):  # type: ignore[misc]
    def __getitem__(self, key: str) -> Any:
        try:
            return json.loads(_text_file(self._convert_cache_key(key)))
        except (OSError, ValueError):
            raise KeyError(key) from None


class _TokenLoader:
    def __init__(self, path: str) -> None:
        self._path = path

    def __call__(self) -> str:
        return _text_file(self._path)


class _CapturedProcess:
    def __init__(self, result: subprocess.CompletedProcess[bytes]) -> None:
        self.returncode = result.returncode
        self._stdout = result.stdout
        self._stderr = result.stderr

    def communicate(self) -> tuple[bytes, bytes]:
        return self._stdout, self._stderr


def _mfa_refused(prompt: str) -> str:
    raise CredentialRetrievalError(provider="assume-role", error_msg="interactive MFA is unavailable")


def _container_headers(provider: Any) -> dict[str, str] | None:
    token = None
    if provider.ENV_VAR_AUTH_TOKEN_FILE in provider._environ:
        token = _text_file(provider._environ[provider.ENV_VAR_AUTH_TOKEN_FILE])
    elif provider.ENV_VAR_AUTH_TOKEN in provider._environ:
        token = provider._environ[provider.ENV_VAR_AUTH_TOKEN]
    if token is not None:
        provider._validate_auth_token(token)
        return {"Authorization": token}
    return None


class _CheckedSession(Session):  # type: ignore[misc]
    _config: dict[str, Any] | None

    def __init__(self, resources: ExitStack, allow_process: bool, profile: str | None) -> None:
        super().__init__(profile=profile)
        self._resources = resources
        self._allow_process = allow_process
        self._owned_http: set[int] = set()
        self.set_default_client_config(
            Config(connect_timeout=10, read_timeout=30, retries={"max_attempts": 2, "mode": "standard"})
        )

    @property
    def full_config(self) -> dict[str, Any]:
        if self._config is None:
            try:
                self._config = _config(self.get_config_variable("config_file"))
            except ConfigNotFound:
                self._config = {"profiles": {}}
            try:
                profiles = _raw_config(self.get_config_variable("credentials_file"))
                for name, values in profiles.items():
                    self._config["profiles"].setdefault(name, {}).update(values)
            except ConfigNotFound:
                pass
        return self._config

    def create_client(self, *args: Any, **kwargs: Any) -> Any:
        client = super().create_client(*args, **kwargs)
        self._resources.callback(client.close)
        return client

    def _process(self, args: list[str], **kwargs: Any) -> _CapturedProcess:
        if not self._allow_process:
            raise OperatorImpactRequired
        result = subprocess.run(
            args,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=10,
            check=False,
            start_new_session=os.name == "posix",
            creationflags=getattr(subprocess, "DETACHED_PROCESS", 0)
            | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        )
        return _CapturedProcess(result)

    def _guard(self, providers: list[Any]) -> list[Any]:
        for provider in providers:
            if isinstance(provider, SharedCredentialProvider):
                provider._ini_parser = _raw_config
            elif isinstance(provider, ConfigProvider):
                provider._config_parser = _config
            elif isinstance(provider, BotoProvider):
                provider._ini_parser = _raw_config
            elif isinstance(provider, OriginalEC2Provider):
                provider._parser = lambda path: parse_key_val_file_contents(_text_file(path))
            elif isinstance(provider, ProcessProvider):
                provider._popen = self._process
            elif isinstance(provider, AssumeRoleWithWebIdentityProvider):
                provider._token_loader_cls = _TokenLoader
            elif isinstance(provider, InstanceMetadataProvider):
                self._own_http(provider._role_fetcher._session)
            elif isinstance(provider, ContainerProvider):
                self._own_http(provider._fetcher._session)
                provider._build_headers = lambda provider=provider: _container_headers(provider)
            elif isinstance(provider, SSOProvider):
                cache = _CheckedCache(provider._SSO_TOKEN_CACHE_DIR)
                provider._token_cache = cache
                provider._token_provider = SSOTokenProvider(self, cache=cache, profile_name=provider._profile_name)
            elif provider.METHOD == "login":
                provider._token_cache = _CheckedCache(provider._token_cache._working_dir)
            elif isinstance(provider, AssumeRoleProvider):
                provider._prompter = _mfa_refused
                builder = provider._profile_provider_builder
                native = builder.providers

                def guarded_profiles(*args: Any, _native: Any = native, **kwargs: Any) -> list[Any]:
                    return self._guard(_native(*args, **kwargs))

                builder.providers = guarded_profiles
        return providers

    def _own_http(self, session: Any) -> None:
        if id(session) not in self._owned_http:
            self._owned_http.add(id(session))
            self._resources.callback(session.close)

    def guard_credentials(self, region: str) -> None:
        resolver = create_credential_resolver(self, region_name=region)
        self._guard(resolver.providers)
        self.register_component("credential_provider", resolver)


def secrets_client(*, region: str, profile: str | None, allow_process: bool, resources: ExitStack) -> Any:
    """Construct one native session and own every service or credential client."""
    native = _CheckedSession(resources, allow_process, profile)
    native.guard_credentials(region)
    session = boto3.Session(botocore_session=native)
    return session.client("secretsmanager", region_name=region, config=Config(ignore_configured_endpoint_urls=True))
