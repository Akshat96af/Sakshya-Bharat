"""Round 1 demo switch (SAKSHYA_ROUND1=1): pictures are kept but not read, and the money results do not change."""

import json
import os
import subprocess
import sys
from pathlib import Path

CODE = Path(__file__).resolve().parents[1]

SCRIPT = r"""
import json, sys
from pathlib import Path
from sakshya_trail import pipeline, read
from sakshya_trail.contracts import EvidenceKind
store, res = pipeline.run_folder(Path(sys.argv[1]), runs_dir=Path(sys.argv[2]))
pipeline.confirm_proposed_seeds(store, decided_by="test")
res = pipeline.recompute(store)
print(json.dumps({
    "screenshot_read": EvidenceKind.screenshot in read.READ_KINDS,
    "pictures": sum(e.kind == EvidenceKind.screenshot for e in store.all("evidence")),
    "screens": len(store.all("screen_readings")),
    "claims_from_pictures": sum(o.kind.value == "claim" and o.source.file.startswith("screenshots/")
                                for o in store.all("observations")),
    "holds": {r: {a.entity_id: [a.hold_paise, a.hold_kind.value] for a in res.splits[r]} for r in res.splits},
}))
"""


def _run(case: str, tmp_path: Path, round1: bool) -> dict:
    env = {**os.environ, "PYTHONPATH": str(CODE), "PYTHONUTF8": "1"}
    env.pop("SAKSHYA_ROUND1", None)
    if round1:
        env["SAKSHYA_ROUND1"] = "1"
    runs = tmp_path / ("r1" if round1 else "full")
    out = subprocess.run([sys.executable, "-c", SCRIPT, str(CODE / "data" / "cases" / case), str(runs)],
                         capture_output=True, text=True, env=env, cwd=CODE, timeout=600, check=True)
    return json.loads(out.stdout.strip().splitlines()[-1])


def test_round1_keeps_pictures_unread_and_holds_match_truth(tmp_path):
    got = _run("D1_CLEAN", tmp_path, round1=True)
    assert got["screenshot_read"] is False
    assert got["pictures"] == 3                       # registered with their hash
    assert got["screens"] == 0 and got["claims_from_pictures"] == 0
    truth = json.loads((CODE / "data" / "truth" / "D1_CLEAN.json").read_text(encoding="utf-8"))["splits"]
    for rule in ("sequence", "pro_rata"):
        want = {h["account_or_upi"]: [h["hold_paise"], h["hold_kind"]] for h in truth[rule]["holds"]}
        assert {k: v for k, v in got["holds"][rule].items() if k in want} == want
