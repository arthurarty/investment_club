from django import forms
from django.utils import timezone
from django_recaptcha.fields import ReCaptchaField
from django_recaptcha.widgets import ReCaptchaV3

from accounts.form_validators.phone_number_validator import validate_phone_number
from accounts.models import GenderChoices
from clubs.models import DEFAULT_INVITATION_DAYS, MembershipCategory, MembershipStatus

INVITATION_DAY_CHOICES = ((7, "7 days"), (14, "14 days"), (30, "30 days"))
# Friendlier than the model's labels, and nothing is chosen for the person.
PUBLIC_GENDER_CHOICES = (
    ("", "Select one"),
    (GenderChoices.FEMALE, "Female"),
    (GenderChoices.MALE, "Male"),
    (GenderChoices.NOT_SPECIFIED, "Prefer not to say"),
)


class ClubJoinRequestForm(forms.Form):
    """
    The public form a person fills in to ask to join a club.
    """

    email = forms.EmailField(
        max_length=254,
        widget=forms.EmailInput(
            attrs={"class": "form-control", "autocomplete": "email"}
        ),
    )
    first_name = forms.CharField(
        max_length=150,
        widget=forms.TextInput(
            attrs={"class": "form-control", "autocomplete": "given-name"}
        ),
    )
    last_name = forms.CharField(
        max_length=150,
        widget=forms.TextInput(
            attrs={"class": "form-control", "autocomplete": "family-name"}
        ),
    )
    gender = forms.ChoiceField(
        choices=PUBLIC_GENDER_CHOICES,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    phone_number = forms.CharField(
        max_length=18,
        validators=[validate_phone_number],
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "type": "tel",
                "placeholder": "+254712345678",
                "autocomplete": "tel",
                # A "+", the country code, then digits. The server does the
                # full check; this only catches obvious mistakes early.
                "pattern": r"\+[0-9 \(\)\-]{7,}",
                "title": "Start with + and your country code, e.g. +254712345678",
            }
        ),
    )
    occupation = forms.CharField(
        max_length=200, widget=forms.TextInput(attrs={"class": "form-control"})
    )
    physical_address = forms.CharField(
        max_length=200, widget=forms.TextInput(attrs={"class": "form-control"})
    )
    captcha = ReCaptchaField(widget=ReCaptchaV3)


class JoinRequestApprovalForm(forms.Form):
    """
    The membership details an admin sets when approving a join request.
    """

    start_date = forms.DateField(
        initial=timezone.localdate,
        widget=forms.DateInput(attrs={"type": "date", "class": "form-control"}),
    )
    category = forms.ChoiceField(
        choices=MembershipCategory.choices,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    status = forms.ChoiceField(
        choices=MembershipStatus.choices,
        widget=forms.Select(attrs={"class": "form-select"}),
    )


class InvitationLinkForm(forms.Form):
    """
    Options for a new invitation link.
    """

    days = forms.TypedChoiceField(
        choices=INVITATION_DAY_CHOICES,
        coerce=int,
        initial=DEFAULT_INVITATION_DAYS,
        label="Link expires in",
        widget=forms.Select(attrs={"class": "form-select pe-5"}),
    )
