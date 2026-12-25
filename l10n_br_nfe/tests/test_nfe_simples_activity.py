# Copyright 2026 Engenere.
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo.tests import TransactionCase, tagged

from odoo.addons.l10n_br_fiscal.constants.fiscal import (
    DOCUMENT_ISSUER_PARTNER,
    TAX_FRAMEWORK_NORMAL,
)

from .tools import load_nfe_fixture_files


@tagged("post_install", "-at_install")
class TestNFeSimplesActivity(TransactionCase):
    """Activity code of the Simples Nacional (cAtivSN) in the items of the
    NF-e: it comes from the fiscal operation, for a Simples Nacional issuer"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        load_nfe_fixture_files(cls.env)
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        # demo NF-e issued by a Simples Nacional company
        cls.document = cls.env.ref("l10n_br_nfe.demo_nfe_national_sale_for_same_state")
        cls.line = cls.document.fiscal_line_ids[0]
        cls.operation = cls.line.fiscal_operation_id

    def _exported_activity(self):
        det = self.line._build_binding(
            spec_schema="nfe", spec_version="40", class_name="nfe.40.det"
        )
        return det.prod.cAtivSN

    def test_simples_issuer_informs_the_activity_of_the_operation(self):
        self.operation.simples_ibs_cbs_activity = "01"
        self.assertEqual(self._exported_activity(), "01")

        self.operation.simples_ibs_cbs_activity = "90"
        self.assertEqual(self._exported_activity(), "90")

    def test_operation_without_activity(self):
        self.assertTrue(self.operation)
        self.assertFalse(self.operation.simples_ibs_cbs_activity)
        self.assertIsNone(self._exported_activity())

    def test_regular_regime_issuer_does_not_inform(self):
        self.operation.simples_ibs_cbs_activity = "01"
        self.document.company_id.tax_framework = TAX_FRAMEWORK_NORMAL
        self.assertIsNone(self._exported_activity())

    def test_document_issued_by_the_partner_does_not_inform(self):
        self.operation.simples_ibs_cbs_activity = "01"
        self.document.issuer = DOCUMENT_ISSUER_PARTNER
        self.assertIsNone(self._exported_activity())
