# Copyright 2026 Yuri Argolo
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).

from odoo.tests import Form, TransactionCase, tagged

IE_SP = "932.446.119.086"
IE_BA = "41902653"


@tagged("post_install", "-at_install")
class CompanyStateOnchangeTest(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.br = cls.env.ref("base.br")
        cls.state_sp = cls.env.ref("base.state_br_sp")
        cls.state_rj = cls.env.ref("base.state_br_rj")
        cls.state_ba = cls.env.ref("base.state_br_ba")
        cls.env.company.country_id = cls.br

    def _br_company(self, **vals):
        return self.env["res.company"].create(
            dict({"name": "Test BR Company", "country_id": self.br.id}, **vals)
        )

    def test_company_onchange_state_clears_ie(self):
        company = self.env["res.company"].new(
            {
                "name": "Draft Company",
                "country_id": self.br.id,
                "state_id": self.state_rj.id,
                "l10n_br_ie_code": IE_SP,
            }
        )
        company._onchange_state_id()
        self.assertFalse(company.l10n_br_ie_code)

    def test_onchange_state_writes_partner_only_on_save(self):
        """Changing the state in the form clears the IE, but the partner of
        the company is only written when the form is saved (the user may
        still discard the change)."""
        company = self._br_company(state_id=self.state_sp.id, l10n_br_ie_code=IE_SP)
        partner = company.partner_id
        company_form = Form(company)
        company_form.state_id = self.state_rj
        self.assertFalse(company_form.l10n_br_ie_code)
        self.assertEqual(partner.state_id, self.state_sp)
        self.assertEqual(partner.l10n_br_ie_code, IE_SP)
        company_form.save()
        self.assertEqual(partner.state_id, self.state_rj)
        self.assertFalse(partner.l10n_br_ie_code)

    def test_write_state_and_ie_together(self):
        """Writing a new state and its valid IE in a single write() must
        succeed without tripping _check_ie against the previous state/IE."""
        company = self._br_company(state_id=self.state_sp.id, l10n_br_ie_code=IE_SP)
        company.write({"state_id": self.state_ba.id, "l10n_br_ie_code": IE_BA})
        self.assertEqual(company.partner_id.state_id, self.state_ba)
        self.assertEqual(company.partner_id.l10n_br_ie_code, IE_BA)
