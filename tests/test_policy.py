# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
import tomlkit

from lint_tool import policy
from tomlkit.exceptions import ParseError as TOMLParseError


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    root = tmp_path / "project"
    root.mkdir()
    (root / "pyproject.toml").write_text(
        '# Preserve this comment.\n[project]\nname = "example"\nversion = "1.0"\n'
        'requires-python = ">=3.9"\n\n'
        '[tool.pytest.ini_options]\ntestpaths = ["tests"]\n'
        '[tool.lint-tool]\nimport-allowlist = ["example"]\n',
        encoding="utf-8",
    )
    return root


def test_sync_preserves_metadata_and_is_idempotent(repository: Path) -> None:
    source = repository / "source.py"
    source.write_text("# untouched\n", encoding="utf-8")
    before = tomlkit.parse((repository / "pyproject.toml").read_text()).unwrap()
    assert policy.check(repository)
    policy.sync(repository)
    assert policy.check(repository) == []
    path = repository / "pyproject.toml"
    after = tomlkit.parse(path.read_text()).unwrap()
    assert before["project"] == after["project"]
    assert before["tool"]["pytest"] == after["tool"]["pytest"]
    assert before["tool"]["lint-tool"] == after["tool"]["lint-tool"]
    assert "# Preserve this comment." in path.read_text()
    assert source.read_text() == "# untouched\n"
    snapshot = {p: p.read_bytes() for p in repository.rglob("*") if p.is_file()}
    assert policy.sync(repository) == []
    assert all(path.read_bytes() == data for path, data in snapshot.items())


@pytest.mark.parametrize("filename", policy.profile_manifest()["files"])
def test_missing_and_changed_policy_files_fail(repository: Path, filename: str) -> None:
    policy.sync(repository)
    path = repository / filename
    content = path.read_text()
    path.unlink()
    assert any(item.path == str(path) for item in policy.check(repository))
    path.write_text(content + "# drift\n")
    assert any(item.path == str(path) for item in policy.check(repository))


@pytest.mark.parametrize("name", policy.MANAGED_TOOLS)
def test_changed_or_extra_tool_table_fails_and_sync_repairs(
    repository: Path, name: str
) -> None:
    policy.sync(repository)
    path = repository / "pyproject.toml"
    document = tomlkit.parse(path.read_text()).unwrap()
    document["tool"][name] = {"line-length": 120}
    path.write_text(tomlkit.dumps(document))
    assert any(f"tool.{name}" in item.description for item in policy.check(repository))
    policy.sync(repository)
    assert policy.check(repository) == []


@pytest.mark.parametrize("name", policy.CONFLICTING_FILES)
def test_conflicting_config_is_reported_and_removed(
    repository: Path, name: str
) -> None:
    policy.sync(repository)
    (repository / name).write_text("# override\n")
    assert policy.check(repository)
    policy.sync(repository)
    assert not (repository / name).exists()
    assert policy.check(repository) == []


def test_dry_run_never_writes(repository: Path) -> None:
    before = sorted(repository.rglob("*"))
    assert policy.sync(repository, dry_run=True)
    assert sorted(repository.rglob("*")) == before


def test_malformed_project_fails_before_any_writes(repository: Path) -> None:
    (repository / "pyproject.toml").write_text("[not valid")
    assert policy.check(repository)
    with pytest.raises(TOMLParseError):
        policy.sync(repository)
    assert not (repository / ".lintrunner.toml").exists()


def test_symlink_is_rejected_before_any_writes(
    repository: Path, tmp_path: Path
) -> None:
    external = tmp_path / "external"
    external.write_text("do not modify\n")
    (repository / ".clang-format").symlink_to(external)
    assert policy.check(repository)
    with pytest.raises(ValueError, match="symlink"):
        policy.sync(repository)
    assert external.read_text() == "do not modify\n"
    assert not (repository / ".lintrunner.toml").exists()


def test_parent_symlink_is_rejected(repository: Path, tmp_path: Path) -> None:
    (repository / "Scripts").symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(ValueError, match="symlink"):
        policy.sync(repository)
    assert not (tmp_path / "lint.py").exists()


def test_managed_directory_is_rejected_before_any_writes(repository: Path) -> None:
    (repository / ".clang-tidy").mkdir()
    with pytest.raises(ValueError, match="not a file"):
        policy.sync(repository)
    assert not (repository / ".lintrunner.toml").exists()


