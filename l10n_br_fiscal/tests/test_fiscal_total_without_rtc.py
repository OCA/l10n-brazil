# Copyright 2026 Engenere.
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestFiscalTotalWithoutRTC(TransactionCase):
    """Total of the document without the IBS and the CBS, whichever way the
    company charges them: included in the price or on top of it"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))

        cls.company = cls.env.ref("l10n_br_base.empresa_lucro_presumido")
        cls.partner = cls.env.ref("l10n_br_base.res_partner_cliente1_sp")
        cls.product = cls.env.ref("product.product_product_6")
        cls.fiscal_operation = cls.env.ref("l10n_br_fiscal.fo_venda")
        cls.tax_classification = cls.company.tax_classification_id
        cls.ibs_tax = cls.tax_classification.tax_ibs_id
        cls.cbs_tax = cls.tax_classification.tax_cbs_id

    def _charge_on_top_of_price(self, taxes):
        taxes.mapped("tax_group_id").write({"tax_include": False})

    def _create_document(self):
        document = self.env["l10n_br_fiscal.document"].create(
            {
                "company_id": self.company.id,
                "partner_id": self.partner.id,
                "fiscal_operation_type": "out",
                "fiscal_operation_id": self.fiscal_operation.id,
                "document_type_id": self.env.ref("l10n_br_fiscal.document_55").id,
            }
        )
        line = self.env["l10n_br_fiscal.document.line"].create(
            {
                "document_id": document.id,
                "product_id": self.product.id,
                "fiscal_operation_id": self.fiscal_operation.id,
                "quantity": 1.0,
                "price_unit": 100.0,
            }
        )
        self.assertEqual(line.tax_classification_id, self.tax_classification)
        self.assertGreater(line.ibs_value, 0.0)
        self.assertGreater(line.cbs_value, 0.0)
        return document, line

    def test_taxes_included_in_price(self):
        document, _line = self._create_document()

        self.assertAlmostEqual(
            document.fiscal_total_without_rtc, document.fiscal_amount_total
        )

    def test_ibs_and_cbs_on_top_of_price(self):
        included, _line = self._create_document()
        self._charge_on_top_of_price(self.ibs_tax | self.cbs_tax)
        document, line = self._create_document()

        self.assertAlmostEqual(
            document.fiscal_amount_total,
            included.fiscal_amount_total + line.ibs_value + line.cbs_value,
        )
        self.assertAlmostEqual(
            document.fiscal_total_without_rtc, included.fiscal_amount_total
        )

    def test_only_cbs_on_top_of_price(self):
        included, _line = self._create_document()
        self._charge_on_top_of_price(self.cbs_tax)
        document, line = self._create_document()

        self.assertAlmostEqual(
            document.fiscal_amount_total,
            included.fiscal_amount_total + line.cbs_value,
        )
        self.assertAlmostEqual(
            document.fiscal_total_without_rtc, included.fiscal_amount_total
        )

    def test_follows_the_lines(self):
        """The total is not stored: it follows a change in the lines"""
        self._charge_on_top_of_price(self.ibs_tax | self.cbs_tax)
        document, line = self._create_document()
        before = document.fiscal_total_without_rtc

        line.quantity = 2.0

        self.assertGreater(document.fiscal_total_without_rtc, before)
        self.assertAlmostEqual(
            document.fiscal_total_without_rtc,
            document.fiscal_amount_total - line.ibs_value - line.cbs_value,
        )

    def test_follows_the_amount_stored_in_the_line(self):
        document, line = self._create_document()
        total = document.fiscal_total_without_rtc

        line.amount_rtc_not_included = 5.0

        self.assertAlmostEqual(document.fiscal_total_without_rtc, total - 5.0)

    def test_taxes_charged_on_top_of_price_later(self):
        """The line keeps how its taxes entered the total: a document computed
        with the IBS and the CBS in the price does not change when the tax
        groups start charging them on top of it"""
        document, _line = self._create_document()
        total = document.fiscal_amount_total

        self._charge_on_top_of_price(self.ibs_tax | self.cbs_tax)
        document.invalidate_recordset()

        self.assertAlmostEqual(document.fiscal_amount_total, total)
        self.assertAlmostEqual(document.fiscal_total_without_rtc, total)

    def test_taxes_included_in_price_later(self):
        """A document computed with the IBS and the CBS on top of the price
        does not change when the tax groups put them back into it"""
        tax_groups = (self.ibs_tax | self.cbs_tax).mapped("tax_group_id")
        tax_groups.write({"tax_include": False})
        document, line = self._create_document()
        total = document.fiscal_amount_total

        tax_groups.write({"tax_include": True})
        document.invalidate_recordset()

        self.assertAlmostEqual(document.fiscal_amount_total, total)
        self.assertAlmostEqual(
            document.fiscal_total_without_rtc,
            total - line.ibs_value - line.cbs_value,
        )
