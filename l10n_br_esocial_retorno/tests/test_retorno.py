# Copyright 2026 Akretion - Raphaël Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""The totalizers come inside the return, they are not transmitted."""

import base64

from odoo.tests import TransactionCase, tagged

RETURN = b"""<?xml version="1.0" encoding="utf-8"?>
<eSocial xmlns="http://www.esocial.gov.br/schema/lote/eventos/envio/retornoProcessamento/v1_3_0">
  <retornoProcessamentoLoteEventos>
    <retornoEventos>
      <evento Id="ID1122233300018120261101000000001">
        <retornoEvento>
          <tot tipo="S-5001">
            <perApur>2026-11</perApur>
            <nrRecibo>1.2.0000000000000000001</nrRecibo>
            <ideEstab><tpInsc>1</tpInsc><nrInsc>11222333</nrInsc></ideEstab>
            <vlrCpSeg>1234.56</vlrCpSeg>
            <vlrDescSeg>987.65</vlrDescSeg>
          </tot>
          <tot tipo="S-5011">
            <perApur>2026-11</perApur>
            <vlrCpSeg>5000.00</vlrCpSeg>
          </tot>
        </retornoEvento>
      </evento>
    </retornoEventos>
  </retornoProcessamentoLoteEventos>
</eSocial>
"""


@tagged("post_install", "-at_install")
class TestRetorno(TransactionCase):
    def _lote(self):
        lote = self.env["l10n_br_esocial.lote"].create(
            {"company_id": self.env.company.id}
        )
        lote.write({"return_xml": base64.b64encode(RETURN)})
        return lote

    def test_the_totalizers_of_one_return_are_stored(self):
        lote = self._lote()
        lote._parse_totalizadores()
        self.assertEqual(
            sorted(lote.totalizador_ids.mapped("tipo")), ["S-5001", "S-5011"]
        )

    def test_a_totalizer_keeps_the_fragment_and_the_sum_of_the_values(self):
        lote = self._lote()
        lote._parse_totalizadores()
        s5001 = lote.totalizador_ids.filtered(lambda t: t.tipo == "S-5001")
        self.assertEqual(s5001.per_apur, "2026-11")
        self.assertEqual(s5001.nr_recibo, "1.2.0000000000000000001")
        self.assertEqual(s5001.nr_insc, "11222333")
        # a CPF or a code is numeric too: only the vlr* elements are summed
        self.assertAlmostEqual(s5001.total, 1234.56 + 987.65, places=2)
        self.assertIn("vlrCpSeg", s5001.payload)

    def test_parsing_twice_does_not_duplicate(self):
        lote = self._lote()
        lote._parse_totalizadores()
        lote._parse_totalizadores()
        self.assertEqual(len(lote.totalizador_ids), 2)
