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
| `synth/heldout4/` | 12 drawn from seed 2312 (22 Dec, branch ai-work): scored once with PaddleOCR alone and once with the second reader; no longer unseen |
| `vlm_timing.py` | step 0: times local vision models through Ollama (127.0.0.1 only) on a case's screenshots: first call, median, VRAM, RAM, valid JSON, raw right/missed/WRONG/extra |
| `vlm_eval.py` | before/after: PaddleOCR alone and PaddleOCR + the second reader (`sakshya_trail/vlm.py`), same scoring as `ocr_eval.py`; `--set` or `--case` |
| `gptimg/` | 13 realistic pictures made by GPT image generation (22 Dec, branch ai-work): payment app receipts (success, failed, pending in dark mode), a phone photo of a screen, bank SMS (debit, credit, IMPS, Hindi), a NEFT web page, two scam chats, a cropped receipt and a payment list. Invented names, banks and apps; only the pictures are AI-made, the values were chosen by hand and `truth.json` was written by reading each picture. `prompts.json` holds every prompt, `make_gptimg.py` re-makes missing ones through the Codex CLI. Scored once, unseen |
| `gptimg_hard/` | 8 hard photos made by GPT image generation (22 Dec): a blurry hand-held shot, moire on a laptop screen, a cracked screen, a night photo, a steep angle, a thumb over the date, an OTP notification over a receipt, a crumpled printout. Invented values; `truth.json` written by reading each picture (a hidden value is null); `prompts.json` keeps the prompts (`../gptimg/make_gptimg.py --prompts`). Scored once, unseen |
| `gptimg_degraded/` | the 13 `gptimg/` pictures with one damage each (low-res, blur, JPEG q12-15, sideways, tilt, faded + noise), made by `make_degraded.py` (Pillow + numpy, seed 2212, no AI); all values stayed readable, so the truth equals the clean set's. Scored once |
| `synth/tampered/dev/` | 204 pictures made from heldout2 by `synth/make_tampered.py` (deterministic, no OCR needed) to tune the signs-of-editing checks: 132 edited, each with the amount or the UTR changed in one of 3 ways (repainted in the same font, repainted in a different serif font, digit cells copy-pasted from the same picture), saved as PNG, as JPEG q90 and as a WhatsApp-style copy (JPEG q70 at its own size, never enlarged); 72 clean (the 12 originals, the other format, WhatsApp-style copies). Includes photo, forwarded and cropped pictures, plus dark-theme twins (same values) because heldout2 has no dark-mode picture. `truth.json`: edited, field, old and new value, method, the edited box in the file's pixels, recompressed, and the fields the picture now shows |
| `synth/tampered/unseen/` | the same 204 from heldout3: score once, never tune on it |
| `gptimg_fakes/` | 7 fakes made with ChatGPT image editing (22 Dec, branch ai-work): one picture from `gptimg/` each, with only the amount, the UTR or the payee UPI ID changed. 3 are the untouched PNG with OpenAI's C2PA Content Credentials (`caBX` chunk), 4 were re-saved as JPEG q90, which removes them (`c2pa_kept` in `truth.json`). `prompts.json` holds every edit prompt; `truth.json` was written by reading each finished picture. The model re-draws the whole picture, so small pixel changes are everywhere, not only in the edited field |

Runs in the team `.venv` (PaddleOCR versions in `requirements.txt`; models in `<repo>/models/ocr`, put there by
`setup.ps1`). Rules, layouts, research and scores:
`context/research/2026-12-18_ocr-screenshot-rules.md`. Truth files are for scoring only; the pipeline never reads them.
