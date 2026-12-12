# Copyright 2026 KMEE INFORMATICA LTDA - Luis Felipe Mileo <mileo@kmee.com.br>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo_test_helper import FakeModelLoader

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestDocumentLineMixinOperation(TransactionCase, FakeModelLoader):
    """The fiscal operation of a line comes from its parent document when the
    model declares ``_fiscal_operation_parent_field``."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.loader = FakeModelLoader(cls.env, cls.__module__)
        # Load only the fake models. Under the name of this module, the loader
        # would build again every model of l10n_br_fiscal on top of the modules
        # that extend them (l10n_br_account, l10n_br_cte...) and break them.
        cls.loader._module_name = "l10n_br_fiscal_test_fake_models"
        cls.loader.backup_registry()
        cls.addClassCleanup(cls.loader.restore_registry)

        from .fake_models import FiscalTestDocument, FiscalTestFreeLine, FiscalTestLine

        cls.loader.update_registry(
            (FiscalTestDocument, FiscalTestLine, FiscalTestFreeLine)
        )
        # TransactionCase.setUpClass took the snapshot of the model attributes
        # that check_attrs compares after every test, before the fake models
        # existed: take it again now that they are loaded.
        default_attrs = cls.attrs_before["base"]
        for model in cls.registry.values():
            cls.attrs_before.setdefault(model._name, set(default_attrs)).update(
                vars(model)
            )

        cls.company = cls.env.ref("l10n_br_base.empresa_lucro_presumido")
        cls.env.user.company_ids |= cls.company
        cls.env.user.company_id = cls.company
        cls.partner = cls.env.ref("l10n_br_base.res_partner_cliente1_sp")
        cls.product = cls.env.ref("product.product_product_6")
        cls.sale = cls.env.ref("l10n_br_fiscal.fo_venda")
        cls.bonus = cls.env.ref("l10n_br_fiscal.fo_bonificacao")
        cls.Doc = cls.env["l10n_br_fiscal.test.doc"]
        cls.Line = cls.env["l10n_br_fiscal.test.line"]
        cls.FreeLine = cls.env["l10n_br_fiscal.test.free.line"]

    def _line_vals(self, doc, **kwargs):
        vals = {
            "doc_id": doc.id,
            "company_id": self.company.id,
            "partner_id": self.partner.id,
            "product_id": self.product.id,
            "quantity": 1.0,
            "price_unit": 100.0,
        }
        vals.update(kwargs)
        return vals

    def test_dependency_is_declared_once_in_the_mixin(self):
        line_field = self.Line._fields["fiscal_operation_id"]
        depends = self.registry.field_depends[line_field]
        self.assertEqual(list(depends), ["doc_id.fiscal_operation_id"])
        free_field = self.FreeLine._fields["fiscal_operation_id"]
        self.assertFalse(list(self.registry.field_depends[free_field]))

    def test_line_created_without_operation(self):
        doc = self.Doc.create({"fiscal_operation_id": self.sale.id})
        line = self.Line.create(self._line_vals(doc))
        self.assertEqual(line.fiscal_operation_id, self.sale)
        # the operation line, and so the CFOP and the taxes, follow
        self.assertTrue(line.fiscal_operation_line_id)
        self.assertEqual(line.fiscal_operation_line_id.fiscal_operation_id, self.sale)

    def test_line_created_with_the_document(self):
        doc = self.Doc.create(
            {
                "fiscal_operation_id": self.sale.id,
                "line_ids": [(0, 0, self._line_vals(self.Doc))],
            }
        )
        self.assertEqual(doc.line_ids.fiscal_operation_id, self.sale)

    def test_operation_given_on_the_line_is_kept(self):
        doc = self.Doc.create({"fiscal_operation_id": self.sale.id})
        line = self.Line.create(self._line_vals(doc, fiscal_operation_id=self.bonus.id))
        self.assertEqual(line.fiscal_operation_id, self.bonus)

    def test_document_gets_its_operation_after_the_line(self):
        doc = self.Doc.create({})
        line = self.Line.create(self._line_vals(doc))
        self.assertFalse(line.fiscal_operation_id)
        doc.fiscal_operation_id = self.sale
        self.assertEqual(line.fiscal_operation_id, self.sale)
        self.assertTrue(line.fiscal_operation_line_id)

    def test_document_changes_its_operation(self):
        """A line that already has an operation keeps it."""
        doc = self.Doc.create({"fiscal_operation_id": self.sale.id})
        line = self.Line.create(self._line_vals(doc))
        bonus_line = self.Line.create(
            self._line_vals(doc, fiscal_operation_id=self.bonus.id)
        )
        doc.fiscal_operation_id = self.bonus
        self.assertEqual(line.fiscal_operation_id, self.sale)
        self.assertEqual(bonus_line.fiscal_operation_id, self.bonus)

    def test_document_loses_its_operation(self):
        """A document without operation does not change its lines."""
        doc = self.Doc.create({"fiscal_operation_id": self.sale.id})
        line = self.Line.create(self._line_vals(doc))
        bonus_line = self.Line.create(
            self._line_vals(doc, fiscal_operation_id=self.bonus.id)
        )
        operation_line = line.fiscal_operation_line_id
        doc.fiscal_operation_id = False
        self.assertEqual(line.fiscal_operation_id, self.sale)
        self.assertEqual(line.fiscal_operation_line_id, operation_line)
        self.assertEqual(bonus_line.fiscal_operation_id, self.bonus)

    def test_empty_operation_given_on_create(self):
        """An empty operation in the values (copy of a line without operation,
        values prepared from another line) does not block the one of the
        document."""
        doc = self.Doc.create({"fiscal_operation_id": self.sale.id})
        line = self.Line.create(self._line_vals(doc, fiscal_operation_id=False))
        self.assertEqual(line.fiscal_operation_id, self.sale)

    def test_line_that_is_not_a_fiscal_item(self):
        """Lines left out by _get_lines_with_parent_fiscal_operation do not get
        the operation of the document."""
        doc = self.Doc.create({"fiscal_operation_id": self.sale.id})
        note = self.Line.create(self._line_vals(doc, is_note=True))
        self.assertFalse(note.fiscal_operation_id)
        doc.fiscal_operation_id = self.bonus
        self.assertFalse(note.fiscal_operation_id)

    def test_operation_given_on_a_line_of_a_document_without_operation(self):
        doc = self.Doc.create({})
        line = self.Line.create(self._line_vals(doc, fiscal_operation_id=self.bonus.id))
        self.assertEqual(line.fiscal_operation_id, self.bonus)

    def test_line_without_document(self):
        """A line not linked to a document yet keeps what it was given."""
        line = self.Line.create(
            self._line_vals(self.Doc, fiscal_operation_id=self.bonus.id)
        )
        self.assertFalse(line.doc_id)
        self.assertEqual(line.fiscal_operation_id, self.bonus)
        self.assertFalse(
            self.Line.create(self._line_vals(self.Doc)).fiscal_operation_id
        )

    def test_line_moved_to_another_document(self):
        doc = self.Doc.create({})
        line = self.Line.create(self._line_vals(doc))
        other = self.Doc.create({"fiscal_operation_id": self.sale.id})
        line.doc_id = other
        self.assertEqual(line.fiscal_operation_id, self.sale)

    def test_copy_of_the_document(self):
        doc = self.Doc.create(
            {
                "fiscal_operation_id": self.sale.id,
                "line_ids": [
                    (0, 0, self._line_vals(self.Doc)),
                    (
                        0,
                        0,
                        self._line_vals(self.Doc, fiscal_operation_id=self.bonus.id),
                    ),
                ],
            }
        )
        new_doc = doc.copy()
        self.assertEqual(
            new_doc.line_ids.mapped("fiscal_operation_id"), self.sale | self.bonus
        )

    def test_copy_of_a_line_without_operation(self):
        """A line without operation (older data) gets the one of the document
        it is copied to."""
        doc = self.Doc.create({"fiscal_operation_id": self.sale.id})
        line = self.Line.create(self._line_vals(doc))
        line.fiscal_operation_id = False
        new_line = line.copy()
        self.assertEqual(new_line.fiscal_operation_id, self.sale)
        other = self.Doc.create({"fiscal_operation_id": self.bonus.id})
        self.assertEqual(
            line.copy({"doc_id": other.id}).fiscal_operation_id, self.bonus
        )

    def test_model_without_parent_field(self):
        """Nothing changes for a model that does not declare its parent."""
        doc = self.Doc.create({"fiscal_operation_id": self.sale.id})
        line = self.FreeLine.create(self._line_vals(doc))
        self.assertFalse(line.fiscal_operation_id)
        self.assertFalse(line.copy().fiscal_operation_id)
        line.fiscal_operation_id = self.bonus
        doc.fiscal_operation_id = self.bonus
        self.assertEqual(line.fiscal_operation_id, self.bonus)
