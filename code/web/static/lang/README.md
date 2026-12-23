# Website languages

`hi.json` (Hindi), `bn.json` (Bengali), `mr.json` (Marathi), `te.json` (Telugu): one file per language. Each maps
the English text the website shows to its translation. `../i18n.js` applies them as the page is drawn. The picker
in the top-right corner chooses the language, and the choice is kept in the browser for the next visit.

- **Keys** are the English exactly as the page shows it. `{0}`, `{1}` stand for a value (an amount, a name, a date,
  a count) or for another text that is translated on its own, such as a step name in `Next: {0}`.
- **Values are never translated.** Names, amounts, UTRs, dates, account numbers and file names are copied as they
  stand, in Western digits. A text with no translation stays in English; nothing is guessed.
- **Kept in English on purpose:** the court report and the papers, the process log, the checks' own sentences
  (they are written into the case and its hash-chained log), and the source viewer's copy of the file. These are
  marked `translate="no"` in `app.js`.

## Adding or changing a text

1. Add the English key and its translation to **all four** files. `tests/test_web_languages.py` fails if the
   files differ in keys, or if a translation drops a `{0}`, a number, or a term that stays as written
   (FIR, UTR, sha256, ₹...).
2. To see which texts on a page have no translation yet: pick the language, then in the browser console run
   `I18N.missing()`.

The translations were drafted by machine (23 Dec 2026) and have not yet been checked by native speakers. Have them
checked before use in a real case.
