"""Any file type, read as its category (uv, 23 Dec): the same statement, complaint, trail report and screenshot in
every format a victim or a bank may send gives the same rows. Every format is made at test time from the synthetic
case files (1_simple; 6_deep_layers in data/incoming), except old Excel (.xls), kept in tests/fixtures/any_format/
(data/build_any_format_fixtures.py: this project installs no XLS writer).

Pictures are read twice. A fake OCR engine that reads exactly what is printed checks the plumbing (picture -> printed
lines -> the same column rules as a PDF); the real engine, when it is installed, shows what a photo really gives:
each value the same as the original's, or unread, never another value.

Run: pytest -q tests/test_any_format.py
"""

import csv
import hashlib
import io
import json
import zipfile
from datetime import date, datetime
from pathlib import Path
from xml.sax.saxutils import escape

import pytest
from openpyxl import Workbook

from data import pdfmake as pm
from sakshya_trail import anyfile, claims, formats, pdfread, pipeline, read, sort, tables
from sakshya_trail.contracts import CheckCode, EvidenceKind, KindBy, ObservationKind

DATA = Path(__file__).resolve().parents[1] / "data"
CASE1, CASE6 = DATA / "cases" / "1_simple", DATA / "incoming" / "6_deep_layers"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "any_format"
STATEMENTS = {"M2_canara": CASE1 / "statements" / "M2_canara.csv",
              "M4_federal": CASE6 / "statements" / "M4_federal.csv"}
COMPLAINTS = {"V1_case1": CASE1 / "complaints" / "31511260000501.pdf",
              "V1_case6": CASE6 / "complaints" / "31511260000505.pdf"}
REPORTS = {"case1_501": CASE1 / "trail_report" / "31511260000501.xlsx",
           "case6_505": CASE6 / "trail_report" / "31511260000505.xlsx"}
SCREEN = DATA / "ocr" / "synth" / "tampered" / "dev" / "app_status__clean.png"     # its real OCR words are kept
SCREEN_WORDS = json.loads((Path(__file__).resolve().parent / "fixtures" / "edit_signs_ocr.json")
                          .read_text(encoding="utf-8"))["readings"]["app_status__clean.png"]["words"]
DPI = 200


@pytest.fixture(autouse=True)
def fresh_memo():
    pdfread._memo.clear()
    yield
    pdfread._memo.clear()


class FakeOcr:
    """An OCR engine in this process that reads the given words from any picture (boxes in its pixels)."""
    disabled = None

    def __init__(self, words):
        self.words, self.calls = words, 0

    def stop(self):
        pass

    def read(self, path, engines=("paddleocr",), sha256=None):
        self.calls += 1
        return {"engine": "paddleocr", "engine_model": "fake reader 0.0", "seconds": 0.01, "notes": [],
                "check": None, "result": {"text": "\n".join(w["text"] for w in self.words), "words": self.words}}


@pytest.fixture
def fake_ocr(tmp_path, monkeypatch):
    monkeypatch.setattr(claims, "CACHE_DIR", tmp_path / "ocr_cache")
    monkeypatch.setattr(claims, "tesseract_ready", lambda: "Tesseract is not installed")
    monkeypatch.setattr(claims, "engine_label", lambda engine: f"{engine} test-version")

    def install(words):
        engine = FakeOcr(words)
        claims.set_worker(engine)
        monkeypatch.setattr(claims, "paddle_ready", lambda: None)
        return engine

    yield install
    claims.set_worker(None)


def real_ocr_or_skip():
    if claims.paddle_ready() and claims.tesseract_ready():
        pytest.skip("no OCR engine on this computer")


# ---------------------------------------------------------------- a case of one file

def run_one(tmp_path, rel: str, data: bytes, name: str = "run"):
    """A case folder holding one file at rel (its sub-folder sorts it), read by the pipeline."""
    folder = tmp_path / name / "case"
    meta = json.loads((CASE1 / "case_meta.json").read_text(encoding="utf-8"))
    meta.update(case_id=f"AF_{name}"[:40])
    (folder / rel).parent.mkdir(parents=True, exist_ok=True)
    (folder / "case_meta.json").write_text(json.dumps(meta), encoding="utf-8")
    (folder / rel).write_bytes(data)
    store, _ = pipeline.run_folder(folder, tmp_path / name / "runs")
    return store


def of_file(store, kind):
    return [o for o in store.all("observations") if o.kind == kind]


def checks_of(store, code):
    return [k for k in store.all("checks") if k.code == code]


# ---------------------------------------------------------------- statements in every format

def statement_parts(path: Path):
    rows = list(csv.reader(path.read_text(encoding="utf-8").splitlines()))
    head = next(i for i, r in enumerate(rows) if r[:1] == ["Txn Date"])
    return ([r[0] for r in rows[:head] if len(r) == 1 and r[0]], [tuple(r) for r in rows[:head] if len(r) == 2],
            rows[head], [r for r in rows[head + 1:] if len(r) == len(rows[head])],
            [tuple(r) for r in rows[head + 1:] if len(r) == 2])


def typed(header, cells):
    """A row's cells typed as a bank's Excel export has them."""
    out = []
    for name, v in zip(header, cells, strict=True):
        if v == "":
            out.append(None)
        elif name == "Txn Date":
            out.append(datetime.strptime(v, "%d-%m-%Y %H:%M:%S"))
        elif name == "Value Date":
            out.append(datetime.strptime(v, "%d-%m-%Y").date())
        elif name in ("Debit", "Credit", "Balance"):
            out.append(float(v))
        else:
            out.append(v)
    return out


