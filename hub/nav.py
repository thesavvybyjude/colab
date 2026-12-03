"""The staff sidebar: each role sees its own section. Links to screens not built yet are skipped."""

from django.urls import NoReverseMatch, reverse

NAV = [
    (
        "ops",
        "Ops",
        [
            ("Today at the hub", "hub:today"),
            ("People", "hub:people"),
            ("Approvals", "hub:approvals"),
            ("Audit log", "hub:audit"),
            ("Reports", "reports:home"),
            ("Hub settings", "hub:settings"),
        ],
    ),
    (
        "events",
        "Events",
        [
            ("Waiting for review", "review_list"),
            ("All events", "ticketing:admin_events"),
            ("Attendance", "ticketing:attendance"),
            ("Publicity", "publishing:home"),
            ("Hub calendar", "facilities:calendar"),
        ],
    ),
    (
        "reception",
        "Front desk",
        [
            ("Check-in", "ticketing:checkin_pick"),
            ("Scan tickets", "ticketing:scanner"),
            ("Visitor sign-in", "access:visitors"),
            ("Who's inside", "access:inside"),
            ("Inquiries", "reception:inquiries"),
            ("Members", "membership:members"),
            ("Log a payment", "payments:cash"),
        ],
    ),
    (
        "courses",
        "Courses",
        [
            ("Courses", "courses:staff_list"),
            ("Enrolments", "courses:enrolments"),
            ("Hub calendar", "facilities:calendar"),
        ],
    ),
    (
        "media",
        "Media",
        [
            ("Templates", "publishing:templates"),
            ("Waiting for approval", "publishing:approvals"),
            ("Post schedule", "publishing:schedule"),
            ("Email", "comms:campaigns"),
            ("Audiences", "comms:audiences"),
        ],
    ),
    (
        "finance",
        "Finance",
        [
            ("Payments", "payments:orders"),
            ("Refunds", "payments:refunds"),
            ("Reconciliation", "payments:reconcile"),
            ("Ledger", "payments:ledger"),
        ],
    ),
    (
        "network",
        "IT and network",
        [
            ("Network health", "network:health"),
            ("Devices", "network:devices"),
            ("Wi-Fi access", "network:wifi"),
        ],
    ),
    ("host", "Hosting", [("My proposals", "my_proposals"), ("Pitch an event", "propose")]),
    (
        "member",
        "Me",
        [
            ("My tickets", "me:tickets"),
            ("My courses", "courses:mine"),
            ("Membership", "membership:mine"),
            ("Profile", "me:profile"),
            ("Notifications", "comms:preferences"),
        ],
    ),
]


def nav_for(user, path):
    out = []
    for role, label, items in NAV:
        if not user.has_role(role) or (role == "member" and user.is_ops):
            continue
        links = []
        for text, name in items:
            try:
                url = reverse(name)
            except NoReverseMatch:
                continue
            links.append(
                {
                    "text": text,
                    "url": url,
                    "current": path == url or (url != "/" and path.startswith(url) and len(url) > 1),
                }
            )
        if links:
            out.append({"label": label, "links": links})
    return out


def context(request):
    if not request.user.is_authenticated:
        return {}
    return {"staff_nav": nav_for(request.user, request.path)}
