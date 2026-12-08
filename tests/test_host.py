# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

from __future__ import annotations

from pathlib import Path

import pytest

from lint_tool.adapters._linter.host import (
    compile_commands_dir,
    header_filter_regex,
    host_root,
)
from lint_tool.adapters.s3_init import packaged_s3_config


def test_host_root_prefers_lintrunner_toml(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    host = tmp_path / "repo"
    nested = host / "src"
    nested.mkdir(parents=True)
    (host / ".lintrunner.toml").write_text("[[linter]]\n")
    monkeypatch.chdir(nested)
    host_root.cache_clear()
    assert host_root() == host.resolve()
    host_root.cache_clear()


def test_host_root_env_override(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LINTRUNNER_HOST_ROOT", str(tmp_path))
    host_root.cache_clear()
    assert host_root() == tmp_path.resolve()
    monkeypatch.delenv("LINTRUNNER_HOST_ROOT")
    host_root.cache_clear()


def test_compile_commands_dir_explicit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LINTRUNNER_HOST_ROOT", str(tmp_path))
    host_root.cache_clear()
    build = tmp_path / "build"
    build.mkdir()
    (build / "compile_commands.json").write_text("[]")
    assert compile_commands_dir(str(build)) == build
    host_root.cache_clear()


def test_compile_commands_dir_finds_hyphenated_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Profiler's documented build-kineto directory participates in discovery."""
    monkeypatch.setenv("LINTRUNNER_HOST_ROOT", str(tmp_path))
    host_root.cache_clear()
    build = tmp_path / "build-kineto"
    build.mkdir()
    (build / "compile_commands.json").write_text("[]", encoding="utf-8")
    try:
        assert compile_commands_dir() == build
    finally:
        host_root.cache_clear()


def test_header_filter_uses_existing_source_dirs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LINTRUNNER_HOST_ROOT", str(tmp_path))
    (tmp_path / "src").mkdir()
    (tmp_path / "include").mkdir()
    host_root.cache_clear()
    pattern = header_filter_regex()
    assert "src" in pattern
    assert "include" in pattern
    assert "Library" not in pattern
    host_root.cache_clear()


def test_packaged_s3_config_has_clang_format() -> None:
    config = packaged_s3_config()
    assert "clang-format" in config
    assert "download_url" in next(iter(config["clang-format"].values()))


def test_import_allowlist_adapter_imports() -> None:
    from lint_tool.adapters import import_linter, pip_init

    assert callable(pip_init.main)
    assert hasattr(import_linter, "check_file")


def test_stdlib_module_names_includes_common_modules() -> None:
    from lint_tool.adapters.import_linter import _stdlib_module_names

    names = _stdlib_module_names()
    assert {"os", "sys", "json", "pathlib"} <= names


def test_stdlib_module_names_falls_back_before_python_3_10(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Python 3.9 lacks sys.stdlib_module_names; simulate that here."""
    import sys as sys_module

    from lint_tool.adapters.import_linter import _stdlib_module_names

    monkeypatch.delattr(sys_module, "stdlib_module_names", raising=False)
    names = _stdlib_module_names()
    assert {"os", "sys", "json"} <= names


def test_import_policy_allows_first_party_modules(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from lint_tool.adapters import import_linter

    package = tmp_path / "src" / "example"
    package.mkdir(parents=True)
    (package / "__init__.py").touch()
    scripts = tmp_path / "Scripts"
    scripts.mkdir()
    (scripts / "helper.py").touch()
    monkeypatch.setattr(
        "lint_tool.adapters.import_linter._linter.host_root", lambda: tmp_path
    )
    assert {"example", "helper"} <= import_linter._host_local_modules()
    assert "unrelated_installed_package" not in import_linter._host_local_modules()


def test_import_policy_only_allows_declared_installed_dependencies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from importlib import metadata

    from lint_tool.adapters import import_linter

    monkeypatch.setattr(
        import_linter,
        "_load_pyproject",
        lambda: {
            "project": {
                "dependencies": ["PyYAML>=6"],
                "optional-dependencies": {"test": ["pytest>=8"]},
            }
        },
    )
    monkeypatch.setattr(
        metadata,
        "packages_distributions",
        lambda: {"yaml": ["PyYAML"], "pytest": ["pytest"], "requests": ["requests"]},
        raising=False,
    )
    assert import_linter._host_dependency_modules() == {"yaml", "pytest"}


def test_import_dependency_discovery_before_python_3_10(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from importlib import metadata
    from types import SimpleNamespace

    from lint_tool.adapters import import_linter

    monkeypatch.delattr(metadata, "packages_distributions", raising=False)
    monkeypatch.setattr(
        metadata,
        "distributions",
        lambda: [
            SimpleNamespace(
                metadata={"Name": "PyYAML"}, read_text=lambda name: "yaml\n"
            )
        ],
    )
    monkeypatch.setattr(
        import_linter,
        "_load_pyproject",
        lambda: {"project": {"dependencies": ["PyYAML>=6", "invalid requirement !"]}},
    )
    assert import_linter._host_dependency_modules() == {"yaml"}


def test_import_policy_accepts_sibling_module_and_reports_real_line(
    tmp_path: Path,
) -> None:
    from lint_tool.adapters import import_linter

    (tmp_path / "helper.py").touch()
    source = tmp_path / "example.py"
    source.write_text(
        "# opening comment\n\nimport helper\n\nimport undeclared_example_package\n"
    )
    findings = import_linter.check_file(str(source))
    assert len(findings) == 1
    assert findings[0].line == 5
