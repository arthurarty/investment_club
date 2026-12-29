import re
from datetime import timedelta
from http import HTTPStatus
from unittest.mock import patch

from django.contrib.messages import get_messages
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import CustomUser as User
from clubs.models import (
    Club,
    ClubInvitationLink,
    ClubJoinRequest,
    ClubMembership,
    ClubStatus,
    JoinRequestStatus,
    MembershipCategory,
    MembershipStatus,
)

PASSWORD = "testPass1232g"
EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"


def make_user(email: str, **fields) -> User:
    return User.objects.create_user(email=email, password=PASSWORD, **fields)


def make_club(name: str, owner: User) -> Club:
    club = Club.objects.create(
        name=name,
        description="A club for testing.",
        contact_email="club@example.com",
        created_by=owner,
        updated_by=owner,
    )
    ClubMembership.objects.create(club=club, user=owner, is_admin=True)
    return club


def submission(email: str = "new@example.com", **changes) -> dict:
    data = {
        "email": email,
        "first_name": "Jane",
        "last_name": "Doe",
        "gender": "female",
        "phone_number": "+254712345678",
        "occupation": "Engineer",
        "physical_address": "Kampala",
        "captcha": "PASSED",
    }
    data.update(changes)
    return data


APPROVAL = {
    "action": "approve",
    "start_date": "2026-12-01",
    "category": MembershipCategory.COMMITTEE,
    "status": MembershipStatus.ACTIVE,
}


class InvitationTestCase(TestCase):
    """
    A club with an admin, an ordinary member, an outsider and a working link.
    """

    @classmethod
    def setUpTestData(cls):
        cls.admin = make_user("admin@example.com")
        cls.member = make_user("member@example.com")
        cls.outsider = make_user("outsider@example.com")
        cls.club = make_club("Test Club", cls.admin)
        ClubMembership.objects.create(club=cls.club, user=cls.member)
        cls.link = ClubInvitationLink.objects.create(
            club=cls.club, created_by=cls.admin
        )

    def join_url(self, token: str | None = None) -> str:
        return reverse("clubs:join", args=[token or self.link.token])

    def invitations_url(self) -> str:
        return reverse("clubs:club-invitations", args=[self.club.id])

    def review_url(self, join_request, club=None) -> str:
        club = club or self.club
        return reverse("clubs:club-join-request", args=[club.id, join_request.id])

    def make_request(self, email: str = "new@example.com", **fields):
        details = submission(email, **fields)
        del details["captcha"]
        return ClubJoinRequest.objects.create(
            club=self.club, invitation_link=self.link, **details
        )


class ClubInvitationViewTests(InvitationTestCase):
    def test_admin_sees_the_full_link(self):
        self.client.force_login(self.admin)

        response = self.client.get(self.invitations_url())

        self.assertContains(response, f"http://testserver{self.join_url()}")

    def test_link_uses_https_behind_the_proxy(self):
        self.client.force_login(self.admin)

        response = self.client.get(
            self.invitations_url(),
            headers={"x-forwarded-proto": "https", "host": "testserver"},
        )

        self.assertContains(response, f"https://testserver{self.join_url()}")

    def test_sidebar_links_to_invitations_for_admins_only(self):
        url = reverse("clubs:club-members", args=[self.club.id])
        link = f'href="{self.invitations_url()}"'

        self.client.force_login(self.admin)
        self.assertContains(self.client.get(url), f"{link}\n")
        self.client.force_login(self.member)
        self.assertNotContains(self.client.get(url), link)

    def test_others_are_forbidden(self):
        for user in (self.member, self.outsider):
            with self.subTest(user=user.email):
                self.client.force_login(user)

                get = self.client.get(self.invitations_url())
                post = self.client.post(self.invitations_url(), {"action": "revoke"})

                self.assertEqual(get.status_code, HTTPStatus.FORBIDDEN)
                self.assertEqual(post.status_code, HTTPStatus.FORBIDDEN)

    def test_anonymous_user_is_sent_to_login(self):
        response = self.client.get(self.invitations_url())

        self.assertEqual(response.status_code, HTTPStatus.FOUND)

    def test_new_link_revokes_the_old_one(self):
        self.client.force_login(self.admin)

        self.client.post(self.invitations_url(), {"action": "create", "days": "7"})

        self.link.refresh_from_db()
        new_link = self.club.invitation_links.get(revoked_at__isnull=True)
        self.assertIsNotNone(self.link.revoked_at)
        self.assertNotEqual(new_link.token, self.link.token)
        self.assertLess(new_link.expires_at, timezone.now() + timedelta(days=8))

    def test_invalid_expiry_creates_nothing(self):
        self.client.force_login(self.admin)

        self.client.post(self.invitations_url(), {"action": "create", "days": "999"})

        self.assertEqual(self.club.invitation_links.count(), 1)

    def test_revoke(self):
        self.client.force_login(self.admin)

        self.client.post(self.invitations_url(), {"action": "revoke"})

        self.assertEqual(self.client.get(self.join_url()).status_code, 404)

    def test_members_page_shows_pending_count_to_admins_only(self):
        self.make_request()
        url = reverse("clubs:club-members", args=[self.club.id])

        self.client.force_login(self.admin)
        self.assertContains(self.client.get(url), "1 pending")
        self.client.force_login(self.member)
        self.assertNotContains(self.client.get(url), "Invite members")


