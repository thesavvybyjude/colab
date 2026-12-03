from django import forms
from django.utils import timezone

from .models import Event

LOCAL_INPUT = "%Y-%m-%dT%H:%M"


class ProposalForm(forms.ModelForm):
    """What a host fills in to pitch an event. Status, owner and decisions are set by the views."""

    class Meta:
        model = Event
        fields = [
            "title",
            "description",
            "space",
            "start",
            "end",
            "host_name",
            "registration_mode",
            "capacity",
        ]
        labels = {"host_name": "Host or organiser", "start": "Starts", "end": "Ends"}
        widgets = {
            "description": forms.Textarea(attrs={"rows": 5}),
            "start": forms.DateTimeInput(attrs={"type": "datetime-local"}, format=LOCAL_INPUT),
            "end": forms.DateTimeInput(attrs={"type": "datetime-local"}, format=LOCAL_INPUT),
        }

    def clean(self):
        data = super().clean()
        start, end, space = data.get("start"), data.get("end"), data.get("space")
        if not (start and end):
            return data
        if start <= timezone.now():
            self.add_error("start", "Pick a time in the future.")
        if end <= start:
            self.add_error("end", "The end must be after the start.")
        if space and end > start:
            probe = Event(pk=self.instance.pk, space=space, start=start, end=end)
            if clash := probe.find_clash():
                raise forms.ValidationError(
                    f"{probe.clash_message(clash)} That slot is taken, so please pick another time or space."
                )
        return data


class DecisionForm(forms.Form):
    """An admin's decision on a submitted proposal. Rejecting or asking for changes needs a reason."""

    ACTIONS = [("approve", "Approve"), ("request_changes", "Ask for changes"), ("reject", "Reject")]

    action = forms.ChoiceField(choices=ACTIONS)
    reason = forms.CharField(
        label="Note to the host",
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
        help_text="Required when rejecting or asking for changes. The host sees it.",
    )

    def clean(self):
        data = super().clean()
        if data.get("action") in ("reject", "request_changes") and not data.get("reason", "").strip():
            self.add_error("reason", "Give the host a reason so they know what to do next.")
        return data
