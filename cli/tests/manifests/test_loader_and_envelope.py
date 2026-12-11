"""Loader walk semantics and envelope validation (resource-manifests SDD,
Phase 2)."""

from __future__ import annotations

from pathlib import Path
from textwrap import dedent

import pytest

from agentworks.errors import ConfigError
from agentworks.manifests import load_manifests


def _write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dedent(text))


def _secret_doc(name: str, description: str = "d") -> str:
    return f"""
    apiVersion: agentworks/v1
    kind: secret
    metadata:
      name: {name}
      description: {description}
    spec: {{}}
    """


def test_missing_directory_is_empty(tmp_path: Path) -> None:
    manifests = load_manifests(tmp_path / "resources")
    assert manifests.entries == ()
    assert manifests.issues == ()


def test_walk_order_is_lexicographic_and_skips_dotfiles(tmp_path: Path) -> None:
    root = tmp_path / "resources"
    _write(root, "b/later.yaml", _secret_doc("from-b"))
    _write(root, "a.yaml", _secret_doc("from-a"))
    _write(root, "a2.yml", _secret_doc("from-a2"))
    _write(root, ".hidden.yaml", _secret_doc("hidden"))
    _write(root, ".git/config.yaml", _secret_doc("also-hidden"))
    _write(root, "notes.txt", "not a manifest")

    manifests = load_manifests(root)
    assert [e.name for e in manifests.entries] == ["from-a", "from-a2", "from-b"]


def test_multi_document_lines_are_accurate(tmp_path: Path) -> None:
    root = tmp_path / "resources"
    _write(
        root,
        "secrets.yaml",
        """
        apiVersion: agentworks/v1
        kind: secret
        metadata:
          name: one
          description: d
        spec: {}
        ---
        apiVersion: agentworks/v1
        kind: secret
        metadata:
          name: two
          description: d
        spec: {}
        """,
    )
    manifests = load_manifests(root)
    lines = {e.name: e.location.line for e in manifests.entries}
    assert lines["one"] == 2
    assert lines["two"] == 9


def test_empty_documents_are_skipped(tmp_path: Path) -> None:
    root = tmp_path / "resources"
    _write(root, "a.yaml", "---\n" + _secret_doc("real") + "\n---\n")
    manifests = load_manifests(root)
    assert [e.name for e in manifests.entries] == ["real"]


def test_duplicate_across_files_cites_both_locations(tmp_path: Path) -> None:
    root = tmp_path / "resources"
    _write(root, "a.yaml", _secret_doc("npm-token"))
    _write(root, "b.yaml", _secret_doc("npm-token"))
    with pytest.raises(ConfigError) as exc:
        load_manifests(root)
    message = str(exc.value)
    assert "duplicate secret" in message
    assert "a.yaml" in message
    assert "b.yaml" in message


def test_duplicate_within_one_file_errors(tmp_path: Path) -> None:
    root = tmp_path / "resources"
    _write(root, "a.yaml", _secret_doc("npm-token") + "\n---\n" + _secret_doc("npm-token"))
    with pytest.raises(ConfigError, match="duplicate secret"):
        load_manifests(root)


def test_long_secret_name_over_username_cap_loads(tmp_path: Path) -> None:
    """Issue #275: secret names use the larger secret cap, not the 30-char
    username cap. A >30 name (e.g. the git-token-<credential> default) loads."""
    root = tmp_path / "resources"
    long_name = "git-token-github-fg-wf-agw-tester"  # 33 chars
    assert len(long_name) > 30
    _write(root, "a.yaml", _secret_doc(long_name))
    manifests = load_manifests(root)
    assert [e.name for e in manifests.entries] == [long_name]


def test_secret_name_over_secret_cap_errors(tmp_path: Path) -> None:
    """A secret name beyond the secret cap (253) is still rejected, with the
    document location and the correct (secret) max in the message."""
    from agentworks.naming import MAX_SECRET_NAME_LENGTH

    root = tmp_path / "resources"
    _write(root, "a.yaml", _secret_doc("s" * (MAX_SECRET_NAME_LENGTH + 1)))
    with pytest.raises(ConfigError) as exc:
        load_manifests(root)
    message = str(exc.value)
    assert "is too long" in message
    assert f"max {MAX_SECRET_NAME_LENGTH}" in message
    assert "a.yaml:2" in message


def test_invalid_yaml_reports_location(tmp_path: Path) -> None:
    root = tmp_path / "resources"
    _write(root, "bad.yaml", "apiVersion: [unclosed\n")
    with pytest.raises(ConfigError, match="invalid YAML"):
        load_manifests(root)


