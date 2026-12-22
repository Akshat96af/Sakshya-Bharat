"""Step 6, Papers: the papers drafted from the approved holds only (drafts.compose), read on screen, downloaded
for Word (to edit), and saved into the case folder with their hashes (drafts.save). While anything stands in the way of
issuing them (a serious check, an unchecked reading, an undecided payment, a stale approval, a file not read yet),
every paper says PROVISIONAL and this step lists why."""

from __future__ import annotations

import re
from collections.abc import Callable

import streamlit as st
import streamlit.components.v1 as components

from app import frame
from app.look import esc, prose, when, word
from sakshya_trail import drafts, log
from sakshya_trail.common import plural
from sakshya_trail.contracts import PaperType
from sakshya_trail.drafts import word as wordfile

# Papers are downloaded for Word, not printed from the app (uv, 21 Dec: the officer edits them, filling each
# [fill: ...] and checking each [verify]). With python-docx installed (requirements-extras.txt) each paper is a real
# .docx (drafts.word, uv 22 Dec). Without it, the fallback below: an HTML document saved with Word's own page settings,
# which Word opens as an editable document in Print Layout, A4.
_WORD_CSS = """
@page WordSection1 { size: 595.3pt 841.9pt; margin: 51pt 48pt 51pt 48pt; }
div.WordSection1 { page: WordSection1; }
body { background: #FFFFFF; }
.sheet { width: auto; min-height: 0; margin: 0; padding: 0; border: none; }
.noprint { display: none; }
"""


def word_doc(html: str) -> bytes:
    """A paper (drafts' print-ready HTML) as a Word document: the same text, tables and styles, A4, Print Layout."""
    css = re.search(r"<style>(.*?)</style>", html, re.S)
    body = re.search(r"<body>(.*)</body>", html, re.S)
    title = re.search(r"<title>(.*?)</title>", html, re.S)
    return ("\ufeff<html xmlns:o=\"urn:schemas-microsoft-com:office:office\" "
            "xmlns:w=\"urn:schemas-microsoft-com:office:word\" xmlns=\"http://www.w3.org/TR/REC-html40\">"
            "<head><meta charset=\"utf-8\"><title>" + (title.group(1) if title else "Paper") + "</title>"
            "<!--[if gte mso 9]><xml><w:WordDocument><w:View>Print</w:View><w:Zoom>100</w:Zoom>"
            "<w:DoNotOptimizeForBrowser/></w:WordDocument></xml><![endif]-->"
            "<style>" + (css.group(1) if css else "") + _WORD_CSS + "</style></head><body>"
            "<div class=\"WordSection1\">" + (body.group(1) if body else html) + "</div></body></html>"
            ).encode("utf-8")


def word_file(case_id: str, n: int, p) -> tuple[str, str, Callable[[], bytes]]:
    """(file name, mime type, bytes made on click) of a paper for Word: .docx, or .doc without python-docx."""
    stem = f"{case_id}_{n + 1:02d}_{p.key}"
    if wordfile.available():
        return f"{stem}.docx", wordfile.MIME, lambda: wordfile.docx(p.html)
    return f"{stem}.doc", "application/msword", lambda: word_doc(p.html)


def word_button(v, n: int, p, key: str) -> None:
    name, mime, data = word_file(v.meta.case_id, n, p)
    st.download_button("Download for Word", data,                         # made on click: no stale link (A9)
                       file_name=name, mime=mime, key=key, type="tertiary", on_click="ignore",
                       icon=":material/download:",
                       help="A Word document (A4) to edit: fill each [fill: ...], check each [verify], then sign"
                            + ("" if name.endswith(".docx") else "; save it from Word as .docx"))


_PAISE_00 = re.compile(r"(₹[0-9,]+)\.00(?![0-9])")


def screen_money(text: str) -> str:
    """Paper titles on screen in the app's one money format, ₹19,000 (the papers themselves keep ₹19,000.00, the
    form a notice uses; feedback A11)."""
    return _PAISE_00.sub(r"\1", text)


def show(ctx: frame.Ctx, state, states) -> None:
    v = ctx.v
    frame.step_head("Papers", "The notice to each bank, the report to the Magistrate and the evidence register, "
                              "drafted from the approved holds only. Read each paper, then save them: the saved "
                              "papers go into the case folder with their hashes, and the process log records it.")
    frame.flash()
    if frame.waiting(state, states):
        _process_report(ctx)
        frame.foot(states, "papers")
        return
    papers = v.papers
    reasons = papers[0].provisional if papers else []
    if reasons:
        st.html('<div class="rule-serious">' + word("Provisional", "Do not issue these papers yet.")
                + "&ensp;Do not issue these papers until these are settled:<ul class='reasons'>"
                + "".join(f"<li>{esc(prose(r))}</li>" for r in reasons) + "</ul></div>")
    _saved(ctx, bool(reasons))
    for n, p in enumerate(papers):
        _paper_row(ctx, n, p)
    _process_report(ctx)
    frame.foot(states, "papers")


