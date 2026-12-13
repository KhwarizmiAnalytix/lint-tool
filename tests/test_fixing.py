# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any, Optional

import pytest
import tomlkit

from lint_tool import fixing, policy


def finding(
    path: Optional[str],
    code: str,
    original: Optional[str] = None,
    replacement: Optional[str] = None,
    name: str = "format",
) -> dict[str, Any]:
    return {
        "path": path,
        "line": None,
        "code": code,
        "name": name,
        "description": "details",
        "original": original,
        "replacement": replacement,
    }


def git(root: Path, *arguments: str) -> str:
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@localhost", *arguments],
        cwd=root,
        capture_output=True,
        check=True,
        text=True,
    ).stdout


@pytest.fixture
def repository(tmp_path: Path) -> Path:
    root = tmp_path.resolve() / "project"
    root.mkdir()
    (root / "pyproject.toml").write_text('[project]\nname = "example"\n')
    (root / "module.py").write_text("x=1\n")
    policy.sync(root)
    git(root, "init", "--quiet")
    git(root, "add", "--all")
    git(root, "commit", "--quiet", "--no-verify", "--message=base")
    return root


@pytest.fixture
def fake_lint(monkeypatch: pytest.MonkeyPatch) -> None:
    """Report one PYFMT patch until module.py is formatted."""

    def lint(root: Path, *options: str) -> list[dict[str, Any]]:
        path = root / "module.py"
        if path.read_text() == "x = 1\n":
            return []
        return [finding(str(path), "PYFMT", "x=1\n", "x = 1\n")]

    monkeypatch.setattr(fixing, "lint", lint)


@pytest.mark.parametrize(
    "path",
    [
        "data/ibor-index.tsv",
        "Testing/Reference/fpml/ird-ex01.xml",
        "tests/golden/python/module.cpp",
        "tests/fixtures/demo/date.h",
    ],
)
def test_reference_data_is_protected(path: str) -> None:
    assert fixing.is_protected(path)


def test_source_is_fixable_unless_excluded() -> None:
    # A file name, unlike a directory, says nothing about its purpose.
    assert not fixing.is_protected("src/reference.py")
    assert not fixing.is_protected("src/generated/api.h")
    assert fixing.is_protected("src/generated/api.h", ["src/generated/*"])


def test_exclusions_are_read_and_validated(tmp_path: Path) -> None:
    assert fixing.excluded_patterns(tmp_path) == []
    path = tmp_path / "pyproject.toml"
    path.write_text('[tool.lint-tool]\nfix-exclude = ["gen/*"]\n')
    assert fixing.excluded_patterns(tmp_path) == ["gen/*"]
    path.write_text('[tool.lint-tool]\nfix-exclude = "gen/*"\n')
    with pytest.raises(ValueError, match="string array"):
        fixing.excluded_patterns(tmp_path)


@pytest.mark.parametrize(
    ("original", "replacement", "expected"),
    [
        ("import b\nimport a\nx=1\n", "import a\nimport b\n\nx = 1\n", True),
        ('def f():\n  """Doc.  """\n', 'def f():\n    """Doc."""\n', True),
        ('x = "isort: split"\n', 'x = "usort: skip"\n', False),
        ("x = 1\n", "x = 2\n", False),
        ("x = 1\n", "x = (\n", False),
    ],
)
def test_same_python(original: str, replacement: str, expected: bool) -> None:
    assert fixing.same_python(original, replacement) is expected


def test_only_safe_patches_are_applied(tmp_path: Path) -> None:
    root = tmp_path.resolve()
    contents = {
        "ok.h": "a \n",
        "stale.h": "changed\n",
        "table.txt": "a\tb\n",
        "notes.md": "line  \n",
        "data.tsv": "a\n\n",
        "literal.py": 'x = "a"\n',
    }
    for name, content in contents.items():
        (root / name).write_text(content)
    outside = tmp_path.parent / "outside.h"
    outside.write_text("a \n")
    findings = [
        finding(str(root / "ok.h"), "SPACES", "a \n", "a\n"),
        finding(str(root / "stale.h"), "CLANGFORMAT", "old\n", "new\n"),
        finding(str(root / "table.txt"), "TABS", "a\tb\n", "a  b\n"),
        finding(str(root / "notes.md"), "SPACES", "line  \n", "line\n"),
        finding(str(root / "data.tsv"), "NEWLINE", "a\n\n", "a\n"),
        finding(str(root / "literal.py"), "PYFMT", 'x = "a"\n', 'x = "b"\n'),
        finding(str(outside), "SPACES", "a \n", "a\n"),
        finding(None, "CLANGFORMAT"),
    ]
    assert fixing.apply_patches(root, findings) == ["ok.h"]
    assert (root / "ok.h").read_text() == "a\n"
    for name in contents.keys() - {"ok.h"}:
        assert (root / name).read_text() == contents[name]
    assert outside.read_text() == "a \n"


def test_patches_preserve_line_endings(tmp_path: Path) -> None:
    root = tmp_path.resolve()
    (root / "a.h").write_bytes(b"a \r\n")
    patch = finding("a.h", "CLANGFORMAT", "a \r\n", "a\r\n")
    assert fixing.apply_patches(root, [patch]) == ["a.h"]
    assert (root / "a.h").read_bytes() == b"a\r\n"


