# Agent driven T-Mobile bill analyzer (Streamlit).
# An LLM agent (Ollama local / free cloud tier / Anthropic fallback) reads the
# "THIS BILL SUMMARY" table from the bill PDF -- no regex parsing. The per line
# math, CSV download and email are reused from webreadBillpdf.py.
# Developer :  Devraj Gupta
# Version 1.0 Sep 2026
# Version 1.1 Nov 2026 : billing config + onboarding, AI assistant chat
# Version 1.2 Dec 2026 : Google sign-in (members) and guest mode
#
# In terminal do : streamlit run agentTmobileBillApp.py
# CTRL-C to stop the app in terminal (mac os)
#
# Remote origin is https://github.com/dgupt6/agentTmobileBillApp
# Setup:
#   pip install streamlit pdfplumber pandas pydantic requests openai anthropic
#   Default provider: Groq free tier -- put GROQ_API_KEY in .streamlit/secrets.toml
#   Other keys (sidebar, st.secrets or env): GEMINI_API_KEY, OPENROUTER_API_KEY,
#   ANTHROPIC_API_KEY. Local/free alternative: Ollama (`ollama pull qwen2.5:7b`)
#   Names, phone lines and email recipients: [billing] in secrets.toml, an uploaded
#   .toml in the sidebar, or the onboarding editor shown for a new bill.
#   AI assistant chat ('Ask AI' popover) uses Groq with the same GROQ_API_KEY;
#   optional GROQ_CHAT_MODEL secret picks the chat model.
#   Login: [auth] + [auth.google] in secrets.toml (st.login). auth_allowed_emails lists
#   the members; anyone else is a guest (extraction + split only, no email/history).
########################################################################
import io
import os

import pandas as pd
import streamlit as st

from webreadBillpdf import deriveActualAmt, validateAndSend
from tmobile_bill_agent import bill_store, pii
from tmobile_bill_agent.auth import GUEST
from tmobile_bill_agent.auth_ui import (
    account_sidebar, count_guest_run, guest_limit, guest_runs_left, require_login,
    welcome_header)
from tmobile_bill_agent.bill_chat import build_bill_context
from tmobile_bill_agent.bill_config import find_unmapped
from tmobile_bill_agent.chat_ui import chat_popover
from tmobile_bill_agent.config_ui import billing_config_sidebar, onboarding_editor
from tmobile_bill_agent.llm_providers import PROVIDERS, LLMClient, LLMError, list_ollama_models
from tmobile_bill_agent.extraction_agent import (
    run_bill_agent, read_pdf_text, validate_table, to_derive_frame, balance_cents)

APP_AUTHOR = "Devraj Gupta"
APP_VERSION = "1.2"
APP_RELEASE = "Dec 2026"
GUEST_PROVIDER = "Groq (free tier)"   # guests use the app's Groq key, server side
AMOUNT_COLS = ["Plans", "Equipment", "Services", "One-time", "Total"]
CHAT_PARTS = "ai_chat_parts"   # bill data saved for the AI assistant (see chat_header)
CHAT_PDF = "ai_chat_pdf"       # (file_key, page texts) of the uploaded statement PDF


def chat_header(show_chat=True):
    """Title plus the 'Ask AI' popover. The popover is drawn at the top of the page, so
    it uses the bill data saved by the previous run (each chat message is its own rerun,
    so that data is current). Drawing it at the top also keeps it available when a
    later step calls st.stop(). Guests get the title only (the chat sees history)."""
    title_col, chat_col = st.columns([3, 1], vertical_alignment="bottom")
    title_col.title("🤖 Agent T-Mobile Bill Analyzer")
    if not show_chat:
        return
    context = build_bill_context(**st.session_state.get(CHAT_PARTS, {}),
                                 history=bill_store.list_totals())
    pdf = st.session_state.get(CHAT_PDF)
    chat_popover(context, pdf_pages=pdf[1] if pdf else None, container=chat_col)


