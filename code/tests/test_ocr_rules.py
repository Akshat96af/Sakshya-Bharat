"""Field rules of sakshya_trail.ocr on hand-made OCR lines (no PaddleOCR needed)."""

from sakshya_trail.contracts import OcrResult, OcrWord
from sakshya_trail.ocr import _paise, extract_fields, reading_order


def lines(*texts):
    """One OcrWord per line, stacked 40 px apart, all confidence 0.95."""
    ws = [OcrWord(text=t, bbox=(10, 10 + 40 * i, 300, 40 + 40 * i), conf=0.95) for i, t in enumerate(texts)]
    return OcrResult(text="\n".join(texts), words=ws)


def val(f, k):
    return f[k]["value"] if f[k] else None


def test_gpay_style_screenshot():
    f = extract_fields(
        lines(
            "₹5,000",
            "Paid to",
            "Mule One",
            "mule1@okaxis",
            "From: Victim (victim@oksbi)",
            "UPI transaction ID",
            "412700000871",
            "18 Dec 2026, 10:42 pm",
        )
    )
    assert val(f, "amount_paise") == 500000
    assert val(f, "payee") == "mule1@okaxis"
    assert val(f, "payer") == "victim@oksbi"
    assert val(f, "utr") == "412700000871"
    assert val(f, "ts") == "2026-12-18T22:42:00+05:30"


def test_spaced_utr_and_rs_amount():
    f = extract_fields(lines("Rs. 1,00,000.50 debited", "UTR: 4127 0000 0870", "18/12/2026 09:05"))
    assert val(f, "amount_paise") == 10000050
    assert val(f, "utr") == "412700000870"
    assert val(f, "ts") == "2026-12-18T09:05:00+05:30"


def test_missing_fields_stay_none():
    f = extract_fields(lines("Payment successful", "Thank you"))
    assert all(v is None for v in f.values())  # the five fields


def test_phone_number_is_not_a_utr():
    assert val(extract_fields(lines("Call 9876543210")), "utr") is None


def test_paise():
    assert _paise("5,000") == 500000 and _paise("12.5") == 1250 and _paise("1,00,000.05") == 10000005


def test_reading_order_rows():
    a = OcrWord(text="right", bbox=(200, 12, 260, 30), conf=0.9)
    b = OcrWord(text="left", bbox=(10, 10, 60, 32), conf=0.9)
    c = OcrWord(text="below", bbox=(10, 60, 60, 80), conf=0.9)
    assert [w.text for w in reading_order([c, a, b])] == ["left", "right", "below"]


def test_misread_rupee_symbol_is_flagged_not_dropped():
    f = extract_fields(lines("天5,000", "Paid successfully"))
    assert val(f, "amount_paise") == 500000 and f["amount_paise"]["check"] is True


def test_leading_digit_is_never_stripped():
    # "25,000" may be a misread "₹5,000" or a real 25,000: the rules must not decide, so no amount without a label
    assert val(extract_fields(lines("25,000", "Paid successfully")), "amount_paise") is None


def test_clean_rupee_is_not_flagged():
    f = extract_fields(lines("₹5,000"))
    assert val(f, "amount_paise") == 500000 and f["amount_paise"]["check"] is False


def test_low_ocr_confidence_sets_check():
    r = OcrResult(text="UTR 412700000871", words=[OcrWord(text="UTR 412700000871", bbox=(0, 0, 9, 9), conf=0.5)])
    assert extract_fields(r)["utr"]["check"] is True


def test_date_without_spaces():
    assert val(extract_fields(lines("18Dec2026,10:42pm")), "ts") == "2026-12-18T22:42:00+05:30"


def test_name_split_over_two_boxes():
    f = extract_fields(lines("From", "Victim", "Kumar (State Bank of India)", "victim@oksbi"))
    assert val(f, "payer") == "victim@oksbi"


