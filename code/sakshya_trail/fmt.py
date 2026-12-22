"""Plain-English formats shared by the engine, papers and screens (D-35: Indian number format, IST dates).

Pure functions, no locale settings: the same input gives the same text on every PC.
"""

from datetime import date, datetime

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def fmt_rs(paise: int) -> str:
    """Integer paise as rupees in the Indian format: 20654300 -> "Rs 2,06,543"; 6944697 -> "Rs 69,446.97"."""
    sign = "-" if paise < 0 else ""
    rupees, ps = divmod(abs(paise), 100)
    digits = str(rupees)
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        digits = ",".join(groups) + "," + tail
    return f"{sign}Rs {digits}" + (f".{ps:02d}" if ps else "")


def fmt_date(d: date | datetime) -> str:
    """15 Dec 2024."""
    return f"{d.day} {_MONTHS[d.month - 1]} {d.year}"


def fmt_hm(ts: datetime) -> str:
    """14:22 (the time as written in the document, IST)."""
    return f"{ts:%H:%M}"


def fmt_when(ts: datetime) -> str:
    """14:22 on 15 Dec 2024."""
    return f"{fmt_hm(ts)} on {fmt_date(ts)}"
