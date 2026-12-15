"""RegComply GH: developer testing screen (Streamlit).

A local tool for clicking through what the API does today. It is not the product UI (that is
M10). It calls the HTTP API only, with the dev tokens, so it sees exactly what any client sees.

Run with `make ui` (needs the API running: `make run`).
"""

from __future__ import annotations

import json
import time
from typing import Any

import pandas as pd
import streamlit as st

from ui.api_client import (
    DEFAULT_BASE_URL,
    ROLES,
    TENANTS,
    ApiClient,
    ApiError,
    dev_token,
)

st.set_page_config(page_title="RegComply GH · test screen", page_icon="📘", layout="wide")


# ───────────────────────────── sidebar: who am I ─────────────────────────────

with st.sidebar:
    st.header("Connection")
    base_url = st.text_input("API address", value=DEFAULT_BASE_URL)
    tenant = st.selectbox("Institution (tenant)", TENANTS)
    role = st.selectbox(
        "Acting as",
        ROLES,
        index=1,
        help="viewer < analyst < compliance_officer < admin. Each screen says what it needs.",
    )
    client = ApiClient(base_url, dev_token(tenant, role))
    try:
        client.health()
        st.success("API reachable")
    except ApiError as err:
        st.error(f"API not reachable. Start it with `make run`.\n\n{err.message}")
    st.caption(
        "Testing tool only. Every finding, risk and task the system produces is a "
        "**suggestion** for qualified human review, never a compliance verdict."
    )


def show_error(err: ApiError) -> None:
    hint = {
        401: "The API didn't accept the dev token. Is APP_ENV development or test?",
        403: f"The role **{role}** isn't allowed to do this. Pick a higher role in the sidebar.",
        404: "Not found (or it belongs to another tenant).",
    }.get(err.status, "")
    st.error(f"**{err.code}** ({err.status}): {err.message}")
    if hint:
        st.info(hint)
    if err.details:
        st.json(err.details)


def call(fn: Any, *args: Any, **kwargs: Any) -> Any:
    """Run an API call, show any error, and return the data (or None)."""
    try:
        return fn(*args, **kwargs).data
    except ApiError as err:
        show_error(err)
        return None


tab_corpus, tab_provision, tab_sync, tab_runs, tab_approvals = st.tabs(
    ["📚 Regulations", "🔎 Provision", "🔄 Corpus sync", "🤖 Agent runs", "✅ Approvals"]
)


# ───────────────────────────── regulations ─────────────────────────────

with tab_corpus:
    st.subheader("Regulations in the corpus")
    st.caption("Needs: viewer. Public regulatory texts, shared by all tenants.")
    c1, c2, c3, c4 = st.columns(4)
    issuer = c1.text_input("Issuer (exact)", "")
    itype = c2.selectbox(
        "Type", ["", "act", "regulation", "directive", "guideline", "circular", "notice"]
    )
    status = c3.selectbox("Stated status", ["", "in_force", "superseded", "revoked", "draft"])
    use_as_of = c4.checkbox("Check a date")
    as_of = c4.date_input("In force on", disabled=not use_as_of)
    data = call(
        client.list_instruments,
        issuer=issuer or None,
        instrument_type=itype or None,
        status=status or None,
        as_of=as_of.isoformat() if use_as_of else None,
    )
    if data is not None:
        rows = []
        for inst in data["instruments"]:
            row = {
                "id": inst["instrument_id"],
                "title": inst["title"],
                "issuer": inst["issuer"],
                "type": inst["instrument_type"],
                "current versions": ", ".join(
                    f"{v['version_label']} ({v['stated_status']}"
                    + ("" if v["verified"] else ", unverified")
                    + ")"
                    for v in inst["versions"]
                ),
                "topics": ", ".join(inst["topic_tags"]),
            }
            if inst.get("as_of"):
                row["on that date"] = inst["as_of"]["state"]
                row["why"] = "; ".join(inst["as_of"]["reasons"])
            rows.append(row)
        st.write(f"{len(rows)} instrument(s)")
        st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)

        ids = [r["id"] for r in rows]
        if ids:
            st.markdown("#### Version history")
            picked = st.selectbox("Instrument", ids)
            versions = call(client.list_versions, picked)
            if versions is not None:
                vrows = [
                    {
                        "label": v["version_label"],
                        "current": v["current"],
                        "status": v["stated_status"],
                        "verified": v["verified"],
                        "effective from": v["effective_from"] or v["effective_from_text"],
                        "effective to": v["effective_to"],
                        "pages": v["page_count"],
                        "provisions": v["provision_count"],
                        "flagged": v["flagged_count"],
                        "anomalies": v["anomaly_count"],
                        "unresolved refs": v["unresolved_reference_count"],
                        "low-quality pages": ", ".join(map(str, v["low_quality_pages"])),
                        "ingestion": v["ingestion_state"],
                        "parser": v["parser"],
                        "version id": v["version_id"],
                    }
                    for v in versions["versions"]
                ]
                st.dataframe(pd.DataFrame(vrows), width="stretch", hide_index=True)
                with st.expander("Source and provenance details"):
                    for v in versions["versions"]:
                        st.markdown(
                            f"**{v['version_label']}** · `{v['version_id']}`  \n"
                            f"Source: {v['source_url'] or '—'}  \n"
                            f"SHA-256: `{v['sha256'] or '—'}`  \n"
                            f"Reuse terms: {v['reuse_terms'] or '—'}  \n"
                            f"Notes: {'; '.join(v['notes']) or '—'}"
                        )


