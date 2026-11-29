#!/usr/bin/env python3
"""מנוע משחק הכרטיסיות: תזמון חזרות מרווחות ומעקב התקדמות.

Claude מריץ את הסקריפט במהלך המשחק בצ'אט. ענת לא צריכה להריץ אותו בעצמה.

פקודות:
  python3 -I משחק.py session [--mode recall|mc|reverse|mix] [--new N] [--max N]
        → בוחר כרטיסיות לסבב היום (JSON). חזרות שהגיע זמנן קודם, ואז חדשות.
  python3 -I משחק.py record <id> <recall|mc|reverse> <right|partial|wrong> [--note "..."]
        → רושם תוצאה ומעדכן את מועד החזרה הבא.
  python3 -I משחק.py anchor <id> "<העוגן של ענת>"     → שומר עוגן אישי (מחליף את שלי).
  python3 -I משחק.py card <id|מונח>                    → מציג כרטיסייה אחת.
  python3 -I משחק.py stats                             → מצב כללי, לפי פרק ולפי דרך למידה.
  python3 -I משחק.py validate                          → בודק את קובץ הכרטיסיות.
  python3 -I משחק.py add <file.json>                   → מוסיף כרטיסיות של פרק חדש.
אפשרות לכל הפקודות: --today YYYY-MM-DD (לבדיקות).
"""
import json
import random
import sys
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
CARDS = HERE / "כרטיסיות.json"
PROGRESS = HERE / "התקדמות.json"

MODES = ("recall", "mc", "reverse")
MODE_HE = {"recall": "אומרת", "mc": "בוחרת", "reverse": "הפוך"}
RESULTS = ("right", "partial", "wrong")
# מרווחים בימים לכל שלב (Leitner). שלב 0 = חדשה.
INTERVALS = {1: 1, 2: 3, 3: 7, 4: 14, 5: 21}
MAX_STAGE = 5
KNOWN_STAGE = 3       # "יודעת": הגיעה לשלב 3 ויש לפחות הצלחה אחת ב"אומרת"
MASTER_STAGE = 4      # "שולטת": שלב 4+ והצלחה בכל שלוש הדרכים
MC_STAGE_CAP = 2      # בחירה מתוך 4 (זיהוי) לא מקדמת מעבר לשלב 2

DEFAULT_SETTINGS = {
    "exam_date": "2027-02-15",
    "new_per_day": 12,
    "session_max": 25,
}


def load(path, default):
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return default


