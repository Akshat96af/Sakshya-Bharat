# Extra datasets, kept for reference

The app lists only the cases in `code/data/cases/`: `1_simple`, `2_mistakes_in_xl`, `3_distorted_image`, `4_messy_files` and `5_holds_and_links`. Cases 6 and 7 wait
in `code/data/incoming/` until the officer opens them with "Open a new case".

The older datasets live here. They are unchanged and still used by the tests, the split engine's SOP examples and the builders:

| Case | What it is | Built by |
|---|---|---|
| C01 | design 6.5.1 + B6: one victim's money spread through three mule accounts | `data/build_handmade_cases.py` |
| C01_SCREENS | C01 plus the victims' phone screenshots | `data/build_case_screenshots.py` |
| C02 | UPI, NEFT, IMPS and ATM; a text PDF, a scanned statement and pictures | `data/build_handmade_cases.py` |
| SOP_ILL1, SOP_ILL2 | the SOP's Annexure V Illustrations 1 and 2 | `data/build_handmade_cases.py` |
| D1_CLEAN | the part-time task job fraud with clean files; the source of cases 1 to 4 | `data/build_demo_cases.py` |
| D2_GAP | D1_CLEAN with one bank statement still awaited | `data/build_demo_cases.py` |

- Their truth files are in `truth/` here, and their screenshot truth is in `truth/screens/`.
- To score them, run `python -m sakshya_trail.score --reference`, or `--case C01` for one case.
- To run one through the pipeline, run `python -m sakshya_trail.pipeline data/extra_reference/cases/C01`.
- To open one in the app, point `SAKSHYA_CASES` at `code/data/extra_reference/cases`.