@override_settings(RECAPTCHA_TESTING=True)
class ClubJoinViewTests(InvitationTestCase):
    def test_form_is_public(self):
        response = self.client.get(self.join_url())

        self.assertContains(response, "Send request")
        self.assertIn("no-store", response["Cache-Control"])

    def test_browser_validation_is_enabled(self):
        response = self.client.get(self.join_url())

        self.assertNotContains(response, "novalidate")
        self.assertContains(response, 'type="email"')
        self.assertContains(response, 'type="tel"')
        self.assertContains(response, "pattern=")

    def test_submit_creates_only_a_pending_request(self):
        users = User.objects.count()
        memberships = ClubMembership.objects.count()

        response = self.client.post(self.join_url(), submission())

        self.assertRedirects(
            response, reverse("clubs:join-done", args=[self.link.token])
        )
        self.assertEqual(ClubJoinRequest.objects.get().status, "pending")
        self.assertEqual(User.objects.count(), users)
        self.assertEqual(ClubMembership.objects.count(), memberships)

    def test_unusable_links_are_not_found(self):
        cases = {
            "unknown": {},
            "expired": {"expires_at": timezone.now() - timedelta(minutes=1)},
            "revoked": {"revoked_at": timezone.now()},
        }
        for name, changes in cases.items():
            with self.subTest(name):
                ClubInvitationLink.objects.filter(pk=self.link.pk).update(**changes)
                url = self.join_url("nope" if name == "unknown" else None)

                self.assertEqual(self.client.get(url).status_code, 404)
                self.assertEqual(self.client.post(url, submission()).status_code, 404)
        self.assertFalse(ClubJoinRequest.objects.exists())

    def test_inactive_club_is_not_found(self):
        Club.objects.filter(pk=self.club.pk).update(status=ClubStatus.INACTIVE)

        self.assertEqual(self.client.get(self.join_url()).status_code, 404)

    def test_bad_phone_number_shows_an_error(self):
        response = self.client.post(self.join_url(), submission(phone_number="12345"))

        self.assertIn("phone_number", response.context["form"].errors)
        self.assertFalse(ClubJoinRequest.objects.exists())

    def test_missing_captcha_shows_an_error(self):
        response = self.client.post(self.join_url(), submission(captcha=""))

        self.assertContains(response, "not a robot")
        self.assertFalse(ClubJoinRequest.objects.exists())

    def test_second_submission_does_not_overwrite_the_first(self):
        self.make_request()

        response = self.client.post(
            self.join_url(), submission("NEW@example.com", first_name="Mallory")
        )

        self.assertEqual(response.status_code, HTTPStatus.FOUND)
        self.assertEqual(ClubJoinRequest.objects.get().first_name, "Jane")

    def test_existing_member_gets_the_same_response(self):
        response = self.client.post(self.join_url(), submission(self.member.email))

        self.assertRedirects(
            response, reverse("clubs:join-done", args=[self.link.token])
        )

    def test_rejected_person_can_ask_again(self):
        self.make_request(status=JoinRequestStatus.REJECTED)

        self.client.post(self.join_url(), submission())

        self.assertEqual(ClubJoinRequest.objects.count(), 2)

    @patch("clubs.services.MAX_PENDING_JOIN_REQUESTS", 1)
    def test_pending_limit(self):
        self.make_request()

        response = self.client.post(self.join_url(), submission("two@example.com"))

        self.assertContains(response, "cannot take new requests")
        self.assertEqual(ClubJoinRequest.objects.count(), 1)


