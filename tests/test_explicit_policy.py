from __future__ import annotations

import subprocess

from lint_tool.adapters import (
    clangformat_linter,
    clangtidy_linter,
    flake8_linter,
    pyfmt_linter,
)


def test_clangformat_selects_explicit_root_style(tmp_path, monkeypatch):
    source = tmp_path / "example.cpp"
    source.write_bytes(b"int value;\n")
    commands = []

    def run(command, **kwargs):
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


def test_clangtidy_selects_explicit_root_checks(tmp_path, monkeypatch):
    source = tmp_path / "example.cpp"
    source.write_text("int value;\n")
    commands = []

    def run(command):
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


def test_flake8_selects_root_configuration(monkeypatch):
    commands = []

    def run(command, **kwargs):
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(flake8_linter, "run_command", run)
    assert flake8_linter.check_files(["example.py"], None, {}, 0, ".flake8") == []
    assert "--config=.flake8" in commands[0]


def test_usort_uses_host_root_instead_of_nested_configuration(tmp_path, monkeypatch):
    roots = []
    monkeypatch.setattr(pyfmt_linter, "REPO_ROOT", tmp_path)

    def find(path):
        roots.append(path)
        return "config"

    monkeypatch.setattr(pyfmt_linter.usort.Config, "find", find)
    monkeypatch.setattr(
        pyfmt_linter.usort, "usort_string", lambda content, **kwargs: content
    )
    assert pyfmt_linter.run_usort("pass\n", tmp_path / "nested/file.py") == "pass\n"
    assert roots == [tmp_path]
