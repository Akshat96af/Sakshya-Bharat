"""drafts/word.py: each paper as a real Word document (.docx) the officer edits: A4, the paper's own words in the same
order, every [fill: ...] and [verify] kept, each table a Word table with its header row repeated on a new page, and
Word's current mode (no Compatibility Mode). Needs python-docx (requirements-extras.txt); skipped without it.

Run: pytest -q tests/test_paper_word.py
"""

import html as htmllib
import io
import re
import zipfile

import pytest
from test_drafts import CASES, by_type, worked

from sakshya_trail import drafts, pipeline
from sakshya_trail.contracts import PaperType
from sakshya_trail.drafts import word

docx = pytest.importorskip("docx")
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


@pytest.fixture
def c01(tmp_path):
    store, _ = pipeline.run_folder(CASES / "C01", runs_dir=tmp_path)
    yield store
    store.close()


def _xml(data: bytes, part: str = "word/document.xml") -> str:
    return zipfile.ZipFile(io.BytesIO(data)).read(part).decode("utf-8")


def _words_of_docx(data: bytes) -> str:
    """Every letter of the document in order, without spaces (tables cell by cell, merged cells once)."""
    d = docx.Document(io.BytesIO(data))
    return re.sub(r"[\s\u00a0]+", "", "".join(t.text or "" for t in d.element.body.iter(W + "t")))


def _words_of_paper(page: str) -> str:
    """The paper's letters in order, without spaces, with each numbered list's numbers as Word shows them."""
    body = re.search(r"<body>(.*)</body>", page, re.S).group(1)

    def number(m):
        n = iter(range(1, 1000))
        return re.sub(r"<li>", lambda _: f"<li>{next(n)}.", m.group(0))
    body = re.sub(r"<ol>.*?</ol>", number, body, flags=re.S)
    body = re.sub(r"<ul>(.*?)</ul>", lambda m: m.group(0).replace("<li>", "<li>\u2022"), body, flags=re.S)
    return re.sub(r"[\s\u00a0]+", "", htmllib.unescape(re.sub(r"<[^>]+>", "", body)))


def test_python_docx_is_there():
    assert word.available()


def test_every_c01_paper_keeps_its_words_marks_and_tables_in_word(c01):
    worked(c01)
    papers = drafts.compose(c01)
    assert len(papers) == 4
    for p in papers:
        data = word.docx(p.html)
        assert data[:2] == b"PK"                                                 # a real .docx (a zip)
        assert _words_of_docx(data) == _words_of_paper(p.html), p.key           # same words, same order
        xml = _xml(data)
        assert xml.count("[fill:") == p.html.count("[fill:")
        assert xml.count("[verify]") == p.html.count("[verify]")
        assert xml.count("<w:tbl>") == p.html.count("<table")


def test_the_word_document_is_a4_in_word_s_current_mode_with_the_paper_s_title(c01):
    worked(c01)
    notice = by_type(drafts.compose(c01), PaperType.s106_notice)[0]
    data = word.docx(notice.html)
    d = docx.Document(io.BytesIO(data))
    sec = d.sections[0]
    assert round(sec.page_width.mm) == 210 and round(sec.page_height.mm) == 297
    assert round(sec.left_margin.mm) == 17 and round(sec.top_margin.mm) == 18
    assert 'w:name="compatibilityMode"' in _xml(data, "word/settings.xml") and 'w:val="15"' in _xml(
        data, "word/settings.xml")
    title = re.search(r"<title>(.*?)</title>", notice.html).group(1)
    assert d.core_properties.title == htmllib.unescape(title)
    assert d.core_properties.author == "Sakshya-Trail"
    assert d.styles["Normal"].font.name == "Times New Roman"


def test_headings_are_word_headings_and_table_headers_repeat_on_a_new_page(c01):
    worked(c01)
    report = by_type(drafts.compose(c01), PaperType.seizure_report_magistrate)[0]
    d = docx.Document(io.BytesIO(word.docx(report.html)))
    heads = [p.text for p in d.paragraphs if p.style.name.startswith("Heading")]
    assert heads and all(h for h in heads)
    assert "How the amounts were worked out" in " ".join(heads)
    xml = _xml(word.docx(report.html))
    assert '<w:tblHeader w:val="true"/>' in xml
    # a heading is black, not Word's blue
    assert d.styles["Heading 2"].font.color.rgb == docx.shared.RGBColor.from_string("111827")


def test_the_marks_keep_their_colour_and_the_hashes_their_typeface(c01):
    worked(c01)
    register = by_type(drafts.compose(c01), PaperType.s63_part_a)[0]
    d = docx.Document(io.BytesIO(word.docx(register.html)))
    runs = [r for t in d.tables for row in t.rows for c in row.cells for p in c.paragraphs for r in p.runs]
    runs += [r for p in d.paragraphs for r in p.runs]
    fills = [r for r in runs if r.text.startswith("[fill:")]
    assert fills and all(str(r.font.color.rgb) == "8F5A00" for r in fills)
    hashes = [r for r in runs if re.fullmatch(r"[0-9a-f]{64}", r.text)]
    assert hashes and all(r.font.name == "Consolas" for r in hashes)


def test_a_short_column_is_never_narrower_than_its_longest_word(c01):
    worked(c01)
    notice = by_type(drafts.compose(c01), PaperType.s106_notice)[0]
    d = docx.Document(io.BytesIO(word.docx(notice.html)))
    files = d.tables[-1]                                                         # Ref, File, SHA-256
    assert [c.text for c in files.rows[0].cells] == ["Ref", "File", "SHA-256"]
    ref, file_, sha = (files.rows[0].cells[i].width.mm for i in range(3))
    assert ref >= 10 and file_ >= 45 and sha > file_
    assert ref + file_ + sha == pytest.approx(176, abs=1)                       # the page's width, 210 - 2 x 17


def test_tags_the_papers_do_not_use_keep_their_text():
    page = ('<html><head><title>T</title><style>p{}</style></head><body><div class="sheet"><h1>Head</h1>'
            '<p>One <em>two</em> <code>three</code></p><ul><li>a</li><li>b</li></ul>'
            '<table><tr><td colspan=2>wide</td></tr><tr><td>x</td><td class=num>9</td></tr></table>'
            "loose words</div></body></html>")
    data = word.docx(page)
    assert _words_of_docx(data) == "HeadOnetwothree\u2022a\u2022bwidex9loosewords"