def _saved(ctx: frame.Ctx, provisional: bool) -> None:
    v = ctx.v
    entry = next((e for e in reversed(v.log) if e.action == "draft_papers"), None)
    save_id = v.drafts[0].draft_id.split("-")[0] if v.drafts else ""
    if not v.drafts:
        line = '<span class="say">Not saved yet.</span>'
    elif v.papers_outdated:
        line = (word("Changed", "The case changed after the papers were saved: what the papers would say now is "
                                "different from the saved files.")
                + f'&ensp;<span class="small">Saved as {esc(save_id)}'
                + (f" at {esc(when(entry.ts))}" if entry else "") + "; the case changed since. Save them again.</span>")
    else:
        line = (word("Saved") + f'&ensp;<span class="small">As {esc(save_id)}'
                + (f" at {esc(when(entry.ts))}" if entry else "")
                + (", provisional" if provisional else "") + ", in the case folder papers/.</span>")
    with st.container(horizontal=True, gap="small", vertical_alignment="center", key="papers-save"):
        st.html(line)
        if st.button("Save the papers", key="papers-save-btn", disabled=not ctx.can_decide,
                     type="primary" if not v.drafts or v.papers_outdated else "secondary",
                     help="Write each paper as shown into the case folder, with its sha256 in the process log"):
            ctx.do(lambda: drafts.save(ctx.store, ctx.by, v.meta, v.paper_extra),
                   f"{plural(len(v.papers), 'paper')} saved in the case folder.", recompute=False)
    frame.need_name(ctx)


def _from(v, p) -> str:
    if p.paper_type == PaperType.s63_part_a:
        return "Every file of the case, with its full SHA-256 hash"
    names = [v.entity_name(hc.split(":", 1)[1]) for hc in p.from_approved]
    return "From the approved " + ("hold on " if len(names) == 1 else "holds on ") + ", ".join(names)


def _paper_row(ctx: frame.Ctx, n: int, p) -> None:
    v = ctx.v
    marks = (f"{plural(len(p.verify_marks), 'legal phrase')} to verify, "
             f"{plural(len(p.gaps), 'fact')} to fill in by hand")
    with st.container(key=f"row-paper-{n}", gap="small"):
        st.html(f"<b>{esc(screen_money(prose(p.title)))}</b><div class='small'>{esc(_from(v, p))}. {esc(marks)}.</div>")
        with st.container(horizontal=True, gap="small"):
            if st.button("Read", key=f"paper-read-{n}", type="tertiary", icon=":material/description:"):
                frame.open_dialog("paper", n)
            word_button(v, n, p, f"paper-dl-{n}-{v.meta.case_id}")


def _process_report(ctx: frame.Ctx) -> None:
    """The process report goes with the papers: what was read, checked and decided, from the process log only."""
    v = ctx.v
    with st.container(key="row-process-report", gap="small"):
        st.html("<b>Process report</b><div class='small'>Every step the tool and the officer took, in order, with each "
                "file's sha256 and whether the log's chain is intact. Built from the process log only.</div>")
        st.download_button("Download", lambda: log.report(v.meta.case_id, v.store.runs_dir).encode("utf-8"),
                           file_name=f"{v.meta.case_id}_process_report.html", mime="text/html",
                           key=f"process-report-dl-{v.meta.case_id}", type="tertiary", on_click="ignore",
                           icon=":material/download:",
                           help="The process report as an HTML file: open it in a browser to print it")


@st.dialog("Paper", width=900)
def paper_dialog(v, n) -> None:
    papers = v.papers
    if not isinstance(n, int) or not 0 <= n < len(papers):
        st.html('<p class="lead">This paper is not drafted any more: the case changed. Close this and look again.</p>')
        return
    p = papers[n]
    st.html(f'<p class="lead">{esc(screen_money(prose(p.title)))}</p>'
            '<p class="small">As it would be saved now; download it for Word to edit it. [verify] marks legal '
            "wording to check against the bare act and the SOP; [fill: ...] marks a fact to add by hand.</p>")
    word_button(v, n, p, f"paper-dlg-dl-{n}-{v.meta.case_id}")
    components.html(p.html, height=520, scrolling=True)
