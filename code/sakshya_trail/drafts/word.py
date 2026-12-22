"""drafts.word: a paper as a real Word document (.docx), for the officer to fill in, check and sign.

    word.available()      True when python-docx is installed (requirements-extras.txt, setup.ps1 -WithExtras)
    word.docx(html)       the paper's bytes as .docx: A4, the same headings, paragraphs, lists and tables as the
                          paper drafts.compose wrote, [fill: ...] and [verify] marks kept in their colour to find

The papers are HTML that drafts writes itself, from a small set of tags (h1-h3, p, b, br, span, div, ol, ul, li,
table with thead, tbody, tfoot, th, td and colspan, footer). Each is mapped to Word's own paragraph, list and table
formatting, so the officer edits a normal document: no web layout, no conversion message when it opens. Tags outside
that set keep their text. Nothing here decides what a paper says: the words come from drafts.compose only.
"""

from __future__ import annotations

import importlib.util
import io
import re
from dataclasses import dataclass, field
from html.parser import HTMLParser

MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

# the paper's look (drafts.CSS), in Word's units
_FONT = "Times New Roman"
_MONO = "Consolas"
_INK = "111827"
_MARK = "8F5A00"            # [fill: ...] and [verify]: the warning colour of the app
_SERIOUS = "9B1C1C"         # PROVISIONAL
_MUTED = "374151"
_SHADE = "F5F4F0"           # header cells
_HEADINGS = {"h1": ("Heading 1", 13), "h2": ("Heading 2", 12), "h3": ("Heading 3", 11)}   # Word's navigation pane
_VOID = {"br", "meta", "hr", "img", "link", "col"}


def available() -> bool:
    return importlib.util.find_spec("docx") is not None


# ---------------------------------------------------------------- the paper's HTML as a small tree

@dataclass
class _El:
    tag: str
    cls: set[str] = field(default_factory=set)
    colspan: int = 1
    kids: list = field(default_factory=list)       # _El or str


class _Tree(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = _El("root")
        self.stack = [self.root]
        self.title = ""

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        el = _El(tag, set((a.get("class") or "").split()), int(a.get("colspan") or 1))
        self.stack[-1].kids.append(el)
        if tag not in _VOID:
            self.stack.append(el)

    def handle_startendtag(self, tag, attrs):
        self.stack[-1].kids.append(_El(tag))

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):     # close up to the matching tag, if it is open
            if self.stack[i].tag == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        if self.stack[-1].tag == "title":
            self.title += data
        if self.stack[-1].tag not in ("style", "script", "title"):
            self.stack[-1].kids.append(data)


def _find(el: _El, tag: str) -> _El | None:
    for k in el.kids:
        if isinstance(k, _El):
            if k.tag == tag:
                return k
            found = _find(k, tag)
            if found is not None:
                return found
    return None


# ---------------------------------------------------------------- Word

@dataclass
class _Look:
    bold: bool = False
    size: float | None = None
    color: str | None = None
    font: str | None = None
    caps: bool = False

    def but(self, **kw) -> _Look:
        return _Look(**{**self.__dict__, **kw})


