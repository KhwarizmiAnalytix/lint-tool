"""Check Python dependency declarations for missing version constraints."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Optional

import tomlkit
from packaging.requirements import InvalidRequirement, Requirement
from tomlkit.exceptions import ParseError as TOMLParseError


def check_file(filename: str) -> list[dict[str, Any]]:
    """Validate requirements files and project dependency arrays in TOML."""
    path = Path(filename)
    requirements: list[tuple[Optional[int], str]]
    try:
        content = path.read_text(encoding="utf-8")
        if path.name == "pyproject.toml":
            document = tomlkit.parse(content)
            project = document.get("project", {})
            requirements = [(None, item) for item in project.get("dependencies", [])]
            for group in project.get("optional-dependencies", {}).values():
                requirements.extend((None, item) for item in group)
        else:
            requirements = list(enumerate(content.splitlines(), 1))
    except (OSError, ValueError, TOMLParseError) as error:
        return [_message(filename, None, str(error))]
    messages = []
    for line, text in requirements:
        text = text.strip()
        if not text or text.startswith(
            ("#", "-r ", "--requirement ", "-c ", "--constraint ")
        ):
            continue
        text = text.split(" #", 1)[0].strip()
        try:
            requirement = Requirement(text)
        except InvalidRequirement as error:
            messages.append(_message(filename, line, str(error)))
            continue
        if not requirement.specifier and not requirement.url:
            messages.append(
                _message(
                    filename, line, f"Add a version constraint to {requirement.name}"
                )
            )
    return messages


def _message(filename: str, line: Optional[int], description: str) -> dict[str, Any]:
    return {
        "path": filename,
        "line": line,
        "char": None,
        "code": "PYPIDEP",
        "severity": "error",
        "name": "dependency version constraint",
        "original": None,
        "replacement": None,
        "description": description,
    }


def main() -> None:
    """Emit dependency findings using lintrunner's JSON protocol."""
    parser = argparse.ArgumentParser(description=__doc__, fromfile_prefix_chars="@")
    parser.add_argument("filenames", nargs="+")
    args = parser.parse_args()
    for filename in args.filenames:
        for message in check_file(filename):
            print(json.dumps(message), flush=True)


if __name__ == "__main__":
    main()
