# Every file a victim sends: ZIP, 7Z and emails taken apart, videos refused with a reason

## What it does
Victims and banks send case files in many forms: loose files, a ZIP of a phone folder, an email with the statement
attached, an Outlook `.msg`, an iPhone photo (HEIC). One list of file families (`code/sakshya_trail/formats.py`)
decides, at every stage, what a case takes:

- **Taken:** pictures (JPEG, PNG, WEBP, TIFF, BMP, GIF, HEIC/HEIF), PDF, sheets (CSV, TSV, XLSX, XLSM, XLS, ODS),
  text and Word (TXT, DOCX, ODT, RTF, HTML/HTM), emails (EML, MSG) and archives (ZIP, 7Z).
- **Refused, with a plain reason:** videos ("a video cannot be used as evidence of a payment here; add screenshots
  of the payment instead"), voice recordings, RAR, old Word `.doc`, binary Excel `.xlsb`, programs and phone apps;
  any other type says which types a case uses.

A container (ZIP, 7Z, EML, MSG) is kept as a case file itself, with its SHA-256, and every file inside is taken out
and added as its own case file, copied and hashed, named `<container>/<path inside>`. The folder inside is kept, so
`bundle.zip/statements/M1.pdf` is still in a `statements/` folder (`formats.kind_of_folder`). An email gives
`message.txt` (From, To, Cc, Date, Subject, then the body; an HTML-only body turned into text, table cells kept
apart by a tab), `message.html` when the body is HTML, and each attachment under its own file name (any folder or
drive in the name is dropped). A container inside a container is opened in turn, up to three levels.

## Safety limits (per container given, everything inside it counted together)
| Limit | Value | What the officer reads |
|---|---|---|
| Files taken out | 500 | "it holds more than 500 files; send the files of this case only" |
| Bytes taken out | 200 MB (a container file over 200 MB is refused unread) | "its files come to more than 200 MB when taken out; send them in smaller parts" |
| Growth of one file (zip bomb) | over 100 times its packed size, for files over 1 MB | "a file in it would grow more than 100 times when taken out (a 'zip bomb'), so nothing is taken out; ask for the files themselves" |
| Levels opened | 3 (a fourth-level container is kept, not opened) | "it is inside 3 levels of archives or emails; it is kept but not opened; send its files separately" |
| Password | refused whole | "it is locked with a password, so its files cannot be taken out; ask for it without a password" |
| Damaged | refused whole | "it is damaged or not what its name says, so its files cannot be taken out; ask for a fresh copy" |
| Path leaving the container (`..`, `/x`, `C:`, `a:stream`) | that entry only | "its path leads outside the container (a drive, '..' or a full path), so it is not taken" |
| Link (symlink) | that entry only | "it is a link to another file, not a file, so it is not taken" |
| Junk the packing computer made (`__MACOSX/`, `._x` and other names starting with `.`, `Thumbs.db`, `ehthumbs.db`, `desktop.ini`, `~$` lock files) | skipped | listed in the process log only |

A limit hit anywhere inside stops the whole container (nothing of it is taken); a locked or damaged container
inside another stops only itself. Nothing is written to disk while unpacking: intake writes and hashes what it gets.

## Where the code is
- `code/sakshya_trail/archives.py`: `unpack(data, name) -> (files, not_taken)`, `unpack_path(path)`, `is_junk`,
  `clean_path`, the limits and the reasons. ZIP by `zipfile`, 7Z by `py7zr` (into memory, with the byte budget
  enforced while writing), EML by the stdlib `email` package, MSG by `extract_msg`.
- `code/sakshya_trail/intake.py`: `add()` keeps a container (kind `other`, `kind_by` structure, confidence 1.0, so
  sorting leaves it alone and it never gets `FILE_KIND_UNSURE`), then `_unpack()` adds its files. Returns one
  Evidence per path, then the files taken out. HEIC: `pillow_heif.register_heif_opener()`, `IMAGE_SUFFIXES =
  formats.IMAGES`; `fingerprint()` turns a HEIC into PNG in memory first.
- `code/sakshya_trail/pipeline.py`: `run_folder` sorts every file but the containers; `case_files` skips junk.
- `code/web/incoming.py` (Open a new case) and `code/app/case.py` `save_upload` (Add files): take `formats.ACCEPTED`
  and refuse anything else with `"<file>: not added (<reason>)"`. Each uploaded file may be up to 50 MB
  (`case.MAX_UPLOAD`); a new case takes at most 500 files. Both keep a ZIP whole; it is taken apart in one place,
  intake, when the case is read.
- `code/web/server.py`: `GET /api/formats` gives the page the list and the reasons; `code/web/static/app.js`
  refuses a file before sending it with the server's words, skips junk, and sets the file picker's `accept` from it.
- `code/app/case.py` `View.file_word`: a container whose files were taken out shows "Kept", even when a video inside
  was refused (that refusal is its own check).

## What the officer sees and what is recorded
- The Files step lists `bundle.zip` (Other, Kept) and each file taken out (`bundle.zip/statements/M1_axis.csv`,
  Statement, Read).
- Files inside that were not taken: one `FILE_UNREADABLE` check (warn) on the container, check id
  `intake-inside-<container id>`, naming each file and its reason; `observed.not_taken` lists them.
- A container that could not be opened: status `password_pending` (`PASSWORD_PENDING`, warn) or `unreadable`
  (`FILE_UNREADABLE`, warn), check id `intake-container-<id>`; it shows "Not read".
- Process log: after the usual `add_files` line, one `unpack` line per container: "Took N file(s) out of
  bundle.zip (E01, sha256 <full>): bundle.zip/statements/M1.csv (E02, sha256 <full>), ...", then what was not taken
  and the junk skipped. Its `files` list holds the container's and every inner file's evidence id and sha256.
- Reading again ("Read new files", or the folder again) adds nothing twice: a container already in the case is not
  taken apart again; a file inside already in the case under the same name is not flagged; the same bytes under
  another name get the usual `DUPLICATE_FILE` (info).

## Measured on the synthetic fixtures (tests, 23 Dec)
- C01's four files given as one ZIP (`all_files.zip`, folders kept) read the same as the loose folder: the same
  number of payments, the same hold per account under both rules, the same kind for every file; no
  `FILE_KIND_UNSURE`.
- A website folder holding that ZIP and an `.mp4`: the ZIP is taken (sha256 returned), the video refused with the
  video reason; the case opens with 5 files (the ZIP and its 4), `statements/M1_axis.csv` Statement, Read.
- A bank email with a CSV, a PNG named `..\..\pay.png`, an MP4 and a forwarded email holding a PDF gives
  `message.txt`, `statement.csv`, `pay.png` (path cut to its name), the forwarded `.eml`, its `message.txt` and
  `complaint.pdf`; the MP4 is refused with the video reason.
- 5 MB of zeros in a ZIP (ratio about 1000): refused as a zip bomb. 501 files: refused. A password 7Z (plain and
  with encrypted headers): refused as locked.

## Limits and what is not done
- **Outlook `.msg` is tested only with a stand-in object** shaped like `extract_msg`'s Message: no tool on this PC
  writes a `.msg`, so a real Outlook file has not been read in a test. The code calls `extract_msg.openMsg(bytes)`.
- A password ZIP is recognised by its "encrypted" flag; the test makes one by setting that flag (the stdlib cannot
  write a real password ZIP).
- A loose video put straight into a case folder (not through the website) is still kept as a case file of kind
  other, as before; only containers and the two website uploads refuse by type. A video inside a ZIP stays in
  custody inside the ZIP, whose SHA-256 is kept.
- The origin of a file taken out is in its name (`<container>/<path>`) and in the process log; there is no
  `parent_evidence_id` field in the Evidence contract (that would be a contract change).
- OCR and the picture view open only PNG, JPEG, WEBP, BMP, GIF and TIFF (`common.PICTURE_FORMATS`,
  `claims.FORMATS`). A HEIC picture has its EXIF and fingerprint at intake and is turned into PNG before it is read
  (`anyfile.picture_png`; see [any-format.md](any-format.md)).
- If the case copy of a file already in the case is missing and the same file comes again inside a container, the
  copy is not restored from the container (it is for a loose file); `HASH_CHANGED` still says so.

## Tests
`code/tests/test_archives.py` (33), `code/tests/test_web_incoming.py` (ZIP and video folder, `/api/formats`, refused
types), `code/tests/test_app_case.py` (refused and taken types on Add files, a ZIP added in the app taken apart).
