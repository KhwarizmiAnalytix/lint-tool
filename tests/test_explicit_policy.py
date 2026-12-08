# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Any

import pytest
import usort

from lint_tool.adapters import (
    clangformat_linter,
    clangtidy_linter,
    flake8_linter,
    pyfmt_linter,
)


def test_clangformat_selects_explicit_root_style(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "example.cpp"
    source.write_bytes(b"int value;\n")
    commands = []

    def run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, source.read_bytes(), b"")

    monkeypatch.setattr(clangformat_linter, "run_command", run)
    config = str(tmp_path / ".clang-format")
    assert (
        clangformat_linter.check_file(str(source), "clang-format", 0, 10, config) == []
    )
    assert commands[0] == ["clang-format", f"--style=file:{config}", str(source)]
    clangformat_linter.check_file(str(source), "clang-format", 0, 10)
    assert commands[1] == ["clang-format", str(source)]


def test_clangtidy_selects_explicit_root_checks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / "example.cpp"
    source.write_text("int value;\n")
    commands = []

    def run(command: list[str]) -> subprocess.CompletedProcess[bytes]:
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, b"", b"")

    monkeypatch.setattr(clangtidy_linter, "run_command", run)
    monkeypatch.setattr(clangtidy_linter, "clang_tidy_major_version", lambda binary: 19)
    monkeypatch.setattr(clangtidy_linter, "extra_include_args", lambda: [])
    monkeypatch.setattr(clangtidy_linter, "header_filter_regex", lambda: "include")
    config = str(tmp_path / ".clang-tidy")
    assert (
        clangtidy_linter.check_file(str(source), "clang-tidy", tmp_path, set(), config)
        == []
    )
    assert f"--config-file={config}" in commands[0]


def test_clangtidy_resolves_relative_findings_without_changing_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Threaded checks resolve diagnostics without mutating global cwd."""
    build = tmp_path / "build"
    build.mkdir()
    source = tmp_path / "example.cpp"
    source.touch()
    monkeypatch.setattr(clangtidy_linter, "host_root", lambda: tmp_path)
    monkeypatch.setattr(clangtidy_linter, "clang_tidy_major_version", lambda binary: 19)
    monkeypatch.setattr(clangtidy_linter, "extra_include_args", lambda: [])
    monkeypatch.setattr(clangtidy_linter, "header_filter_regex", lambda: "include")

    def run(command: list[str]) -> subprocess.CompletedProcess[bytes]:
        return subprocess.CompletedProcess(
            command, 1, b"../example.cpp:3:2: error: finding [example-check]\n", b""
        )

    def unexpected_chdir(path: object) -> None:
        pytest.fail(f"clang-tidy changed global cwd to {path}")

    monkeypatch.setattr(clangtidy_linter, "run_command", run)
    monkeypatch.setattr(os, "chdir", unexpected_chdir)
    findings = clangtidy_linter.check_file(str(source), "clang-tidy", build, set())
    assert len(findings) == 1
    assert findings[0].path == str(source)
    assert findings[0].line == 3
    assert findings[0].description == "finding"


def test_flake8_selects_root_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    commands = []

    def run(command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(flake8_linter, "run_command", run)
    assert flake8_linter.check_files(["example.py"], None, {}, 0, ".flake8") == []
    assert "--config=.flake8" in commands[0]


def test_usort_uses_host_root_instead_of_nested_configuration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    roots = []
    monkeypatch.setattr(pyfmt_linter, "REPO_ROOT", tmp_path)

    def find(path: Path) -> str:
        roots.append(path)
        return "config"

    monkeypatch.setattr(usort.Config, "find", find)
    monkeypatch.setattr(usort, "usort_string", lambda content, **kwargs: content)
    assert pyfmt_linter.run_usort("pass\n", tmp_path / "nested/file.py") == "pass\n"
    assert roots == [tmp_path]