def test_status_bar_clock_is_not_the_payment_time():
    f = extract_fields(lines("9:41", "Payment", "18 Dec 2026"))
    assert val(f, "ts") == "2026-12-18T00:00:00+05:30"


# ---- from the real screenshots (OCR lines as PaddleOCR read them)


def test_phone_number_is_never_utr_or_amount():
    f = extract_fields(lines("+91 9876543210", "+919876543210", "hello"))
    assert val(f, "utr") is None and val(f, "amount_paise") is None


def test_sms_debited_account_is_the_payer():
    f = extract_fields(
        lines(
            "AD-SBIALERT",
            "Dear Customer, Your A/c",
            "No. XXXXXX4821 has been",
            "debited for ₹48,500.00 on",
            "transfer via UPI to RAVI",
            "KUMAR (Ref No:",
            "435281902847). Avl Bal:",
            "₹1,240.50.",
        )
    )
    assert val(f, "payer") == "XXXXXX4821" and val(f, "payee") is None
    assert val(f, "amount_paise") == 4850000  # the first ₹, not the balance


def test_dot_masked_account():
    f = extract_fields(lines("To:Ravi Kumar", "ravikumar842@okaxis", "From: State Bankof India ··4821"))
    assert val(f, "payer") == "··4821" and val(f, "payee") == "ravikumar842@okaxis"


def test_app_ids_are_not_utrs():
    f = extract_fields(lines("Paytm Txn ID:", "PT261218113842901", "UPIRefNo./UTR:", "435291084271"))
    assert val(f, "utr") == "435291084271"


def test_chat_instructions():
    from sakshya_trail.ocr import analyse

    r = analyse(
        lines(
            "+91 9876543210",
            "Send the money to this account fast,",
            "Name:RAVIKUMAR",
            "AccountNo: 38421049281",
            "IFSCCode:SBIN0001234",
            "UPl ID:ravikumar842@okaxis",
            "12:41 PM",
        )
    )
    assert r["kind"] == "chat_instruction"
    assert val(r["fields"], "payee") == "ravikumar842@okaxis"
    assert all(r["fields"][k] is None for k in ("utr", "amount_paise", "payer", "ts"))
    assert r["extras"] == {"payee_account": "38421049281", "ifsc": "SBIN0001234", "payee_name": "RAVIKUMAR"}


def test_kinds():
    from sakshya_trail.ocr import classify

    assert (
        classify(lines("AX-AXISBK", "Ac xx9048 debited for Rs 1,12,000.00", "Avl Bal Rs 3,410.12").words)[0]
        == "sms_alert"
    )
    assert classify(lines("Transaction Successful", "Debited from", "UTR No:435281902847").words)[0] == "payment_app"


# ---- rules added after the synthetic dev / held-out sets (code/data/ocr/synth)

from sakshya_trail.ocr import analyse  # noqa: E402


def W(text, bbox, conf):
    return OcrWord(text=text, bbox=bbox, conf=conf)


def test_failed_payment_is_failed_not_reversed():
    r = analyse(
        lines(
            "Payment Failed",
            "₹12,000",
            "UPI Ref No",
            "435199004411",
            "If money was debited, it will be refunded to your account",
        )
    )
    assert r["kind"] == "payment_app" and r["status"] == "failed"


def test_reversal_and_pending_status():
    assert analyse(lines("Rs 500.00 reversed to A/c XX1188", "UPI Ref 435199004411"))["status"] == "reversed"
    assert analyse(lines("Payment Pending", "₹4,000", "UPI transaction ID", "435199004411"))["status"] == "pending"


def test_neft_and_rtgs_utr_need_a_utr_label():
    assert val(extract_fields(lines("UTR No", "SBINN26350123456")), "utr") == "SBINN26350123456"
    assert val(extract_fields(lines("UTR", "HDFCR52026121600012345")), "utr") == "HDFCR52026121600012345"
    assert val(extract_fields(lines("Order", "SBINN26350123456")), "utr") is None  # no label: not taken
    assert val(extract_fields(lines("UTR No", "HDFC0001234")), "utr") is None  # an IFSC is not a UTR


