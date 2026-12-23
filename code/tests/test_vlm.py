"""The second reader (vlm.py): the model's values in OCR's shapes, the source rule, the merge, Ollama on this
computer only, the cache, fallbacks, and its place in claims.read_screenshot. No model and no Ollama are needed:
the HTTP call is replaced by a fake that answers like Ollama does."""

import json

import pytest
from test_claims import case_with, fake_ocr, png  # noqa: F401  (fake_ocr is a fixture used by name)

from sakshya_trail import vlm
from sakshya_trail.contracts import OcrWord

MODEL = "qwen3-vl:2b"


def words(*texts):
    return [OcrWord(text=t, bbox=(10, 40 * i, 300, 40 * i + 30), conf=0.95) for i, t in enumerate(texts)]


def f(value, line="x", check=False, conf=0.95):
    return {"value": value, "line": line, "bbox": [0, 0, 1, 1], "conf": conf, "rule": "ocr rule", "check": check}


def seen(**values):
    v = dict.fromkeys(vlm.KEYS, "")
    v.update(values)
    return vlm.Seen(v, MODEL, f"{MODEL} (abc), prompt {vlm.PROMPT_VERSION}")


# ---------------------------------------------------------------- the model's values in OCR's shapes
def test_printed_values_take_the_shapes_ocr_gives():
    v = {"utr": "4351 0000 0005", "amount": "Rs 15,000.00", "date_time": "14-Nov-2026 11:30:00",
         "payer": "XXXXXXX0102", "payee": "Geeta.K84 @okicici"}
    assert vlm.value_of("utr", v) == "435100000005"
    assert vlm.value_of("amount_paise", v) == 1500000
    assert vlm.value_of("ts", v) == "2026-11-14T11:30:00+05:30"
    assert vlm.value_of("payer", v) == "XX0102"
    assert vlm.value_of("payee", v) == "geeta.k84@okicici"


def test_a_name_a_short_reference_or_a_zero_amount_is_no_value():
    v = {"utr": "TXN12", "amount": "Rs 0", "date_time": "yesterday", "payer": "SYNTHETIC HOLDER TWO", "payee": ""}
    assert [vlm.value_of(k, v) for k in vlm.FIELDS] == [None] * 5


def test_parties_compare_by_their_visible_digits_or_upi_id():
    assert vlm.same("payer", "XX0102", "acct:0102") and vlm.same("payer", "XXXXXXX0102", "0102")
    assert not vlm.same("payer", "XX0102", "XX0103")
    assert vlm.same("payee", "One.59@ibl", "one.59@ibl") and not vlm.same("payee", "one.59@ibl", "one.5@ibl")


# ---------------------------------------------------------------- the source rule
def test_values_are_found_in_the_ocr_lines_they_came_from():
    ws = words("UPI Ref No: 4351 0000 0005", "₹15,000.00", "HDFCBank0102", "Dec15.2026·5:33AM")
    assert vlm.in_source("utr", "435100000005", ws) is ws[0]
    assert vlm.in_source("amount_paise", 1500000, ws) is ws[1]
    assert vlm.in_source("payer", "XX0102", ws) is ws[2]
    assert vlm.in_source("ts", "2026-12-15T05:33:00+05:30", ws) is ws[3]       # F4: a date ocr's rule misses


def test_a_value_that_is_not_in_the_text_is_not_found():
    ws = words("UPI Ref No: 435100000005", "₹15,000.00")
    assert vlm.in_source("amount_paise", 1600000, ws) is None
    assert vlm.in_source("ts", "2026-12-15T05:33:00+05:30", ws) is None
    assert vlm.in_source("utr", "4351000000", ws) is None                      # part of a longer number


def test_a_partys_digits_are_never_taken_from_the_utr_line():
    ws = words("UTR 435100000102", "Paid to one.59@ibl")
    assert vlm.in_source("payer", "XX0102", ws, utr="435100000102") is None


# ---------------------------------------------------------------- the merge
def test_two_readers_that_agree_clear_the_flag():
    fields = {"utr": f("435100000005"), "amount_paise": f(1500000, check=True), "payer": None, "payee": None,
              "ts": None}
    m = vlm.merge(fields, words("x"), seen(amount="₹15,000.00", utr="435100000005"), "payment_app")
    assert m.agreed == ["utr", "amount_paise"] and m.used
    amount = m.fields["amount_paise"]
    assert amount["check"] is False and "second reader read the same" in amount["rule"]


def test_readers_that_differ_keep_ocrs_value_flagged_with_both():
    m = vlm.merge({"amount_paise": f(1500000)}, words("x"), seen(amount="₹16,000.00"), "payment_app")
    assert m.fields["amount_paise"]["value"] == 1500000 and m.fields["amount_paise"]["check"] is True
    assert m.differ == {"amount_paise": (1500000, "₹16,000.00")} and not m.used


