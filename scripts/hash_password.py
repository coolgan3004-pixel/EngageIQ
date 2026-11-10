"""Print an scrypt hash for ENGAGEIQ_ADMIN_PASSWORD_HASH (the password itself is never stored).

    python scripts/hash_password.py            # asks for the password twice (hidden)
    python scripts/hash_password.py --stdin    # reads one line from stdin (used by deploy-azure.ps1)
"""

from __future__ import annotations

import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.application.use_cases.passwords import PasswordPolicyError, PasswordService  # noqa: E402
from app.infrastructure.security.passwords import ScryptPasswordHasher  # noqa: E402


def main() -> int:
    if "--stdin" in sys.argv:
        password = sys.stdin.readline().rstrip("\r\n")
    else:
        password = getpass.getpass("Admin password: ")
        if getpass.getpass("Repeat: ") != password:
            print("Passwords don't match.", file=sys.stderr)
            return 1
    try:
        PasswordService.check_policy("", password)
    except PasswordPolicyError as exc:
        print(f"Password not accepted: {exc}", file=sys.stderr)
        return 1
    print(ScryptPasswordHasher().hash(password))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
