"""
Set a new password for an account, on the machine that runs AIForge:

    python -m backend.auth.reset_password you@example.com

AIForge sends no email, so there is no reset link. Whoever can run this command can already read the account store.
"""

import getpass
import sys
from typing import Callable, List, Optional

from backend.auth.service import set_password

MIN_LENGTH = 6


def main(argv: Optional[List[str]] = None, ask: Callable[[str], str] = getpass.getpass) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1:
        print("usage: python -m backend.auth.reset_password EMAIL")
        return 2
    first = ask("New password: ")
    if len(first) < MIN_LENGTH:
        print(f"The password needs at least {MIN_LENGTH} characters.")
        return 1
    if ask("New password again: ") != first:
        print("The passwords do not match; nothing was changed.")
        return 1
    if not set_password(args[0], first):
        print("There is no account with that email.")
        return 1
    print("Password changed. You can sign in with it now.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
