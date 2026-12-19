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

    def _base_method(self, model_name, module_suffix, method_name):
        """Function the accounting bridge replaces on the inbox model."""
        for klass in type(self.env[model_name]).__mro__:
            if klass.__module__.endswith(module_suffix):
                return klass.__dict__[method_name]
        raise AssertionError(method_name)

    def test_a_missing_key_or_company_does_not_reuse_a_document(self):
        key = self._key()
        other = self.env.ref("l10n_br_base.empresa_simples_nacional")
        self._fiscal_document(other, key, imported=True)
        wizard = self.env["l10n_br_fiscal.document.import.wizard"].create(
            {"company_id": self.company.id}
        )
        wizard._find_existing_document()
        self.assertFalse(wizard.document_id)

        wizard.document_key = " ".join((key[:4], key[4:]))
        wizard.company_id = False
        wizard._find_existing_document()
        self.assertFalse(wizard.document_id)

        wizard.company_id = self.company
        wizard._find_existing_document()
        self.assertFalse(wizard.document_id)
        shell = self._fiscal_document(self.company, key, imported=True)
        wizard._find_existing_document()
        self.assertEqual(wizard.document_id, shell)

    def _company_key_domain(self, company, keys):
        return ["&", ("company_id", "=", company.id), ("access_key", "in", keys)]

    def test_search_by_document_uses_only_imported_keys(self):
        key = self._key()
        inbox = self.env["l10n_br_fiscal_dfe.document"].create(
            {
                "access_key": key,
                "company_id": self.company.id,
                "fiscal_type": "nfe",
            }
        )
        shell = self._fiscal_document(self.company, key)
        model = inbox
        # Not imported yet: a positive search must match no row. An empty
        # domain would match every row. A negative search keeps the rows.
        missing = [("id", "=", 0)]
        self.assertEqual(
            model._search_fiscal_document_id("in", [False, shell.id]), missing
        )
        self.assertEqual(model._search_fiscal_document_id("=", shell.id), missing)
        self.assertEqual(model._search_fiscal_document_id("!=", shell.id), [])
        self.assertEqual(model._search_fiscal_document_id("not in", [shell.id]), [])
        self.assertFalse(
            model.search([("id", "=", inbox.id), ("fiscal_document_id", "=", shell.id)])
        )
        self.assertFalse(
            model.search(
                [("id", "=", inbox.id), ("fiscal_document_id", "in", [shell.id])]
            )
        )
        self.assertEqual(
            model.search(
                [("id", "=", inbox.id), ("fiscal_document_id", "!=", shell.id)]
            ),
            inbox,
        )
        self.assertEqual(
            model.search(
                [
                    ("id", "=", inbox.id),
                    ("fiscal_document_id", "not in", [shell.id]),
                ]
            ),
            inbox,
        )
        shell.imported_document = True
        matched = self._company_key_domain(self.company, [key])
        self.assertEqual(model._search_fiscal_document_id("=", shell.id), matched)
        self.assertEqual(model._search_fiscal_document_id("in", [shell.id]), matched)
        self.assertEqual(
            model._search_fiscal_document_id("!=", shell.id), ["!"] + matched
        )
        self.assertEqual(
            model._search_fiscal_document_id("not in", [False, shell.id]),
            ["!"] + matched,
        )
        self.assertIs(model._search_fiscal_document_id("like", key), NotImplemented)
        pending = self.env["l10n_br_fiscal_dfe.document"].search(
            [("id", "=", inbox.id), ("fiscal_document_id", "!=", False)]
        )
        self.assertEqual(pending, inbox)

    def test_a_document_search_keeps_the_company_of_the_key(self):
        """The same access key in two companies must not cross the rows."""
        key = self._key()
        other = self.env.ref("l10n_br_base.empresa_simples_nacional")
        self.env.user.company_ids |= self.company | other
        rows = {}
        for company in (self.company, other):
            rows[company.id] = self.env["l10n_br_fiscal_dfe.document"].create(
                {
                    "access_key": key,
                    "company_id": company.id,
                    "fiscal_type": "nfe",
                }
            )
        own = rows[self.company.id]
        foreign = rows[other.id]
        document = self._fiscal_document(self.company, key, imported=True)
        self._fiscal_document(other, key, imported=True)
        model = self.env["l10n_br_fiscal_dfe.document"]

        for operator, value in (("=", document.id), ("in", [document.id])):
            found = model.search(
                [
                    ("id", "in", (own | foreign).ids),
                    ("fiscal_document_id", operator, value),
                ]
            )
            self.assertEqual(found, own, operator)

        for operator, value in (("!=", document.id), ("not in", [document.id])):
            found = model.search(
                [
                    ("id", "in", (own | foreign).ids),
                    ("fiscal_document_id", operator, value),
                ]
            )
            self.assertEqual(found, foreign, operator)

    def test_a_preliminary_document_does_not_match_every_inbox_row(self):
        """A positive search by a document that is not imported matches nothing."""
        rows = self.env["l10n_br_fiscal_dfe.document"]
        for index, body in enumerate(
            (
                "3524015959431500015755001000000094112345678",
                "3524015959431500015755001000000095112345678",
                "3524015959431500015755001000000096112345678",
            )
        ):
            key = _nfe_access_key(body)
            inbox = self.env["l10n_br_fiscal_dfe.document"].create(
                {
                    "access_key": key,
                    "company_id": self.company.id,
                    "fiscal_type": "nfe",
                }
            )
            rows |= inbox
            if index < 2:
                self._fiscal_document(self.company, key, imported=True)
        preliminary = self._fiscal_document(
            self.company,
            _nfe_access_key("3524015959431500015755001000000097112345678"),
        )
        model = self.env["l10n_br_fiscal_dfe.document"]
        scope = [("id", "in", rows.ids)]
        for operator, value in (
            ("=", preliminary.id),
            ("in", [preliminary.id]),
        ):
            found = model.search(scope + [("fiscal_document_id", operator, value)])
            self.assertFalse(found, operator)
        for operator, value in (
            ("!=", preliminary.id),
            ("not in", [preliminary.id]),
        ):
            found = model.search(scope + [("fiscal_document_id", operator, value)])
            self.assertEqual(found, rows, operator)

    def test_an_empty_import_set_leaves_every_row_pending(self):
        imported = self.env["l10n_br_fiscal.document"].search(
            [("imported_document", "=", True)]
        )
        imported.write({"imported_document": False})
        model = self.env["l10n_br_fiscal_dfe.document"]
        self.assertEqual(
            model._domain_matching_imported_documents(),
            [("id", "=", 0)],
        )
        self.assertEqual(model._search_fiscal_document_id("=", False), [])
        self.assertEqual(
            model._search_fiscal_document_id("!=", False),
            [("id", "=", 0)],
        )

    def test_the_base_inbox_still_links_a_typed_key(self):
        key = _nfe_access_key("3524015959431500015755001000000093112345678")
        inbox = self.env["l10n_br_fiscal_dfe.document"].create(
            {
                "access_key": key,
                "company_id": self.company.id,
                "fiscal_type": "nfe",
            }
        )
        shell = self._fiscal_document(self.company, key)
        other = self.env.ref("l10n_br_base.empresa_simples_nacional")
        foreign = self._fiscal_document(other, key)
        match = self._base_method(
            "l10n_br_fiscal_dfe.document",
            "l10n_br_fiscal_dfe.models.dfe_document",
            "_match_fiscal_document",
        )
        search = self._base_method(
            "l10n_br_fiscal_dfe.document",
            "l10n_br_fiscal_dfe.models.dfe_document",
            "_search_fiscal_document_id",
        )
        self.assertEqual(match(inbox, shell), shell)
        self.assertEqual(match(inbox, foreign), foreign)
        self.assertFalse(inbox._match_fiscal_document(shell | foreign))
        self.assertIn(
            ("access_key", "not in"),
            [item[:2] for item in search(inbox, "=", False)],
        )
        self.assertEqual(
            search(inbox, "=", shell.id),
            [("access_key", "in", [key])],
        )
        self.assertEqual(
            search(inbox, "in", [False, shell.id]),
            [("access_key", "in", [key])],
        )
        self.assertEqual(
            search(inbox, "!=", shell.id),
            [("access_key", "not in", [key])],
        )
        self.assertEqual(
            search(inbox, "not in", [shell.id]),
            [("access_key", "not in", [key])],
        )
        self.assertIs(search(inbox, "like", key), NotImplemented)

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
        count = self._base_method(
            "res.company",
            "l10n_br_fiscal_dfe.models.res_company",
            "_dfe_count_pending_imports",
        )
        self.assertEqual(company._dfe_count_pending_imports("nfe"), 1)
        self.assertEqual(count(company, "nfe"), 0)
        self.assertEqual(count(company, "not-a-type"), 0)
