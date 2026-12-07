"""Report Logging policy drift using the lintrunner JSON protocol."""

from __future__ import annotations

import json

from lint_tool.adapters._linter.host import host_root
from lint_tool.policy import check


def main() -> None:
    """Validate the complete policy even when lintrunner supplies no paths."""
    for finding in check(host_root()):
        print(
            json.dumps(
                {
                    "path": finding.path,
                    "line": None,
                    "char": None,
                    "code": "LINT_POLICY",
                    "severity": "error",
                    "name": "Logging policy drift",
                    "original": None,
                    "replacement": None,
                    "description": finding.description
                    + "; run `lint-tool policy sync`.",
                }
            ),
            flush=True,
        )


if __name__ == "__main__":
    main()
