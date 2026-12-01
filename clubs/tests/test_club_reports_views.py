from datetime import date, datetime

from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.models import CustomUser as User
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
from clubs.views.club_reports_view import (
    FinancialReportBaseView,
    calculate_cumulative_due_up_to_selected_month,
    calculate_due_for_selected_month,
)


class TestGetNoOfMonths(TestCase):
    """
    Test case for FinancialReportBaseView.get_no_of_months method.
    """

    def setUp(self):
        """
        Set up test data for clubs and financial years.
        """
        self.user = User.objects.create_user(
            email="john.doe@example.com", password="testPass123"
        )
        self.club = Club.objects.create(
            name="Finance Club",
            description="A club for financial enthusiasts.",
            contact_email="jane@example.com",
            created_by=self.user,
            updated_by=self.user,
        )
        self.view = FinancialReportBaseView()

    def test_first_month_of_same_year(self):
        """
        Selected date in first month of FY returns 1.
        """
        financial_year = FinancialYear.objects.create(
            club=self.club,
            start_date=date(2023, 1, 1),
            end_date=date(2023, 12, 31),
            created_by=self.user,
            updated_by=self.user,
        )
        self.assertEqual(
            self.view.get_no_of_months(date(2023, 1, 1), financial_year), 1
        )

    def test_third_month_of_same_year(self):
        """
        Selected date in third month of FY returns 3.
        """
        financial_year = FinancialYear.objects.create(
            club=self.club,
            start_date=date(2023, 1, 1),
            end_date=date(2023, 12, 31),
            created_by=self.user,
            updated_by=self.user,
        )
        self.assertEqual(
            self.view.get_no_of_months(date(2023, 3, 1), financial_year), 3
        )

    def test_last_month_of_same_year(self):
        """
        Selected date in last month of single-year FY returns 12.
        """
        financial_year = FinancialYear.objects.create(
            club=self.club,
            start_date=date(2023, 1, 1),
            end_date=date(2023, 12, 31),
            created_by=self.user,
            updated_by=self.user,
        )
        self.assertEqual(
            self.view.get_no_of_months(date(2023, 12, 1), financial_year), 12
        )

    def test_multi_year_fy_first_year(self):
        """
        Selected date in first year of multi-year FY returns correct count.
        """
        financial_year = FinancialYear.objects.create(
            club=self.club,
            start_date=date(2024, 1, 1),
            end_date=date(2025, 12, 31),
            created_by=self.user,
            updated_by=self.user,
        )
        self.assertEqual(
            self.view.get_no_of_months(date(2024, 3, 1), financial_year), 3
        )

    def test_multi_year_fy_second_year(self):
        """
        Selected date in second year of multi-year FY returns correct count.
        """
        financial_year = FinancialYear.objects.create(
            club=self.club,
            start_date=date(2024, 1, 1),
            end_date=date(2025, 12, 31),
            created_by=self.user,
            updated_by=self.user,
        )
        self.assertEqual(
            self.view.get_no_of_months(date(2025, 3, 1), financial_year), 15
        )
        self.assertEqual(
            self.view.get_no_of_months(date(2025, 1, 1), financial_year), 13
        )

    def test_fy_starting_mid_year(self):
        """
        FY starting in July returns correct count for selected months.
        """
        financial_year = FinancialYear.objects.create(
            club=self.club,
            start_date=date(2023, 7, 1),
            end_date=date(2024, 6, 30),
            created_by=self.user,
            updated_by=self.user,
        )
        self.assertEqual(
            self.view.get_no_of_months(date(2023, 7, 1), financial_year), 1
        )
        self.assertEqual(
            self.view.get_no_of_months(date(2023, 9, 1), financial_year), 3
        )
        self.assertEqual(
            self.view.get_no_of_months(date(2024, 6, 1), financial_year), 12
        )


