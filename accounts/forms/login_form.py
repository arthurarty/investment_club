from django import forms
from django.contrib.auth.forms import PasswordResetForm, SetPasswordForm
from django_recaptcha.fields import ReCaptchaField
from django_recaptcha.widgets import ReCaptchaV3


class LoginForm(forms.Form):
    """
    Form for user login.
    """

    email = forms.EmailField(label="Email", max_length=150)
    password = forms.CharField(label="Password", widget=forms.PasswordInput)
    captcha = ReCaptchaField(widget=ReCaptchaV3)


class CustomPasswordResetForm(PasswordResetForm):
    """
    Form for requesting a password reset link.
    """

    email = forms.EmailField(
        label="Email address",
        max_length=254,
        widget=forms.EmailInput(
            attrs={
                "class": "form-control",
                "placeholder": "you@example.com",
                "autocomplete": "email",
            }
        ),
    )
    captcha = ReCaptchaField(widget=ReCaptchaV3)


class CustomSetPasswordForm(SetPasswordForm):
    """
    Form for setting a password from an emailed link.
    """

    captcha = ReCaptchaField(widget=ReCaptchaV3)