def test_a_value_only_the_model_read_is_used_only_when_it_is_in_the_ocr_text():
    ws = words("Payment successful", "From", "HDFCBank0102", "UPI Ref 435100000005")
    m = vlm.merge({"utr": f("435100000005"), "payer": None, "payee": None}, ws,
                  seen(utr="435100000005", payer="HDFC Bank XX0102", payee="eight.8@okaxis"), "payment_app")
    assert m.filled == ["payer"] and m.fields["payer"]["value"] == "XX0102"
    assert m.fields["payer"]["check"] is True and m.fields["payer"]["line"] == "HDFCBank0102"
    assert m.fields["payer"]["bbox"] == [10, 80, 300, 110]
    assert m.suggested == {"payee": "eight.8@okaxis"} and m.fields["payee"] is None


def test_from_a_chat_only_the_payee_is_taken():
    ws = words("send 20,000 to geeta.1@okicici now", "14 Nov 2026, 10:00 am")
    m = vlm.merge({"payee": None}, ws, seen(amount="20,000", payee="geeta.1@okicici", date_time="14 Nov 2026 10:00"),
                  "chat_instruction")
    assert m.filled == ["payee"] and set(m.dropped) == {"amount_paise", "ts"}


def test_one_party_is_never_put_on_both_sides():
    ws = words("To one.59@ibl", "UPI Ref 435100000005")
    m = vlm.merge({"payer": None, "payee": f("one.59@ibl")}, ws, seen(payer="one.59@ibl"), "payment_app")
    assert m.fields["payer"] is None and m.dropped == {"payer": "the same as the payee"} and not m.filled


def test_a_list_of_payments_and_an_empty_answer_change_nothing():
    fields = {"utr": None}
    assert vlm.merge(fields, words("x"), seen(utr="435100000005"), "transaction_list").fields == fields
    assert vlm.merge(fields, words("x"), vlm.Seen(None, note="off"), "payment_app").fields == fields


def test_the_second_reader_is_asked_only_when_ocr_missed_or_flagged_a_value():
    clean = {k: f("v") for k in vlm.FIELDS}
    assert not vlm.needed(clean, "payment_app")
    assert vlm.needed(dict(clean, payer=None), "payment_app")
    assert not vlm.needed(dict(clean, payee=None, ts=None), "sms_alert")       # often not shown: not worth a read
    assert vlm.needed(dict(clean, amount_paise=f(1, check=True)), "sms_alert")
    assert not vlm.needed({"payee": f("a@b")}, "chat_instruction") and not vlm.needed({}, "transaction_list")


# ---------------------------------------------------------------- Ollama on this computer only
class FakeOllama:
    """Answers /api/tags and /api/chat like Ollama; counts the chat calls."""

    def __init__(self, answer: str, digest="0635d9d857d4abcdef"):
        self.answer, self.digest, self.chats, self.hosts = answer, digest, 0, []

    def __call__(self, host, path, body=None, timeout=0):
        self.hosts.append(host)
        if path == "/api/tags":
            return {"models": [{"name": MODEL, "model": MODEL, "digest": self.digest}]}
        self.chats += 1
        assert body["options"]["temperature"] == 0 and body["format"] == vlm.SCHEMA and body["messages"][0]["images"]
        return {"message": {"role": "assistant", "content": self.answer, "thinking": "..."}, "done_reason": "stop"}


ANSWER = json.dumps({"utr": "435100000005", "amount": "₹15,000.00", "date_time": "", "payer": "", "payee": ""})


@pytest.fixture
def ollama(monkeypatch):
    fake = FakeOllama(ANSWER)
    monkeypatch.setenv("SAKSHYA_VLM", MODEL)
    monkeypatch.setattr(vlm, "_call", fake)
    return fake


def test_off_by_setting_and_never_another_computer(monkeypatch):
    assert "off" in vlm.ready()                                   # tests turn it off (conftest.py)
    monkeypatch.setenv("SAKSHYA_VLM", MODEL)
    monkeypatch.setenv("SAKSHYA_OLLAMA", "http://203.0.113.5:11434")
    assert "not this computer" in vlm.ready()
    with pytest.raises(ValueError):
        vlm._call("http://203.0.113.5:11434", "/api/tags")


def test_ollama_not_running_means_the_picture_is_read_as_before(monkeypatch):
    monkeypatch.setenv("SAKSHYA_VLM", MODEL)
    monkeypatch.setenv("SAKSHYA_OLLAMA", "http://127.0.0.1:9")    # nothing listens on the discard port
    s = vlm.read(b"png", "a" * 64)
    assert s.values is None and "not running" in s.note


