/* Sakshya-Trail website in Indian languages: English, Hindi, Bengali, Marathi and Telugu (the four most spoken after
   English, uv 23 Dec). app.js still draws every page in English; this file swaps each English text the page shows for
   its translation in /lang/<code>.json, as the page is drawn, and puts the English back when English is picked.

   A catalog maps English to the language: exact texts ("Open the case": "केस खोलें") and patterns whose {0}, {1} stand
   for a value ("{0} of {1} confirmed."). A value (a name, an amount, a UTR, a date, a file name) is never translated:
   it is copied as it stands, in the same digits. A text with no translation stays in English, never a guess.

   What stays English on purpose (translate="no", or the classes in SKIP): the court report and the papers, the
   process log, the checks' own sentences (they are written into the case and its hash-chained log), the source
   viewer (the file as received) and hashes. */
"use strict";

const I18N = (() => {
  const LANGS = [["en", "English"], ["hi", "हिन्दी"], ["bn", "বাংলা"], ["mr", "मराठी"], ["te", "తెలుగు"]];
  const KEY = "sakshya.lang";
  const ATTRS = ["title", "placeholder", "aria-label", "alt"];
  const SKIP = "script, style, code, textarea, .mono, .hash, [translate='no']";
  const LETTER = /[A-Za-z]/;

  let lang = "en";
  let exact = new Map();
  let pats = [];
  const texts = new WeakMap();        // text node -> { en, shown }: the English it was drawn with, and what it shows
  const attrs = new WeakMap();        // element -> Map(attribute -> { en, shown })
  const missing = new Set();          // English texts the picked language has no translation for (see I18N.missing)
  const seen = new Set();             // every English text looked up while collecting (I18N.collect, for the catalog)
  let collect = false;

  try { lang = localStorage.getItem(KEY) || "en"; } catch { /* storage off: English */ }
  try { collect = localStorage.getItem("sakshya.i18n.collect") === "1"; } catch { /* no collecting */ }
  if (!LANGS.some(([c]) => c === lang)) lang = "en";

  /* A catalog key with {0}, {1}... becomes a pattern: each {n} matches any text, which is copied over as it stands
     (translated itself only when the catalog has it word for word, such as a step name). Longer keys go first.
     A count ("{0} files", "{0} accounts traced": the key is {0} and lower-case words only) takes only a number or an
     amount, so a name that ends in such a word ("4th messy files") is never half translated. */
  function compile(cat) {
    exact = new Map();
    pats = [];
    Object.entries(cat).forEach(([en, to]) => {
      if (en.startsWith("_") || typeof to !== "string" || !to) return;
      if (!/\{\d+\}/.test(en)) { exact.set(en, to); return; }
      const order = [];
      const count = /^\{0\} [a-z][a-z ]*$/.test(en);
      const src = en.replace(/[.*+?^$()|[\]\\]/g, "\\$&").replace(/\\?\{(\d+)\\?\}/g, (_, i) => {
        order.push(Number(i));
        return count ? "([₹\\d][\\d,.]*)" : "([\\s\\S]+?)";
      });
      pats.push({ re: new RegExp(`^${src}$`), order, to, fixed: en.replace(/\{\d+\}/g, "").length });
    });
    pats.sort((a, b) => b.fixed - a.fixed);
  }

  function find(text, depth) {
    if (!LETTER.test(text)) return null;
    if (exact.has(text)) return exact.get(text);
    for (const p of pats) {
      const m = p.re.exec(text);
      if (!m) continue;
      const got = {};
      p.order.forEach((n, k) => { got[n] = m[k + 1]; });
      return p.to.replace(/\{(\d+)\}/g, (_, n) => {
        const v = got[n] ?? "";
        const core = v.trim();
        const t = depth < 2 && core ? find(core, depth + 1) : null;
        return t == null ? v : v.replace(core, t);
      });
    }
    if (depth < 2) {                  // two sentences drawn as one text: each is looked up on its own
      const parts = text.split(/(?<=[.:;?!])\s+(?=\S)/);
      if (parts.length > 1) {
        const got = parts.map((x) => find(x, depth + 1));
        if (got.some((x) => x != null)) return got.map((x, i) => x ?? parts[i]).join(" ");
      }
    }
    return null;
  }

  /* One text as the picked language shows it; the spaces around it are kept. */
  function t(s) {
    const m = /^(\s*)([\s\S]*?)(\s*)$/.exec(String(s ?? ""));
    const core = m[2].replace(/\s+/g, " ");
    if (!core || !LETTER.test(core)) return s;
    if (collect) seen.add(core);
    if (lang === "en") return s;
    const out = find(core, 0);
    if (out == null) { missing.add(core); return s; }
    return m[1] + out + m[3];
  }

  const skipped = (el) => !el || Boolean(el.closest(SKIP));

  function text(node) {
    if (skipped(node.parentElement)) return;
    let r = texts.get(node);
    if (!r || node.data !== r.shown) { r = { en: node.data }; texts.set(node, r); }
    const to = lang === "en" ? r.en : t(r.en);
    if (lang === "en" && collect) t(r.en);
    r.shown = to;
    if (node.data !== to) node.data = to;
  }

  function attr(el) {
    if (skipped(el)) return;
    let map = attrs.get(el);
    ATTRS.forEach((a) => {
      if (!el.hasAttribute(a)) return;
      const cur = el.getAttribute(a);
      map = map || new Map();
      let r = map.get(a);
      if (!r || cur !== r.shown) r = { en: cur };
      const to = lang === "en" ? r.en : t(r.en);
      if (lang === "en" && collect) t(r.en);
      r.shown = to;
      map.set(a, r);
      if (cur !== to) el.setAttribute(a, to);
    });
    if (map) attrs.set(el, map);
  }

  function walk(root) {
    if (root.nodeType === Node.TEXT_NODE) { text(root); return; }
    if (root.nodeType !== Node.ELEMENT_NODE) return;
    if (skipped(root)) return;
    attr(root);
    const w = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, {
      acceptNode: (n) => (n.nodeType === Node.ELEMENT_NODE && n.matches(SKIP) ? NodeFilter.FILTER_REJECT
        : NodeFilter.FILTER_ACCEPT),
    });
    for (let n = w.nextNode(); n; n = w.nextNode()) {
      if (n.nodeType === Node.TEXT_NODE) text(n); else attr(n);
    }
  }

  new MutationObserver((list) => list.forEach((m) => {
    if (m.type === "childList") m.addedNodes.forEach(walk);
    else if (m.type === "characterData") text(m.target);
    else attr(m.target);
  })).observe(document.documentElement, {
    subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ATTRS,
  });

  async function load(code) {
    if (code === "en") { compile({}); return; }
    try {
      const r = await fetch(`/lang/${code}.json`, { headers: { Accept: "application/json" } });
      compile(r.ok ? await r.json() : {});
    } catch { compile({}); }
  }

  function pickers() {
    document.querySelectorAll("select[data-lang-pick]").forEach((s) => {
      if (!s.options.length) {
        s.innerHTML = LANGS.map(([c, n]) => `<option value="${c}" lang="${c}" translate="no">${n}</option>`).join("");
        s.addEventListener("change", () => set(s.value));
      }
      s.value = lang;
    });
  }

  /* Pick a language: every text on the page is drawn again in it, from the English it was drawn with. */
  async function set(code) {
    if (!LANGS.some(([c]) => c === code)) code = "en";
    lang = code;
    try { localStorage.setItem(KEY, code); } catch { /* not kept for the next visit */ }
    missing.clear();
    await load(code);
    document.documentElement.lang = code;
    walk(document.documentElement);
    pickers();
    document.documentElement.classList.remove("i18n-wait");
  }

  document.documentElement.lang = lang;
  if (lang !== "en") {               // no English flash before the catalog arrives (at most 2 s)
    document.documentElement.classList.add("i18n-wait");
    setTimeout(() => document.documentElement.classList.remove("i18n-wait"), 2000);
  }
  const ready = () => { pickers(); set(lang); };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", ready); else ready();

  return {
    t, set, langs: LANGS,
    lang: () => lang,
    missing: () => [...missing].sort(),
    seen: () => [...seen].sort(),
    collecting: (on) => { collect = on; seen.clear(); walk(document.documentElement); },
  };
})();
