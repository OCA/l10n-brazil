# Copyright 2026 Falker
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).


class FiscalInvoiceTestMixin:
    def _order(self):
        company = self.env.ref("l10n_br_base.empresa_lucro_presumido")
        self.env.user.company_ids |= company
        self.env.user.company_id = company
        order = self.env.ref("l10n_br_sale.lc_so_only_products")
        source = order.order_line.filtered(lambda line: not line.display_type).sorted(
            "id"
        )[:1]
        self.env.flush_all()
        return order, source

    def _invoice_from_source(self, order, source, **overrides):
        values = source._prepare_invoice_line()
        values.update(overrides)
        header = order.with_context(
            l10n_br_fiscal_active=True,
            document_type_id=source.fiscal_operation_line_id.get_document_type(
                source.company_id
            ).id,
        )._prepare_invoice()
        header["invoice_line_ids"] = [(0, 0, values)]
        invoice = (
            self.env["account.move"]
            .with_context(l10n_br_fiscal_active=True)
            .create(header)
        )
        target = invoice.invoice_line_ids.filtered(
            lambda line: source in line.sale_line_ids
        )
        self.assertEqual(len(target), 1)
        self.assertTrue(target.fiscal_document_line_id)
        self.env.flush_all()
        self.assertAlmostEqual(sum(invoice.line_ids.mapped("balance")), 0, 2)
        return invoice, target
