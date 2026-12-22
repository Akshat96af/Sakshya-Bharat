"""Save the money-trail drawing as a file: SVG (sharp at any size; opens in any browser, goes into Word or a report)
or PNG (a large, high-resolution picture for a message or a printout).

The browser already draws the trail (st.graphviz_chart), and this PC, like most, has no Graphviz program to draw it
again on the server. So two small buttons beside the drawing copy the drawing that is on screen, add a heading (case,
rule, date) and the key to the lines, and save it. The file is the whole drawing at full size, whatever the width
of the screen. Nothing new to install (uv, 21 Dec).
"""

from __future__ import annotations

import streamlit as st

from app.graph import FONT
from app.look import LIGHT

KEY = ("Dashed box: no statement for that account yet, so its figures are upper limits.",
       "Dashed arrow: in the trail report only. Dotted arrow: reversed or failed, not counted.",
       "Green border: money to hold in that account.")

_HTML = """
<div class="row">
  <button type="button" data-kind="svg"
          title="Sharp at any size. Opens in a browser; goes into Word.">Save drawing (SVG)</button>
  <button type="button" data-kind="png"
          title="A large picture, for a message or a printout.">Save drawing (PNG)</button>
  <span class="note" role="status" aria-live="polite"></span>
</div>
"""

_CSS = """
.row { display: flex; gap: .5rem; align-items: center; flex-wrap: wrap; }
button {
  font-family: var(--st-font); font-size: .875rem; line-height: 1.4; padding: .375rem .75rem; cursor: pointer;
  border-radius: var(--st-button-radius, .5rem); border: 1px solid var(--st-border-color);
  background: var(--st-background-color); color: var(--st-text-color);
}
button:hover { border-color: var(--st-primary-color); color: var(--st-primary-color); }
button:focus-visible { outline: 2px solid var(--st-primary-color); outline-offset: 2px; }
.note { font-family: var(--st-font); font-size: .8125rem; color: var(--st-text-color); }
"""

