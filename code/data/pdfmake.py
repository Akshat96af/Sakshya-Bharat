"""Small PDF files for the synthetic cases and the tests, with no library: text pages in Helvetica (one of the
PDF's own fonts, so no font file is needed) and picture pages (a scanned page). Same input, same bytes: no dates
or ids are written, so a rebuilt case keeps its sha256.

    data = text_pdf([[(x, y, size, "text", align), ...], ...])   one list per page; x, y in points from the top left
                                                                  (y is the baseline); align "l" or "r" (x = right
                                                                  edge, for amounts)
    data = image_pdf([pil_image, ...])                            one grey picture per page, filling an A4 page

Only characters in Windows-1252 can be written (no rupee sign: write "Rs" or "INR").
"""

import zlib

A4 = (595.0, 842.0)

# Helvetica advance widths (1/1000 em) for printable ASCII, from the standard Adobe font metrics
_WIDTHS = dict(zip(
    " !\"#$%&'()*+,-./0123456789:;<=>?@ABCDEFGHIJKLMNOPQRSTUVWXYZ[\\]^_`abcdefghijklmnopqrstuvwxyz{|}~",
    [278, 278, 355, 556, 556, 889, 667, 191, 333, 333, 389, 584, 278, 333, 278, 278, 556, 556, 556, 556, 556, 556,
     556, 556, 556, 556, 278, 278, 584, 584, 584, 556, 1015, 667, 667, 722, 722, 667, 611, 778, 722, 278, 500, 667,
     556, 833, 722, 778, 667, 778, 722, 667, 611, 722, 667, 944, 667, 667, 611, 278, 278, 278, 469, 556, 333, 556,
     556, 500, 556, 556, 278, 556, 556, 222, 222, 500, 222, 833, 556, 556, 556, 556, 333, 500, 278, 556, 500, 722,
     500, 500, 500, 334, 260, 334, 584], strict=True))


def width(text: str, size: float) -> float:
    """The printed width of text in Helvetica at this size, in points."""
    return sum(_WIDTHS.get(ch, 556) for ch in text) * size / 1000


def _esc(text: str) -> bytes:
    raw = text.encode("cp1252")
    return raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")


def _num(v: float) -> str:
    return f"{v:.2f}".rstrip("0").rstrip(".")


def _file(objects: list[bytes]) -> bytes:
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for n, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)


def _stream(content: bytes, extra: str = "") -> bytes:
    packed = zlib.compress(content, 9)
    return (f"<< /Length {len(packed)} /Filter /FlateDecode{extra} >>\nstream\n".encode() + packed
            + b"\nendstream")


def text_pdf(pages: list[list[tuple]], size=A4) -> bytes:
    """Each page: (x, y, font size, text[, align]) items; y is the baseline from the top of the page."""
    w, h = size
    n = len(pages)
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               ("<< /Type /Pages /Kids [" + " ".join(f"{4 + 2 * i} 0 R" for i in range(n))
                + f"] /Count {n} >>").encode(),
               b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>"]
    for i, items in enumerate(pages):
        lines = []
        for item in items:
            x, y, pt, text = item[:4]
            align = item[4] if len(item) > 4 else "l"
            if align == "r":
                x -= width(text, pt)
            lines.append(b"BT /F1 " + _num(pt).encode() + b" Tf " + _num(x).encode() + b" "
                         + _num(h - y).encode() + b" Td (" + _esc(text) + b") Tj ET")
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {_num(w)} {_num(h)}] "
                       f"/Resources << /Font << /F1 3 0 R >> >> /Contents {5 + 2 * i} 0 R >>".encode())
        objects.append(_stream(b"\n".join(lines)))
    return _file(objects)


def image_pdf(images: list, size=A4) -> bytes:
    """Each picture (PIL) as one page, drawn over the whole page in grey: a scanned page with no text layer."""
    w, h = size
    n = len(images)
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>",
               ("<< /Type /Pages /Kids [" + " ".join(f"{3 + 3 * i} 0 R" for i in range(n))
                + f"] /Count {n} >>").encode()]
    for i, im in enumerate(images):
        grey = im.convert("L")
        content, picture = 4 + 3 * i, 5 + 3 * i
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {_num(w)} {_num(h)}] "
                       f"/Resources << /XObject << /Im1 {picture} 0 R >> >> /Contents {content} 0 R >>".encode())
        objects.append(_stream(f"q {_num(w)} 0 0 {_num(h)} 0 0 cm /Im1 Do Q".encode()))
        objects.append(_stream(grey.tobytes(), f" /Type /XObject /Subtype /Image /Width {grey.width} /Height "
                                               f"{grey.height} /ColorSpace /DeviceGray /BitsPerComponent 8"))
    return _file(objects)


