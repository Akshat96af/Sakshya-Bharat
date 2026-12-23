"""Step 1, Files: every file of the case as received, adding and removing files, and reading only what is new."""

from __future__ import annotations

import hashlib

import pandas as pd
import streamlit as st

from app import case as cs
from app import frame
from app.look import esc, short, when, word
from app.steps import readings
from sakshya_trail import review
from sakshya_trail.common import plural
from sakshya_trail.contracts import Source

TYPES = ["csv", "xlsx", "xlsm", "pdf", "png", "jpg", "jpeg", "webp", "bmp", "gif", "tif", "tiff"]


def _size(n: int) -> str:
    return f"{n / 1024:,.1f} KB" if n < 1024 * 1024 else f"{n / 1024 / 1024:,.1f} MB"


def table_key(listed, pending) -> str:
    """The files table's key names its rows in order. The table keeps a ticked row by its number, and a removal moves
    the file to the end of the list (a new file adds a row), so the same number would tick another file and open it,
    with "Remove from the case" now on a file the officer never picked (app check, 22 Dec). A new order gets a new
    key, so nothing is ticked."""
    names = [e.evidence_id for e in listed] + [f"new:{p.name}" for p in pending]
    return "files-table-" + hashlib.sha256("|".join(names).encode()).hexdigest()[:12]


def show(ctx: frame.Ctx, state, states) -> None:
    v = ctx.v
    frame.step_head("Files", "Every file of the case, kept as received with its sha256. The app reads only new or "
                             "changed files and reuses what it has already read.")
    frame.flash()
    if v.pending:
        names = ", ".join(p.name for p in v.pending[:4]) + (f" and {len(v.pending) - 4} more"
                                                             if len(v.pending) > 4 else "")
        st.html(f'<div class="strip">{plural(len(v.pending), "new file")} waiting to be read: {esc(names)}.</div>')
        if st.button("Read new files", type="primary", key="read-new"):
            with st.spinner("Reading the new files. A screenshot or a scanned page can take up to a minute the first "
                            "time."):
                new, unchanged = cs.read_new(ctx.store)
            st.session_state["flash"] = (f"{plural(new, 'new file')} read"
                                         + (f"; {plural(unchanged, 'file')} unchanged." if unchanged else "."))
            st.session_state["upload_round"] = st.session_state.get("upload_round", 0) + 1
            st.rerun()

    live = [e for e in v.evidence if e.evidence_id not in v.removed]
    gone = [e for e in v.evidence if e.evidence_id in v.removed]
    listed = live + gone
    rows = [{"File": e.file, "Kind": cs.KIND_NAMES.get(e.kind, "Not sorted"), "Status": v.file_word(e),
             "Size": _size(e.size_bytes), "Added": when(e.added_at), "sha256": short(e.sha256)} for e in listed]
    rows += [{"File": p.name, "Kind": "", "Status": "New", "Size": _size(p.stat().st_size), "Added": "",
              "sha256": ""} for p in v.pending]
    if not rows:
        st.html('<p class="lead">No files yet. Add the statements, the trail report and any screenshots below.</p>')
    else:
        # every file and every column in view at a laptop's width (feedback A2, A6; 1173 px: about 740 px of
        # columns, uv's test 21 Dec): all rows shown, set widths
        event = st.dataframe(
            pd.DataFrame(rows), hide_index=True, on_select="rerun", selection_mode="single-row",
            key=table_key(listed, v.pending),
            height="content" if len(rows) <= 30 else "auto",
            column_config={
                "File": st.column_config.TextColumn("File", width=220),
                "Kind": st.column_config.TextColumn("Kind", width=100),
                "Status": st.column_config.TextColumn(
                    "Status", width=80, help="Read: rows taken. Not read: see the checks. Kept: in the case "
                                                  "with its hash; this kind of file is not read. Removed: taken out "
                                                  "by the officer, copy kept. New: not read yet."),
                "Size": st.column_config.TextColumn("Size", width=75, alignment="right"),
                "Added": st.column_config.TextColumn("Added", width=125),
                "sha256": st.column_config.TextColumn(
                    "sha256", width=105, help="The first 12 characters; the full hash is in the evidence "
                                                  "register and the papers."),
            })
        picked = event.selection.rows if event and event.selection else []
        if not picked:
            st.session_state.pop("files_opened", None)
        if picked and picked[0] < len(listed):
            e = listed[picked[0]]
            if st.session_state.get("files_opened") != e.evidence_id:   # a click on a file opens it, once (A7)
                st.session_state["files_opened"] = e.evidence_id
                frame.open_dialog("source", Source(evidence_id=e.evidence_id, file=e.file,
                                                   sha256=e.sha256).model_dump(mode="json"))
            st.html(f'<p class="say">Selected: {esc(e.file)} ({esc(e.evidence_id)}), {word(v.file_word(e))}, '
                    f'sha256 <span class="mono">{esc(short(e.sha256))}</span> (in full in the evidence register)'
                    "</p>")
            with st.container(horizontal=True, gap="small"):
                if st.button("Open", key=f"open-{e.evidence_id}"):
                    frame.open_dialog("source", Source(evidence_id=e.evidence_id, file=e.file,
                                                       sha256=e.sha256).model_dump(mode="json"))
                if e.evidence_id not in v.removed:
                    with st.popover("Set what it is", disabled=not ctx.can_decide):
                        st.html(f'<p class="small">Sorted as {esc(cs.KIND_NAMES.get(e.kind, "not sorted").lower())}'
                                f"{' by you' if e.kind_by and e.kind_by.value == 'officer' else ''}. Set the right "
                                "kind and the case is read again.</p>")
                        readings.kind_setter(ctx, e)
                    with st.popover("Remove from the case", disabled=not ctx.can_decide,
                                    key=f"danger-rm-{e.evidence_id}"):
                        st.html('<p class="small">For a file added by mistake. Its copy and hash stay on record; '
                                "the trail and split are worked out again without it.</p>")
                        why = st.text_input("Reason", key=f"why-rm-{e.evidence_id}")
                        if st.button("Remove", key=f"rm-{e.evidence_id}", disabled=not why.strip()):
                            ctx.do(lambda: review.remove_file(ctx.store, e.evidence_id, ctx.by, why.strip()),
                                   f"{e.file} was taken out of the case; its copy is kept on record.")
        frame.need_name(ctx)

    st.html('<p class="sub">Add files</p>')
    files = st.file_uploader(
        "Statements (CSV, XLSX, PDF), the trail report, screenshots of payments", type=TYPES,
        accept_multiple_files=True, key=f"upload-{v.meta.case_id}-{st.session_state.get('upload_round', 0)}",
        help="The app copies each file into the case and hashes it. Nothing leaves this computer.")
    if files:                                             # the uploader's key names the case: no file follows a switch
        notes, saved = [], False
        for f in files:
            try:
                _, what = cs.save_upload(ctx.store, f.name, f.getvalue(), ctx.by)
            except (ValueError, OSError) as exc:
                notes.append(f"{f.name}: not added ({exc})")
                continue
            saved = saved or what == "saved"
            if what != "saved":
                notes.append(what)
        st.session_state["upload_round"] = st.session_state.get("upload_round", 0) + 1
        if notes:
            st.session_state["flash"] = "; ".join(notes) + "."
        st.rerun()
    frame.foot(states, "files", ready=bool(v.evidence) and not v.pending)