def test_imps_sms_to_takes_the_account_after_to():
    f = extract_fields(
        lines(
            "AX-PNBSMS",
            "IMPS: Rs 25,000.00 debited from A/c",
            "XX1234 on 16-Dec-26 18:21 to A/c",
            "XX5566 (IFSC PUNB0123400). IMPS",
            "Ref No 435160012345. Avl Bal Rs 4,210.55",
        )
    )
    assert val(f, "payer") == "XX1234" and val(f, "payee") == "XX5566"
    assert val(f, "ts") == "2026-12-16T18:21:00+05:30"


def test_atm_withdrawal_is_an_sms_with_no_payee():
    r = analyse(
        lines(
            "AD-SBIATM",
            "Rs.10,000.00 withdrawn at SBI ATM",
            "S1BW012345 from A/c XX4821 on",
            "18Dec26 07:55. Txn Ref",
            "435212345678. Avl Bal Rs 2,103.40.",
        )
    )
    assert r["kind"] == "sms_alert" and r["fields"]["payee"] is None
    assert val(r["fields"], "ts") == "2026-12-18T07:55:00+05:30"


def test_chat_amount_asked_is_not_a_payment():
    r = analyse(
        lines(
            "+91 91234 56780",
            "Sir your KYC is pending. Pay Rs 10",
            "verification fee to UPI ID",
            "kyc.update.help@axl and send the screenshot",
        )
    )
    assert r["kind"] == "chat_instruction" and r["status"] is None
    assert val(r["fields"], "amount_paise") is None and val(r["fields"], "payee") == "kyc.update.help@axl"


def test_chat_with_only_an_account_number():
    r = analyse(lines("Transfer the deposit to this account only.", "A/c No: 556677889900, IFSC: KKBK0000812"))
    assert r["kind"] == "chat_instruction" and val(r["fields"], "payee") == "acct:556677889900"


def test_an_amount_with_its_commas_read_as_dots_is_read_whole_and_flagged():
    # seen on the 4_messy_files blurred photo: 'Rs30.000.00' was read as Rs 30
    for text, paise in (("Rs30.000.00", 3000000), ("₹ 1.23.456.00", 12345600)):
        f = extract_fields(lines(text))
        assert val(f, "amount_paise") == paise and f["amount_paise"]["check"]
    assert val(extract_fields(lines("Rs 30,000.00")), "amount_paise") == 3000000      # the usual form is unchanged


def test_an_account_number_read_as_acc0unt_is_never_a_utr():
    # seen on the D1_CLEAN chat picture: the o read as a zero, the 0 of the IFSC as a letter O
    r = analyse(lines("Send the joining fee to this account only. Name:", "SYNTHETIC HOLDER ELEVEN",
                      "Acc0unt No: 999200000601", "IFSC: BARBORISHIK Bank of"))
    assert r["kind"] == "chat_instruction" and val(r["fields"], "utr") is None
    assert val(r["fields"], "payee") == "acct:999200000601"


def test_statement_list_gives_rows_not_fields():
    ws = [
        W("Account Statement", (10, 10, 300, 40), 0.99),
        W("-48,500.00", (500, 70, 700, 100), 0.99),
        W("UPI/DR/435281902847/RAVI", (10, 90, 400, 120), 0.99),
        W("-₹7,500", (500, 190, 700, 220), 0.9),
        W("Paid to Anil · UPI Ref 435230099881", (10, 210, 480, 240), 0.99),
    ]
    r = analyse(OcrResult(text="\n".join(w.text for w in ws), words=ws))
    assert r["kind"] == "transaction_list" and all(v is None for v in r["fields"].values())
    assert [(x["utr"], x["amount_paise"]) for x in r["rows"]] == [("435281902847", 4850000), ("435230099881", 750000)]
    assert all(x["check"] for x in r["rows"])


