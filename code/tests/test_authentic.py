"""authentic.py: signs of editing or AI generation. No OCR engine and no Ollama: every picture is drawn here with
Pillow and every OCR line is written by hand."""

import io
import struct
import zlib

import numpy as np
import pytest
from PIL import Image, ImageDraw, ImageFont

from sakshya_trail import authentic
from sakshya_trail.authentic import STRONG, WEAK, consistency_signs, signs, words_to_number
from sakshya_trail.contracts import OcrWord


def W(text, bbox=(10, 300, 600, 340), conf=0.98):
    return OcrWord(text=text, bbox=bbox, conf=conf)


def rules(found):
    return [s.rule for s in found]


def png_bytes(im: Image.Image) -> bytes:
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def jpeg_bytes(im: Image.Image, **kw) -> bytes:
    buf = io.BytesIO()
    im.save(buf, "JPEG", **kw)
    return buf.getvalue()


def with_png_chunk(data: bytes, kind: bytes, payload: bytes) -> bytes:
    """Insert one chunk right after IHDR (8-byte signature + 25-byte IHDR chunk)."""
    chunk = struct.pack(">I", len(payload)) + kind + payload
    chunk += struct.pack(">I", zlib.crc32(kind + payload) & 0xFFFFFFFF)
    return data[:33] + chunk + data[33:]


def cbor_text(s: str) -> bytes:
    b = s.encode()
    return bytes([0x60 + len(b)]) + b if len(b) < 24 else bytes([0x78, len(b)]) + b


# A cut-down C2PA store as GPT image generation writes it (measured: PNG chunk caBX, JUMBF boxes, CBOR assertions)
FAKE_C2PA = (b"\x00\x00\x00\x1ejumb\x00\x00\x00\x1ejumdc2pa\x00\x11\x00\x10" + b"c2pa.actions.v2"
             + b"\xa4factionlc2pa.created" + cbor_text("softwareAgent") + b"\xa2" + cbor_text("name")
             + cbor_text("ChatGPT") + cbor_text("version") + cbor_text("gpt-image")
             + cbor_text("digitalSourceType")
             + cbor_text("http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia")
             + cbor_text("claim_generator_info") + b"\xa1" + cbor_text("name") + cbor_text("OpenAI Media Service API"))


def plain_picture(w=400, h=300, colour=(250, 250, 250)) -> Image.Image:
    im = Image.new("RGB", (w, h), colour)
    ImageDraw.Draw(im).text((20, 20), "Payment successful", fill=(30, 30, 30), font=ImageFont.load_default(size=24))
    return im


# ------------------------------------------------------------------ L3a metadata


def test_c2pa_manifest_saying_ai_made_is_a_strong_sign_naming_the_generator():
    data = with_png_chunk(png_bytes(plain_picture()), b"caBX", FAKE_C2PA)
    found = signs(data, [], {})
    assert rules(found) == ["c2pa_ai"]
    s = found[0]
    assert s.layer == "L3a" and s.strength == STRONG
    assert "ChatGPT" in s.reason and "trainedAlgorithmicMedia" in s.reason


def test_c2pa_composite_with_ai_counts_and_a_generator_name_alone_counts():
    store = FAKE_C2PA.replace(b"trainedAlgorithmicMedia", b"compositeWithTrainedAlgorithmicMedia")
    store = store.replace(cbor_text("http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia"),
                          cbor_text("http://cv.iptc.org/newscodes/digitalsourcetype/compositeWithTrainedAlgorithmicMedia"))
    assert rules(signs(with_png_chunk(png_bytes(plain_picture()), b"caBX", store), [], {})) == ["c2pa_ai"]
    named_only = b"c2pa" + cbor_text("claim_generator") + cbor_text("Adobe Firefly 3")
    assert rules(signs(with_png_chunk(png_bytes(plain_picture()), b"caBX", named_only), [], {})) == ["c2pa_ai"]


def test_c2pa_manifest_naming_neither_ai_nor_an_editor_is_neutral():
    camera = b"c2pa" + cbor_text("claim_generator") + cbor_text("Some Camera Firmware 1.2")
    assert signs(with_png_chunk(png_bytes(plain_picture()), b"caBX", camera), [], {}) == []


def test_c2pa_disappears_after_a_plain_jpeg_resave():
    data = with_png_chunk(png_bytes(plain_picture()), b"caBX", FAKE_C2PA)
    resaved = jpeg_bytes(Image.open(io.BytesIO(data)).convert("RGB"), quality=90)
    assert authentic.c2pa_manifest(data) is not None
    assert authentic.c2pa_manifest(resaved) is None
    assert signs(resaved, [], {}) == []  # and the absence is not a sign


