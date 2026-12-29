from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.views import (
    PasswordResetCompleteView,
    PasswordResetConfirmView,
    PasswordResetDoneView,
    PasswordResetView,
)
from django.http import HttpRequest
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.views import View

from accounts.forms.login_form import (
    CustomPasswordResetForm,
    CustomSetPasswordForm,
    LoginForm,
)


class LoginView(View):
    """
    View to handle user login.
    """

    def get(self, request):
        """
        Render the login form."""
        context = {"form": LoginForm()}
        return render(request, "accounts/index.html", context)

    def post(self, request):
        """
        Given a POST request with email and password, authenticate the user.
        """
        login_form = LoginForm(request.POST)
        if not login_form.is_valid():
            return render(request, "accounts/failed_login.html", {})
        email = login_form.cleaned_data["email"]
        password = login_form.cleaned_data["password"]
        user = authenticate(request, username=email, password=password)
        if user is None:
            return render(request, "accounts/failed_login.html", {})
        login(request, user)
        return redirect("clubs:index")


def logout_view(request: HttpRequest):
    """
    Logout a user.
    """
    logout(request)
    return redirect("accounts:index")


class CustomPasswordResetView(PasswordResetView):
    """
    View to request a password reset link.
    """

    template_name = "accounts/password_reset_form.html"
    email_template_name = "accounts/password_reset_email.html"
    html_email_template_name = "accounts/password_reset_email_html.html"
    success_url = reverse_lazy("accounts:password_reset_done")
    form_class = CustomPasswordResetForm


class CustomPasswordResetDoneView(PasswordResetDoneView):
    """
    View confirming that a reset link was requested.
    """

    template_name = "accounts/password_reset_done.html"


class CustomPasswordResetConfirmView(PasswordResetConfirmView):
    """
    View to set a new password from an emailed link.
    """

    template_name = "accounts/password_reset_confirm.html"
    form_class = CustomSetPasswordForm
    success_url = reverse_lazy("accounts:password_reset_complete")


class CustomPasswordResetCompleteView(PasswordResetCompleteView):
    """
    View confirming that the password was changed.
    """

    template_name = "accounts/password_reset_complete.html"
