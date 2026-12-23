"""Step 3, Money trail: the graph of where the money went, and every payment with its source (D-31)."""

from __future__ import annotations

from sakshya_trail.contracts import EvidenceKind

# ------------------------------------------------------------------ pure helpers (the website uses them too)

def seen_in_files(v, support: dict[str, list[str]]) -> dict[str, dict[str, list[str]]]:
    """{transfer_id: {"screenshot": [file], "complaint": [file]}}: the files whose payment, as the officer left it
    (claims.supports: a rejected reading is not there), is this payment. A complaint is a complaint, not a
    screenshot (app check 2, bug 4); a payment typed by hand counts for the file it was typed from."""
    by_obs = {o.obs_id: o.source.evidence_id for o in v.observations if o.kind.value == "claim"}
    out: dict[str, dict[str, list[str]]] = {}
    for tid, obs_ids in support.items():
        for oid in obs_ids:
            e = v.ev(by_obs.get(oid) or oid.split(":")[0])
            if e is None:
                continue
            kind = "complaint" if e.kind == EvidenceKind.ncrp_complaint else "screenshot"
            files = out.setdefault(tid, {}).setdefault(kind, [])
            if e.file not in files:
                files.append(e.file)
    return out


def seen_words(seen: dict[str, list[str]]) -> list[str]:
    """The sentences under a picked payment: "The screenshot a.png shows the same payment.", "The complaints a.pdf
    and b.pdf name the same payment." (one file or many)."""
    def names(files: list[str]) -> str:
        return files[0] if len(files) == 1 else ", ".join(files[:-1]) + " and " + files[-1]

    out = []
    if shots := seen.get("screenshot"):
        out.append(f"The {'screenshot' if len(shots) == 1 else 'screenshots'} {names(shots)} "
                   f"{'shows' if len(shots) == 1 else 'show'} the same payment.")
    if complaints := seen.get("complaint"):
        out.append(f"The {'complaint' if len(complaints) == 1 else 'complaints'} {names(complaints)} "
                   f"{'names' if len(complaints) == 1 else 'name'} the same payment.")
    return out


