# Remove a case

Built 23 Dec 2026.

Every case on the Cases page has a **Remove case** button (red outline), the demo cases included. It asks once, with
an optional reason, and then the case leaves the Cases page. Nothing is deleted.

## What happens
- The case folder and all its work (copies, readings, decisions, process log) move to
  `code/data/removed_cases/<case>_<date-time>/` as `case/` and `runs/`, with `removed.json`: who removed it, when,
  why, from where, and how to bring it back.
- A last line in the case's own process log says who removed it and why.
- Its lines in the cross-case index go (`crosscase.forget`), so no other case links to it.
- `code/data/removed_cases/` is in `.gitignore` and never pushed. Reset does not clean it up.
- To bring a case back, move its `case/` folder back into `code/data/cases/` under the case's name; it opens as Not
  started. A demo case (1 to 5) removed this way shows as deleted files in `git status` until it is moved back. Do
  not commit that.

## Where the code is
`app/case.py` `removed_dir`, `remove_case`; `sakshya_trail/crosscase.py` `forget`; `web/server.py`
`POST /api/remove_case` (signed-in officers only); `web/static/app.js` `removeCase` and the button in `caseRow`;
`web/static/site.css` `.c-remove`.

## Tests
`code/tests/test_remove_case.py` (4 tests):
- the case leaves the page; its files are kept byte for byte with the work and the note; the log line is written;
  the index no longer names it; the other cases are untouched; moving it back brings it back;
- only a case on the page can be removed (no `..`, no path);
- a case that was never opened can be removed;
- the website route refuses without signing in, removes with it, and refuses a second time.
