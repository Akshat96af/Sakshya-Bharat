# Any file type, read as its category

## What it does
The officer (or the case folder) says what a file is: a bank statement, an NCRP complaint, a trail report or a payment
screenshot. That category now decides how the file is read, whatever its type. A statement can be a CSV, an Excel
sheet (new or old), a LibreOffice sheet, a web page saved from net banking, a Word file, a plain text file, a PDF or a
photo of the printed statement (an iPhone HEIC photo too). A complaint, a trail report and a screenshot likewise.

Before this, each category took only some types: a statement only PDF, CSV, XLSX, XLSM (a picture or an `.xls` was an
error); a complaint only PDF ("not read yet"); a trail report only CSV or XLSX ("add the report as XLSX"); a screenshot
only a picture. Sorting looked at the file's content alone, never at the sub-folder it was in.

Every value still comes from the file by fixed rules (no language model). The same column rules, balance chain and
checks run whatever the type. A value that cannot be read stays unread (the row is not used, with a check naming it);
it is never filled in. Every row keeps its source: the file, its sha256, and the sheet and row, or the page, line and
box it was printed on.

## Where the code is
- `code/sakshya_trail/anyfile.py` (new): any readable file in the two shapes the readers take.
  - `sheets(data, suffix)`: rows. CSV, TSV, XLSX, XLSM, XLS, ODS give their sheets (`tables.load_bytes`). A Word
    (DOCX, ODT), web (HTML), RTF or text file gives one sheet: each line of text a row (split at tabs or wide gaps, or
    "Label : value" into two cells), each table row a row of its cells, numbered from the top of the document.
    A text file whose lines are split by tabs, bars, semicolons or commas has those lines split (commas inside numbers
    such as `1,23,456.78` do not count). Web pages: the innermost tables hold the data; an outer layout table gives its
    cells as one tab-split line. `None` for a PDF or a picture.
  - `doc(data, suffix, sha256)`: printed lines of positioned words (`pdfread.Doc`). A PDF as `pdfread.load` reads it.
    A picture is read by the same OCR path as a scanned PDF page (`pdfread.ocr_picture`: PaddleOCR, then Tesseract,
    cached by sha256), each word with its box in the picture's pixels and its confidence. Any other file is laid out as
    fixed-width text (6 points a character, 12 a line, 200 lines a page), so `pdfread.lines`, `cells` and `table` work
    on it unchanged: a text file keeps its own spacing; a table is laid out in columns wide enough that each value lies
    under its own header.
  - `real_suffix(data, suffix)`: what the bytes really are. A bank's "statement.xls" that is a web page is read as a web
    page; an XLSX named `.xls` as an XLSX; a PDF or a picture under another name as what it is.
  - `picture_png(data)`: a picture the OCR worker does not open itself (HEIC, HEIF) as an upright PNG.
  - `page_pictures(data)`: the first 10 pages of a PDF drawn as pictures (a screenshot kept as a PDF).
