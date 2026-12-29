# Copyright 2026 KMEE INFORMATICA LTDA
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from unittest import mock

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.l10n_br_nfse_nacional.constants.nfse_nacional import (
    PROVEDOR_NFSE_NACIONAL,
)


@tagged("post_install", "-at_install")
class TestNfseNoCorrectionLetter(TransactionCase):
    """The ADN has no CC-e event: the action must say so instead of pretending."""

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
                }
            )

    def setUp(self):
        super().setUp()
        self.assertTrue(self.doc, "l10n_br_nfse_nacional demo data is not installed")
        self.doc.state_edoc = "autorizada"

    def test_the_button_is_hidden(self):
        view = self.env.ref("l10n_br_nfse.nfse_document_form_inherit")
        node = view._get_combined_arch().xpath(
            "//button[@name='action_document_correction']"
        )
        self.assertTrue(node)
        self.assertIn("nfse_provedor == 'nacional'", node[0].get("invisible"))

    def test_the_terms_of_other_modules_are_kept(self):
        """A lower priority view replacing the attribute must not be clobbered."""
        self.env["ir.ui.view"].create(
            {
                "name": "test.other.module.correction",
                "model": "l10n_br_fiscal.document",
                "inherit_id": self.env.ref("l10n_br_fiscal.document_form").id,
                "priority": 5,
                "arch": """
                    <data>
                        <button name="action_document_correction"
                                position="attributes">
                            <attribute name="invisible"
                            >document_type == '65'</attribute>
                        </button>
                    </data>""",
            }
        )
        view = self.env.ref("l10n_br_nfse.nfse_document_form_inherit")
        node = view._get_combined_arch().xpath(
            "//button[@name='action_document_correction']"
        )
        invisible = node[0].get("invisible")
        self.assertIn("document_type == '65'", invisible)
        self.assertIn("nfse_provedor == 'nacional'", invisible)
        self.assertIn("processador_edoc == 'oca'", invisible)

    def test_other_document_types_keep_the_correction(self):
        with mock.patch(
            "odoo.addons.l10n_br_nfse_nacional.models.document.filter_nfse_nacional",
            return_value=False,
        ):
            # falls through to the base implementation, which opens the wizard
            action = self.doc.action_document_correction()
        self.assertEqual(action["type"], "ir.actions.act_window")

    def test_the_action_raises(self):
        with self.assertRaisesRegex(UserError, "no correction letter"):
            self.doc.action_document_correction()

    def test_the_wizard_target_raises_and_records_nothing(self):
        with self.assertRaisesRegex(UserError, "no correction letter"):
            self.doc._document_correction("Texto da correcao com mais de quinze")
        self.assertFalse(self.doc.correction_reason)