class TestMemberFilter(TestCase):
    """
    Test the member filter query parameter on the financial report view.
    """

    def setUp(self):
        self.user = User.objects.create_user(
            email="john.doe@example.com",
            password="testPass123",
            first_name="John",
            last_name="Doe",
        )
        self.other = User.objects.create_user(
            email="jane.roe@example.com",
            password="testPass123",
            first_name="Jane",
            last_name="Roe",
        )
        self.club = Club.objects.create(
            name="Finance Club",
            description="A club for financial enthusiasts.",
            contact_email="jane@example.com",
            created_by=self.user,
            updated_by=self.user,
        )
        self.financial_year = FinancialYear.objects.create(
            club=self.club,
            start_date=date(2023, 1, 1),
            end_date=date(2023, 12, 31),
            created_by=self.user,
            updated_by=self.user,
        )
        for u in (self.user, self.other):
            member = ClubMembership.objects.create(
                user=u, club=self.club, invited_by=self.user
            )
            FinancialYearParticipant.objects.create(
                club_member=member,
                financial_year=self.financial_year,
                created_by=self.user,
                updated_by=self.user,
            )
        self.client.force_login(self.user)
        self.url = reverse(
            "clubs:financial-report-monthly",
            args=[self.club.id, self.financial_year.id],
        )

    def test_no_filter_returns_all_participants(self):
        response = self.client.get(self.url)
        self.assertEqual(len(response.context["participant_dues"]), 2)

    def test_filter_by_user_id(self):
        response = self.client.get(self.url, {"member": self.other.id})
        dues = response.context["participant_dues"]
        self.assertEqual([d.user_id for d in dues], [self.other.id])
        self.assertEqual(len(response.context["member_options"]), 2)

    def test_filter_does_not_affect_club_total(self):
        unfiltered = self.client.get(self.url)
        filtered = self.client.get(self.url, {"member": self.other.id})
        self.assertEqual(filtered.context["sum_due"], unfiltered.context["sum_due"])
        self.assertEqual(filtered.context["sum_paid"], unfiltered.context["sum_paid"])
        self.assertEqual(filtered.context["total_members"], 2)

    def test_invalid_filter_is_ignored(self):
        response = self.client.get(self.url, {"member": "abc"})
        self.assertEqual(len(response.context["participant_dues"]), 2)

    def test_cash_flow_statement_renders_own_template(self):
        url = reverse(
            "clubs:financial-report-cash-flow",
            args=[self.club.id, self.financial_year.id],
        )
        response = self.client.get(url)
        self.assertTemplateUsed(response, "clubs/cash_flow_statement.html")
        self.assertNotIn("participant_dues", response.context)

    def test_monthly_report_renders_own_template(self):
        response = self.client.get(self.url)
        self.assertTemplateUsed(response, "clubs/monthly_report.html")
        self.assertNotIn("financial_transactions", response.context)

    def test_sidebar_links_to_both_reports(self):
        response = self.client.get(self.url)
        for name in ("financial-report-cash-flow", "financial-report-monthly"):
            self.assertContains(
                response,
                reverse(f"clubs:{name}", args=[self.club.id, self.financial_year.id]),
            )

    def _add_participants(self, count):
        for i in range(count):
            user = User.objects.create_user(
                email=f"extra{i}@example.com",
                password="testPass123",
                first_name=f"Extra{i}",
                last_name="Member",
            )
            member = ClubMembership.objects.create(
                user=user, club=self.club, invited_by=self.user
            )
            FinancialYearParticipant.objects.create(
                club_member=member,
                financial_year=self.financial_year,
                created_by=self.user,
                updated_by=self.user,
            )

    def test_monthly_report_is_paginated(self):
        self._add_participants(13)  # 15 participants in all
        response = self.client.get(self.url)
        self.assertEqual(len(response.context["participant_dues"]), 10)
        self.assertEqual(response.context["page_obj"].paginator.count, 15)
        self.assertEqual(response.context["sum_due"], 0)
        page_two = self.client.get(self.url, {"page": 2})
        self.assertEqual(len(page_two.context["participant_dues"]), 5)
        # Totals still cover every member, not just the page.
        self.assertEqual(page_two.context["total_members"], 15)

    def test_monthly_report_per_page_and_invalid_value(self):
        self._add_participants(13)
        response = self.client.get(self.url, {"per_page": 25})
        self.assertEqual(len(response.context["participant_dues"]), 15)
        response = self.client.get(self.url, {"per_page": "abc"})
        self.assertEqual(len(response.context["participant_dues"]), 10)
        response = self.client.get(self.url, {"per_page": 7})
        self.assertEqual(len(response.context["participant_dues"]), 10)

    def test_cash_flow_statement_is_paginated(self):
        for i in range(12):
            FinancialTransaction.objects.create(
                financial_year=self.financial_year,
                club_member=None,
                transaction_date=date(2023, 3, 1),
                credit=100,
                description=f"t{i}",
                created_by=self.user,
                updated_by=self.user,
            )
        url = reverse(
            "clubs:financial-report-cash-flow",
            args=[self.club.id, self.financial_year.id],
        )
        response = self.client.get(url, {"month": 3, "year": 2023})
        self.assertEqual(len(response.context["financial_transactions"]), 10)
        self.assertEqual(response.context["sum_credit"], 1200)
        page_two = self.client.get(url, {"month": 3, "year": 2023, "page": 2})
        self.assertEqual(len(page_two.context["financial_transactions"]), 2)
        self.assertContains(
            page_two, "month=3&amp;year=2023&amp;per_page=10&amp;page=1"
        )

    def test_legacy_url_redirects_to_cash_flow(self):
        legacy = reverse(
            "clubs:financial-reports", args=[self.club.id, self.financial_year.id]
        )
        cash_flow = reverse(
            "clubs:financial-report-cash-flow",
            args=[self.club.id, self.financial_year.id],
        )
        response = self.client.get(legacy, {"month": 3})
        self.assertRedirects(
            response, f"{cash_flow}?month=3", fetch_redirect_response=False
        )

    def test_legacy_url_with_member_redirects_to_monthly(self):
        legacy = reverse(
            "clubs:financial-reports", args=[self.club.id, self.financial_year.id]
        )
        response = self.client.get(legacy, {"member": self.other.id})
        self.assertRedirects(
            response,
            f"{self.url}?member={self.other.id}",
            fetch_redirect_response=False,
        )


