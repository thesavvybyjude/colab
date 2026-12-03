"""Fill an empty database with a believable week at CoLab Jos: one person per role, events, a course,
members, visitors, payments and network readings. Local and demo use only."""

from datetime import datetime, time, timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

PASSWORD = "colab-demo-2026"
PEOPLE = [
    ("halima", "Halima", "Gyang", "ops"),
    ("ada", "Ada", "Musa", "events"),
    ("blessing", "Blessing", "Pam", "reception"),
    ("jude", "Jude", "Thompson", "courses"),
    ("kemi", "Kemi", "Adeyemi", "media"),
    ("samuel", "Samuel", "Bako", "finance"),
    ("peter", "Peter", "Dung", "network"),
    ("lily", "Lily", "Dung", "host"),
    ("amaka", "Amaka", "Obi", "member"),
]


class Command(BaseCommand):
    help = "Load demo data (refuses to run when DEBUG is off)."

    def handle(self, *args, **opts):
        from django.conf import settings

        if not settings.DEBUG:
            raise CommandError("Demo data is for local and demo databases only (DJANGO_DEBUG=true).")
        from access.services import enter, sign_in_visitor
        from accounts.models import RoleGrant
        from courses.models import Attendance, Cohort, Course
        from courses.services import add_session, enrol
        from events.models import Event, Space
        from facilities.models import Resource
        from membership.models import Membership, MembershipPlan
        from network.models import Device, HealthSample, NetworkPolicy
        from network.views import DEFAULT_POLICIES
        from payments.gateways import Verified
        from payments.services import confirm, log_cash
        from reception.models import Answer, Inquiry
        from ticketing.models import TicketType
        from ticketing.services import buy, check_in

        User = get_user_model()
        if User.objects.filter(username="halima").exists():
            self.stdout.write("Demo data already loaded.")
            return
        tz, today, now = timezone.get_current_timezone(), timezone.localdate(), timezone.now()
        at = lambda d, h, m=0: datetime.combine(today + timedelta(days=d), time(h, m), tz)  # noqa: E731
        u = {}
        for i, (name, first, last, role) in enumerate(PEOPLE):
            u[name] = User.objects.create_user(
                name,
                f"{name}@colabjos.example",
                PASSWORD,
                first_name=first,
                last_name=last,
                phone=f"+23480310000{i:02d}",
                role="admin" if role == "ops" else "member",
            )
            RoleGrant.objects.create(user=u[name], role=role)
        hall, lab, room = (
            Space.objects.get_or_create(name=n, defaults={"capacity": c})[0]
            for n, c in [("Main hall", 80), ("Build lab", 30), ("Meeting room", 12)]
        )
        Resource.objects.get_or_create(name="Projector A")

        events = [
            (
                "Intro to AI Engineering",
                "A hands-on evening building your first LLM app.",
                hall,
                at(0, 17),
                at(0, 20),
                "Jude Thompson",
                60,
                [("Free", 0, 60)],
            ),
            (
                "Jos Design Jam",
                "Designers and developers redesign a local business's app in one evening.",
                hall,
                at(3, 16),
                at(3, 19),
                "Lily Dung",
                40,
                [("Early bird", 2000, 10), ("General", 3500, 30)],
            ),
            (
                "Flutter Study Group",
                "Weekly study group: state management this week.",
                lab,
                at(5, 15),
                at(5, 17),
                "Lily Dung",
                25,
                [],
            ),
            (
                "Startup Clinic",
                "Bring your pitch; get feedback from founders.",
                room,
                at(8, 10),
                at(8, 12),
                "CoLab Jos",
                12,
                [("Seat", 1500, 12)],
            ),
        ]
        evs = []
        for title, desc, sp, s, e, host, cap, types in events:
            ev = Event.objects.create(
                title=title,
                description=desc,
                space=sp,
                start=s,
                end=e,
                host_name=host,
                status="approved",
                capacity=cap,
                submitted_by=u["lily"] if host == "Lily Dung" else u["ada"],
                decided_by=u["ada"],
                decided_at=now,
            )
            for n, p, places in types:
                TicketType.objects.create(event=ev, name=n, price_kobo=p * 100, places=places)
            evs.append(ev)
        Event.objects.create(
            title="Robotics for Teens",
            description="Build a line-following robot.",
            space=lab,
            start=at(10, 10),
            end=at(10, 13),
            host_name="Lily Dung",
            status="submitted",
            submitted_by=u["lily"],
            capacity=20,
        )
        names = [
            "Bitrus Danjuma",
            "Emeka Okafor",
            "Zainab Yusuf",
            "Daniel Pam",
            "Ruth Gyang",
            "Musa Ibrahim",
            "Ifeoma Eze",
            "Tunde Bello",
            "Grace Choji",
            "Joseph Dalyop",
        ]
        for i, n in enumerate(names):
            out, _ = buy(evs[0], evs[0].ticket_types.first(), n, f"0806555{1000 + i}")
            if i < 6:
                check_in(out.registration, u["blessing"])
            out, order = buy(
                evs[1],
                evs[1].ticket_types.last(),
                n,
                f"0806555{1000 + i}",
                f"{n.split()[0].lower()}@example.com",
            )
            if order and i < 7:
                confirm(
                    order.reference,
                    Verified(True, order.amount_kobo, round(order.amount_kobo * 0.015) + 10000, f"PS{i}"),
                    "demo",
                )
        plans = [
            MembershipPlan.objects.create(name=n, kind=k, price_kobo=p * 100, desk_days=d, description=t)
            for n, k, p, d, t in [
                ("Community", "community", 5000, None, "Events, member prices, the Slack"),
                ("Flex desk", "desk", 25000, 12, "12 desk days a month"),
                ("Dedicated desk", "desk", 60000, None, "Your own desk, every day"),
                ("Student", "student", 8000, 8, "8 desk days, with a student ID"),
            ]
        ]
        Membership.objects.create(
            user=u["amaka"],
            plan=plans[1],
            status="active",
            starts=today - timedelta(days=18),
            ends=today + timedelta(days=11),
            desk_days_used=5,
        )
        course = Course.objects.create(
            title="AI Engineering",
            summary="Twelve sessions from prompts to agents",
            description="Build real LLM apps: prompting, tools, retrieval, agents and evaluation.",
            level="Intermediate",
            price_kobo=120_000_00,
            instalments=True,
            published=True,
        )
        cohort = Cohort.objects.create(
            course=course,
            name="Cohort 3",
            starts=today - timedelta(days=21),
            ends=today + timedelta(days=60),
            capacity=24,
            space=lab,
            coordinator=u["jude"],
        )
        sessions = [
            add_session(cohort, n, t, at(d, 18), at(d, 20))
            for n, t, d in [
                (1, "Prompts that work", -21),
                (2, "Structured output", -14),
                (3, "Evaluation", -7),
                (4, "Tools and function calling", 2),
                (5, "Retrieval", 9),
            ]
        ]
        for i, n in enumerate(["Amaka Obi", "Kemi Ade", "Tunde Bello", "Grace Choji", "Daniel Pam"]):
            e, order = enrol(
                cohort,
                n,
                "0803123456" + str(7 + i) if i == 0 else f"080399900{i:02d}",
                user=u["amaka"] if i == 0 else None,
                instalment=i % 2 == 1,
            )
            if order:
                confirm(order.reference, Verified(True, order.amount_kobo, 200000, f"CS{i}"), "demo")
            for s in sessions[:3]:
                Attendance.objects.create(session=s, enrolment=e, present=not (i == 3 and s.number > 1))
        log_cash("Membership: Flex desk", "Joseph Gyang", 25_000_00, "pos", u["blessing"])
        for n, p, v in [("Emeka Okafor", "tour", "Blessing"), ("Zainab Yusuf", "interview", "Ada Musa")]:
            sign_in_visitor(n, "", p, v, u["blessing"])
        enter("Amaka Obi", "member", by=u["blessing"], user=u["amaka"])
        Inquiry.objects.create(
            name="Daniel Pam",
            phone="+2348031112222",
            topic="membership",
            question="Do you have a team plan for 4 people?",
            channel="walk_in",
            owner=u["blessing"],
            follow_up_on=today - timedelta(days=1),
        )
        Inquiry.objects.create(
            name="Nanret Bulus",
            phone="+2348035556666",
            topic="hosting",
            question="Can I host a women-in-tech meetup in January?",
            follow_up_on=today + timedelta(days=2),
        )
        Answer.objects.create(question="Opening hours", answer="Monday to Saturday, 09:00 to 19:00.")
        for net, d in DEFAULT_POLICIES.items():
            NetworkPolicy.objects.get_or_create(network=net, defaults=d)
        for h in range(9):
            t = timezone.localtime().replace(hour=8, minute=30) + timedelta(hours=h)
            if t > timezone.now():
                break
            for ap, base in [("Main hall AP", 24), ("Build lab AP", 18), ("Lounge AP", 12)]:
                HealthSample.objects.create(
                    at=t, access_point=ap, devices=base + h * 2, bandwidth_pct=min(40 + h * 5, 88)
                )
        for ap, n in [("Main hall AP", 28), ("Build lab AP", 21), ("Lounge AP", 14)]:
            HealthSample.objects.create(access_point=ap, devices=n, bandwidth_pct=62)
        Device.objects.create(mac="a4:5e:60:c2:9f:21", network="staff", known=False)
        Device.objects.create(
            mac="3c:22:fb:10:aa:01",
            network="staff",
            known=True,
            name="Front desk laptop",
            owner=u["blessing"],
        )
        self.stdout.write(
            self.style.SUCCESS(
                f"Demo loaded. Sign in as halima, ada, blessing, jude, kemi, samuel, peter, lily or amaka, password {PASSWORD}"
            )
        )
