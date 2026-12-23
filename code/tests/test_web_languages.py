"""The website in Indian languages (web/static/i18n.js, web/static/lang/*.json): Hindi, Bengali, Marathi and Telugu.

Catalog checks (no browser): every language has the same English keys; each translation keeps its {0} placeholders,
its numbers in Western digits and the terms that stay as written (FIR, UTR, sha256...); the picker offers exactly the
languages that have a catalog; index.html loads i18n.js before app.js and has the picker in both top-right corners.

Browser check (Playwright, skipped when it is not installed): on the real page, picking Hindi changes the page's
words but never a value (the FIR number, the officer's name), the choice is kept for the next visit, and picking
English again gives back the exact English page.

Run: pytest -q tests/test_web_languages.py
"""

import json
import re
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from web import auth
from web import server as web

STATIC = Path(__file__).resolve().parents[1] / "web" / "static"
LANGS = ("hi", "bn", "mr", "te")
SCRIPT = {"hi": "\u0900-\u097F", "mr": "\u0900-\u097F", "bn": "\u0980-\u09FF", "te": "\u0C00-\u0C7F"}
KEEP = ("FIR", "UTR", "NCRP", "SOP", "BNSS", "SHA-256", "sha256", "OCR", "UPI", "₹", "Sakshya-Trail", "[verify]")


def catalog(code: str) -> dict:
    return {k: v for k, v in json.loads((STATIC / "lang" / f"{code}.json").read_text(encoding="utf-8")).items()
            if not k.startswith("_")}


def test_every_language_has_the_same_english_keys():
    keys = {code: set(catalog(code)) for code in LANGS}
    first = keys[LANGS[0]]
    assert len(first) > 500
    for code in LANGS[1:]:
        assert keys[code] == first, f"{code}: {sorted(keys[code] ^ first)[:5]}"


@pytest.mark.parametrize("code", LANGS)
def test_a_translation_keeps_every_value_slot_number_and_fixed_term(code):
    for en, to in catalog(code).items():
        assert to.strip(), en
        assert sorted(re.findall(r"\{\d+\}", en)) == sorted(re.findall(r"\{\d+\}", to)), (en, to)
        for digits in re.findall(r"\d+", re.sub(r"\{\d+\}", "", en)):
            assert digits in re.sub(r"\{\d+\}", "", to), (en, to)          # Western digits, never another script's
        for term in KEEP:
            if re.search(rf"(?<![A-Za-z]){re.escape(term)}(?![A-Za-z])", en):
                assert term in to, (term, en, to)
    words = [to for en, to in catalog(code).items() if re.search("[a-z]{3}", re.sub(r"\{\d+\}", "", en))]
    in_script = [to for to in words if re.search(f"[{SCRIPT[code]}]", to)]
    assert len(in_script) > 0.9 * len(words)                                # the catalog is in its own script


def test_the_picker_offers_exactly_the_languages_with_a_catalog():
    js = (STATIC / "i18n.js").read_text(encoding="utf-8")
    offered = re.findall(r'\["([a-z]{2})", "[^"]+"\]', js)
    assert offered == ["en", *LANGS]
    assert sorted(p.stem for p in (STATIC / "lang").glob("*.json")) == sorted(LANGS)
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    assert page.index('src="/i18n.js"') < page.index('src="/app.js"')
    assert page.count("data-lang-pick") == 2                       # the sign-in page and the top bar


# ------------------------------------------------------------------ in a browser
CASES = Path(__file__).resolve().parents[1] / "data" / "extra_reference" / "cases"
ID, PASSWORD, NAME = "TEST-0002", "test-password-2", "Inspector Language Test"


@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.setenv("SAKSHYA_CASES", str(CASES))
    monkeypatch.setenv("SAKSHYA_RUNS", str(tmp_path / "runs"))
    monkeypatch.setenv("SAKSHYA_OFFICERS", str(tmp_path / "officers.json"))
    auth.add(ID, NAME, "Test station", PASSWORD)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://localhost:{srv.server_address[1]}"
    srv.shutdown()
    srv.server_close()


def test_the_catalog_is_served_as_utf8_json(site):
    import urllib.request
    with urllib.request.urlopen(site + "/lang/hi.json", timeout=30) as r:
        assert r.headers["Content-Type"] == "application/json; charset=utf-8"
        assert json.loads(r.read().decode("utf-8")) == json.loads((STATIC / "lang" / "hi.json").read_text("utf-8"))


def test_hindi_changes_the_words_never_the_values_and_english_comes_back_exactly(site):
    pw = pytest.importorskip("playwright.sync_api", reason="Playwright is not installed in this Python")
    with pw.sync_playwright() as p:
        try:
            browser = p.chromium.launch()
        except Exception as e:  # noqa: BLE001 - no browser downloaded for Playwright
            pytest.skip(f"no Chromium for Playwright: {e}")
        page = browser.new_page()
        page.goto(site + "/")
        page.wait_for_selector("#signin:not([hidden])")
        hi = catalog("hi")
        corner = page.locator("#signin select[data-lang-pick]")
        assert corner.input_value() == "en"
        corner.select_option("hi")
        page.wait_for_function("document.documentElement.lang === 'hi'")
        assert page.locator("#signin-h").inner_text() == hi["Sign in"]

        page.fill("input[name=id]", ID)
        page.fill("input[name=password]", PASSWORD)
        page.locator("#signin-form button[type=submit]").click()
        page.wait_for_selector("#case-list li")
        assert page.locator("#who-name").inner_text() == NAME              # a name is a value: never translated
        assert page.locator("#signout").inner_text() == hi["Sign out"]
        assert page.locator("#new-case").inner_text() == hi["Open a new case"]
        fir = page.locator(".c-fir").first.inner_text()
        assert re.fullmatch(r"FIR \d+/\d{4}", fir)                          # the FIR number as written
        assert page.evaluate("I18N.missing().filter(t => /^(Your cases|Sign out|All open)$/.test(t))") == []
        top = page.locator("header select[data-lang-pick]")
        assert top.input_value() == "hi"                                     # both pickers show the choice

        page.reload()                                                        # kept for the next visit
        page.wait_for_selector("#case-list li")
        page.wait_for_function("document.documentElement.lang === 'hi'")
        assert page.locator("#signout").inner_text() == hi["Sign out"]

        page.locator("header select[data-lang-pick]").select_option("en")
        page.wait_for_function("document.documentElement.lang === 'en'")
        assert page.locator("#signout").inner_text() == "Sign out"
        assert page.locator("#new-case").inner_text() == "Open a new case"
        assert page.locator(".desk-head h1").inner_text() == "Your cases"
        assert page.locator(".c-fir").first.inner_text() == fir
        browser.close()