def xlsx_bytes(title, details, header, body, after) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Statement"
    for t in title:
        ws.append([t])
    for d in details:
        ws.append(list(d))
    ws.append([])
    ws.append(header)
    for cells in body:
        ws.append(typed(header, cells))
        for c in ws[ws.max_row]:
            if isinstance(c.value, datetime):
                c.number_format = "dd-mm-yyyy hh:mm:ss"
            elif isinstance(c.value, date):
                c.number_format = "dd-mm-yyyy"
    for d in after:
        ws.append(list(d))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


ODF_NS = ('xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
          'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0" '
          'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" office:version="1.2"')


def _odf(kind: str, body: str) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(zipfile.ZipInfo("mimetype"), f"application/vnd.oasis.opendocument.{kind}")
        z.writestr("META-INF/manifest.xml", '<?xml version="1.0" encoding="UTF-8"?><manifest:manifest '
                   'xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0"/>')
        z.writestr("content.xml", f'<?xml version="1.0" encoding="UTF-8"?><office:document-content {ODF_NS}>'
                                  f"<office:body>{body}</office:body></office:document-content>",
                   compress_type=zipfile.ZIP_DEFLATED)
    return buf.getvalue()


def _ods_cell(v) -> str:
    if v is None:
        return "<table:table-cell/>"
    if isinstance(v, datetime):
        return (f'<table:table-cell office:value-type="date" office:date-value="{v:%Y-%m-%dT%H:%M:%S}">'
                f"<text:p>{v:%d-%m-%Y %H:%M:%S}</text:p></table:table-cell>")
    if isinstance(v, date):
        return (f'<table:table-cell office:value-type="date" office:date-value="{v:%Y-%m-%d}">'
                f"<text:p>{v:%d-%m-%Y}</text:p></table:table-cell>")
    if isinstance(v, float):
        return (f'<table:table-cell office:value-type="float" office:value="{v}"><text:p>{v:.2f}</text:p>'
                "</table:table-cell>")
    return f'<table:table-cell office:value-type="string"><text:p>{escape(str(v))}</text:p></table:table-cell>'


def ods_bytes(title, details, header, body, after) -> bytes:
    rows = [[t] for t in title] + [list(d) for d in details] + [[]] + [header] + \
        [typed(header, c) for c in body] + [list(d) for d in after]
    xml = "".join(f"<table:table-row>{''.join(_ods_cell(v) for v in r)}</table:table-row>" for r in rows)
    # a sheet's empty rows to the bottom, as office programs save them: never expanded
    xml += ('<table:table-row table:number-rows-repeated="1048000"><table:table-cell '
            'table:number-columns-repeated="1024"/></table:table-row>')
    return _odf("spreadsheet", f'<office:spreadsheet><table:table table:name="Statement">{xml}</table:table>'
                               "</office:spreadsheet>")


def odt_bytes(before, header, body, after) -> bytes:
    def row(cells):
        return "<table:table-row>" + "".join(
            f'<table:table-cell office:value-type="string"><text:p>{escape(v)}</text:p></table:table-cell>'
            for v in cells) + "</table:table-row>"
    paras = "".join(f"<text:p>{escape(p)}</text:p>" for p in before)
    table = f'<table:table table:name="T1">{"".join(row(c) for c in [header, *body])}</table:table>'
    return _odf("text", f"<office:text>{paras}{table}{''.join(f'<text:p>{escape(p)}</text:p>' for p in after)}"
                        "</office:text>")


def html_bytes(before, header, body, after) -> bytes:
    head = "".join(f"<th>{escape(h)}</th>" for h in header)
    rows = "".join("<tr>" + "".join(f"<td>{escape(v)}</td>" for v in c) + "</tr>" for c in body)
    return ("<!DOCTYPE html>\n<html><head><title>Statement</title></head><body>\n"
            + "".join(f"<p>{escape(p)}</p>\n" for p in before)
            + f"<table border='1'>\n<tr>{head}</tr>\n{rows}</table>\n"
            + "".join(f"<p>{escape(p)}</p>\n" for p in after) + "</body></html>").encode("utf-8")


def docx_bytes(before, tables_, after=()) -> bytes:
    import docx

    d = docx.Document()
    for item in before:
        if isinstance(item, str):
            d.add_paragraph(item)
        else:
            _docx_table(d, item)
    for rows in tables_:
        _docx_table(d, rows)
    for p in after:
        d.add_paragraph(p)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _docx_table(d, rows):
    t = d.add_table(rows=len(rows), cols=max(len(r) for r in rows))
    for i, cells in enumerate(rows):
        for j, v in enumerate(cells):
            t.cell(i, j).text = "" if v is None else str(v)


def rtf_bytes(before, header, body, after) -> bytes:
    def esc(t):
        return t.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")
    cellx = "".join(f"\\cellx{1400 * (j + 1)}" for j in range(len(header)))
    out = ["{\\rtf1\\ansi\\deff0{\\fonttbl{\\f0 Arial;}}\\f0\\fs16 "]
    out += [esc(p) + "\\par\n" for p in before]
    out += ["\\trowd" + cellx + " " + "".join(f"\\intbl {esc(v)}\\cell " for v in cells) + "\\row\n"
            for cells in [header, *body]]
    out += [esc(p) + "\\par\n" for p in after] + ["}"]
    return "".join(out).encode("latin-1")


