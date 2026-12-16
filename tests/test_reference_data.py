# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""Check reference integrity and preservation of tabular data."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

from lint_tool import policy, reference_data
from lint_tool.adapters import grep_linter, newlines_linter


@pytest.fixture
def root(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Use a distinct resolved host for each adapter invocation."""
    directory = tmp_path.resolve()
    monkeypatch.setattr(reference_data, "host_root", lambda: directory)
    return directory


def test_tabs(
    root: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Keep quoted tabs intact and never offer a patch for malformed data."""
    table = root / "rows.tsv"
    table.write_bytes(b'a\t"b\tc"\nd e\n')
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "grep_linter",
            "--pattern=\t",
            "--linter-name=TABS",
            "--error-name=tabs",
            "--error-description=Use spaces",
            str(table),
        ],
    )
    grep_linter.main()
    finding = json.loads(capsys.readouterr().out)
    assert finding["line"] == 2
    assert finding["replacement"] is None
    assert finding["name"] == "invalid-tsv"


def test_records(root: Path) -> None:
    """Validate mixed record widths and reject unexpected rows."""
    table = root / "rows.tsv"
    (root / ".lint-data.toml").write_bytes(b'[tables]\n"rows.tsv" = { a = 2, b = 3 }')
    table.write_bytes(b"# heading\na\t1\nb\t2\t3\n")
    assert reference_data.table_error(table) is None
    for invalid in (b"", b"a 1", b"a\t1\t2", b"x\t1", b"\xff", b'a\t"'):
        table.write_bytes(invalid)
        assert reference_data.table_error(table) is not None


def test_xml(root: Path) -> None:
    """Only the original payload qualifies for byte preservation."""
    xml = root / "sample.xml"
    xml.write_bytes(b"<x/>\r\n\r\n")
    digest = hashlib.sha256(xml.read_bytes()).hexdigest()
    (root / ".lint-data.toml").write_text(
        f'[pins]\n"sample.xml" = "{digest}"', encoding="utf-8"
    )
    assert reference_data.verified_reference(xml)
    assert newlines_linter.check_file(str(xml)) is None
    xml.write_bytes(b"<y/>\r\n\r\n")
    assert not reference_data.verified_reference(xml)
    assert newlines_linter.check_file(str(xml)) is not None
    assert reference_data.check_pins(root) == [xml]
    assert any("SHA-256" in str(item) for item in policy.check(root))


def test_manifest(root: Path) -> None:
    """Use the normalized digest and reject unsafe or missing inputs."""
    (root / ".lint-data.toml").write_bytes(b'xml_manifests = ["files.tsv"]')
    xml = root / "example.xml"
    xml.write_bytes(b"<x/>")
    digest = hashlib.sha256(xml.read_bytes()).hexdigest()
    manifest = root / "files.tsv"
    header = "# file\toriginal_sha256\tnormalized_sha256\n"
    manifest.write_text(f"{header}example.xml\t{'0' * 64}\t{digest}", encoding="utf-8")
    assert reference_data.verified_reference(xml)
    for name in ("../example.xml", "missing.xml", "example.cpp", "*.xml"):
        manifest.write_text(f"{header}{name}\t{'0' * 64}\t{digest}", encoding="utf-8")
        with pytest.raises(ValueError):
            reference_data.load_rules(root)
