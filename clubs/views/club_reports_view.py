import logging
from calendar import monthrange
from dataclasses import dataclass, fields
from datetime import date, datetime
from decimal import Decimal
from http import HTTPStatus

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.mail import EmailMultiAlternatives
from django.core.paginator import Page
from django.db.models import QuerySet, Sum
from django.shortcuts import redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.html import strip_tags
from django.utils.http import urlencode
from django.views import View

from clubs.context_processors import CURRENT_CLUB_SESSION_KEY
from clubs.models import (
    Club,
    ClubMembership,
    DuePeriod,
    FinancialTransaction,
    FinancialYear,
    FinancialYearContribution,
    FinancialYearParticipant,
    IndividualDue,
)
from clubs.views.utils import is_club_admin_or_creator, paginate

logger = logging.getLogger(__name__)

MONTH_CHOICES = [
    (1, "January"),
    (2, "February"),
    (3, "March"),
    (4, "April"),
    (5, "May"),
    (6, "June"),
    (7, "July"),
    (8, "August"),
    (9, "September"),
    (10, "October"),
    (11, "November"),
    (12, "December"),
]


@dataclass
class ParticipantDue:
    """
    A participant's due, credits and debits up to the selected month.
    """

    user_id: int
    first_name: str
    last_name: str
    due: float
    total_credit: float
    total_debit: float
    total_outstanding: float
    month_due: float = 0
    month_paid: float = 0


@dataclass
class CashFlowStatementContext:
    """
    Template context for the cash flow statement page.
    """

    club: Club
    financial_year: FinancialYear
    financial_transactions: QuerySet[FinancialTransaction]
    selected_month: datetime
    month_strip: dict
    year_choices: list[tuple[int, int]]
    sum_credit: float
    sum_debit: float
    is_club_admin: bool
    page_obj: Page
    pagination: dict

    def to_dict(self) -> dict:
        return {f.name: getattr(self, f.name) for f in fields(self)}


@dataclass
class MonthlyReportContext:
    """
    Template context for the monthly report page.
    """

    club: Club
    financial_year: FinancialYear
    selected_month: datetime
    month_strip: dict
    year_choices: list[tuple[int, int]]
    participant_dues: list[ParticipantDue]
    member_options: list[ParticipantDue]
    selected_member: str
    sum_outstanding: float
    sum_due: float
    sum_paid: float
    sum_month_due: float
    sum_month_paid: float
    total_members: int
    is_club_admin: bool
    page_obj: Page
    pagination: dict

    def to_dict(self) -> dict:
        # Shallow on purpose: dataclasses.asdict would deep-copy model
        # instances and turn ParticipantDue objects back into dicts.
        return {f.name: getattr(self, f.name) for f in fields(self)}


@dataclass
class MonthlyReportEmailContext:
    """
    Template context for templates/clubs/emails/monthly_report_email.html.
    """

    club: Club
    financial_year: FinancialYear
    report_month: date
    recipient_first_name: str
    currency: str
    paid: Decimal
    due: Decimal
    financial_year_paid_to_date: Decimal
    is_fully_paid: bool
    other_members_count: int
    others_paid: Decimal
    club_collected: Decimal
    club_due: Decimal
    collected_pct: int
    remaining_pct: int
    fully_paid_count: int
    member_count: int
    expenses: list[dict]
    total_expenses: Decimal
    net_added: Decimal
    report_url: str
    settings_url: str
    unsubscribe_url: str

    def to_dict(self) -> dict:
        return {f.name: getattr(self, f.name) for f in fields(self)}


@dataclass
class MonthlyFigures:
    """
    Per-member amounts (keyed by club member id) for one monthly report.
    """

    paid_in_month: dict[int, Decimal]
    paid_to_date: dict[int, Decimal]
    due_by_member: dict[int, Decimal]

    def is_fully_paid(self, member_id: int) -> bool:
        due = self.due_by_member[member_id]
        return due > 0 and self.paid_to_date.get(member_id, Decimal("0")) >= due


