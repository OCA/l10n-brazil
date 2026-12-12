# Copyright 2026 Akretion - Raphaël Valyi <raphael.valyi@akretion.com>
# Copyright 2026 KMEE INFORMATICA LTDA
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import re

from odoo.exceptions import UserError
from odoo.tests import tagged

from .test_nfse_serialize import TestNfseSerialize


@tagged("post_install", "-at_install")
class TestNfseExportLC(TestNfseSerialize):
    @classmethod
    def setUpClass(cls):
        nfse_list = [
            {
                "record_ref": "l10n_br_nfse_nacional.demo_nfse_lc",
                "xml_file": "dps-regime-normal.xml",
            }
        ]
        super().setUpClass(nfse_list)

    def _xml(self):
        """Serializing the document is what declares its service."""
        return self.nfse_list[0]["nfse"]._serialize([])[0].to_xml()

    def test_serialize_xml(self):
        for nfse_data in self.nfse_list:
            diff = self.serialize_xml(nfse_data)
            self.assertEqual(len(diff), 0, diff)

    def test_tot_trib_uses_percent_group(self):
        """Outside Simples Nacional the burden goes in pTotTrib, never indTotTrib.

        Informing indTotTrib or pTotTribSN is what the national environment
        rejects with E0713.
        """
        xml = self._xml()
        self.assertIn("<pTotTrib>", xml)
        self.assertNotIn("<pTotTribSN>", xml)
        self.assertNotIn("<indTotTrib>", xml)
        self.assertNotIn("<vTotTrib", xml)

    def test_dps_key_is_composed_from_the_document(self):
        """The DPS key is composed by the module, never typed by hand.

        Without it the Id of infDPS comes out empty, the reference of the
        signature points to nothing and the DPS is refused by the schema.
        """
        nfse = self.nfse_list[0]["nfse"]
        nfse.document_serie = "00007"
        nfse.document_number = "2"
        nfse.document_key = False
        nfse._nfse_nacional_generate_key()
        self.assertEqual(len(nfse.document_key), 42)
        self.assertTrue(nfse.document_key.endswith("2".zfill(15)))
        self.assertEqual(nfse.nfse10_Id, f"DPS{nfse.document_key}")

    def test_send_refuses_an_invalid_xml_out_loud(self):
        """A pending schema error must stop the send with a message.

        Skipping in silence left the user pressing Send with nothing happening:
        no state change, no message in the chatter, no error on screen.
        """
        nfse = self.nfse_list[0]["nfse"]
        nfse.xml_error_message = "erro de esquema deixado de proposito"
        with self.assertRaises(UserError):
            nfse._eletronic_document_send()

    def test_paliq_stays_out_of_trib_mun(self):
        """pAliq is never exported, even with an ISSQN rate on the line.

        The ADN takes the rate from the municipal parameters and refuses an
        informed rate in cases such as E0625.
        """
        self.nfse_list[0]["nfse"].fiscal_line_ids.issqn_percent = 2.5
        xml = self._xml()
        self.assertIn("<tribMun>", xml)
        # <pAliq> itself: <pAliqPis> and <pAliqCofins> are tributacaoFederal
        self.assertIsNone(re.search(r"<pAliq[ >/]", xml))

    def test_empty_groups_are_still_declared(self):
        """The DPS declares tribFed even when it holds no value.

        tribFed is optional in the leiaute, so a stacking algorithm that
        prunes empty groups drops it: the DPS then differs from the one the
        ADN produces, and installing l10n_br_nfe next to this module used to
        be enough to trigger it because both stack on the same
        l10n_br_fiscal.document model.
        """
        xml = self._xml()
        self.assertIn("<tribFed>", xml)
        self.assertIn("<piscofins>", xml)

    def test_discount_group_goes_out_with_a_discount_only(self):
        # without a discount it is absent from dps-regime-normal.xml, and both
        # discounts are in dps-simples.xml: here only the conditional one
        self.nfse_list[0]["nfse"].fiscal_line_ids.write(
            {"discount_value": 0.0, "issqn_desc_cond_amount": 7.5}
        )
        self.assertIn("<vDescCond>7.50</vDescCond>", self._xml())

    def test_service_description_is_the_line_composed_text(self):
        nfse = self.nfse_list[0]["nfse"]
        line = nfse.fiscal_line_ids
        line.write({"name": "SERVICO", "additional_data": "BOLETIM 057771"})
        nfse._prepare_nfse10_service()
        self.assertEqual(nfse.nfse10_xDescServ, "BOLETIM 057771")
        line.additional_data = "x" * 2500
        nfse._prepare_nfse10_service()
        self.assertEqual(len(nfse.nfse10_xDescServ), 2000)
        line.additional_data = "   "
        nfse._prepare_nfse10_service()
        self.assertEqual(nfse.nfse10_xDescServ, "SERVICO")

    def test_service_city_is_the_taker_city(self):
        """cLocPrestacao follows the taker, not the ISSQN taxable event."""
        nfse = self.nfse_list[0]["nfse"]
        line = nfse.fiscal_line_ids
        elsewhere = self.env["res.city"].search(
            [("id", "!=", nfse.company_id.city_id.id), ("ibge_code", "!=", False)],
            limit=1,
        )
        line.partner_id.city_id = elsewhere
        self.assertEqual(line.issqn_service_city_id, elsewhere)
        self.assertIn(f"<cLocPrestacao>{elsewhere.ibge_code}<", self._xml())
        line.partner_id.city_id = False
        self.assertEqual(line.issqn_service_city_id, line.issqn_fg_city_id)

    def test_dhemi_matches_local_timezone(self):
        nfse = self.nfse_list[0]["nfse"]
        self.assertEqual(nfse.nfse10_dhEmi, "2023-09-09T09:42:06-03:00")