def fixed_width(before, header, body, after) -> bytes:
    """A text export: columns padded with spaces to the widest value, two spaces apart."""
    widths = [max(len(r[j]) for r in [header, *body]) for j in range(len(header))]
    line = lambda cells: "  ".join(v.ljust(w) for v, w in zip(cells, widths, strict=True)).rstrip()  # noqa: E731
    return "\r\n".join([*before, "", line(header), *map(line, body), "", *after]).encode("utf-8")


def columns_for(header, body, size, x0=24.0, right=()):
    """(name, x, align) for pdfmake: every column as wide as its widest value, header or not, 14 points apart."""
    cols, x = [], x0
    for j, name in enumerate(header):
        w = max(pm.width(str(v[j]), size) for v in [header, *body])
        cols.append((name, x + w, "r") if name in right else (name, x, "l"))
        x += w + 14
    return cols


def statement_pdf(title, details, header, body, after) -> bytes:
    size = 7
    cols = columns_for(header, body, size, right=("Debit", "Credit", "Balance"))
    return pm.text_pdf(pm.statement_pages(title, [f"{k} : {v}" for k, v in details], cols, body,
                                          after=[f"{k} : {v}" for k, v in after], size=size, rows_per_page=40))


def drawn(pdf: bytes, dpi: int = DPI):
    """The first page of a PDF as a scanner or a phone photo of the print would give it (RGB)."""
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(pdf)
    try:
        return doc[0].render(scale=dpi / 72).to_pil().convert("RGB")
    finally:
        doc.close()


def picture_bytes(image, fmt: str, **kw) -> bytes:
    anyfile.heif_ready()
    buf = io.BytesIO()
    image.save(buf, format=fmt, **kw)
    return buf.getvalue()


def printed_words(pdf: bytes, dpi: int = DPI) -> list[dict]:
    """What a perfect OCR engine reads from the drawn page: the PDF's own words, in the picture's pixels."""
    import pdfplumber

    k = dpi / 72
    with pdfplumber.open(io.BytesIO(pdf)) as p:
        return [{"text": w["text"], "bbox": [round(w["x0"] * k), round(w["top"] * k), round(w["x1"] * k),
                                             round(w["bottom"] * k)], "conf": 0.97}
                for w in p.pages[0].extract_words(x_tolerance=3, y_tolerance=3)]


def statement_files(name: str) -> dict[str, bytes]:
    """The statement as each format a bank or a victim may send it."""
    src = STATEMENTS[name]
    title, details, header, body, after = statement_parts(src)
    before = [*title, *(f"{k} : {v}" for k, v in details)]
    after_lines = [f"{k} : {v}" for k, v in after]
    rows = [[t] for t in title] + [list(d) for d in details] + [[]] + [header, *body] + [list(d) for d in after]
    pdf = statement_pdf(title, details, header, body, after)
    return {
        ".csv": src.read_bytes(),
        ".tsv": "\n".join("\t".join(r) for r in rows).encode("utf-8"),
        ".xlsx": xlsx_bytes(title, details, header, body, after),
        ".xls": (FIXTURES / f"{name}.xls").read_bytes(),
        ".ods": ods_bytes(title, details, header, body, after),
        ".html": html_bytes(before, header, body, after_lines),
        ".docx": docx_bytes(before, [[header, *body]], after_lines),
        ".odt": odt_bytes(before, header, body, after_lines),
        ".rtf": rtf_bytes(before, header, body, after_lines),
        ".txt": fixed_width(before, header, body, after_lines),
        "|.txt": "\n".join([*before, " | ".join(header), *(" | ".join(c) for c in body), *after_lines])
        .encode("utf-8"),
        ".pdf": pdf,
    }


FIELDS = ("direction", "amount_paise", "ts", "utr", "balance_after_paise")


def statement_rows(store):
    rows = sorted(of_file(store, ObservationKind.statement), key=lambda o: o.row_index)
    return [tuple(getattr(o, f) for f in FIELDS) for o in rows]


def statement_of(store):
    (s,) = store.all("statements")
    return s.owner_acct, s.opening_balance_paise, s.closing_balance_paise, s.row_count


@pytest.mark.parametrize("name", sorted(STATEMENTS))
def test_a_statement_in_every_format_gives_the_same_rows(tmp_path, name):
    """CSV, TSV, XLSX, XLS, ODS, a web page, Word (DOCX, ODT), RTF, a fixed-width and a bar-separated text file and a
    text PDF: the same rows (direction, amount, date and time, UTR, balance), the same account and balances, the
    balance chain unbroken, each row's source in the file it came from."""
    files = statement_files(name)
    base = run_one(tmp_path, f"statements/{name}.csv", files[".csv"], "csv")
    with base:
        want, want_stmt = statement_rows(base), statement_of(base)
    assert len(want) == 4 and want_stmt[0].startswith("9992")
    for n, (label, data) in enumerate(files.items()):
        suffix = label.lstrip("|")
        store = run_one(tmp_path, f"statements/{name}{suffix}", data, f"{n}{suffix}")
        with store:
            (ev,) = store.all("evidence")
            assert (ev.kind, ev.kind_by) == (EvidenceKind.statement, KindBy.structure), label
            assert statement_rows(store) == want, label
            assert statement_of(store) == want_stmt, label
            assert not checks_of(store, CheckCode.BALANCE_BREAK), label
            assert not [k for k in store.all("checks") if k.code in (CheckCode.UNKNOWN_LAYOUT, CheckCode.MODULE_ERROR,
                                                                    CheckCode.FILE_UNREADABLE)], label
            for o in of_file(store, ObservationKind.statement):
                assert o.source.sha256 == ev.sha256 and o.source.file == ev.file, label
                assert o.source.row or o.source.page, label