def test_a_model_that_is_not_pulled_is_a_note(ollama, monkeypatch):
    monkeypatch.setenv("SAKSHYA_VLM", "qwen3-vl:8b")
    assert "not on this computer" in vlm.read(b"png", "a" * 64).note and ollama.chats == 0


def test_an_answer_is_read_once_and_then_comes_from_the_cache(ollama, tmp_path):
    first = vlm.read(b"png", "a" * 64, tmp_path)
    second = vlm.read(b"png", "a" * 64, tmp_path)
    assert first.values["utr"] == "435100000005" and not first.from_cache
    assert second.from_cache and second.values == first.values and ollama.chats == 1
    assert "0635d9d857d4" in first.label and first.cache_key == second.cache_key
    assert set(ollama.hosts) == {vlm.HOST_DEFAULT}


def test_a_thinking_models_text_before_its_json_is_skipped():
    assert vlm.parse_answer('<think>the amount is...</think>\n{"utr": "1", "amount": "2"}')["amount"] == "2"
    assert vlm.parse_answer("I cannot read this picture.") is None


def test_an_unfinished_answer_is_a_note_but_does_not_turn_the_reader_off(ollama):
    ollama.answer = "no json here"
    for sha in ("a", "b", "c"):
        assert "no usable answer" in vlm.read(b"png", sha * 64).note
    assert ollama.chats == 3


def test_an_answer_the_model_could_not_finish_is_cached_and_not_asked_for_again(ollama, tmp_path):
    """22 Dec check: D3's unreadable photo ran 61 s to the length limit on every fresh read. With temperature 0 and a
    fixed seed the same picture, model, prompt and options stop the same way, so that outcome is cached too."""
    ollama.answer = "the amount is probably"                       # stopped before its JSON
    first = vlm.read(b"png", "a" * 64, tmp_path)
    again = vlm.read(b"png", "a" * 64, tmp_path)
    assert first.values is None and "no usable answer" in first.note and not first.from_cache
    assert again.values is None and again.from_cache and "(cached)" in again.note and ollama.chats == 1
    assert vlm.ready() is None                                     # not a failure: the reader stays on


def test_a_time_out_is_not_cached_so_the_picture_is_asked_for_again(ollama, monkeypatch, tmp_path):
    def slow(host, path, body=None, timeout=0):
        if path == "/api/tags":
            return {"models": [{"name": MODEL, "digest": "0635d9d857d4"}]}
        raise TimeoutError("timed out")

    monkeypatch.setattr(vlm, "_call", slow)
    assert "TimeoutError" in vlm.read(b"png", "a" * 64, tmp_path).note
    monkeypatch.setattr(vlm, "_call", ollama)
    assert vlm.read(b"png", "a" * 64, tmp_path).values["utr"] == "435100000005" and ollama.chats == 1


def test_after_two_failed_calls_it_is_not_tried_again(ollama, monkeypatch):
    def broken(host, path, body=None, timeout=0):
        if path == "/api/tags":
            return {"models": [{"name": MODEL, "digest": "0635d9d857d4"}]}
        raise TimeoutError("timed out")

    monkeypatch.setattr(vlm, "_call", broken)
    assert "TimeoutError" in vlm.read(b"png", "a" * 64).note
    assert "TimeoutError" in vlm.read(b"png", "b" * 64).note
    assert "after 2 failed reads" in vlm.read(b"png", "c" * 64).note


def test_a_large_picture_is_scaled_down_before_it_is_sent():
    import io

    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (1080, 2400), "white").save(buf, "PNG")
    with Image.open(io.BytesIO(vlm._image(buf.getvalue()))) as im:
        assert max(im.size) == vlm.MAX_SIDE
    small = png(720, 1440)
    assert vlm._image(small) == small


# ---------------------------------------------------------------- inside claims.read_screenshot
def test_with_ollama_off_a_screenshot_is_read_exactly_as_before(tmp_path, fake_ocr):  # noqa: F811
    db = case_with(tmp_path, {"V1_receipt.png": png()})
    (claim,) = [o for o in db.all("observations") if o.kind == "claim"]
    assert claim.provenance.method == "ocr_rules" and "second_reader" not in claim.raw


def test_agreement_is_recorded_on_the_claim_with_the_models_provenance(
        tmp_path, fake_ocr, ollama, monkeypatch):  # noqa: F811
    monkeypatch.setattr(vlm, "needed", lambda fields, kind: True)
    ollama.answer = json.dumps({"utr": "435100000001", "amount": "₹20,000", "date_time": "", "payer": "",
                                "payee": "holder1@okaxis"})
    db = case_with(tmp_path, {"V1_receipt.png": png()})
    (claim,) = [o for o in db.all("observations") if o.kind == "claim"]
    (screen,) = db.all("screen_readings")
    assert claim.provenance.method == "local_model" and MODEL in claim.provenance.model
    assert vlm.PROMPT_VERSION in claim.provenance.prompt_version
    assert claim.raw["second_reader_agreed"] == "utr, amount_paise, payee"
    assert (claim.utr, claim.amount_paise) == ("435100000001", 2000000)
    assert any("second reader" in n and "agrees on utr" in n for n in screen.notes)