def get_month_end(month_date: date | datetime) -> date:
    """
    Return the last day of the month that `month_date` falls in.
    """
    return date(
        month_date.year,
        month_date.month,
        monthrange(month_date.year, month_date.month)[1],
    )


def month_url(kept: dict, year: int, month: int) -> str:
    """Build a query string link to a month, preserving the kept params."""
    return "?" + urlencode({**kept, "month": month, "year": year})


def sum_contributions(dues, due_period: DuePeriod) -> float:
    """
    Sum the contribution amounts of the given due period.
    """
    return (
        dues.filter(due_period=due_period.value).aggregate(total=Sum("amount"))["total"]
        or 0
    )


def compute_contribution_due(dues, no_of_months: int) -> float:
    """
    Compute the total contribution due over the first `no_of_months` months of a
    financial year. Each period's contribution falls due at the start of the
    period: monthly every month, quarterly every 3 months and yearly every 12
    months, all counted from the financial year start.
    """
    if no_of_months < 1:
        return 0
    quarters = -(-no_of_months // 3)
    years = -(-no_of_months // 12)
    return (
        sum_contributions(dues, DuePeriod.MONTHLY) * no_of_months
        + sum_contributions(dues, DuePeriod.QUARTERLY) * quarters
        + sum_contributions(dues, DuePeriod.YEARLY) * years
    )


def compute_contribution_due_in_month(dues, month_number: int) -> float:
    """
    Compute the contribution falling due in the month at position `month_number`
    (1 = first month of the financial year).
    """
    if month_number < 1:
        return 0
    due = sum_contributions(dues, DuePeriod.MONTHLY)
    if (month_number - 1) % 3 == 0:
        due += sum_contributions(dues, DuePeriod.QUARTERLY)
    if (month_number - 1) % 12 == 0:
        due += sum_contributions(dues, DuePeriod.YEARLY)
    return due


def calculate_due_for_selected_month(
    dues,
    participant: FinancialYearParticipant,
    selected_month_obj: datetime,
) -> float:
    """
    Calculate what falls due for the participant in the selected month only:
    the contributions falling due that month plus individual dues dated within
    that month.
    """
    start = participant.financial_year.start_date
    month_number = (
        (selected_month_obj.year - start.year) * 12
        + selected_month_obj.month
        - start.month
        + 1
    )
    contributions = compute_contribution_due_in_month(dues, month_number)
    individual_dues = IndividualDue.objects.filter(
        financial_year=participant.financial_year,
        club_member=participant.club_member,
        due_date__year=selected_month_obj.year,
        due_date__month=selected_month_obj.month,
    ).aggregate(total_individual_due=Sum("amount"))
    return contributions + (individual_dues["total_individual_due"] or 0)


def calculate_cumulative_due_up_to_selected_month(
    dues,
    participant: FinancialYearParticipant,
    no_of_months: int,
    selected_month_obj: datetime,
) -> float:
    """
    Calculate the due for given participant, includes all months upto current month.
    """
    contributions = compute_contribution_due(dues, no_of_months)
    individual_dues = IndividualDue.objects.filter(
        financial_year=participant.financial_year,
        club_member=participant.club_member,
        due_date__lte=get_month_end(selected_month_obj),
    ).aggregate(total_individual_due=Sum("amount"))
    return contributions + (individual_dues["total_individual_due"] or 0)


class FinancialReportBaseView(LoginRequiredMixin, View):
    """
    Shared access check and month/year resolution for the standalone report
    pages of a financial year.
    """

    template_name: str

    def get_no_of_months(
        self,
        selected_date: date,
        financial_year: FinancialYear,
    ) -> int:
        """
        Return the number of months from the financial year start to the selected date (inclusive).
        """
        start = financial_year.start_date
        return (
            (selected_date.year - start.year) * 12
            + (selected_date.month - start.month)
            + 1
        )

    def get_selected_month_and_year(
        self,
        selected_month: str | None,
        selected_year: str | None,
        financial_year: FinancialYear,
        fy_years: list[int],
    ) -> tuple[int, int]:
        """
        Resolve and validate month/year from request params. Return defaults when invalid.
        """
        current_datetime = datetime.now()
        if not selected_month or selected_month not in [str(i) for i in range(1, 13)]:
            month = current_datetime.month
            year = current_datetime.year
        else:
            month = int(selected_month)
            try:
                if not selected_year or int(selected_year) not in fy_years:
                    year = (
                        current_datetime.year
                        if current_datetime.year in fy_years
                        else financial_year.end_date.year
                    )
                else:
                    year = int(selected_year)
            except (ValueError, TypeError):
                year = (
                    current_datetime.year
                    if current_datetime.year in fy_years
                    else financial_year.end_date.year
                )
        return (month, year)

    def build_participant_dues(
        self,
        financial_year: FinancialYear,
        selected_month_obj: datetime,
        selected_month: int,
        selected_year: int,
    ) -> list[ParticipantDue]:
        """
        Build the list of participant dues with credits and debits for each participant.
        """
        no_of_months = self.get_no_of_months(
            date(selected_year, selected_month, 1), financial_year
        )
        applicable_dues = FinancialYearContribution.objects.filter(
            financial_year=financial_year
        )
        participants = FinancialYearParticipant.objects.filter(
            financial_year=financial_year
        ).select_related("club_member__user")
        participant_dues = []
        for participant in participants:
            participant_due = calculate_cumulative_due_up_to_selected_month(
                applicable_dues, participant, no_of_months, selected_month_obj
            )
            transaction_sums = self.get_participants_transactions(
                participant.club_member, financial_year, selected_month_obj
            )
            total_credit = transaction_sums["total_credit"] or 0
            total_debit = transaction_sums["total_debit"] or 0
            total_outstanding = participant_due - total_credit
            participant_dues.append(
                ParticipantDue(
                    user_id=participant.club_member.user_id,
                    first_name=participant.club_member.user.first_name,
                    last_name=participant.club_member.user.last_name,
                    due=participant_due,
                    total_credit=total_credit,
                    total_debit=total_debit,
                    month_due=calculate_due_for_selected_month(
                        applicable_dues, participant, selected_month_obj
                    ),
                    month_paid=FinancialTransaction.objects.filter(
                        financial_year=financial_year,
                        club_member=participant.club_member,
                        transaction_date__year=selected_year,
                        transaction_date__month=selected_month,
                    ).aggregate(total=Sum("credit"))["total"]
                    or 0,
                    total_outstanding=total_outstanding,
                )
            )
        return participant_dues

    def get_participants_transactions(
        self,
        club_member: ClubMembership,
        financial_year: FinancialYear,
        selected_month_obj: datetime,
    ):
        """
        Sum up the credits and debits for a single club_member up to and including
        the selected month.
        """
        end_of_month = get_month_end(selected_month_obj)
        return FinancialTransaction.objects.filter(
            financial_year=financial_year,
            transaction_date__lte=end_of_month,
            club_member=club_member,
        ).aggregate(total_credit=Sum("credit"), total_debit=Sum("debit"))

    def build_month_strip(
        self,
        request,
        financial_year: FinancialYear,
        selected_month: int,
        selected_year: int,
        year_choices: list[tuple[int, int]],
        extra_params: dict | None = None,
    ) -> dict:
        """
        Build the data for the month strip shown above the report tables: one
        chip per month of the selected year, plus previous/next links.
        """
        kept = {k: v for k, v in (extra_params or {}).items() if v}
        per_page = request.GET.get("per_page")
        if per_page:
            kept["per_page"] = per_page

        today = date.today()
        paid_months = set(
            FinancialTransaction.objects.filter(
                financial_year=financial_year,
                transaction_date__year=selected_year,
                credit__gt=0,
            ).values_list("transaction_date__month", flat=True)
        )
        months = [
            {
                "number": number,
                "short": name[:3],
                "name": name,
                "url": month_url(kept, selected_year, number),
                "is_selected": number == selected_month,
                "is_today": (selected_year, number) == (today.year, today.month),
                "is_future": (selected_year, number) > (today.year, today.month),
                "has_payments": number in paid_months,
            }
            for number, name in MONTH_CHOICES
        ]
        first_year, last_year = year_choices[0][0], year_choices[-1][0]
        previous_url = next_url = None
        if (selected_year, selected_month) > (first_year, 1):
            year, month = (
                (selected_year - 1, 12)
                if selected_month == 1
                else (selected_year, selected_month - 1)
            )
            previous_url = month_url(kept, year, month)
        if (selected_year, selected_month) < (last_year, 12):
            year, month = (
                (selected_year + 1, 1)
                if selected_month == 12
                else (selected_year, selected_month + 1)
            )
            next_url = month_url(kept, year, month)
        return {
            "months": months,
            "selected_year": selected_year,
            "selected_month": selected_month,
            "previous_url": previous_url,
            "next_url": next_url,
            "hidden_params": kept,
        }

    def get(self, request, club_id, financial_year_id):
        """
        Handle GET requests to display a report page.
        """
        try:
            club = Club.objects.get(id=club_id)
            is_creator = club.created_by_id == request.user.id
            is_member = club.members.filter(user=request.user).exists()
            if not is_creator and not is_member:
                return render(request, "clubs/403.html", status=HTTPStatus.FORBIDDEN)
            financial_year = club.financial_years.get(id=financial_year_id)
        except (Club.DoesNotExist, FinancialYear.DoesNotExist):
            return redirect("clubs:index")
        fy_years = list(
            range(
                financial_year.start_date.year,
                financial_year.end_date.year + 1,
            )
        )
        selected_month, selected_year = self.get_selected_month_and_year(
            request.GET.get("month"),
            request.GET.get("year"),
            financial_year,
            fy_years,
        )
        context = self.build_context(
            request,
            club,
            financial_year,
            selected_month,
            selected_year,
            [(y, y) for y in fy_years],
        )
        return render(request, self.template_name, context.to_dict())

    def build_context(
        self,
        request,
        club: Club,
        financial_year: FinancialYear,
        selected_month: int,
        selected_year: int,
        year_choices: list[tuple[int, int]],
    ):
        raise NotImplementedError


class CashFlowStatementView(FinancialReportBaseView):
    """
    Credits and debits recorded in the selected month of a financial year.
    """

    template_name = "clubs/cash_flow_statement.html"

    def build_context(
        self, request, club, financial_year, selected_month, selected_year, year_choices
    ) -> CashFlowStatementContext:
        period = FinancialTransaction.objects.filter(
            financial_year=financial_year,
            transaction_date__month=selected_month,
            transaction_date__year=selected_year,
        )
        totals = period.aggregate(total_credit=Sum("credit"), total_debit=Sum("debit"))
        page_obj, pagination = paginate(
            request,
            period.order_by("transaction_date", "id").select_related(
                "club_member__user"
            ),
            {"month": selected_month, "year": selected_year},
        )
        return CashFlowStatementContext(
            club=club,
            financial_year=financial_year,
            financial_transactions=page_obj.object_list,
            page_obj=page_obj,
            pagination=pagination,
            selected_month=datetime(selected_year, selected_month, 1),
            month_strip=self.build_month_strip(
                request, financial_year, selected_month, selected_year, year_choices
            ),
            year_choices=year_choices,
            sum_credit=totals["total_credit"] or 0,
            sum_debit=totals["total_debit"] or 0,
            is_club_admin=club.members.filter(
                user=request.user, is_admin=True
            ).exists(),
        )


class MonthlyReportView(FinancialReportBaseView):
    """
    What each participant owed and paid up to the selected month.
    """

    template_name = "clubs/monthly_report.html"

    def build_context(
        self, request, club, financial_year, selected_month, selected_year, year_choices
    ) -> MonthlyReportContext:
        selected_month_obj = datetime(selected_year, selected_month, 1)
        member_options = self.build_participant_dues(
            financial_year, selected_month_obj, selected_month, selected_year
        )
        participant_dues = member_options
        selected_member = request.GET.get("member", "")
        if selected_member.isdigit():
            participant_dues = [
                p for p in member_options if p.user_id == int(selected_member)
            ]
        else:
            selected_member = ""
        sum_paid = sum(p.total_credit for p in member_options)
        sum_due = sum(p.due for p in member_options)
        page_obj, pagination = paginate(
            request,
            participant_dues,
            {
                "month": selected_month,
                "year": selected_year,
                "member": selected_member,
            },
        )
        return MonthlyReportContext(
            club=club,
            financial_year=financial_year,
            selected_month=selected_month_obj,
            month_strip=self.build_month_strip(
                request,
                financial_year,
                selected_month,
                selected_year,
                year_choices,
                {"member": selected_member},
            ),
            year_choices=year_choices,
            participant_dues=list(page_obj.object_list),
            page_obj=page_obj,
            pagination=pagination,
            member_options=member_options,
            selected_member=selected_member,
            sum_due=sum_due,
            sum_paid=sum_paid,
            sum_month_due=sum(p.month_due for p in member_options),
            sum_month_paid=sum(p.month_paid for p in member_options),
            sum_outstanding=sum_due - sum_paid,
            total_members=len(member_options),
            is_club_admin=club.members.filter(
                user=request.user, is_admin=True
            ).exists(),
        )


class FinancialReportView(LoginRequiredMixin, View):
    """
    Legacy combined-report URL: send people to the matching standalone page,
    keeping the month, year and member filters.
    """

    def get(self, request, club_id, financial_year_id):
        kwargs = {"club_id": club_id, "financial_year_id": financial_year_id}
        monthly = request.GET.get("member") or request.GET.get("tab") == "monthly"
        url = reverse(
            (
                "clubs:financial-report-monthly"
                if monthly
                else "clubs:financial-report-cash-flow"
            ),
            kwargs=kwargs,
        )
        params = {
            k: request.GET[k] for k in ("month", "year", "member") if request.GET.get(k)
        }
        return redirect(f"{url}?{urlencode(params)}" if params else url)


class SendMonthlyReportEmailsView(LoginRequiredMixin, View):
    """
    Email the monthly report to every participant of a financial year.

    POST only. Requires ``month`` and ``year`` (the year must fall within the
    financial year); only club admins may trigger it.
    """

    currency = "UGX"

    @staticmethod
    def parse_report_month(
        month: str | None, year: str | None, financial_year: FinancialYear
    ) -> date | None:
        """
        Return the first day of the requested month, or None if month or year
        is missing or invalid.
        """
        try:
            month_number, year_number = int(month), int(year)
        except (TypeError, ValueError):
            return None
        if not 1 <= month_number <= 12:
            return None
        if not (
            financial_year.start_date.year
            <= year_number
            <= financial_year.end_date.year
        ):
            return None
        return date(year_number, month_number, 1)

    def post(self, request, club_id, financial_year_id):
        club = Club.objects.filter(id=club_id).first()
        if not club:
            return redirect("clubs:index")
        if not ClubMembership.objects.filter(
            club=club, user=request.user, is_admin=True
        ).exists():
            messages.error(
                request,
                message="You do not have permission to send reports for this club.",
            )
            return redirect("clubs:detail", club_id=club.id)
        financial_year = club.financial_years.filter(id=financial_year_id).first()
        if not financial_year:
            return redirect("clubs:detail", club_id=club.id)

        reports_url = self.reports_path(club, financial_year)
        report_month = self.parse_report_month(
            request.POST.get("month"), request.POST.get("year"), financial_year
        )
        if not report_month:
            messages.error(
                request,
                "Select a valid month and year within the financial year.",
            )
            return redirect(reports_url)

        participants = list(
            FinancialYearParticipant.objects.filter(
                financial_year=financial_year
            ).select_related("club_member__user")
        )
        if not participants:
            messages.info(request, "This financial year has no participants.")
            return redirect(reports_url)

        sent, failed = 0, 0
        for recipient, context in self.build_contexts(
            request, club, financial_year, participants, report_month
        ):
            if self.send_email(context, recipient):
                sent += 1
            else:
                failed += 1
        if sent:
            messages.success(
                request,
                f"{report_month:%B %Y} report sent to {sent} "
                f"participant{'s' if sent != 1 else ''}.",
            )
        if failed:
            messages.error(
                request,
                f"Could not send the report to {failed} "
                f"participant{'s' if failed != 1 else ''}.",
            )
        return redirect(reports_url)

    @staticmethod
    def reports_path(club: Club, financial_year: FinancialYear) -> str:
        return reverse(
            "clubs:financial-report-monthly",
            kwargs={"club_id": club.id, "financial_year_id": financial_year.id},
        )

    def build_contexts(
        self,
        request,
        club: Club,
        financial_year: FinancialYear,
        participants: list[FinancialYearParticipant],
        report_month: date,
    ) -> list[tuple[str, MonthlyReportEmailContext]]:
        """
        Build a (recipient email, context) pair per participant for the month.
        """
        month_transactions = FinancialTransaction.objects.filter(
            financial_year=financial_year,
            transaction_date__year=report_month.year,
            transaction_date__month=report_month.month,
        )
        figures = MonthlyFigures(
            paid_in_month=self.totals_by_member(month_transactions, "credit"),
            paid_to_date=self.totals_by_member(
                FinancialTransaction.objects.filter(
                    financial_year=financial_year,
                    transaction_date__lte=get_month_end(report_month),
                ),
                "credit",
            ),
            due_by_member=self.compute_due_by_member(
                financial_year, participants, report_month
            ),
        )
        club_fields = self.build_club_fields(
            request,
            club,
            financial_year,
            participants,
            report_month,
            month_transactions,
            figures,
        )
        built = (
            self.build_participant_context(request, participant, club_fields, figures)
            for participant in participants
        )
        return [item for item in built if item]

    def compute_due_by_member(
        self,
        financial_year: FinancialYear,
        participants: list[FinancialYearParticipant],
        report_month: date,
    ) -> dict[int, Decimal]:
        """
        Total due per member from the start of the financial year to the end of
        the month.
        """
        zero = Decimal("0")
        no_of_months = FinancialReportBaseView().get_no_of_months(
            report_month, financial_year
        )
        contribution_due = Decimal(
            compute_contribution_due(
                FinancialYearContribution.objects.filter(financial_year=financial_year),
                no_of_months,
            )
        )
        individual_due = self.totals_by_member(
            IndividualDue.objects.filter(
                financial_year=financial_year,
                due_date__lte=get_month_end(report_month),
            ),
            "amount",
        )
        return {
            p.club_member_id: contribution_due
            + individual_due.get(p.club_member_id, zero)
            for p in participants
        }

    def build_club_fields(
        self,
        request,
        club: Club,
        financial_year: FinancialYear,
        participants: list[FinancialYearParticipant],
        report_month: date,
        month_transactions,
        figures: "MonthlyFigures",
    ) -> dict:
        """
        Club-wide fields shared by every participant's email context.
        """
        zero = Decimal("0")
        club_collected = (
            month_transactions.aggregate(total=Sum("credit"))["total"] or zero
        )
        club_collected_to_date = sum(
            (figures.paid_to_date.get(p.club_member_id, zero) for p in participants),
            zero,
        )
        club_due = sum(figures.due_by_member.values(), zero)
        collected_pct = (
            min(100, round(club_collected_to_date / club_due * 100))
            if club_due > 0
            else 0
        )
        expenses, total_expenses = self.compute_expenses(month_transactions)
        report_url = request.build_absolute_uri(
            self.reports_path(club, financial_year)
            + f"?month={report_month.month}&year={report_month.year}"
        )
        return {
            "club": club,
            "financial_year": financial_year,
            "report_month": report_month,
            "currency": self.currency,
            "club_collected": club_collected,
            "club_due": club_due,
            "collected_pct": collected_pct,
            "remaining_pct": 100 - collected_pct,
            "fully_paid_count": sum(
                figures.is_fully_paid(p.club_member_id) for p in participants
            ),
            "member_count": len(participants),
            "expenses": expenses,
            "total_expenses": total_expenses,
            "net_added": club_collected - total_expenses,
            "report_url": report_url,
        }

    @staticmethod
    def totals_by_member(queryset, field: str) -> dict[int, Decimal]:
        """
        Sum `field` per club member, keyed by club member id.
        """
        rows = queryset.values("club_member").annotate(total=Sum(field))
        return {row["club_member"]: row["total"] or Decimal("0") for row in rows}

    def compute_expenses(self, month_transactions) -> tuple[list[dict], Decimal]:
        """
        Return the month's expense line items and their total.
        """
        expense_rows = month_transactions.filter(debit__gt=0).order_by(
            "transaction_date", "id"
        )
        expenses = [
            {
                "description": e.description,
                "date_label": f"{e.transaction_date:%d %b}",
                "amount": e.debit,
            }
            for e in expense_rows
        ]
        total_expenses = sum((e["amount"] for e in expenses), Decimal("0"))
        return expenses, total_expenses

    def build_participant_context(
        self,
        request,
        participant: FinancialYearParticipant,
        club_fields: dict,
        figures: "MonthlyFigures",
    ) -> tuple[str, MonthlyReportEmailContext] | None:
        """
        Build the (recipient email, context) pair for one participant, or None
        if the member has no email address.
        """
        member = participant.club_member
        user = member.user
        if not user.email:
            logger.warning("Skipping monthly report for member %s: no email", member.id)
            return None
        zero = Decimal("0")
        paid = figures.paid_in_month.get(member.id, zero)
        member_url = request.build_absolute_uri(
            reverse(
                "clubs:club-member-detail",
                kwargs={"club_id": club_fields["club"].id, "member_id": member.id},
            )
        )
        context = MonthlyReportEmailContext(
            **club_fields,
            recipient_first_name=user.first_name or user.email,
            paid=paid,
            due=figures.due_by_member[member.id],
            financial_year_paid_to_date=figures.paid_to_date.get(member.id, zero),
            is_fully_paid=figures.is_fully_paid(member.id),
            other_members_count=club_fields["member_count"] - 1,
            others_paid=club_fields["club_collected"] - paid,
            settings_url=member_url,
            unsubscribe_url=member_url,
        )
        return user.email, context

    def send_email(self, context: MonthlyReportEmailContext, recipient: str) -> bool:
        """
        Render and send one report email. Returns True on success.
        """
        try:
            html_content = render_to_string(
                "clubs/emails/monthly_report_email.html", context.to_dict()
            )
            message = EmailMultiAlternatives(
                subject=f"{context.report_month:%B %Y} report — {context.club.name}",
                body=strip_tags(html_content),
                from_email=settings.DEFAULT_FROM_EMAIL,
                to=[recipient],
            )
            message.attach_alternative(html_content, "text/html")
            message.send()
            return True
        except Exception:
            logger.exception(
                "Failed to send monthly report to %s for club %s",
                recipient,
                context.club.id,
            )
            return False


class FinancialReportListView(LoginRequiredMixin, View):
    def get(self, request):
        try:
            club_id = request.session.get(CURRENT_CLUB_SESSION_KEY)
            if club_id is None:
                messages.error(
                    request,
                    "Please select an investment club first to view its reports.",
                )
                return render(request, "clubs/financial_year_list.html")
            club = Club.objects.get(id=club_id)
            is_club_admin = is_club_admin_or_creator(request, club)
            is_member = club.members.filter(user=request.user).exists()
            if not is_club_admin and not is_member:
                return render(request, "clubs/403.html", status=HTTPStatus.FORBIDDEN)
            financial_years = list(club.financial_years.order_by("-start_date")[:25])
        except Club.DoesNotExist:
            return redirect("clubs:index")
        return render(
            request,
            "clubs/financial_year_list.html",
            {"club": club, "financial_years": financial_years},
        )
