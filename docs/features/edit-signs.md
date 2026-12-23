# Signs of editing in the app

## What it does
Every screenshot the app reads is checked for signs of editing (`authentic.signs`, built and measured on 22 Dec). A
picture with one or more signs gets one check, `PICTURE_EDIT_SIGNS`, which is always a warning, even for a strong
sign:

> `<file>`: Signs of editing: reasons to look closer, not proof. N signs: (1) reason [weak] (2) ...

A sign is a reason for the officer to look closer. It does not prove that a picture was edited: a re-save, a photo of
a screen or the app's own design can leave the same traces. Each sign that has a place on the picture is a source of
the check, with its box, so "open the source" shows the place. The check sits on the picture's own file (Files and
Readings), like every reading check. It never changes a money figure: money is decided only from the bank's rows, and
a screenshot is only ever a claim.

On the website's reading panel:
- each sign's box is drawn over the picture as an ochre dashed box; pointing at it shows the reason;
- a Compare (ELA) button opens the picture beside its error level picture (`authentic.ela_picture`), with a note that
  ELA is a picture to look at, never proof.

## What is looked for
`code/sakshya_trail/authentic.py` computes three layers of signs. The thresholds are in `THRESHOLDS` (the 15 % height
tolerance of `glyph_mixed` is fixed in `glyph_measure`), tuned only on `synth/tampered/dev` and the clean sets.

| Layer | Rule | Strength | What it computes |
|---|---|---|---|
| L3a metadata | `c2pa_ai` | strong | a C2PA Content Credentials manifest says an AI image generator made the picture |
| | `c2pa_editor`, `c2pa_edited` | weak | the C2PA manifest names a photo editor, or records an edit |
| | `editor_software` | weak | EXIF Software, PNG text or XMP names a photo editor |
| | `png_jpeg_traces` | weak | a PNG holds JPEG compression traces (DCT lattice score at least 0.90, with at least 300 coefficients to judge) |
| L2 consistency | `clock_before_payment` | weak | the status-bar clock (top 6 % of the picture) is earlier than a payment shown as "today", by more than 2 minutes |
| | `weekday_mismatch` | strong | a weekday does not fit its date |
| | `amount_words_mismatch` | strong | the amount in words does not match the figures |
| | `utr_shape_rail` | weak | the UTR's shape does not fit the rail named (UPI/IMPS 12 digits, NEFT 16 characters, RTGS 22) |
| | `utr_length` | weak | on a UPI or IMPS screen, a reference of 11 or 13 digits beside a UTR, UPI Ref or RRN label |
| | `balance_arithmetic` | weak | the SMS "Avl bal" arithmetic between two messages of one account does not add up |
| L3b pixels | `box_background` | weak | the background inside the amount or UTR box differs in colour from every strip around it by an RGB distance over 12 |
| | `box_noise` | weak | the box background is over 3 times smoother than all around it (surroundings at least 2.5 grey levels of noise), or, in a PNG only, noisy while all around is flat |
| | `glyph_height` | weak | the value's median digit height differs from that of the capitals and digits of the same text style by more than 18 % (digits of at least 14 pixels, at least 3 glyphs on each side) |
| | `glyph_stroke` | weak | the value's stroke width is below 0.86 or above 1.30 times that of the other words on its line after any label |
| | `glyph_mixed` | weak | in a value of 4 or more digits, at least 2 digits and at least 25 % of them are odd: more than 15 % off the median height, or off the fitted top line or baseline by more than 20 % of a digit |

The L2 rules use only lines read with OCR confidence of at least 0.85. The L3b rules look only at the OCR boxes of the
amount and the UTR. Missing metadata is never a sign: most screenshots carry none, and any re-save strips it. ELA
(L3c) is a picture for the officer only, never a score and never a sign.

## Where the code is
- `code/sakshya_trail/claims.py`
  - `edit_signs(data, sha256, words, fields)`: runs `authentic.signs` in the main process and caches the result beside
    the OCR readings (`signs-<key>.json`). The key holds the picture's SHA-256, the OCR lines and fields it was given
    (without their provenance), `SIGNS_VERSION` (a hash of `authentic.py`) and `RULES_VERSION` (a hash of `ocr.py`).
    A cached OCR reading therefore gives the same signs as a fresh one, and a change to either file makes it look
    again. A failure is a note on the reading, never an error.
  - `read_screenshot()`: calls it once the reading is settled (PaddleOCR, or Tesseract when it took over), on OCR's
    own fields and never the second reader's, so the signs never depend on the optional local vision model
    (`vlm.py`). It keeps `extras["edit_signs"]` (a JSON list of `{layer, rule, reason, strength, bbox}`),
    `extras["edit_signs_seconds"]` (the time taken) and `extras["edit_signs_from_cache"]`, and raises the check
    (`_signs_check`).
