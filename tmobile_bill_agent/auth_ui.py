# Login page (Google via Streamlit's built-in st.login, or guest), welcome line and
# the sidebar account box. Roles are decided in auth.py.
from __future__ import annotations

import streamlit as st

from tmobile_bill_agent.auth import (
    DEFAULT_GUEST_MAX_EXTRACTIONS, GUEST, MEMBER, allowed_emails, display_name,
    extractions_left, resolve_role)
from tmobile_bill_agent.bill_config import ConfigError, parse_config

GUEST_KEY = "auth_guest"                  # True once "Continue as guest" is clicked
GUEST_RUNS_KEY = "auth_guest_extractions"  # extraction runs used by this guest session
PRIVACY_URL = "https://dgupt6.github.io/agentTmobileBillApp/privacy.html"   # docs/privacy.md


def _secret(name, default=None):
    try:
        if name in st.secrets:
            return st.secrets[name]
    except Exception:
        pass  # no secrets.toml
    return default


def google_configured() -> bool:
    auth = _secret("auth") or {}
    return "google" in auth and "cookie_secret" in auth and "redirect_uri" in auth


def current_user() -> dict | None:
    try:
        return st.user.to_dict() if st.user.is_logged_in else None
    except Exception:
        return None


def _member_allowlist() -> set[str]:
    config_emails = []
    raw = _secret("billing")
    if raw is not None:
        try:
            config_emails = [e for m in parse_config(raw).members for e in m.emails]
        except ConfigError:
            pass
    return allowed_emails(_secret("auth_allowed_emails", []), config_emails)


def _continue_as_guest():
    st.session_state[GUEST_KEY] = True


def _sign_out():
    st.session_state.clear()   # drop the bill, chat and config of this session
    if current_user():
        st.logout()


def login_page():
    st.title("🤖 Agent T-Mobile Bill Analyzer")
    st.write("Split a T-Mobile bill per person: an LLM agent reads the bill PDF and "
             "the app does the per line math.")
    col1, col2 = st.columns(2)
    with col1:
        st.subheader("Members")
        st.caption("Full app: your billing config, email, bill history and the AI assistant.")
        if google_configured():
            st.button("Sign in with Google", type="primary", icon=":material/login:",
                      on_click=st.login, args=("google",), use_container_width=True)
        else:
            st.info("Google sign-in is not set up: add [auth] and [auth.google] to "
                    ".streamlit/secrets.toml (see README).")
    with col2:
        st.subheader("Guests")
        st.caption(f"Run the extraction agent (up to {guest_limit()} times) and split the "
                   "bill with your own billing config. No email, history or AI chat.")
        st.button("Continue as guest", icon=":material/person:",
                  on_click=_continue_as_guest, use_container_width=True)
    st.caption(f"[Privacy policy]({PRIVACY_URL})")


def require_login() -> str:
    """Return MEMBER or GUEST; otherwise draw the login page and stop the run."""
    role = resolve_role(current_user(), _member_allowlist(), st.session_state.get(GUEST_KEY, False))
    if role is None:
        login_page()
        st.stop()
    return role


def welcome_header(role: str):
    name = display_name(current_user())
    if role == MEMBER:
        st.markdown(f"#### Welcome, {name}! 👋")
    elif current_user():
        st.markdown(f"#### Welcome, {name}! You're in guest mode.")
    else:
        st.markdown("#### Welcome, Guest! 👋")


def account_sidebar(role: str):
    user = current_user()
    with st.sidebar:
        if user:
            st.caption(f"Signed in as **{user.get('email', display_name(user))}**")
        if role == GUEST:
            st.caption("Guest mode: extraction and split only. Sign in with an allowed "
                       "Google account for email, history and the AI assistant.")
        st.button("Log out" if user else "Exit guest mode", icon=":material/logout:",
                  on_click=_sign_out)
        st.divider()


def guest_limit() -> int:
    try:
        return int(_secret("guest_max_extractions", DEFAULT_GUEST_MAX_EXTRACTIONS))
    except (TypeError, ValueError):
        return DEFAULT_GUEST_MAX_EXTRACTIONS


def guest_runs_left() -> int:
    return extractions_left(st.session_state.get(GUEST_RUNS_KEY, 0), guest_limit())


def count_guest_run():
    st.session_state[GUEST_RUNS_KEY] = st.session_state.get(GUEST_RUNS_KEY, 0) + 1
