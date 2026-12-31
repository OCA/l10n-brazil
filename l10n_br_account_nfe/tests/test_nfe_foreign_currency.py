# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from unittest.mock import patch

from lxml import etree

from odoo import Command
from odoo.tests import Form, tagged

from odoo.addons.l10n_br_account.tests.common import AccountMoveBRCommon
from odoo.addons.l10n_br_fiscal.constants.fiscal import PROCESSADOR_OCA

from .tools import load_account_nfe_fixture_files

RATE = 5.8573


@tagged("post_install", "-at_install")
class TestNFeForeignCurrency(AccountMoveBRCommon):
    """The NF-e is always issued in BRL, whatever the currency of the invoice."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if not cls.env.ref(
            "l10n_br_base.empresa_lucro_presumido", raise_if_not_found=False
        ):
            load_account_nfe_fixture_files(cls.env)
        cls.env.user.groups_id |= cls.env.ref("l10n_br_nfe.group_manager")
        cls.env.user.groups_id |= cls.env.ref("l10n_br_fiscal.group_manager")
        cls.configure_normal_company_taxes()
        cls.company = cls.company_data["company"]
        cls.company_currency = cls.company.currency_id
        cls.foreign_currency = cls.env["res.currency"].create(
            {
                "name": "FCY",
                "symbol": "F",
                "rounding": 0.01,
                "rate_ids": [
                    Command.create(
                        {
                            "name": "2019-01-01",
                            "company_id": cls.company.id,
                            "inverse_company_rate": RATE,
                        }
                    )
                ],
            }
        )
        cls.payment_mode = cls.env["account.payment.mode"].create(
            {
                "name": "Boleto",
                "company_id": cls.company.id,
                "payment_method_id": cls.env.ref(
                    "account.account_payment_method_manual_in"
                ).id,
                "fiscal_payment_mode": "15",
                "bank_account_link": "variable",
            }
        )
        cls.payment_term = cls.env["account.payment.term"].create(
            {
                "name": "30/60/90 Days",
                "line_ids": [
                    Command.create(
                        {
                            "value": "percent",
                            "value_amount": percent,
                            "delay_type": "days_after",
                            "nb_days": days,
                        }
                    )
                    for percent, days in ((33.33, 30), (33.33, 60), (33.34, 90))
                ],
            }
        )

    @classmethod
    def _create_invoice(cls, currency, lines=((3, 123.45), (7, 10.01)), **line_values):
        move_form = Form(
            cls.env["account.move"].with_context(
                default_move_type="out_invoice",
                account_predictive_bills_disable_prediction=True,
            )
        )
        move_form.partner_id = cls.env.ref("l10n_br_base.res_partner_cliente1_sp")
        move_form.currency_id = currency
        move_form.document_type_id = cls.env.ref("l10n_br_fiscal.document_55")
        move_form.document_serie_id = cls.empresa_lc_document_55_serie_1
        if "l10n_latam.document.type" in cls.env:
            latam_doc_type = cls.env["l10n_latam.document.type"].search(
                [("code", "=", "55"), ("country_id", "=", cls.env.ref("base.br").id)],
                limit=1,
            )
            if latam_doc_type and move_form.l10n_latam_use_documents:
                move_form.l10n_latam_document_type_id = latam_doc_type
        move_form.fiscal_operation_id = cls.env.ref("l10n_br_fiscal.fo_venda")
        move_form.invoice_date = "2019-01-01"
        move_form.payment_mode_id = cls.payment_mode
        move_form.invoice_payment_term_id = cls.payment_term
        for quantity, price_unit in lines:
            with move_form.invoice_line_ids.new() as line_form:
                line_form.product_id = cls.product_a
                line_form.fiscal_operation_line_id = cls.env.ref(
                    "l10n_br_fiscal.fo_venda_venda"
                )
                line_form.quantity = quantity
                line_form.price_unit = price_unit
        invoice = move_form.save()
        if line_values:
            invoice.invoice_line_ids.fiscal_document_line_id[:1].write(line_values)
        return invoice

    def _nfe(self, invoice):
        # set only here: posting the invoice would sign the NF-e otherwise
        self.company.processador_edoc = PROCESSADOR_OCA
        xml = invoice.fiscal_document_id.serialize()[0].to_xml()
        return etree.fromstring(xml.encode())

    def _values(self, node, path):
        return [
            float(value)
            for value in node.xpath(
                "/".join(f"*[local-name()='{tag}']" for tag in path.split("/"))
                + "/text()"
            )
        ]

    def _total(self, nfe, tag):
        return self._values(nfe, f"infNFe/total/ICMSTot/{tag}")[0]

    def _tax_groups(self, nfe, base, percent, value):
        """(base, percent, value) of each item that has the tax."""
        return [
            tuple(
                float(group.xpath(f"*[local-name()='{tag}']/text()")[0])
                for tag in (base, percent, value)
            )
            for group in nfe.xpath(
                f"//*[local-name()='imposto']//*[*[local-name()='{value}']"
                f" and *[local-name()='{percent}'] and *[local-name()='{base}']]"
            )
        ]

    def assertClosedInBRL(self, nfe):
        """The amounts of the NF-e add up the way the SEFAZ checks them."""
        quantities = self._values(nfe, "infNFe/det/prod/qCom")
        prices = self._values(nfe, "infNFe/det/prod/vUnCom")
        products = self._values(nfe, "infNFe/det/prod/vProd")
        for quantity, price, product in zip(quantities, prices, products, strict=True):
            self.assertAlmostEqual(quantity * price, product, delta=0.01)
        self.assertAlmostEqual(self._total(nfe, "vProd"), sum(products), 2)

        checked = 0
        for base, percent, value in (
            ("vBC", "pICMS", "vICMS"),
            ("vBC", "pPIS", "vPIS"),
            ("vBC", "pCOFINS", "vCOFINS"),
            ("vBC", "pIPI", "vIPI"),
        ):
            taxes = self._tax_groups(nfe, base, percent, value)
            checked += len(taxes)
            for tax_base, tax_percent, tax_value in taxes:
                self.assertAlmostEqual(
                    tax_base * tax_percent / 100, tax_value, delta=0.0051
                )
            self.assertAlmostEqual(
                self._total(nfe, value), sum(tax[2] for tax in taxes), 2
            )
        self.assertTrue(checked)

        total = self._total(nfe, "vNF")
        self.assertAlmostEqual(
            total,
            self._total(nfe, "vProd")
            - self._total(nfe, "vDesc")
            + self._total(nfe, "vST")
            + self._total(nfe, "vFrete")
            + self._total(nfe, "vSeg")
            + self._total(nfe, "vOutro")
            + self._total(nfe, "vIPI"),
            2,
        )
        self.assertEqual(self._values(nfe, "infNFe/cobr/fat/vLiq"), [total])
        duplicates = self._values(nfe, "infNFe/cobr/dup/vDup")
        self.assertEqual(len(duplicates), 3)
        self.assertAlmostEqual(sum(duplicates), total, 2)
        self.assertEqual(self._values(nfe, "infNFe/pag/detPag/vPag"), [total])

    def test_amounts_in_company_currency(self):
        invoice = self._create_invoice(self.foreign_currency)
        invoice.action_post()
        nfe = self._nfe(invoice)
        self.assertClosedInBRL(nfe)
        # 3 x 123.45 = 370.35 and 7 x 10.01 = 70.07, converted once each
        self.assertEqual(self._values(nfe, "infNFe/det/prod/vProd"), [2169.25, 410.42])
        # the invoice and the NF-e differ at most by the rounding of the taxes
        self.assertAlmostEqual(
            self._total(nfe, "vNF"), invoice.amount_total_signed, delta=0.10
        )

    def test_installments_in_the_currency_of_the_invoice(self):
        invoice = self._create_invoice(self.foreign_currency)
        invoice.action_post()
        document = invoice.fiscal_document_id
        first = self._values(self._nfe(invoice), "infNFe/cobr/dup/vDup")
        for installment, line in zip(
            document.nfe40_dup, invoice.due_line_ids, strict=True
        ):
            installment.nfe40_vDup = line.amount_currency
        nfe = self._nfe(invoice)
        self.assertClosedInBRL(nfe)
        for amount, expected in zip(
            self._values(nfe, "infNFe/cobr/dup/vDup"), first, strict=True
        ):
            self.assertAlmostEqual(amount, expected, delta=0.10)

    def test_invoice_rate_is_used(self):
        """The rate set on the invoice wins over the one of the currency."""
        invoice = self._create_invoice(self.foreign_currency)
        invoice.invoice_currency_rate = 0.2
        invoice.action_post()
        nfe = self._nfe(invoice)
        self.assertClosedInBRL(nfe)
        self.assertEqual(self._values(nfe, "infNFe/det/prod/vProd"), [1851.75, 350.35])

    def test_other_amounts_of_the_line(self):
        invoice = self._create_invoice(
            self.foreign_currency,
            freight_value=11.11,
            insurance_value=2.22,
            other_value=3.33,
            discount_value=4.44,
        )
        invoice.action_post()
        nfe = self._nfe(invoice)
        self.assertClosedInBRL(nfe)
        for tag, value in (
            ("vFrete", 65.07),
            ("vSeg", 13.0),
            ("vOutro", 19.5),
            ("vDesc", 26.01),
        ):
            self.assertEqual(self._values(nfe, f"infNFe/det/prod/{tag}")[0], value)
            self.assertEqual(self._total(nfe, tag), value)

    def test_freight_set_on_the_total(self):
        self.company.delivery_costs = "total"
        invoice = self._create_invoice(self.foreign_currency)
        invoice.fiscal_document_id.amount_freight_value = 11.11
        invoice.action_post()
        nfe = self._nfe(invoice)
        self.assertClosedInBRL(nfe)
        freight = self._total(nfe, "vFrete")
        self.assertAlmostEqual(freight, 11.11 * RATE, delta=0.02)
        self.assertAlmostEqual(
            freight, sum(self._values(nfe, "infNFe/det/prod/vFrete")), 2
        )

    def test_tax_changed_by_the_user(self):
        """A tax amount typed on the line is converted, not computed again."""
        invoice = self._create_invoice(self.foreign_currency)
        line = invoice.invoice_line_ids.fiscal_document_line_id[0]
        line.write({"icms_value": 10.0})
        self.assertEqual(line.icms_value, 10.0)
        nfe = self._nfe(invoice)
        self.assertEqual(self._tax_groups(nfe, "vBC", "pICMS", "vICMS")[0][2], 58.57)

    def test_comments_in_company_currency(self):
        comment = self.env["l10n_br_fiscal.comment"].create(
            {
                "name": "Total",
                "comment": "Total: ${doc.fiscal_amount_total}",
                "comment_type": "fiscal",
                "object": "l10n_br_fiscal.document.mixin",
            }
        )
        invoice = self._create_invoice(self.foreign_currency)
        invoice.action_post()
        document = invoice.fiscal_document_id
        document.comment_ids = comment
        document._document_comment()
        total = self._total(self._nfe(invoice), "vNF")
        self.assertNotEqual(total, document.fiscal_amount_total)
        self.assertEqual(document.fiscal_additional_data, f"Total: {total}")

    def test_only_the_amounts_change(self):
        """Key, dates, codes, rates and texts are the ones of the document."""

        def leaves(nfe):
            tree = nfe.getroottree()
            return {
                tree.getelementpath(node): node.text
                for node in nfe.iter()
                if not len(node)
            }

        invoice = self._create_invoice(self.foreign_currency)
        invoice.action_post()
        converted = self._nfe(invoice)
        with patch.object(
            type(invoice.fiscal_document_id),
            "_nfe_foreign_currency_rate",
            lambda self: False,
        ):
            original = self._nfe(invoice)
        self.assertEqual(
            converted.xpath("//*[local-name()='infNFe']/@Id"),
            original.xpath("//*[local-name()='infNFe']/@Id"),
        )
        converted, original = leaves(converted), leaves(original)
        self.assertEqual(set(converted), set(original))
        changed = {
            path.rsplit("}", 1)[-1].split("[")[0]
            for path, value in original.items()
            if converted[path] != value
        }
        self.assertIn("vNF", changed)
        self.assertFalse({tag for tag in changed if not tag.startswith("v")})

    def test_invoice_is_not_changed(self):
        invoice = self._create_invoice(self.foreign_currency)
        invoice.action_post()
        document = invoice.fiscal_document_id

        def snapshot():
            self.env.flush_all()
            self.env.invalidate_all()
            return (
                invoice.amount_total,
                invoice.amount_total_signed,
                document.fiscal_amount_total,
                document.fiscal_line_ids.mapped("price_unit"),
                document.fiscal_line_ids.mapped("icms_value"),
                document.nfe40_dup.mapped("nfe40_vDup"),
                document.nfe40_detPag.mapped("nfe40_vPag"),
            )

        before = snapshot()
        total = self._total(self._nfe(invoice), "vNF")
        # the copies in memory of a record share the same cache: neither another
        # copy nor another export may start from the converted amounts
        copy = document.new(origin=document)
        self.assertEqual(copy.fiscal_line_ids.mapped("price_unit"), before[3])
        self.assertEqual(self._total(self._nfe(invoice), "vNF"), total)
        self.assertEqual(snapshot(), before)

    def test_company_currency_is_exported_as_is(self):
        invoice = self._create_invoice(self.company_currency)
        invoice.action_post()
        document = invoice.fiscal_document_id
        self.assertFalse(document._nfe_foreign_currency_rate())
        nfe = self._nfe(invoice)
        self.assertClosedInBRL(nfe)
        self.assertEqual(self._values(nfe, "infNFe/det/prod/vUnCom"), [123.45, 10.01])
        self.assertEqual(self._total(nfe, "vNF"), invoice.amount_total)
