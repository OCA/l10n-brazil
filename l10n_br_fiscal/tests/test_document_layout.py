# Copyright 2026 Abraão Gomes
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestDocumentLayout(TransactionCase):
    """The document layout wizard renders the report header and footer in its
    preview with the wizard itself standing for the company."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env["res.company"].create(
            {
                "name": "Empresa Layout",
                "legal_name": "Empresa Layout Ltda",
                "country_id": cls.env.ref("base.br").id,
                "report_company_fiscal_data": True,
                "report_tax_framework": True,
            }
        )

    def _preview(self, layout_xmlid):
        wizard = (
            self.env["base.document.layout"]
            .with_company(self.company)
            .create(
                {
                    "company_id": self.company.id,
                    "report_layout_id": self.env.ref(layout_xmlid).id,
                }
            )
        )
        return wizard.preview

    def test_preview_brazilian_company(self):
        """The preview renders for a Brazilian company in every layout."""
        for layout in self.env["report.layout"].search([]):
            xmlid = layout.get_external_id()[layout.id]
            with self.subTest(layout=xmlid):
                self.assertIn("Empresa Layout", self._preview(xmlid))