def remember_for_chat(**parts):
    st.session_state.setdefault(CHAT_PARTS, {}).update(parts)


def default_api_key(env_name):
    if not env_name:
        return ""
    try:
        if env_name in st.secrets:
            return st.secrets[env_name]
    except Exception:
        pass  # no secrets.toml
    return os.environ.get(env_name, "")


def llm_sidebar(is_guest=False):
    with st.sidebar:
        st.title("LLM settings")
        if is_guest:
            # Locked to Groq, and the app's key is never put in a widget: widget values
            # are sent to the browser, so a guest could read it.
            provider = GUEST_PROVIDER
            cfg = PROVIDERS[provider]
            st.caption(f"Provider: **{provider}** (guest mode)")
            model = cfg["default_model"]
            own_key = st.text_input(f"Your own API key ({cfg['key_env']}, optional)",
                                    type="password",
                                    help="Leave empty to use the app's key.")
            api_key = own_key or default_api_key(cfg["key_env"])
            max_attempts = st.slider("Max agent attempts", 1, 5, 3)
            st.divider()
            return provider, model, api_key, max_attempts

        provider = st.selectbox("Provider", list(PROVIDERS), index=0)
        cfg = PROVIDERS[provider]
        st.caption(cfg["help"])

        if cfg["kind"] == "ollama":
            models = list_ollama_models()
            if models:
                default = cfg["default_model"] if cfg["default_model"] in models else models[0]
                model = st.selectbox("Model", models, index=models.index(default))
            else:
                st.warning("Ollama not reachable or no models pulled. Run `ollama serve` "
                           "and `ollama pull qwen2.5:7b`.")
                model = st.text_input("Model", cfg["default_model"])
            api_key = None
        else:
            model = st.text_input("Model", cfg["default_model"])
            api_key = st.text_input(f"API key ({cfg['key_env']})", type="password",
                                    value=default_api_key(cfg["key_env"]),
                                    help="Kept only in this browser session; never saved to disk.")

        max_attempts = st.slider("Max agent attempts", 1, 5, 3)

        if st.button("Test connection"):
            try:
                ok = LLMClient(provider, model, api_key).test_connection()
                if ok:
                    st.success("Connected ✓")
                else:
                    st.warning("Connected, but unexpected reply.")
            except LLMError as exc:
                st.error(str(exc))
        st.divider()
    return provider, model, api_key, max_attempts


def run_agent(pdf_bytes, provider, model, api_key, max_attempts):
    try:
        llm = LLMClient(provider, model, api_key)
    except LLMError as exc:
        st.error(str(exc))
        return None
    with st.status("Agent is reading the bill...", expanded=True) as status:
        try:
            result = run_bill_agent(io.BytesIO(pdf_bytes), llm, max_attempts=max_attempts,
                                    on_step=st.write)
        except LLMError as exc:
            status.update(label="Agent failed", state="error")
            st.error(str(exc))
            return None
        if result.ok:
            status.update(label=f"Extraction validated in {result.attempts} attempt(s) ✓",
                          state="complete", expanded=False)
        else:
            status.update(label="Extraction has issues -- please review/edit the table below",
                          state="error", expanded=True)
    return result