def test_c2pa_in_jpeg_app11_is_read():
    data = jpeg_bytes(plain_picture(), quality=90)
    payload = b"JP" + b"\x00\x01" + b"\x00\x00\x00\x01" + FAKE_C2PA
    seg = b"\xff\xeb" + struct.pack(">H", len(payload) + 2) + payload
    data = data[:2] + seg + data[2:]
    assert rules(signs(data, [], {})) == ["c2pa_ai"]


def test_exif_software_photoshop_is_a_weak_sign():
    exif = Image.Exif()
    exif[0x0131] = "Adobe Photoshop 25.0 (Windows)"
    data = jpeg_bytes(plain_picture(), quality=92, exif=exif)
    found = signs(data, [], {})
    assert rules(found) == ["editor_software"]
    assert found[0].strength == WEAK and "Photoshop" in found[0].reason


def test_png_text_and_xmp_naming_an_editor_are_weak_signs():
    gimp = with_png_chunk(png_bytes(plain_picture()), b"tEXt", b"Software\x00GIMP 2.10.36")
    assert rules(signs(gimp, [], {})) == ["editor_software"]
    xmp = (b'<x:xmpmeta xmlns:x="adobe:ns:meta/" x:xmptk="Adobe XMP Core 5.6"><rdf:Description '
           b'xmp:CreatorTool="Canva"/></x:xmpmeta>')
    itxt = b"XML:com.adobe.xmp\x00\x00\x00\x00\x00" + xmp
    assert rules(signs(with_png_chunk(png_bytes(plain_picture()), b"iTXt", itxt), [], {})) == ["editor_software"]
    # the XMP toolkit name "Adobe XMP Core" alone is not an editor
    plain_xmp = b"XML:com.adobe.xmp\x00\x00\x00\x00\x00" + xmp.replace(b' xmp:CreatorTool="Canva"', b"")
    assert signs(with_png_chunk(png_bytes(plain_picture()), b"iTXt", plain_xmp), [], {}) == []


def test_a_clean_picture_with_no_metadata_gives_no_sign():
    for data in (png_bytes(plain_picture()), jpeg_bytes(plain_picture(), quality=90)):
        assert signs(data, [], {}) == []


def test_phone_firmware_in_exif_software_is_not_an_editor():
    exif = Image.Exif()
    exif[0x0131] = "G998BXXU5CWA1"
    assert signs(jpeg_bytes(plain_picture(), exif=exif), [], {}) == []


def test_png_holding_jpeg_traces_is_a_weak_sign_and_a_native_png_is_not():
    rng = np.random.default_rng(7)
    noise = Image.fromarray(rng.integers(60, 200, (256, 256, 3), dtype=np.uint8))
    native = png_bytes(noise)
    was_jpeg = png_bytes(Image.open(io.BytesIO(jpeg_bytes(noise, quality=75))).convert("RGB"))
    assert "png_jpeg_traces" not in rules(signs(native, [], {}))
    found = signs(was_jpeg, [], {})
    assert rules(found) == ["png_jpeg_traces"] and found[0].strength == WEAK


def test_unreadable_bytes_give_no_sign_and_do_not_raise():
    assert signs(b"not a picture", [W("Rs 500 debited")], {}) == []


# ------------------------------------------------------------------ L2 consistency


def status_bar(clock="10:02"):
    return W(clock, (20, 10, 90, 45))


def test_status_bar_clock_earlier_than_todays_payment():
    words = [status_bar("10:02"), W("4G 61%", (560, 10, 690, 45)), W("Today 10:45 PM", (250, 190, 450, 225)),
             W("Rs 500.00 debited from A/c XX1234")]
    found = consistency_signs(words, {}, height=1440)
    assert rules(found) == ["clock_before_payment"]
    assert found[0].strength == WEAK and found[0].bbox == (250, 190, 450, 225)


def test_status_bar_clock_rule_stays_quiet_when_it_can_be_right():
    # 10:02 without am/pm may be 22:02, which is after 9:30 PM
    assert consistency_signs([status_bar("10:02"), W("Today 9:30 PM", (250, 190, 450, 225))], {}, 1440) == []
    # a payment on another day ("Yesterday", or a plain date) says nothing about the clock
    assert consistency_signs([status_bar("10:02"), W("Yesterday 11:45 PM", (250, 190, 450, 225))], {}, 1440) == []
    assert consistency_signs([status_bar("09:15"), W("16 Dec 2026, 11:40 PM", (250, 190, 450, 225))], {}, 1440) == []
    # a time far down the picture is not the status bar
    assert consistency_signs([W("10:02", (20, 600, 90, 640)), W("Today 10:45 PM", (250, 190, 450, 225))],
                             {}, 1440) == []