@override_settings(
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
    DEFAULT_FROM_EMAIL="noreply@example.com",
)
class TestSendMonthlyReportEmails(TestCase):
    """
    Test sending the monthly report to every participant.
    """

    def setUp(self):
        self.admin = User.objects.create_user(
            email="admin@example.com", password="x", first_name="Ada"
        )
        self.other = User.objects.create_user(
            email="bob@example.com", password="x", first_name="Bob"
        )
        self.club = Club.objects.create(
            name="Finance Club",
            description="d",
            contact_email="c@example.com",
            created_by=self.admin,
            updated_by=self.admin,
        )
        self.fy = FinancialYear.objects.create(
            club=self.club,
            start_date=date(2023, 1, 1),
            end_date=date(2023, 12, 31),
            created_by=self.admin,
            updated_by=self.admin,
        )
        self.members = {}
        for u, is_admin in ((self.admin, True), (self.other, False)):
            m = ClubMembership.objects.create(
                user=u, club=self.club, is_admin=is_admin, invited_by=self.admin
            )
            self.members[u] = m
            FinancialYearParticipant.objects.create(
                club_member=m,
                financial_year=self.fy,
                created_by=self.admin,
                updated_by=self.admin,
            )
        FinancialTransaction.objects.create(
            financial_year=self.fy,
            description="Dues",
            credit=500,
            transaction_date=date(2023, 3, 5),
            club_member=self.members[self.admin],
            created_by=self.admin,
            updated_by=self.admin,
        )
        FinancialTransaction.objects.create(
            financial_year=self.fy,
            description="Refreshments",
            debit=120,
            transaction_date=date(2023, 3, 6),
            created_by=self.admin,
            updated_by=self.admin,
        )
        self.url = reverse("clubs:send-monthly-report", args=[self.club.id, self.fy.id])

    def test_sends_one_email_per_participant(self):
        self.client.force_login(self.admin)
        response = self.client.post(self.url, {"month": 3, "year": 2023})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(len(mail.outbox), 2)
        self.assertEqual(
            sorted(m.to[0] for m in mail.outbox),
            ["admin@example.com", "bob@example.com"],
        )
        body = next(
            m for m in mail.outbox if m.to == ["admin@example.com"]
        ).alternatives[0][0]
        self.assertIn("Hi Ada", body)
        self.assertIn("March 2023 report", body)
        self.assertIn("Refreshments", body)
        self.assertIn("UGX 380", body)  # 500 collected - 120 spent

    def test_month_and_year_are_required(self):
        self.client.force_login(self.admin)
        for data in (
            {},
            {"month": 3},
            {"year": 2023},
            {"month": 13, "year": 2023},
            {"month": "abc", "year": 2023},
            {"month": 3, "year": 2030},
        ):
            with self.subTest(data=data):
                response = self.client.post(self.url, data)
                self.assertEqual(response.status_code, 302)
        self.assertEqual(len(mail.outbox), 0)

    def test_send_button_only_shown_to_admins(self):
        reports_url = reverse(
            "clubs:financial-report-monthly", args=[self.club.id, self.fy.id]
        )
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(reports_url), "sendMonthlyReportModal")
        self.client.force_login(self.other)
        self.assertNotContains(self.client.get(reports_url), "sendMonthlyReportModal")

    def test_non_admin_cannot_send(self):
        self.client.force_login(self.other)
        self.client.post(self.url, {"month": 3, "year": 2023})
        self.assertEqual(len(mail.outbox), 0)

    def test_get_not_allowed(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(self.url).status_code, 405)