def test_classifiers_are_added_inside_the_project_table(tmp_path: Path) -> None:
    path = tmp_path / "pyproject.toml"
    path.write_text(
        '# Keep.\n[project]\nname = "x"\n\n[project.urls]\nSource = "u"\n\n'
        "[tool.other]\na = 1\n"
    )
    fixing.add_classifiers(path)
    document = tomlkit.parse(path.read_text()).unwrap()
    assert document["project"]["classifiers"] == ["Programming Language :: Python :: 3"]
    assert document["project"]["urls"] == {"Source": "u"}
    assert document["tool"] == {"other": {"a": 1}}
    assert path.read_text().startswith("# Keep.\n")
    written = path.read_bytes()
    fixing.add_classifiers(path)
    assert path.read_bytes() == written


def test_classifiers_need_a_project_table(tmp_path: Path) -> None:
    path = tmp_path / "pyproject.toml"
    path.write_text("[tool.other]\na = 1\n")
    fixing.add_classifiers(path)
    assert path.read_text() == "[tool.other]\na = 1\n"


def test_gitmodules_are_indented_with_tabs(tmp_path: Path) -> None:
    path = tmp_path / ".gitmodules"
    path.write_text('[submodule "a"]\n    path = a b\n\turl = u\n')
    fixing.indent_gitmodules(path)
    assert path.read_text() == '[submodule "a"]\n\tpath = a b\n\turl = u\n'


def test_lint_crash_is_not_a_clean_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def run(command: list[str], **_: Any) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess(command, 1, b"", b"bad config")

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(ValueError, match="bad config"):
        fixing.lint(tmp_path)


def test_ruff_failure_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def run(command: list[str], **_: Any) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess(command, 2, b"", b"No module named ruff")

    monkeypatch.setattr(subprocess, "run", run)
    fixing.annotate_returns(tmp_path, [])
    with pytest.raises(ValueError, match="No module named ruff"):
        fixing.annotate_returns(tmp_path, ["a.py"])


@pytest.mark.usefixtures("fake_lint")
def test_fix_changes_files_without_committing(repository: Path) -> None:
    head = git(repository, "rev-parse", "HEAD")
    report = fixing.fix(repository)
    assert (report.before, report.after) == ({"PYFMT": 1}, {})
    assert report.changed == ["module.py"]
    assert (repository / "module.py").read_text() == "x = 1\n"
    assert git(repository, "rev-parse", "HEAD") == head
    assert git(repository, "diff", "--cached") == ""


@pytest.mark.usefixtures("fake_lint")
def test_source_of_a_golden_copy_is_left_alone(repository: Path) -> None:
    golden = repository / "tests/golden"
    golden.mkdir(parents=True)
    (golden / "copy.py").write_text("x=1\n")
    git(repository, "add", "--all")
    git(repository, "commit", "--quiet", "--no-verify", "--message=golden")
    assert fixing.protected_sources(repository, []) == ["module.py"]
    report = fixing.fix(repository)
    assert report.changed == []
    assert report.after == {"PYFMT": 1}


@pytest.mark.usefixtures("fake_lint")
def test_dry_run_prints_diff_and_changes_nothing(
    repository: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert fixing.main(["--dry-run", str(repository)]) == 0
    assert "+x = 1" in capsys.readouterr().out
    assert (repository / "module.py").read_text() == "x=1\n"
    assert git(repository, "status", "--porcelain") == ""


@pytest.mark.usefixtures("fake_lint")
@pytest.mark.parametrize("ignored", [True, False])
def test_dry_run_omits_downloaded_binaries(repository: Path, ignored: bool) -> None:
    if ignored:
        (repository / ".gitignore").write_text(".lintbin/\n")
    (repository / ".lintbin").mkdir()
    (repository / ".lintbin/tool").write_text("downloaded")
    report = fixing.preview(repository)
    assert report.changed == ["module.py"]
    assert "module.py" in report.diff
    assert "downloaded" not in report.diff
    assert (repository / ".lintbin/tool").exists()


@pytest.mark.usefixtures("fake_lint")
def test_uncommitted_changes_are_refused(repository: Path) -> None:
    (repository / ".lintbin").mkdir()
    (repository / ".lintbin/tool").write_text("downloaded")
    (repository / "new.txt").write_text("mine\n")
    with pytest.raises(ValueError, match="Uncommitted changes"):
        fixing.fix(repository)
    assert (repository / "module.py").read_text() == "x=1\n"
    report = fixing.fix(repository, allow_dirty=True)
    assert report.changed == ["module.py", "new.txt"]


@pytest.mark.usefixtures("fake_lint")
def test_one_bad_repository_does_not_stop_the_others(
    repository: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert fixing.main(["--json", str(tmp_path / "missing"), str(repository)]) == 1
    bad, good = json.loads(capsys.readouterr().out)
    assert "policy sync" in bad["error"]
    assert good["error"] is None
    assert good["changed"] == ["module.py"]


def test_remaining_findings_and_failed_tools_are_reported(
    repository: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    calls: list[tuple[str, ...]] = []

    def lint(root: Path, *options: str) -> list[dict[str, Any]]:
        calls.append(options)
        return [finding(None, "ACTIONLINT", name=fixing.COMMAND_FAILED)]

    monkeypatch.setattr(fixing, "lint", lint)
    assert fixing.main(["--verbose", "--skip", "CLANGTIDY,PYFMT", str(repository)]) == 1
    output = capsys.readouterr().out
    assert "could not run: ACTIONLINT" in output
    assert "<repository>:1: ACTIONLINT command-failed: details" in output
    assert "Not checked (--skip): CLANGTIDY, PYFMT" in output
    assert calls[0] == calls[-1] == ("--skip=CLANGTIDY,PYFMT",)
    assert "PYFMT" not in calls[1][0]
