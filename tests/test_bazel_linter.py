# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Regression tests for the redundant Bazel checksum check."""

from __future__ import annotations

from pathlib import Path

import pytest

from lint_tool.adapters import bazel_linter

CHECKSUM = "a" * 64
ARCHIVE = "https://github.com/org/repo/archive/refs/tags/v1.tar.gz"
RELEASE = "https://github.com/org/repo/releases/download/v1/repo.tar.gz"


def _check(tmp_path: Path, source: str) -> list[bazel_linter.LintMessage]:
    path = tmp_path / "MODULE.bazel"
    path.write_text(
        f'http_archive(\n    name = "dep",\n    {source},\n'
        f'    sha256 = "{CHECKSUM}",\n)\n',
        encoding="utf-8",
    )
    checksums = bazel_linter.get_disallowed_checksums([str(path)])
    return bazel_linter.check_bazel(str(path), checksums)


@pytest.mark.parametrize(
    "source",
    [
        'url = "https://example.org/dep.tar.gz"',
        'urls = ["https://example.org/dep.tar.gz"]',
        f'url = "{RELEASE}"',
        f'urls = ["https://mirror.bazel.build/dep.tar.gz", "{RELEASE}"]',
        "url = DEP_URL",
        'urls = mirrors("dep.tar.gz")',
        "urls = [DEP_URL]",
        'build_file = "//:dep.BUILD"',
    ],
)
def test_checksum_is_kept(tmp_path: Path, source: str) -> None:
    """Stable downloads and URLs that cannot be read keep their checksum."""
    assert _check(tmp_path, source) == []


@pytest.mark.parametrize("source", [f'url = "{ARCHIVE}"', f'urls = ["{ARCHIVE}"]'])
def test_generated_github_archive_checksum_is_reported(
    tmp_path: Path, source: str
) -> None:
    findings = _check(tmp_path, source)
    assert len(findings) == 1
    assert CHECKSUM in (findings[0].original or "")
    assert CHECKSUM not in (findings[0].replacement or "")