def test_the_website_tags_what_the_second_reader_read(tmp_path, fake_ocr, ollama, monkeypatch):  # noqa: F811
    """The website marks the second reader's part as the Streamlit app does: a value it filled is "AI" (to compare
    with the picture), never "OCR"; a value both read is "OCR+AI" (22 Dec integration check)."""
    from types import SimpleNamespace

    from web import server as web

    monkeypatch.setattr(vlm, "needed", lambda fields, kind: True)
    ollama.answer = json.dumps({"utr": "435100000001", "amount": "₹20,000", "date_time": "", "payer": "",
                                "payee": "holder1@okaxis"})
    db = case_with(tmp_path, {"V1_receipt.png": png()})
    (claim,) = [o for o in db.all("observations") if o.kind == "claim"]
    claim = claim.model_copy(update={"raw": dict(claim.raw, second_reader_agreed="utr, amount_paise",
                                                 second_reader_filled="payee")})
    v = SimpleNamespace(review=SimpleNamespace(items=[]), transfers=[], entities={})
    marks = {f["label"]: (f["mark"] or {}).get("w") for f in web._claim(v, None, claim, {})["fields"]}
    low = {f["label"] for f in web._claim(v, None, claim, {})["fields"] if f["low"]}
    assert marks["UTR"] == "OCR+AI" and marks["Amount"] == "OCR+AI" and marks["Paid to"] == "AI"
    assert "Paid to" in low


def test_the_readings_screen_tags_what_the_second_reader_read(tmp_path, fake_ocr, ollama, monkeypatch):  # noqa: F811
    """The officer sees which values the local model read the same (OCR+AI) and which it filled (AI, to compare with
    the picture); the tags are short so a narrow column keeps them whole (22 Dec check: "Second reader" was cut)."""
    from pathlib import Path

    from streamlit.testing.v1 import AppTest

    from sakshya_trail import ocr

    code = Path(__file__).resolve().parents[1]
    folder = tmp_path / "cases" / "CX"
    (folder / "screenshots").mkdir(parents=True)
    (folder / "screenshots" / "V1_receipt.png").write_bytes(png())
    c01 = code / "data" / "extra_reference" / "cases" / "C01"
    meta = json.loads((c01 / "case_meta.json").read_text(encoding="utf-8"))
    (folder / "case_meta.json").write_text(json.dumps(dict(meta, case_id="CX")), encoding="utf-8")
    monkeypatch.setenv("SAKSHYA_CASES", str(tmp_path / "cases"))
    monkeypatch.setenv("SAKSHYA_RUNS", str(tmp_path / "runs"))
    analyse = ocr.analyse

    def payer_missed(result, prov):                                # OCR misses the payer the picture shows
        out = analyse(result, prov)
        out["fields"] = dict(out["fields"], payer=None)
        return out

    monkeypatch.setattr(ocr, "analyse", payer_missed)
    ollama.answer = json.dumps({"utr": "435100000001", "amount": "₹20,000", "date_time": "", "payer": "victim1@oksbi",
                                "payee": "holder1@okaxis"})
    at = AppTest.from_file(str(code / "app" / "main.py"), default_timeout=120)
    at.run()
    at.selectbox(key="case_pick").set_value("CX").run()
    at.session_state["step"] = "readings"
    at.run()
    assert not at.exception, at.exception
    page = " ".join(str(h.value) for h in at.get("html"))
    assert f"then by a second reader, the local AI model {MODEL}" in page
    assert page.count(">OCR+AI</span>") == 3                     # UTR, amount and payee: both read the same
    assert ">AI</span>" in page and "found in this line of the OCR text" in page    # the payer, filled
    assert "2 readers" not in page and "Second reader<" not in page and ollama.chats == 1


def test_a_value_not_in_the_picture_text_is_only_a_suggestion(tmp_path, fake_ocr, ollama):  # noqa: F811
    ollama.answer = json.dumps({"utr": "", "amount": "₹9,999", "date_time": "", "payer": "",
                                "payee": "holder9@okaxis"})
    db = case_with(tmp_path, {"timeonly.png": png()})                # a chat with a date and time only
    assert not [o for o in db.all("observations") if o.kind == "claim"]
    (check,) = [k for k in db.all("checks") if k.code == "AI_VALUE_NOT_IN_SOURCE"]
    assert "holder9@okaxis" in check.message and "not used" in check.message and ollama.chats == 1
