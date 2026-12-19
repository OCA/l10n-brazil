# Copyright 2026 - TODAY, Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from datetime import date, datetime, time, timedelta
from unittest.mock import patch

import pytz

from odoo.exceptions import UserError, ValidationError
from odoo.tests.common import TransactionCase


class TestAssessmentDeadlines(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.period_model = cls.env["l10n_br_assisted_assessment.period"]

    def _create_period(self, per_apur="2026-10"):
        return self.period_model.create(
            {
                "company_id": self.company.id,
                "tribute": "cbs",
                "per_apur": per_apur,
            }
        )

    def test_period_dates(self):
        period = self._create_period("2026-02")
        self.assertEqual(period.date_from, date(2026, 2, 1))
        self.assertEqual(period.date_to, date(2026, 2, 28))
        self.assertEqual(period.name, "CBS 2026-02")

    def test_period_utc_bounds_use_sao_paulo(self):
        """30/09 22:30 BRT (01/10 01:30 UTC) belongs to September."""
        september = self._create_period("2026-09")
        start, end = september._period_utc_bounds()
        self.assertEqual(start, datetime(2026, 9, 1, 3, 0, 0))
        self.assertEqual(end, datetime(2026, 10, 1, 3, 0, 0))
        dusk = datetime(2026, 10, 1, 1, 30, 0)
        self.assertTrue(start <= dusk < end)
        october = self._create_period("2026-10")
        oct_start, oct_end = october._period_utc_bounds()
        self.assertFalse(oct_start <= dusk < oct_end)

    def test_invalid_per_apur(self):
        with self.assertRaises(ValidationError):
            self._create_period("2026-13")

    def test_availability_day_without_dere(self):
        self.company.assessment_dere_subject = False
        self.assertEqual(self._create_period().date_available, date(2026, 11, 15))

    def test_availability_day_with_dere(self):
        self.company.assessment_dere_subject = True
        self.assertEqual(self._create_period().date_available, date(2026, 11, 20))

    def test_deadline_is_last_business_day(self):
        # November 2026 ends on Monday the 30th.
        self.assertEqual(
            self._create_period("2026-10").date_deadline, date(2026, 11, 30)
        )
        # January 2027 ends on Sunday the 31st, so the deadline moves to Friday.
        self.assertEqual(
            self._create_period("2026-12").date_deadline, date(2027, 1, 29)
        )

    def test_deadline_skips_holiday(self):
        calendar = self.env["resource.calendar"].create({"name": "Head office"})
        self.env["resource.calendar.leaves"].create(
            {
                "name": "Municipal holiday",
                "calendar_id": calendar.id,
                "leave_type": "F",
                "date_from": "2026-11-30 00:00:00",
                "date_to": "2026-11-30 23:59:59",
            }
        )
        self.company.assessment_calendar_id = calendar
        self.assertEqual(self._create_period().date_deadline, date(2026, 11, 27))

    def test_expires_period_after_deadline(self):
        period = self._create_period()
        period.state = "received"
        self.period_model._check_deadlines(period.date_deadline + timedelta(days=1))
        self.assertEqual(period.state, "expired")

    def test_confirmed_period_is_never_expired(self):
        period = self._create_period()
        period.state = "confirmed"
        self.period_model._check_deadlines(period.date_deadline + timedelta(days=1))
        self.assertEqual(period.state, "confirmed")

    def test_schedules_a_single_activity_near_deadline(self):
        responsible = self.env["res.users"].create(
            {
                "name": "Assessment Responsible",
                "login": "assessment_responsible",
                "groups_id": [(6, 0, [self.env.ref("base.group_user").id])],
            }
        )
        self.company.assessment_responsible_id = responsible
        period = self._create_period()
        period.state = "received"
        near_deadline = period.date_deadline - timedelta(days=2)
        self.period_model._check_deadlines(near_deadline)
        self.period_model._check_deadlines(near_deadline)
        activities = period.activity_ids.filtered(
            lambda act: act.summary
            == f"Review the assisted assessment of {period.name}"
        )
        self.assertEqual(len(activities), 1)
        self.assertEqual(activities.user_id, responsible)
        self.assertEqual(period.state, "received")

    def test_cron_keeps_the_deadline_open_through_the_sao_paulo_evening(self):
        period = self._create_period()
        period.state = "received"
        timezone = pytz.timezone("America/Sao_Paulo")
        evening = timezone.localize(
            datetime.combine(period.date_deadline, time(21, 30))
        )
        clock = (
            "odoo.addons.l10n_br_assisted_assessment.models"
            ".assisted_assessment.datetime"
        )
        with patch(clock) as frozen:
            frozen.now.return_value = evening
            self.period_model.with_user(
                self.env.ref("base.user_root")
            )._cron_check_deadlines()
        self.assertEqual(period.state, "received")
        next_morning = timezone.localize(
            datetime.combine(period.date_deadline + timedelta(days=1), time(0, 30))
        )
        with patch(clock) as frozen:
            frozen.now.return_value = next_morning
            self.period_model.with_user(
                self.env.ref("base.user_root")
            )._cron_check_deadlines()
        self.assertEqual(period.state, "expired")

    def test_confirmed_increment_notifies_the_responsible(self):
        responsible = self.env["res.users"].create(
            {
                "name": "Increment Responsible",
                "login": "increment_responsible",
                "groups_id": [(6, 0, [self.env.ref("base.group_user").id])],
            }
        )
        self.company.assessment_responsible_id = responsible
        period = self._create_period()
        period._notify_confirmed_increment("debits", 1, 0)
        activities = period.activity_ids.filtered(
            lambda act: act.summary
            == f"Review the increment applied after confirmation of {period.name}"
        )
        self.assertEqual(activities.user_id, responsible)

    def test_tribute_and_period_stay_fixed_after_a_request(self):
        period = self._create_period()
        period.tribute = "ibs"
        period.per_apur = "2026-09"
        self.env["l10n_br_assisted_assessment.request"].create(
            {
                "company_id": self.company.id,
                "tribute": "ibs",
                "service": "debits",
                "period_id": period.id,
            }
        )
        with self.assertRaises(UserError):
            period.tribute = "cbs"
        with self.assertRaises(UserError):
            period.per_apur = "2026-10"
        self.assertEqual(period.tribute, "ibs")
        self.assertEqual(period.per_apur, "2026-09")
