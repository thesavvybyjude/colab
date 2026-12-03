"""Event and course graphics drawn as SVG from the record itself: nothing to retype, nothing to get wrong."""

from django.utils import timezone
from django.utils.html import escape

PALETTES = {
    "bold": {"bg": "#0f5c43", "fg": "#ffffff", "accent": "#b8f0d6", "muted": "#cfe9dd"},
    "clean": {"bg": "#fafaf7", "fg": "#1c1b19", "accent": "#0f5c43", "muted": "#6b675f"},
    "night": {"bg": "#151614", "fg": "#f4f2ec", "accent": "#5fd3a5", "muted": "#a8a59d"},
}


def _wrap(text, width):
    words, lines, line = text.split(), [], ""
    for w in words:
        if len(line) + len(w) + 1 > width and line:
            lines.append(line)
            line = w
        else:
            line = f"{line} {w}".strip()
    lines.append(line)
    return lines[:4]


def facts(pub):
    if pub.event_id:
        e = pub.event
        s, f = timezone.localtime(e.start), timezone.localtime(e.end)
        price = (
            "Free"
            if not e.ticket_types.filter(price_kobo__gt=0).exists()
            else f"From ₦{min(t.price_naira for t in e.ticket_types.all()):,}"
        )
        return {
            "kicker": f"{s:%A}".upper(),
            "title": e.title,
            "line1": f"{s:%-d %B} · {s:%H:%M}–{f:%H:%M}",
            "line2": f"{e.space}, CoLab Jos",
            "cta": f"{price} · Register at colabjos",
        }
    c = pub.course
    h = c.cohorts.filter(starts__gte=timezone.localdate()).first()
    return {
        "kicker": "NEW COHORT" if h else "COURSE",
        "title": c.title,
        "line1": f"Starts {h.starts:%-d %B}" if h else c.level,
        "line2": f"{h.space}, CoLab Jos" if h else "CoLab Jos",
        "cta": (f"₦{c.price_naira:,}" if c.price_kobo else "Free") + " · Enrol at colabjos",
    }


def svg(pub, size="post"):
    w, h = (1080, 1080) if size == "post" else (1080, 1920)
    p, d = PALETTES[pub.style], facts(pub)
    top = 160 if size == "post" else 520
    title_size = 92 if len(d["title"]) < 28 else 76
    lines = _wrap(d["title"], 18 if title_size == 92 else 22)
    t = "".join(
        f'<tspan x="96" dy="{0 if i == 0 else title_size * 1.08:.0f}">{escape(line)}</tspan>'
        for i, line in enumerate(lines)
    )
    y2 = top + 120 + title_size * 1.08 * len(lines)
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" font-family="Inter, Helvetica, Arial, sans-serif">
<rect width="{w}" height="{h}" fill="{p["bg"]}"/>
<circle cx="{w - 120}" cy="{h - 140}" r="260" fill="{p["accent"]}" opacity="0.14"/>
<text x="96" y="96" fill="{p["fg"]}" font-size="34" font-weight="700">CoLab <tspan fill="{p["accent"]}">Jos</tspan></text>
<text x="96" y="{top}" fill="{p["accent"]}" font-size="30" font-weight="700" letter-spacing="6">{escape(d["kicker"])}</text>
<text x="96" y="{top + 110}" fill="{p["fg"]}" font-size="{title_size}" font-weight="800" letter-spacing="-2">{t}</text>
<text x="96" y="{y2 + 40}" fill="{p["fg"]}" font-size="40" font-weight="500">{escape(d["line1"])}</text>
<text x="96" y="{y2 + 100}" fill="{p["muted"]}" font-size="34">{escape(d["line2"])}</text>
<rect x="96" y="{h - 200}" width="{w - 192}" height="96" rx="48" fill="{p["fg"]}"/>
<text x="{w / 2}" y="{h - 140}" fill="{p["bg"]}" font-size="32" font-weight="700" text-anchor="middle">{escape(d["cta"])}</text>
</svg>"""


def caption(pub):
    d = facts(pub)
    tag = "#ColabJos #Jos #TechInJos"
    return f"{d['title']}\n\n{d['line1']}\n{d['line2']}\n\n{d['cta'].split(' · ')[0]}. Link in bio.\n\n{tag}"
