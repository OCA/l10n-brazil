# @ 2020 KMEE INFORMATICA LTDA - www.kmee.com.br -
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).
import logging

from odoo.tests import tagged

from .test_nfe_serialize import TestNFeExport

_logger = logging.getLogger(__name__)


@tagged("post_install", "-at_install")
class TestNFeExportLC(TestNFeExport):
    @classmethod
    def setUpClass(cls):
        nfe_list = [
            {
                "record_ref": "l10n_br_nfe.demo_nfe_natural_icms_18_red_51_11",
                "xml_file": "NFe35200159594315000157550010000000022062777169.xml",
            },
            {
                "record_ref": "l10n_br_nfe.demo_nfe_natural_icms_7_resale",
                "xml_file": "NFe35200159594315000157550010000000032062777166.xml",
            },
        ]
        super().setUpClass(nfe_list)

    @classmethod
    def prepare_test_nfe(cls, nfe):
        # the Odoo 19 demo data gives a barcode to the Flipover product; the
        # expected XML files were generated without it (cEAN SEM GTIN)
        nfe.fiscal_line_ids.product_id.barcode = False
        # with the demo data these partners are created before l10n_br_fiscal
        # adds ind_ie_dest, so they keep the column default "1" that the
        # expected XML files carry; created later it would be computed as "9".
        # The stored ind_final of the document and of the lines does not
        # recompute on a partner attribute write (no depends on it), so the
        # demo values are written explicitly.
        nfe.partner_id.ind_ie_dest = "1"
        nfe.ind_final = "0"
        nfe.fiscal_line_ids.ind_final = "0"
        return super().prepare_test_nfe(nfe)

    def test_serialize_xml(self):
        for nfe_data in self.nfe_list:
            diff = self.serialize_xml(nfe_data)
            _logger.info(f"Diff with expected XML (if any): {diff}")
            assert len(diff) == 0