# ───────────────────────────── provision ─────────────────────────────

with tab_provision:
    st.subheader("Look up a provision")
    st.caption(
        "Needs: viewer. The API has no 'list provisions' endpoint yet, so paste a provision ID "
        "(for example from an agent run or a cross-reference below)."
    )
    pid = st.text_input("Provision ID", key="provision_id")
    if pid.strip():
        p = call(client.get_provision, pid)
        if p is not None:
            st.markdown(f"### {p['label']} {p['heading'] or ''}")
            st.markdown(
                f"`{p['path']}` · {p['instrument_id']} version **{p['version_label']}** "
                f"({p['stated_status']}{'' if p['verified'] else ', unverified'}) · "
                f"pages {p['page_start']}-{p['page_end']} · chars {p['char_start']}-{p['char_end']}"
            )
            if p["ancestors"]:
                st.caption("Inside: " + " > ".join(a["path"] for a in reversed(p["ancestors"])))
            st.text_area("Text (verbatim)", p["text"], height=300, disabled=True)
            c1, c2 = st.columns(2)
            with c1:
                st.markdown("**Definitions that apply here**")
                for d in p["definitions_in_scope"]:
                    st.markdown(f"- *{d['term']}* (in `{d['provision_id']}`)")
                if not p["definitions_in_scope"]:
                    st.caption("None found.")
            with c2:
                st.markdown("**Cross-references**")
                for r in p["cross_references"]:
                    target = r["to_provision_id"] or r["external_instrument_ref"] or "unresolved"
                    mark = "✅" if r["resolved"] else "⚠️"
                    st.markdown(f"- {mark} “{r['raw_text']}” → `{target}`")
                if not p["cross_references"]:
                    st.caption("None found.")


# ───────────────────────────── corpus sync ─────────────────────────────

with tab_sync:
    st.subheader("Ingest or refresh the corpus")
    st.caption(
        "Needs: admin. Reads the manifest and ingests any new or changed files. "
        "Unchanged files are skipped."
    )

    def _sync() -> None:
        try:
            st.session_state["sync_job"] = client.start_sync().data["job_id"]
        except ApiError as err:
            st.session_state["sync_error"] = err

    st.button("Start sync", type="primary", on_click=_sync)
    if err := st.session_state.pop("sync_error", None):
        show_error(err)
    job_id = st.text_input("Sync job ID", key="sync_job")
    if job_id.strip():
        auto = st.checkbox("Refresh until finished", value=True)
        job = call(client.get_sync, job_id)
        if job is not None:
            st.metric("Status", job["status"])
            if job["error"]:
                st.error(job["error"])
            if job["report"]:
                st.json(job["report"], expanded=False)
            if auto and job["status"] == "running":
                time.sleep(2)
                st.rerun()


# ───────────────────────────── agent runs ─────────────────────────────

TASKS = {
    "Ask a question (Q&A)": "qa",
    "Policy gap analysis": "gap_analysis",
    "Regulatory change analysis": "change_analysis",
    "Report from a finished run": "report",
}

