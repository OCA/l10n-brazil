# Copyright (C) 2026  Renato Lima - Akretion <renato.lima@akretion.com.br>
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from unittest import SkipTest

from odoo.tests import TransactionCase, tagged

FCI_CODE = "B01F70AF-10BF-4B1F-848C-65FF57F616FE"
NEWER_FCI_CODE = "D1B1EAD4-5AEF-4648-A5E3-A5EB391B19BB"


@tagged("post_install", "-at_install")
class TestNFeFCI(TransactionCase):
    """FCI control number in the NF-e field nFCI (group I07).

    This module does not depend on l10n_br_nfe: the tests run only when it
    is installed.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if "nfe.40.det" not in cls.env:
            raise SkipTest("The module l10n_br_nfe is not installed.")
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.env.ref("base.main_company")
        cls.partner = cls.env["res.partner"].create(
            {
                "name": "FCI Customer",
                "is_company": True,
                "vat": "65910976000147",
            }
        )
        # the FCI refuses the NCM 0000.00.00 that other modules (e.g.
        # l10n_br_stock_account) set by default on the products
        ncm = cls.env["l10n_br_fiscal.ncm"].search(
            [("code", "=", "8407.34.90")], limit=1
        ) or cls.env["l10n_br_fiscal.ncm"].create(
            {"code": "8407.34.90", "name": "Motores de pistão alternativo"}
        )
        cls.product = cls.env["product.product"].create(
            {
                "name": "FCI Product",
                "default_code": "FCI001",
                "list_price": 100.0,
                "icms_origin": "3",
                "ncm_id": ncm.id,
            }
        )
        cls.fci_file = cls.env["l10n_br_fiscal.fci.file"].create(
            {
                "company_id": cls.company.id,
                "date": "2026-01-01 10:00:00",
                "fci_ids": [
                    (
                        0,
                        0,
                        {
                            "product_id": cls.product.id,
                            "uom_code": "unid",
                            "amount_interstate": 100.0,
                            "amount_imported": 50.0,
                        },
                    )
                ],
            }
        )
        cls.fci = cls.fci_file.fci_ids
        cls.fci.fci_code = FCI_CODE
        cls.document = cls.env["l10n_br_fiscal.document"].create(
            {
                "company_id": cls.company.id,
                "partner_id": cls.partner.id,
                "fiscal_operation_type": "out",
                "fiscal_operation_id": cls.env.ref("l10n_br_fiscal.fo_venda").id,
                "document_type_id": cls.env.ref("l10n_br_fiscal.document_55").id,
            }
        )

    def _export_nfci(self, **values):
        """Create a line of the product and return its exported nFCI."""
        line = self.env["l10n_br_fiscal.document.line"].create(
            {
                "document_id": self.document.id,
                "product_id": self.product.id,
                "icms_cst_id": self.env.ref("l10n_br_fiscal.cst_icms_00").id,
                # the PIS/COFINS groups cannot be exported without CST
                "pis_cst_id": self.env.ref("l10n_br_fiscal.cst_pis_08").id,
                "cofins_cst_id": self.env.ref("l10n_br_fiscal.cst_cofins_08").id,
                "quantity": 1.0,
                "price_unit": 100.0,
                **values,
            }
        )
        det = line._build_binding(
            spec_schema="nfe", spec_version="40", class_name="nfe.40.det"
        )
        return det.prod.nFCI

    def test_export_nfci(self):
        """The FCI control number of the product is exported in nFCI."""
        self.assertEqual(self._export_nfci(), FCI_CODE)

    def test_export_nfci_origins(self):
        """Only the national goods with import content carry nFCI."""
        for origin, expected in (
            ("0", None),
            ("1", None),
            ("2", None),
            ("3", FCI_CODE),
            ("4", None),
            ("5", FCI_CODE),
            ("6", None),
            ("7", None),
            ("8", FCI_CODE),
        ):
            # the origin comes from the product: changing it in the line
            # would recompute its taxes
            self.product.icms_origin = origin
            self.assertEqual(self._export_nfci(), expected, f"origin {origin}")

    def test_export_nfci_latest(self):
        """The number of the most recent FCI file is exported."""
        newer = self.fci_file.copy({"date": "2026-02-01 10:00:00"})
        newer.fci_ids.fci_code = NEWER_FCI_CODE
        self.assertEqual(self._export_nfci(), NEWER_FCI_CODE)

    def test_export_nfci_without_control_number(self):
        """A FCI not yet returned by the tax administration is ignored."""
        self.fci.fci_code = False
        self.assertIsNone(self._export_nfci())

    def test_export_nfci_other_company(self):
        """The FCI of another company is ignored."""
        self.fci_file.company_id = self.env["res.company"].create(
            {"name": "FCI Other Company"}
        )
        self.assertIsNone(self._export_nfci())

    def test_export_nfci_of_the_line(self):
        """A number already in the line (e.g. of an imported NF-e) is kept."""
        self.assertEqual(self._export_nfci(nfe40_nFCI=NEWER_FCI_CODE), NEWER_FCI_CODE)