def test_currency_in_its_own_box():
    assert val(extract_fields(lines("RTGS Transfer Completed", "Rs", "6,00,000.00")), "amount_paise") == 60000000


def test_tilted_photo_keeps_label_and_value_on_one_row():
    # right side of each row sits 20 px higher (a 3-degree tilt): without the slope "To" would meet the next value
    label, value = W("To", (10, 100, 60, 125), 0.99), W("tarun.g@paytm", (400, 80, 600, 105), 0.99)
    label2, value2 = W("From", (10, 140, 80, 165), 0.99), W("HDFC Bank - XX5139", (400, 120, 600, 145), 0.99)
    order = [w.text for w in reading_order([label, value, label2, value2], slope=-0.04)]
    assert order == ["To", "tarun.g@paytm", "From", "HDFC Bank - XX5139"]


# ---- engines: PaddleOCR -> Tesseract -> nothing; a picture never stops the case (no OCR program needed)

import io  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402

import pytest  # noqa: E402
from PIL import Image  # noqa: E402

from sakshya_trail import ocr  # noqa: E402


def _png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (720, 400), "white").save(buf, "PNG")
    return buf.getvalue()


def _words(*line_texts):
    """What pytesseract.image_to_data gives: one entry per word, numbered by line."""
    d = {k: [] for k in ("text", "conf", "block_num", "par_num", "line_num", "left", "top", "width", "height")}
    for n, t in enumerate(line_texts):
        x = 20
        for w in t.split():
            for k, v in (
                ("text", w),
                ("conf", 91),
                ("block_num", 1),
                ("par_num", 1),
                ("line_num", n + 1),
                ("left", x),
                ("top", 30 + 50 * n),
                ("width", 12 * len(w)),
                ("height", 28),
            ):
                d[k].append(v)
            x += 12 * len(w) + 10
    return d


@pytest.fixture
def engines(monkeypatch, tmp_path):
    """Fresh engine state; PaddleOCR's models 'present' in a temp folder so only the package itself decides."""
    monkeypatch.setattr(ocr, "_engine", None)
    monkeypatch.setattr(ocr, "_paddle_broken", None)
    monkeypatch.setattr(ocr, "MODELS_DIR", tmp_path)
    for name in (ocr.DET_MODEL, ocr.REC_MODEL):
        (tmp_path / "official_models" / name).mkdir(parents=True)
        (tmp_path / "official_models" / name / "inference.yml").write_text("x")
    monkeypatch.setattr(ocr, "_tesseract_langs", lambda cmd: "eng")
    monkeypatch.setattr(
        ocr,
        "_tesseract_data",
        lambda img, lang: _words("Payment successful", "To ravi.k@okaxis", "UPI transaction ID 435281902847"),
    )
    return monkeypatch


def test_paddle_missing_uses_tesseract(engines):
    engines.setitem(sys.modules, "paddleocr", None)  # import paddleocr -> ImportError
    engines.setattr(ocr, "tesseract_cmd", lambda: "tesseract")
    res = ocr.read_and_analyse(_png())
    assert res["engine"] == "tesseract"
    assert res["fields"]["utr"]["value"] == "435281902847"
    assert res["fields"]["payee"]["value"] == "ravi.k@okaxis"
    assert res["fields"]["utr"]["provenance"]["method"] == "ocr_rules"
    assert res["fields"]["utr"]["provenance"]["model"].startswith("tesseract")
    assert "paddleocr" in res["engine_notes"][0] and res["checks"] == []
    assert ocr._paddle_broken  # not tried again for the next picture