@pytest.mark.parametrize("fmt", ["PNG", "HEIF"])
def test_a_photo_of_a_statement_is_read_by_ocr_with_the_same_column_rules(tmp_path, fake_ocr, fmt):
    """A picture of the statement (PNG, and an iPhone HEIC photo) in statements/: read as printed lines by OCR (here
    an engine that reads exactly what is printed), the same rows as the CSV, each row's source the picture with
    its box in the picture's pixels and OCR's confidence kept."""
    name = "M2_canara"
    files = statement_files(name)
    fake_ocr(printed_words(files[".pdf"]))
    base = run_one(tmp_path, f"statements/{name}.csv", files[".csv"], "csv")
    with base:
        want, want_stmt = statement_rows(base), statement_of(base)
    suffix = ".png" if fmt == "PNG" else ".heic"
    image = drawn(files[".pdf"])
    store = run_one(tmp_path, f"statements/{name}{suffix}", picture_bytes(image, fmt), fmt.lower())
    with store:
        (ev,) = store.all("evidence")
        assert ev.kind == EvidenceKind.statement
        assert statement_rows(store) == want and statement_of(store) == want_stmt
        (s,) = store.all("statements")
        assert s.layout == "known:picture_ocr_columns"
        for o in of_file(store, ObservationKind.statement):
            assert o.source.page == 1 and o.source.bbox and o.source.bbox[2] <= image.width
            assert o.fields_conf and min(o.fields_conf.values()) == pytest.approx(0.97)
            assert o.provenance.method.value == "ocr_rules"


def same_or_unread(got: list[tuple], want: list[tuple]) -> int:
    """Every row read matches a row of the original in every value it has (a value is the same or None, never
    another value); each original row used once. Returns how many values were read."""
    free = list(want)
    read_values = 0
    for row in got:
        match = next((w for w in free if all(g is None or g == v for g, v in zip(row, w, strict=True))), None)
        assert match is not None, f"{row} is not the same as any row of the original {want}"
        free.remove(match)
        read_values += sum(g is not None for g in row)
    return read_values


@pytest.mark.parametrize("fmt", ["PNG", "HEIF", "JPEG"])
def test_a_photo_of_a_statement_read_by_the_real_engine_never_gives_another_value(tmp_path, fmt):
    real_ocr_or_skip()
    name = "M2_canara"
    files = statement_files(name)
    base = run_one(tmp_path, f"statements/{name}.csv", files[".csv"], "csv")
    with base:
        want = statement_rows(base)
    suffix = {"PNG": ".png", "HEIF": ".heic", "JPEG": ".jpg"}[fmt]
    store = run_one(tmp_path, f"statements/{name}{suffix}", picture_bytes(drawn(files[".pdf"]), fmt), fmt.lower())
    with store:
        got = statement_rows(store)
        same_or_unread(got, want)
        for s in store.all("statements"):
            assert s.owner_acct == "999200000602"


# ---------------------------------------------------------------- complaints in every format

def complaint_parts(pdf: bytes):
    """The complaint's printed lines: above its table, the table's header and rows, below it."""
    doc = pdfread.load(pdf)
    rows, _, header = pdfread.table(doc, read.victim_header, date_role="ts", value_roles=("amount",),
                                    parse_date=read.parse_ts, names=read.HEADER_NAMES)
    head_no, roles, _ = header
    head = [c for g, c in rows if g == head_no][0]
    body = [c for g, c in rows if g > head_no and read.paise(c[roles["amount"]]) is not None]
    above = [" ".join(x for x in c if x) for g, c in rows if g < head_no]
    below = [" ".join(x for x in c if x) for g, c in rows if g > head_no and c not in body]
    return [a for a in above if a], head, [[x or "" for x in c] for c in body], [b for b in below if b]


def complaint_files(pdf: bytes, fake: bool) -> dict[str, bytes]:
    above, head, body, below = complaint_parts(pdf)
    image = drawn(pdf)
    return {".pdf": pdf, ".png": picture_bytes(image, "PNG"), ".jpg": picture_bytes(image, "JPEG", quality=92),
            ".docx": docx_bytes(above, [[head, *body]], below), ".txt": fixed_width(above, head, body, below),
            ".html": html_bytes(above, head, body, below)} if fake else \
        {".png": picture_bytes(image, "PNG"), ".jpg": picture_bytes(image, "JPEG", quality=92)}


CLAIM = ("utr", "amount_paise", "ts", "claim_payer_acct", "claim_payer_upi")


def complaint_claims(store):
    return sorted(tuple(getattr(o, f) for f in CLAIM) + (o.raw.get("ack"),)
                  for o in of_file(store, ObservationKind.claim))


