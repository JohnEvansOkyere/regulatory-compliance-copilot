"""RegComply GH: simple testing screen (Streamlit).

A local tool for trying out what the API does today. It is not the product UI (that is M10).
It calls the HTTP API only, with the dev tokens, and picks the right role for each action.

Run with `make ui` (needs the API running: `make run`).
"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any

import pandas as pd
import streamlit as st

from ui.api_client import DEFAULT_BASE_URL, ApiClient, ApiError, dev_token

st.set_page_config(page_title="RegComply GH", page_icon="📘", layout="wide")

# Synthetic test data the mock agents know about (tests/fixtures/m1).
INSTITUTIONS = {
    "Institution A": ("tenant-a", "Tenant A AML and KYC Policy", "pol-a-aml"),
    "Institution B": ("tenant-b", "Tenant B Customer Policy", "pol-b-aml"),
}
CHANGE_PAIRS = {
    "Synthetic AML Directive: 2024 → 2026": (
        "ref:version:syn-aml@2024",
        "ref:version:syn-aml@2026",
    ),
}
STATUS_TEXT = {
    "running": ("⏳", "Working on it…"),
    "awaiting_human": ("⏸️", "Waiting for your approval. Open the **Approvals** tab."),
    "completed": ("✅", "Finished."),
    "failed": ("❌", "Something went wrong."),
}

# ───────────────────────────── sidebar ─────────────────────────────

with st.sidebar:
    st.title("📘 RegComply GH")
    st.caption("Testing screen")
    institution = st.selectbox("Your institution", list(INSTITUTIONS))
    tenant, policy_title, policy_id = INSTITUTIONS[institution]
    with st.expander("Settings"):
        base_url = st.text_input("API address", value=DEFAULT_BASE_URL)
    st.divider()
    st.caption(
        "Everything this system produces is a **suggestion** for a qualified person to "
        "review. It never declares an institution compliant."
    )


def api(role: str) -> ApiClient:
    """A client acting as `role` for the chosen institution."""
    return ApiClient(base_url, dev_token(tenant, role))


def _readable(item_id: str) -> str:
    """'finding-obl-records-6y' -> 'records 6y' (test IDs are the only labels the API gives)."""
    for prefix in ("finding-", "obl-"):
        item_id = item_id.removeprefix(prefix)
    return item_id.replace("-", " ")


def call(fn: Any, *args: Any, **kwargs: Any) -> Any:
    """Run an API call; show a friendly message on failure and return None."""
    try:
        return fn(*args, **kwargs).data
    except ApiError as err:
        if err.status == 0:
            st.error("Can't reach the system. Is it running? Start it with `make run`.")
        elif err.status == 404:
            st.warning("Not found.")
        else:
            st.error(f"That didn't work: {err.message}")
        return None


try:
    api("viewer").health()
except ApiError:
    st.error("Can't reach the system. Start it in another terminal with `make run`, then refresh.")
    st.stop()

tab_regs, tab_task, tab_approvals = st.tabs(["📚 Regulations", "🤖 Run a task", "✅ Approvals"])

# ───────────────────────────── 1. regulations ─────────────────────────────

with tab_regs:
    st.subheader("Which regulations does the system know?")
    check_date = st.date_input("Show what was in force on", value=datetime.now(UTC).date())
    data = call(api("viewer").list_instruments, as_of=check_date.isoformat())
    if data:
        state_text = {
            "in_force": "✅ In force",
            "not_in_force": "— Not in force",
            "needs_review": "⚠️ Unclear, needs a person to check",
        }
        rows = [
            {
                "Regulation": i["title"],
                "Issued by": i["issuer"],
                "On that date": state_text.get((i.get("as_of") or {}).get("state", ""), ""),
                "Latest version": ", ".join(v["version_label"] for v in i["versions"]),
            }
            for i in data["instruments"]
        ]
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")

        with st.expander("See the versions of one regulation"):
            titles = {i["title"]: i["instrument_id"] for i in data["instruments"]}
            picked = st.selectbox("Regulation", list(titles))
            versions = call(api("viewer").list_versions, titles[picked])
            if versions:
                vrows = [
                    {
                        "Version": v["version_label"],
                        "Status": v["stated_status"].replace("_", " "),
                        "Effective from": v["effective_from"] or v["effective_from_text"] or "",
                        "Sections found": v["provision_count"],
                        "Pages": v["page_count"],
                        "Source": v["source_url"] or "",
                    }
                    for v in versions["versions"]
                    if v["current"]
                ]
                st.dataframe(pd.DataFrame(vrows), hide_index=True, width="stretch")

# ───────────────────────────── 2. run a task ─────────────────────────────

TASKS = {
    "❓ Ask a question": "qa",
    "🔍 Check our policy for gaps": "gap_analysis",
    "🔄 See what changed in a regulation": "change_analysis",
    "📄 Write a report": "report",
}

with tab_task:
    st.subheader("What would you like to do?")
    task = TASKS[st.radio("Task", list(TASKS), label_visibility="collapsed")]
    request: dict[str, Any] = {"kind": task}
    ready = True

    if task == "qa":
        request["question"] = st.text_area(
            "Your question", "What records must a bank keep, and for how long?"
        )
        ready = bool(request["question"].strip())
    elif task == "gap_analysis":
        st.write(f"Policy to check: **{policy_title}** (test policy)")
        request["policy_id"] = policy_id
    elif task == "change_analysis":
        pair = st.selectbox("Regulation change", list(CHANGE_PAIRS))
        request["from_version_id"], request["to_version_id"] = CHANGE_PAIRS[pair]
        request["policy_ids"] = [policy_id]
        st.caption(f"Impact will be checked against: {policy_title}")
    else:
        finished = st.session_state.get("finished_runs", {}).get(tenant, {})
        if not finished:
            st.info("Finish a gap check or change analysis first, then come back to report on it.")
            ready = False
        else:
            label = st.selectbox("Report on", list(finished))
            kind, source = finished[label]
            request["report_kind"] = "gap" if kind == "gap_analysis" else "change"
            request["source_run_id"] = source

    if st.button("Start", type="primary", disabled=not ready):
        started = call(api("analyst").launch_run, request)
        if started:
            st.session_state["run"] = (started["run_id"], task, tenant)

    current = st.session_state.get("run")
    if current and current[2] == tenant:
        run_id, run_task, _ = current
        run = call(api("analyst").get_run, run_id)
        if run:
            st.divider()
            icon, text = STATUS_TEXT.get(run["status"], ("•", run["status"]))
            st.markdown(f"### {icon} {text}")
            summary = run["summary"]

            if run["status"] == "completed" and run_task in ("gap_analysis", "change_analysis"):
                finished = st.session_state.setdefault("finished_runs", {}).setdefault(tenant, {})
                name = next(k for k, v in TASKS.items() if v == run_task)
                finished[f"{name} ({run['started_at'][11:16]})"] = (run_task, run_id)

            if summary["answer_abstained"] is not None:
                if summary["answer_abstained"]:
                    st.info("Not enough evidence in the regulations to answer that safely.")
                else:
                    st.success(f"Answered with {len(summary['answer_claim_ids'])} cited point(s).")
            if summary["findings"]:
                st.markdown("**Suggested findings** (for a person to review)")
                frows = [
                    {
                        "Requirement": _readable(f["obligation_id"]),
                        "Our policy covers it?": f["coverage"].replace("_", " "),
                        "Suggested risk": f["suggested_risk"] or "",
                        "Double-check": "⚠️" if f["needs_human_review"] else "",
                        "Review": f["review_status"].replace("_", " "),
                    }
                    for f in summary["findings"]
                ]
                st.dataframe(pd.DataFrame(frows), hide_index=True, width="stretch")
            if summary["changes"]:
                st.write(f"Changes found: **{len(summary['changes'])}**")
            if summary["draft_tasks"]:
                st.write(f"Suggested follow-up tasks: **{len(summary['draft_tasks'])}**")
            if summary["errors"]:
                st.warning(f"{len(summary['errors'])} problem(s) were flagged for a person.")
            st.caption(
                "Until the real AI models are connected (milestones M3-M4), results come from "
                "test data, so they are examples only."
            )
            with st.expander("Technical details"):
                st.write(f"Run ID: `{run_id}` · steps: {run['totals']['steps']}")
                if run["steps"]:
                    cols = ["node", "tool", "outcome", "latency_ms"]
                    st.dataframe(pd.DataFrame(run["steps"])[cols], hide_index=True)
            if run["status"] == "running":
                time.sleep(1.5)
                st.rerun()

# ───────────────────────────── 3. approvals ─────────────────────────────

with tab_approvals:
    st.subheader("Waiting for your decision")
    st.caption("You're acting as the compliance officer here.")
    officer = api("compliance_officer")
    pending = call(officer.list_approvals, "pending")
    if pending is not None and not pending:
        st.success("Nothing waiting. 🎉")
    for a in pending or []:
        key = a["approval_id"]
        with st.container(border=True):
            what = a["interrupt"].replace("_", " ").capitalize()
            st.markdown(f"**{what}** · {len(a['item_ids'])} item(s)")
            for item in a["item_ids"]:
                flag = " ⚠️ *check this one closely*" if item in a["items_needing_review"] else ""
                st.markdown(f"- {_readable(item)}{flag}")
            reason = st.text_input("Comment (needed if you reject)", key=f"r-{key}")
            c1, c2, _ = st.columns([1, 1, 4])
            choice = None
            if c1.button("✅ Approve", key=f"a-{key}", type="primary"):
                choice = "approve"
            if c2.button("✖️ Reject", key=f"x-{key}"):
                choice = "reject"
            if choice:
                done = call(officer.decide, key, choice, reason or None)
                if done:
                    st.success("Decision saved.")
                    time.sleep(1)
                    st.rerun()