def test_weekday_that_does_not_fit_its_date():
    found = consistency_signs([W("Mon, 15 Dec 2026, 2:05 PM")], {})
    assert rules(found) == ["weekday_mismatch"] and found[0].strength == STRONG
    assert "Tuesday" in found[0].reason
    assert consistency_signs([W("Tue, 15 Dec 2026, 2:05 PM")], {}) == []
    assert consistency_signs([W("17/12/2026 (Thursday)")], {}) == []
    # a weekday word not next to the date is not read as the date's weekday
    assert consistency_signs([W("Sun Pharma paid on 15 Dec 2026")], {}) == []


def test_weekday_rule_ignores_a_line_read_with_low_confidence():
    assert consistency_signs([W("Mon, 15 Dec 2026", conf=0.6)], {}) == []


def test_words_to_number():
    assert words_to_number("twelve thousand four hundred fifty".split()) == 12450
    assert words_to_number("one lakh twenty five thousand".split()) == 125000
    assert words_to_number("two crore five lakh".split()) == 20500000
    assert words_to_number("four hundred and fifty".split()) == 450
    assert words_to_number("five five".split()) is None
    assert words_to_number("thousand lakh".split()) is None


def amount_field(paise, line="₹12,450"):
    return {"amount_paise": {"value": paise, "line": line, "bbox": [100, 150, 400, 220], "conf": 0.99}}


def test_amount_in_words_against_figures():
    same = [W("₹12,450", (100, 150, 400, 220)), W("Rupees Twelve Thousand Four Hundred"), W("Fifty Only")]
    assert consistency_signs(same, amount_field(1245000)) == []
    other = [W("₹12,450", (100, 150, 400, 220)), W("Rupees Twelve Thousand Five Hundred Forty Only")]
    found = consistency_signs(other, amount_field(1245000))
    assert rules(found) == ["amount_words_mismatch"] and found[0].strength == STRONG
    assert "Rs 12,540" in found[0].reason and "Rs 12,450" in found[0].reason
    paise = [W("Rs 1,200.50"), W("Rupees One Thousand Two Hundred and Fifty Paise Only")]
    assert consistency_signs(paise, {}) == []


def utr_field(value, bbox=(300, 400, 600, 440)):
    return {"utr": {"value": value, "line": value, "bbox": list(bbox), "conf": 0.99}}


def test_utr_shape_against_the_rail_named():
    neft = [W("Transfer type NEFT"), W("Reference No HDFCR52026121812345678")]
    found = consistency_signs(neft, utr_field("HDFCR52026121812345678"))
    assert rules(found) == ["utr_shape_rail"] and found[0].strength == WEAK
    upi = [W("UPI transaction ID 634812095527")]
    assert consistency_signs(upi, utr_field("634812095527")) == []
    # a 12-digit number on a NEFT screen is often the bank's own reference: no sign
    assert consistency_signs([W("NEFT"), W("Ref No 634812095527")], utr_field("634812095527")) == []
    # two rails of different shapes named: nothing to compare against
    assert consistency_signs([W("NEFT / RTGS"), W("UTR SBINN26350123456")], utr_field("SBINN26350123456")) == []


def test_utr_with_a_digit_added_on_a_upi_screen():
    found = consistency_signs([W("UPI Ref No: 6348120955271")], {})
    assert rules(found) == ["utr_length"]
    # a phone number is not a reference
    assert consistency_signs([W("UPI Ref No 634812095527"), W("Call +91 98765 43210")], utr_field("634812095527")) == []


def sms(amount, bal, acct="XX1234"):
    return [W(f"Rs {amount} debited from A/c {acct} on"), W(f"17-12-26 via UPI. Avl Bal Rs {bal}")]


def test_avl_bal_arithmetic_between_two_messages_of_one_account():
    good = sms("500.00", "9,500.00") + sms("1,000.00", "8,500.00")
    assert consistency_signs(good, {}) == []
    newest_first = sms("1,000.00", "8,500.00") + sms("500.00", "9,500.00")
    assert consistency_signs(newest_first, {}) == []
    bad = sms("500.00", "9,500.00") + sms("1,000.00", "8,000.00")
    found = consistency_signs(bad, {})
    assert rules(found) == ["balance_arithmetic"] and found[0].strength == WEAK
    # different accounts: nothing to compare
    assert consistency_signs(sms("500.00", "9,500.00") + sms("1,000.00", "8,000.00", acct="XX9999"), {}) == []


