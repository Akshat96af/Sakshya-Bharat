"""Screenshot OCR screen (Streamlit), ready to plug into the app: `from sakshya_trail import ocr_screen;
ocr_screen.render()`. Upload a screenshot, read it on this PC (PaddleOCR; Tesseract if PaddleOCR
cannot run; if neither can, a check asks the officer to type the payment), show the payment fields the rules
found, where each came from, and every line read.
No image is saved or cached: each upload is read in memory and forgotten. Only the rules (ocr.py) carry over."""

import hashlib
import io
import json
import time
from pathlib import Path

import streamlit as st
from PIL import Image, ImageDraw, ImageOps

from sakshya_trail import ocr
from sakshya_trail.fmt import fmt_rs

FIELD_LABELS = {
    "utr": "UTR / UPI ref",
    "amount_paise": "Amount",
    "payer": "Payer (from)",
    "payee": "Payee (to)",
    "ts": "Date & time (IST)",
}
FIELD_COLOURS = {"utr": "#D9480F", "amount_paise": "#2B8A3E", "payer": "#1C7ED6", "payee": "#7048E8", "ts": "#E67700"}


@st.cache_resource(show_spinner="Loading PaddleOCR (first time only, about 10 s) ...")
def _warm_engine() -> str | None:
    """Load PaddleOCR once; if it cannot load, say why (Tesseract is then used) instead of failing the screen."""
    try:
        ocr._get_engine()
        return None
    except Exception as e:  # noqa: BLE001
        return f"{type(e).__name__}: {e}"


def _read(data: bytes):
    """Read fresh every time (no cache of images or their text). Never raises."""
    t0 = time.perf_counter()
    res = ocr.read_and_analyse(data)
    return res, time.perf_counter() - t0


def _show_value(key, f):
    if f is None:
        return "not found"
    return fmt_rs(f["value"]) if key == "amount_paise" else str(f["value"])


