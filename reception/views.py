from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html

from hub import ui
from hub.access import role_required
from hub.services import audit
from registrations.phone import normalise_phone

from .models import Answer, Inquiry, InquiryNote


class AskForm(forms.ModelForm):
    class Meta:
        model = Inquiry
        fields = ["name", "phone", "email", "topic", "question"]
        labels = {
            "name": "Your name",
            "phone": "Phone number",
            "email": "Email (optional)",
            "topic": "What's it about",
            "question": "Your question",
        }
        widgets = {"question": forms.Textarea(attrs={"rows": 4})}

    def clean_phone(self):
        if (n := normalise_phone(self.cleaned_data["phone"])) is None:
            raise forms.ValidationError("Enter a valid phone number.")
        return n


class StaffInquiryForm(AskForm):
    class Meta(AskForm.Meta):
        fields = ["name", "phone", "email", "channel", "topic", "question"]


class ManageForm(forms.ModelForm):
    note = forms.CharField(widget=forms.Textarea(attrs={"rows": 2}), required=False, label="Add a note")

    class Meta:
        model = Inquiry
        fields = ["owner", "follow_up_on", "status"]
        widgets = {"follow_up_on": forms.DateInput(attrs={"type": "date"})}

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.fields["owner"].queryset = (
            get_user_model()
            .objects.filter(is_active=True, role_grants__role__in=["reception", "ops", "events"])
            .distinct()
        )


def ask(request):
    """Public: ask the CoLab team a question. No account needed."""
    form = AskForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        i = form.save(commit=False)
        i.channel = Inquiry.Channel.WEB
        i.follow_up_on = timezone.localdate() + timezone.timedelta(days=2)
        i.save()
        return render(request, "reception/asked.html", {"inquiry": i})
    return render(request, "reception/ask.html", {"form": form})


@role_required("reception")
def inquiries(request):
    tab = request.GET.get("tab", "open")
    qs = Inquiry.objects.select_related("owner")
    open_qs = qs.exclude(status="done")
    shown = {
        "open": open_qs,
        "mine": open_qs.filter(owner=request.user),
        "done": qs.filter(status="done"),
    }.get(tab, open_qs)
    base = reverse("reception:inquiries")
    rows = []
    for i in shown[:200]:
        state = (
            ui.tag("Overdue", "done")
            if i.overdue
            else ui.tag(i.get_status_display(), "good" if i.status == "new" else "")
        )
        rows.append(
            [
                format_html(
                    "{}<br><span class='meta'>{}</span>",
                    ui.link(f"{i.get_topic_display()}: {i.name}", reverse("reception:inquiry", args=[i.pk])),
                    i.get_channel_display(),
                ),
                i.owner.display_name if i.owner else "Unassigned",
                i.follow_up_on.strftime("%d %b") if i.follow_up_on else "—",
                state,
            ]
        )
    return ui.page(
        request,
        "Inquiries",
        lede="Every question gets an owner and a follow-up date.",
        actions=[("Log a walk-in or call", reverse("reception:new"))],
        filters=[
            (f"Open ({open_qs.count()})", f"{base}?tab=open", tab == "open"),
            (f"Mine ({open_qs.filter(owner=request.user).count()})", f"{base}?tab=mine", tab == "mine"),
            ("Done", f"{base}?tab=done", tab == "done"),
        ],
        cols=[("Question", ""), ("Owner", ""), ("Follow up", ""), ("Status", "")],
        rows=rows,
        empty="No inquiries here.",
    )


@role_required("reception")
def new_inquiry(request):
    form = StaffInquiryForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        i = form.save(commit=False)
        i.owner, i.follow_up_on = request.user, timezone.localdate() + timezone.timedelta(days=1)
        i.save()
        audit(
            request.user,
            "inquiry.created",
            f"{request.user.display_name} logged an inquiry from {i.name}",
            target=("inquiry", i.pk),
        )
        return redirect("reception:inquiry", i.pk)
    return ui.form_page(
        request,
        "Log a walk-in or call",
        form,
        back=(reverse("reception:inquiries"), "Inquiries"),
        submit="Save",
    )


@role_required("reception")
def inquiry(request, pk):
    i = get_object_or_404(Inquiry, pk=pk)
    form = ManageForm(request.POST or None, instance=i)
    if request.method == "POST":
        if request.POST.get("convert") == "member":
            User = get_user_model()
            u = User.objects.filter(phone=i.phone).first()
            if u is None:
                first, _, last = i.name.partition(" ")
                u = User(
                    username=f"m{i.phone.lstrip('+')}",
                    first_name=first,
                    last_name=last,
                    phone=i.phone,
                    email=i.email,
                    role="member",
                )
                u.set_unusable_password()
                u.save()
            i.converted_user, i.status = u, "done"
            i.save()
            audit(
                request.user,
                "inquiry.converted",
                f"{request.user.display_name} turned {i.name}'s inquiry into a member record",
                target=("inquiry", i.pk),
            )
            messages.success(
                request, f"{i.name} now has a member record. Set up their plan under Membership."
            )
            return redirect("reception:inquiry", pk)
        if form.is_valid():
            form.save()
            if note := form.cleaned_data["note"].strip():
                InquiryNote.objects.create(inquiry=i, author=request.user, text=note)
            messages.success(request, "Saved.")
            return redirect("reception:inquiry", pk)
    return render(
        request, "reception/inquiry.html", {"i": i, "form": form, "answers": Answer.objects.all()[:8]}
    )
