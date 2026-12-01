from urllib.parse import urlencode

from django.core.paginator import Paginator

from clubs.models import (
    Club,
)


def is_club_admin_or_creator(request, club: Club) -> bool:
    """
    Check if the user can manage club financials (create financial years, dues, etc).
    User must be a member and either the club creator or an admin.
    Returns bool.
    """
    is_creator = club.created_by_id == request.user.id
    club_member = club.members.filter(user=request.user).first()
    if not club_member:
        return False
    can_create = is_creator or club_member.is_admin
    if not can_create:
        return False
    return True


REPORT_PAGE_SIZES = (10, 25, 50)


def page_window(current: int, total: int) -> list[int | None]:
    """
    Page numbers to show in the pager; None marks an ellipsis gap.
    """
    if total <= 7:
        return list(range(1, total + 1))
    pages: list[int | None] = [1]
    if current > 3:
        pages.append(None)
    pages.extend(range(max(2, current - 1), min(total - 1, current + 1) + 1))
    if current < total - 2:
        pages.append(None)
    pages.append(total)
    return pages


def paginate(request, items, params: dict, page_sizes=REPORT_PAGE_SIZES):
    """
    Paginate a queryset or list with Django's Paginator.

    `params` holds the other query parameters to keep when moving between
    pages or changing the page size. Returns the page and the context the
    `clubs/includes/pager.html` template needs.
    """
    try:
        per_page = int(request.GET.get("per_page", page_sizes[0]))
    except ValueError:
        per_page = page_sizes[0]
    if per_page not in page_sizes:
        per_page = page_sizes[0]
    page_obj = Paginator(items, per_page).get_page(request.GET.get("page"))
    kept = {k: v for k, v in params.items() if v not in ("", None)}
    return page_obj, {
        "page_obj": page_obj,
        "page_numbers": page_window(page_obj.number, page_obj.paginator.num_pages),
        "per_page": per_page,
        "page_sizes": page_sizes,
        "hidden_params": kept,
        "query_string": urlencode({**kept, "per_page": per_page}),
    }