class _Writer:
    def __init__(self, document):
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        from docx.shared import Mm, Pt, RGBColor
        self.d = document
        self.Pt, self.Mm, self.RGB, self.ALIGN = Pt, Mm, RGBColor, WD_ALIGN_PARAGRAPH
        sec = document.sections[0]
        self.width_mm = (sec.page_width - sec.left_margin - sec.right_margin) / Mm(1)
        self.par = None             # the paragraph text goes into now
        self.fresh = True           # nothing written in it yet (drop leading spaces)

    # -- paragraphs
    def new_par(self, container=None, style: str | None = None, **fmt):
        container = container if container is not None else self.d
        if hasattr(container, "paragraphs") and not hasattr(container, "add_section") and container.paragraphs \
                and not container.paragraphs[-1].runs and not getattr(container, "_used", False):
            p = container.paragraphs[-1]                 # a table cell starts with one empty paragraph: use it
            container._used = True
            if style:
                p.style = self.d.styles[style]
        else:
            p = container.add_paragraph(style=style)
        pf = p.paragraph_format
        for k, val in fmt.items():
            setattr(pf, k, val)
        self.par, self.fresh = p, True
        return p

    def text(self, s: str, look: _Look, container) -> None:
        s = re.sub(r"[ \t\r\n\f]+", " ", s)
        if self.par is None:
            self.new_par(container)
        if self.fresh:
            s = s.lstrip(" ")
        if not s:
            return
        run = self.par.add_run(s)
        f = run.font
        f.bold = look.bold or None
        if look.size:
            f.size = self.Pt(look.size)
        if look.color:
            f.color.rgb = self.RGB.from_string(look.color)
        if look.font:
            f.name = look.font
        if look.caps:
            f.all_caps = True
        self.fresh = False

    def br(self, container) -> None:
        if self.par is None:
            self.new_par(container)
        self.par.add_run().add_break()
        self.fresh = True

    # -- walking the tree
    def inline(self, el: _El, look: _Look, container) -> None:
        for k in el.kids:
            if isinstance(k, str):
                self.text(k, look, container)
            elif k.tag == "br":
                self.br(container)
            elif k.tag in ("b", "strong", "th"):
                self.inline(k, look.but(bold=True), container)
            elif k.tag in ("i", "em"):
                self.inline(k, look, container)
            elif k.tag == "span":
                self.inline(k, self.span(k, look), container)
            elif k.tag in ("p", "div", "h1", "h2", "h3", "ol", "ul", "table", "footer"):
                self.block(k, look, container)
            else:
                self.inline(k, look, container)

    def span(self, el: _El, look: _Look) -> _Look:
        if el.cls & {"verify", "fill"}:
            return look.but(color=_MARK, size=10)
        if "hash" in el.cls:
            return look.but(font=_MONO, size=8.5)
        return look

    def block(self, el: _El, look: _Look, container) -> None:
        Pt = self.Pt
        small = look.but(size=10) if "small" in el.cls else look
        if el.tag in _HEADINGS:
            style, _ = _HEADINGS[el.tag]
            self.new_par(container, style)
            self.inline(el, look, container)
        elif el.tag == "p":
            self.new_par(container, space_after=Pt(10 if "block" in el.cls else 8))
            self.inline(el, small, container)
        elif el.tag in ("ol", "ul"):
            for n, li in enumerate((k for k in el.kids if isinstance(k, _El) and k.tag == "li"), 1):
                self.new_par(container, left_indent=Pt(18), first_line_indent=Pt(-14), space_after=Pt(2))
                self.text(f"{n}.\u00a0" if el.tag == "ol" else "\u2022\u00a0", look.but(size=11), container)
                self.fresh = False
                self.inline(li, look.but(size=11), container)
            self.par = None
        elif el.tag == "table":
            self.table(el, small, container)
        elif el.tag == "footer":
            p = self.new_par(container, space_before=Pt(18))
            _border(p, "top", "9CA3AF", 4)
            self.inline(el, look.but(size=9, color=_MUTED), container)
        elif el.tag == "div" and "provisional" in el.cls:
            p = self.new_par(container, left_indent=Pt(9), space_after=Pt(14))
            _border(p, "left", _SERIOUS, 24)
            self.inline(el, look.but(size=10.5), container)
            for r in p.runs:
                if r.bold:
                    r.font.color.rgb = self.RGB.from_string(_SERIOUS)
        elif el.tag == "div" and "draftline" in el.cls:
            self.new_par(container, space_after=Pt(12))
            self.inline(el, look.but(size=9, color=_MUTED, caps=True), container)
        elif el.tag == "div" and "sign" in el.cls:
            self.par = None
            first = len(container.paragraphs)
            self.walk(el, look, container)
            if len(container.paragraphs) > first:
                container.paragraphs[first].paragraph_format.space_before = Pt(26)
        else:
            self.par = None
            self.walk(el, small, container)
        if el.tag != "div" or el.cls & {"provisional", "draftline"}:
            self.par = None

    def walk(self, el: _El, look: _Look, container) -> None:
        """A container: its blocks in order; loose text goes into a paragraph of its own."""
        for k in el.kids:
            if isinstance(k, str):
                if k.strip():
                    self.text(k, look, container)
            elif k.tag in ("p", "div", "h1", "h2", "h3", "ol", "ul", "table", "footer"):
                self.block(k, look, container)
                self.par = None                          # text after a block starts a paragraph of its own
            else:
                self.inline(_El("span", kids=[k]), look, container)

    def table(self, el: _El, look: _Look, container) -> None:
        from docx.enum.text import WD_ALIGN_PARAGRAPH
        rows: list[tuple[_El, bool]] = []                 # (tr, is a header row)
        for part in el.kids:
            if not isinstance(part, _El):
                continue
            if part.tag == "tr":
                rows.append((part, False))
            for tr in (k for k in part.kids if isinstance(k, _El) and k.tag == "tr"):
                rows.append((tr, part.tag == "thead"))
        if not rows:
            return
        cells_of = [[c for c in tr.kids if isinstance(c, _El) and c.tag in ("td", "th")] for tr, _ in rows]
        ncols = max(sum(c.colspan for c in cells) for cells in cells_of) or 1
        plain = "head" in el.cls                          # the letter head: two cells, no lines
        t = container.add_table(rows=len(rows), cols=ncols)
        t.autofit = False
        if not plain:
            t.style = self.d.styles["Table Grid"]
        else:
            _no_side_margins(t)                          # the letter head lines up with the text below it
        widths = _widths(cells_of, ncols, self.width_mm)
        for row in t.rows:
            for i, cell in enumerate(row.cells):
                cell.width = self.Mm(widths[i])
        for r, ((_tr, header), cells) in enumerate(zip(rows, cells_of, strict=True)):
            row = t.rows[r]
            if header:
                _repeat_header(row)
            col = 0
            for c in cells:
                if col >= ncols:
                    break
                cell = row.cells[col]
                if c.colspan > 1:
                    cell = cell.merge(row.cells[min(ncols, col + c.colspan) - 1])
                col += c.colspan
                cell_look = look.but(bold=True) if c.tag == "th" else look
                if c.tag == "th" and not plain:
                    _shade(cell, _SHADE)
                self.par = None
                self.inline(c, cell_look, cell)
                for p in cell.paragraphs:
                    p.paragraph_format.space_after = self.Pt(0)
                    if "num" in c.cls:
                        p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
                    elif "right" in c.cls:
                        p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        self.par = None
        container.add_paragraph().paragraph_format.space_after = self.Pt(4)     # air after the table


