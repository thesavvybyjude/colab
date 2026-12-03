from django import forms

from .phone import normalise_phone


class RegistrationForm(forms.Form):
    name = forms.CharField(max_length=200, label="Your name")
    phone = forms.CharField(
        max_length=25,
        label="Phone number",
        widget=forms.TextInput(attrs={"type": "tel", "autocomplete": "tel", "inputmode": "tel"}),
    )
    email = forms.EmailField(required=False, label="Email (optional)")

    def clean_phone(self):
        if normalise_phone(self.cleaned_data["phone"]) is None:
            raise forms.ValidationError("Enter a phone number like 0803 123 4567 or +234 803 123 4567.")
        return self.cleaned_data["phone"]
