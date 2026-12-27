from __future__ import annotations

import json
import re
import subprocess
from enum import Enum
from typing import NamedTuple

LINTER_CODE = "LINTRUNNER_VERSION"
MIN_VERSION = (0, 10, 7)


class LintSeverity(str, Enum):
    ERROR = "error"
    WARNING = "warning"
    ADVICE = "advice"
    DISABLED = "disabled"


class LintMessage(NamedTuple):
    path: str | None
    line: int | None
    char: int | None
    code: str
    severity: LintSeverity
    name: str
    original: str | None
    replacement: str | None
    description: str | None


def to_version_string(version_tuple: tuple[int, ...]) -> str:
    return ".".join(str(x) for x in version_tuple)


def _message(severity: LintSeverity, description: str) -> LintMessage:
    return LintMessage(
        path="<none>",
        line=None,
        char=None,
        code=LINTER_CODE,
        severity=severity,
        name="command-failed",
        original=None,
        replacement=None,
        description=description,
    )


def check_version() -> LintMessage | None:
    """Report a lintrunner that is missing, unrecognizable or too old."""
    try:
        proc = subprocess.run(["lintrunner", "-V"], capture_output=True, check=False)
    except OSError as err:
        return _message(
            LintSeverity.ERROR,
            f"Could not run lintrunner: {err}\n"
            "Run `pip install lintrunner` to install it.",
        )
    output = proc.stdout.decode("utf-8", errors="replace").strip()
    version_match = re.match(r"lintrunner (\d+)\.(\d+)\.(\d+)", output)
    if not version_match:
        return _message(
            LintSeverity.ERROR,
            f"Could not read the lintrunner version from {output!r}.\n"
            "Run `pip install lintrunner -U` to reinstall it.",
        )

    version = tuple(int(part) for part in version_match.groups())
    if version < MIN_VERSION:
        return _message(
            LintSeverity.ADVICE,
            f"Lintrunner is out of date (you have v{to_version_string(version)} "
            f"instead of v{to_version_string(MIN_VERSION)}). "
            "Please run `pip install lintrunner -U` to update it",
        )
    return None


def main() -> None:
    """Print a lintrunner JSON message if the installed version is unusable."""
    message = check_version()
    if message is not None:
        print(json.dumps(message._asdict()), flush=True)


if __name__ == "__main__":
    main()