- `code/web/server.py`
  - the reading panel (`_signs_view`): the boxed signs, the picture's size, and the ELA and plain picture addresses;
  - `GET /api/case/<id>/ela/<evidence>` (`ela_png`): the ELA picture as PNG. It sits behind the sign-in, the Host
    check and an Origin check, returns 404 for a file that is not a picture (or not in the case), and is built only
    from bytes that still hash as when the file was added.
- `code/web/static/app.js` (`signsPic`, `openEla`) and `site.css` (`.pic`, `.sign-box`, `.ela`): the boxes and the
  Compare dialog. The new texts are English only; they have no translation yet.
- `code/web/check_place.py`: unchanged. The check names the picture in its sources, so it shows on that file.
- No CONTRACTS change: `PICTURE_EDIT_SIGNS` is in v2.4 (see [data contracts](data-contracts.md)), and
  `ScreenReading.extras` is a text map, so the signs are kept there as JSON text.

## How it was tested
`code/tests/test_edit_signs.py` holds 7 tests, written before the code:
- an edited picture from `synth/tampered/dev` (UTR typed in another font) raises one warn check listing each reason,
  with its boxes as sources, and the reading's values are unchanged;
- its clean twin raises none;
- signs are looked for on a fresh reading and come back the same from the cache; a new `authentic.py` makes it look
  again; a strong sign is still a warning;
- a failure in the signs never stops the picture (a note, no check);
- a copy of `5_holds_and_links` with the two dev pictures added, read by the real OCR worker: the edited picture has
  the check with boxes on its own file, the clean one has none;
- the same case with the signs turned off: transfers, account splits (both rules), victim shares and notices are
  identical;
- the website: the reading panel has the boxes and size; Compare returns a PNG of the picture's size; 404 for a
  statement or an unknown id; 401 without a session; 403 from another Origin.

The fast tests need no OCR engine: `tests/fixtures/edit_signs_ocr.json` holds PaddleOCR's lines for the two pictures.

Existing tests run (relevant files only): `test_claims.py`, `test_claims_check2.py`, `test_check_place.py`,
`test_authentic.py`, `test_case5_holds_and_links.py`, `test_web.py`, `test_pipeline.py`, `test_web_languages.py`.

## Measured results (23 Dec)
Detector scores from `code/data/ocr/authentic_eval.py` (catch rate and false-flag rate together; sets under
`code/data/ocr/`):

| set | edited flagged (catch) | clean falsely flagged |
|---|---|---|
| synth/tampered/dev (tuning) | 25/132 (19%) | 0/72 |
| synth/tampered/unseen | 32/132 (24%) | 4/72 (5.6%) |
| gptimg_fakes | 3/7 (the 3 PNGs with C2PA) | none clean in the set |

The unseen numbers match those recorded on 22 Dec (32/132 and 4/72). The unseen sets had already been scored once on
22 Dec, so this rerun is a repeat, not a second unseen score. By edit method on unseen: other font 25/45, same font
4/45, copy-paste 3/42. The 4 false flags are one drawn SMS (clean PNG, JPEG, WhatsApp copy and the dark PNG) whose
status-bar clock is earlier than "Today 11:36 PM" (`clock_before_payment`).

Through the app (`claims.read_screenshot` fed the same OCR lines), the check is raised on exactly the pictures
`authentic.signs` flags (204/204 dev, 204/204 unseen, 7/7 gptimg_fakes), so the app's rates equal the table's.

Time per picture to look for signs (first time; later reads come from the cache): 0.02 to 0.54 s on the demo case
pictures (the larger PNGs about 0.4 to 0.5 s, the small JPEGs under 0.06 s); median 0.07 s on unseen and 0.09 s on
dev.

