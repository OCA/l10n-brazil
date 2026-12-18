# Copyright 2026 Edison Krause dos Santos <edison@falker.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged
from odoo.tests.common import new_test_user


@tagged("post_install", "-at_install")
class PartnerMergeTest(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["ir.config_parameter"].sudo().set_param(
            "l10n_br_base.allow_cnpj_multi_ie", False
        )
        cls.user = new_test_user(
            cls.env,
            login="partner_merge_test",
            groups="base.group_user,base.group_partner_manager",
        )
        cls.partner_model = cls.env["res.partner"].with_context(tracking_disable=True)
        cls.wizard_model = cls.env["base.partner.merge.automatic.wizard"].with_user(
            cls.user
        )
        # Fictitious documents with valid check digits.
        cls.cpf = "123.456.789-09"
        cls.other_cpf = "111.444.777-35"
        cls.cnpj = "11.222.333/0001-81"
        # Keep this distinct from the l10n_br_nfse_nacional demo partner.
        cls.other_cnpj = "45.678.901/0001-75"
        cls.ie = "123456785016"
        cls.base_vals = {
            "country_id": cls.env.ref("base.br").id,
            "state_id": cls.env.ref("base.state_br_sp").id,
            "email": "merge@example.com",
        }

    def _partner(self, name, vat=False, is_company=False, duplicate=False, **vals):
        return self.partner_model.with_context(allow_vat_duplicate=duplicate).create(
            dict(self.base_vals, name=name, vat=vat, is_company=is_company, **vals)
        )

    def _merge(self, source, destination):
        wizard = self.wizard_model.create(
            {
                "partner_ids": [(6, 0, (source | destination).ids)],
                "dst_partner_id": destination.id,
            }
        )
        self.assertFalse(wizard.env.is_admin())
        wizard.action_merge()
        self.assertFalse(source.exists())
        self.assertTrue(destination.exists())

    def test_merge_same_cpf(self):
        destination = self._partner("Destination", self.cpf)
        source = self._partner("Source", self.cpf, duplicate=True)
        self._merge(source, destination)
        self.assertEqual(destination.vat, self.cpf)

    def test_merge_same_cpf_different_mask(self):
        destination = self._partner("Destination", self.cpf)
        source = self._partner("Source", "12345678909", duplicate=True)
        self._merge(source, destination)
        self.assertEqual(destination.vat, self.cpf)

    def test_merge_same_cnpj(self):
        destination = self._partner("Destination", self.cnpj, is_company=True)
        source = self._partner("Source", self.cnpj, is_company=True, duplicate=True)
        self._merge(source, destination)
        self.assertEqual(destination.vat, self.cnpj)

    def test_merge_same_cnpj_different_mask(self):
        destination = self._partner("Destination", self.cnpj, is_company=True)
        source = self._partner(
            "Source", "11222333000181", is_company=True, duplicate=True
        )
        self._merge(source, destination)
        self.assertEqual(destination.vat, self.cnpj)

    def test_merge_same_cnpj_same_ie(self):
        self.env["ir.config_parameter"].sudo().set_param(
            "l10n_br_base.allow_cnpj_multi_ie", True
        )
        destination = self._partner(
            "Destination", self.cnpj, is_company=True, l10n_br_ie_code=self.ie
        )
        source = self._partner(
            "Source",
            self.cnpj,
            is_company=True,
            duplicate=True,
            l10n_br_ie_code=self.ie,
        )
        self._merge(source, destination)
        self.assertEqual(destination.vat, self.cnpj)
        self.assertEqual(destination.l10n_br_ie_code, self.ie)

    def test_merge_inherits_cpf(self):
        destination = self._partner("Destination")
        source = self._partner("Source", self.cpf)
        self._merge(source, destination)
        self.assertEqual(destination.vat, self.cpf)

    def test_merge_inherits_cnpj(self):
        destination = self._partner("Destination", is_company=True)
        source = self._partner("Source", self.cnpj, is_company=True)
        self._merge(source, destination)
        self.assertEqual(destination.vat, self.cnpj)

    def _partial_merge(self, vat, is_company):
        destination = self._partner("Destination", vat, is_company=is_company)
        source = self._partner("Source", vat, is_company=is_company, duplicate=True)
        third = self._partner("Third", vat, is_company=is_company, duplicate=True)
        self._merge(source, destination)
        self.assertEqual(destination.vat, vat)
        self.assertEqual(third.vat, vat)
        self.assertTrue(third.exists())
        # Only the destination write during consolidation bypasses duplicates.
        with self.assertRaises(ValidationError), self.cr.savepoint():
            destination.write({"vat": vat})

    def test_partial_merge_same_cpf(self):
        self._partial_merge(self.cpf, False)

    def test_partial_merge_same_cnpj(self):
        self._partial_merge(self.cnpj, True)

    def test_create_duplicate_cpf_still_blocked(self):
        self._partner("Existing", self.cpf)
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self._partner("Duplicate", "12345678909")

    def test_create_duplicate_cnpj_still_blocked(self):
        self._partner("Existing", self.cnpj, is_company=True)
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self._partner("Duplicate", "11222333000181", is_company=True)

    def test_write_duplicate_cpf_still_blocked(self):
        self._partner("Existing", self.cpf)
        other = self._partner("Other", self.other_cpf)
        with self.assertRaises(ValidationError), self.cr.savepoint():
            other.write({"vat": self.cpf})
        self.assertEqual(other.vat, self.other_cpf)

    def test_write_duplicate_cnpj_still_blocked(self):
        self._partner("Existing", self.cnpj, is_company=True)
        other = self._partner("Other", self.other_cnpj, is_company=True)
        with self.assertRaises(ValidationError), self.cr.savepoint():
            other.write({"vat": self.cnpj})
        self.assertEqual(other.vat, self.other_cnpj)

    def test_merge_still_validates_cpf(self):
        destination = self._partner("Destination")
        source = self.partner_model.with_context(
            disable_cpf_cnpj_validation=True
        ).create(dict(self.base_vals, name="Legacy source", vat="12345678908"))
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self._merge(source, destination)
        self.assertTrue(source.exists())
        self.assertFalse(destination.vat)

    def test_merge_still_validates_ie(self):
        destination = self._partner("Destination", is_company=True)
        source = self.partner_model.with_context(disable_ie_validation=True).create(
            dict(
                self.base_vals,
                name="Legacy source",
                vat=self.cnpj,
                is_company=True,
                l10n_br_ie_code="123456785017",
            )
        )
        with self.assertRaises(ValidationError), self.cr.savepoint():
            self._merge(source, destination)
        self.assertTrue(source.exists())
        self.assertFalse(destination.vat)

    def test_merge_different_emails_still_blocked(self):
        destination = self._partner("Destination")
        source = self._partner("Source", email="other@example.com")
        with self.assertRaises(UserError), self.cr.savepoint():
            self._merge(source, destination)

    def test_merge_parent_and_child_still_blocked(self):
        destination = self._partner("Destination")
        source = self._partner("Source", parent_id=destination.id)
        with self.assertRaises(UserError), self.cr.savepoint():
            self._merge(source, destination)
