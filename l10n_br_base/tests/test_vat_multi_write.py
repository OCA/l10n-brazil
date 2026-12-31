# Copyright 2026 Yuri Argolo
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).

from odoo.tests import TransactionCase, tagged

CPF_BR = "12345678909"
CPF_BR_FORMATTED = "123.456.789-09"
FOREIGN_VAT = "12-3456789"


@tagged("post_install", "-at_install")
class PartnerVatMultiWriteTest(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.br = cls.env.ref("base.br")
        cls.us = cls.env.ref("base.us")
        cls.env.company.country_id = cls.br
        cls.partner_model = cls.env["res.partner"]

    def _person(self, **vals):
        return self.partner_model.create(
            dict({"name": "Person", "country_id": self.br.id}, **vals)
        )

    def _company(self, **vals):
        return self.partner_model.create(
            dict(
                {"name": "Company", "is_company": True, "country_id": self.br.id},
                **vals,
            )
        )

    def test_write_single_foreign_partner_keeps_vat_format(self):
        partner = self._company(country_id=self.us.id)
        partner.write({"vat": FOREIGN_VAT})
        self.assertEqual(partner.vat, FOREIGN_VAT)

    def test_write_multi_foreign_partners_keeps_vat_format(self):
        """Writing the VAT on several foreign partners must not strip its
        punctuation just because the current company is Brazilian."""
        partners = self._company(name="US Co 1", country_id=self.us.id) | self._company(
            name="US Co 2", country_id=self.us.id
        )
        partners.write({"vat": FOREIGN_VAT})
        self.assertEqual(partners.mapped("vat"), [FOREIGN_VAT, FOREIGN_VAT])

    def test_write_multi_mixed_countries_vat_format(self):
        """With Brazilian and foreign partners in the same write, only the
        Brazilian ones get the VAT unformatted."""
        br_partner = self._person(name="BR Person")
        us_partner = self._person(name="US Person", country_id=self.us.id)
        (br_partner | us_partner).write({"vat": CPF_BR_FORMATTED})
        self.assertEqual(br_partner.vat, CPF_BR)
        self.assertEqual(us_partner.vat, CPF_BR_FORMATTED)