Demo cases 1 to 5 through the pipeline: no check on any picture of cases 1 to 4 (15 pictures at the time; case 1's
Hindi SMS was added later, see below). In case 5 only `V2_receipt_edited.png` raises it, with one weak `box_background`
sign on the amount, where the amount was painted over with a near-white patch. That is the case's expected result
(`data/truth/5_holds_and_links.expected_checks.json`, "possible"); its other three pictures raise none.

Independent re-check (23 Dec, own scratch runs folder and fresh OCR cache):
- relevant test files (listed under "How to run its tests") 132 passed, 1 skipped (Playwright not installed), 3
  second-reader tests deselected; full suite not run;
- case 5: exactly one check, on `screenshots/V2_receipt_edited.png`, warn, with source E05 (its SHA-256) and box
  [210, 310, 512, 397];
- signs worked out once per picture: 19 signs files for 19 pictures; 0.017 to 0.447 s per picture on first read; on
  415 eval pictures through the app path, median 0.074 s and max 0.871 s (measured while tests ran in parallel, so an
  upper figure);
- Compare endpoint: 200 PNG for the picture; 401 without a session, 403 from another Origin, 421 for another Host, 404
  for a statement, an unknown id or a missing id; a store built before this feature (no `edit_signs` extras) gives no
  error and no boxes;
- the box position from `app.js` `signsPic()` on case 5's panel data matches the bbox (left 29.17 %, top 21.53 %,
  width 41.94 %, height 6.04 %); a clean picture gives a plain picture with no boxes.

After integration with the other features (bank hold check, UTR claimed twice, cross-case links, account behaviour and
the Indian-language OCR), 23 Dec:
- Case 1 gained a Hindi SMS written in Devanagari digits (`V2_sms_hindi.png`). The digit-shape rules (`glyph_height`,
  `glyph_stroke`, `glyph_mixed`) compared those digits with Latin capitals and raised three weak signs on a genuine
  picture. Fix: `authentic.glyph_measure` now measures only the digits 0-9 and leaves a value written in Indian-script
  digits unmeasured; the OCR rules already flag such a value for the officer. After the fix case 1 has no editing sign
  again.
- tampered/dev on the integrated code: 28/132 edited flagged, 0/72 clean falsely flagged, the same with and without the
  fix (the set has no Indian-script digits). Before integration it was 25/132; the 3 more come from the integrated OCR
  changes, not from this feature. The unseen sets were not scored again (they are scored once).
- Relevant tests on the integrated code (the files listed below): 184 passed and 1 failed before the fix
  (`test_check_place`, case 1 above). After the fix, the files it touches (`test_authentic`, `test_edit_signs`,
  `test_check_place`, `test_case5_holds_and_links`, `test_app_screens`) gave 69 passed.

## Limits
- The detector catches about one edited picture in four, almost all of them edits typed in another font. An edit in
  the same font, or digits copied from the same picture, look like a genuine screen. The bank's rows
  (`CLAIM_MISMATCH`, `CLAIM_NOT_FOUND`) stay the main defence.
- About 1 clean picture in 18 on the unseen set is falsely flagged, all by the status-bar clock rule. The check says
  "not proof" and is a warning only.
- Sign boxes are in the coordinates OCR used (after EXIF rotation). The panel draws them on the picture as stored, as
  it already does for the boxes of the values read, so on a phone photo with an EXIF rotation they could appear out of
  place.
- ELA says little on a PNG straight from a phone, and every text edge lights up. It is shown only for the officer to
  look at.
- The new website texts are English in every language until translated.
- A value written in Indian-script digits gets no digit-shape check; only the background and consistency rules look
  at it.

## How to run its tests
From `code/` (with `PYTHONPATH=.` and `PYTHONUTF8=1`; the second-reader tests are left out):

```
python -m pytest -q -p no:cacheprovider tests/test_edit_signs.py tests/test_claims.py tests/test_claims_check2.py tests/test_check_place.py tests/test_authentic.py tests/test_web.py tests/test_web_languages.py tests/test_pipeline.py tests/test_case5_holds_and_links.py tests/test_claims_utr_twice.py tests/test_crosscase.py tests/test_app_screens.py -k "not vlm and not second_reader"
```

`tests/test_edit_signs.py` alone is the quick check. Its fast tests read `tests/fixtures/edit_signs_ocr.json`, so they
need no OCR engine; the case-copy test runs the real OCR worker. The detector's own numbers:
`python data/ocr/authentic_eval.py`.
