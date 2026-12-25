"""Server-side validation for account screens."""

from typing import Any

from django import forms

from apps.accounts.models import Role


class BootstrapForm(forms.Form):
    """Add Bootstrap classes to every widget."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            css = (
                "form-select"
                if isinstance(field.widget, forms.Select)
                else "form-control"
            )
            field.widget.attrs["class"] = css


class NewUserForm(BootstrapForm):
    username = forms.CharField(max_length=150)
    password = forms.CharField(widget=forms.PasswordInput, label="Temporary password")
    role = forms.ChoiceField(choices=Role.choices)


class InviteForm(BootstrapForm):
    username = forms.CharField(max_length=150)
    hpr_id = forms.CharField(max_length=50, label="HPR ID")
    evidence = forms.CharField(max_length=500, label="What you checked (manual)")
    role = forms.ChoiceField(choices=Role.choices)


class GrantRoleForm(BootstrapForm):
    username = forms.CharField(max_length=150)
    role = forms.ChoiceField(choices=Role.choices)


class EndForm(BootstrapForm):
    reason = forms.CharField(max_length=500)


class ResetPasswordForm(BootstrapForm):
    password = forms.CharField(widget=forms.PasswordInput, label="Temporary password")
