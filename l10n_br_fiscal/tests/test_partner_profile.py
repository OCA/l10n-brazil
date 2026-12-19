# @ 2018 Akretion - www.akretion.com.br -
#   Magno Costa <magno.costa@akretion.com.br>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo.exceptions import ValidationError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase


@tagged("post_install", "-at_install")
class TestPartnerFiscalProfile(TransactionCase):
    def test_create_other_default_type(self):
        default_type = self.env["l10n_br_fiscal.partner.profile"].search(
            [("default", "=", True)]
        )
        assert default_type, "The data of Partner Fiscal Type not loaded."
        with self.assertRaises(ValidationError):
            self.env["l10n_br_fiscal.partner.profile"].create(
                {"code": "TESTE", "default": True, "is_company": True}
            )

    def test_view_partners_of_the_profile(self):
        profile = self.env["l10n_br_fiscal.partner.profile"].create(
            {"code": "TESTE", "default": False, "is_company": True}
        )
        partner = self.env["res.partner"].create(
            {"name": "Partner of the profile", "fiscal_profile_id": profile.id}
        )

        action = profile.action_view_partners()

        self.assertEqual(action["res_model"], "res.partner")
        self.assertEqual(self.env["res.partner"].search(action["domain"]), partner)

    def test_action_view_partners(self):
        """The smart button opens the partners of the profile."""
        profile = self.env["l10n_br_fiscal.partner.profile"].search([], limit=1)
        action = profile.action_view_partners()
        self.assertEqual(action["res_model"], "res.partner")
        self.assertEqual(action["domain"], [("fiscal_profile_id", "=", profile.id)])

    def test_show_fiscal_tab(self):
        """The Fiscal tab shows for Brazilian partners and, in a Brazilian
        company, for foreign partners too (fiscal profile of exports)."""
        br, us = self.env.ref("base.br"), self.env.ref("base.us")
        company_br = self.env["res.company"].create(
            {"name": "Company BR", "country_id": br.id}
        )
        company_us = self.env["res.company"].create(
            {"name": "Company US", "country_id": us.id}
        )
        partner_br = self.env["res.partner"].create(
            {"name": "Partner BR", "country_id": br.id}
        )
        partner_us = self.env["res.partner"].create(
            {"name": "Partner US", "country_id": us.id}
        )
        self.assertTrue(partner_br.with_company(company_us).show_l10n_br_fiscal)
        self.assertTrue(partner_us.with_company(company_br).show_l10n_br_fiscal)
        self.assertFalse(partner_us.with_company(company_us).show_l10n_br_fiscal)
