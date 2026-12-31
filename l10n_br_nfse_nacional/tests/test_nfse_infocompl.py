# Copyright 2026 KMEE INFORMATICA LTDA
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from lxml import etree
from nfelib.nfse.bindings.v1_0.dps_v1_01 import Dps

from odoo.tests.common import TransactionCase, tagged

from odoo.addons.l10n_br_nfse_nacional.constants.nfse_nacional import (
    PROVEDOR_NFSE_NACIONAL,
)
from odoo.addons.l10n_br_nfse_nacional.models.document import clean_info_compl

NS = {"n": "http://www.sped.fazenda.gov.br/nfse"}
XINFCOMP = "./n:infDPS/n:serv/n:infoCompl/n:xInfComp"


def _xinfcomp(xml):
    found = etree.fromstring(xml.encode()).find(XINFCOMP, NS)
    return None if found is None else found.text


@tagged("post_install", "-at_install")
class TestNfseInfoCompl(TransactionCase):
    """Document level additional data goes to serv/infoCompl/xInfComp."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.document = cls.env.ref(
            "l10n_br_nfse_nacional.demo_nfse_lc", raise_if_not_found=False
        )
        if cls.document:
            cls.document.company_id.write(
                {
                    "processador_edoc": "oca",
                    "provedor_nfse": PROVEDOR_NFSE_NACIONAL,
                }
            )

    def setUp(self):
        super().setUp()
        self.assertTrue(
            self.document, "l10n_br_nfse_nacional demo data is not installed"
        )
        self.document.write(
            {"fiscal_additional_data": False, "customer_additional_data": False}
        )

    def _xml(self):
        return self.document._serialize([])[0].to_xml()

    def test_without_additional_data_the_group_is_absent(self):
        self.assertIsNone(_xinfcomp(self._xml()))

    def test_both_texts_are_joined(self):
        self.document.write(
            {
                "fiscal_additional_data": "FISCAL TEXT",
                "customer_additional_data": "CUSTOMER TEXT",
            }
        )
        self.assertEqual(_xinfcomp(self._xml()), "FISCAL TEXT - CUSTOMER TEXT")

    def test_only_the_customer_text(self):
        self.document.customer_additional_data = "CUSTOMER TEXT"
        self.assertEqual(_xinfcomp(self._xml()), "CUSTOMER TEXT")

    def test_line_breaks_become_spaces_and_the_xml_validates(self):
        self.document.customer_additional_data = "LINE 1\n\nLINE 2\r\n\tLINE 3 \n"
        xml = self._xml()
        self.assertEqual(_xinfcomp(xml), "LINE 1 LINE 2 LINE 3")
        self.assertEqual(Dps.schema_validation(xml), [])

    def test_lookalikes_are_transliterated_and_the_rest_is_dropped(self):
        self.assertEqual(clean_info_compl("A–B—C “D” ‘E’ ção"), "A-B-C \"D\" 'E' ção")
        self.assertEqual(clean_info_compl("Ā… ✓X"), "A... X")
        self.assertEqual(clean_info_compl("\x00\x7f\x85 X"), "X")
        self.assertEqual(clean_info_compl(False), "")

    def test_only_unsupported_characters_leave_the_group_out(self):
        self.document.customer_additional_data = "✓ ✗"
        self.assertIsNone(_xinfcomp(self._xml()))

    def test_the_text_is_cut_at_the_schema_limit(self):
        self.document.customer_additional_data = "X" * 2100
        self.assertEqual(len(_xinfcomp(self._xml())), 2000)

    def test_a_single_character_is_valid_and_exported(self):
        # TSString accepts one printable character: [!-ÿ]{1}[ -ÿ]{0,}[!-ÿ]{1}|[!-ÿ]{1}
        self.document.customer_additional_data = "X"
        xml = self._xml()
        self.assertEqual(_xinfcomp(xml), "X")
        self.assertEqual(Dps.schema_validation(xml), [])

    def test_a_text_that_becomes_one_character_is_valid(self):
        self.document.customer_additional_data = " ✓ X ✗\n"
        xml = self._xml()
        self.assertEqual(_xinfcomp(xml), "X")
        self.assertEqual(Dps.schema_validation(xml), [])

    def test_a_single_unsupported_character_leaves_the_group_out(self):
        self.document.customer_additional_data = "✓"
        self.assertIsNone(_xinfcomp(self._xml()))
