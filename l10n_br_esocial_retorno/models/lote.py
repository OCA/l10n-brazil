# Copyright 2026 Akretion - Raphaël Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""Keep the totalizers that come inside the return of a lote."""

import base64
import re

from lxml import etree

from odoo import _, fields, models

from .totalizador import TOTALIZADORES

TOT_TYPES = dict(TOTALIZADORES)

# the fragment carries the numbers inside elements whose names are the
# leiaute's own (vlrCpSeg, vlrDescSeg, vlrCsSusp...): any leaf that looks like an
# amount is summed, which is what a quick "does this match the payroll?" needs
_AMOUNT = re.compile(r"^-?\d+([.,]\d+)?$")


class EsocialLote(models.Model):
    _inherit = "l10n_br_esocial.lote"

    totalizador_ids = fields.One2many(
        "l10n_br_esocial.totalizador", "lote_id", string="Totalizadores"
    )

    def action_consult(self):
        result = super().action_consult()
        self._parse_totalizadores()
        return result

    def _parse_totalizadores(self):
        """Extract every ``<tot tipo="S-XXXX">`` of the stored return."""
        for lote in self:
            if not lote.return_xml:
                continue
            try:
                root = etree.fromstring(base64.b64decode(lote.return_xml))
            except etree.XMLSyntaxError:
                lote.message_post(
                    body=_("Retorno ilegível: os totalizadores não foram extraídos.")
                )
                continue
            lote.totalizador_ids.unlink()
            values = lote._totalizador_values(root)
            if values:
                lote.write({"totalizador_ids": [(0, 0, value) for value in values]})

    def _totalizador_values(self, root):
        self.ensure_one()
        values = []
        for node in root.iter():
            if etree.QName(node).localname != "tot":
                continue
            tipo = node.get("tipo")
            if tipo not in TOT_TYPES:
                continue
            fragment = etree.tostring(node, encoding="unicode")
            # only the elements the leiaute names as values: a CPF or a code is
            # numeric too, and summing those would give a meaningless number
            amounts = []
            for element in node.iter():
                text = (element.text or "").strip()
                if not etree.QName(element).localname.lower().startswith("vlr"):
                    continue
                if _AMOUNT.match(text):
                    amounts.append(self._to_float(text))
            values.append(
                {
                    "company_id": self.company_id.id,
                    "tipo": tipo,
                    "per_apur": self._first_text(node, ("perApur", "perRef")),
                    "nr_recibo": self._first_text(node, ("nrRecibo",)),
                    "tp_insc": self._first_text(node, ("tpInsc",)),
                    "nr_insc": self._first_text(node, ("nrInsc",)),
                    "payload": fragment,
                    "total": amounts and round(sum(amounts), 2) or 0.0,
                    "return_at": self.return_at or fields.Datetime.now(),
                }
            )
        return values

    @staticmethod
    def _to_float(text):
        """An xsd:decimal uses the dot; a formatted amount may use a comma."""
        text = text.strip()
        if "," in text:
            text = text.replace(".", "").replace(",", ".")
        return float(text)

    @staticmethod
    def _first_text(node, names):
        for element in node.iter():
            if etree.QName(element).localname in names and element.text:
                return element.text.strip()
        return False
