"""Step 4, Approve: the victims' payments (confirm, or exclude: the engine's withdraw_payment, #34), then the holds
(approve or reject). Holds need no rule: the amount is the same under both SOP rules, and sharing the money among the
victims is for the court (step 6, Recommendation). An approval keeps what it was given for; when a later file or
correction changes the amount, the kind of hold or the payments into the account, it goes stale and says what changed
(approve.hold_candidates)."""

from __future__ import annotations

from app.look import prose, rs, when
from sakshya_trail.contracts import HoldCandidateStatus

HOLD_WORD = {HoldCandidateStatus.proposed: "Proposed", HoldCandidateStatus.approved: "Approved",
             HoldCandidateStatus.rejected: "Rejected", HoldCandidateStatus.stale: "Stale"}


def payments_into(v, transfer_ids) -> str:
    """The payments an approval rests on, in words: amount, from whom, when; earliest first (app check 2). A row that
    names no other party (interest, a charge) says so in brackets rather than as a sender."""
    by_id = {t.transfer_id: t for t in v.transfers}
    known = sorted((by_id[tid] for tid in transfer_ids if tid in by_id),
                   key=lambda t: (t.ts is None, t.ts.isoformat() if t.ts else "", t.transfer_id))
    parts = [f"{rs(t.amount_paise)} (the row names no other party), {when(t.ts)}"
             if t.from_entity.startswith("unknown:")
             else f"{rs(t.amount_paise)} from {v.entity_name(t.from_entity)}, {when(t.ts)}" for t in known]
    parts += [tid for tid in transfer_ids if tid not in by_id]
    return "; ".join(parts) or "none"


def stale_words(reason: str | None) -> str:
    """What changed since the approval, as a sentence of its own (the engine words it to sit mid-sentence)."""
    text = prose(reason)
    return text[:1].upper() + text[1:]