@pytest.mark.parametrize("name", sorted(COMPLAINTS))
def test_a_complaint_in_every_format_gives_the_same_claims(tmp_path, fake_ocr, name):
    """An NCRP complaint as PDF, a photo (PNG, JPEG), Word, a web page and a fixed-width text file in complaints/:
    the same acknowledgement number and the same claim (UTR, amount, date and time, the complainant's account)."""
    pdf = COMPLAINTS[name].read_bytes()
    fake_ocr(printed_words(pdf))
    files = complaint_files(pdf, fake=True)
    base = run_one(tmp_path, f"complaints/{name}.pdf", pdf, "pdf")
    with base:
        want = complaint_claims(base)
    assert want and all(c[-1] and len(c[-1]) == 14 and c[0] and c[1] for c in want)
    for suffix, data in files.items():
        store = run_one(tmp_path, f"complaints/{name}{suffix}", data, suffix.strip("."))
        with store:
            (ev,) = store.all("evidence")
            assert ev.kind == EvidenceKind.ncrp_complaint, suffix
            assert complaint_claims(store) == want, suffix
            assert not checks_of(store, CheckCode.UNKNOWN_LAYOUT), suffix
            for o in of_file(store, ObservationKind.claim):
                assert o.source.sha256 == ev.sha256 and (o.source.row or o.source.page), suffix


@pytest.mark.parametrize("suffix", [".png", ".jpg"])
def test_a_photo_of_a_complaint_read_by_the_real_engine_never_gives_another_value(tmp_path, suffix):
    real_ocr_or_skip()
    pdf = COMPLAINTS["V1_case1"].read_bytes()
    base = run_one(tmp_path, "complaints/c.pdf", pdf, "pdf")
    with base:
        want = complaint_claims(base)
    store = run_one(tmp_path, f"complaints/c{suffix}", complaint_files(pdf, fake=False)[suffix], suffix.strip("."))
    with store:
        same_or_unread(complaint_claims(store), want)


# ---------------------------------------------------------------- trail reports in every format

REPORT = ("report_row_kind", "report_layer", "claim_payer_acct", "counterparty_acct", "utr", "amount_paise", "ts",
          "exit_type", "report_disputed_paise")


def report_rows(store):
    return sorted((tuple(str(getattr(o, f)) for f in REPORT) + (o.raw.get("acknowledgement_no"),))
                  for o in of_file(store, ObservationKind.trail_report))


def _shown(v) -> str:
    if v is None:
        return ""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return f"{v:,.2f}" if v >= 100 else str(int(v))
    return str(v)


def report_tables(xlsx: bytes):
    """Each sheet of the trail report: the lines above its table, its header and its rows (as printed text)."""
    out = []
    for _, rows in tables.load_bytes(xlsx, ".xlsx"):
        h = read.action_header(rows) or read.victim_header(rows)
        width = max(h[1].values()) + 1
        above = [" : ".join(_shown(c) for c in cells if c is not None) for n, cells in rows if n < h[0]]
        head = [_shown(c) for c in rows[h[0] - 1][1][:width]]
        body = [[_shown(c) for c in cells[:width]] for n, cells in rows if n > h[0] and any(cells)]
        out.append(([a for a in above if a], head, body))
    return out


def report_pdf(parts) -> bytes:
    size, items, y = 6, [], 36.0
    for above, head, body in parts:
        for a in above:
            items.append((24.0, y, size + 1, a))
            y += 11
        x, cols = 24.0, []
        for j, name in enumerate(head):
            hw = pm.width(name, size)
            vw = max([pm.width(r[j], size) for r in body if j < len(r) and not r[0].startswith("Layer")] + [0])
            cols.append(x)
            x += max(hw, 2 * vw - hw) + 10                     # each value under its own header
        for j, name in enumerate(head):
            items.append((cols[j], y, size, name))
        y += 10
        for r in body:
            if r[0].startswith("Layer"):
                items.append((24.0, y, size, r[0]))
            else:
                items += [(cols[j], y, size, v) for j, v in enumerate(r) if v]
            y += 10
        y += 14
    return pm.text_pdf([items], size=(842.0, 595.0))


def report_csv(parts_rows) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    for _, rows in parts_rows:
        for _, cells in rows:
            w.writerow([_shown(c) if not isinstance(c, str) else c for c in cells])
        w.writerow([])
    return buf.getvalue().encode("utf-8")


@pytest.mark.parametrize("name", sorted(REPORTS))
def test_a_trail_report_as_xlsx_csv_pdf_or_word_gives_the_same_rows(tmp_path, name):
    """The trail report's two tables (the complainant's payments and the banks' actions, layer by layer) as XLSX,
    as one CSV holding both tables, as a printed PDF and as a Word file with two tables: the same rows, layers,
    accounts, amounts, times and disputed amounts, and the same acknowledgement number."""
    xlsx = REPORTS[name].read_bytes()
    parts = report_tables(xlsx)
    files = {".xlsx": xlsx, ".csv": report_csv(tables.load_bytes(xlsx, ".xlsx")), ".pdf": report_pdf(parts),
             ".docx": _report_docx(parts)}
    base = run_one(tmp_path, f"trail_report/{REPORTS[name].stem}.xlsx", xlsx, "xlsx")
    with base:
        want = report_rows(base)
    assert len(want) >= 3 and {r[0] for r in want} >= {"None", "money_transfer_to"}
    for suffix, data in files.items():
        store = run_one(tmp_path, f"trail_report/{REPORTS[name].stem}{suffix}", data, suffix.strip("."))
        with store:
            (ev,) = store.all("evidence")
            assert ev.kind == EvidenceKind.trail_report, suffix
            assert report_rows(store) == want, suffix
            assert not checks_of(store, CheckCode.UNKNOWN_LAYOUT), suffix


def _report_docx(parts) -> bytes:
    import docx

    d = docx.Document()
    for above, head, body in parts:
        for a in above:
            d.add_paragraph(a)
        _docx_table(d, [head, *body])
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


# ---------------------------------------------------------------- screenshots

SCREEN_CLAIM = ("utr", "amount_paise", "ts", "claim_payer_acct", "claim_payer_upi", "counterparty_acct",
                "counterparty_upi", "status")


