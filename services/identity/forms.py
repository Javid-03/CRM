from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.contrib.auth.models import User

from .models import Organization

MODULES = (
    ("crm", "Sales CRM and campaigns"),
    ("inventory", "Inventory"),
    ("mes", "Manufacturing"),
    ("billing", "Billing"),
)
SERVICE_USE = (("", "Do not use"), ("use", "Use"))


class CompanyAuthenticationForm(AuthenticationForm):
    administrative = False

    def confirm_login_allowed(self, user):
        super().confirm_login_allowed(user)
        if (hasattr(user, "platform_owner") or hasattr(user, "delegation")) != self.administrative:
            raise self.get_invalid_login_error()


class AdminAuthenticationForm(CompanyAuthenticationForm):
    administrative = True


class SupportRequestForm(forms.Form):
    subject = forms.CharField(max_length=150)
    message = forms.CharField(max_length=4000, widget=forms.Textarea)


class SupportReplyForm(forms.Form):
    message = forms.CharField(max_length=4000, widget=forms.Textarea)


class LoginForm(UserCreationForm):
    email = forms.EmailField()

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "email")


class RegistrationForm(LoginForm):
    company_name = forms.CharField(max_length=150, label="Company name")
    field_order = ["company_name", "username", "email", "password1", "password2"]


class CompanyPolicyForm(forms.Form):
    status = forms.ChoiceField(choices=Organization._meta.get_field("status").choices)

    def __init__(self, *args, org, modules, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["status"].initial = org.status
        for key, label in MODULES:
            if key in modules:
                self.fields[key] = forms.ChoiceField(
                    label=label,
                    choices=SERVICE_USE,
                    required=False,
                    initial="use" if org.grants.get(key) else "",
                )


class DelegationForm(forms.Form):
    enabled = forms.BooleanField(required=False, initial=True)
    modules = forms.MultipleChoiceField(choices=MODULES, required=False, widget=forms.CheckboxSelectMultiple)
    organizations = forms.ModelMultipleChoiceField(
        queryset=Organization.objects.order_by("name"),
        required=False,
        label="Companies this subadmin may manage",
    )


class SeatForm(LoginForm):
    portal_only = forms.BooleanField(required=False, label="Customer portal only")
