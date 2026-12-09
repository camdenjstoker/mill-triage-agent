"""Demo sign-in: a name and a role, behind the demo passcode.

The server signs a session token (HMAC) holding the name and role, and every
API call checks it, so permissions are enforced here, not only hidden in the
UI. There are no per-person passwords: anyone with the passcode can pick any
role, which is what a demo needs. For a real deployment this module is the
seam to swap for SSO (Entra ID / Okta): keep ROLES and PERMISSIONS, replace
login() and the token with the identity provider's.
"""

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from dataclasses import dataclass
from typing import Literal

from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

log = logging.getLogger("uvicorn.error")

Role = Literal["operator", "crew", "engineer", "supervisor", "admin"]

ROLES: dict[str, str] = {
    "operator": "Line operations",
    "crew": "Maintenance crew",
    "engineer": "Engineer",
    "supervisor": "Supervisor",
    "admin": "Dev / admin",
}

# What each role may do. Reading reports, work orders and past fixes is open to all.
PERMISSIONS: dict[str, set[Role]] = {
    "submit_report": {"operator", "crew", "engineer", "supervisor", "admin"},
    "engineer_pick": {"engineer", "admin"},
    "review": {"supervisor", "admin"},
    "close_work_order": {"crew", "supervisor", "admin"},
    "scorecard": {"engineer", "supervisor", "admin"},
    "reset_demo": {"admin"},
}

SESSION_HOURS = 12


@dataclass(frozen=True)
class User:
    name: str
    role: Role

    def can(self, action: str) -> bool:
        return self.role in PERMISSIONS[action]

    def public(self) -> dict:
        return {"name": self.name, "role": self.role, "role_label": ROLES[self.role],
                "can": sorted(a for a in PERMISSIONS if self.can(a))}


def _secret() -> bytes:
    """SESSION_SECRET if set; otherwise derived from the passcode, so sessions survive
    a redeploy and changing the passcode signs everyone out."""
    explicit = os.environ.get("SESSION_SECRET")
    if explicit:
        return explicit.encode()
    return hashlib.sha256(f"mill-triage:{os.environ.get('DEMO_PASSCODE', 'local-dev')}".encode()).digest()


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def make_token(user: User) -> str:
    body = _b64(json.dumps({"name": user.name, "role": user.role,
                            "exp": int(time.time()) + SESSION_HOURS * 3600}).encode())
    sig = _b64(hmac.new(_secret(), body.encode(), hashlib.sha256).digest())
    return f"{body}.{sig}"


def read_token(token: str) -> User | None:
    try:
        body, sig = token.split(".")
        good = _b64(hmac.new(_secret(), body.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, good):
            return None
        data = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
        if data["exp"] < time.time() or data["role"] not in ROLES:
            return None
        return User(data["name"], data["role"])
    except (ValueError, KeyError, json.JSONDecodeError):
        return None


def _clean(value: str) -> str:
    """Forgive what hosting dashboards and phones add: spaces, newlines, wrapping quotes."""
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        value = value[1:-1].strip()
    return value


def check_passcode(passcode: str | None) -> None:
    expected = _clean(os.environ.get("DEMO_PASSCODE", ""))
    if not expected:
        return
    given = _clean(passcode or "")
    # Compare bytes: compare_digest raises on non-ASCII str.
    if not secrets.compare_digest(given.encode(), expected.encode()):
        # Lengths only, never the values: enough to spot a typo vs. a stale variable.
        log.warning("Sign-in refused: wrong passcode (%d chars given, %d expected)",
                    len(given), len(expected))
        raise HTTPException(401, "Wrong demo passcode")


bearer = HTTPBearer(auto_error=False)


def current_user(creds: HTTPAuthorizationCredentials | None = Depends(bearer)) -> User:
    user = read_token(creds.credentials) if creds else None
    if user is None:
        raise HTTPException(401, "Sign in first")
    return user


def require(action: str):
    """Dependency: the signed-in user's role must allow `action`."""
    def check(user: User = Depends(current_user)) -> User:
        if not user.can(action):
            allowed = ", ".join(ROLES[r] for r in ROLES if r in PERMISSIONS[action])
            raise HTTPException(403, f"{ROLES[user.role]} can't do this; it needs: {allowed}")
        return user
    return check
