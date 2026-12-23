"""Setting one file's kind reads that file alone again (uv, 23 Dec): the officer waited for the whole case to be read
again when one file's type changed. Every other file keeps its readings and checks as stored, and reading the one file
gives what reading every file gives."""

import shutil
from pathlib import Path

from sakshya_trail import pipeline, review
from sakshya_trail.contracts import EvidenceKind
from tests.test_web_progress import site  # noqa: F401  (the signed-in website on case C01)

CASE = Path(__file__).resolve().parents[1] / "data" / "cases" / "1_simple"
OFFICER = "IO test"


def _readings(store) -> dict[str, dict]:
    """Every reading by kind, as stored (ids to their JSON), without the revision a check was made in."""
    def dump(x):
        d = x.model_dump(mode="json")
        d.pop("revision", None)
        return d
    return {"observations": {o.obs_id: dump(o) for o in store.all("observations", group="read")},
            "statements": {s.statement_id: dump(s) for s in store.all("statements", group="read")},
            "checks": sorted((k.code.value, k.message) for k in store.all("checks", group="read")),
            "screens": sorted(x.evidence_id for x in store.all("screen_readings", group="read"))}


def test_setting_a_files_kind_reads_that_file_alone(tmp_path, monkeypatch):
    monkeypatch.setenv("SAKSHYA_VLM", "off")
    folder = tmp_path / "1_simple"
    shutil.copytree(CASE, folder)
    store, _ = pipeline.run_folder(folder, tmp_path / "runs")
    try:
        first = _readings(store)
        st = next(s for s in store.all("statements", group="read"))
        eid = st.evidence_id
        others = {k: v for k, v in first["observations"].items() if not k.startswith(f"{eid}:")}
        assert others and len(others) < len(first["observations"])

        read_files = []
        real_read = pipeline.read.anyfile.doc

        def counting(data, suffix, *a, **kw):        # the files whose bytes are parsed again
            read_files.append(suffix)
            return real_read(data, suffix, *a, **kw)
        monkeypatch.setattr(pipeline.read.anyfile, "doc", counting)

        review.set_kind(store, eid, "other", OFFICER)
        pipeline.reread(store, only={eid})
        pipeline.recompute(store)
        now = _readings(store)
        assert now["observations"] == others              # its rows went; every other file's rows are untouched
        assert eid not in {s["evidence_id"] for s in now["statements"].values()}
        assert not read_files                             # an "other" file is not read at all

        review.set_kind(store, eid, EvidenceKind.statement.value, OFFICER)
        pipeline.reread(store, only={eid})
        pipeline.recompute(store)
        assert _readings(store) == first                  # the same as when every file was read
        log = (tmp_path / "runs" / "1_simple").rglob("*.jsonl")
        assert any("Read again only" in p.read_text(encoding="utf-8") for p in log)

        ids = [k.check_id for k in store.all("checks", group="read")]
        assert len(ids) == len(set(ids))                  # a check kept and a check made anew never share an id

        pipeline.reread(store)                            # every file, as before (the trail labels each row)
        pipeline.recompute(store)
        assert _readings(store) == first
    finally:
        store.close()



def test_a_kind_with_no_money_on_either_side_reads_nothing_and_keeps_the_trail(site, monkeypatch):  # noqa: F811
    """KYC to call records (neither is read as money): no file is read and the trail is not worked out again, so
    the change is at once; the officer's choice is recorded all the same."""
    from web import server

    assert site.call("/api/case/C01/step/files")[0] == 200
    rows = site.call("/api/case/C01/step/files")[1]["body"]["rows"]
    target = next(r["id"] for r in rows if r["kind"] == "Statement")
    calls = []
    monkeypatch.setattr(server.pipeline, "recompute", lambda s: calls.append("trail"))
    monkeypatch.setattr(server.pipeline, "reread", lambda s, only=None: calls.append(("read", tuple(only or ()))))
    code, body = site.call("/api/case/C01/act", {"action": "set_kind", "evidence_id": target, "kind": "kyc"})
    assert code == 200 and calls == [("read", (target,)), "trail"]   # it was a statement: money may change
    calls.clear()
    code, body = site.call("/api/case/C01/act", {"action": "set_kind", "evidence_id": target, "kind": "cdr"})
    assert code == 200 and calls == [] and "nothing in the trail changes" in body["message"]
    rows = site.call("/api/case/C01/step/files")[1]["body"]["rows"]
    assert next(r for r in rows if r["id"] == target)["kind"] == "Call records"