@pytest.mark.parametrize(
    ("mutation", "match"),
    [
        ("apiVersion: agentworks/v2", 'apiVersion must be "agentworks/v1"'),
        ("kind: 12", "kind is required"),
        ("extra: true", "unknown manifest key"),
    ],
)
def test_envelope_rejections(tmp_path: Path, mutation: str, match: str) -> None:
    root = tmp_path / "resources"
    base = dedent(
        """
        apiVersion: agentworks/v1
        kind: secret
        metadata:
          name: s1
          description: d
        spec: {}
        """
    )
    if mutation.startswith("apiVersion"):
        text = base.replace("apiVersion: agentworks/v1", mutation)
    elif mutation.startswith("kind"):
        text = base.replace("kind: secret", mutation)
    else:
        text = base + mutation + "\n"
    _write(root, "a.yaml", text)
    with pytest.raises(ConfigError, match=match):
        load_manifests(root)


def test_unknown_kind_gets_kebab_hint(tmp_path: Path) -> None:
    root = tmp_path / "resources"
    _write(
        root,
        "a.yaml",
        _secret_doc("s1").replace("kind: secret", "kind: vm_template"),
    )
    with pytest.raises(ConfigError, match="unknown kind") as exc:
        load_manifests(root)
    assert exc.value.hint is not None
    assert "vm-template" in exc.value.hint


#: The mise fields' TYPE rejections, which nothing else pins: a table and a
#: number where a string belongs.
#:
#: The four VALUE rejections that stood beside them are gone. Each was a
#: substring match on a message the per-kind spec suites already assert
#: WHOLE, through the same ``decode_document`` this path calls, so every
#: mutation they caught (dropping the check, rewording it) reddens those
#: too: ``test_spec_admin_and_console.py::test_a_bad_mise_package_says_what
#: _the_syntax_is`` and ``::test_a_bad_mise_install_before_says_what_it
#: _accepts`` and ``::test_a_bad_mise_lockfile_carries_the_source_refs_own
#: _message``, plus ``test_spec_templates.py``'s agent-template twin. That
#: a decode error surfaces THROUGH the loader with its location is pinned
#: once, by ``test_an_unknown_spec_key_is_a_located_error`` below.
@pytest.mark.parametrize(
    ("kind", "field", "value", "match"),
    [
        ("admin-template", "mise_lockfile", "{path: lock}", "mise_lockfile: must be a string"),
        ("agent-template", "mise_install_before", "7", "mise_install_before: must be a string"),
    ],
)
def test_mise_inputs_fail_at_manifest_decode(tmp_path: Path, kind: str, field: str, value: str, match: str) -> None:
    root = tmp_path / "resources"
    _write(
        root,
        "mise.yaml",
        f"""
        apiVersion: agentworks/v1
        kind: {kind}
        metadata:
          name: default
        spec:
          {field}: {value}
        """,
    )

    with pytest.raises(ConfigError, match=match):
        load_manifests(root)


def test_no_capability_kind_can_be_declared(tmp_path: Path) -> None:
    """A capability kind is code the app provides, so a document of one
    gets the permanent R3 envelope error.

    Over EVERY capability kind the registry holds rather than the two that
    happened to have a test each (``secret-backend``, which became a
    capability in the 2026-07-07 collapse, and
    ``git-credential-provider``): the rule is the category's, so a new
    capability kind is covered the day it is registered rather than the
    day someone remembers to add a case.
    """
    from agentworks.resources import KIND_REGISTRY

    capability_kinds = [kind for kind, handler in KIND_REGISTRY.items() if handler.category == "capability"]
    assert len(capability_kinds) >= 4, "non-vacuity: an empty list would pass the loop below"

    root = tmp_path / "resources"
    for kind in capability_kinds:
        _write(
            root,
            "a.yaml",
            f"""
            apiVersion: agentworks/v1
            kind: {kind}
            metadata:
              name: whatever
            spec: {{}}
            """,
        )
        with pytest.raises(ConfigError, match="provided by the app"):
            load_manifests(root)


def test_singleton_kind_rejects_non_default_name(tmp_path: Path) -> None:
    # named-console-template has no selector yet (its half of issue #165
    # ships separately), so a non-default name is still dead config.
    root = tmp_path / "resources"
    _write(
        root,
        "a.yaml",
        """
        apiVersion: agentworks/v1
        kind: named-console-template
        metadata:
          name: custom
        spec: {}
        """,
    )
    with pytest.raises(ConfigError, match='accepts only metadata.name "default"'):
        load_manifests(root)


