# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Regression tests for bounded grep patches and command failures."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from lint_tool.adapters import grep_linter


def test_patch_is_emitted_once_per_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Keep every offending line while generating a single whole-file patch."""
    source = tmp_path / "data.tsv"
    source.write_text("a\tb\nc\td\n", encoding="utf-8")
    commands: list[list[str]] = []

    def run(command: list[str]) -> subprocess.CompletedProcess[bytes]:
        commands.append(command)
        output = (
            f"{source}:1:a\tb\n{source}:2:c\td\n".encode()
            if command[0] == "grep"
            else b"a  b\nc  d\n"
        )
        return subprocess.CompletedProcess(command, 0, output, b"")

    monkeypatch.setattr(grep_linter, "run_command", run)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "grep_linter",
            "--pattern=\t",
            "--replace-pattern=s/\t/  /g",
            "--linter-name=TABS",
            "--error-name=tabs",
            "--error-description=Use spaces",
            str(source),
        ],
    )
    grep_linter.main()
    findings = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert [finding["line"] for finding in findings] == [1, 2]
    assert [finding["replacement"] for finding in findings] == ["a  b\nc  d\n", None]
    assert sum(command[0] == "sed" for command in commands) == 1
    assert source.read_text(encoding="utf-8") == "a\tb\nc\td\n"


def test_failed_replacement_is_reported(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A failing sed invocation must not propose an empty replacement."""
    source = tmp_path / "example.txt"
    source.write_text("text \n", encoding="utf-8")
    monkeypatch.setattr(
        grep_linter,
        "run_command",
        lambda command: subprocess.CompletedProcess(
            command, 1, b"", b"invalid expression"
        ),
    )
    finding = grep_linter.lint_file(
        f"{source}:1:text ", "", "invalid", "SPACES", "spaces", "Use spaces"
    )
    assert finding is not None
    assert finding.name == "command-failed"
    assert finding.replacement is None
    assert "invalid expression" in str(finding.description)


def test_windows_drive_path_keeps_line_number() -> None:
    """Colons in Windows drive paths are part of the filename."""
    assert grep_linter.parse_match(r"C:\repo\source.cpp:12:value: text") == (
        r"C:\repo\source.cpp",
        12,
    )


def test_filename_only_match() -> None:
    """The match-first-only option emits filenames without line metadata."""
    assert grep_linter.parse_match("source.cpp") == ("source.cpp", None)


def test_suppression_directives_are_comments_not_strings(tmp_path: Path) -> None:
    """Linter implementations may mention directive names without using them."""
    source = tmp_path / "adapter.py"
    source.write_text(
        '"""The noqa directive is disallowed."""\n'
        'value = "# noqa"\n'
        "other = 1  # noqa: F401\n",
        encoding="utf-8",
    )
    assert grep_linter.matching_comment_lines(str(source), "noqa") == {3}


def test_required_pattern_reports_only_missing_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Required headers must be reported when absent, preserving existing licenses."""
    source = tmp_path / "missing.cpp"
    source.write_text("int value;\n", encoding="utf-8")
    commands: list[list[str]] = []

    def run(command: list[str]) -> subprocess.CompletedProcess[bytes]:
        commands.append(command)
        return subprocess.CompletedProcess(command, 1, f"{source}\n".encode(), b"")

    monkeypatch.setattr(grep_linter, "run_command", run)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "grep_linter",
            "--require-match",
            "--pattern=Copyright",
            "--linter-name=COPYRIGHT",
            "--error-name=missing header",
            "--error-description=Add a license header",
            str(source),
        ],
    )
    grep_linter.main()
    finding = json.loads(capsys.readouterr().out)
    assert finding["path"] == str(source)
    assert finding["line"] is None
    assert "--files-without-match" in commands[0]