# ---------------------------------------------------------------- page layouts

TOP, BOTTOM, LEFT, STEP = 56.0, 800.0, 40.0, 13.0


def statement_pages(title: list[str], details: list[str], columns: list[tuple[str, float, str]],
                    rows: list[list[str]], *, after: list[str] = (), size: float = 8.5,
                    rows_per_page: int = 40, page_numbers: bool = True) -> list[list[tuple]]:
    """Items for text_pdf: a title, account details ("Label : value"), a table whose header repeats on every page,
    lines after the table, "Page n of m" at the foot. columns: (header, x, align), x the left edge ("l") or the right
    edge ("r"). A cell with a newline wraps onto the next line (a long narration)."""
    pages: list[list[tuple]] = []
    chunks = [rows[i:i + rows_per_page] for i in range(0, len(rows), rows_per_page)] or [[]]
    for n, chunk in enumerate(chunks):
        items, y = [], TOP
        if n == 0:
            for t in title:
                items.append((LEFT, y, size + 2.5, t))
                y += STEP + 3
            for d in details:
                items.append((LEFT, y, size, d))
                y += STEP
            y += 6
        for head, x, align in columns:
            items.append((x, y, size, head, align))
        y += STEP + 2
        for cells in chunk:
            extra = 0
            for (_, x, align), cell in zip(columns, cells, strict=True):
                for k, part in enumerate(str(cell or "").split("\n")):
                    if part:
                        items.append((x, y + k * (size + 2), size, part, align))
                    extra = max(extra, k)
            y += STEP + extra * (size + 2)
        if n == len(chunks) - 1:
            y += 8
            for t in after:
                items.append((LEFT, y, size, t))
                y += STEP
        if page_numbers:
            items.append((LEFT, BOTTOM, size - 1, f"Page {n + 1} of {len(chunks)}"))
        pages.append(items)
    return pages


def _box(item, scale: float) -> tuple[int, int, int, int]:
    x, y, pt, text = item[:4]
    w = width(text, pt)
    x0 = x - w if len(item) > 4 and item[4] == "r" else x
    return (round(x0 * scale), round((y - pt * 0.78) * scale), round((x0 + w) * scale), round((y + pt * 0.22) * scale))


def render(items: list[tuple], dpi: int = 200, size=A4, noise: int = 0):
    """The page as a scanner would see it: black text on white, in Pillow's own font (no font file needed).
    noise: a few grey specks per square inch (a photocopy), at fixed places so the bytes stay the same."""
    from PIL import Image, ImageDraw, ImageFont

    scale = dpi / 72
    im = Image.new("L", (round(size[0] * scale), round(size[1] * scale)), 255)
    draw = ImageDraw.Draw(im)
    for item in items:
        x, y, pt, text = item[:4]
        font = ImageFont.load_default(size=max(6, round(pt * scale)))
        x0, top, _, _ = _box(item, scale)
        drawn = draw.textlength(text, font=font)
        if len(item) > 4 and item[4] == "r":
            x0 = round(x * scale - drawn)
        draw.text((x0, top), text, fill=0, font=font)
    for k in range(noise * int(size[0] * size[1] / 5184)):
        draw.point(((k * 7919) % im.width, (k * 104729) % im.height), fill=160)
    return im


def ocr_words(items: list[tuple], dpi: int = 200, conf: float = 0.97, low: dict | None = None) -> list[dict]:
    """The boxes an OCR engine would give for these items (one per item, in the page picture's pixels), for a fake
    OCR worker in the tests. low: {text: confidence} for values to read with low confidence."""
    scale = dpi / 72
    return [{"text": it[3], "bbox": list(_box(it, scale)), "conf": (low or {}).get(it[3], conf)} for it in items]
