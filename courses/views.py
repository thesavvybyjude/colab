from datetime import datetime

from django import forms
from django.contrib import messages
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html

from hub import ui
from hub.access import role_required
from payments.views import FULFILMENT_URLS
from registrations.forms import RegistrationForm
from registrations.phone import normalise_phone

from .models import Attendance, Cohort, Course, Enrolment, Material, Session
from .services import Clash, add_session, enrol, finish_cohort, pay_balance, progress

FULFILMENT_URLS["enrolment"] = lambda o: reverse("courses:enrolled", args=[o.reference])


# ---------- Public ----------
def catalogue(request):
    courses = Course.objects.filter(published=True).prefetch_related("cohorts")
    return render(request, "courses/catalogue.html", {"courses": courses})


class EnrolForm(RegistrationForm):
    instalment = forms.BooleanField(required=False, label="Pay in two instalments")


def course_page(request, pk):
    c = get_object_or_404(Course, pk=pk, published=True)
    cohorts = [h for h in c.cohorts.all() if h.starts >= timezone.localdate()]
    form = EnrolForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        cohort = get_object_or_404(Cohort, pk=request.POST.get("cohort"), course=c)
        d = form.cleaned_data
        try:
            e, order = enrol(cohort, d["name"], d["phone"], d["email"], request.user, d["instalment"])
        except Exception as exc:  # noqa: BLE001  (Full)
            if exc.__class__.__name__ != "Full":
                raise
            form.add_error(None, f"{cohort.name} is full.")
        else:
            if order:
                return redirect("payments:start", order.reference)
            messages.success(request, f"You're enrolled in {cohort}.")
            return redirect("courses:course", pk)
    return render(request, "courses/course.html", {"c": c, "cohorts": cohorts, "form": form})


def enrolled(request, ref):
    from payments.models import Order

    o = get_object_or_404(Order, reference=ref, item_type="enrolment", status="paid")
    e = Enrolment.objects.select_related("cohort__course", "cohort__space").get(pk=o.item_id)
    return render(request, "courses/enrolled.html", {"e": e, "order": o})


def certificate(request, code):
    e = get_object_or_404(
        Enrolment.objects.select_related("cohort__course"), certificate_code=code, status="completed"
    )
    return render(request, "courses/certificate.html", {"e": e})


# ---------- Coordinator ----------
class CourseForm(forms.ModelForm):
    price = forms.IntegerField(min_value=0, label="Price (₦)")

    class Meta:
        model = Course
        fields = [
            "title",
            "summary",
            "description",
            "level",
            "instalments",
            "min_attendance_pct",
            "certificates",
            "published",
        ]
        widgets = {"description": forms.Textarea(attrs={"rows": 5})}


class CohortForm(forms.ModelForm):
    class Meta:
        model = Cohort
        fields = ["name", "starts", "ends", "capacity", "space"]
        widgets = {
            "starts": forms.DateInput(attrs={"type": "date"}),
            "ends": forms.DateInput(attrs={"type": "date"}),
        }


class SessionForm(forms.Form):
    number = forms.IntegerField(min_value=1)
    title = forms.CharField(max_length=200)
    day = forms.DateField(widget=forms.DateInput(attrs={"type": "date"}))
    start = forms.TimeField(widget=forms.TimeInput(attrs={"type": "time"}))
    end = forms.TimeField(widget=forms.TimeInput(attrs={"type": "time"}))


class MaterialForm(forms.ModelForm):
    class Meta:
        model = Material
        fields = ["title", "kind", "link", "file", "due", "session"]
        widgets = {"due": forms.DateInput(attrs={"type": "date"})}


@role_required("courses")
def staff_list(request):
    rows = []
    for c in Course.objects.prefetch_related("cohorts"):
        for h in c.cohorts.all() or [None]:
            rows.append(
                [
                    ui.link(c.title, reverse("courses:edit", args=[c.pk])),
                    ui.link(h.name, reverse("courses:cohort", args=[h.pk])) if h else "—",
                    f"{h.starts:%d %b}–{h.ends:%d %b}" if h else "—",
                    f"{h.enrolled_count} of {h.capacity}" if h else "—",
                    ui.tag("Published", "good") if c.published else ui.tag("Draft"),
                ]
            )
    return ui.page(
        request,
        "Courses",
        lede="Multi-week learning: courses, cohorts and sessions.",
        actions=[("New course", reverse("courses:new"))],
        cols=[("Course", ""), ("Cohort", ""), ("Dates", ""), ("Enrolled", "num"), ("", "")],
        rows=rows,
        empty="No courses yet.",
    )


