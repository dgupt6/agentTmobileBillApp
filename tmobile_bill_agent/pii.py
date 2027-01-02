# Tokenize personal data (phone numbers, member names) before it is stored in the bill history DB.
#
# Token = prefix + HMAC-SHA256(PII_TOKEN_KEY, kind:value), truncated to 80 bits.
#   - Deterministic: the same phone always gets the same token, so per line history still works.
#   - Keyed: without PII_TOKEN_KEY a token cannot be reversed or brute forced (a plain hash of a
#     10 digit phone number could be, by trying every number).
#   - Not stored anywhere reversible: the app turns tokens back into labels with the billing
#     config (which already holds phone -> person) by tokenizing each configured line again.
# Keep PII_TOKEN_KEY the same everywhere (local + Streamlit Cloud). If it changes or is lost,
# old tokens no longer match the config; those lines then show as "•••-<last 4 digits>".
# Developer :  Devraj Gupta
import hashlib
import hmac
import os

from tmobile_bill_agent.bill_config import BillingConfig, format_phone, normalize_phone

KEY_NAME = "PII_TOKEN_KEY"
PHONE_PREFIX = "ph_"
PERSON_PREFIX = "pn_"
ACCOUNT = "Account"   # the account level row on the bill, not a person or phone


def get_secret(name):
    """Env var first (tests, CLI; set but empty means 'off'), then Streamlit secrets."""
    if name in os.environ:
        return os.environ[name] or None
    try:
        import streamlit as st
        return st.secrets.get(name)
    except Exception:   # no Streamlit runtime or no secrets.toml
        return None


def enabled():
    return bool(get_secret(KEY_NAME))


def is_token(value):
    return isinstance(value, str) and value.startswith((PHONE_PREFIX, PERSON_PREFIX))


def _token(prefix, kind, value, key):
    digest = hmac.new(key.encode(), f"{kind}:{value}".encode(), hashlib.sha256).hexdigest()
    return prefix + digest[:20]


def protect_phone(value, key=None):
    """Return (stored_value, last4). Tokenized when PII_TOKEN_KEY is set, else the formatted
    phone. Already tokenized values and the 'Account' row pass through unchanged."""
    if value is None or value == ACCOUNT or is_token(value):
        return value, None
    digits = normalize_phone(value)
    key = key or get_secret(KEY_NAME)
    last4 = digits[-4:] if len(digits) >= 4 else None
    if not key:
        return format_phone(value), last4
    return _token(PHONE_PREFIX, "phone", digits, key), last4


def protect_person(name, key=None):
    """Tokenized member name when PII_TOKEN_KEY is set, else the name itself."""
    if name is None or is_token(name):
        return name
    key = key or get_secret(KEY_NAME)
    if not key:
        return name
    return _token(PERSON_PREFIX, "person", " ".join(str(name).split()).casefold(), key)


def display_names(config: BillingConfig | None, key=None):
    """Map stored values (tokens, or plain values saved without a key) -> readable labels,
    using the billing config. Values not in the config are left for show() to mask."""
    names = {ACCOUNT: ACCOUNT}
    if not config:
        return names
    for member in config.members:
        names[protect_person(member.name, key)] = member.name
        names[member.name] = member.name
        for line in member.lines:
            phone = format_phone(line.phone)
            label = f"{line.label} {phone}" if line.label else phone
            names[protect_phone(line.phone, key)[0]] = label
            names[phone] = label
    return names


def show(value, names, last4=None):
    """Readable label for a stored value: config label, else masked last 4 digits, else a
    short token (never the full token, which is noise), else the value as stored."""
    if value in names:
        return names[value]
    if last4:
        return f"•••-{last4}"
    if is_token(value):
        return f"Unknown ({value[:9]}…)"
    return value