class TestIndividualDuesAcrossCalendarYears(TestCase):
    """
    Individual dues count towards every later month of a financial year, even
    when the financial year spans two calendar years.
    """

    def setUp(self):
        self.user = User.objects.create_user(email="a@example.com", password="x")
        self.club = Club.objects.create(
            name="Finance Club",
            description="d",
            contact_email="c@example.com",
            created_by=self.user,
            updated_by=self.user,
        )
        self.fy = FinancialYear.objects.create(
            club=self.club,
            start_date=date(2023, 10, 1),
            end_date=date(2024, 9, 30),
            created_by=self.user,
            updated_by=self.user,
        )
        member = ClubMembership.objects.create(
            user=self.user, club=self.club, is_admin=True, invited_by=self.user
        )
        FinancialYearParticipant.objects.create(
            club_member=member,
            financial_year=self.fy,
            created_by=self.user,
            updated_by=self.user,
        )
        IndividualDue.objects.create(
            financial_year=self.fy,
            club_member=member,
            description="Fine",
            amount=100,
            due_date=date(2023, 11, 5),
            created_by=self.user,
            updated_by=self.user,
        )
        self.client.force_login(self.user)

    def test_report_includes_due_from_previous_calendar_year(self):
        url = reverse("clubs:financial-report-monthly", args=[self.club.id, self.fy.id])
        response = self.client.get(url, {"month": 2, "year": 2024})
        self.assertEqual(response.context["participant_dues"][0].due, 100)

    def test_report_excludes_due_after_selected_month(self):
        url = reverse("clubs:financial-report-monthly", args=[self.club.id, self.fy.id])
        response = self.client.get(url, {"month": 10, "year": 2023})
        self.assertEqual(response.context["participant_dues"][0].due, 0)


class TestParticipantDueCalculations(TestCase):
    """
    Tests for calculate_due_for_selected_month and
    calculate_cumulative_due_up_to_selected_month.
    """

    def setUp(self):
        self.user = User.objects.create_user(email="a@example.com", password="x")
        self.other_user = User.objects.create_user(email="b@example.com", password="x")
        self.club = Club.objects.create(
            name="Finance Club",
            description="d",
            contact_email="c@example.com",
            created_by=self.user,
            updated_by=self.user,
        )
        self.fy = FinancialYear.objects.create(
            club=self.club,
            start_date=date(2023, 10, 1),
            end_date=date(2024, 9, 30),
            created_by=self.user,
            updated_by=self.user,
        )
        FinancialYearContribution.objects.create(
            financial_year=self.fy,
            amount=50,
            created_by=self.user,
            updated_by=self.user,
        )
        self.member = ClubMembership.objects.create(
            user=self.user, club=self.club, invited_by=self.user
        )
        other_member = ClubMembership.objects.create(
            user=self.other_user, club=self.club, invited_by=self.user
        )
        self.participant = FinancialYearParticipant.objects.create(
            club_member=self.member,
            financial_year=self.fy,
            created_by=self.user,
            updated_by=self.user,
        )
        self.dues = self.fy.contributions.all()
        self._add_due(self.member, 100, date(2023, 11, 5))
        self._add_due(self.member, 30, date(2023, 11, 28))
        self._add_due(self.member, 20, date(2024, 1, 10))
        self._add_due(other_member, 999, date(2023, 11, 10))

    def _add_due(self, member, amount, due_date):
        IndividualDue.objects.create(
            financial_year=self.fy,
            club_member=member,
            description="Fine",
            amount=amount,
            due_date=due_date,
            created_by=self.user,
            updated_by=self.user,
        )

    def test_selected_month_includes_only_that_months_individual_dues(self):
        due = calculate_due_for_selected_month(
            self.dues, self.participant, datetime(2023, 11, 1)
        )
        self.assertEqual(due, 50 + 100 + 30)

    def test_selected_month_without_individual_dues_is_monthly_contribution(self):
        due = calculate_due_for_selected_month(
            self.dues, self.participant, datetime(2023, 12, 1)
        )
        self.assertEqual(due, 50)

    def test_selected_month_matches_month_in_other_year_only_by_year(self):
        due = calculate_due_for_selected_month(
            self.dues, self.participant, datetime(2024, 11, 1)
        )
        self.assertEqual(due, 50)

    def test_cumulative_includes_earlier_individual_dues(self):
        due = calculate_cumulative_due_up_to_selected_month(
            self.dues, self.participant, 4, datetime(2024, 1, 1)
        )
        self.assertEqual(due, 50 * 4 + 100 + 30 + 20)

    def test_cumulative_includes_due_on_last_day_of_selected_month(self):
        due = calculate_cumulative_due_up_to_selected_month(
            self.dues, self.participant, 2, datetime(2023, 11, 1)
        )
        self.assertEqual(due, 50 * 2 + 100 + 30)

    def test_cumulative_excludes_later_individual_dues(self):
        due = calculate_cumulative_due_up_to_selected_month(
            self.dues, self.participant, 1, datetime(2023, 10, 1)
        )
        self.assertEqual(due, 50)

    def test_no_contributions_gives_only_individual_dues(self):
        due = calculate_due_for_selected_month(
            FinancialYearContribution.objects.none(),
            self.participant,
            datetime(2023, 11, 1),
        )
        self.assertEqual(due, 130)


