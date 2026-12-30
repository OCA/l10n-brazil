# Copyright 2026 - TODAY Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import base64
from unittest import mock

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests.common import tagged

from odoo.addons.l10n_br_account.wizards.document_import_wizard import (
    normalize_doc_number,
)

from .common import AccountMoveBRCommon


def _nfe_access_key(body):
    """43-digit NF-e key body plus the mod-11 check digit."""
    weights = [2, 3, 4, 5, 6, 7, 8, 9]
    total = 0
    for index, digit in enumerate(reversed(body)):
        total += int(digit) * weights[index % 8]
    rest = total % 11
    check = 0 if rest < 2 else 11 - rest
    return body + str(check)


@tagged("post_install", "-at_install")
class TestImportExistingBill(AccountMoveBRCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.document_type_55 = cls.env.ref("l10n_br_fiscal.document_55")
        cls.fiscal_operation = cls.env.ref("l10n_br_fiscal.fo_compras")
        cls.fiscal_operation_line = cls.env.ref("l10n_br_fiscal.fo_compras_compras")
        if "l10n_latam.document.type" in cls.env:
            cls._mirror_latam_document_type(cls.document_type_55)
        cls.env.user.groups_id |= cls.env.ref("account.group_account_invoice")
        cls.company = cls.company_data["company"]

    @classmethod
    def _mirror_latam_document_type(cls, document_type):
        fiscal_country = cls.company_data["company"].account_fiscal_country_id
        domain = [
            ("code", "=", document_type.code),
            ("country_id", "=", fiscal_country.id),
        ]
        if cls.env["l10n_latam.document.type"].search_count(domain):
            return
        cls.env["l10n_latam.document.type"].create(
            {
                "name": document_type.name,
                "code": document_type.code,
                "country_id": fiscal_country.id,
                "internal_type": "invoice",
                "doc_code_prefix": "NFe",
            }
        )

    def _key(self, serial):
        body = f"35231149647316000169550010000661061{serial:08d}"
        self.assertEqual(len(body), 43)
        return _nfe_access_key(body)

    def _vendor_bill(self, number, serie="1", products=None, key=False):
        products = products or [self.product_a]
        document = self.env["l10n_br_fiscal.document"].create(
            {
                "company_id": self.company.id,
                "fiscal_operation_id": self.fiscal_operation.id,
                "document_type_id": self.document_type_55.id,
                "document_serie": serie,
                "document_number": number,
                "document_date": fields.Date.from_string("2026-08-17"),
                "issuer": "partner",
                "partner_id": self.partner_a.id,
                "fiscal_operation_type": "in",
            }
        )
        for product in products:
            self.env["l10n_br_fiscal.document.line"].create(
                self._fiscal_line_vals(document, product)
            )
        move_form = self.env["account.move"].import_fiscal_document(
            document, move_type="in_invoice"
        )
        bill = self.env["account.move"].browse(move_form.id)
        if key:
            bill.fiscal_document_id.document_key = key
        return bill

    def _fiscal_line_vals(self, document, product, quantity=1.0, price=10.0):
        return {
            "document_id": document.id,
            "name": product.display_name,
            "product_id": product.id,
            "quantity": quantity,
            "price_unit": price,
            "fiscal_operation_type": "in",
            "fiscal_operation_id": self.fiscal_operation.id,
            "fiscal_operation_line_id": self.fiscal_operation_line.id,
        }

    def _line_specs(self, bill, price_delta=0.0):
        specs = []
        for line in bill._importable_invoice_lines():
            specs.append(
                {
                    "product": line.product_id,
                    "quantity": line.quantity,
                    "price": line.price_unit + price_delta,
                }
            )
        return specs

    def _wizard(self, bill, number, serie, key, target=True, create_new=False):
        values = {
            "company_id": bill.company_id.id,
            "partner_id": bill.partner_id.id,
            "issuer_partner_id": bill.partner_id.id,
            "document_type_id": bill.document_type_id.id,
            "document_number": number,
            "document_serie": serie,
            "document_key": key,
            "fiscal_operation_id": self.fiscal_operation.id,
            "create_new_move": create_new,
        }
        if target:
            values["target_move_id"] = bill.id
        return self.env["l10n_br_fiscal.document.import.wizard"].create(values)

    def _create_official(self, wizard, specs, icms_value=0.0):
        document = self.env["l10n_br_fiscal.document"].create(
            {
                "company_id": wizard.company_id.id,
                "fiscal_operation_id": self.fiscal_operation.id,
                "document_type_id": wizard.document_type_id.id,
                "document_serie": wizard.document_serie,
                "document_number": wizard.document_number,
                "document_date": fields.Date.from_string("2026-08-17"),
                "issuer": "partner",
                "partner_id": wizard.partner_id.id,
                "fiscal_operation_type": "in",
                "document_key": (wizard.document_key or "").replace(" ", ""),
                "imported_document": True,
            }
        )
        for spec in specs:
            line = self.env["l10n_br_fiscal.document.line"].create(
                self._fiscal_line_vals(
                    document,
                    spec["product"],
                    quantity=spec["quantity"],
                    price=spec["price"],
                )
            )
            line.price_unit = spec["price"]
            line.quantity = spec["quantity"]
            if icms_value:
                line.icms_value = icms_value
        return None, document

    def _apply(self, wizard, specs, icms_value=0.0):
        def _create_edoc_from_file(self_wizard):
            return self._create_official(self_wizard, specs, icms_value=icms_value)

        with mock.patch.object(
            type(wizard), "_create_edoc_from_file", _create_edoc_from_file
        ):
            return wizard.action_import_and_open_move()

    def test_same_number_completes_the_draft_bill(self):
        bill = self._vendor_bill(number="00810", serie="001")
        specs = self._line_specs(bill)
        key = self._key(1)
        wizard = self._wizard(bill, number="810", serie="1", key=key)
        self.assertTrue(wizard._is_strong_move_match(bill))
        action = self._apply(wizard, specs, icms_value=12.34)
        self.assertEqual(action["res_id"], bill.id)
        self.assertEqual(bill.document_key, key)
        self.assertEqual(bill.document_number, "810")
        self.assertTrue(bill.imported_document)
        product_lines = bill._importable_invoice_lines()
        self.assertEqual(len(product_lines), 1)
        self.assertEqual(
            product_lines.fiscal_document_line_id.document_id,
            bill.fiscal_document_id,
        )
        self.assertAlmostEqual(product_lines.icms_value, 12.34, places=2)
        again = self._wizard(bill, number="810", serie="1", key=key, target=False)
        with self.assertRaises(UserError) as blocked:
            again.with_context(lang="en_US").action_import_and_open_move()
        self.assertIn("linked", str(blocked.exception))
        self.assertEqual(
            self.env["account.move"].search_count(
                [
                    ("id", "=", bill.id),
                    ("move_type", "=", "in_invoice"),
                    ("partner_id", "=", self.partner_a.id),
                    ("document_number", "=", "810"),
                ]
            ),
            1,
        )

    def test_pasted_key_is_replaced_by_the_xml(self):
        key = self._key(2)
        bill = self._vendor_bill(number="811", serie="1", key=key)
        self.assertFalse(bill.imported_document)
        specs = self._line_specs(bill)
        wizard = self._wizard(bill, number="811", serie="1", key=key)
        self._apply(wizard, specs)
        self.assertTrue(bill.imported_document)
        self.assertEqual(bill.document_key, key)
        self.assertEqual(len(bill._importable_invoice_lines()), 1)

    def test_two_candidates_require_a_choice(self):
        first = self._vendor_bill(number="821", serie="1")
        second = self._vendor_bill(number="822", serie="1")
        wizard = self._wizard(
            first, number="999", serie="1", key=self._key(3), target=False
        )
        with self.assertRaises(UserError):
            wizard.action_import_and_open_move()
        self.assertEqual(first.document_number, "821")
        self.assertEqual(second.document_number, "822")
        self.assertFalse(first.imported_document)
        self.assertFalse(second.imported_document)

    def test_posted_bill_blocks_the_import(self):
        bill = self._vendor_bill(number="830", serie="1")
        self.env.cr.execute(
            "UPDATE account_move SET state = 'posted' WHERE id = %s", (bill.id,)
        )
        bill.invalidate_recordset()
        wizard = self._wizard(bill, number="830", serie="1", key=self._key(4))
        with self.assertRaises(UserError):
            wizard.action_import_and_open_move()
        self.assertFalse(bill.imported_document)

    def test_divergence_without_confirmation_keeps_the_shell(self):
        bill = self._vendor_bill(number="840", serie="1")
        number = bill.document_number
        specs = self._line_specs(bill, price_delta=5.0)
        wizard = self._wizard(bill, number="840", serie="1", key=self._key(5))
        with self.assertRaises(UserError):
            self._apply(wizard, specs)
        bill.invalidate_recordset()
        self.assertEqual(bill.document_number, number)
        self.assertFalse(bill.document_key)
        self.assertEqual(len(bill._importable_invoice_lines()), 1)
        wizard.confirm_divergence = True
        self._apply(wizard, specs)
        self.assertEqual(bill.document_key, self._key(5))
        self.assertTrue(bill.imported_document)

    def test_an_empty_draft_is_not_a_divergence(self):
        bill = self.env["account.move"].create(
            {
                "move_type": "in_invoice",
                "partner_id": self.partner_a.id,
                "company_id": self.company.id,
                "invoice_date": fields.Date.from_string("2026-08-17"),
                "document_type_id": self.document_type_55.id,
                "fiscal_operation_id": self.fiscal_operation.id,
                "document_number": "860",
                "document_serie": "1",
            }
        )
        self.assertFalse(bill._importable_invoice_lines())
        specs = [{"product": self.product_a, "quantity": 2.0, "price": 15.0}]
        wizard = self._wizard(bill, number="860", serie="1", key=self._key(11))
        self._apply(wizard, specs)
        self.assertTrue(bill.imported_document)
        self.assertEqual(len(bill._importable_invoice_lines()), 1)
        self.assertEqual(bill.document_key, self._key(11))

    def test_matched_bill_line_keeps_its_account_and_analytic(self):
        bill = self._vendor_bill(number="842", serie="1")
        line = bill._importable_invoice_lines()
        line_id = line.id
        account = line.account_id
        analytic = False
        analytic_installed = self.env["ir.module.module"].search(
            [("name", "=", "analytic"), ("state", "=", "installed")]
        )
        if "analytic_distribution" in line._fields and analytic_installed:
            analytic_account = self.env["account.analytic.account"].create(
                {
                    "name": "Bill analytic",
                    "plan_id": self.env["account.analytic.plan"].search([], limit=1).id,
                }
            )
            if analytic_account.plan_id:
                analytic = {str(analytic_account.id): 100.0}
                line.analytic_distribution = analytic
        specs = self._line_specs(bill, price_delta=0.0)
        wizard = self._wizard(bill, number="842", serie="1", key=self._key(12))
        self._apply(wizard, specs)
        product_lines = bill._importable_invoice_lines()
        self.assertEqual(product_lines.id, line_id)
        self.assertEqual(product_lines.account_id, account)
        if analytic:
            self.assertEqual(product_lines.analytic_distribution, analytic)

    def test_a_swapped_product_does_not_keep_the_other_line_account(self):
        bill = self._vendor_bill(
            number="846",
            serie="1",
            products=[self.product_a, self.product_b],
        )
        line_a = bill._importable_invoice_lines().filtered(
            lambda line: line.product_id == self.product_a
        )
        line_b = bill._importable_invoice_lines() - line_a
        line_b_id = line_b.id
        analytic = False
        analytic_installed = self.env["ir.module.module"].search(
            [("name", "=", "analytic"), ("state", "=", "installed")]
        )
        if "analytic_distribution" in line_b._fields and analytic_installed:
            analytic_account = self.env["account.analytic.account"].create(
                {
                    "name": "Swapped analytic",
                    "plan_id": self.env["account.analytic.plan"].search([], limit=1).id,
                }
            )
            if analytic_account.plan_id:
                analytic = {str(analytic_account.id): 100.0}
                line_b.analytic_distribution = analytic
        product_c = self.env["product.product"].create(
            {
                "name": "Imported product C",
                "type": "consu",
            }
        )
        specs = [
            {
                "product": self.product_a,
                "quantity": line_a.quantity,
                "price": line_a.price_unit,
            },
            {"product": product_c, "quantity": 1.0, "price": 11.0},
        ]
        wizard = self._wizard(bill, number="846", serie="1", key=self._key(15))
        wizard.confirm_divergence = True
        self._apply(wizard, specs)
        product_lines = bill._importable_invoice_lines()
        self.assertEqual(len(product_lines), 2)
        self.assertIn(line_a.id, product_lines.ids)
        self.assertFalse(self.env["account.move.line"].browse(line_b_id).exists())
        created = product_lines.filtered(lambda line: line.product_id == product_c)
        self.assertEqual(len(created), 1)
        if analytic:
            self.assertNotEqual(created.analytic_distribution, analytic)
        if "purchase_line_id" in created._fields:
            self.assertFalse(created.purchase_line_id)

    def test_a_single_line_of_another_product_is_replaced(self):
        bill = self._vendor_bill(number="847", serie="1")
        old_line = bill._importable_invoice_lines()
        old_id = old_line.id
        specs = [{"product": self.product_b, "quantity": 1.0, "price": 10.0}]
        wizard = self._wizard(bill, number="847", serie="1", key=self._key(16))
        wizard.confirm_divergence = True
        self._apply(wizard, specs)
        product_lines = bill._importable_invoice_lines()
        self.assertEqual(len(product_lines), 1)
        self.assertEqual(product_lines.product_id, self.product_b)
        self.assertNotEqual(product_lines.id, old_id)

    def test_an_extra_bill_line_leaves_when_the_xml_does_not_cover_it(self):
        bill = self._vendor_bill(
            number="843",
            serie="1",
            products=[self.product_a, self.product_b],
        )
        kept = bill._importable_invoice_lines().filtered(
            lambda line: line.product_id == self.product_a
        )
        extra = bill._importable_invoice_lines() - kept
        extra_id = extra.id
        specs = [
            {
                "product": self.product_a,
                "quantity": kept.quantity,
                "price": kept.price_unit,
            }
        ]
        wizard = self._wizard(bill, number="843", serie="1", key=self._key(13))
        wizard.confirm_divergence = True
        self._apply(wizard, specs)
        product_lines = bill._importable_invoice_lines()
        self.assertEqual(product_lines.id, kept.id)
        self.assertFalse(self.env["account.move.line"].browse(extra_id).exists())

    def test_a_missing_xml_line_is_created_on_the_draft_bill(self):
        bill = self._vendor_bill(number="844", serie="1")
        kept = bill._importable_invoice_lines()
        specs = [
            {
                "product": self.product_a,
                "quantity": kept.quantity,
                "price": kept.price_unit,
            },
            {"product": self.product_b, "quantity": 3.0, "price": 12.0},
        ]
        wizard = self._wizard(bill, number="844", serie="1", key=self._key(14))
        wizard.confirm_divergence = True
        self._apply(wizard, specs)
        product_lines = bill._importable_invoice_lines()
        self.assertEqual(len(product_lines), 2)
        self.assertIn(kept.id, product_lines.ids)
        self.assertEqual(
            set(product_lines.mapped("product_id")),
            {self.product_a, self.product_b},
        )

    def test_shell_lines_are_replaced_by_the_imported_document(self):
        bill = self._vendor_bill(
            number="841",
            serie="1",
            products=[self.product_a, self.product_a],
        )
        original_ids = set(bill._importable_invoice_lines().fiscal_document_line_id.ids)
        original_line_ids = set(bill._importable_invoice_lines().ids)
        self.assertEqual(len(original_ids), 2)
        specs = self._line_specs(bill)
        wizard = self._wizard(bill, number="841", serie="1", key=self._key(6))
        self._apply(wizard, specs)
        product_lines = bill._importable_invoice_lines()
        self.assertEqual(len(product_lines), 2)
        self.assertTrue(bill.imported_document)
        self.assertEqual(set(product_lines.ids), original_line_ids)
        self.assertFalse(set(product_lines.fiscal_document_line_id.ids) & original_ids)
        self.assertEqual(
            product_lines.fiscal_document_line_id.document_id,
            bill.fiscal_document_id,
        )

    def test_shell_identity_is_restored_when_the_xml_fails(self):
        key = self._key(7)
        bill = self._vendor_bill(number="850", serie="1", key=key)
        wizard = self._wizard(bill, number="850", serie="1", key=key)

        def _boom(self_wizard):
            raise UserError(self_wizard.env._("XML rejected"))

        with mock.patch.object(type(wizard), "_create_edoc_from_file", _boom):
            with self.assertRaises(UserError):
                wizard.action_import_and_open_move()
        bill.invalidate_recordset()
        self.assertEqual(bill.document_key, key)
        self.assertEqual(bill.document_number, "850")
        self.assertFalse(bill.imported_document)

    def test_other_company_document_is_not_reused(self):
        other = self._create_company(
            name="Import company B",
            country_id=self.env.ref("base.br").id,
            currency_id=self.env.ref("base.BRL").id,
            vat="32.606.743/0001-04",
        )
        self.env["account.chart.template"].load_fiscal_taxes(companies=[other])
        key = self._key(8)
        other_document = (
            self.env["l10n_br_fiscal.document"]
            .with_company(other)
            .create(
                {
                    "company_id": other.id,
                    "fiscal_operation_id": self.fiscal_operation.id,
                    "document_type_id": self.document_type_55.id,
                    "document_serie": "1",
                    "document_number": "860",
                    "document_date": fields.Date.from_string("2026-08-17"),
                    "issuer": "partner",
                    "partner_id": self.partner_a.id,
                    "fiscal_operation_type": "in",
                    "document_key": key,
                    "imported_document": True,
                }
            )
        )
        self.env["l10n_br_fiscal.document.line"].create(
            self._fiscal_line_vals(other_document, self.product_a)
        )
        other_bill_form = (
            self.env["account.move"]
            .with_company(other)
            .import_fiscal_document(other_document, move_type="in_invoice")
        )
        other_bill = self.env["account.move"].browse(other_bill_form.id)
        bill = self._vendor_bill(number="860", serie="1")
        wizard = self._wizard(bill, number="860", serie="1", key=key)
        wizard._prepare_import_candidates()
        self.assertNotIn(other_bill, wizard.candidate_move_ids)
        self.assertIn(bill, wizard.candidate_move_ids)
        found = self.env["l10n_br_fiscal.document"].search(
            [
                ("document_key", "=", key),
                ("company_id", "=", self.company.id),
                ("imported_document", "=", True),
            ]
        )
        self.assertFalse(found)
        self._apply(wizard, self._line_specs(bill))
        self.assertEqual(bill.company_id, self.company)
        self.assertNotEqual(bill.fiscal_document_id, other_document)
        self.assertEqual(bill.fiscal_document_id.company_id, self.company)
        self.assertEqual(other_bill.fiscal_document_id, other_document)

    def test_completing_a_bill_creates_the_document_in_the_destination_company(self):
        other = self._create_company(
            name="Import destination company",
            country_id=self.env.ref("base.br").id,
            currency_id=self.env.ref("base.BRL").id,
            vat="11.222.333/0001-81",
        )
        self.env.user.sudo().company_ids |= other
        self.env["account.chart.template"].load_fiscal_taxes(companies=[other])
        document = (
            self.env["l10n_br_fiscal.document"]
            .with_company(other)
            .create(
                {
                    "company_id": other.id,
                    "fiscal_operation_id": self.fiscal_operation.id,
                    "document_type_id": self.document_type_55.id,
                    "document_serie": "1",
                    "document_number": "848",
                    "document_date": fields.Date.from_string("2026-08-17"),
                    "issuer": "partner",
                    "partner_id": self.partner_a.id,
                    "fiscal_operation_type": "in",
                }
            )
        )
        self.env["l10n_br_fiscal.document.line"].create(
            self._fiscal_line_vals(document, self.product_a)
        )
        bill = self.env["account.move"].browse(
            self.env["account.move"]
            .with_company(other)
            .import_fiscal_document(document, move_type="in_invoice")
            .id
        )
        self.assertEqual(bill.company_id, other)
        wizard = self._wizard(bill, number="848", serie="1", key=self._key(17))
        wizard.destination_cnpj = other.vat
        seen = {}

        def _create_edoc_from_file(self_wizard):
            seen["company"] = self_wizard.env.company
            official = (
                self_wizard.env["l10n_br_fiscal.document"]
                .with_company(self_wizard.env.company)
                .create(
                    {
                        "company_id": self_wizard.env.company.id,
                        "fiscal_operation_id": self.fiscal_operation.id,
                        "document_type_id": self_wizard.document_type_id.id,
                        "document_serie": self_wizard.document_serie,
                        "document_number": self_wizard.document_number,
                        "document_date": fields.Date.from_string("2026-08-17"),
                        "issuer": "partner",
                        "partner_id": self_wizard.partner_id.id,
                        "fiscal_operation_type": "in",
                        "document_key": (self_wizard.document_key or "").replace(
                            " ", ""
                        ),
                        "imported_document": True,
                    }
                )
            )
            self_wizard.env["l10n_br_fiscal.document.line"].create(
                self._fiscal_line_vals(official, self.product_a)
            )
            return None, official

        with mock.patch.object(
            type(wizard), "_create_edoc_from_file", _create_edoc_from_file
        ):
            wizard.with_context(
                allowed_company_ids=[self.company.id, other.id]
            ).with_company(self.company).action_import_and_open_move()
        self.assertEqual(seen["company"], other)
        self.assertEqual(bill.fiscal_document_id.company_id, other)

    def test_batch_list_includes_a_reused_draft_created_earlier(self):
        reused = self._vendor_bill(number="971", serie="1")
        created = self._vendor_bill(number="972", serie="1")
        batch_done = self._wizard(created, number="972", serie="1", key=self._key(72))
        batch_done.first_imported_move_id = created.id
        batch_done.imported_move_ids = str(reused.id)
        self.env.cr.execute(
            "UPDATE account_move SET create_uid = %s WHERE id = %s",
            (self.env.ref("base.user_admin").id, reused.id),
        )
        reused.invalidate_recordset(["create_uid"])
        action = batch_done._finish_move_import(created.id)
        self.assertEqual(set(action["res_ids"]), {reused.id, created.id})

    def test_button_import_does_not_append_imported_lines(self):
        bill = self._vendor_bill(number="870", serie="1")
        specs = self._line_specs(bill)
        official_binding = self._create_official(
            self._wizard(bill, number="871", serie="1", key=self._key(9), target=False),
            specs,
        )
        official = official_binding[1]
        bill.write({"fiscal_document_id": official.id})
        self.assertTrue(bill.imported_document)
        self.assertFalse(bill._fiscal_lines_already_applied())
        bill.button_import_fiscal_document()
        product_lines = bill._importable_invoice_lines()
        self.assertEqual(len(product_lines), 1)
        self.assertEqual(
            product_lines.fiscal_document_line_id, official.fiscal_line_ids
        )
        with self.assertRaises(UserError):
            bill.button_import_fiscal_document()

    def test_new_bill_is_refused_when_the_shell_already_has_the_key(self):
        key = self._key(10)
        bill = self._vendor_bill(number="880", serie="1", key=key)
        wizard = self._wizard(
            bill, number="880", serie="1", key=key, target=False, create_new=True
        )
        with self.assertRaises(UserError):
            wizard.action_import_and_open_move()
        self.assertFalse(bill.imported_document)
        self.assertEqual(bill.document_key, key)

    def _set_move_state(self, move, state):
        # A direct SQL update tests the guards without triggering the Brazilian
        # fiscal posting workflow. Give LATAM documents their legal unique name.
        if (
            state == "posted"
            and "l10n_latam_document_type_id" in move._fields
            and move.l10n_latam_document_type_id
        ):
            self.env.cr.execute(
                "UPDATE account_move SET state = %s, name = %s WHERE id = %s",
                (state, f"TEST-BILL-{move.id}", move.id),
            )
        else:
            self.env.cr.execute(
                "UPDATE account_move SET state = %s WHERE id = %s",
                (state, move.id),
            )
        move.invalidate_recordset()

    def _class_method(self, model_name, module_suffix, method_name):
        """Function defined on that module, even when another addon replaces it."""
        for klass in type(self.env[model_name]).__mro__:
            if klass.__module__.endswith(module_suffix):
                return klass.__dict__[method_name]
        raise AssertionError(method_name)

    def _wizard_attachment(self, wizard, name, content, mimetype):
        return self.env["ir.attachment"].create(
            {
                "name": name,
                "datas": base64.b64encode(content),
                "res_model": wizard._name,
                "res_id": wizard.id,
                "mimetype": mimetype,
            }
        )

    def test_blank_identity_does_not_select_a_bill(self):
        self.assertEqual(normalize_doc_number(None), "")
        self.assertEqual(normalize_doc_number("   "), "")
        self.assertEqual(normalize_doc_number("000"), "0")
        if "l10n_latam.document.type" in self.env:
            self._mirror_latam_document_type(self.document_type_55)

        bare = self.env["l10n_br_fiscal.document.import.wizard"].create(
            {"company_id": False}
        )
        self.assertFalse(bare._search_candidate_moves())
        self.assertFalse(bare._search_closed_moves())
        bare.document_key = self._key(11)
        bare._find_existing_document()
        self.assertFalse(bare.document_id)

        bill = self._vendor_bill(number="900", serie="1")
        wizard = self._wizard(bill, number="900", serie="1", key=False, target=False)
        wizard.document_key = False
        wizard.document_type_id = False
        wizard._find_existing_document()
        self.assertFalse(wizard.document_id)
        self.assertIn(bill, wizard._search_candidate_moves())
        wizard.document_number = False
        self.assertFalse(wizard._is_strong_move_match(bill))

        plain = self.env["res.partner"].create(
            {
                "name": "Supplier without tax id",
                "country_id": self.env.ref("base.us").id,
            }
        )
        wizard.issuer_partner_id = plain
        self.assertIn(plain.id, wizard._issuer_partner_ids())
        wizard.issuer_partner_id = self.partner_a
        empty = self.env["res.partner"]
        with mock.patch.object(type(empty), "search", return_value=empty):
            self.assertIn(self.partner_a.id, wizard._issuer_partner_ids())

        wizard.create_new_move = True
        self.assertFalse(wizard._candidate_choice_required())
        wizard.create_new_move = False
        wizard.target_move_id = bill
        self.assertFalse(wizard._candidate_choice_required())

        outsider = self._vendor_bill(number="901", serie="1")
        outsider.partner_id = self.partner_b
        outsider.fiscal_document_id.partner_id = self.partner_b
        wizard = self._wizard(bill, number="99999", serie="1", key=False)
        wizard.target_move_id = outsider
        wizard._prepare_import_candidates()
        self.assertFalse(wizard.target_move_id)

        wizard._release_shell_identity(self.env["l10n_br_fiscal.document"])
        shell = bill.fiscal_document_id
        wizard = self._wizard(bill, number="900", serie="8", key=self._key(12))
        wizard._release_shell_identity(shell)
        self.assertEqual(shell.document_number, "900")
        kept_key = self._key(13)
        shell.document_key = kept_key
        wizard.document_number = "901"
        wizard.document_key = kept_key
        wizard._release_shell_identity(shell)
        self.assertFalse(shell.document_key)
        self.assertEqual(shell.document_number, "900")

        parent_find = self._class_method(
            "l10n_br_fiscal.document.import.wizard",
            "l10n_br_fiscal.wizards.document_import_wizard",
            "_find_existing_document",
        )
        shell.document_key = kept_key
        wizard.document_id = False
        parent_find(wizard)
        # 18.0 already reuses only an official imported document.
        self.assertFalse(wizard.document_id)
        shell.imported_document = True
        parent_find(wizard)
        self.assertEqual(wizard.document_id, shell)
        shell.imported_document = False
        link = self._class_method(
            "l10n_br_fiscal.document.import.wizard",
            "l10n_br_account.wizards.document_import_wizard",
            "_link_purchase_order_lines",
        )
        self.assertEqual(link(wizard, bill, shell), bill)

    def test_closed_bills_match_only_number_and_serie(self):
        same = self._vendor_bill(number="910", serie="1")
        other_number = self._vendor_bill(number="911", serie="1")
        other_serie = self._vendor_bill(number="910", serie="9")
        for move in (same, other_number, other_serie):
            self._set_move_state(move, "posted")
        wizard = self._wizard(same, number="910", serie="1", key=False, target=False)
        wizard.document_key = False
        found = wizard._search_closed_moves()
        self.assertIn(same, found)
        self.assertNotIn(other_number, found)
        self.assertNotIn(other_serie, found)
        wizard.document_type_id = False
        self.assertIn(same, wizard._search_closed_moves())

    def test_import_reuses_an_official_document(self):
        bill = self._vendor_bill(number="950", serie="1")
        key = self._key(50)
        official = self._create_official(
            self._wizard(bill, number="951", serie="1", key=key, target=False),
            self._line_specs(bill),
        )[1]
        wizard = self._wizard(bill, number="950", serie="1", key=key)

        def _create_edoc_from_file(self_wizard):
            raise AssertionError(self_wizard.document_key)

        with mock.patch.object(
            type(wizard), "_create_edoc_from_file", _create_edoc_from_file
        ):
            wizard._import_onto_existing_move()
        self.assertEqual(bill.fiscal_document_id, official)
        self.assertTrue(bill.imported_document)

        other = self._vendor_bill(number="952", serie="1")
        other_key = self._key(51)
        other_official = self._create_official(
            self._wizard(other, number="953", serie="1", key=other_key, target=False),
            self._line_specs(other),
        )[1]
        wizard = self._wizard(other, number="952", serie="1", key=other_key)
        with mock.patch.object(
            type(wizard), "_create_edoc_from_file", _create_edoc_from_file
        ):
            action = wizard.action_import_and_open_document()
        self.assertEqual(action["res_model"], "l10n_br_fiscal.document")
        self.assertEqual(action["res_id"], other_official.id)
        self.assertEqual(other.fiscal_document_id, other_official)

        missing = self._wizard(bill, number="950", serie="1", key=key, target=False)
        with self.assertRaises(UserError):
            missing._import_onto_existing_move()
        self._set_move_state(other, "posted")
        posted = self._wizard(other, number="952", serie="1", key=other_key)
        with self.assertRaises(UserError):
            posted._import_onto_existing_move()

    def test_an_imported_bill_cannot_be_retargeted_to_another_document(self):
        bill = self._vendor_bill(number="990", serie="1")
        specs = self._line_specs(bill)
        self._apply(
            self._wizard(bill, number="990", serie="1", key=self._key(90)), specs
        )
        previous = bill.fiscal_document_id
        original_lines = bill._importable_invoice_lines()

        wizard = self._wizard(
            bill, number="991", serie="1", key=self._key(91), target=False
        )
        wizard._prepare_import_candidates()
        self.assertNotIn(bill, wizard.candidate_move_ids)

        # A client-side domain or an amount confirmation is not an authorization
        # to replace the fiscal identity already attached to the bill.
        wizard.target_move_id = bill
        wizard.confirm_divergence = True
        with self.assertRaises(UserError) as blocked:
            self._apply(wizard, specs)
        self.assertIn("no longer eligible", str(blocked.exception))
        self.assertEqual(bill.fiscal_document_id, previous)
        self.assertEqual(bill._importable_invoice_lines(), original_lines)

        # The model guard also protects callers that do not use the wizard.
        official = self._create_official(wizard, specs)[1]
        with self.assertRaises(UserError):
            bill._apply_imported_fiscal_document(official, confirm_divergence=True)
        self.assertEqual(bill.fiscal_document_id, previous)
        self.assertEqual(bill._importable_invoice_lines(), original_lines)

    def test_the_selected_bill_is_revalidated_on_confirmation(self):
        bill = self._vendor_bill(number="992", serie="1")
        shell = bill.fiscal_document_id
        original_lines = bill._importable_invoice_lines()
        wizard = self._wizard(bill, number="992", serie="1", key=self._key(92))
        wizard._prepare_import_candidates()
        self.assertIn(bill, wizard.candidate_move_ids)

        # Simulate a change after the preview but before the confirmation.
        bill.partner_id = self.partner_b
        shell.partner_id = self.partner_b
        with self.assertRaises(UserError) as blocked:
            self._apply(wizard, self._line_specs(bill))
        self.assertIn("no longer eligible", str(blocked.exception))
        self.assertEqual(bill.fiscal_document_id, shell)
        self.assertEqual(bill._importable_invoice_lines(), original_lines)
        self.assertFalse(bill.document_key)

    def test_an_official_document_cannot_move_from_another_draft_bill(self):
        target = self._vendor_bill(number="993", serie="1")
        shell = target.fiscal_document_id
        key = self._key(93)
        wizard = self._wizard(target, number="993", serie="1", key=key)
        wizard._release_shell_identity(shell)
        official = self._create_official(wizard, self._line_specs(target))[1]

        other = self._vendor_bill(number="994", serie="1")
        other.fiscal_document_id = official
        other.imported_document = True
        other.invoice_line_ids.fiscal_document_line_id = official.fiscal_line_ids
        self.assertTrue(other._fiscal_lines_already_applied())
        with self.assertRaises(UserError) as blocked:
            wizard._import_onto_existing_move()
        self.assertIn("already linked to vendor bill", str(blocked.exception))
        self.assertEqual(target.fiscal_document_id, shell)
        self.assertEqual(other.fiscal_document_id, official)

        # Opening the document follows the same reuse policy as opening the bill.
        action = wizard.action_import_and_open_document()
        self.assertEqual(action["res_id"], official.id)
        self.assertEqual(target.fiscal_document_id, shell)
        self.assertEqual(other.fiscal_document_id, official)

    def test_a_partially_applied_document_is_completed(self):
        bill = self._vendor_bill(number="941", serie="1")
        specs = self._line_specs(bill) + [
            {"product": self.product_b, "quantity": 2.0, "price": 20.0}
        ]
        key = self._key(41)
        wizard = self._wizard(bill, number="941", serie="1", key=key)
        wizard._release_shell_identity(bill.fiscal_document_id)
        official = self._create_official(wizard, specs)[1]
        bill.fiscal_document_id = official
        bill.imported_document = True

        # The first fiscal line is already linked to this imported document.
        # The second one still has to create its accounting line.
        line = bill._importable_invoice_lines()
        line.fiscal_document_line_id = official.fiscal_line_ids[0]
        self.assertEqual(len(official.fiscal_line_ids), 2)
        self.assertFalse(bill._fiscal_lines_already_applied())

        wizard = self._wizard(bill, number="941", serie="1", key=key)
        wizard.confirm_divergence = True
        action = wizard.action_import_and_open_move()
        self.assertEqual(action["res_id"], bill.id)
        lines = bill._importable_invoice_lines()
        self.assertEqual(
            [(line.display_type, line.price_unit) for line in lines],
            [("product", 10.0), ("product", 20.0)],
        )
        self.assertEqual(
            set(lines.fiscal_document_line_id.ids), set(official.fiscal_line_ids.ids)
        )
        self.assertTrue(bill._fiscal_lines_already_applied())

        self.assertEqual(official.move_ids, bill)
        again = self._wizard(bill, number="941", serie="1", key=key, target=False)
        self.assertEqual(again._draft_imported_move(), bill)
        self.assertEqual(len(bill._importable_invoice_lines()), 2)

    def test_an_extra_unlinked_line_is_not_already_applied(self):
        bill = self._vendor_bill(number="944", serie="1")
        specs = self._line_specs(bill)
        key = self._key(45)
        wizard = self._wizard(bill, number="944", serie="1", key=key)
        self._apply(wizard, specs)
        self.assertTrue(bill._fiscal_lines_already_applied())

        bill.write(
            {
                "invoice_line_ids": [
                    (
                        0,
                        0,
                        {
                            "product_id": self.product_b.id,
                            "quantity": 1.0,
                            "price_unit": 20.0,
                            "display_type": "product",
                        },
                    )
                ]
            }
        )
        extra = bill._importable_invoice_lines().filtered(
            lambda line: not line.fiscal_document_line_id
        )
        self.assertEqual(len(extra), 1)
        self.assertFalse(bill._fiscal_lines_already_applied())
        self.assertTrue(bill.fiscal_document_import_pending)

        wizard = self._wizard(bill, number="944", serie="1", key=key)
        wizard.confirm_divergence = True
        action = wizard.action_import_and_open_move()
        self.assertEqual(action["res_id"], bill.id)
        lines = bill._importable_invoice_lines()
        self.assertEqual(len(lines), 1)
        self.assertEqual(
            set(lines.fiscal_document_line_id.ids),
            set(bill.fiscal_document_id.fiscal_line_ids.ids),
        )
        self.assertTrue(bill._fiscal_lines_already_applied())
        self.assertFalse(bill.fiscal_document_import_pending)

    def test_an_issuer_contact_without_vat_is_matched(self):
        contact = self.env["res.partner"].create(
            {
                "name": "Supplier delivery contact",
                "parent_id": self.partner_a.id,
                "type": "delivery",
                "vat": False,
                "country_id": self.env.ref("base.br").id,
            }
        )
        self.assertFalse(contact.vat)
        self.assertEqual(contact.commercial_partner_id, self.partner_a)
        bill = self._vendor_bill(number="942", serie="1")
        bill.partner_id = contact
        bill.fiscal_document_id.partner_id = contact
        bill.fiscal_document_id.document_key = False

        wizard = self._wizard(
            bill, number="942", serie="1", key=self._key(42), target=False
        )
        wizard.issuer_partner_id = self.partner_a
        wizard.partner_id = self.partner_a
        self.assertIn(bill, wizard._search_candidate_moves())
        wizard._prepare_import_candidates()
        self.assertEqual(wizard.target_move_id, bill)

        specs = self._line_specs(bill)
        action = self._apply(wizard, specs)
        self.assertEqual(action["res_id"], bill.id)
        self.assertTrue(bill.imported_document)

        other = self._vendor_bill(number="943", serie="1")
        other.partner_id = contact
        other.fiscal_document_id.partner_id = contact
        self._set_move_state(other, "posted")
        wizard = self._wizard(
            other, number="943", serie="1", key=self._key(43), target=False
        )
        wizard.issuer_partner_id = self.partner_a
        wizard.partner_id = self.partner_a
        with self.assertRaises(UserError):
            wizard._raise_if_closed_identity()
        self.assertFalse(other.imported_document)

        contact_wizard = self._wizard(
            other, number="943", serie="1", key=self._key(44), target=False
        )
        contact_wizard.issuer_partner_id = contact
        contact_wizard.partner_id = contact
        draft = self._vendor_bill(number="944", serie="1")
        draft.partner_id = contact
        draft.fiscal_document_id.partner_id = contact
        self.assertIn(contact.id, contact_wizard._issuer_partner_ids())
        self.assertIn(draft, contact_wizard._search_candidate_moves())
        self.assertIn(other, contact_wizard._search_closed_moves())

    def test_an_imported_draft_opens_without_a_second_bill(self):
        key = self._key(40)
        bill = self._vendor_bill(number="940", serie="1", key=key)
        bill.imported_document = True
        wizard = self._wizard(bill, number="940", serie="1", key=key, target=False)
        self.assertEqual(wizard._draft_imported_move(), bill)

        def _guard(self_wizard):
            return None

        with mock.patch.object(type(wizard), "_guard_import_confirmation", _guard):
            action = wizard.action_import_and_open_move()
        self.assertEqual(action["res_id"], bill.id)
        self.assertEqual(
            self.env["account.move"].search_count(
                [("document_key", "=", key), ("move_type", "=", "in_invoice")]
            ),
            1,
        )

    def test_new_bill_stops_on_an_open_shell_after_the_guard(self):
        key = self._key(60)
        bill = self._vendor_bill(number="960", serie="1", key=key)
        wizard = self._wizard(
            bill, number="960", serie="1", key=key, target=False, create_new=True
        )
        wizard.document_key = False
        wizard._raise_if_new_move_duplicates_shell()
        wizard.document_key = key
        self._set_move_state(bill, "cancel")
        wizard._raise_if_new_move_duplicates_shell()
        self._set_move_state(bill, "draft")

        def _guard(self_wizard):
            return None

        with mock.patch.object(type(wizard), "_guard_import_confirmation", _guard):
            with self.assertRaises(UserError) as blocked:
                wizard.with_context(lang="en_US").action_import_and_open_move()
        self.assertIn(key, str(blocked.exception))
        self.assertFalse(bill.imported_document)

    def test_a_cancelled_source_is_refused(self):
        wizard = self.env["l10n_br_fiscal.document.import.wizard"].create(
            {"company_id": self.company.id}
        )
        wizard._refuse_ineligible_source()
        wizard.document_key = self._key(83)
        original_get = type(wizard.env).get

        def _hide_inbox(env, model_name, default=None):
            if model_name == "l10n_br_fiscal_dfe.document":
                return None
            return original_get(env, model_name, default)

        with mock.patch.object(type(wizard.env), "get", _hide_inbox):
            wizard._check_imported_bill_allowed()
            wizard._refuse_ineligible_source()
        if self.env.get("l10n_br_fiscal_dfe.document") is None:
            return

        def _inbox(key, state):
            return (
                self.env["l10n_br_fiscal_dfe.document"]
                .sudo()
                .create(
                    {
                        "access_key": key,
                        "company_id": self.company.id,
                        "fiscal_type": "nfe",
                        "document_state": state,
                    }
                )
            )

        allowed = self._key(84)
        _inbox(allowed, "1")
        wizard.document_key = allowed
        wizard._check_imported_bill_allowed()
        wizard._refuse_ineligible_source()
        cancelled = self._key(85)
        _inbox(cancelled, "3")
        wizard.document_key = cancelled
        with self.assertRaises(UserError) as blocked:
            wizard.with_context(lang="en_US")._refuse_ineligible_source()
        self.assertIn("cancelled", str(blocked.exception))
        with self.assertRaises(UserError):
            wizard._check_imported_bill_allowed()

    def test_uploaded_files_follow_the_imported_bill(self):
        bill = self._vendor_bill(number="970", serie="1")
        bill.imported_document = True
        wizard = self._wizard(bill, number="970", serie="1", key=self._key(70))
        xml_file = self._wizard_attachment(
            wizard, "bill.xml", b"<nfe/>", "application/xml"
        )
        wizard.first_imported_move_id = bill.id
        action = wizard._finish_move_import(bill.id)
        self.assertEqual(xml_file.res_model, "account.move")
        self.assertEqual(xml_file.res_id, bill.id)
        self.assertIn(bill.id, action["res_ids"])

        batch = self._wizard(bill, number="970", serie="1", key=self._key(71))
        self._wizard_attachment(batch, "one.xml", b"<nfe/>", "application/xml")
        self._wizard_attachment(batch, "two.xml", b"<nfe/>", "text/xml")

        def _importer(self_wizard, attachments, move_id=None):
            return {"res_model": "account.move", "res_id": move_id}

        with mock.patch.object(type(batch), "_get_importer_action", _importer):
            action = batch._finish_move_import(bill.id)
        self.assertEqual(action["res_id"], bill.id)

        notes = self._wizard_attachment(batch, "notes.txt", b"skip", "text/plain")
        xml_file = self._wizard_attachment(
            batch, "next.xml", b"<nfe/>", "application/xml"
        )

        def _onchange_file(self_wizard):
            return None

        with mock.patch.object(type(batch), "_onchange_file", _onchange_file):
            action = batch._get_importer_action(xml_file | notes, move_id=bill.id)
        self.assertEqual(action["res_model"], "l10n_br_fiscal.document.import.wizard")
        with self.assertRaises(UserError):
            batch._get_importer_action(notes)

    def test_button_import_rejects_a_document_that_does_not_match(self):
        mismatched = self._vendor_bill(number="981", serie="1")
        document = mismatched.fiscal_document_id
        mismatched.fiscal_document_id = False
        document.partner_id = self.partner_b
        mismatched.fiscal_document_id = document
        with self.assertRaises(UserError) as blocked:
            mismatched.with_context(lang="en_US").button_import_fiscal_document()
        self.assertIn("Partner mismatch", str(blocked.exception))

        operation = self._vendor_bill(number="982", serie="1")
        document = operation.fiscal_document_id
        operation.fiscal_document_id = False
        document.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_venda")
        operation.fiscal_document_id = document
        with self.assertRaises(UserError) as blocked:
            operation.with_context(lang="en_US").button_import_fiscal_document()
        self.assertIn("Fiscal Operation Type mismatch", str(blocked.exception))

        company = self._vendor_bill(number="983", serie="1")
        other = self._create_company(
            name="Import mismatch company",
            country_id=self.env.ref("base.br").id,
            currency_id=self.env.ref("base.BRL").id,
        )
        self.env["account.chart.template"].load_fiscal_taxes(companies=[other])
        self.env.cr.execute(
            "UPDATE l10n_br_fiscal_document SET company_id = %s WHERE id = %s",
            (other.id, company.fiscal_document_id.id),
        )
        company.fiscal_document_id.invalidate_recordset()
        with self.assertRaises(UserError) as blocked:
            company.with_context(lang="en_US").button_import_fiscal_document()
        self.assertIn("Company mismatch", str(blocked.exception))

        posted = self._vendor_bill(number="984", serie="1")
        self._set_move_state(posted, "posted")
        with self.assertRaises(UserError) as blocked:
            posted.with_context(lang="en_US").button_import_fiscal_document()
        self.assertIn("non draft", str(blocked.exception))

        applied = self._vendor_bill(number="985", serie="1")
        key = self._key(86)
        self._apply(
            self._wizard(applied, number="985", serie="1", key=key),
            self._line_specs(applied),
        )
        with self.assertRaises(UserError) as blocked:
            applied.with_context(lang="en_US")._apply_imported_fiscal_document(
                applied.fiscal_document_id
            )
        self.assertIn("already applied", str(blocked.exception))
        self._set_move_state(applied, "posted")
        with self.assertRaises(UserError) as blocked:
            applied.with_context(lang="en_US")._apply_imported_fiscal_document(
                applied.fiscal_document_id
            )
        self.assertIn("non draft", str(blocked.exception))

    def test_candidate_bill_label_identifies_the_draft(self):
        bill = self._vendor_bill(number="986", serie="1")
        bill.invoice_origin = "P00012"
        labeled = bill.with_context(l10n_br_import_bill_label=True, lang="en_US")
        self.assertIn("P00012", labeled.display_name)
        self.assertIn("1/986", labeled.display_name)
        self.assertIn(bill.partner_id.display_name, labeled.display_name)
        self.assertIn(
            bill.currency_id.format(bill.amount_total),
            labeled.display_name,
        )
        self.assertNotEqual(
            labeled.display_name,
            bill.with_context(lang="en_US").display_name,
        )
        found = (
            self.env["account.move"]
            .with_context(l10n_br_import_bill_label=True)
            .name_search("P00012", args=[("id", "=", bill.id)])
        )
        self.assertEqual(found, [(bill.id, labeled.display_name)])
