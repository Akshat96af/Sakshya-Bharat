"""Sakshya-Trail officer app. Start it with run_demo.ps1, or from code/: streamlit run app/main.py

Six steps (files, readings, money trail, split, approve, papers); the case picker, the officer's name, the checks
and the process log sit in the bar across the top of every step. The app calls engine functions only; it works offline.
"""

import sys
from pathlib import Path

CODE = Path(__file__).resolve().parents[1]
if str(CODE) not in sys.path:
    sys.path.insert(0, str(CODE))

import streamlit as st  # noqa: E402

from app import case as cs  # noqa: E402
from app import errors, frame, look  # noqa: E402
from app.steps import approve, files, papers, readings, split, trail  # noqa: E402

SCREENS = {"files": files.show, "readings": readings.show, "trail": trail.show, "split": split.show,
           "approve": approve.show, "papers": papers.show}
DIALOGS = {"checks": lambda v, _: frame.checks_dialog(v), "log": lambda v, _: frame.log_dialog(v),
           "source": frame.source_dialog, "paper": papers.paper_dialog}

st.set_page_config(page_title="Sakshya-Trail", page_icon=":material/account_balance:", layout="wide",
                   initial_sidebar_state="collapsed")
st.html(look.css())
frame.page_scripts()

STEP_NAMES = {"files": "Files", "readings": "Readings", "trail": "Money trail", "split": "Split",
              "approve": "Approve", "papers": "Papers"}


def page() -> None:
    cases, skipped = cs.scan_cases()
    bar = frame.casebar()
    frame.skipped_cases(skipped)
    # the open case and step are also in the address (?case=..&step=..), so a browser refresh comes back to them
    case_id = frame.sidebar(cases, st.session_state.get("case") or st.query_params.get("case"), bar)
    if case_id is None:
        st.html('<p class="title">Sakshya-Trail</p><p class="lead">No case folders were found in '
                f"{look.esc(cs.cases_dir())}.</p>")
        st.stop()
    meta = next(m for m in cases if m.case_id == case_id)
    switched = st.session_state.get("case") != case_id
    if switched:
        restored = "case" not in st.session_state and st.query_params.get("case") == case_id
        st.session_state["case"] = case_id
        st.session_state["step"] = st.query_params.get("step", "files") if restored else "files"
        st.session_state["officer"] = f"{meta.io_rank} {meta.io_name}".strip()
        for k in ("reading_pick", "dialog", "flash"):
            st.session_state.pop(k, None)
        cs.clear_selections(st.session_state)

    first, pictures = cs.first_open(case_id)
    opening = st.empty()
    if switched or first:
        # the previous case's page stays on screen (marked stale) until this run replaces it: hide it, and say
        # what is happening instead (uv's test, 21 Dec)
        opening.html('<style>[data-stale="true"] { display: none !important; }</style>'
                     f'<p class="lead">{look.esc(cs.opening_message(cs.title(meta), first, pictures))}</p>')
    with st.spinner("Reading the files…" if first else "Opening…"):
        store = cs.open_store(case_id)
    try:
        view = cs.load(store, meta)
        ctx = frame.Ctx(store, view, st.session_state.get("officer", ""))
        frame.sidebar_case(ctx, bar)
        frame.header(view)
        states = cs.steps(view)
        current = st.session_state.get("step", "files")
        if current not in SCREENS:
            current = st.session_state["step"] = "files"
        st.query_params.update(case=case_id, step=current)
        frame.stepbar(states, current)
        SCREENS[current](ctx, next(s for s in states if s.key == current), states)
        pending = st.session_state.pop("dialog", None)
        if pending and pending[0] in DIALOGS:
            DIALOGS[pending[0]](view, pending[1])
    finally:
        store.close()
        opening.empty()          # the new case is drawn: the message and the rule hiding the old case go


try:
    page()
except Exception as exc:  # noqa: BLE001 - every error is shown as a plain diagnosis, never as a bare traceback
    errors.show(errors.diagnose(exc, step=STEP_NAMES.get(st.session_state.get("step", ""), "opening"),
                                case_id=st.session_state.get("case", "")))