_JS = """
const NS = "http://www.w3.org/2000/svg"

function drawing(root, box) {
  // the trail drawing sits in the same keyed container as these buttons
  const host = root.host || root
  const wrap = host.closest("." + box)
  const g = wrap ? wrap.querySelector("svg g.graph") : null
  return g ? g.ownerSVGElement : null
}

function text(parent, x, y, s, size, colour, bold) {
  const t = document.createElementNS(NS, "text")
  t.setAttribute("x", x); t.setAttribute("y", y); t.setAttribute("font-size", size); t.setAttribute("fill", colour)
  if (bold) t.setAttribute("font-weight", "600")
  t.textContent = s
  parent.appendChild(t)
}

function build(src, d) {
  // the whole drawing at its natural size (in points), with a heading above and the key below
  let vb = (src.getAttribute("viewBox") || "").trim().split(/[\\s,]+/).map(Number)
  if (vb.length !== 4 || !(vb[2] > 0 && vb[3] > 0)) {
    const b = src.querySelector("g.graph").getBBox()
    vb = [b.x, b.y, b.width, b.height]
  }
  const [x0, y0, w, h] = vb
  const pad = 16, head = 54, line = 16
  const W = Math.ceil(Math.max(w + 2 * pad, 620)), H = Math.ceil(head + h + pad + d.key.length * line + pad)
  const out = document.createElementNS(NS, "svg")
  out.setAttribute("xmlns", NS)
  out.setAttribute("width", W); out.setAttribute("height", H); out.setAttribute("viewBox", `0 0 ${W} ${H}`)
  out.setAttribute("font-family", d.font + ", Segoe UI, Arial, sans-serif")
  const bg = document.createElementNS(NS, "rect")
  bg.setAttribute("width", W); bg.setAttribute("height", H); bg.setAttribute("fill", d.surface)
  out.appendChild(bg)
  text(out, pad, 26, d.title, 16, d.ink, true)
  const now = new Date().toLocaleString("en-IN", { day: "numeric", month: "short", year: "numeric",
                                                   hour: "2-digit", minute: "2-digit" })
  text(out, pad, 44, d.sub + " Saved " + now + ".", 11, d.muted, false)
  const inner = src.cloneNode(true)
  inner.removeAttribute("style"); inner.removeAttribute("id")
  inner.setAttribute("x", pad); inner.setAttribute("y", head)
  inner.setAttribute("width", w); inner.setAttribute("height", h)
  inner.setAttribute("viewBox", `${x0} ${y0} ${w} ${h}`)
  out.appendChild(inner)
  d.key.forEach((k, i) => text(out, pad, head + h + pad + 11 + i * line, k, 11, d.body, false))
  return { svg: new XMLSerializer().serializeToString(out), W, H }
}

function png(f) {
  return new Promise((ok, bad) => {
    const scale = Math.min(3, 12000 / Math.max(f.W, f.H))      // about 3x; browsers refuse very large canvases
    const img = new Image()
    img.onload = () => {
      const c = document.createElement("canvas")
      c.width = Math.round(f.W * scale); c.height = Math.round(f.H * scale)
      const g = c.getContext("2d")
      g.scale(scale, scale); g.drawImage(img, 0, 0, f.W, f.H)
      c.toBlob(b => b ? ok(b) : bad(new Error("the browser could not make the picture")), "image/png")
    }
    img.onerror = () => bad(new Error("the browser could not read the drawing"))
    img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(f.svg)
  })
}

function save(blob, name) {
  const a = document.createElement("a")
  a.href = URL.createObjectURL(blob); a.download = name
  document.body.appendChild(a); a.click(); a.remove()
  setTimeout(() => URL.revokeObjectURL(a.href), 5000)
}

function cap(root, box) {
  // fit the column but never grow past the drawing's own size (Graphviz measures in points: 1 pt = 4/3 px)
  const s = drawing(root, box)
  const vb = s ? (s.getAttribute("viewBox") || "").trim().split(/[\\s,]+/).map(Number) : []
  if (vb.length !== 4 || !(vb[2] > 0)) return
  const want = `min(100%, ${Math.round(vb[2] * 4 / 3)}px)`
  if (s.style.maxWidth !== want) s.style.maxWidth = want
}

const watching = new WeakMap()

export default function (component) {
  const { data, parentElement } = component
  const wrap = (parentElement.host || parentElement).closest("." + data.box)
  cap(parentElement, data.box)
  if (wrap && !watching.has(parentElement)) {        // the drawing may appear, or be redrawn, after these buttons
    const mo = new MutationObserver(() => cap(parentElement, data.box))
    mo.observe(wrap, { childList: true, subtree: true, attributes: true, attributeFilter: ["viewBox"] })
    watching.set(parentElement, mo)
  }
  const note = parentElement.querySelector(".note")
  parentElement.querySelectorAll("button").forEach(btn => {
    btn.onclick = async () => {
      note.textContent = ""
      const src = drawing(parentElement, data.box)
      if (!src) {
        note.textContent = "The drawing is not on screen yet. Wait until it appears, then save again."
        return
      }
      try {
        const f = build(src, data)
        if (btn.dataset.kind === "svg") {
          save(new Blob([f.svg], { type: "image/svg+xml" }), data.name + ".svg")
        } else {
          note.textContent = "Making the picture..."
          save(await png(f), data.name + ".png")
        }
        note.textContent = "Downloaded as " + data.name + "." + btn.dataset.kind + "."
      } catch (e) {
        note.textContent = "Not saved: " + e.message + ". Try the SVG button, which needs no picture step."
      }
    }
  })
  return () => {
    const mo = watching.get(parentElement)
    if (mo) mo.disconnect()
    watching.delete(parentElement)
  }
}
"""

_SAVE = st.components.v2.component("trail_drawing_save", html=_HTML, css=_CSS, js=_JS)


def file_name(case_id: str, victim: str | None = None) -> str:
    """The saved file's name, without the ending: plain letters, digits and dashes, so it works on every system."""
    parts = [case_id, "money-trail"] + ([victim] if victim else [])
    return "_".join("".join(c if c.isalnum() or c == "-" else "-" for c in p) for p in parts)


def save_buttons(box: str, case_id: str, rule: str, victim_name: str | None = None,
                 victim_id: str | None = None) -> None:
    """The two save buttons, for the drawing in the container st.container(key=box)."""
    title = f"Case {case_id}: money trail" + (f" of {victim_name}" if victim_name else "")
    sub = f"Holds under the {rule} rule. Drawn from the case files; each payment's source is in the Payments table."
    _SAVE(key=f"{box}-save", data={
        "box": f"st-key-{box}", "name": file_name(case_id, victim_id), "title": title, "sub": sub,
        "key": list(KEY), "font": FONT, "surface": LIGHT["surface"], "ink": LIGHT["ink"],
        "body": LIGHT["body"], "muted": LIGHT["muted"]})
