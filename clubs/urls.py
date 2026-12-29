from django.urls import path

from clubs.views.club_category_view import ClubCategoryListView
from clubs.views.club_due_view import ClubDueListView, ClubIndividualDueListView
from clubs.views.club_financial_view import (
    ClubFinancialYearCreateView,
    ClubFinancialYearDetailView,
    ClubFinancialYearListView,
    FinancialYearDueCreateView,
    FinancialYearIndividualDueCreateView,
    FinancialYearParticipantCreateView,
)
from clubs.views.club_participant_view import ClubParticipantListView
from clubs.views.club_reports_view import (
    CashFlowStatementView,
    FinancialReportListView,
    FinancialReportView,
    MonthlyReportView,
    SendMonthlyReportEmailsView,
)
from clubs.views.club_transactions_view import (
    ClubFinancialYearExpensesView,
    ExpenseCreateView,
    FinancialTransactionCreateView,
    FinancialTransactionDetailView,
    IncomeView,
    RevenueCreateView,
)
from clubs.views.club_views import ClubDetailView, ClubsListView
from clubs.views.invitation_views import (
    ClubInvitationView,
    ClubJoinDoneView,
    ClubJoinRequestReviewView,
    ClubJoinView,
)
from clubs.views.member_views import (
    ClubMemberListView,
    ClubMemberShipCreateView,
    ClubMemberShipDetailView,
)

app_name = "clubs"

urlpatterns = [
    path("", ClubsListView.as_view(), name="index"),
    path("<int:club_id>/", ClubDetailView.as_view(), name="detail"),
    path(
        "<int:club_id>/members/",
        ClubMemberListView.as_view(),
        name="club-members",
    ),
    path(
        "<int:club_id>/member/create",
        ClubMemberShipCreateView.as_view(),
        name="club-member-create",
    ),
    path(
        "<int:club_id>/member/<int:member_id>/",
        ClubMemberShipDetailView.as_view(),
        name="club-member-detail",
    ),
    path(
        "<int:club_id>/invitations/",
        ClubInvitationView.as_view(),
        name="club-invitations",
    ),
    path(
        "<int:club_id>/join-requests/<int:request_id>/",
        ClubJoinRequestReviewView.as_view(),
        name="club-join-request",
    ),
    path("join/<str:token>/", ClubJoinView.as_view(), name="join"),
    path("join/<str:token>/done/", ClubJoinDoneView.as_view(), name="join-done"),
    path(
        "<int:club_id>/categories/",
        ClubCategoryListView.as_view(),
        name="categories",
    ),
    path(
        "<int:club_id>/financial-years/",
        ClubFinancialYearListView.as_view(),
        name="financial-year-list",
    ),
    path(
        "<int:club_id>/financial-year/",
        ClubFinancialYearCreateView.as_view(),
        name="financial-year",
    ),
    path(
        "<int:club_id>/financial-year/<int:financial_year_id>/",
        ClubFinancialYearDetailView.as_view(),
        name="financial-year-detail",
    ),
    path(
        "<int:club_id>/financial-year/<int:financial_year_id>/expenses/",
        ClubFinancialYearExpensesView.as_view(),
        name="financial-year-expenses",
    ),
    path(
        "<int:club_id>/financial-year/<int:financial_year_id>/revenue/",
        IncomeView.as_view(),
        name="financial-year-revenue",
    ),
    path(
        "<int:club_id>/financial-year/<int:financial_year_id>/revenue/add/",
        RevenueCreateView.as_view(),
        name="financial-year-revenue-create",
    ),
    path(
        "<int:club_id>/financial-year/<int:financial_year_id>/expense/",
        ExpenseCreateView.as_view(),
        name="financial-year-expense",
    ),
    path(
        "<int:club_id>/financial-year/<int:financial_year_id>/dues/",
        ClubDueListView.as_view(),
        name="financial-year-dues",
    ),
    path(
        "<int:club_id>/financial-year/<int:financial_year_id>/due/",
        FinancialYearDueCreateView.as_view(),
        name="financial-year-due",
    ),
    path(
        "<int:club_id>/financial-year/<int:financial_year_id>/individual-dues/",
        ClubIndividualDueListView.as_view(),
        name="financial-year-individual-dues",
    ),
    path(
        "<int:club_id>/financial-year/<int:financial_year_id>/individual-due/",
        FinancialYearIndividualDueCreateView.as_view(),
        name="financial-year-individual-due",
    ),
    path(
        "<int:club_id>/financial-year/<int:financial_year_id>/transaction/",
        FinancialTransactionCreateView.as_view(),
        name="financial-transaction",
    ),
    path(
        "<int:club_id>/financial-year/<int:financial_year_id>/transaction/<int:transaction_id>/",
        FinancialTransactionDetailView.as_view(),
        name="financial-transaction-detail",
    ),
    path(
        "<int:club_id>/financial-year/<int:financial_year_id>/participants/",
        ClubParticipantListView.as_view(),
        name="financial-year-participants",
    ),
    path(
        "<int:club_id>/financial-year/<int:financial_year_id>/participant/",
        FinancialYearParticipantCreateView.as_view(),
        name="financial-year-participant",
    ),
    path(
        "reports/",
        FinancialReportListView.as_view(),
        name="financial-year-report-list",
    ),
    path(
        "<int:club_id>/financial-year/<int:financial_year_id>/reports/",
        FinancialReportView.as_view(),
        name="financial-reports",
    ),
    path(
        "<int:club_id>/financial-year/<int:financial_year_id>/reports/cash-flow/",
        CashFlowStatementView.as_view(),
        name="financial-report-cash-flow",
    ),
    path(
        "<int:club_id>/financial-year/<int:financial_year_id>/reports/monthly/",
        MonthlyReportView.as_view(),
        name="financial-report-monthly",
    ),
    path(
        "<int:club_id>/financial-year/<int:financial_year_id>/reports/send/",
        SendMonthlyReportEmailsView.as_view(),
        name="send-monthly-report",
    ),
]
