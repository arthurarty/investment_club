import secrets
from datetime import timedelta

import pghistory
from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models, transaction
from django.db.models.functions import Lower
from django.utils import timezone

from accounts.models import GenderChoices
from common.models import BaseTimestampedModel


class ClubStatus(models.TextChoices):
    """
    Enumeration for club status.
    """

    ACTIVE = "active", "Active"
    INACTIVE = "inactive", "Inactive"
    DISSOLVED = "dissolved", "Dissolved"


class MembershipCategory(models.TextChoices):
    """
    Enum for all the possible members categories
    """

    ORDINARY = "ordinary", "Ordinary"
    COMMITTEE = "committee", "Committee"


class MembershipStatus(models.TextChoices):
    """
    Enum for all the possible states a member can be in
    """

    ACTIVE = "active", "Active"
    SUSPENDED = "suspended", "SUSPENDED"
    DECEASED = "deceased", "Deceased"
    DORMANT = "dormant", "Dormant"
    RESIGNED = "resigned", "Resigned"


class JoinRequestStatus(models.TextChoices):
    """
    States of a request to join a club.
    """

    PENDING = "pending", "Pending"
    APPROVED = "approved", "Approved"
    REJECTED = "rejected", "Rejected"


class DuePeriod(models.TextChoices):
    """
    Options for due periods.
    """

    MONTHLY = "monthly", "Monthly"
    QUARTERLY = "quarterly", "Quarterly"
    YEARLY = "yearly", "Yearly"


# Days an invitation link works for when no other value is chosen.
DEFAULT_INVITATION_DAYS = 14


def generate_invitation_token() -> str:
    """
    A random, URL safe token for an invitation link.
    """
    return secrets.token_urlsafe(32)


def default_invitation_expiry():
    """
    When a new invitation link stops working by default.
    """
    return timezone.now() + timedelta(days=DEFAULT_INVITATION_DAYS)


# Color given to a category when none is chosen.
DEFAULT_CATEGORY_COLOR = "#6b7280"

# Categories every new club starts with, mapped to their badge color.
# Clubs can add their own afterwards.
DEFAULT_TRANSACTION_CATEGORIES = {
    "Bank charges": "#2f5aa8",
    "Admin Expenses": "#6b3fa0",
    "Member Contributions": "#2e7d4f",
}


class Club(BaseTimestampedModel, models.Model):
    """
    Model representing an investment club.
    """

    name = models.CharField(max_length=350, unique=True)
    description = models.TextField()
    contact_phone = models.CharField(max_length=20, blank=True)
    contact_email = models.EmailField()
    status = models.CharField(
        max_length=20, choices=ClubStatus.choices, default=ClubStatus.ACTIVE
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="created_clubs"
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="updated_clubs"
    )

    def __str__(self):
        return f"{self.pk} - {self.name}"

    def save(self, *args, **kwargs):
        """
        Save the club, giving a newly created club the default
        transaction categories.
        """
        is_new = self._state.adding
        with transaction.atomic():
            super().save(*args, **kwargs)
            if is_new:
                TransactionCategory.objects.bulk_create(
                    TransactionCategory(
                        club=self,
                        name=name,
                        color=color,
                        created_by=self.created_by,
                        updated_by=self.updated_by,
                    )
                    for name, color in DEFAULT_TRANSACTION_CATEGORIES.items()
                )


class TransactionCategory(BaseTimestampedModel, models.Model):
    """
    Model representing a category that a club uses to group its
    financial transactions (both money received and money spent).
    """

    club = models.ForeignKey(
        Club, on_delete=models.CASCADE, related_name="transaction_categories"
    )
    name = models.CharField(max_length=150)
    # Hex color (e.g. "#2f5aa8") used to render the category's badge.
    color = models.CharField(
        max_length=7,
        default=DEFAULT_CATEGORY_COLOR,
        validators=[
            RegexValidator(
                r"^#[0-9a-fA-F]{6}$",
                "Enter a color as a hex value such as #2f5aa8.",
            )
        ],
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_transaction_categories",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="updated_transaction_categories",
    )

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "transaction categories"
        constraints = [
            models.UniqueConstraint(
                Lower("name"), "club", name="unique_category_name_per_club"
            )
        ]

    def __str__(self):
        return self.name


@pghistory.track()
class ClubMembership(BaseTimestampedModel, models.Model):
    """
    Model representing a member of an investment club.
    """

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="club_memberships",
    )
    club = models.ForeignKey(Club, on_delete=models.CASCADE, related_name="members")
    start_date = models.DateTimeField(default=timezone.now)
    end_date = models.DateField(null=True, blank=True)
    is_admin = models.BooleanField(
        default=False
    )  # User has admin privileges in the club
    is_active = models.BooleanField(
        default=True
    )  # User is currently active in the club
    is_confirmed = models.BooleanField(
        default=False
    )  # User has confirmed membership via email or other means
    invited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="invitations_sent",
    )
    category = models.CharField(
        max_length=150,
        choices=MembershipCategory.choices,
        default=MembershipCategory.ORDINARY,
    )
    status = models.CharField(
        max_length=20, choices=MembershipStatus.choices, default=MembershipStatus.ACTIVE
    )

    class Meta:
        unique_together = ("user", "club")

    def __str__(self):
        return f"{self.user.first_name} in {self.club.name}"


@pghistory.track()
class FinancialYear(BaseTimestampedModel, models.Model):
    """
    Model representing a financial year for a club.
    """

    club = models.ForeignKey(
        Club, on_delete=models.CASCADE, related_name="financial_years"
    )
    start_date = models.DateField()
    end_date = models.DateField()
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_financial_years",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="updated_financial_years",
    )

    class Meta:
        unique_together = ("club", "start_date", "end_date")

    def __str__(self):
        return f"FY {self.start_date}->{self.end_date} for {self.club}"


