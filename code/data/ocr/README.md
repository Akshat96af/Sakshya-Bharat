# data/ocr/
Test screenshots for `sakshya_trail.ocr` and the tools that score it. Synthetic only: no real person's data.

| Folder / file | What |
|---|---|
| `samples/` | 7 mock-up screenshots of real app layouts (bank SMS, GPay, PhonePe, Paytm, a WhatsApp chat with payment instructions) + `truth.json` |
| `synth/dev/` | 12 generated screenshots to tune the rules on (credit, failed, NEFT, IMPS, ATM, dark mode, forwarded, photo, cropped, list, Hindi, chat) |
| `synth/heldout/` | 11 more with different values and layouts (the rules were later tuned on them, so no longer unseen) |
| `synth/heldout2/` | 12 drawn from seed 2412 (`make_synth.py --seed 2412 --out heldout2`): random values, wording, fonts, theme and degradation; scored once before any tuning |
| `synth/make_synth.py` | draws the sets and their `truth.json` (Windows fonts); `--seed N --out NAME` makes a fresh unseen set |
| `ocr_eval.py` | `--set synth/dev` etc.; `--engine paddleocr` or `--engine tesseract` scores one engine alone; each field is correct / missed / WRONG / extra (WRONG and extra must stay 0) |
| `ocr_try.py` | prints which engine read the image, what it read, and the fields |

Runs in the team `.venv` (PaddleOCR versions in `requirements.txt`; models in `<repo>/models/ocr`, put there by
`setup.ps1`). Rules, layouts, research and scores:
`context/research/2026-12-18_ocr-screenshot-rules.md`. Truth files are for scoring only; the pipeline never reads them.