def adjustment_editor(calculated, statement_total):
    """Per person amounts: editable 'Final amount', plus auto-balance of the cents gap."""
    signature = tuple(calculated.items())
    if st.session_state.get("adj_signature") != signature:
        st.session_state.adj_signature = signature
        st.session_state.adj_base = dict(calculated)
        st.session_state.adj_version = st.session_state.get("adj_version", 0) + 1

    col1, col2, _ = st.columns([1, 1, 2])
    if col1.button("Auto-balance cents", help="Spread the difference to the bill total one cent "
                                              "at a time, largest amounts first."):
        st.session_state.adj_base = balance_cents(calculated, statement_total)
        st.session_state.adj_version += 1
    if col2.button("Reset adjustments"):
        st.session_state.adj_base = dict(calculated)
        st.session_state.adj_version += 1

    base_df = pd.DataFrame({
        "Person": list(calculated),
        "Calculated amount": list(calculated.values()),
        "Final amount": [st.session_state.adj_base.get(p, calculated[p]) for p in calculated],
    })
    edited = st.data_editor(
        base_df,
        key=f"adj_editor_{st.session_state.adj_version}",
        hide_index=True,
        disabled=["Person", "Calculated amount"],
        column_config={
            "Calculated amount": st.column_config.NumberColumn(format="$%.2f"),
            "Final amount": st.column_config.NumberColumn(format="$%.2f", step=0.01, min_value=0.0),
        },
        use_container_width=True,
    )
    edited["Adjustment"] = (edited["Final amount"] - edited["Calculated amount"]).round(2)
    adjusted = edited[edited["Adjustment"] != 0]
    if not adjusted.empty:
        st.caption("Adjustments: " + ", ".join(
            f"{r.Person} {r.Adjustment:+.2f}" for r in adjusted.itertuples()))
    return pd.DataFrame({"Person": edited["Person"],
                         "Individual amount": edited["Final amount"].round(2)})


def month_picker(key):
    """Year + month selectors -> 'YYYY-MM'."""
    today = pd.Timestamp.today()
    col1, col2, _ = st.columns([1, 1, 3])
    year = col1.selectbox("Bill year", range(today.year, today.year - 6, -1), key=f"{key}_y")
    month = col2.selectbox("Bill month", range(1, 13), index=today.month - 1, key=f"{key}_m",
                           format_func=lambda m: pd.Timestamp(2000, m, 1).strftime("%B"))
    return f"{year}-{month:02d}"


def history_page(billing_config):
    st.subheader("📅 Historical T-Mobile bills")
    if not pii.enabled():
        st.warning(f"{pii.KEY_NAME} is not set: phone numbers and names are saved in plain text. "
                   "Add it to secrets, then run `python -m tmobile_bill_agent.bill_store tokenize`.")
    names = pii.display_names(billing_config)   # tokens in the DB -> labels from the config
    totals = bill_store.list_totals()
    if totals.empty:
        st.info("No bills saved yet. Analyze a bill and use 'Save to history' in section 5.")
    else:
        st.markdown("**Total bill amount per month**")
        st.dataframe(totals, hide_index=True, use_container_width=True,
                     column_config={"Total": st.column_config.NumberColumn(format="$%.2f")})

        month = st.selectbox("View per line details for", totals["Month"][::-1])
        money = {c: st.column_config.NumberColumn(format="$%.2f")
                 for c in AMOUNT_COLS + ["Individual amount"]}
        lines = bill_store.load_lines(month)
        lines["Phone Number"] = [pii.show(p, names, l4)
                                 for p, l4 in zip(lines["Phone Number"], lines.pop("Last 4"))]
        st.dataframe(lines, hide_index=True, use_container_width=True, column_config=money)
        people = bill_store.load_people(month)
        if not people.empty:
            people["Person"] = [pii.show(p, names) for p in people["Person"]]
            st.markdown("**Amount per person**")
            st.dataframe(people, hide_index=True, use_container_width=True, column_config=money)
        if st.button(f"Delete {month} from history"):
            bill_store.delete_month(month)
            st.rerun()

        st.markdown("**Fluctuation in total bill amount**")
        if len(totals) < bill_store.MIN_MONTHS_FOR_CHART:
            st.info(f"Need at least {bill_store.MIN_MONTHS_FOR_CHART} months of data to plot a trend "
                    f"({len(totals)} saved so far).")
        else:
            st.line_chart(totals.set_index("Month")["Total"])
            change = totals["Total"].diff().iloc[-1]
            st.caption(f"Latest month vs previous: {change:+.2f}  |  average ${totals['Total'].mean():.2f}"
                       f"  |  min ${totals['Total'].min():.2f}  |  max ${totals['Total'].max():.2f}")
            if st.checkbox("Show per line trend"):
                st.line_chart(bill_store.per_line_history(
                    label=lambda phone, last4: pii.show(phone, names, last4)))

    st.divider()
    st.markdown("**Backup / restore**")
    if bill_store.is_remote():
        st.caption("History is stored in Turso and survives app restarts. A backup is optional.")
    else:
        st.caption("History is in a local SQLite file. Streamlit Cloud storage is not permanent, so set "
                   "TURSO_DATABASE_URL / TURSO_AUTH_TOKEN in secrets, or download a backup regularly.")
    st.download_button("Download history backup (.db)", bill_store.export_sqlite(), "bill_history.db")
    restore = st.file_uploader("Restore from backup (.db) -- months in the file replace saved ones",
                               type=["db"])
    if restore and st.button("Restore backup"):
        count = bill_store.import_sqlite(restore.getvalue())
        st.success(f"Restored {count} month(s).")
        st.rerun()