# ------------------------------------------------------------------ L3b pixels


def receipt(value_bg=None, value_size=28):
    """A receipt row: label on the left, UTR on the right (separate OCR boxes, as many apps lay them out)."""
    im = Image.new("RGB", (720, 400), (255, 255, 255))
    d = ImageDraw.Draw(im)
    label_font, value_font = ImageFont.load_default(size=28), ImageFont.load_default(size=value_size)
    d.text((40, 180), "UPI Ref No", font=label_font, fill=(40, 40, 40))
    d.text((40, 100), "PAYMENT SUCCESSFUL", font=label_font, fill=(40, 40, 40))
    box = d.textbbox((380, 180), "634812095527", font=value_font)
    vbox = (box[0] - 4, 178, box[2] + 4, 222)
    if value_bg is not None:
        d.rectangle((vbox[0], vbox[1], vbox[2] - 1, vbox[3] - 1), fill=value_bg)
    d.text((380, 180), "634812095527", font=value_font, fill=(40, 40, 40))
    lbox = d.textbbox((40, 180), "UPI Ref No", font=label_font)
    words = [OcrWord(text="PAYMENT SUCCESSFUL", bbox=(36, 98, 400, 140), conf=0.99),
             OcrWord(text="UPI Ref No", bbox=(lbox[0] - 4, 178, lbox[2] + 4, 222), conf=0.99),
             OcrWord(text="634812095527", bbox=vbox, conf=0.99)]
    return im, words, utr_field("634812095527", vbox)


def test_untouched_receipt_has_no_pixel_sign():
    im, words, fields = receipt()
    assert signs(png_bytes(im), words, fields) == []


def test_pasted_patch_with_another_background_is_a_weak_sign_with_its_box():
    im, words, fields = receipt(value_bg=(236, 236, 236))
    found = [s for s in signs(png_bytes(im), words, fields) if s.layer == "L3b"]
    assert "box_background" in rules(found)
    s = next(s for s in found if s.rule == "box_background")
    assert s.strength == WEAK and s.bbox == tuple(fields["utr"]["bbox"])


def sms_line(value_size=28):
    """One SMS line, 'UPI Ref 634812095527 FROM RAVI K', with the UTR drawn at value_size and the rest at 28."""
    im = Image.new("RGB", (900, 200), (255, 255, 255))
    d = ImageDraw.Draw(im)
    x, base = 30, 120
    for text, size in (("UPI Ref ", 28), ("634812095527", value_size), (" FROM RAVI K", 28)):
        f = ImageFont.load_default(size=size)
        d.text((x, base), text, font=f, fill=(30, 30, 30), anchor="ls")
        x += d.textlength(text, font=f)
    line = OcrWord(text="UPI Ref 634812095527 FROM RAVI K", bbox=(24, 86, int(x) + 6, 134), conf=0.98)
    return im, [line], utr_field("634812095527", line.bbox)


def test_digits_typed_in_another_size_are_a_weak_sign():
    im, words, fields = sms_line()
    assert signs(png_bytes(im), words, fields) == []
    im, words, fields = sms_line(value_size=20)
    found = signs(png_bytes(im), words, fields)
    assert "glyph_height" in rules(found)
    assert all(s.strength == WEAK and s.layer == "L3b" for s in found)


def test_a_label_of_another_size_beside_the_value_is_not_a_sign():
    im, words, fields = receipt(value_size=22)  # label 28, value 22, in separate boxes: a normal app design
    assert signs(png_bytes(im), words, fields) == []


# ------------------------------------------------------------------ L3c error level analysis


def test_ela_picture_has_the_pictures_shape_and_is_never_a_sign():
    im, words, fields = receipt()
    data = png_bytes(im)
    ela = authentic.ela_picture(data)
    assert ela.size == im.size and ela.mode == "RGB"
    assert not any(s.rule.startswith("ela") for s in signs(data, words, fields))


@pytest.mark.parametrize("fields", [None, {"fields": {}}])
def test_fields_may_be_left_out_or_given_as_the_whole_analyse_output(fields):
    assert signs(png_bytes(plain_picture()), [W("Payment successful", (20, 20, 300, 50))], fields) == []
