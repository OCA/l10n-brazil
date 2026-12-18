# @ 2020 KMEE - www.kmee.com.br
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from unittest.mock import patch

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase

from odoo.addons.l10n_br_fiscal.constants.fiscal import DOCUMENT_STATE_OPEN
from odoo.addons.l10n_br_fiscal_edi.constants.fiscal import (
    DOCUMENT_STATE_AUTHORIZED,
)


class TestSubsequentOperation(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.source_document = cls.env.ref(
            "l10n_br_fiscal.demo_nfe_so_simples_faturamento"
        ).copy()
        cls.so_simples_faturamento = cls.env.ref(
            "l10n_br_fiscal_subsequent_document.so_simples_faturamento"
        )
        cls.fo_entrega_futura = cls.env.ref("l10n_br_fiscal.fo_entrega_futura")

    def _expected_tax(self, operation_line, tax_group):
        tax_definition = operation_line.tax_definition_ids.filtered(
            lambda d: d.tax_group_id == tax_group and d.state == "approved"
        )
        return tax_definition.tax_id

    def test_populate_subsequent_from_operation(self):
        """Operation config must populate the document subsequent lines."""
        subsequent = self.source_document.document_subsequent_ids
        self.assertTrue(
            subsequent,
            "Document of an operation with subsequent config has no "
            "subsequent lines",
        )
        self.assertEqual(
            subsequent.subsequent_operation_id, self.so_simples_faturamento
        )
        self.assertEqual(subsequent.fiscal_operation_id, self.fo_entrega_futura)
        self.assertFalse(subsequent.operation_performed)
        self.assertFalse(self.source_document.document_subsequent_generated)

        # Changing to an operation without subsequent config rebuilds the lines
        self.source_document.fiscal_operation_id = self.env.ref(
            "l10n_br_fiscal.fo_venda"
        )
        self.assertFalse(self.source_document.document_subsequent_ids)

    def test_subsequent_operation_simple_faturamento(self):
        """Confirming the source document generates the subsequent one."""
        self.source_document.action_document_confirm()
        self.assertEqual(self.source_document.state_edoc, DOCUMENT_STATE_OPEN)

        subsequent = self.source_document.document_subsequent_ids
        generated = subsequent.subsequent_document_id
        self.assertTrue(generated, "Subsequent document was not created")
        self.assertTrue(subsequent.operation_performed)
        self.assertTrue(self.source_document.document_subsequent_generated)

        # Generated document carries the subsequent operation, remapped lines
        self.assertEqual(generated.fiscal_operation_id, self.fo_entrega_futura)
        self.assertTrue(generated.fiscal_line_ids)
        for line in generated.fiscal_line_ids:
            self.assertEqual(
                line.fiscal_operation_line_id.fiscal_operation_id,
                self.fo_entrega_futura,
                "Line was not remapped to the subsequent operation",
            )
            self.assertEqual(
                line.cfop_id,
                line.fiscal_operation_line_id.cfop_internal_id,
                "CFOP was not remapped to the subsequent operation line",
            )
            for group_ref, tax_field in [
                ("l10n_br_fiscal.tax_group_pis", "pis_tax_id"),
                ("l10n_br_fiscal.tax_group_cofins", "cofins_tax_id"),
            ]:
                expected_tax = self._expected_tax(
                    line.fiscal_operation_line_id, self.env.ref(group_ref)
                )
                self.assertTrue(expected_tax)
                self.assertEqual(line[tax_field], expected_tax)

        # The generated document references the source one
        self.assertIn(
            self.source_document,
            generated.document_related_ids.mapped("document_related_id"),
            "Generated document does not reference the source document",
        )

        # The generated document must not inherit the subsequent config
        # of the source operation (no chained regeneration)
        self.assertFalse(generated.document_subsequent_ids)

        # Generation is idempotent
        self.assertEqual(subsequent._generate_subsequent_document(), generated)

        # Recomputing does not add a second line for the operation performed
        self.source_document._compute_document_subsequent_ids()
        self.assertEqual(self.source_document.document_subsequent_ids, subsequent)

        # A performed subsequent line cannot be deleted
        with self.assertRaises(UserError):
            subsequent.unlink()

    def test_cancel_guard(self):
        """Source cannot be cancelled once the subsequent doc is authorized."""
        self.source_document.action_document_confirm()
        generated = self.source_document.document_subsequent_ids.subsequent_document_id
        generated._change_state(DOCUMENT_STATE_AUTHORIZED)
        with self.assertRaises(UserError):
            self.source_document._document_cancel("cancel test")

    def test_fiscal_user_confirms_the_source(self):
        """A user with only the Fiscal User group generates the subsequent one."""
        groups = self.env.ref("base.group_user") | self.env.ref(
            "l10n_br_fiscal.group_user"
        )
        # rights other installed modules ask for to confirm a document
        for xmlid in ("l10n_br_nfe.group_manager", "account.group_account_invoice"):
            group = self.env.ref(xmlid, raise_if_not_found=False)
            if group:
                groups |= group
        company = self.source_document.company_id
        user = self.env["res.users"].create(
            {
                "name": "Fiscal user",
                "login": "subsequent_fiscal_user",
                "company_id": company.id,
                "company_ids": [Command.set(company.ids)],
                "groups_id": [Command.set(groups.ids)],
            }
        )
        self.assertFalse(user.has_group("l10n_br_fiscal.group_manager"))
        self.env.flush_all()
        self.env.invalidate_all()

        self.source_document.with_user(user).action_document_confirm()

        generated = self.source_document.document_subsequent_ids.subsequent_document_id
        self.assertTrue(generated)
        self.assertIn(
            self.source_document,
            generated.document_related_ids.mapped("document_related_id"),
        )

    def test_error_does_not_undo_the_authorization(self):
        """The authorization of the source survives an error in the generation."""
        self.so_simples_faturamento.generation_situation = DOCUMENT_STATE_AUTHORIZED
        self.source_document.action_document_confirm()
        subsequent = self.source_document.document_subsequent_ids
        self.assertFalse(subsequent.subsequent_document_id)

        with patch.object(
            type(subsequent),
            "_generate_subsequent_document",
            side_effect=UserError("Generation failed"),
        ):
            self.source_document._change_state(DOCUMENT_STATE_AUTHORIZED)

        self.assertEqual(self.source_document.state_edoc, DOCUMENT_STATE_AUTHORIZED)
        self.assertFalse(subsequent.subsequent_document_id)
        self.assertTrue(
            any(
                "Generation failed" in (message.body or "")
                for message in self.source_document.message_ids
            )
        )