- `code/sakshya_trail/tables.py`: `TABLE_SUFFIXES = formats.SHEETS`. New readers: TSV; old Excel XLS (xlrd, with the
  cells' shown formats, so a date without a time is a date and an account number shown with leading zeros keeps them);
  ODS (its `content.xml`, standard library XML; repeated empty rows and cells are never expanded). A CSV split by
  semicolons is read with semicolons; an `.xls` that is really tab-separated text is read as text.
- `code/sakshya_trail/read.py`
  - `_Reading.by_kind(ev, data, suffix)`: the dispatch. The category is `Evidence.kind`, also when the officer changed it.
  - Statement: a table file's rows; a document's rows when they hold the statement's columns, else its printed lines; a
    PDF or a picture's printed lines (`pdf_statement(ev, data, doc)`). A text file that is a line-printer print goes to
    the printout reader first (`printout.table`).
  - Complaint: rows of a table (`sheet_complaint`) or printed lines of any file (`complaint(ev, data, doc)`).
  - Trail report: rows (`trail_report`, a sheet holding both tables is cut at each header) or printed lines
    (`doc_trail_report`: the victims' table and the actions table found anywhere, each cut into its own columns).
  - Screenshot: a picture (HEIC made PNG first), or each page of a PDF drawn as a picture (`_pdf_screenshot`); the
    claims' sources name the page, with boxes in PDF points. A file of another type kept as a screenshot gives
    `UNKNOWN_LAYOUT` with the reason.
  - New layouts: `known:text_columns` (a Word, web or text file read from its printed lines), `known:picture_ocr_columns`
    (a photo read by OCR).
- `code/sakshya_trail/sort.py`: `kind_of(path, rel)`. The case sub-folder decides first (`formats.kind_of_folder`:
  `statements/`, `complaints/`, `trail_report/`, `screenshots/`, at any folder level), confidence 0.95, for any readable
  type. A file that cannot be read at all keeps what its content says: empty, damaged (it cannot be opened) or locked
  with a password, each with its own check. Outside those folders the content decides, now for every type: a table or
  document with statement columns is a statement, with the actions columns a trail report, with a complaint's payment
  columns and an acknowledgement number a complaint; a printed text file is read as a PDF would be. A picture outside
  the folders is still a screenshot (no OCR at sorting). The log line says how many files their folder sorted.
- `code/sakshya_trail/pdfread.py`: `ocr_picture` and `picture_file` (the scanned-page OCR path, now shared with
  pictures); `Doc.origin` (`pdf`, `picture` or `text`); a "Layer : n" line is never joined to the row above it.
- `code/sakshya_trail/claims.py`: `read_screenshot(..., picture=, tag=)` reads a drawn picture while the sources stay
  the file's own (evidence id, sha256).
- `code/tests/test_any_format.py` (new) and `code/tests/fixtures/any_format/*.xls`, made once by
  `code/data/build_any_format_fixtures.py` (xlwt in a scratch folder; this project installs no XLS writer).

## What each type becomes, per category

| Type | Statement | Complaint | Trail report | Screenshot |
|---|---|---|---|---|
| CSV, TSV, XLSX, XLSM, XLS, ODS | rows (sheet, row) | rows (sheet, row) | rows; both tables in one sheet are cut apart | `UNKNOWN_LAYOUT`: not a picture |
| DOCX, ODT, HTML, RTF, TXT | rows if they hold the columns, else printed lines; a line-printer text first to the printout reader | rows if they hold the payment table, else printed lines | rows if they hold a table, else printed lines | `UNKNOWN_LAYOUT`: not a picture |
| PDF (text or scanned) | printed lines (unchanged) | printed lines (unchanged) | printed lines (new) | each page drawn as a picture (new) |
| PNG, JPEG, WebP, BMP, GIF, TIFF, HEIC, HEIF | printed lines by OCR | printed lines by OCR | printed lines by OCR | the picture (HEIC made PNG) |
| EML, MSG, ZIP, 7Z | taken apart at upload (see [archives-uploads.md](archives-uploads.md)); the container itself is `other` | | | |
| video, audio, RAR, old DOC, XLSB, programs | refused at upload with the reason (`formats.refusal`) | | | |

## Limits
- A file over 50 MB is not read (`tables.MAX_BYTES`, as before); a zipped document may not unpack to more than 512 MB,
  nor its text XML to more than 64 MB.
- Pictures: over 40 megapixels a picture is a page not read, with the reason; over 20 megapixels it is scaled down for
  OCR and its boxes scaled back. A multi-page TIFF gives a page per frame, at most 20 frames read by OCR.
- A PDF kept as a screenshot: its first 10 pages are read.
- A text layout: at most `pdfread.MAX_PAGES` pages of 200 lines.
- Pictures are sorted as screenshots unless their folder says otherwise: a photo of a statement outside `statements/`
  must have its kind set by the officer.
- The screenshot readings (`ScreenReading.lines`) of a PDF page keep their boxes in the drawn picture's pixels; the
  claims' sources are in PDF points.
- Fixed 23 Dec: a payment read from a file kept as a screenshot must be confirmed before the trail opens
  whatever its type (`review.Item.screenshot`, from the evidence kind; it went by the file name, so a PDF screenshot
  opened the trail unchecked). The reading panel shows a HEIC screenshot upright and a PDF screenshot as its page
  drawn, with the boxes read (`web.server.picture_png`; it refused both). A printed trail-report PDF outside
  `trail_report/` is told by its action table (`sort._report`, checked before the complaint: a trail report prints
  the victims' payments and the acknowledgement number too, so it was sorted as an NCRP complaint).

## Measured results
Measured on 23 Dec on this PC, by running each file through the whole pipeline (intake, sorting, reading) in a case
folder of its own and comparing every value with the same document's original reading (the CSV statement, the PDF
complaint, the XLSX trail report, the PNG screenshot). "Values" are the fields compared per row: statement direction,
amount, date and time, UTR, balance; complaint UTR, amount, date and time, payer account, acknowledgement number;
trail-report kind, layer, payer, payee, UTR, amount, time, exit, disputed amount; screenshot UTR, amount, time, payer,
payee. The pictures are clean pages drawn at 200 dpi (and the PNG screenshot of case 1), not photos taken with a
phone: blur, skew and glare are not measured here, so these numbers are not a claim about phone photos.

| Category, document | Type | Rows | Values the same | Unread | Different | Seconds |
|---|---|---|---|---|---|---|
| Statement M2 Canara (1_simple), 4 rows | CSV, TSV, XLSX, XLS, ODS, HTML, DOCX, ODT, RTF, fixed-width TXT, bar TXT, text PDF | 4/4 each | 19/19 each | 0 | 0 | 0.4 to 0.8 |
| | PNG, HEIC, JPEG (real OCR) | 4/4 each | 19/19 each | 0 | 0 | 0.4 to 0.6 (cached) |
| Statement M4 Federal (6_deep_layers), 4 rows | the same 12 types | 4/4 each | 20/20 each | 0 | 0 | 0.3 to 0.4 |
| | PNG, HEIC, JPEG (real OCR, first reading) | 4/4 each | 20/20 each | 0 | 0 | 16.0, 9.2, 10.2 |
| Statement, the judges' line-printer look-alike (`data/onspot/onspot_small`), 160 rows | the PDF and its character-grid text file | 160/160 | every row the same as the PDF's | 0 | 0 | |
| Complaint 31511260000501 (1_simple) | DOCX, fixed-width TXT, HTML | 1/1 each | 5/5 each | 0 | 0 | 0.3 to 0.4 |
| | PNG, JPEG (real OCR) | 1/1 each | 5/5 each | 0 | 0 | 0.4 to 0.5 (cached) |
| Complaint 31511260000505 (6_deep_layers) | DOCX, fixed-width TXT, HTML | 1/1 each | 5/5 each | 0 | 0 | 0.3 to 0.5 |
| | PNG, JPEG (real OCR, first reading) | 1/1 each | 5/5 each | 0 | 0 | 11.5, 12.1 |
| Trail report 31511260000501 (1_simple), 5 rows | CSV (both tables), printed PDF, DOCX | 5/5 each | 39/39 each | 0 | 0 | 0.6 to 0.9 |
| | PNG of the printed PDF (real OCR) | 5/5 | 39/39 | 0 | 0 | 16.8; one row flagged `OCR_LOW_CONFIDENCE` |
| Trail report 31511260000505 (6_deep_layers), 8 rows | CSV, printed PDF, DOCX | 8/8 each | 67/67 each | 0 | 0 | 0.4 to 0.6 |
| | PNG of the printed PDF (real OCR) | 8/8 | 67/67 | 0 | 0 | 18.5 |
| Screenshot V1_receipt (1_simple) | JPEG, HEIC, one-page PDF (real OCR) | 1/1 each | 5/5 each | 0 | 0 | 0.3 (cached); the PDF page's claim has a value flagged `OCR_LOW_CONFIDENCE` |

What is refused or left unread, measured by the tests:
- A CSV kept as a screenshot: no claim, `UNKNOWN_LAYOUT` "a screenshot is read from a picture or the pages of a PDF,
  and this is a table".
- A video, a voice recording, RAR, old Word `.doc`, binary Excel `.xlsb` or a program: `anyfile.Unreadable` with the
  reason from `formats.refusal` (refused at upload already, see [archives-uploads.md](archives-uploads.md)).
- A picture that cannot be opened: a page not read with the reason, so `FILE_UNREADABLE` asks the officer to type the
  rows. A scanned PDF or a picture with no OCR engine on the PC: the same.
- A locked PDF: `PASSWORD_PENDING`, as before. An empty, damaged or locked file in `statements/` keeps its own check
  (`FILE_KIND_UNSURE` or `PASSWORD_PENDING`) and is not called a statement.

## Tests
`code/tests/test_any_format.py`, every format made at test time from the case files (1_simple; 6_deep_layers in
`data/incoming`; the on-spot look-alike in `data/onspot`), old Excel from its fixture.
- `test_a_statement_in_every_format_gives_the_same_rows` (M2 Canara, M4 Federal): 12 types, the same rows, account
  and balances, no balance break and no reading check, each row's source in its own file.
- `test_a_photo_of_a_statement_is_read_by_ocr_with_the_same_column_rules` (PNG, HEIC): an engine that reads exactly
  what is printed; the same rows, layout `known:picture_ocr_columns`, boxes in the picture's pixels, OCR's confidence
  kept.
- `test_a_photo_of_a_statement_read_by_the_real_engine_never_gives_another_value` (PNG, HEIC, JPEG): each value the
  same or unread, never another (skipped when no OCR engine is installed).
- `test_a_complaint_in_every_format_gives_the_same_claims` (two complaints): PDF, PNG, JPEG, DOCX, TXT, HTML; and the
  real-engine test for PNG and JPEG.
- `test_a_trail_report_as_xlsx_csv_pdf_or_word_gives_the_same_rows` (two reports).
- `test_a_screenshot_as_png_jpeg_heic_or_a_one_page_pdf_gives_the_same_claim` (page 1, boxes in points, the file's
  sha256), and the real-engine test for JPEG, HEIC and PDF.
- `test_the_judges_line_printer_layout_saved_as_text_reads_as_its_pdf`: 160 rows, layout `known:pdf_printout`.
- Sorting: `test_the_sub_folder_decides_the_kind_whatever_the_type`,
  `test_outside_the_folders_a_statement_is_told_by_its_columns_in_every_format`,
  `test_outside_the_folders_a_complaint_and_a_trail_report_are_told_in_word_and_text`,
  `test_outside_the_folders_a_printed_trail_report_pdf_is_a_trail_report` (two reports).
- The officer's check: `test_payments_read_from_a_screenshot_must_be_confirmed_whatever_its_type` (PNG, HEIC, PDF),
  `test_payments_named_in_a_complaint_are_only_looked_over`,
  `test_the_officer_sees_a_heic_or_pdf_screenshot_with_what_was_read_on_it`.
- The pieces: what the bytes are, a semicolon CSV and a tab text named `.xls`, ODS types and repeated rows, XLS dates
  and whole numbers, a fixed-width text laid out, a picture that cannot be opened, a refused type, every type in
  `formats.READABLE` has a reader.

Run 23 Dec: `pytest -q tests/test_any_format.py`: 34 passed (8 of them with the real OCR engine: PaddleOCR on CPU,
about 90 s the first time, then cached). Reading tests kept green: test_case5_holds_and_links, test_case6_deep_layers,
test_case7_printout, test_claims, test_claims_check2, test_claims_utr_twice, test_integrity, test_onspot_statement,
test_pdf_reading, test_pipeline, test_printed_details, test_printout, test_reading_values, test_trail_check2,
test_trail_checks, test_trail_joins with test_any_format: 314 passed, 1 skipped (reportlab not installed), 1 xfailed
(case 6's known strict xfail). One old test changed on purpose: in `test_pdf_reading`, a scanned PDF in
`statements/` with no OCR engine is now a statement by its folder (it was `other`), and the reading asks the officer to
type its rows.
