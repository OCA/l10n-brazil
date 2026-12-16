# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo.tests import TransactionCase, tagged

from odoo.addons.l10n_br_fiscal.constants.fiscal import PROCESSADOR_NENHUM
from odoo.addons.l10n_br_fiscal.tests.tools import load_fiscal_fixture_files


@tagged("post_install", "-at_install")
class TestDocumentCorrectionMessage(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        load_fiscal_fixture_files(cls.env)

    def test_chatter_does_not_claim_the_letter_was_registered(self):
        """The tax authority may still refuse a letter that was requested."""
        if self.env.get("l10n_br_fiscal.event") is None:
            self.skipTest("l10n_br_fiscal_edi is not installed")
        company = self.env.ref("l10n_br_base.empresa_lucro_presumido")
        company.processador_edoc = PROCESSADOR_NENHUM
        document = self.env["l10n_br_fiscal.document"].create(
            {
                "company_id": company.id,
                "document_type_id": self.env.ref("l10n_br_fiscal.document_55").id,
            }
        )
        document._document_correction("Where it reads X, read Y")
        self.assertIn("Correction letter requested", document.message_ids[0].body)