with tab_runs:
    st.subheader("Start an agent run")
    st.caption(
        "Needs: analyst. Until M3-M4 the agents use mock models and synthetic test data, so "
        "results are placeholders. The API returns IDs, counts and timings only, never text."
    )
    task = TASKS[st.radio("Task", list(TASKS), horizontal=True)]
    request: dict[str, Any] = {"kind": task}
    if task == "qa":
        request["question"] = st.text_area(
            "Question", "What records must a bank keep, and for how long?"
        )
    elif task == "gap_analysis":
        request["policy_id"] = st.text_input(
            "Policy ID", "pol-a-aml", help="Synthetic test policy for tenant-a."
        )
        inst = st.text_input("Limit to instrument IDs (comma-separated, optional)")
        tags = st.text_input("Limit to topic tags (comma-separated, optional)")
        request["scope"] = {
            "instrument_ids": [s.strip() for s in inst.split(",") if s.strip()],
            "topic_tags": [s.strip() for s in tags.split(",") if s.strip()],
        }
    elif task == "change_analysis":
        request["from_version_id"] = st.text_input("Old version ID", "ref:version:syn-aml@2024")
        request["to_version_id"] = st.text_input("New version ID", "ref:version:syn-aml@2026")
        pols = st.text_input("Policy IDs to check (comma-separated)", "pol-a-aml")
        request["policy_ids"] = [s.strip() for s in pols.split(",") if s.strip()]
    else:
        request["report_kind"] = st.selectbox("Report kind", ["gap", "change"])
        request["source_run_id"] = st.text_input("Source run ID (a completed run)")
    set_date = st.checkbox("Use a specific as-of date (default: today)")
    run_as_of = st.date_input("As of", disabled=not set_date, key="run_as_of")

    def _launch() -> None:
        # A callback runs before the page redraws, so it may fill in the Run ID box below.
        try:
            launched = client.launch_run(request, run_as_of.isoformat() if set_date else None)
        except ApiError as err:
            st.session_state["launch_error"] = err
            return
        st.session_state["run_lookup"] = launched.data["run_id"]
        st.session_state["launch_ok"] = launched.data["run_id"]

    st.button("Launch run", type="primary", on_click=_launch)
    if err := st.session_state.pop("launch_error", None):
        show_error(err)
    if ok := st.session_state.pop("launch_ok", None):
        st.success(f"Run started: `{ok}`")

    st.divider()
    st.subheader("Inspect a run")
    run_id = st.text_input("Run ID", key="run_lookup")
    if run_id.strip():
        run = call(client.get_run, run_id)
        if run is not None:
            c1, c2, c3, c4 = st.columns(4)
            c1.metric("Status", run["status"])
            c2.metric("Steps", run["totals"]["steps"])
            c3.metric(
                "Tokens in / out", f"{run['totals']['tokens_in']} / {run['totals']['tokens_out']}"
            )
            c4.metric("As of", run["as_of"])
            if run["status"] == "awaiting_human":
                st.warning("Paused for a human decision. Open the **Approvals** tab.")
            summary = run["summary"]
            if summary["plan"]:
                st.markdown("**Plan**")
                st.dataframe(pd.DataFrame(summary["plan"]), hide_index=True)
            if summary["findings"]:
                st.markdown("**Suggested findings** (for human review, not a verdict)")
                st.dataframe(pd.DataFrame(summary["findings"]), hide_index=True)
            if summary["answer_abstained"] is not None:
                st.markdown(
                    "**Answer:** "
                    + (
                        "abstained (not enough evidence)"
                        if summary["answer_abstained"]
                        else f"{len(summary['answer_claim_ids'])} cited claim(s)"
                    )
                )
            if summary["errors"]:
                st.markdown("**Errors**")
                st.dataframe(pd.DataFrame(summary["errors"]), hide_index=True)
            st.markdown("**Steps**")
            st.dataframe(
                pd.DataFrame(run["steps"])[
                    [
                        "node",
                        "mode",
                        "kind",
                        "tool",
                        "outcome",
                        "tokens_in",
                        "tokens_out",
                        "latency_ms",
                        "item_id",
                    ]
                ]
                if run["steps"]
                else pd.DataFrame(),
                width="stretch",
                hide_index=True,
            )
            with st.expander("Full run record (JSON)"):
                st.code(json.dumps(run, indent=2), language="json")
            if run["status"] == "running" and st.checkbox("Refresh while running", value=True):
                time.sleep(2)
                st.rerun()


# ───────────────────────────── approvals ─────────────────────────────

with tab_approvals:
    st.subheader("Human approvals")
    st.caption(
        "Listing needs analyst; deciding needs compliance_officer. Segregation of duties is on "
        "by default: switch the sidebar role to **compliance_officer** to decide a run an "
        "analyst started."
    )
    which = st.radio("Show", ["pending", "decided", "all"], horizontal=True)
    approvals = call(client.list_approvals, None if which == "all" else which)
    if approvals is not None:
        if not approvals:
            st.info("Nothing here.")
        for a in approvals:
            with st.container(border=True):
                st.markdown(
                    f"**{a['interrupt']}** · run `{a['run_id']}` · status **{a['status']}**"
                    + (
                        f" · decision **{a['decision']}** by {a['decided_by']}"
                        if a["decision"]
                        else ""
                    )
                )
                st.markdown("Items: " + ", ".join(f"`{i}`" for i in a["item_ids"]))
                if a["items_needing_review"]:
                    st.warning(
                        "Flagged for closer review: "
                        + ", ".join(f"`{i}`" for i in a["items_needing_review"])
                    )
                if a["status"] != "pending":
                    continue
                key = a["approval_id"]
                decision = st.radio(
                    "Decision", ["approve", "reject", "edit"], horizontal=True, key=f"d-{key}"
                )
                reason = st.text_input("Reason", key=f"r-{key}")
                edits: list[dict[str, str]] = []
                if decision == "edit":
                    item = st.selectbox("Item", a["item_ids"], key=f"i-{key}")
                    field = st.selectbox(
                        "Field",
                        [
                            "coverage",
                            "suggested_risk",
                            "suggested_action",
                            "rationale",
                            "title",
                            "description",
                            "owner_department",
                        ],
                        key=f"f-{key}",
                    )
                    value = st.text_input("New value", key=f"v-{key}")
                    edits = [{"item_id": item, "field": field, "value": value}]
                if st.button("Submit decision", key=f"s-{key}"):
                    done = call(client.decide, key, decision, reason or None, edits)
                    if done:
                        st.success(f"Recorded. Run is now **{done['status']}**.")