def test_both_engines_missing_gives_a_check_not_a_crash(engines):
    engines.setitem(sys.modules, "paddleocr", None)
    engines.setattr(ocr, "tesseract_cmd", lambda: None)
    res = ocr.read_and_analyse(_png())
    assert res["engine"] is None
    assert all(v is None for v in res["fields"].values())
    assert [c["code"] for c in res["checks"]] == ["FILE_UNREADABLE"]
    assert "by hand" in res["checks"][0]["what_to_do"]
    assert ocr.read(_png()).words == []  # CONTRACTS ocr.read never raises either


def test_paddle_that_hangs_falls_back_to_tesseract(engines):
    class Slow:
        def predict(self, input):  # noqa: A002 - PaddleOCR's own argument name
            time.sleep(3)

    engines.setattr(ocr, "_engine", Slow())
    engines.setattr(ocr, "PADDLE_TIMEOUT_S", 0.2)
    engines.setattr(ocr, "tesseract_cmd", lambda: "tesseract")
    res = ocr.read_and_analyse(_png())
    assert res["engine"] == "tesseract"
    assert "no answer" in res["engine_notes"][0]


def test_tesseract_words_become_lines():
    ws = ocr.tesseract_lines(_words("UPI transaction ID 435281902847", "To ravi.k@okaxis"), scale=2.0)
    assert [w.text for w in ws] == ["UPI transaction ID 435281902847", "To ravi.k@okaxis"]
    assert ws[0].conf == 0.91 and ws[0].bbox[0] == 10  # boxes back in the original picture's pixels


def _boxes(*items):
    """OcrWords with their own boxes: (text, (x0, y0, x1, y1), conf)."""
    ws = [OcrWord(text=t, bbox=b, conf=c) for t, b, c in items]
    return OcrResult(text="\n".join(w.text for w in ws), words=ws)


def test_amount_from_overlapping_boxes_is_the_whole_amount():
    """C02 V2_fund_transfer.png: PaddleOCR gives "Rs 2" and "20,000.00" as two boxes that overlap sideways (the 2 is
    read twice). They are one reading of the same text: take the whole, well-grouped amount, never "Rs 2" and never
    the two joined (₹2,20,000)."""
    f = extract_fields(_boxes(("Rs 2", (116, 200, 253, 250), 0.792), ("20,000.00", (212, 198, 604, 252), 0.998),
                              ("Transferred to", (40, 300, 300, 330), 0.99)))
    assert val(f, "amount_paise") == 2_000_000
    assert val(f, "amount_paise") != 22_000_000


def test_short_currency_box_kept_when_nothing_overlaps_it():
    f = extract_fields(_boxes(("Rs 2", (116, 200, 253, 250), 0.95), ("20,000.00", (212, 400, 604, 450), 0.99)))
    assert val(f, "amount_paise") == 200


def test_two_whole_amounts_on_one_reading_that_disagree_give_no_amount():
    f = extract_fields(_boxes(("Rs 2", (116, 200, 253, 250), 0.79), ("20,000.00", (212, 198, 604, 252), 0.99),
                              ("25,000.00", (230, 199, 610, 251), 0.90)))
    assert val(f, "amount_paise") is None


def test_inr_inside_an_rtgs_utr_is_not_a_rupee_sign():
    """An RTGS UTR is the bank code + R + 17 characters: SBI's starts "SBINR", which holds "INR". That is not a
    currency mark, so its digits are never an amount; the amount is the one after the "Rs" box."""
    f = extract_fields(_boxes(("Rs", (61, 311, 184, 388), 0.85), ("7,250.00", (196, 307, 659, 393), 0.99),
                              ("UTR No", (63, 725, 169, 759), 0.96),
                              ("SBINR52026110330881234", (300, 730, 651, 757), 0.99)))
    assert val(f, "amount_paise") == 725_000


