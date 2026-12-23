# Signs of editing in the app

## What it does
Every screenshot the app reads is now checked for signs of editing (`authentic.signs`, built and measured on 22 Dec). A picture with one or more signs gets one check, `PICTURE_EDIT_SIGNS`, always a warning (a strong sign too):

> `<file>`: Signs of editing: reasons to look closer, not proof. N signs: (1) reason [weak] (2) ...

Each sign with a place on the picture is a source of the check, with its box, so "open the source" shows the place. The check sits on the picture's own file (Files and Readings), like every reading check. It never changes a money figure: money is decided only from the bank's rows, and a screenshot is only ever a claim.

On the website's reading panel:
- each sign's box is drawn over the picture as an ochre dashed box; pointing at it shows the reason;
- a **Compare (ELA)** button opens the picture beside its error level picture (`authentic.ela_picture`), with a note that ELA is a picture to look at, never proof.

## Where the code is
- `code/sakshya_trail/claims.py`
  - `edit_signs(data, sha256, words, fields)`: runs `authentic.signs` in the main process and caches the result beside the OCR readings (`signs-<key>.json`). The key holds the picture's sha256, the OCR lines and fields it was given (without their provenance), and `SIGNS_VERSION` (hash of `authentic.py`) and `RULES_VERSION` (hash of `ocr.py`). So a cached OCR reading gives the same signs as a fresh one, and a change to either file looks again. A failure is a note on the reading, never an error.
  - `read_screenshot()`: calls it after the reading is settled (PaddleOCR, or Tesseract when it took over), on OCR's own fields, never the second reader's, so the signs never depend on the AI model. Keeps `extras["edit_signs"]` (JSON list of `{layer, rule, reason, strength, bbox}`), `extras["edit_signs_seconds"]` (time to work them out) and `extras["edit_signs_from_cache"]`, and raises the check (`_signs_check`).
- `code/web/server.py`
  - the reading panel (`_signs_view`): boxed signs, the picture's size, the ELA and plain picture addresses;
  - `GET /api/case/<id>/ela/<evidence>` (`ela_png`): the ELA picture as PNG. Behind the sign-in, the Host check and an Origin check; 404 for a file that is not a picture (or not in the case); only from bytes that still hash as when the file was added.
- `code/web/static/app.js` (`signsPic`, `openEla`) and `site.css` (`.pic`, `.sign-box`, `.ela`): the boxes and the Compare dialog. The texts are new English texts; they have no translation yet.
- `code/web/check_place.py`: unchanged. The check names the picture in its sources, so it shows on that file.
- No CONTRACTS change: `PICTURE_EDIT_SIGNS` is in v2.4 (see [data contracts](data-contracts.md)); `ScreenReading.extras` is a text map, so the signs are kept there as JSON text.

## How it was tested
`code/tests/test_edit_signs.py` (written before the code; 7 tests):
- an edited picture of `synth/tampered/dev` (UTR typed in another font) raises one warn check listing each reason, with its boxes as sources; the reading's values are unchanged;
- its clean twin raises none;
- signs are looked for on a fresh reading and come back the same from the cache; a new `authentic.py` looks again; a strong sign is still a warning;
- a failure in the signs never stops the picture (a note, no check);
- a copy of `5_holds_and_links` with the two dev pictures added, read by the real OCR worker: the edited picture has the check with boxes on its own file, the clean one none;
- the same case with the signs turned off: transfers, account splits (both rules), victim shares and notices are identical;
- the website: the reading panel has the boxes and size; Compare returns a PNG of the picture's size; 404 for a statement or an unknown id; 401 without a session; 403 from another Origin.

The fast tests need no OCR engine: `tests/fixtures/edit_signs_ocr.json` holds PaddleOCR's lines for the two pictures.

Existing tests run (relevant files only): `test_claims.py`, `test_claims_check2.py`, `test_check_place.py`, `test_authentic.py`, `test_case5_holds_and_links.py`, `test_web.py`, `test_pipeline.py`, `test_web_languages.py`.

## Measured results (23 Dec)
Detector, `code/data/ocr/authentic_eval.py` (catch rate and false-flag rate together):

| set | edited flagged (catch) | clean falsely flagged |
|---|---|---|
| synth/tampered/dev (tuning) | 25/132 (19%) | 0/72 |
| synth/tampered/unseen | 32/132 (24%) | 4/72 (5.6%) |
| gptimg_fakes | 3/7 (the 3 PNGs with C2PA) | none clean in the set |

The unseen numbers are the same as documented on 22 Dec (32/132 and 4/72). The unseen sets had already been scored once on 22 Dec, so this rerun is a repeat, not a second unseen score. By method on unseen: other font 25/45, same font 4/45, copy-paste 3/42. The 4 false flags are one drawn SMS (clean PNG, JPEG, WhatsApp copy and the dark PNG) whose status-bar clock is earlier than "Today 11:36 PM" (`clock_before_payment`).

