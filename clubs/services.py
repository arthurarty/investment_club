"""
Invitation links and the join requests submitted through them.
"""

from datetime import date, datetime, timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from accounts.models import CustomUser as User
from clubs.models import (
    Club,
    ClubInvitationLink,
    ClubJoinRequest,
    ClubMembership,
    JoinRequestStatus,
    MembershipStatus,
)

# Limits how much spam a leaked link can put in front of a club's admins.
MAX_PENDING_JOIN_REQUESTS = 100

PROFILE_FIELDS = (
    "first_name",
    "last_name",
    "gender",
    "phone_number",
    "occupation",
    "physical_address",
)


def revoke_invitation_links(club: Club) -> None:
    """
    Stop the club's current invitation link from working.
    """
    now = timezone.now()
    ClubInvitationLink.objects.filter(club=club, revoked_at__isnull=True).update(
        revoked_at=now, updated_at=now
    )


@transaction.atomic
def create_invitation_link(club: Club, user: User, days: int) -> ClubInvitationLink:
    """
    Replace the club's invitation link with a new one.
    """
    # Lock the club so two admins cannot create links at the same moment.
    Club.objects.select_for_update().get(pk=club.pk)
    revoke_invitation_links(club)
    return ClubInvitationLink.objects.create(
        club=club,
        created_by=user,
        expires_at=timezone.now() + timedelta(days=days),
    )


def submit_join_request(link: ClubInvitationLink, details: dict) -> bool:
    """
    Store what someone submitted through an invitation link.

    A second submission for an email that is already waiting is ignored, so
    nobody can overwrite another person's request. Returns False only when the
    club has too many requests waiting to take a new one.
    """
    pending = ClubJoinRequest.objects.filter(
        club=link.club, status=JoinRequestStatus.PENDING
    )
    email = details["email"]
    if pending.filter(email__iexact=email).exists():
        return True
    if pending.count() >= MAX_PENDING_JOIN_REQUESTS:
        return False
    try:
        with transaction.atomic():
            ClubJoinRequest.objects.create(
                club=link.club,
                invitation_link=link,
                email=email,
                **{field: details[field] for field in PROFILE_FIELDS},
            )
    except IntegrityError:
        # The same email was submitted twice at once; the first one stands.
        if not pending.filter(email__iexact=email).exists():
            raise
    return True


def find_user_by_email(email: str) -> User | None:
    """
    The account for an email address, ignoring case. An exact match wins.
    """
    return (
        User.objects.filter(email=email).first()
        or User.objects.filter(email__iexact=email).order_by("id").first()
    )


def _lock_pending_request(join_request: ClubJoinRequest) -> ClubJoinRequest | None:
    """
    Lock a request for review, or None if someone has already reviewed it.
    """
    return (
        ClubJoinRequest.objects.select_for_update()
        .filter(pk=join_request.pk, status=JoinRequestStatus.PENDING)
        .first()
    )


@transaction.atomic
def approve_join_request(
    join_request: ClubJoinRequest,
    reviewer: User,
    start_date: date,
    category: str,
    status: str,
) -> ClubMembership | None:
    """
    Make the person who sent a join request a member of the club.

    Returns the membership, or None if the request was already reviewed.
    """
    locked = _lock_pending_request(join_request)
    if locked is None:
        return None

    # The submitted details are not proof of who owns an existing account,
    # so an existing profile is never changed.
    user = find_user_by_email(locked.email)
    if user is None:
        # Not create_user(): it marks the password unusable, and Django's
        # password reset sends nothing to such an account.
        user = User.objects.create(
            email=User.objects.normalize_email(locked.email),
            **{field: getattr(locked, field) for field in PROFILE_FIELDS},
        )

    membership, _ = ClubMembership.objects.get_or_create(
        club=locked.club,
        user=user,
        defaults={
            "start_date": timezone.make_aware(
                datetime.combine(start_date, datetime.min.time())
            ),
            "category": category,
            "status": status,
            "is_active": status == MembershipStatus.ACTIVE,
            "is_admin": False,
            "is_confirmed": True,
            "invited_by": locked.invitation_link.created_by,
        },
    )

    locked.status = JoinRequestStatus.APPROVED
    locked.reviewed_by = reviewer
    locked.reviewed_at = timezone.now()
    locked.membership = membership
    locked.save()
    return membership


@transaction.atomic
def reject_join_request(join_request: ClubJoinRequest, reviewer: User) -> bool:
    """
    Turn down a join request. Returns False if it was already reviewed.
    """
    locked = _lock_pending_request(join_request)
    if locked is None:
        return False
    locked.status = JoinRequestStatus.REJECTED
    locked.reviewed_by = reviewer
    locked.reviewed_at = timezone.now()
    locked.save()
    return True
