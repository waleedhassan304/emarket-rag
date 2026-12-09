from django import forms
from django.forms import formset_factory


class LoginForm(forms.Form):
    email = forms.EmailField(
        label="Email",
        widget=forms.EmailInput(attrs={"autocomplete": "email", "autofocus": True}),
    )
    password = forms.CharField(
        label="Password",
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password"}),
    )


class MFAForm(forms.Form):
    code = forms.CharField(
        label="6-digit code",
        max_length=6,
        min_length=6,
        widget=forms.TextInput(
            attrs={"inputmode": "numeric", "autocomplete": "one-time-code"}
        ),
    )

    def clean_code(self):
        code = self.cleaned_data["code"].strip()
        if len(code) != 6 or not code.isdigit():
            raise forms.ValidationError("Enter the 6-digit numeric code.")
        return code


class ProductEntryForm(forms.Form):
    name = forms.CharField(label="Name", max_length=255)
    description = forms.CharField(
        label="Description", required=False, widget=forms.Textarea(attrs={"rows": 2})
    )
    category_path = forms.CharField(label="Category path", max_length=255)
    external_key = forms.CharField(
        label="External key (SKU)",
        max_length=255,
        help_text="Used to build an idempotent id for re-ingestion.",
    )
    in_stock = forms.BooleanField(label="In stock", required=False)
    attributes = forms.CharField(
        label="Attributes",
        required=False,
        widget=forms.Textarea(attrs={"rows": 3}),
        help_text="One key:value per line.",
    )


ProductEntryFormSet = formset_factory(ProductEntryForm, extra=1)
