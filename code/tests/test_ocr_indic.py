"""Hindi, Marathi, Bengali and Telugu screenshots: OCR rules on hand-made lines (no OCR engine needed).

Words come from context/research/2026-12-23_indic-payment-words-*.md (bank, app or news evidence only).
"""

from sakshya_trail import indic
from sakshya_trail.contracts import OcrResult, OcrWord
from sakshya_trail.ocr import analyse, extract_fields

DEV = str.maketrans("0123456789", "०१२३४५६७८९")
BEN = str.maketrans("0123456789", "০১২৩৪৫৬৭৮৯")
TEL = str.maketrans("0123456789", "౦౧౨౩౪౫౬౭౮౯")


def lines(*texts):
    ws = [OcrWord(text=t, bbox=(10, 10 + 40 * i, 600, 40 + 40 * i), conf=0.95) for i, t in enumerate(texts)]
    return OcrResult(text="\n".join(texts), words=ws)


def val(f, k):
    return f[k]["value"] if f[k] else None


# ---------------------------------------------------------------- helpers in indic.py


def test_ascii_digits_every_script():
    assert indic.ascii_digits("₹१५,५००.००") == ("₹15,500.00", "Devanagari")
    assert indic.ascii_digits("₹১,০০,০০০")[0] == "₹1,00,000"
    assert indic.ascii_digits("౬౩౫౪౧౨౯౮౭౬౫౦")[0] == "635412987650"
    assert indic.ascii_digits("Rs 500") == ("Rs 500", None)


def test_clean_drops_joiners_and_normalises():
    assert indic.clean("ట్రాన్స్\u200cఫర్") == "ట్రాన్స్ఫర్"
    assert indic.clean("क\u093c") == indic.clean("\u0958")  # क़ written two ways


def test_script_of():
    assert indic.script_of("प्रिय ग्राहक, आपके खाते से") == "deva"
    assert indic.script_of("অ্যাকাউন্ট থেকে ডেবিট") == "beng"
    assert indic.script_of("ఖాతా నుండి డెబిట్") == "telu"
    assert indic.script_of("Rs 500 debited from A/c XX1234") is None


# ---------------------------------------------------------------- balance is never the amount


def test_hindi_balance_is_not_the_amount_when_the_amount_is_garbled():
    # what today's reader gave on a Hindi SMS: the debited amount run into junk, the balance clean
    f = extract_fields(lines("AD-SBIBNK", "3663115,500.00", "21-12-2026 14:05 UPI 635412987650", "शेष राशि ₹42,180.00"))
    assert val(f, "amount_paise") is None


def test_balance_label_on_the_line_before():
    f = extract_fields(lines("AD-SBIBNK", "आपके खाते XX6631 से डेबिट", "शेष राशि", "₹42,180.00"))
    assert val(f, "amount_paise") is None


def test_english_balance_skipped_too():
    f = extract_fields(lines("AD-HDFCBK", "A/c XX1234 debited", "Avl Bal Rs 9,500.00"))
    assert val(f, "amount_paise") is None


def test_hindi_sms_debit():
    f = analyse(
        lines(
            "AD-SBIBNK",
            "प्रिय ग्राहक, आपके खाते XX6631 से ₹15,500.00 डेबिट किए गए,",
            "21-12-2026 14:05 UPI संदर्भ संख्या 635412987650.",
            "शेष राशि ₹42,180.00",
        )
    )
    f = f["fields"]
    assert val(f, "amount_paise") == 1550000
    assert val(f, "utr") == "635412987650"
    assert val(f, "payer") == "XX6631"
    assert val(f, "ts") == "2026-12-21T14:05:00+05:30"


def test_marathi_balance_word():
    f = extract_fields(lines("AD-SBIBNK", "तुमच्या खात्यातून XX4410 ₹2,500.00 डेबिट", "शिल्लक ₹18,000.00"))
    assert val(f, "amount_paise") == 250000
    assert val(f, "payer") == "XX4410"


def test_bengali_balance_word():
    f = extract_fields(lines("AD-SBIBNK", "অ্যাকাউন্ট XX7720 থেকে ₹3,200.00 ডেবিট", "ব্যালেন্স ₹61,000.00"))
    assert val(f, "amount_paise") == 320000
    assert val(f, "payer") == "XX7720"


def test_telugu_balance_word():
    f = extract_fields(lines("AD-SBIBNK", "ఖాతా XX3068 నుండి ₹48,929.50 డెబిట్ అయింది", "బ్యాలెన్స్ ₹7,18,445.00"))
    assert val(f, "amount_paise") == 4892950
    assert val(f, "payer") == "XX3068"


