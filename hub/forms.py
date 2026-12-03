from django import forms

from accounts.models import ROLES

from .services import SETTINGS


class RoleChangeForm(forms.Form):
    role = forms.ChoiceField(choices=ROLES)
    action = forms.ChoiceField(choices=[("grant", "Give this role"), ("remove", "Take this role away")])
    reason = forms.CharField(widget=forms.Textarea(attrs={"rows": 2}), required=False)


class InviteForm(forms.Form):
    first_name = forms.CharField(max_length=100)
    last_name = forms.CharField(max_length=100, required=False)
    username = forms.SlugField(help_text="What they sign in with")
    phone = forms.CharField(max_length=20, required=False)
    email = forms.EmailField(required=False)
    role = forms.ChoiceField(choices=ROLES, help_text="A second admin approves before it takes effect")


class SettingsForm(forms.Form):
    def __init__(self, *args, initial_values=None, **kwargs):
        super().__init__(*args, **kwargs)
        for key, (default, kind, label, help_text) in SETTINGS.items():
            value = (initial_values or {}).get(key, default)
            if kind is bool:
                self.fields[key] = forms.BooleanField(
                    label=label, help_text=help_text, required=False, initial=value
                )
            elif kind is int:
                self.fields[key] = forms.IntegerField(
                    label=label, help_text=help_text, min_value=0, initial=value
                )
            else:
                self.fields[key] = forms.CharField(label=label, help_text=help_text, initial=value)
