# SPDX-FileCopyrightText: Copyright (c) 2025-2026 XSigma
# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0 OR LicenseRef-Commercial

"""``python -m lint_tool`` prints how to invoke adapters."""

from __future__ import annotations

import sys

from lint_tool import __version__


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "policy":
        from lint_tool.policy import main as policy_main

        return policy_main(sys.argv[2:])
    if len(sys.argv) > 1 and sys.argv[1] == "fix":
        from lint_tool.fixing import main as fix_main

        return fix_main(sys.argv[2:])
    if len(sys.argv) > 1 and sys.argv[1] == "license":
        from lint_tool.licensing import main as license_main

        return license_main(sys.argv[2:])
    print(f"lint-tool {__version__}")
    print("Run an adapter with:")
    print("  python3 -m lint_tool.adapters.<name> --help")
    print("Examples: clangformat_linter, ruff_linter, pip_init, s3_init")
    print("Shared linting policy: lint-tool policy {check,sync,run} [repositories...]")
    print("Fix lint findings: lint-tool fix [--dry-run] [repositories...]")
    print("Dual licence: lint-tool license {check,sync} [repositories...]")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