def screen_claims(store):
    return sorted(tuple(str(getattr(o, f)) for f in SCREEN_CLAIM) for o in of_file(store, ObservationKind.claim))


def screen_files(png: bytes) -> dict[str, bytes]:
    from PIL import Image

    image = Image.open(io.BytesIO(png)).convert("RGB")
    return {".png": png, ".jpg": picture_bytes(image, "JPEG", quality=95),
            ".heic": picture_bytes(image, "HEIF", quality=95),
            ".pdf": picture_bytes(image, "PDF", resolution=float(DPI))}


def test_a_screenshot_as_png_jpeg_heic_or_a_one_page_pdf_gives_the_same_claim(tmp_path, fake_ocr):
    """A payment screenshot as PNG, JPEG, an iPhone HEIC photo and a one-page PDF: the same claim. The HEIC photo is
    read as an upright PNG; the PDF page is drawn as a picture, its claim's sources name page 1 with boxes in PDF
    points; the picture's own sha256 stays the source's."""
    engine = fake_ocr(SCREEN_WORDS)
    files = screen_files(SCREEN.read_bytes())
    got = {}
    for suffix, data in files.items():
        store = run_one(tmp_path, f"screenshots/pay{suffix}", data, suffix.strip("."))
        with store:
            (ev,) = store.all("evidence")
            assert ev.kind == EvidenceKind.screenshot, suffix
            got[suffix] = screen_claims(store)
            claims_now = of_file(store, ObservationKind.claim)
            assert claims_now and all(o.source.sha256 == ev.sha256 for o in claims_now), suffix
            (screen,) = store.all("screen_readings")
            assert screen.sha256 == ev.sha256 and screen.engine == "paddleocr", suffix
            if suffix == ".pdf":
                o = claims_now[0]
                assert o.source.page == 1 and screen.extras["page"] == "1"
                pixel = next(w["bbox"] for w in SCREEN_WORDS if o.utr and o.utr in w["text"].replace(" ", ""))
                box = o.field_sources["utr"].bbox
                assert box[0] == pytest.approx(pixel[0] * 72 / DPI, abs=1) and o.field_sources["utr"].page == 1
    assert engine.calls >= 4
    assert got[".png"] and got[".jpg"] == got[".png"] == got[".heic"] == got[".pdf"]
    assert all(c[0] != "None" and c[1] != "None" for c in got[".png"])       # a UTR and an amount were read


@pytest.mark.parametrize("suffix", [".jpg", ".heic", ".pdf"])
def test_a_screenshot_read_by_the_real_engine_gives_the_same_claim_or_unread(tmp_path, suffix):
    real_ocr_or_skip()
    png = (CASE1 / "screenshots" / "V1_receipt.png").read_bytes()
    base = run_one(tmp_path, "screenshots/V1.png", png, "png")
    with base:
        want = [tuple(None if v == "None" else v for v in c) for c in screen_claims(base)]
    assert want and want[0][0] == "634310120501"
    store = run_one(tmp_path, f"screenshots/V1{suffix}", screen_files(png)[suffix], suffix.strip("."))
    with store:
        got = [tuple(None if v == "None" else v for v in c) for c in screen_claims(store)]
        same_or_unread(got, want)


def test_a_file_of_another_type_kept_as_a_screenshot_says_why_it_is_not_read(tmp_path):
    store = run_one(tmp_path, "screenshots/rows.csv", STATEMENTS["M2_canara"].read_bytes(), "csv")
    with store:
        (ev,) = store.all("evidence")
        assert ev.kind == EvidenceKind.screenshot
        (k,) = checks_of(store, CheckCode.UNKNOWN_LAYOUT)
        assert "picture or the pages of a PDF" in k.message and "a table" in k.message
        assert not store.all("observations")


# ---------------------------------------------------------------- sorting: the sub-folder decides

def test_the_sub_folder_decides_the_kind_whatever_the_type(tmp_path):
    """A picture in statements/ is a statement, in complaints/ a complaint; the same picture elsewhere is a
    screenshot (by its content); empty, damaged and locked files keep what their content says."""
    png = picture_bytes(drawn(statement_files("M2_canara")[".pdf"]), "PNG")
    p = tmp_path / "x.png"
    p.write_bytes(png)
    assert sort.kind_of(p, "statements/x.png")[:2] == (EvidenceKind.statement, sort.FOLDER_CONF)
    assert sort.kind_of(p, "statements/bank/x.png")[2] == "from its folder (statements/)"
    assert sort.kind_of(p, "complaints/x.png")[0] == EvidenceKind.ncrp_complaint
    assert sort.kind_of(p, "trail_report/x.png")[0] == EvidenceKind.trail_report
    assert sort.kind_of(p, "scans/x.png")[0] == EvidenceKind.screenshot
    assert sort.kind_of(p)[0] == EvidenceKind.screenshot
    empty = tmp_path / "e.csv"
    empty.write_bytes(b"")
    assert sort.kind_of(empty, "statements/e.csv")[2] == sort.EMPTY
    bad = tmp_path / "b.xlsx"
    bad.write_bytes(b"not a workbook")
    with pytest.raises(Exception):  # noqa: B017 - any opener error: classify calls it damaged (FILE_KIND_UNSURE)
        sort.kind_of(bad, "statements/b.xlsx")


