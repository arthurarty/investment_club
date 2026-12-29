from http import HTTPStatus

from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.cache import never_cache

from clubs.emails import send_join_approved_email
from clubs.forms.join_request_form import (
    ClubJoinRequestForm,
    InvitationLinkForm,
    JoinRequestApprovalForm,
)
from clubs.models import (
    Club,
    ClubInvitationLink,
    ClubJoinRequest,
    JoinRequestStatus,
)
from clubs.services import (
    approve_join_request,
    create_invitation_link,
    find_user_by_email,
    reject_join_request,
    revoke_invitation_links,
    submit_join_request,
)
from clubs.views.utils import is_club_admin_or_creator, paginate

ALREADY_REVIEWED_MESSAGE = "This request has already been reviewed."


def get_invitation_link(token: str) -> ClubInvitationLink | None:
    """
    The invitation link with this token, whether or not it still works.
    """
    return ClubInvitationLink.objects.select_related("club").filter(token=token).first()


@method_decorator(never_cache, name="dispatch")
class ClubJoinView(View):
    """
    Public form, reached through an invitation link, to ask to join a club.
    """

    template = "clubs/join_form.html"
    invalid_template = "clubs/join_invalid.html"

    def get(self, request, token: str):
        link = get_invitation_link(token)
        if link is None or not link.is_usable:
            return render(request, self.invalid_template, status=HTTPStatus.NOT_FOUND)
        context = {"club": link.club, "form": ClubJoinRequestForm()}
        return render(request, self.template, context)

    def post(self, request, token: str):
        link = get_invitation_link(token)
        if link is None or not link.is_usable:
            return render(request, self.invalid_template, status=HTTPStatus.NOT_FOUND)
        form = ClubJoinRequestForm(request.POST)
        if form.is_valid():
            if submit_join_request(link, form.cleaned_data):
                return redirect("clubs:join-done", token=link.token)
            form.add_error(
                None,
                "This club cannot take new requests right now. "
                "Please contact a club admin.",
            )
        return render(request, self.template, {"club": link.club, "form": form})


class ClubJoinDoneView(View):
    """
    Confirms that a join request was sent.
    """

    def get(self, request, token: str):
        link = get_invitation_link(token)
        if link is None:
            return render(
                request, "clubs/join_invalid.html", status=HTTPStatus.NOT_FOUND
            )
        return render(request, "clubs/join_done.html", {"club": link.club})


class ClubInvitationView(LoginRequiredMixin, View):
    """
    Lets admins manage the club's invitation link and see who is waiting.
    """

    template = "clubs/invitations.html"

    def _get_context(self, request, club: Club, form=None) -> dict:
        link = club.invitation_links.filter(revoked_at__isnull=True).first()
        link_url = ""
        if link:
            link_url = request.build_absolute_uri(
                reverse("clubs:join", kwargs={"token": link.token})
            )
        pending = club.join_requests.filter(status=JoinRequestStatus.PENDING)
        page_obj, pg = paginate(request, pending, {})
        return {
            "club": club,
            "link": link,
            "link_url": link_url,
            "form": form or InvitationLinkForm(),
            "join_requests": page_obj.object_list,
            "pg": pg,
        }

    def get(self, request, club_id: int):
        club = get_object_or_404(Club, id=club_id)
        if not is_club_admin_or_creator(request, club):
            return render(request, "clubs/403.html", status=HTTPStatus.FORBIDDEN)
        return render(request, self.template, self._get_context(request, club))

    def post(self, request, club_id: int):
        club = get_object_or_404(Club, id=club_id)
        if not is_club_admin_or_creator(request, club):
            return render(request, "clubs/403.html", status=HTTPStatus.FORBIDDEN)

        if request.POST.get("action") == "revoke":
            revoke_invitation_links(club)
            messages.success(request, "The invitation link no longer works.")
            return redirect("clubs:club-invitations", club_id=club.id)

        form = InvitationLinkForm(request.POST)
        if not form.is_valid():
            context = self._get_context(request, club, form=form)
            return render(request, self.template, context)
        create_invitation_link(club, request.user, form.cleaned_data["days"])
        messages.success(request, "New invitation link created.")
        return redirect("clubs:club-invitations", club_id=club.id)


class ClubJoinRequestReviewView(LoginRequiredMixin, View):
    """
    Lets an admin approve or reject one join request.
    """

    template = "clubs/join_request_review.html"

    def _get_context(
        self, club: Club, join_request: ClubJoinRequest, form=None
    ) -> dict:
        user = find_user_by_email(join_request.email)
        return {
            "club": club,
            "join_request": join_request,
            "is_pending": join_request.status == JoinRequestStatus.PENDING,
            "existing_account": user is not None,
            "existing_member": (
                club.members.filter(user=user).first() if user else None
            ),
            "form": form or JoinRequestApprovalForm(),
        }

    def get(self, request, club_id: int, request_id: int):
        club = get_object_or_404(Club, id=club_id)
        if not is_club_admin_or_creator(request, club):
            return render(request, "clubs/403.html", status=HTTPStatus.FORBIDDEN)
        join_request = get_object_or_404(ClubJoinRequest, id=request_id, club=club)
        return render(request, self.template, self._get_context(club, join_request))

    def post(self, request, club_id: int, request_id: int):
        club = get_object_or_404(Club, id=club_id)
        if not is_club_admin_or_creator(request, club):
            return render(request, "clubs/403.html", status=HTTPStatus.FORBIDDEN)
        join_request = get_object_or_404(ClubJoinRequest, id=request_id, club=club)

        action = request.POST.get("action")
        if action == "reject":
            if reject_join_request(join_request, request.user):
                messages.success(
                    request, f"Request from {join_request.email} rejected."
                )
            else:
                messages.info(request, ALREADY_REVIEWED_MESSAGE)
            return redirect("clubs:club-invitations", club_id=club.id)

        form = JoinRequestApprovalForm(request.POST)
        if action != "approve" or not form.is_valid():
            context = self._get_context(club, join_request, form=form)
            return render(request, self.template, context)

        membership = approve_join_request(
            join_request, request.user, **form.cleaned_data
        )
        if membership is None:
            messages.info(request, ALREADY_REVIEWED_MESSAGE)
        else:
            messages.success(
                request, f"{membership.user.email} added to club: {club.name}"
            )
            if not send_join_approved_email(membership, request):
                messages.warning(
                    request,
                    "The approval email could not be sent. "
                    "Please let the new member know yourself.",
                )
        return redirect("clubs:club-invitations", club_id=club.id)