if __name__ == "__main__":
    st.set_page_config(page_title="Agent T-Mobile Bill Analyzer", layout="wide")
    role = require_login()   # login page + st.stop() until signed in or guest
    is_guest = role == GUEST
    chat_header(show_chat=not is_guest)
    welcome_header(role)
    # At the top of the sidebar so it shows even when a later step calls st.stop().
    st.sidebar.caption(f"👤 Author: **{APP_AUTHOR}**  \n"
                       f"🏷️ Version **{APP_VERSION}** · {APP_RELEASE}")
    account_sidebar(role)
    page = "Analyze new bill" if is_guest else st.sidebar.radio(
        "View", ["Analyze new bill", "Bill history"])
    billing_config = billing_config_sidebar(use_secrets=not is_guest)
    if page == "Bill history":
        history_page(billing_config)
        st.stop()
    st.session_state[CHAT_PARTS] = {}   # rebuilt below from what this run shows
    provider, model, api_key, max_attempts = llm_sidebar(is_guest)

    st.write("Upload the T-mobile bill file; an LLM agent extracts the per line charges.")
    uploaded_file = st.file_uploader("Choose a PDF file", type=["pdf"])
    if not uploaded_file:
        st.session_state.pop("extraction", None)
        st.session_state.pop(CHAT_PDF, None)
        st.stop()

    file_key = (uploaded_file.name, uploaded_file.size)
    if st.session_state.get(CHAT_PDF, (None,))[0] != file_key:
        # Statement text for the AI assistant, read once per uploaded file.
        try:
            pages = read_pdf_text(io.BytesIO(uploaded_file.getvalue()))
        except Exception:
            pages = []
        st.session_state[CHAT_PDF] = (file_key, pages)
    extraction = st.session_state.get("extraction")
    if extraction and extraction["file_key"] != file_key:
        st.session_state.pop("extraction", None)
        extraction = None

    runs_left = guest_runs_left() if is_guest else None
    if is_guest:
        st.caption(f"Guest mode: {runs_left} of {guest_limit()} extraction runs left "
                   "in this session.")
    if st.button("Run extraction agent" if not extraction else "Re-run extraction agent",
                 type="primary", disabled=is_guest and runs_left == 0):
        if is_guest:
            count_guest_run()
        result = run_agent(uploaded_file.getvalue(), provider, model, api_key, max_attempts)
        if result is not None and result.df is not None:
            extraction = {"file_key": file_key, "df": result.df,
                          "total": result.statement_total, "steps": result.steps,
                          "model": f"{provider} / {model}"}
            st.session_state.extraction = extraction
            st.session_state.extract_version = st.session_state.get("extract_version", 0) + 1

    if not extraction:
        st.stop()

    # ---- 1. Extracted bill lines (editable, re-validated live)
    st.subheader("1. Extracted bill summary")
    st.caption(f"Extracted by {extraction['model']}. Edit any cell if the agent misread it.")
    with st.expander("Agent log"):
        for step in extraction["steps"]:
            st.write(step)
    bill_df = st.data_editor(
        extraction["df"],
        key=f"bill_editor_{st.session_state.extract_version}",
        hide_index=True,
        num_rows="dynamic",
        column_config={c: st.column_config.NumberColumn(format="$%.2f", step=0.01)
                       for c in AMOUNT_COLS},
        use_container_width=True,
    )
    bill_df[AMOUNT_COLS] = bill_df[AMOUNT_COLS].fillna(0.0).astype(float)
    bill_df = bill_df.dropna(subset=["Phone Number"])
    totalBill = st.number_input("Total bill statement amount", value=float(extraction["total"]),
                                step=0.01, format="%.2f")

    remember_for_chat(bill_df=bill_df, statement_total=totalBill, config=billing_config)

    issues = validate_table(bill_df, totalBill)
    if issues:
        st.warning("Validation issues:\n- " + "\n- ".join(issues))
    else:
        st.success("Bill table checks passed: every row and the grand total add up.")

    # ---- Billing config: who pays for each line (onboarding for new phone numbers)
    unmapped = find_unmapped(bill_df["Phone Number"], billing_config)
    if billing_config is None or unmapped:
        st.subheader("Set up billing config")
        if billing_config is None:
            st.info("No billing config found. Assign each line on this bill to a person; "
                    "then download the config for next time or use it right away.")
        else:
            st.warning("These phone numbers are not in the billing config: "
                       + ", ".join(unmapped))
        onboarding_editor(bill_df["Phone Number"], billing_config)
        st.stop()
    with st.expander("Edit billing config"):
        onboarding_editor(bill_df["Phone Number"], billing_config, key="edit")

    # ---- 2. Per line math (deriveActualAmt from webreadBillpdf.py)
    st.subheader("2. Per person split")
    try:
        billamtDF = deriveActualAmt(to_derive_frame(bill_df), billing_config)
    except Exception as exc:
        st.error(f"Per line calculation failed: {exc}")
        st.stop()
    calculated = {person: round(float(amt), 2)
                  for person, amt in zip(billamtDF["Person"], billamtDF["Individual amount"])}

    # ---- 3. Manual / automatic cents adjustment
    st.subheader("3. Adjust per person amounts (optional)")
    finalDF = adjustment_editor(calculated, totalBill)

    remember_for_chat(per_person=finalDF)
    sumofindividualamt = round(finalDF["Individual amount"].sum(), 2)
    st.write(finalDF)  # this is important print for validation. Keep it.
    st.write(f"Total Individual Amount : {sumofindividualamt}")  # this is important print for validation. Keep it.
    st.write(f"Total Bill Stmt Amount : {totalBill}")  # this is important print for validation. Keep it.
    diff = round(sumofindividualamt - totalBill, 2)
    if diff == 0:
        st.success("Per person total matches the bill exactly.")
    else:
        st.info(f"Difference vs bill: {diff:+.2f}. Use 'Auto-balance cents' or edit 'Final amount'.")

    if is_guest:
        st.subheader("4. Download CSV")
        st.download_button("Download CSV", finalDF.to_csv(index=False), "data.csv",
                           mime="text/csv")
        st.info("Email and bill history are for members: sign in with an allowed "
                "Google account to use them.")
        st.stop()

    # ---- 4. CSV download and email (validateAndSend from webreadBillpdf.py)
    st.subheader("4. Save CSV / send email")
    if not billing_config.recipients:
        st.warning("No email recipients: add 'emails' to the members in the billing config.")
    validateAndSend(finalDF, totalBill, sumofindividualamt, billing_config)

    # ---- 5. Save to history (SQLite)
    st.subheader("5. Save to history")
    month = month_picker("save")
    overwrite = bill_store.month_exists(month)
    if overwrite:
        st.caption(f"{month} is already saved; saving again replaces it.")
    if st.button("Replace saved bill" if overwrite else "Save to history"):
        bill_store.save_bill(month, totalBill, bill_df, finalDF)
        st.success(f"Saved {month} to history.")