def test_invalid_parent_is_rejected_before_any_writes(repository: Path) -> None:
    (repository / ".github").write_text("not a directory")
    with pytest.raises(ValueError, match="not a directory"):
        policy.sync(repository)
    assert not (repository / ".lintrunner.toml").exists()


def test_scalar_tool_is_reported_before_any_writes(repository: Path) -> None:
    (repository / "pyproject.toml").write_text("tool = 1\n")
    assert policy.check(repository)
    with pytest.raises(ValueError, match="TOML table"):
        policy.sync(repository)
    assert not (repository / ".lintrunner.toml").exists()


def test_missing_repository_is_not_silently_created(tmp_path: Path) -> None:
    root = tmp_path / "missing"
    assert policy.check(root)
    with pytest.raises(ValueError, match="does not exist"):
        policy.sync(root)
    assert not root.exists()


def test_cli_multi_repo_json_and_dry_run(
    repository: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    second = tmp_path / "second"
    second.mkdir()
    assert policy.main(["check", str(repository), str(second), "--json"]) == 1
    assert json.loads(capsys.readouterr().out)
    assert policy.main(["sync", str(repository), "--dry-run"]) == 1
    assert policy.main(["sync", str(repository), str(second)]) == 0
    assert policy.main(["check", str(repository), str(second), "--json"]) == 0
    assert json.loads(capsys.readouterr().out.splitlines()[-1]) == []


def test_crlf_is_not_drift(repository: Path) -> None:
    policy.sync(repository)
    path = repository / ".clang-format"
    path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
    assert policy.check(repository) == []


def test_run_refuses_drift_before_invoking_lintrunner(
    repository: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unexpected(*args: object, **kwargs: object) -> None:
        pytest.fail("lintrunner must not run on divergent policy")

    monkeypatch.setattr(subprocess, "run", unexpected)
    assert policy.main(["run", str(repository), "--", "--all-files"]) == 1


def test_run_forwards_arguments_cwd_environment_and_exit_status(
    repository: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    policy.sync(repository)
    invocations = []

    def run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[None]:
        invocations.append((command, kwargs))
        return subprocess.CompletedProcess(command, 3)

    monkeypatch.setattr(subprocess, "run", run)
    assert (
        policy.main(["run", str(repository), "--", "--all-files", "--take", "RUFF"])
        == 3
    )
    command, kwargs = invocations[0]
    assert command[1:] == [
        "--configs=.lintrunner.toml",
        "--all-files",
        "--take",
        "RUFF",
    ]
    assert kwargs["cwd"] == repository
    assert kwargs["env"]["LINTRUNNER_HOST_ROOT"] == str(repository)


def test_run_keeps_init_subcommand_separate_from_configs(
    repository: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`init` after `--` must reach lintrunner as a subcommand, not a config."""
    policy.sync(repository)
    invocations: list[list[str]] = []

    def run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[None]:
        invocations.append(command)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(subprocess, "run", run)
    assert policy.main(["run", str(repository), "--", "init"]) == 0
    assert invocations[0][1:] == ["--configs=.lintrunner.toml", "init"]


def test_run_reports_missing_lintrunner(
    repository: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    policy.sync(repository)

    def missing(*args: object, **kwargs: object) -> None:
        raise FileNotFoundError("lintrunner missing")

    monkeypatch.setattr(subprocess, "run", missing)
    assert policy.main(["run", str(repository)]) == 1


def test_policy_linter_protocol_reports_drift(
    repository: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from lint_tool.adapters import policy_linter

    monkeypatch.setattr(policy_linter, "host_root", lambda: repository)
    policy_linter.main()
    findings = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert findings and all(item["code"] == "LINT_POLICY" for item in findings)
    assert all(item["severity"] == "error" for item in findings)
    policy.sync(repository)
    policy_linter.main()
    assert capsys.readouterr().out == ""


def test_all_32_reference_checks_and_enforcement_are_present() -> None:
    document = tomlkit.parse(
        policy.PROFILE.joinpath(".lintrunner.toml").read_text()
    ).unwrap()
    codes = [linter["code"] for linter in document["linter"]]
    assert len(codes) == len(set(codes)) == 33
    assert {
        "CLANGFORMAT",
        "CLANGTIDY",
        "MYPYSTRICT",
        "SHELLCHECK",
        "LINT_POLICY",
    } <= set(codes)
    for linter in document["linter"]:
        assert "third_party/**" in linter["exclude_patterns"]
        init = linter.get("init_command", [])
        if "lint_tool.adapters.pip_init" in init:
            assert all(
                "==" in dep for dep in init[init.index("--dry-run={{DRYRUN}}") + 1 :]
            )