def render():
    st.title("Screenshot OCR")
    st.caption(
        "Runs on this PC only (PaddleOCR on the CPU; Tesseract if PaddleOCR cannot run). "
        "Upload a payment screenshot; the rules pick out UTR, amount, payer, payee and time. "
        "Fields are proposals for the officer to check, not final values. "
        "Screenshots are read in memory only: nothing is saved or cached."
    )
    files = st.file_uploader("Screenshots", type=["png", "jpg", "jpeg", "webp", "bmp"], accept_multiple_files=True)
    if not files:
        st.info("Upload one or more screenshots to start.")
        return
    why = _warm_engine()
    if why:
        st.warning(f"PaddleOCR is not available on this PC, so Tesseract reads the screenshots. ({why})")

    for up in files:
        data = up.getvalue()
        sha = hashlib.sha256(data).hexdigest()  # shown in the JSON for the evidence link; the image is not kept

        st.divider()
        st.subheader(up.name)
        with st.spinner(f"Reading {up.name} ..."):
            res, secs = _read(data)
        result = res.pop("result")
        raw = result.model_dump(mode="json")
        for c in res["checks"]:
            st.error(f"{c['message']} {c['what_to_do']}")
        if res["engine_notes"] and res["engine"]:
            st.caption("Not used: " + " · ".join(res["engine_notes"]))
        fields = res["fields"]
        low = [w for w in result.words if w.conf < ocr.LOW_CONF]

        m = st.columns(4)
        m[0].metric("Lines read", len(result.words))
        m[1].metric("Fields found", f"{sum(f is not None for f in fields.values())} / 5")
        m[2].metric("Low-confidence lines", len(low))
        m[3].metric("OCR time", f"{secs:.1f} s")

        img = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
        draw = ImageDraw.Draw(img)
        for w in result.words:  # every line: thin grey box
            draw.rectangle(w.bbox, outline="#ADB5BD", width=1)
        for key, f in fields.items():  # each field: thick coloured box
            if f:
                draw.rectangle(tuple(f["bbox"]), outline=FIELD_COLOURS[key], width=4)

        KIND_TEXT = {
            "sms_alert": "📩 Bank SMS alert",
            "payment_app": "📱 Payment app receipt",
            "chat_instruction": "💬 Chat with payment instructions (no payment in it)",
            "transaction_list": "🧾 List of several payments (statement / history)",
            "unknown": "❔ Unknown layout",
        }
        STATUS_TEXT = {
            "success": "✅ success",
            "failed": "❌ failed",
            "pending": "⏳ pending",
            "reversed": "↩ reversed / refunded",
            None: "— not shown",
        }
        sf = res.get("status_field")
        st.markdown(
            f"**Type:** {KIND_TEXT[res['kind']]} <span style='color:#5B6577'>· {res['kind_why']}</span>"
            f"<br>**Status:** {STATUS_TEXT[res.get('status')]}"
            + (f" <span style='color:#5B6577'>· {sf['rule']}</span>" if sf else "")
            + f"<br>**Read by:** {res['engine_model'] or 'no OCR engine (fill in by hand)'}",
            unsafe_allow_html=True,
        )
        left, right = st.columns([1, 1])
        left.image(img, caption="Grey: every line read. Coloured: the line each field came from.", width="stretch")
        with right:
            st.markdown("**Fields (rules, provenance `ocr_rules`)**")
            st.dataframe(
                [
                    {
                        "field": FIELD_LABELS[k],
                        "check": ("⚠ check" if f["check"] else "ok") if f else "—",
                        "value": _show_value(k, f),
                        "OCR confidence": f"{f['conf']:.2f}" if f else "",
                        "from line": f["line"] if f else "",
                        "rule": f["rule"] if f else "",
                    }
                    for k, f in fields.items()
                ],
                hide_index=True,
                width="stretch",
            )
            if res.get("rows"):
                st.markdown(f"**Payments in this list** ({len(res['rows'])}, each to be checked)")
                st.dataframe(
                    [
                        {
                            "UTR / ref": r["utr"],
                            "amount": fmt_rs(r["amount_paise"]) if r["amount_paise"] else "not found",
                            "direction": r["direction"] or "",
                            "from line": r["line"],
                            "amount line": r["amount_line"] or "",
                        }
                        for r in res["rows"]
                    ],
                    hide_index=True,
                    width="stretch",
                )
            if res["extras"]:
                EX = {"payee_account": "Full account no.", "ifsc": "IFSC", "payee_name": "Name shown"}
                st.markdown("**Also found** (not scored)")
                st.dataframe(
                    [{"item": EX.get(k, k), "value": v} for k, v in res["extras"].items()],
                    hide_index=True,
                    width="stretch",
                )
            if low:
                st.warning("Low-confidence lines (below 0.80): " + " · ".join(f"“{w.text}”" for w in low))
            st.download_button(
                "Download result (JSON)",
                key=f"dl_{sha}",
                file_name=f"{Path(up.name).stem}_ocr.json",
                mime="application/json",
                data=json.dumps(
                    {
                        "file": up.name,
                        "sha256": sha,
                        "ocr": raw,
                        "kind": res["kind"],
                        "status": res.get("status"),
                        "fields": fields,
                        "rows": res.get("rows"),
                        "extras": res["extras"],
                        "engine": res["engine_model"],
                        "engine_notes": res["engine_notes"],
                        "checks": res["checks"],
                        "seconds": round(secs, 2),
                    },
                    indent=2,
                    ensure_ascii=False,
                ),
            )
        with st.expander(f"All {len(result.words)} lines read (reading order)"):
            st.dataframe(
                [
                    {
                        "#": i + 1,
                        "text": w.text,
                        "confidence": round(w.conf, 3),
                        "box [x0, y0, x1, y1]": str(list(w.bbox)),
                    }
                    for i, w in enumerate(result.words)
                ],
                hide_index=True,
                width="stretch",
            )