@pytest.mark.parametrize("suffix", [".docx", ".html", ".txt", ".ods", ".xls"])
def test_outside_the_folders_a_statement_is_told_by_its_columns_in_every_format(tmp_path, suffix):
    files = statement_files("M2_canara")
    p = tmp_path / f"M2{suffix}"
    p.write_bytes(files[suffix])
    assert sort.kind_of(p)[0] == EvidenceKind.statement


def test_outside_the_folders_a_complaint_and_a_trail_report_are_told_in_word_and_text(tmp_path):
    pdf = COMPLAINTS["V1_case1"].read_bytes()
    above, head, body, below = complaint_parts(pdf)
    p = tmp_path / "c.docx"
    p.write_bytes(docx_bytes(above, [[head, *body]], below))
    assert sort.kind_of(p)[0] == EvidenceKind.ncrp_complaint
    p = tmp_path / "c.txt"
    p.write_bytes(fixed_width(above, head, body, below))
    assert sort.kind_of(p)[0] == EvidenceKind.ncrp_complaint
    p = tmp_path / "r.docx"
    p.write_bytes(_report_docx(report_tables(REPORTS["case1_501"].read_bytes())))
    assert sort.kind_of(p)[0] == EvidenceKind.trail_report


# ---------------------------------------------------------------- the pieces

def test_what_the_bytes_are_wins_over_the_name():
    html = statement_files("M2_canara")[".html"]
    assert anyfile.real_suffix(html, ".xls") == ".html"                 # a bank's "Excel" download
    assert anyfile.real_suffix(statement_files("M2_canara")[".xlsx"], ".xls") == ".xlsx"
    assert anyfile.real_suffix(statement_files("M2_canara")[".docx"], ".zip") == ".docx"
    assert anyfile.real_suffix(b"%PDF-1.4 ...", ".txt") == ".pdf"
    assert anyfile.real_suffix(SCREEN.read_bytes(), ".jpeg") == ".jpeg"   # a picture under a picture's name stays
    assert read.is_statement(anyfile.sheets(html, ".xls"))


def test_a_semicolon_csv_and_a_tab_text_named_xls_are_split_right():
    text = STATEMENTS["M2_canara"].read_text(encoding="utf-8")
    semi = text.replace(",", ";").encode("utf-8")
    assert read.is_statement(tables.load_bytes(semi, ".csv"))
    tab = text.replace(",", "\t").encode("utf-8")
    assert read.is_statement(tables.load_bytes(tab, ".xls"))
    assert tables.load_bytes(STATEMENTS["M2_canara"].read_bytes(), ".csv") == \
        tables.load_bytes(STATEMENTS["M2_canara"].read_bytes().replace(b";", b","), ".csv")


def test_an_ods_sheet_keeps_types_and_never_expands_its_empty_rows():
    (name, rows), = tables.load_bytes(statement_files("M2_canara")[".ods"], ".ods")
    assert name == "Statement" and len(rows) == 13
    head = next(n for n, c in rows if c[:1] == ["Txn Date"])
    first = dict(rows)[head + 1]
    assert first[0] == datetime(2026, 12, 8, 18, 22) and first[1] == date(2026, 12, 8) and first[5] == 1500


def test_an_xls_keeps_dates_with_and_without_their_time_and_whole_numbers():
    (_, rows), = tables.load_bytes((FIXTURES / "M2_canara.xls").read_bytes(), ".xls")
    first = dict(rows)[9]
    assert first[0] == datetime(2026, 12, 8, 18, 22) and first[1] == date(2026, 12, 8)
    assert first[3] == 634218000888 and first[5] == 1500 and dict(rows)[3][1] == "999200000602"


def test_a_fixed_width_text_is_laid_out_as_printed_lines():
    doc = anyfile.doc(statement_files("M2_canara")[".txt"], ".txt")
    assert doc.origin == "text" and doc.pages[0].how == "text"
    rows, places, header = pdfread.table(doc, read.statement_header, date_role="date", value_roles=read.MONEY_ROLES,
                                         parse_date=read.parse_ts, names=read.HEADER_NAMES)
    assert header is not None and places[header[0]].page == 1


def test_a_picture_that_cannot_be_opened_is_a_page_not_read_with_the_reason():
    doc = anyfile.doc(b"\x89PNG\r\n\x1a\n not really a picture", ".png")
    assert doc.origin == "picture" and not any(p.words for p in doc.pages)
    assert "cannot be opened" in doc.pages[0].note


def test_a_type_no_case_reads_is_refused_with_its_reason():
    with pytest.raises(anyfile.Unreadable, match="video"):
        anyfile.doc(b"\x00\x00\x00 ftypisom", ".mp4")
    assert formats.refusal("clip.mp4")


def test_every_readable_type_has_a_reader():
    """formats.READABLE is the list every stage uses: each type gives rows or printed lines here."""
    samples = statement_files("M2_canara")
    image = drawn(samples[".pdf"])
    made = {**{k.lstrip("|"): v for k, v in samples.items()}, ".htm": samples[".html"],
            ".xlsm": samples[".xlsx"], ".jpeg": picture_bytes(image, "JPEG"), ".jpg": picture_bytes(image, "JPEG"),
            ".png": picture_bytes(image, "PNG"), ".webp": picture_bytes(image, "WEBP"),
            ".bmp": picture_bytes(image, "BMP"), ".gif": picture_bytes(image.convert("P"), "GIF"),
            ".tif": picture_bytes(image, "TIFF"), ".tiff": picture_bytes(image, "TIFF"),
            ".heic": picture_bytes(image, "HEIF"), ".heif": picture_bytes(image, "HEIF")}
    assert set(made) == set(formats.READABLE)
    for suffix, data in made.items():
        rows = anyfile.sheets(data, suffix)
        if formats.family(f"x{suffix}") in ("sheet", "text"):
            assert rows and read.is_statement(rows), suffix
        else:
            assert rows is None, suffix
            doc = anyfile.doc(data, suffix, ocr=False)
            assert doc.pages and doc.origin in ("pdf", "picture"), suffix
    assert hashlib.sha256(made[".png"]).hexdigest()