def test_a_upi_id_cut_off_at_the_edge_is_not_used():
    """Noisy case N02: 'alpha.81@okicic' (the picture cut the last 'i') was taken as the payee."""
    from sakshya_trail import ocr as o

    assert o.cut_handle("alpha.81@okicic") and o.cut_handle("rekha.6@okhdfcba") and o.cut_handle("a@payt")
    assert not o.cut_handle("alpha.81@okicici") and not o.cut_handle("x@ybl") and not o.cut_handle("x@newbankpay")
    assert not o.cut_handle("999200000201")


def _rows_at(*items):
    """OcrWords from (text, x0, y0, x1, y1) in the order the OCR gave them."""
    ws = [OcrWord(text=t, bbox=(x0, y0, x1, y1), conf=0.95) for t, x0, y0, x1, y1 in items]
    return OcrResult(text="\n".join(t for t, *_ in items), words=ws)


def test_a_masked_account_with_an_ellipsis_beside_its_label_is_read():
    """B13 (UV01 V3_photo.jpg): 'ICICIBank…4103' sits on the 'From' row but, the photo being tilted, OCR gave it
    just before its label; a single '…' (or '...') is a mask too."""
    f = extract_fields(_rows_at(("Payment successful", 100, 120, 400, 150), ("₹25,000", 120, 180, 380, 230),
                              ("Sent to", 40, 400, 120, 420), ("nine.79@ybl", 300, 400, 460, 420),
                              ("ICICIBank…4103", 300, 436, 470, 456), ("From", 40, 440, 90, 460),
                              ("UPI Ref No", 40, 480, 160, 500), ("434211000103", 300, 480, 470, 500)))
    assert val(f, "payer") == "…4103" or str(val(f, "payer")).endswith("4103")
    assert val(f, "payee") == "nine.79@ybl"
    g = extract_fields(lines("From", "HDFC Bank ...4821"))
    assert str(val(g, "payer")).endswith("4821")


def test_a_date_glued_to_its_time_never_gives_a_year_after_2100():
    """B14 (UV02 V3_neft_sms_2.jpg): the header '6Nov202610:41' was read as the year 2610."""
    f = extract_fields(lines("AD-SBISMS", "6Nov202610:41",
                             "Rs.5,000.00 debited from A/c XX1234 on 06-11-26 10:41 to A/c XX5678 by NEFT."))
    assert val(f, "ts") == "2026-11-06T10:41:00+05:30"
    assert val(extract_fields(lines("Paid on 12 Dec 2610")), "ts") is None       # outside 2000-2100: not a date


def test_a_neft_utr_after_ref_no_is_read():
    """B15: 'Ref No SBINN26310496291' (16 characters) was left unread."""
    f = extract_fields(lines("Rs.5,000.00 debited from A/c XX1234 to A/c XX5678 by NEFT. Ref No SBINN26310496291"))
    assert val(f, "utr") == "SBINN26310496291"


def test_a_rupee_sign_read_as_a_digit_is_not_taken_as_part_of_the_amount():
    """Tesseract, samples/phonepe_01.jpg: '₹48,500' came out as '748,500' (the ₹ read as 7) and was shown as
    Rs 7,48,500 unflagged. Indian apps group lakhs as 7,48,500; three digits before the thousands comma means the
    first digit is not part of the number: it is dropped and the value is flagged for the officer."""
    f = extract_fields(lines("Debited from", "State Bank of India - XX4821 748,500"))
    assert val(f, "amount_paise") == 4850000 and f["amount_paise"]["check"]
    f = extract_fields(lines("Debited from", "State Bank of India - XX4821 248,500.00"))
    assert val(f, "amount_paise") == 4850000 and f["amount_paise"]["check"]
    f = extract_fields(lines("Debited from", "State Bank of India - XX4821 7,48,500"))   # Indian grouping: as read
    assert val(f, "amount_paise") == 74850000 and not f["amount_paise"]["check"]
    f = extract_fields(lines("Debited from", "State Bank of India - XX4821 548,500"))    # not a ₹ look-alike
    assert val(f, "amount_paise") == 54850000 and f["amount_paise"]["check"]          # kept, but flagged