def save(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def get_today(args):
    if "--today" in args:
        return date.fromisoformat(args[args.index("--today") + 1])
    return date.today()


def opt(args, name, default=None, cast=str):
    if name in args:
        return cast(args[args.index(name) + 1])
    return default


def progress_state():
    p = load(PROGRESS, {})
    p.setdefault("settings", {})
    for k, v in DEFAULT_SETTINGS.items():
        p["settings"].setdefault(k, v)
    p.setdefault("cards", {})
    p.setdefault("days", {})
    return p


def card_state(p, cid):
    return p["cards"].setdefault(cid, {
        "stage": 0, "due": None, "modes": {m: 0 for m in MODES},
        "seen": 0, "lapses": 0, "last": None, "notes": [],
    })


def status(st):
    if st["stage"] == 0 and st["seen"] == 0:
        return "חדשה"
    if st["stage"] >= MASTER_STAGE and all(st["modes"][m] > 0 for m in MODES):
        return "שולטת"
    if st["stage"] >= KNOWN_STAGE and st["modes"]["recall"] > 0:
        return "יודעת"
    return "בלמידה"


def schedule(stage, today, exam):
    """מועד החזרה הבא. לא אחרי 3 ימים לפני הבחינה, כדי שכל מונח יחזור סמוך לבחינה."""
    due = today + timedelta(days=INTERVALS[max(1, stage)])
    last_review = exam - timedelta(days=3)
    if today < last_review and due > last_review:
        due = last_review
    return due


def by_id(cards):
    return {c["id"]: c for c in cards}


def resolve_similar(card, cards):
    """מונחים דומים (לבניית מסיחים קרובים בבחירה מתוך 4)."""
    names = {c["term"]: c for c in cards}
    out = []
    for name in card.get("similar", []):
        c = names.get(name)
        if c is None:  # התאמה חלקית
            c = next((x for x in cards if name in x["term"] or x["term"] in name), None)
        if c and c["id"] != card["id"]:
            out.append({"id": c["id"], "term": c["term"], "definition": c["definition"]})
    return out


def pick_mode(st, requested):
    if requested != "mix":
        return requested
    # במעורב: כרטיסייה בשלב מוקדם מתחילה בבחירה, ואז עוברת לשליפה חופשית.
    # דרך שעוד לא הצליחה בה מקבלת עדיפות, כדי שכל מונח יילמד בכל הדרכים.
    missing = [m for m in MODES if st["modes"][m] == 0]
    if st["stage"] <= 1 and st["modes"]["mc"] == 0:
        return "mc"
    if missing:
        return "recall" if "recall" in missing else missing[0]
    return random.choice(["recall", "recall", "reverse", "mc"])


def cmd_session(args):
    today = get_today(args)
    cards = load(CARDS, [])
    p = progress_state()
    s = p["settings"]
    exam = date.fromisoformat(s["exam_date"])
    mode = opt(args, "--mode", "mix")
    max_n = opt(args, "--max", s["session_max"], int)

    due = []
    for c in cards:
        st = card_state(p, c["id"])
        if st["due"] and date.fromisoformat(st["due"]) <= today:
            overdue = (today - date.fromisoformat(st["due"])).days
            interval = INTERVALS[max(1, st["stage"])]
            due.append((-(overdue / interval), -st["lapses"], random.random(), c))
    due.sort(key=lambda t: t[:3])
    due_cards = [t[3] for t in due]

    # אחרי יום שפוספס: פחות חדשות, כדי שהחזרות לא ייערמו.
    new_quota = opt(args, "--new", s["new_per_day"], int)
    if len(due_cards) > 40:
        new_quota = 0
    elif len(due_cards) > 25:
        new_quota = min(new_quota, 5)
    new_today = p["days"].get(today.isoformat(), {}).get("new", 0)
    new_quota = max(0, new_quota - new_today)

    picked = due_cards[:max_n]
    room = max(0, max_n - len(picked))
    new_cards = [c for c in cards if card_state(p, c["id"])["seen"] == 0]
    # מונחים מרכזיים קודם. "תוספת" (מופיע רק בגוף הטקסט, לא בשוליים ולא במדריך) בסוף.
    new_cards.sort(key=lambda c: bool(c.get("extra")))
    # סבב בין הפרקים (ערבוב), ובתוך פרק לפי סדר הסעיפים במדריך.
    by_ch = {}
    for c in new_cards:
        by_ch.setdefault(c["chapter"], []).append(c)
    rr = []
    while any(by_ch.values()):
        for ch in sorted(by_ch):
            if by_ch[ch]:
                rr.append(by_ch[ch].pop(0))
    new_pick = rr[: min(room, new_quota)]

    # ערבוב (interleaving): חזרות מכמה פרקים, וחדשות משולבות ביניהן.
    session = picked[:]
    random.shuffle(session)
    for i, c in enumerate(new_pick):
        session.insert(min(len(session), (i * 2) + 1), c)

    out = []
    for c in session:
        st = card_state(p, c["id"])
        mine = st.get("anchor_mine")
        out.append({
            "id": c["id"], "kind": c["kind"], "term": c["term"], "en": c["en"],
            "chapter": c["chapter"], "section": c.get("section", ""),
            "is_new": st["seen"] == 0, "status": status(st), "stage": st["stage"],
            # עברה את שלב הבחירה ועוד לא הצליחה לומר בעצמה: מוכנה ל"אומרת"
            "ready_for_recall": st["stage"] >= MC_STAGE_CAP and st["modes"]["recall"] == 0,
            "mode": pick_mode(st, mode),
            "definition": c["definition"], "key_points": c.get("key_points", []),
            "example": c.get("example", ""), "trap": c.get("trap", ""),
            "anchor": {"type": "שלך", "text": mine} if mine else c.get("anchor"),
            "similar": resolve_similar(c, cards), "link": c.get("link", ""),
        })
    total_new = len(new_cards)
    print(json.dumps({
        "today": today.isoformat(), "days_to_exam": (exam - today).days,
        "due_count": len(due_cards), "new_in_session": len(new_pick),
        "ready_for_recall": sum(1 for c in out if c["ready_for_recall"]),
        "new_left_total": total_new, "cards": out,
    }, ensure_ascii=False, indent=1))


def cmd_record(args):
    today = get_today(args)
    cid, mode, result = args[1], args[2], args[3]
    assert mode in MODES, f"mode must be one of {MODES}"
    assert result in RESULTS, f"result must be one of {RESULTS}"
    cards = by_id(load(CARDS, []))
    assert cid in cards, f"unknown card {cid}"
    p = progress_state()
    exam = date.fromisoformat(p["settings"]["exam_date"])
    st = card_state(p, cid)
    first = st["seen"] == 0
    already_today = st["last"] == today.isoformat()
    st["seen"] += 1
    st["last"] = today.isoformat()

    if result == "right":
        st["modes"][mode] += 1
        # רק ההצלחה הראשונה ביום מקדמת שלב. הצלחה אחרי טעות באותו סבב = חוזרת מחר.
        if not already_today:
            cap = MC_STAGE_CAP if mode == "mc" else MAX_STAGE
            if st["stage"] < cap:
                st["stage"] += 1
        st["stage"] = max(st["stage"], 1)
        st["due"] = schedule(st["stage"], today, exam).isoformat()
        requeue = False
    elif result == "partial":
        st["stage"] = max(1, min(st["stage"], 2))
        st["due"] = (today + timedelta(days=1)).isoformat()
        requeue = False
    else:
        if st["stage"] >= 2:
            st["lapses"] += 1
        st["stage"] = 1
        st["due"] = (today + timedelta(days=1)).isoformat()
        requeue = True  # למידה חוזרת: חוזרת עוד בסבב הזה עד תשובה נכונה

    note = opt(args, "--note")
    if note:
        st["notes"].append(f"{today.isoformat()} {MODE_HE[mode]}: {note}")
    day = p["days"].setdefault(today.isoformat(), {"new": 0, "reviews": 0, "right": 0, "wrong": 0})
    day["new" if first else "reviews"] += 1
    day.setdefault("partial", 0)
    day[{"right": "right", "partial": "partial", "wrong": "wrong"}[result]] += 1
    save(PROGRESS, p)
    print(json.dumps({"id": cid, "stage": st["stage"], "due": st["due"], "status": status(st),
                      "requeue_in_session": requeue, "modes": st["modes"]}, ensure_ascii=False))


def cmd_anchor(args):
    cid, text = args[1], args[2]
    assert cid in by_id(load(CARDS, [])), f"unknown card {cid}"
    p = progress_state()
    card_state(p, cid)["anchor_mine"] = text
    save(PROGRESS, p)
    print(f"נשמר העוגן שלך ל־{cid}")


def cmd_card(args):
    q = args[1]
    cards = load(CARDS, [])
    p = progress_state()
    hits = [c for c in cards if c["id"] == q] or [c for c in cards if q in c["term"]]
    for c in hits:
        st = card_state(p, c["id"])
        print(json.dumps({**c, "progress": st, "status": status(st)}, ensure_ascii=False, indent=1))


def cmd_stats(args):
    today = get_today(args)
    cards = load(CARDS, [])
    p = progress_state()
    exam = date.fromisoformat(p["settings"]["exam_date"])
    rows = {}
    modes = {}
    due = 0
    for c in cards:
        st = card_state(p, c["id"])
        ch = c["chapter"]
        rows.setdefault(ch, {"חדשה": 0, "בלמידה": 0, "יודעת": 0, "שולטת": 0})
        rows[ch][status(st)] += 1
        modes.setdefault(ch, {m: 0 for m in MODES})
        for m in MODES:
            modes[ch][m] += 1 if st["modes"][m] else 0
        if st["due"] and date.fromisoformat(st["due"]) <= today:
            due += 1
    weak = sorted((c for c in cards if card_state(p, c["id"])["lapses"] > 0),
                  key=lambda c: -card_state(p, c["id"])["lapses"])[:10]
    new_left = sum(r["חדשה"] for r in rows.values())
    per_day = p["settings"]["new_per_day"]
    print(json.dumps({
        "today": today.isoformat(), "days_to_exam": (exam - today).days, "due_today": due,
        "total": len(cards), "new_left": new_left,
        "ready_for_recall": sum(1 for c in cards if card_state(p, c["id"])["stage"] >= MC_STAGE_CAP
                                and card_state(p, c["id"])["modes"]["recall"] == 0),
        "days_to_finish_new_at_current_pace": -(-new_left // per_day) if per_day else None,
        "by_chapter": {str(k): v for k, v in sorted(rows.items())},
        "modes_succeeded_by_chapter": {str(k): {MODE_HE[m]: n for m, n in v.items()} for k, v in sorted(modes.items())},
        "weakest": [{"id": c["id"], "term": c["term"], "lapses": card_state(p, c["id"])["lapses"]} for c in weak],
        "last_days": dict(sorted(p["days"].items())[-7:]),
    }, ensure_ascii=False, indent=1))


REQUIRED = ("id", "kind", "term", "en", "chapter", "definition", "key_points", "anchor")


def validate(cards):
    errs = []
    ids = set()
    for c in cards:
        for k in REQUIRED:
            if not c.get(k):
                errs.append(f"{c.get('id')}: חסר {k}")
        if c.get("id") in ids:
            errs.append(f"{c['id']}: מזהה כפול")
        ids.add(c.get("id"))
        a = c.get("anchor") or {}
        if not a.get("text"):
            errs.append(f"{c.get('id')}: עוגן ריק")
    terms = {}
    for c in cards:
        terms.setdefault((c["term"], c["kind"]), []).append(c["id"])
    for (t, _), v in terms.items():
        if len(v) > 1:
            errs.append(f"מונח כפול: {t} {v}")
    return errs


def cmd_validate(args):
    cards = load(CARDS, [])
    errs = validate(cards)
    print("\n".join(errs) if errs else f"תקין: {len(cards)} כרטיסיות")
    sys.exit(1 if errs else 0)


def cmd_add(args):
    new = json.loads(Path(args[1]).read_text(encoding="utf-8"))
    cards = load(CARDS, [])
    have = {(c["term"], c["kind"]) for c in cards}
    added = [c for c in new if (c["term"], c["kind"]) not in have]
    errs = validate(cards + added)
    if errs:
        print("\n".join(errs))
        sys.exit(1)
    save(CARDS, cards + added)
    print(f"נוספו {len(added)} כרטיסיות (דולגו {len(new) - len(added)} שכבר קיימות)")


def main():
    args = sys.argv[1:]
    if not args:
        print(__doc__)
        return
    {"session": cmd_session, "record": cmd_record, "anchor": cmd_anchor, "card": cmd_card,
     "stats": cmd_stats, "validate": cmd_validate, "add": cmd_add}[args[0]](args)


if __name__ == "__main__":
    main()
