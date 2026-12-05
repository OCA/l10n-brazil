# Copyright 2026 Yuri Argolo
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).

from odoo.tests import TransactionCase

CPF_1 = "06310999729"
CPF_2 = "13177890919"
CPF_3 = "52998224725"
CPF_4 = "11144477735"


class PartnerCopyTest(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.br = cls.env.ref("base.br")
        cls.partner_model = cls.env["res.partner"]

    def _person(self, **vals):
        return self.partner_model.create(
            dict({"name": "Person", "country_id": self.br.id}, **vals)
        )

    def test_copy_with_explicit_vat(self):
        copied = self._person(vat=CPF_1).copy({"vat": CPF_2})
        self.assertEqual(copied.vat, CPF_2)

    def test_copy_multi_br_partners(self):
        """Copying several Brazilian partners at once (Duplicate action of the
        list) works and does not duplicate the CPF/CNPJ."""
        partners = self._person(name="Person 1", vat=CPF_3) | self._person(
            name="Person 2", vat=CPF_4
        )
        copies = partners.copy()
        self.assertEqual(len(copies), 2)
        self.assertFalse(any(copies.mapped("vat")))