def test_credit_sms_names_the_payee_account():
    f = extract_fields(lines("AD-SBIBNK", "आपके खाते XX2201 में ₹9,000.00 जमा किए गए", "शेष राशि ₹19,000.00"))
    assert val(f, "amount_paise") == 900000
    assert val(f, "payee") == "XX2201"
    assert val(f, "payer") is None


# ---------------------------------------------------------------- native digits


def test_native_digits_are_read_and_flagged():
    f = analyse(
        lines(
            "AD-SBIBNK",
            "आपके खाते XX६६३१ से ₹१५,५००.०० डेबिट किए गए".translate(DEV),
            "२१-१२-२०२६ १४:०५ UPI संदर्भ संख्या ६३५४१२९८७६५०",
            "शेष राशि ₹४२,१८०.००",
        )
    )["fields"]
    assert val(f, "amount_paise") == 1550000
    assert val(f, "utr") == "635412987650"            # 0-9, so it matches the bank statement
    assert f["amount_paise"]["check"] is True          # converted digits: always checked by the officer
    assert f["utr"]["check"] is True
    assert "Devanagari" in f["amount_paise"]["rule"]
    assert "१५,५००" in f["amount_paise"]["line"]       # the line keeps the text as read


def test_bengali_digits_and_taka_after_the_number():
    f = extract_fields(lines("AD-SBIBNK", "অ্যাকাউন্ট XX7720 থেকে ৩,২০০.০০ টাকা ডেবিট".translate(BEN), "ব্যালেন্স ৬১,০০০ টাকা"))
    assert val(f, "amount_paise") == 320000
    assert f["amount_paise"]["check"] is True


def test_telugu_digits():
    f = extract_fields(lines("AD-SBIBNK", "ఖాతా XX౩౦౬౮ నుండి రూ.౪౮,౯౨౯.౫౦ డెబిట్ అయింది", "UPI Ref ౨౦౮౦౫౬౫౬౨౭౩౭"))
    assert val(f, "amount_paise") == 4892950
    assert val(f, "utr") == "208056562737"


def test_latin_digits_in_an_indian_sms_are_not_flagged_for_conversion():
    f = extract_fields(lines("AD-SBIBNK", "आपके खाते XX6631 से ₹15,500.00 डेबिट किए गए", "शेष राशि ₹42,180.00"))
    assert "converted" not in f["amount_paise"]["rule"]


# ---------------------------------------------------------------- status and kind


def test_status_words():
    assert analyse(lines("भुगतान सफल", "₹500.00", "UPI संदर्भ संख्या 635412987650"))["status"] == "success"
    assert analyse(lines("भुगतान असफल", "₹500.00", "UPI संदर्भ संख्या 635412987650"))["status"] == "failed"
    assert analyse(lines("भुगतान लंबित", "₹500.00", "UPI संदर्भ संख्या 635412987650"))["status"] == "pending"
    assert analyse(lines("₹500 పెండింగ్‌లో ఉంది", "UPI Ref 635412987650"))["status"] == "pending"


def test_hindi_sms_without_sender_id_is_an_sms():
    r = analyse(lines("आपके खाते XX6631 से ₹15,500.00 डेबिट किए गए", "शेष राशि ₹42,180.00"))
    assert r["kind"] == "sms_alert"


def test_hindi_otp_message_is_not_a_payment():
    f = extract_fields(lines("आपका ओटीपी 482913 है, ₹500.00 के भुगतान के लिए", "किसी के साथ साझा न करें"))
    assert val(f, "amount_paise") is None


# ---------------------------------------------------------------- dates and parties


def test_hindi_month_name_in_a_date():
    f = extract_fields(lines("भुगतान सफल", "₹45,000", "UPI संदर्भ संख्या 634310120501", "9 दिसंबर 2026, 10:12 am"))
    assert val(f, "ts") == "2026-12-09T10:12:00+05:30"
    assert "दिसंबर" in f["ts"]["line"]               # the line as read
    assert f["ts"]["check"] is False                   # a month name is not a digit conversion


def test_month_names_of_the_other_languages():
    for text in ("9 डिसेंबर 2026 10:12", "9 ডিসেম্বর 2026 10:12", "9 డిసెంబర్ 2026 10:12", "9 दिस॰ 2026 10:12"):
        f = extract_fields(lines("UPI Ref 634310120501", "₹45,000", text))
        assert val(f, "ts") == "2026-12-09T10:12:00+05:30", text


def test_short_month_word_needs_a_date_around_it():
    # मई / मे (May) are short words: only a date shape turns them into a month
    assert indic.months_to_english("मई में भेजे") == "मई में भेजे"
    assert indic.months_to_english("5 मई 2026") == "5 May 2026"


