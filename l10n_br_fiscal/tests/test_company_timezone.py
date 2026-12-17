# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from datetime import datetime, timedelta, timezone

from odoo.tests import TransactionCase

from odoo.addons.l10n_br_fiscal import tools


class TestCompanyTimezone(TransactionCase):
    """The emission date and the access key of a document must be read in the
    same time zone: the one of the issuing company, never the one of the user
    who happens to click the button."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.ref("l10n_br_base.empresa_lucro_presumido")

    def test_default_is_sao_paulo(self):
        self.company.partner_id.tz = False
        zone = tools.company_timezone(self.company)
        self.assertEqual(zone.zone, "America/Sao_Paulo")

    def test_company_partner_tz_wins(self):
        self.company.partner_id.tz = "America/Manaus"
        self.assertEqual(tools.company_timezone(self.company).zone, "America/Manaus")

    def test_partner_is_accepted_as_company(self):
        """Some callers pass the res.partner of the company instead of it."""
        self.company.partner_id.tz = "America/Manaus"
        self.assertEqual(
            tools.company_timezone(self.company.partner_id).zone, "America/Manaus"
        )

    def test_no_company_falls_back(self):
        self.assertEqual(
            tools.company_timezone(self.env["res.company"]).zone, "America/Sao_Paulo"
        )
        self.assertEqual(tools.company_timezone(False).zone, "America/Sao_Paulo")

    def test_user_timezone_is_ignored(self):
        self.company.partner_id.tz = False
        for user_tz in (False, "UTC", "America/Belem", "Asia/Tokyo"):
            self.env.user.tz = user_tz
            zone = tools.company_timezone(self.company.with_context(tz=user_tz))
            self.assertEqual(zone.zone, "America/Sao_Paulo", user_tz)

    def test_naive_datetime_is_utc(self):
        """2027-01-01 02:30 UTC is 23:30 of the 31st in Brazil."""
        self.company.partner_id.tz = "America/Sao_Paulo"
        local = tools.company_datetime(self.company, datetime(2027, 1, 1, 2, 30))
        self.assertEqual(local.isoformat("T"), "2026-12-31T23:30:00-03:00")

    def test_aware_datetime_is_converted(self):
        self.company.partner_id.tz = "America/Sao_Paulo"
        value = datetime(2027, 1, 1, 11, 30, tzinfo=timezone(timedelta(hours=9)))
        local = tools.company_datetime(self.company, value)
        self.assertEqual(local.isoformat("T"), "2026-12-31T23:30:00-03:00")

    def test_company_in_another_zone(self):
        self.company.partner_id.tz = "America/Manaus"
        local = tools.company_datetime(self.company, datetime(2027, 1, 1, 3, 30))
        self.assertEqual(local.isoformat("T"), "2026-12-31T23:30:00-04:00")

    def test_now_is_aware(self):
        local = tools.company_datetime(self.company)
        self.assertIsNotNone(local.tzinfo)