Through the app (`claims.read_screenshot` fed the same OCR lines): the check is raised on exactly the pictures `authentic.signs` flags (204/204 dev, 204/204 unseen, 7/7 gptimg_fakes), so the app's rates are the same as the table.

Time per picture to look for signs (first time; later reads take it from the cache): 0.02 to 0.54 s on the demo case pictures (the larger PNGs about 0.4 to 0.5 s, the small JPEGs under 0.06 s); median 0.07 s and 0.09 s on unseen and dev.

Demo cases 1 to 5 through the pipeline: no check on any picture of cases 1 to 4 (15 pictures). In case 5 only `V2_receipt_edited.png` raises it (one weak `box_background` sign on the amount: the amount was painted over with a near-white patch). That is the case's expected result (`data/truth/5_holds_and_links.expected_checks.json`, "possible"); its other three pictures raise none.

Independent re-check (23 Dec, own scratch runs folder and fresh OCR cache):
- relevant test files (below) 132 passed, 1 skipped (Playwright not installed), 3 second-reader tests deselected; full suite not run;
- case 5: exactly one check, on `screenshots/V2_receipt_edited.png`, warn, with source E05 (its sha256) and box [210, 310, 512, 397];
- signs worked out once per picture: 19 signs files for 19 pictures; 0.017 to 0.447 s per picture on first read; on 415 eval pictures through the app path median 0.074 s, max 0.871 s (measured while tests ran in parallel, so an upper figure);
- Compare endpoint: 200 PNG for the picture; 401 without a session, 403 from another Origin, 421 for another Host, 404 for a statement, an unknown id or a missing id; a store built before this feature (no `edit_signs` extras) gives no error and no boxes;
- the box position from `app.js` `signsPic()` on case 5's panel data matches the bbox (left 29.17 %, top 21.53 %, width 41.94 %, height 6.04 %); a clean picture gives a plain picture with no boxes.

After integration with the other features (bank hold check, UTR claimed twice, cross-case links, account behaviour and the Indian-language OCR), 23 Dec:
- case 1 gained a Hindi SMS written in Hindi digits (`V2_sms_hindi.png`). The digit-shape rules (glyph height, stroke, mixed) compared those digits with Latin capitals and raised three weak signs on a genuine picture. Fix: `authentic.glyph_measure` now measures only 0-9 digits and leaves a value written in Indian-script digits unmeasured (that value is already always flagged for the officer by the OCR rules). After the fix case 1 has no editing sign again;
- tampered/dev on the integrated code: 28/132 edited flagged, 0/72 clean falsely flagged, the same with and without the fix (the set has no Indian-script digits). Before integration it was 25/132; the 3 more come from the integrated OCR changes, not from this feature. The unseen sets were not scored again (they are scored once);
- relevant tests on the integrated code: listed below, 184 passed and 1 failed before the fix (`test_check_place`, case 1 above); after the fix the files the fix touches (`test_authentic`, `test_edit_signs`, `test_check_place`, `test_case5_holds_and_links`, `test_app_screens`) 69 passed.

## Limits
- The detector catches about one edited picture in four, and almost only edits typed in another font. An edit in the same font, or digits copied from the same picture, look like a genuine screen. The bank's rows (CLAIM_MISMATCH, CLAIM_NOT_FOUND) stay the main defence.
- About 1 clean picture in 18 on the unseen set is falsely flagged, all by the status-bar clock rule. The check says "not proof" and is a warning only.
- Sign boxes are in the coordinates OCR used (after EXIF rotation); the panel draws them on the picture as stored, as it already does for the boxes of the values read. A phone photo with an EXIF rotation could show them out of place.
- ELA says little on a PNG straight from a phone, and every text edge lights up. It is shown only for the officer to look at.
- The new website texts are English in every language until translated.
- A value written in Indian-script digits gets no digit-shape check (only the background and consistency rules look at it).

## How to run its tests
From `code/` (PYTHONPATH=. PYTHONUTF8=1; the second-reader tests are left out):

```
python -m pytest -q -p no:cacheprovider tests/test_edit_signs.py tests/test_claims.py tests/test_claims_check2.py tests/test_check_place.py tests/test_authentic.py tests/test_web.py tests/test_web_languages.py tests/test_pipeline.py tests/test_case5_holds_and_links.py tests/test_claims_utr_twice.py tests/test_crosscase.py tests/test_app_screens.py -k "not vlm and not second_reader"
```

`tests/test_edit_signs.py` alone is the quick check (its fast tests read `tests/fixtures/edit_signs_ocr.json`, so they need no OCR engine; the case-copy test runs the real OCR worker). The detector's own numbers: `python data/ocr/authentic_eval.py`.