def test_a_round_amount_starting_2_or_7_is_never_read_as_zero():
    """Merge review, 22 Dec: '200,000' dropped its '2' as a misread ₹ and was read as Rs 0 (a wrong value). With the
    rest starting 0 it is not a ₹ look-alike: kept as read, and flagged (not Indian grouping)."""
    for text, paise in (("200,000", 20000000), ("700,000.00", 70000000)):
        f = extract_fields(lines("Debited from", f"State Bank of India - XX4821 {text}"))
        assert val(f, "amount_paise") == paise and f["amount_paise"]["check"]


def test_the_ocr_scorer_can_score_cases_kept_in_another_folder(tmp_path, monkeypatch):
    """B17: ocr_eval.py --case looked only in data/cases and data/truth/screens."""
    import importlib.util
    import json
    import sys
    from pathlib import Path

    code = Path(__file__).resolve().parents[1]
    spec = importlib.util.spec_from_file_location("ocr_eval", code / "data" / "ocr" / "ocr_eval.py")
    ev = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ev)
    seen = {}
    monkeypatch.setattr(ev, "main",
                        lambda filt, folder, engines, truth_file: seen.update(folder=folder, truth=truth_file))
    (tmp_path / "c" / "S01" / "screenshots").mkdir(parents=True)
    (tmp_path / "t" / "screens").mkdir(parents=True)
    (tmp_path / "t" / "screens" / "S01.json").write_text(json.dumps({"samples": []}), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["ocr_eval.py", "--case", "S01", "--cases-dir", str(tmp_path / "c"),
                                      "--truth-dir", str(tmp_path / "t")])
    src = (code / "data" / "ocr" / "ocr_eval.py").read_text(encoding="utf-8")
    exec(compile(src.split('if __name__ == "__main__":', 1)[1].replace("\n    ", "\n"), "cli", "exec"),
         {**vars(ev), "__name__": "cli", "sys": sys, "Path": Path})
    assert seen["folder"] == tmp_path / "c" / "S01" / "screenshots"
    assert seen["truth"] == tmp_path / "t" / "screens" / "S01.json"


def test_otp_banner_over_a_receipt_is_not_the_payment():
    """gptimg_hard/notification_overlap.jpg: an OTP notification over a Rs 6,400 receipt was read as Rs 500, an SMS."""
    r = lines(
        "Messages - VM-VEGABK: Your OTP for",
        "Rs 500 txn is 482913. Do not share.",
        "Tara Pay",
        "₹6,400",
        "Payment successful",
        "06 Dec 2026, 4:12 PM",
        "To: kiran.d72@okaxis",
        "From: Kosi Bank •••• 3378",
        "UPI Ref No: 434069128857",
    )
    out = analyse(r)
    assert out["kind"] == "payment_app"
    f = out["fields"]
    assert val(f, "amount_paise") == 640000
    assert val(f, "utr") == "434069128857"
    assert val(f, "payee") == "kiran.d72@okaxis"


def test_otp_sms_alone_gives_no_payment():
    f = extract_fields(lines("VM-VEGABK", "Your OTP is 482913 for Rs 2,500 txn. Do not share."))
    assert val(f, "amount_paise") is None
    assert val(f, "utr") is None


def test_never_share_otp_warning_keeps_the_sms():
    """A bank SMS that only warns about OTPs has no code: every line is still read."""
    f = extract_fields(
        lines(
            "Rs.25,000.00 debited from A/c XX5512 on 14-12-26 10:31 to VPA lokesh.p88@okicici.",
            "UPI Ref 436190827715. Never share your OTP.",
            "Avl Bal: 12500.00 - Kosi Bank",
        )
    )
    assert val(f, "amount_paise") == 2500000
    assert val(f, "utr") == "436190827715"
    assert val(f, "payer").endswith("XX5512")

