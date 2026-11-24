import json
import secrets
from pathlib import Path
from datetime import datetime
from typing import Dict, Optional
from backend.auth.security import hash_password, verify_password

USERS_FILE = Path(__file__).resolve().parent.parent / "data" / "users.json"
USERS_FILE.parent.mkdir(parents=True, exist_ok=True)

# Shared memory stores
USERS_DB: Dict[str, dict] = {}

# A stored hash that can never verify (verify_password needs "salt$hash").
DISABLED_PASSWORD = "!disabled"
_RETIRED_DEFAULT_PASSWORD = "password123"

# Default admin / initial user
DEFAULT_USER_ID = "usr_shashank_default"
DEFAULT_USER = {
    "id": DEFAULT_USER_ID,
    "name": "Shashank",
    "email": "user@example.com",
    # No password: nobody can sign in as the default user. It acts only for token-less requests from this
    # machine in AIFORGE_AUTH_MODE=local-dev (backend/auth/dependencies.py).
    "password_hash": DISABLED_PASSWORD,
    "created_at": "2026-08-09T12:00:00Z"
}


_loaded: tuple = ()           # (file, modification time) USERS_DB was read from


def _load_users():
    """USERS_DB from the file, re-read when the file changed (e.g. by the password reset command). A file that cannot be
    read is an error: carrying on with an empty store would overwrite every account at the next save."""
    global _loaded
    if USERS_FILE.exists():
        stamp = (str(USERS_FILE), USERS_FILE.stat().st_mtime_ns)
        if stamp != _loaded:
            users = json.loads(USERS_FILE.read_text(encoding="utf-8"))
            USERS_DB.clear()
            USERS_DB.update({u["id"]: u for u in users})
            _loaded = stamp

    if DEFAULT_USER_ID not in USERS_DB:
        USERS_DB[DEFAULT_USER_ID] = dict(DEFAULT_USER)
        _save_users()
    elif verify_password(_RETIRED_DEFAULT_PASSWORD, USERS_DB[DEFAULT_USER_ID].get("password_hash", "")):
        # Earlier versions shipped the default user with a published password; switch it off.
        USERS_DB[DEFAULT_USER_ID]["password_hash"] = DISABLED_PASSWORD
        _save_users()


def _save_users():
    """Written to a temporary file and moved into place, so an interrupted save never leaves half a file."""
    global _loaded
    tmp = USERS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(list(USERS_DB.values()), indent=2), encoding="utf-8")
    tmp.replace(USERS_FILE)
    _loaded = (str(USERS_FILE), USERS_FILE.stat().st_mtime_ns)


_load_users()


def register_user(name: str, email: str, password: str) -> Optional[dict]:
    _load_users()
    email_clean = email.strip().lower()
    for u in USERS_DB.values():
        if u["email"].lower() == email_clean:
            return None

    uid = f"usr_{secrets.token_hex(6)}"
    user_data = {
        "id": uid,
        "name": name.strip(),
        "email": email_clean,
        "password_hash": hash_password(password),
        "created_at": datetime.now().isoformat()
    }
    USERS_DB[uid] = user_data
    _save_users()
    return user_data


def authenticate_user(email: str, password: str) -> Optional[dict]:
    _load_users()
    email_clean = email.strip().lower()
    for u in USERS_DB.values():
        if u["email"].lower() == email_clean:
            if verify_password(password, u["password_hash"]):
                return u
    return None


def get_user_by_id(user_id: str) -> Optional[dict]:
    _load_users()
    return USERS_DB.get(user_id)


def rename_user(user_id: str, name: str) -> bool:
    _load_users()
    if user_id not in USERS_DB:
        return False
    USERS_DB[user_id]["name"] = name.strip()
    _save_users()
    return True


def set_password(email: str, password: str) -> bool:
    """Used by the password reset command (backend/auth/reset_password.py); False when there is no such account."""
    _load_users()
    email_clean = email.strip().lower()
    for u in USERS_DB.values():
        if u["email"].lower() == email_clean and u["id"] != DEFAULT_USER_ID:
            u["password_hash"] = hash_password(password)
            _save_users()
            return True
    return False
