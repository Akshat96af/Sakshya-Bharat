import json, sys
from collections import defaultdict
rows = json.load(open(sys.argv[1], encoding="utf-8"))
g = defaultdict(list)
for r in rows:
    g[(r["lang"], r["digits"], r["reader"])].append(r)
NAMES = {"P0": "Paddle today", "P1": "Paddle script", "T1": "Tess eng+X", "T2": "Tess X+eng"}
print("| lang | digits | reader | numbers found (amt/bal/utr/acct/phone, of 6 each) | all 5 | invented numbers | word CER | rules amount right / BAL / WRONG | s |")
print("|---|---|---|---|---|---|---|---|---|")
tot = defaultdict(lambda: defaultdict(float))
for (lang, dg, rd), rs in g.items():
    ok = [r for r in rs if "error" not in r]
    c = lambda k: sum(1 for r in ok if r[k])
    allfive = sum(1 for r in ok if all(r[k] for k in ("amt", "bal", "utr", "a4", "phone")))
    inv = sum(r["invented"] for r in ok)
    cer = sum(r["cer"] for r in ok) / max(1, len(ok))
    ra = [r["rule_amt"] for r in ok]
    sec = sum(r["sec"] for r in rs) / len(rs)
    print(f"| {lang} | {dg} | {NAMES[rd]} | {c('amt')}/{c('bal')}/{c('utr')}/{c('a4')}/{c('phone')} | {allfive}/6 | {inv} | {cer:.2f} | "
          f"{ra.count('right')} / {ra.count('BALANCE')} / {ra.count('WRONG')} | {sec:.1f} |" + (f" errors {len(rs)-len(ok)}" if len(ok) < len(rs) else ""))
    t = tot[(dg, rd)]
    t["n"] += len(ok); t["five"] += allfive; t["inv"] += inv; t["cer"] += cer * len(ok)
    t["right"] += ra.count("right"); t["bal"] += ra.count("BALANCE"); t["wrong"] += ra.count("WRONG"); t["sec"] += sec * len(rs)
    for k in ("amt", "bal", "utr", "a4", "phone"):
        t["f_" + k] += c(k)
print("\n| digits | reader | pictures | all 5 numbers | each number found | invented numbers | word CER | rules amount right / BAL / WRONG | s per picture |")
print("|---|---|---|---|---|---|---|---|---|")
for (dg, rd), t in sorted(tot.items()):
    n = t["n"]
    each = sum(t["f_" + k] for k in ("amt", "bal", "utr", "a4", "phone")) / (5 * n)
    print(f"| {dg} | {NAMES[rd]} | {int(n)} | {int(t['five'])} ({t['five']/n:.0%}) | {each:.0%} | {int(t['inv'])} | {t['cer']/n:.2f} | "
          f"{int(t['right'])} / {int(t['bal'])} / {int(t['wrong'])} | {t['sec']/n:.1f} |")
