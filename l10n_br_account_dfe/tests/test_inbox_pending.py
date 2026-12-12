# Copyright 2026 Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo.tests.common import TransactionCase, tagged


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
class TestInboxPending(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.ref("l10n_br_base.empresa_lucro_presumido")
        cls.document_type = cls.env.ref("l10n_br_fiscal.document_55")
        cls.partner = cls.env.ref("l10n_br_base.res_partner_cliente1_sp")

    def _key(self):
        return _nfe_access_key("3524015959431500015755001000000091112345678")

    def _fiscal_document(self, company, key, imported=False):
        return self.env["l10n_br_fiscal.document"].create(
            {
                "company_id": company.id,
                "document_type_id": self.document_type.id,
                "partner_id": self.partner.id,
                "document_key": key,
                "imported_document": imported,
            }
        )

    def test_a_pasted_key_stays_to_import_until_the_xml_lands(self):
        key = self._key()
        inbox = self.env["l10n_br_fiscal_dfe.document"].create(
            {
                "access_key": key,
                "company_id": self.company.id,
                "fiscal_type": "nfe",
            }
        )
        shell = self._fiscal_document(self.company, key)
        self.assertFalse(shell.imported_document)
        inbox.invalidate_recordset()
        self.assertFalse(inbox.fiscal_document_id)
        pending = self.env["l10n_br_fiscal_dfe.document"].search(
            [("id", "=", inbox.id), ("fiscal_document_id", "=", False)]
        )
        self.assertEqual(pending, inbox)

        other = self.env.ref("l10n_br_base.empresa_simples_nacional")
        self._fiscal_document(other, key, imported=True)
        inbox.invalidate_recordset()
        self.assertFalse(inbox.fiscal_document_id)

        shell.imported_document = True
        inbox.invalidate_recordset()
        self.assertEqual(inbox.fiscal_document_id, shell)
        linked = self.env["l10n_br_fiscal_dfe.document"].search(
            [("id", "=", inbox.id), ("fiscal_document_id", "=", False)]
        )
        self.assertFalse(linked)

    def test_the_pending_count_ignores_a_pasted_key(self):
        key = _nfe_access_key("3524015959431500015755001000000092112345678")
        inbox = self.env["l10n_br_fiscal_dfe.document"].create(
            {
                "access_key": key,
                "company_id": self.company.id,
                "fiscal_type": "nfe",
            }
        )
        self.env["l10n_br_fiscal_dfe.dfe"].create(
            {
                "dfe_document_id": inbox.id,
                "access_key": key,
                "company_id": self.company.id,
                "fiscal_type": "nfe",
                "document_type_dfe": "complete",
            }
        )
        company = self.env["res.company"].with_company(self.company)
        self.assertEqual(company._dfe_count_pending_imports("nfe"), 1)
        shell = self._fiscal_document(self.company, key)
        self.assertEqual(company._dfe_count_pending_imports("nfe"), 1)
        shell.imported_document = True
        self.assertEqual(company._dfe_count_pending_imports("nfe"), 0)