class TestQuarterlyAndYearlyDues(TestCase):
    """
    Quarterly and yearly contributions fall due at the start of their period,
    counted from the financial year start (October 2023 here).
    """

    def setUp(self):
        self.user = User.objects.create_user(email="a@example.com", password="x")
        self.club = Club.objects.create(
            name="Finance Club",
            description="d",
            contact_email="c@example.com",
            created_by=self.user,
            updated_by=self.user,
        )
        self.fy = FinancialYear.objects.create(
            club=self.club,
            start_date=date(2023, 10, 1),
            end_date=date(2024, 9, 30),
            created_by=self.user,
            updated_by=self.user,
        )
        member = ClubMembership.objects.create(
            user=self.user, club=self.club, invited_by=self.user
        )
        self.participant = FinancialYearParticipant.objects.create(
            club_member=member,
            financial_year=self.fy,
            created_by=self.user,
            updated_by=self.user,
        )
        contributions = (
            (50, DuePeriod.MONTHLY),
            (300, DuePeriod.QUARTERLY),
            (1200, DuePeriod.YEARLY),
        )
        for amount, period in contributions:
            FinancialYearContribution.objects.create(
                financial_year=self.fy,
                amount=amount,
                due_period=period.value,
                created_by=self.user,
                updated_by=self.user,
            )

    def _cumulative(self, no_of_months, month_obj):
        return calculate_cumulative_due_up_to_selected_month(
            self.fy.contributions.all(), self.participant, no_of_months, month_obj
        )

    def _month(self, month_obj):
        return calculate_due_for_selected_month(
            self.fy.contributions.all(), self.participant, month_obj
        )

    def test_first_month_includes_all_three_periods(self):
        self.assertEqual(self._month(datetime(2023, 10, 1)), 50 + 300 + 1200)

    def test_month_inside_quarter_is_monthly_only(self):
        self.assertEqual(self._month(datetime(2023, 11, 1)), 50)

    def test_next_quarter_start_includes_quarterly_not_yearly(self):
        self.assertEqual(self._month(datetime(2024, 1, 1)), 50 + 300)

    def test_cumulative_first_month(self):
        self.assertEqual(self._cumulative(1, datetime(2023, 10, 1)), 50 + 300 + 1200)

    def test_cumulative_counts_started_quarters(self):
        # Months 1-3 -> 1 quarter, month 4 starts the second.
        self.assertEqual(self._cumulative(3, datetime(2023, 12, 1)), 150 + 300 + 1200)
        self.assertEqual(self._cumulative(4, datetime(2024, 1, 1)), 200 + 600 + 1200)

    def test_cumulative_full_year(self):
        self.assertEqual(self._cumulative(12, datetime(2024, 9, 1)), 600 + 1200 + 1200)

    def test_yearly_due_repeats_in_second_year(self):
        self.assertEqual(self._cumulative(13, datetime(2024, 10, 1)), 650 + 1500 + 2400)
