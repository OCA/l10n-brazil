# Copyright 2026 KMEE INFORMATICA LTDA
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from unittest import mock

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.l10n_br_nfse_nacional.constants.nfse_nacional import (
    PROVEDOR_NFSE_NACIONAL,
)


@tagged("post_install", "-at_install")
class TestNfseTaker(TransactionCase):
    """With the company option on, a note without a taker is not confirmed or sent."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.doc = cls.env.ref(
            "l10n_br_nfse_nacional.demo_nfse_lc", raise_if_not_found=False
        )
        if cls.doc:
            cls.doc.company_id.write(
                {
                    "processador_edoc": "oca",
                    "provedor_nfse": PROVEDOR_NFSE_NACIONAL,
                    "nfse_nacional_require_taker": True,
                }
            )

    def setUp(self):
        super().setUp()
        self.assertTrue(self.doc, "l10n_br_nfse_nacional demo data is not installed")
        self.partner = self.doc.partner_id

    def _strip_identification(self):
        self.partner.write({"vat": False})
        self.partner.invalidate_recordset()
        self.assertFalse(self.partner.cnpj_cpf_stripped)

    def test_identified_taker_passes(self):
        self.assertTrue(self.partner.cnpj_cpf_stripped)
        self.doc._check_nfse10_taker()
        self.assertEqual(self.doc.nfse10_toma, self.partner)

    def test_confirm_is_blocked_without_cnpj_cpf(self):
        self._strip_identification()
        self.assertFalse(self.doc.nfse10_toma)
        with self.assertRaisesRegex(UserError, "no CNPJ/CPF"):
            self.doc.action_document_confirm()
        self.assertEqual(self.doc.state_edoc, "em_digitacao")

    def test_send_is_blocked_without_cnpj_cpf(self):
        self._strip_identification()
        with self.assertRaisesRegex(UserError, "no CNPJ/CPF"):
            self.doc._eletronic_document_send()

    def test_foreign_taker_with_reason_for_missing_nif_passes(self):
        self._strip_identification()
        self.partner.write(
            {
                "country_id": self.env.ref("base.us").id,
                "nif_motive_absence": "2",
            }
        )
        self.doc._check_nfse10_taker()
        self.assertEqual(self.doc.nfse10_toma, self.partner)

    def test_foreign_taker_without_nif_and_reason_is_blocked(self):
        self._strip_identification()
        self.partner.write(
            {"country_id": self.env.ref("base.us").id, "nif_motive_absence": False}
        )
        # the DPS would still go out with cNaoNIF 1: the check must catch it
        self.assertEqual(self.partner.nfse10_cNaoNIF, "1")
        with self.assertRaisesRegex(UserError, "no CNPJ/CPF"):
            self.doc._check_nfse10_taker()
        with self.assertRaisesRegex(UserError, "no CNPJ/CPF"):
            self.doc.action_document_confirm()
        self.assertEqual(self.doc.state_edoc, "em_digitacao")

    def test_foreign_taker_with_nif_passes(self):
        self.partner.write(
            {
                "country_id": self.env.ref("base.us").id,
                "vat": "123456789",
                "nif_motive_absence": False,
            }
        )
        self.partner.invalidate_recordset()
        self.assertTrue(self.partner.nfse10_NIF)
        self.doc._check_nfse10_taker()

    def test_other_document_types_are_not_checked(self):
        self._strip_identification()
        with mock.patch(
            "odoo.addons.l10n_br_nfse_nacional.models.document.filter_nfse_nacional",
            return_value=False,
        ):
            self.doc._check_nfse10_taker()

    def test_received_document_without_taker_is_not_blocked(self):
        self._strip_identification()
        self.doc.issuer = "partner"
        self.doc._check_nfse10_taker()

    def test_option_off_does_not_block_a_note_without_taker(self):
        self._strip_identification()
        self.doc.company_id.nfse_nacional_require_taker = False
        self.doc._check_nfse10_taker()
        self.doc.action_document_confirm()
        self.assertNotEqual(self.doc.state_edoc, "em_digitacao")

    def test_option_is_off_by_default(self):
        company = self.env["res.company"].create({"name": "Taker option default"})
        self.assertFalse(company.nfse_nacional_require_taker)

    def test_the_option_is_in_the_company_form(self):
        view = self.env.ref("l10n_br_nfse_nacional.nfse_nacional_res_company_form")
        while view.inherit_id:
            view = view.inherit_id
        node = view._get_combined_arch().xpath(
            "//field[@name='nfse_nacional_require_taker']"
        )
        self.assertTrue(node)