def _plain(el) -> str:
    if isinstance(el, str):
        return el
    if el.tag == "br":
        return "\n"
    return "".join(_plain(k) for k in el.kids)


def _widths(cells_of: list[list[_El]], ncols: int, total_mm: float) -> list[float]:
    """Each column as wide as its words need, in the page's width: a column never narrower than its longest word
    (up to 18 letters; a hash breaks anywhere), the room left shared by how much text each column holds."""
    least, want = [3.0] * ncols, [3.0] * ncols
    for cells in cells_of:
        col = 0
        for c in cells:
            if c.colspan == 1 and col < ncols:
                lines = [re.sub(r"[ \t\r\f]+", " ", x).strip() for x in _plain(c).split("\n")]
                longest = max((len(w) for x in lines for w in x.split(" ")), default=0)
                least[col] = max(least[col], min(longest, 18) + 3)
                want[col] = max(want[col], min(max((len(x) for x in lines), default=0), 48) + 3)
            col += c.colspan
    per_mm = 1 / 2.1                                     # letters per mm: Times New Roman at 11 pt, bold heads
    room = total_mm * per_mm
    if sum(want) <= room:
        letters = [w * room / sum(want) for w in want]
    else:
        spare = max(room - sum(least), 0)
        extra = [w - m for w, m in zip(want, least, strict=True)]
        letters = [m + (e * spare / sum(extra) if sum(extra) else 0) for m, e in zip(least, extra, strict=True)]
        if sum(letters) > room:
            letters = [x * room / sum(letters) for x in letters]
    return [x / per_mm for x in letters]