@override_settings(EMAIL_BACKEND=EMAIL_BACKEND)
class ClubJoinRequestReviewViewTests(InvitationTestCase):
    def test_others_are_forbidden(self):
        join_request = self.make_request()
        for user in (self.member, self.outsider):
            with self.subTest(user=user.email):
                self.client.force_login(user)

                response = self.client.post(self.review_url(join_request), APPROVAL)

                self.assertEqual(response.status_code, HTTPStatus.FORBIDDEN)
        self.assertFalse(User.objects.filter(email="new@example.com").exists())

    def test_admin_of_another_club_cannot_reach_the_request(self):
        join_request = self.make_request()
        other_club = make_club("Other Club", self.outsider)
        self.client.force_login(self.outsider)

        response = self.client.post(self.review_url(join_request, other_club), APPROVAL)

        self.assertEqual(response.status_code, HTTPStatus.NOT_FOUND)

    def test_approve_creates_user_and_membership(self):
        join_request = self.make_request()
        self.client.force_login(self.admin)

        self.client.post(self.review_url(join_request), APPROVAL)

        user = User.objects.get(email="new@example.com")
        membership = ClubMembership.objects.get(club=self.club, user=user)
        join_request.refresh_from_db()
        self.assertEqual(user.first_name, "Jane")
        self.assertEqual(membership.category, MembershipCategory.COMMITTEE)
        self.assertEqual(
            timezone.localdate(membership.start_date).isoformat(), "2026-12-01"
        )
        self.assertTrue(membership.is_confirmed)
        self.assertFalse(membership.is_admin)
        self.assertEqual(membership.invited_by, self.admin)
        self.assertEqual(join_request.status, JoinRequestStatus.APPROVED)
        self.assertEqual(join_request.reviewed_by, self.admin)
        self.assertEqual(join_request.membership, membership)

    @override_settings(RECAPTCHA_TESTING=True)
    def test_password_link_in_the_email_works(self):
        join_request = self.make_request()
        self.client.force_login(self.admin)
        self.client.post(self.review_url(join_request), APPROVAL)
        self.client.logout()
        path = re.search(r"/accounts/reset/\S+/", mail.outbox[0].body).group()

        form_page = self.client.get(path, follow=True)
        self.client.post(
            form_page.redirect_chain[-1][0],
            {
                "new_password1": "Str0ng-pass-9!",
                "new_password2": "Str0ng-pass-9!",
                "captcha": "PASSED",
            },
        )

        self.assertTrue(
            self.client.login(email="new@example.com", password="Str0ng-pass-9!")
        )

    def test_existing_account_keeps_its_profile_and_gets_a_login_link(self):
        self.outsider.first_name = "Original"
        self.outsider.save()
        join_request = self.make_request("Outsider@example.com")
        self.client.force_login(self.admin)
        users = User.objects.count()

        self.client.post(self.review_url(join_request), APPROVAL)

        self.outsider.refresh_from_db()
        self.assertEqual(User.objects.count(), users)
        self.assertEqual(self.outsider.first_name, "Original")
        self.assertTrue(
            ClubMembership.objects.filter(club=self.club, user=self.outsider).exists()
        )
        self.assertNotIn("/accounts/reset/", mail.outbox[0].body)

    def test_existing_membership_is_left_alone(self):
        join_request = self.make_request(self.member.email)
        self.client.force_login(self.admin)

        self.client.post(self.review_url(join_request), APPROVAL)

        membership = ClubMembership.objects.get(club=self.club, user=self.member)
        self.assertEqual(membership.category, MembershipCategory.ORDINARY)

    def test_second_approval_does_nothing(self):
        join_request = self.make_request()
        self.client.force_login(self.admin)
        self.client.post(self.review_url(join_request), APPROVAL)

        self.client.post(self.review_url(join_request), APPROVAL)

        self.assertEqual(len(mail.outbox), 1)

    def test_reject(self):
        join_request = self.make_request()
        self.client.force_login(self.admin)

        self.client.post(self.review_url(join_request), {"action": "reject"})

        join_request.refresh_from_db()
        self.assertEqual(join_request.status, JoinRequestStatus.REJECTED)
        self.assertFalse(User.objects.filter(email=join_request.email).exists())
        self.assertEqual(mail.outbox, [])

    @patch("clubs.emails.EmailMultiAlternatives.send", side_effect=OSError)
    def test_email_failure_keeps_the_approval(self, _send):
        join_request = self.make_request()
        self.client.force_login(self.admin)

        with self.assertLogs("clubs.emails", level="ERROR"):
            response = self.client.post(self.review_url(join_request), APPROVAL)

        join_request.refresh_from_db()
        self.assertEqual(join_request.status, JoinRequestStatus.APPROVED)
        sent = [str(message) for message in get_messages(response.wsgi_request)]
        self.assertTrue(any("could not be sent" in message for message in sent))

    def test_pending_person_cannot_open_the_club(self):
        applicant = make_user("waiting@example.com")
        self.make_request(applicant.email)
        self.client.force_login(applicant)

        response = self.client.get(reverse("clubs:detail", args=[self.club.id]))

        self.assertEqual(response.status_code, HTTPStatus.FORBIDDEN)

    def test_review_page_warns_about_an_existing_account(self):
        join_request = self.make_request(self.outsider.email)
        self.client.force_login(self.admin)

        response = self.client.get(self.review_url(join_request))

        self.assertContains(response, "An account with this email already exists")
