# code/
All runnable code and data. Shapes: `../context/project/CONTRACTS.md` (implemented in `sakshya_trail/contracts.py`).

```
code/
  sakshya_trail/
    contracts.py                       leader (planned: created on 16 Dec)
    intake/ extract/ reconcile/ graph/ trace/ rules/      A
    ui/                                B
    casegen/ extract/pdf.py ocr/ smoke/ forensics/        C
    holdings/ drafts/ eval/ rules/r6.py                   D
  data/cases/<case_id>/     synthetic dev cases (C)
  data/heldout/<case_id>/   hand-made held-out cases (D); A and C do not open these before the final run
  data/truth/<case_id>.json answers for dev and held-out cases (eval only; the pipeline never reads this folder)
  data/llm_cache/           committed LLM + OCR cache for demo cases
  tests/                    one runnable check per module
setup.ps1, requirements.txt (pinned)   leader, on day 1
```
Merge gate, run from inside `code/`: `python -m sakshya_trail.smoke C01` must pass.
