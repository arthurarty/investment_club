import re
from http import HTTPStatus

from django.core import mail
from django.core.exceptions import ValidationError
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from accounts.form_validators.phone_number_validator import validate_phone_number
from accounts.models import CustomUser as User


@override_settings(RECAPTCHA_TESTING=True)
class LoginViewTestCase(TestCase):
    """Test case for the login view."""

    def setUp(self):
        self.client = Client()

    def test_get_login_page(self):
        """
        Test that the login page is rendered
        """
        response = self.client.get(reverse("accounts:index"))
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertTemplateUsed(response, "accounts/index.html")

    def test_post_invalid_login(self):
        """
        Test that invalid login credentials are handled properly.
        """
        response = self.client.post(
            reverse("accounts:index"),
            {"email": "jack@example.com", "password": "wrongpassword"},
        )
        self.assertEqual(response.status_code, HTTPStatus.OK)
        self.assertTemplateUsed(response, "accounts/failed_login.html")

    def test_post_valid_login(self):
        """
        Test that valid login credentials redirect to the clubs index page.
        """
        email, password = "janedoe@example.com", "securepassword123"
        User.objects.create_user(
            email=email,
            password=password,
            first_name="Jane",
            last_name="Doe",
            phone_number="+25171295463",
            physical_address="10 Downing street",
            occupation="Farmer",
        )
        response = self.client.post(
            reverse("accounts:index"),
            {"email": email, "password": password, "captcha": "PASSED"},
        )
        self.assertEqual(response.status_code, HTTPStatus.FOUND)
        self.assertEqual(response.url, reverse("clubs:index"))


@override_settings(RECAPTCHA_TESTING=True)
class PasswordResetTestCase(TestCase):
    """Test case for the password reset flow."""

    def setUp(self):
        self.user = User.objects.create_user(
            email="janedoe@example.com",
            password="securepassword123",
            first_name="Jane",
            last_name="Doe",
            phone_number="+25171295463",
            physical_address="10 Downing street",
            occupation="Farmer",
        )

    def request_reset(self, email):
        return self.client.post(
            reverse("accounts:password_reset"),
            {"email": email, "captcha": "PASSED"},
        )

    def emailed_link(self):
        self.request_reset(self.user.email)
        return re.search(r"http://testserver(\S+)", mail.outbox[0].body).group(1)

    def test_pages_render(self):
        """
        Each static page of the flow renders with its template.
        """
        for name, template in (
            ("password_reset", "accounts/password_reset_form.html"),
            ("password_reset_done", "accounts/password_reset_done.html"),
            ("password_reset_complete", "accounts/password_reset_complete.html"),
        ):
            with self.subTest(name=name):
                response = self.client.get(reverse(f"accounts:{name}"))
                self.assertTemplateUsed(response, template)
                self.assertTemplateUsed(response, "accounts/auth_base.html")

    def test_known_email_is_sent_a_link(self):
        """
        A registered email address receives one message.
        """
        response = self.request_reset(self.user.email)
        self.assertRedirects(response, reverse("accounts:password_reset_done"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, [self.user.email])

    def test_unknown_email_is_sent_nothing(self):
        """
        An unknown address gets the same response but no message.
        """
        response = self.request_reset("nobody@example.com")
        self.assertRedirects(response, reverse("accounts:password_reset_done"))
        self.assertEqual(len(mail.outbox), 0)

    def test_link_sets_new_password_once(self):
        """
        The emailed link changes the password and cannot be reused.
        """
        link = self.emailed_link()
        form_url = self.client.get(link).url
        self.assertContains(self.client.get(form_url), 'name="new_password1"')

        password = "a-much-better-passphrase-42"
        response = self.client.post(
            form_url,
            {
                "new_password1": password,
                "new_password2": password,
                "captcha": "PASSED",
            },
        )
        self.assertRedirects(response, reverse("accounts:password_reset_complete"))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(password))
        self.assertContains(self.client.get(link), "link was invalid")

    def test_new_password_needs_the_captcha(self):
        """
        Without a passing captcha the password is not changed.
        """
        form_url = self.client.get(self.emailed_link()).url
        password = "a-much-better-passphrase-42"

        response = self.client.post(
            form_url, {"new_password1": password, "new_password2": password}
        )

        self.assertContains(response, "not a robot")
        self.user.refresh_from_db()
        self.assertFalse(self.user.check_password(password))


class PhoneNumberValidationTests(TestCase):
    def test_valid_phone_number(self):
        """
        Given a valid phone number no exception is raised
        """
        validate_phone_number("+256700000000")

    def test_invalid_phone_number_raises_exception(self):
        """
        An invalid phone number raises an exception
        """
        with self.assertRaises(ValidationError):
            validate_phone_number("700000000")