def test_named_admin_template_is_accepted(tmp_path: Path) -> None:
    # admin-template graduated out of the no-selector set: `vm create
    # --admin-template` now selects a named admin-template, so a
    # non-default declaration is live config, not rejected.
    root = tmp_path / "resources"
    _write(
        root,
        "a.yaml",
        """
        apiVersion: agentworks/v1
        kind: admin-template
        metadata:
          name: work
        spec: {}
        """,
    )
    manifests = load_manifests(root)
    assert [(e.kind, e.name) for e in manifests.entries] == [("admin-template", "work")]


def test_unknown_metadata_key_rejected(tmp_path: Path) -> None:
    root = tmp_path / "resources"
    _write(
        root,
        "a.yaml",
        """
        apiVersion: agentworks/v1
        kind: secret
        metadata:
          name: s1
          description: d
          labels: {a: b}
        spec: {}
        """,
    )
    with pytest.raises(ConfigError, match="unknown metadata key"):
        load_manifests(root)


def test_missing_spec_key_rejected(tmp_path: Path) -> None:
    root = tmp_path / "resources"
    _write(
        root,
        "a.yaml",
        """
        apiVersion: agentworks/v1
        kind: secret
        metadata:
          name: s1
          description: d
        """,
    )
    with pytest.raises(ConfigError, match="spec is required"):
        load_manifests(root)


def test_duplicate_mapping_key_rejected(tmp_path: Path) -> None:
    root = tmp_path / "resources"
    _write(
        root,
        "a.yaml",
        """
        apiVersion: agentworks/v1
        kind: secret
        metadata:
          name: s1
          description: first
          description: second
        spec: {}
        """,
    )
    with pytest.raises(ConfigError, match="duplicate mapping key"):
        load_manifests(root)


def test_unhashable_mapping_key_surfaces_clean_error(tmp_path: Path) -> None:
    """An unhashable YAML key (e.g. a ``!!set``) must surface as a clean
    ConfigError from the base loader's unhashable-key handling, not a
    raw TypeError from the duplicate-key check (Copilot review find)."""
    root = tmp_path / "resources"
    _write(
        root,
        "a.yaml",
        """
        apiVersion: agentworks/v1
        kind: secret
        metadata:
          name: s1
          ? !!set {a: null}
          : value
        spec: {}
        """,
    )
    with pytest.raises(ConfigError, match="unhashable"):
        load_manifests(root)


def test_walk_order_is_files_first_per_directory(tmp_path: Path) -> None:
    """Per directory: files by name, then subdirectories by name
    (recursively). Root files precede nested ones, and ``a/`` sorts
    before ``a-b/`` component-wise."""
    root = tmp_path / "resources"
    _write(root, "z.yaml", _secret_doc("root-z"))
    _write(root, "a.yaml", _secret_doc("root-a"))
    _write(root, "a/x.yaml", _secret_doc("from-a-dir"))
    _write(root, "a-b/x.yaml", _secret_doc("from-a-dash-b"))
    manifests = load_manifests(root)
    assert [e.name for e in manifests.entries] == [
        "root-a",
        "root-z",
        "from-a-dir",
        "from-a-dash-b",
    ]


def test_merge_keys_rejected(tmp_path: Path) -> None:
    root = tmp_path / "resources"
    _write(
        root,
        "a.yaml",
        """
        apiVersion: agentworks/v1
        kind: vm-template
        metadata:
          name: dev
        spec:
          env:
            <<: {A: "1"}
            B: "2"
        """,
    )
    with pytest.raises(ConfigError, match="merge keys"):
        load_manifests(root)


def test_an_unknown_spec_key_is_a_located_error(tmp_path: Path) -> None:
    """FR12's flip: it used to be a warning beside a config that loaded
    anyway. It still carries the document's file and line, and it names
    the fields that ARE valid."""
    root = tmp_path / "resources"
    _write(
        root,
        "a.yaml",
        """
        apiVersion: agentworks/v1
        kind: secret
        metadata:
          name: s1
          description: d
        spec:
          bogus: 1
        """,
    )
    with pytest.raises(ConfigError) as caught:
        load_manifests(root)

    assert str(caught.value).endswith(
        "a.yaml:2: secret/s1.bogus: unknown field; expected one of: backend_mappings, encoding, hint"
    )


def test_an_advisory_carries_the_documents_location(tmp_path: Path) -> None:
    """The warning channel that survives the flip is still navigable: an
    operator reads a file and a line, not just a resource name."""
    root = tmp_path / "resources"
    _write(
        root,
        "a.yaml",
        """
        apiVersion: agentworks/v1
        kind: vm-template
        metadata:
          name: t1
        spec:
          env:
            AGENTWORKS_VM: override
        """,
    )
    manifests = load_manifests(root)

    assert len(manifests.issues) == 1
    assert "a.yaml:2: vm-template/t1.env sets agentworks-managed identity variable" in manifests.issues[0]