def _border(paragraph, side: str, color: str, eighths: int) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    ppr = paragraph._p.get_or_add_pPr()
    bdr = ppr.find(qn("w:pBdr"))
    if bdr is None:
        bdr = OxmlElement("w:pBdr")
        ppr.append(bdr)
    line = OxmlElement(f"w:{side}")
    for k, val in (("w:val", "single"), ("w:sz", str(eighths)), ("w:space", "6"), ("w:color", color)):
        line.set(qn(k), val)
    bdr.append(line)


def _no_side_margins(table) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    mar = OxmlElement("w:tblCellMar")
    for side in ("left", "right"):
        m = OxmlElement(f"w:{side}")
        m.set(qn("w:w"), "0")
        m.set(qn("w:type"), "dxa")
        mar.append(m)
    table._tbl.tblPr.append(mar)


def _shade(cell, fill: str) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    cell._tc.get_or_add_tcPr().append(shd)


def _repeat_header(row) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    flag = OxmlElement("w:tblHeader")
    flag.set(qn("w:val"), "true")
    row._tr.get_or_add_trPr().append(flag)


def _current_word(d) -> None:
    """Open in Word's current mode (15), not Compatibility Mode (python-docx's template says Word 2010)."""
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    settings = d.settings.element
    compat = settings.find(qn("w:compat"))
    if compat is None:
        compat = OxmlElement("w:compat")
        settings.append(compat)
    for s in compat.findall(qn("w:compatSetting")):
        if s.get(qn("w:name")) == "compatibilityMode":
            s.set(qn("w:val"), "15")
            return
    s = OxmlElement("w:compatSetting")
    for k, val in (("w:name", "compatibilityMode"), ("w:uri", "http://schemas.microsoft.com/office/word"),
                   ("w:val", "15")):
        s.set(qn(k), val)
    compat.append(s)


def _styles(d) -> None:
    from docx.oxml.ns import qn
    from docx.shared import Pt, RGBColor

    def font(style, size, bold=None):
        style.font.name = _FONT
        style.font.size = Pt(size)
        style.font.bold = bold
        style.font.italic = False
        style.font.color.rgb = RGBColor.from_string(_INK)
        rpr = style.element.get_or_add_rPr()
        fonts = rpr.find(qn("w:rFonts"))
        if fonts is None:
            fonts = rpr.makeelement(qn("w:rFonts"), {})
            rpr.append(fonts)
        for k in ("w:ascii", "w:hAnsi", "w:eastAsia", "w:cs"):
            fonts.set(qn(k), _FONT)
        for k in ("w:asciiTheme", "w:hAnsiTheme", "w:eastAsiaTheme", "w:cstheme"):
            fonts.attrib.pop(qn(k), None)

    normal = d.styles["Normal"]
    font(normal, 12)
    normal.paragraph_format.space_after = Pt(8)
    normal.paragraph_format.line_spacing = 1.15
    for tag, (name, size) in _HEADINGS.items():
        s = d.styles[name]
        font(s, size, bold=True)
        pf = s.paragraph_format
        pf.space_before = Pt({"h1": 0, "h2": 16, "h3": 10}[tag])
        pf.space_after = Pt({"h1": 12, "h2": 6, "h3": 4}[tag])
        pf.keep_with_next = True
        if tag == "h1":
            from docx.enum.text import WD_ALIGN_PARAGRAPH
            pf.alignment = WD_ALIGN_PARAGRAPH.CENTER


def docx(html: str) -> bytes:
    """A paper (drafts' HTML) as a .docx: A4, 18 mm by 17 mm margins, Times New Roman 12 pt like the paper."""
    from docx import Document
    from docx.shared import Mm

    tree = _Tree()
    tree.feed(html)
    tree.close()
    d = Document()
    sec = d.sections[0]
    sec.page_width, sec.page_height = Mm(210), Mm(297)
    sec.top_margin = sec.bottom_margin = Mm(18)
    sec.left_margin = sec.right_margin = Mm(17)
    _styles(d)
    props = d.core_properties
    props.title = re.sub(r"\s+", " ", tree.title).strip()
    props.author = "Sakshya-Trail"
    props.last_modified_by = ""
    props.comments = "Draft for the investigating officer to check and sign. Not sent."
    _current_word(d)
    body = _find(tree.root, "body") or tree.root
    _Writer(d).walk(body, _Look(), d)
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()