@role_required("courses")
def edit(request, pk=None):
    c = get_object_or_404(Course, pk=pk) if pk else None
    form = CourseForm(request.POST or None, instance=c, initial={"price": c.price_naira if c else 0})
    cohort_form = CohortForm(request.POST or None, prefix="h") if c else None
    if request.method == "POST":
        if "h-name" in request.POST and cohort_form.is_valid():
            h = cohort_form.save(commit=False)
            h.course, h.coordinator = c, request.user
            h.save()
            return redirect("courses:cohort", h.pk)
        if "h-name" not in request.POST and form.is_valid():
            c = form.save(commit=False)
            c.price_kobo = form.cleaned_data["price"] * 100
            c.save()
            messages.success(request, "Course saved.")
            return redirect("courses:edit", c.pk)
    aside = (
        render_to_string("courses/cohort_form.html", {"form": cohort_form, "c": c}, request=request)
        if c
        else ""
    )
    return ui.form_page(
        request,
        c.title if c else "New course",
        form,
        back=(reverse("courses:staff_list"), "Courses"),
        submit="Save course",
        aside=aside,
    )


@role_required("courses")
def cohort(request, pk):
    h = get_object_or_404(Cohort.objects.select_related("course", "space"), pk=pk)
    sform, mform = SessionForm(prefix="s"), MaterialForm(prefix="m")
    mform.fields["session"].queryset = h.sessions.all()
    if request.method == "POST":
        if request.POST.get("action") == "finish":
            done = finish_cohort(h, request.user)
            messages.success(
                request,
                f"{len(done)} completed" + (" and got certificates." if h.course.certificates else "."),
            )
        elif "s-title" in request.POST:
            sform = SessionForm(request.POST, prefix="s")
            if sform.is_valid():
                d, tz = sform.cleaned_data, timezone.get_current_timezone()
                try:
                    add_session(
                        h,
                        d["number"],
                        d["title"],
                        datetime.combine(d["day"], d["start"], tz),
                        datetime.combine(d["day"], d["end"], tz),
                        request.user,
                    )
                    messages.success(request, "Session added and the room is booked.")
                except Clash as e:
                    messages.error(request, e.message)
        elif "m-title" in request.POST:
            mform = MaterialForm(request.POST, request.FILES, prefix="m")
            if mform.is_valid():
                m = mform.save(commit=False)
                m.cohort = h
                m.save()
        return redirect("courses:cohort", pk)
    return render(
        request,
        "courses/cohort.html",
        {
            "h": h,
            "sessions": h.sessions.all(),
            "materials": h.materials.all(),
            "sform": sform,
            "mform": mform,
            "enrolments": h.enrolments.exclude(status="cancelled"),
            "now": timezone.now(),
        },
    )


@role_required("courses")
def session_attendance(request, pk):
    s = get_object_or_404(Session.objects.select_related("cohort__course"), pk=pk)
    enrolments = s.cohort.enrolments.filter(status__in=["active", "completed"])
    if request.method == "POST":
        for e in enrolments:
            Attendance.objects.update_or_create(
                session=s, enrolment=e, defaults={"present": request.POST.get(f"e{e.pk}") == "present"}
            )
        messages.success(request, "Attendance saved.")
        return redirect("courses:cohort", s.cohort_id)
    marks = {a.enrolment_id: a.present for a in s.attendance.all()}
    rows = [{"e": e, "present": marks.get(e.pk), "p": progress(e)} for e in enrolments]
    return render(request, "courses/attendance.html", {"s": s, "rows": rows})


@role_required("courses")
def enrolments(request):
    show = request.GET.get("show", "all")
    qs = Enrolment.objects.select_related("cohort__course").exclude(status="cancelled")
    items = [e for e in qs if show != "owing" or e.owes_kobo]
    base = reverse("courses:enrolments")
    rows = [
        [
            e.name,
            e.phone,
            str(e.cohort),
            ui.tag(e.get_status_display(), "good" if e.status in ("active", "completed") else "warn"),
            format_html(
                "{}<br><span class='meta'>{}</span>",
                ui.naira(e.paid_kobo),
                f"owes {ui.naira(e.owes_kobo)}" if e.owes_kobo else "paid in full",
            ),
        ]
        for e in items
    ]
    return ui.page(
        request,
        "Enrolments",
        lede="Who's in each cohort, and who still owes.",
        filters=[
            ("All", f"{base}?show=all", show == "all"),
            ("Owing", f"{base}?show=owing", show == "owing"),
        ],
        cols=[("Student", ""), ("Phone", ""), ("Cohort", ""), ("Status", ""), ("Paid", "num")],
        rows=rows,
        empty="No enrolments.",
    )


# ---------- Students ----------
def my_courses(request):
    if not request.user.is_authenticated:
        return redirect(f"{reverse('login')}?next={request.path}")
    q = Q(user=request.user)
    if n := normalise_phone(request.user.phone or ""):
        q |= Q(phone=n)
    if request.method == "POST":
        e = get_object_or_404(Enrolment.objects.filter(q), pk=request.POST["enrolment"])
        return redirect("payments:start", pay_balance(e).reference)
    items = []
    for e in (
        Enrolment.objects.filter(q)
        .exclude(status="cancelled")
        .select_related("cohort__course", "cohort__space")
    ):
        nxt = e.cohort.sessions.filter(start__gte=timezone.now()).first()
        due = e.cohort.materials.filter(kind="exercise", due__gte=timezone.localdate()).first()
        items.append(
            {"e": e, "p": progress(e), "next": nxt, "due": due, "materials": e.cohort.materials.all()[:6]}
        )
    return render(request, "courses/mine.html", {"items": items})
