"""Answer plain-word questions about the hub from the asker's permitted numbers.

With ANTHROPIC_API_KEY set, Claude writes the answer from those numbers only. Without it, a small
keyword matcher answers the common questions. Either way, data outside the asker's roles is never read.
"""

import json
import os
import urllib.request

from .facts import allowed_facts

MODEL = os.environ.get("ASSISTANT_MODEL", "claude-sonnet-5-5")

KEYWORDS = [
    (
        ("inside", "headcount", "how many people", "occupancy", "busy"),
        "occupancy",
        lambda f: f"{f['inside_now']} people are inside now (safe limit {f['safe_limit']}).",
    ),
    (
        ("today", "happening"),
        "events",
        lambda f: (
            "Today: "
            + (
                "; ".join(
                    f"{e['title']} at {e['time']} in {e['space']} ({e['registered']} registered)"
                    for e in f["events_today"]
                )
                or "no events."
            )
        ),
    ),
    (
        ("upcoming", "next event", "this week", "registered"),
        "events",
        lambda f: (
            "Coming up: "
            + (
                "; ".join(
                    f"{e['title']}, {e['when']} ({e['registered']} registered)"
                    for e in f["upcoming_events"][:4]
                )
                or "nothing scheduled."
            )
        ),
    ),
    (
        ("proposal", "pitch", "review"),
        "events",
        lambda f: f"{f['proposals_waiting']} proposals are waiting for review.",
    ),
    (
        ("money", "revenue", "collected", "naira", "paid", "sales"),
        "money",
        lambda f: (
            f"₦{f['collected_this_month_naira']:,.0f} collected this month from {f['orders_this_month']} orders. {f['refunds_waiting']} refunds wait for approval."
        ),
    ),
    (
        ("course", "cohort", "enrol", "student"),
        "courses",
        lambda f: (
            "; ".join(
                f"{c['cohort']}: {c['enrolled']}/{c['capacity']} enrolled, starts {c['starts']}"
                for c in f["cohorts"]
            )
            or "No cohorts running."
        ),
    ),
    (
        ("network", "wifi", "wi-fi", "internet", "devices"),
        "network",
        lambda f: (
            f"Network is {f['network_status'].lower()} with {f['devices_connected']} devices connected."
        ),
    ),
    (
        ("inquir", "question", "follow"),
        "inquiries",
        lambda f: f"{f['inquiries_open']} inquiries are open, {f['inquiries_overdue']} overdue.",
    ),
]


def _rule_answer(question, facts):
    q = question.lower()
    parts, blocked = [], False
    for words, area, say in KEYWORDS:
        if any(w in q for w in words):
            if area in facts:
                parts.append(say(facts[area]))
            else:
                blocked = True
    if parts:
        return " ".join(dict.fromkeys(parts))
    if blocked:
        return "That's outside what your role can see. Ask someone who holds that role."
    return "I can answer about events, who's inside, courses, money, the network and inquiries, as far as your role allows. Try “What's happening today?”"


def _model_answer(question, facts, key):
    body = {
        "model": MODEL,
        "max_tokens": 400,
        "system": "You answer staff questions about CoLab Jos, a tech hub in Nigeria. Use ONLY the JSON facts given. If the answer isn't in them, say "
        "it's outside what this person's role can see or not recorded. Be brief and plain. Amounts are naira.",
        "messages": [
            {"role": "user", "content": f"Facts: {json.dumps(facts, default=str)}\n\nQuestion: {question}"}
        ],
    }
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=json.dumps(body).encode(),
        method="POST",
        headers={"x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=30) as r:  # noqa: S310 (fixed https host)
        return "".join(b.get("text", "") for b in json.loads(r.read())["content"])


def answer(user, question):
    facts = allowed_facts(user)
    key = os.environ.get("ANTHROPIC_API_KEY")
    if key and facts:
        try:
            return _model_answer(question, facts, key), list(facts), True
        except Exception:  # noqa: BLE001  (fall back to the rules if the API is unreachable)
            pass
    return _rule_answer(question, facts), list(facts), False


def draft_announcement(event):
    return (
        f"📣 {event.title}\n\n{event.when} at {event.space}, CoLab Jos.\n\n{event.description[:240]}\n\n"
        f"Register free on the CoLab Jos events page. Places are limited."
    )