# ---------------------------------------------------------------- a line-printer statement saved as text

ONSPOT = DATA / "onspot" / "onspot_small.pdf"


def character_grid(pdf: bytes) -> bytes:
    """The print as the line printer's own text file: each word at its character column (Courier: one width)."""
    from statistics import median

    lines_out = []
    for page in pdfread.load(pdf).pages:
        found = pdfread.lines(page)
        cw = median((w.x1 - w.x0) / len(w.text) for ln in found for w in ln.words if len(w.text) >= 20)
        left = min(ln.words[0].x0 for ln in found)
        for ln in found:
            text = ""
            for w in ln.words:
                col = max(len(text) + (1 if text else 0), round((w.x0 - left) / cw))
                text = text.ljust(col) + w.text
            lines_out.append(text)
        lines_out.append("\f")
    return "\n".join(lines_out).encode("utf-8")


def test_the_judges_line_printer_layout_saved_as_text_reads_as_its_pdf(tmp_path):
    """The on-spot look-alike (data/onspot, the judges' Bank of India sweep-account layout) as the text file a line
    printer writes: the printout reader reads it from the text's printed lines, the same 160 rows, account and
    balances as from the PDF."""
    pdf = ONSPOT.read_bytes()
    base = run_one(tmp_path, "statements/onspot.pdf", pdf, "pdf")
    with base:
        want, want_stmt = statement_rows(base), statement_of(base)
    assert len(want) == 160
    store = run_one(tmp_path, "statements/onspot.txt", character_grid(pdf), "txt")
    with store:
        assert statement_rows(store) == want and statement_of(store) == want_stmt
        (s,) = store.all("statements")
        assert s.layout == read.PRINTOUT_LAYOUT
    p = tmp_path / "onspot.txt"
    p.write_bytes(character_grid(pdf))
    assert sort.kind_of(p)[0] == EvidenceKind.statement


# ---------------------------------------------------------------- the officer's check of what was read

@pytest.mark.parametrize("suffix", [".png", ".heic", ".pdf"])
def test_payments_read_from_a_screenshot_must_be_confirmed_whatever_its_type(tmp_path, fake_ocr, suffix):
    """A payment read from a screenshot is confirmed by the officer before the trail opens, whether the screenshot
    came as a picture, an iPhone HEIC photo or a PDF (review.Item.picture went by the file name, so a PDF kept as a
    screenshot opened the trail unchecked)."""
    from sakshya_trail import review

    fake_ocr(SCREEN_WORDS)
    store = run_one(tmp_path, f"screenshots/pay{suffix}", screen_files(SCREEN.read_bytes())[suffix],
                    suffix.strip("."))
    with store:
        st = review.status(store)
        items = [i for i in st.items if i.kind == "claim"]
        assert items and all(i.picture and i.is_open for i in items), suffix
        assert not st.done


def test_payments_named_in_a_complaint_are_only_looked_over(tmp_path):
    """The complaint's own payment rows are claims too, read from its rows: they do not hold the trail back."""
    from sakshya_trail import review

    store = run_one(tmp_path, "complaints/c.pdf", COMPLAINTS["V1_case1"].read_bytes(), "pdf")
    with store:
        items = [i for i in review.status(store).items if i.kind == "claim"]
        assert items and not any(i.picture or i.is_open for i in items)


@pytest.mark.parametrize("suffix", [".heic", ".pdf"])
def test_the_officer_sees_a_heic_or_pdf_screenshot_with_what_was_read_on_it(tmp_path, fake_ocr, suffix):
    """The reading panel shows the screenshot with a box round each value read: an iPhone HEIC photo upright, a PDF
    screenshot as its page drawn (boxes in PDF points), not an error."""
    from PIL import Image

    from web import server as web

    fake_ocr(SCREEN_WORDS)
    store = run_one(tmp_path, f"screenshots/pay{suffix}", screen_files(SCREEN.read_bytes())[suffix],
                    suffix.strip("."))
    with store:
        (ev,) = store.all("evidence")
        found = [o for o in store.all("observations") if o.kind == ObservationKind.claim]
        boxes = [s.bbox for o in found for s in o.field_sources.values() if s.bbox]
    assert boxes
    plain, boxed = web.picture_png(ev, []), web.picture_png(ev, boxes)
    with Image.open(io.BytesIO(boxed)) as im:
        assert im.format == "PNG" and min(im.size) > 100
    assert boxed != plain


@pytest.mark.parametrize("name", sorted(REPORTS))
def test_outside_the_folders_a_printed_trail_report_pdf_is_a_trail_report(tmp_path, name):
    """A trail report printed to PDF and kept outside trail_report/ is told by its action table, as a Word or text
    copy is (sort.doc_kind), not left as 'other'."""
    p = tmp_path / "r.pdf"
    p.write_bytes(report_pdf(report_tables(REPORTS[name].read_bytes())))
    kind, conf, why = sort.kind_of(p)
    assert kind == EvidenceKind.trail_report and conf >= 0.9, why