@pghistory.track()
class FinancialYearContribution(BaseTimestampedModel, models.Model):
    """
    Model represents the amounts of money per due period that club
    members are expected to contribute during a financial year.
    """

    financial_year = models.ForeignKey(
        FinancialYear, on_delete=models.CASCADE, related_name="contributions"
    )
    amount = models.DecimalField(max_digits=20, decimal_places=2)
    due_period = models.CharField(
        max_length=20, choices=DuePeriod.choices, default=DuePeriod.MONTHLY
    )
    description = models.CharField(max_length=1000, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_financial_year_contributions",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="updated_financial_year_contributions",
    )

    def __str__(self):
        return f"{self.financial_year} - {self.amount} - {self.due_period}"


class FinancialYearParticipant(BaseTimestampedModel, models.Model):
    """
    Model representing a participant in a financial year.
    """

    financial_year = models.ForeignKey(
        FinancialYear, on_delete=models.CASCADE, related_name="participants"
    )
    club_member = models.ForeignKey(
        ClubMembership, on_delete=models.CASCADE, related_name="financial_years"
    )
    is_active = models.BooleanField(default=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_financial_year_participants",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="updated_financial_year_participants",
    )

    class Meta:
        unique_together = ("financial_year", "club_member")

    def __str__(self):
        return f"{self.club_member} in {self.financial_year}"


@pghistory.track()
class IndividualDue(BaseTimestampedModel, models.Model):
    """
    Represents dues that only apply a particular club member within a financial year.
    This can be used for fines, special assessments, or other individual charges.
    """

    financial_year = models.ForeignKey(
        FinancialYear, on_delete=models.CASCADE, related_name="individual_dues"
    )
    club_member = models.ForeignKey(
        ClubMembership, on_delete=models.CASCADE, related_name="individual_dues"
    )
    description = models.CharField(max_length=1000)
    amount = models.DecimalField(max_digits=20, decimal_places=6)
    due_date = models.DateField()
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_individual_dues",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="updated_individual_dues",
    )

    def __str__(self):
        return f"Due {self.amount} - {self.financial_year} - {self.club_member}"


@pghistory.track()
class FinancialTransaction(BaseTimestampedModel, models.Model):
    """
    Model representing a financial transaction within a financial year.
    A transaction could either be credit(earning) or a debit(expense).
    """

    financial_year = models.ForeignKey(
        FinancialYear, on_delete=models.CASCADE, related_name="transactions"
    )
    description = models.CharField(max_length=1000)
    credit = models.DecimalField(
        max_digits=24, decimal_places=6, blank=True, null=True
    )  # Money received
    debit = models.DecimalField(
        max_digits=24, decimal_places=6, blank=True, null=True
    )  # Money spent
    transaction_date = models.DateField()
    category = models.ForeignKey(
        TransactionCategory,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="transactions",
    )
    club_member = models.ForeignKey(
        ClubMembership,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="financial_transactions",
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_financial_transactions",
    )
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="updated_financial_transactions",
    )

    def __str__(self):
        return f"TSN {self.credit} {self.debit} - {self.transaction_date} - {self.financial_year}"


@pghistory.track()
class ClubInvitationLink(BaseTimestampedModel, models.Model):
    """
    A shareable link that lets people ask to join a club.
    """

    club = models.ForeignKey(
        Club, on_delete=models.CASCADE, related_name="invitation_links"
    )
    token = models.CharField(
        max_length=64, unique=True, default=generate_invitation_token
    )
    expires_at = models.DateTimeField(default=default_invitation_expiry)
    revoked_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="created_invitation_links",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["club"],
                condition=models.Q(revoked_at__isnull=True),
                name="unique_unrevoked_invitation_link_per_club",
            )
        ]

    def __str__(self):
        return f"Invitation link for {self.club.name}"

    @property
    def is_usable(self) -> bool:
        """
        Whether people can still submit requests through this link.
        """
        return (
            self.revoked_at is None
            and self.expires_at > timezone.now()
            and self.club.status == ClubStatus.ACTIVE
        )


@pghistory.track()
class ClubJoinRequest(BaseTimestampedModel, models.Model):
    """
    Details someone submitted through an invitation link, waiting for an
    admin to approve or reject them.

    This is kept apart from ClubMembership so that a person who has not been
    approved has no access to the club.
    """

    club = models.ForeignKey(
        Club, on_delete=models.CASCADE, related_name="join_requests"
    )
    invitation_link = models.ForeignKey(
        ClubInvitationLink, on_delete=models.CASCADE, related_name="join_requests"
    )
    email = models.EmailField(max_length=254)
    first_name = models.CharField(max_length=150)
    last_name = models.CharField(max_length=150)
    gender = models.CharField(max_length=20, choices=GenderChoices.choices)
    phone_number = models.CharField(max_length=18)
    occupation = models.CharField(max_length=200)
    physical_address = models.CharField(max_length=200)
    status = models.CharField(
        max_length=20,
        choices=JoinRequestStatus.choices,
        default=JoinRequestStatus.PENDING,
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="reviewed_join_requests",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    membership = models.ForeignKey(
        ClubMembership,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="join_requests",
    )

    class Meta:
        ordering = ["created_at", "id"]
        constraints = [
            models.UniqueConstraint(
                Lower("email"),
                "club",
                condition=models.Q(status="pending"),
                name="unique_pending_join_request_per_club",
            )
        ]

    def __str__(self):
        return f"{self.email} asking to join {self.club.name}"
