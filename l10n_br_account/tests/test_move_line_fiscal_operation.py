# Copyright 2026 KMEE INFORMATICA LTDA - Luis Felipe Mileo <mileo@kmee.com.br>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo import fields
from odoo.tests.common import tagged

from .common import AccountMoveBRCommon


@tagged("post_install", "-at_install")
class TestMoveLineFiscalOperation(AccountMoveBRCommon):
    """An invoice product line created without fiscal operation (by code, by
    another module, not through the form view) gets the one of the invoice,
    and with it its fiscal document line."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.configure_normal_company_taxes()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.fo_venda = cls.env.ref("l10n_br_fiscal.fo_venda")
        cls.fo_bonificacao = cls.env.ref("l10n_br_fiscal.fo_bonificacao")
        cls.partner = cls.env.ref("l10n_br_base.res_partner_cliente1_sp")
        cls.product = cls.env.ref("product.product_product_6")
        cls.income_account = cls.env["account.account"].search(
            [
                ("account_type", "=", "income"),
                ("company_ids", "in", cls.env.company.id),
            ],
            limit=1,
        )

    def _line_vals(self, **kwargs):
        vals = {
            "product_id": self.product.id,
            "quantity": 1.0,
            "price_unit": 100.0,
            "account_id": self.income_account.id,
            "name": "Line created by code",
        }
        vals.update(kwargs)
        return vals

    def _create_invoice(self, lines=None, **kwargs):
        lines = [{}] if lines is None else lines
        vals = {
            "move_type": "out_invoice",
            "invoice_date": fields.Date.from_string("2019-01-01"),
            "partner_id": self.partner.id,
            "document_type_id": self.env.ref("l10n_br_fiscal.document_55").id,
            "document_serie_id": self.empresa_lc_document_55_serie_1.id,
            "fiscal_operation_id": self.fo_venda.id,
            "invoice_line_ids": [(0, 0, self._line_vals(**line)) for line in lines],
        }
        vals.update(kwargs)
        return self.env["account.move"].create(vals)

    def _assert_fiscal_line(self, line, operation=None):
        operation = operation or self.fo_venda
        self.assertEqual(line.fiscal_operation_id, operation)
        self.assertTrue(line.fiscal_document_line_id)
        self.assertEqual(
            line.fiscal_document_line_id.document_id, line.move_id.fiscal_document_id
        )
        self.assertEqual(
            line.fiscal_operation_line_id,
            operation.line_definition(
                company=line.company_id,
                partner=line.partner_id,
                product=line.product_id,
            ),
        )

    def test_invoice_created_by_code(self):
        invoice = self._create_invoice()
        self._assert_fiscal_line(invoice.invoice_line_ids)
        self.assertTrue(invoice.fiscal_document_id.fiscal_line_ids)
        self.assertTrue(invoice.amount_total)
        # only the product line gets a fiscal document line
        other_lines = invoice.line_ids - invoice.invoice_line_ids
        self.assertTrue(other_lines)
        self.assertFalse(other_lines.fiscal_document_line_id)
        invoice.action_post()
        self.assertEqual(invoice.state, "posted")

    def test_operation_given_on_the_line_is_kept(self):
        invoice = self._create_invoice(
            lines=[{}, {"fiscal_operation_id": self.fo_bonificacao.id}]
        )
        self.assertEqual(
            invoice.invoice_line_ids.mapped("fiscal_operation_id"),
            self.fo_venda | self.fo_bonificacao,
        )
        for line in invoice.invoice_line_ids:
            self._assert_fiscal_line(line, line.fiscal_operation_id)

    def test_line_added_to_existing_invoice(self):
        invoice = self._create_invoice(lines=[])
        invoice.write({"invoice_line_ids": [(0, 0, self._line_vals())]})
        self._assert_fiscal_line(invoice.invoice_line_ids)

    def test_sections_and_notes(self):
        """Sections and notes before and between the products: each product
        line gets its own fiscal document line, the others none."""
        invoice = self._create_invoice(lines=[])
        invoice.write(
            {
                "invoice_line_ids": [
                    (0, 0, {"display_type": "line_section", "name": "Section"}),
                    (0, 0, self._line_vals(name="First product")),
                    (0, 0, {"display_type": "line_note", "name": "Note"}),
                    (0, 0, self._line_vals(name="Second product", price_unit=50.0)),
                ]
            }
        )
        self._assert_sections_and_notes(invoice)

    def test_invoice_with_sections_and_notes_created_by_code(self):
        invoice = self.env["account.move"].create(
            {
                "move_type": "out_invoice",
                "invoice_date": fields.Date.from_string("2019-01-01"),
                "partner_id": self.partner.id,
                "document_type_id": self.env.ref("l10n_br_fiscal.document_55").id,
                "document_serie_id": self.empresa_lc_document_55_serie_1.id,
                "fiscal_operation_id": self.fo_venda.id,
                "invoice_line_ids": [
                    (0, 0, {"display_type": "line_section", "name": "Section"}),
                    (0, 0, self._line_vals(name="First product")),
                    (0, 0, {"display_type": "line_note", "name": "Note"}),
                    (0, 0, self._line_vals(name="Second product", price_unit=50.0)),
                ],
            }
        )
        self._assert_sections_and_notes(invoice)

    def _assert_sections_and_notes(self, invoice):
        lines = invoice.invoice_line_ids
        products = lines.filtered(lambda line: line.display_type == "product")
        self.assertEqual(len(products), 2)
        for line in lines - products:
            self.assertFalse(line.fiscal_operation_id)
            self.assertFalse(line.fiscal_document_line_id)
        for line in products:
            self._assert_fiscal_line(line)
            # the fiscal document line of this product, not of another line
            self.assertEqual(line.fiscal_document_line_id.price_unit, line.price_unit)
        self.assertEqual(
            invoice.fiscal_document_id.fiscal_line_ids,
            products.fiscal_document_line_id,
        )

    def test_copy_of_invoice(self):
        invoice = self._create_invoice()
        new_invoice = invoice.copy()
        self.assertEqual(new_invoice.fiscal_operation_id, self.fo_venda)
        self._assert_fiscal_line(new_invoice.invoice_line_ids)
        self.assertNotEqual(
            new_invoice.invoice_line_ids.fiscal_document_line_id,
            invoice.invoice_line_ids.fiscal_document_line_id,
        )

    def test_refund_of_invoice_created_by_code(self):
        invoice = self._create_invoice()
        invoice.action_post()
        reversal = (
            self.env["account.move.reversal"]
            .with_context(active_model="account.move", active_ids=invoice.ids)
            .create(
                {
                    "date": fields.Date.from_string("2019-02-01"),
                    "reason": "test",
                    "journal_id": invoice.journal_id.id,
                }
            )
        )
        refund = self.env["account.move"].browse(reversal.reverse_moves()["res_id"])
        return_operation = self.fo_venda.return_fiscal_operation_id
        self.assertTrue(return_operation)
        self.assertEqual(refund.fiscal_operation_id, return_operation)
        self._assert_fiscal_line(refund.invoice_line_ids, return_operation)

    def test_invoice_without_operation(self):
        """Nothing changes for an invoice without fiscal operation."""
        invoice = self._create_invoice(fiscal_operation_id=False)
        self.assertFalse(invoice.invoice_line_ids.fiscal_operation_id)
        self.assertFalse(invoice.invoice_line_ids.fiscal_document_line_id)
