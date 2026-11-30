# Login roles (no Streamlit here, so it can be unit tested).
#   member : signed in with Google and the email is on the allowlist -> full app.
#   guest  : "Continue as guest", or a Google account not on the allowlist ->
#            extraction agent (limited runs) and per person split with their own
#            billing config; no email, no history, no AI chat, no secrets config.
from __future__ import annotations

from typing import Iterable

MEMBER = "member"
GUEST = "guest"
DEFAULT_GUEST_MAX_EXTRACTIONS = 3


def normalize_email(email) -> str:
    return str(email or "").strip().lower()


def display_name(user: dict | None) -> str:
    """Name for the welcome line: name > given_name > email > 'Guest'."""
    for key in ("name", "given_name", "email"):
        value = str((user or {}).get(key) or "").strip()
        if value:
            return value
    return "Guest"


def allowed_emails(configured: Iterable[str] | None, config_emails: Iterable[str] = ()) -> set[str]:
    """The allowlist: auth_allowed_emails from secrets, or, when that is empty, the
    member emails of the billing config in secrets (never an uploaded config, or a
    guest could add their own email and become a member)."""
    emails = {normalize_email(e) for e in (configured or []) if normalize_email(e)}
    if not emails:
        emails = {normalize_email(e) for e in config_emails if normalize_email(e)}
    return emails


def is_allowed(email, allowed: set[str]) -> bool:
    email = normalize_email(email)
    return bool(email) and email in allowed


def resolve_role(user: dict | None, allowed: set[str], guest_clicked: bool) -> str | None:
    """MEMBER, GUEST, or None (show the login page)."""
    if user and user.get("is_logged_in"):
        verified = user.get("email_verified", True) is not False
        return MEMBER if verified and is_allowed(user.get("email"), allowed) else GUEST
    return GUEST if guest_clicked else None


def extractions_left(used: int, limit: int) -> int:
    return max(0, int(limit) - int(used))