def test_hindi_receipt_payer_and_payee_labels():
    f = extract_fields(
        lines("भुगतान सफल", "₹45,000", "प्राप्तकर्ता", "eleven.99@okicici", "खाते से", "बैंक खाता XX0501",
              "UPI संदर्भ संख्या", "634310120501")
    )
    assert val(f, "payee") == "eleven.99@okicici"
    assert val(f, "payer") == "XX0501"
    assert val(f, "utr") == "634310120501"


# ---------------------------------------------------------------- guards found on case 1's Hindi SMS


def test_amount_with_impossible_commas_is_refused():
    # Tesseract read ₹३०,०००.०० as ₹३०,०००,०० : "30,000,00" is no Indian or Western grouping, so never Rs 30 lakh
    f = extract_fields(lines("AD-HDFCBK", "आपके खाते XX0502 से ₹३०,०००,०० डेबिट किए गए"))
    assert val(f, "amount_paise") is None
    assert val(extract_fields(lines("Rs 1,00,000.50 debited")), "amount_paise") == 10000050   # Indian grouping
    assert val(extract_fields(lines("Rs 100,000.50 debited")), "amount_paise") == 10000050    # Western grouping


def test_hindi_debit_sms_is_a_done_payment():
    r = analyse(lines("AD-HDFCBK", "आपके खाते XX0502 से ₹30,000.00 डेबिट किए गए।", "शेष राशि ₹84,210.00"))
    assert r["status"] == "success"


# ---------------------------------------------------------------- Hindi pass and the per-picture record


def _fake_readers(monkeypatch, tmp_path, hindi_text, committed=None):
    from sakshya_trail import ocr

    calls = []

    def fake_read(image, hindi=False):
        calls.append("hindi" if hindi else "main")
        return lines(hindi_text) if hindi else lines("junk 市")

    monkeypatch.setattr(ocr, "_paddle_read", fake_read)
    monkeypatch.setattr(ocr, "hindi_ready", lambda: True)
    monkeypatch.setattr(ocr, "LOCAL_HINTS", tmp_path / "local.json")
    monkeypatch.setattr(ocr, "SCRIPT_HINTS", committed or tmp_path / "none.json")
    monkeypatch.setattr(ocr, "_hints", None)
    return ocr, calls


def test_new_hindi_picture_is_read_with_the_hindi_model_and_recorded(monkeypatch, tmp_path):
    ocr, calls = _fake_readers(monkeypatch, tmp_path, "प्रिय ग्राहक, आपके खाते से डेबिट")
    result, model = ocr._paddle_any_script(b"picture-1")
    assert model == ocr.HINDI_REC and "डेबिट" in result.text
    assert calls == ["main", "hindi"]
    import json, hashlib
    rec = json.loads((tmp_path / "local.json").read_text(encoding="utf-8"))["pictures"]
    assert rec[hashlib.sha256(b"picture-1").hexdigest()]["script"] == "deva"
    # the second time the record decides: one pass only, straight to the Hindi model
    calls.clear()
    monkeypatch.setattr(ocr, "_hints", None)            # as after a restart: read from the file
    assert ocr._paddle_any_script(b"picture-1")[1] == ocr.HINDI_REC
    assert calls == ["hindi"]


def test_english_picture_is_recorded_and_then_skips_the_hindi_pass(monkeypatch, tmp_path):
    ocr, calls = _fake_readers(monkeypatch, tmp_path, "Payment successful")
    assert ocr._paddle_any_script(b"picture-2")[1] == ocr.REC_MODEL
    calls.clear()
    assert ocr._paddle_any_script(b"picture-2")[1] == ocr.REC_MODEL
    assert calls == ["main"]


def test_committed_record_wins(monkeypatch, tmp_path):
    import hashlib, json
    sha = hashlib.sha256(b"case-picture").hexdigest()
    committed = tmp_path / "committed.json"
    committed.write_text(json.dumps({"pictures": {sha: {"script": "deva", "file": "x.png"}}}), encoding="utf-8")
    ocr, calls = _fake_readers(monkeypatch, tmp_path, "प्रिय ग्राहक", committed)
    assert ocr._paddle_any_script(b"case-picture")[1] == ocr.HINDI_REC
    assert calls == ["hindi"]


def test_hindi_pass_off_by_setting(monkeypatch, tmp_path):
    from sakshya_trail import ocr

    monkeypatch.setenv("SAKSHYA_OCR_HINDI", "off")
    assert ocr.hindi_ready() is False
