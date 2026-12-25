# Copyright 2026 Engenere.
# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from copy import deepcopy

from lxml import etree

from odoo import api, fields, models

from odoo.addons.l10n_br_fiscal_edi.tools import tax_authority_date_to_utc

from .document import NFE_XML_NAMESPACE

CORRECTION_LETTER = "14"
CORRECTION_LETTER_EVENT_CODE = "110110"


class Event(models.Model):
    _inherit = "l10n_br_fiscal.event"

    def _nfe_build_proc_evento(self, answer_xml, protocol):
        """Assemble the procEventoNFe (signed event + retEvento) of the event.

        The tax authority only answers with the retEvento; the procEventoNFe
        is the file that proves the registration, the one that is kept and
        sent to the recipient. The signed event is taken from the XML that
        was sent, which the event already has, and the retEvento of the
        protocol from the answer.

        Returns False when one of the two is not found.
        """
        self.ensure_one()
        sent_xml = self.file_request_id.raw
        if not (protocol and sent_xml and answer_xml):
            return False
        try:
            sent = etree.fromstring(sent_xml)
            answer = etree.fromstring(answer_xml)
        except etree.XMLSyntaxError:
            return False
        ns = NFE_XML_NAMESPACE
        # the XML that was sent has a single event, the one of this record
        evento = sent.find(".//nfe:evento", ns)
        ret_node = answer.xpath(
            "//nfe:retEvento[nfe:infEvento/nfe:nProt=$protocol]",
            namespaces=ns,
            protocol=protocol,
        )
        if evento is None or not ret_node:
            return False
        namespace = ns["nfe"]
        proc = etree.Element(
            f"{{{namespace}}}procEventoNFe",
            nsmap={None: namespace},
            versao="1.00",
        )
        # Not pretty printed: the signature is calculated over the canonical
        # form of the infEvento.
        proc.append(deepcopy(evento))
        proc.append(deepcopy(ret_node[0]))
        return etree.tostring(proc, encoding="unicode")

    def _nfe_store_proc_evento(self):
        """Store the procEventoNFe of the events that keep the SOAP answer.

        A cancellation or a correction letter registered before the
        procEventoNFe was stored has the SOAP envelope of the answer in its
        place. The file that is replaced stays attached to the event. An
        event that already has the procEventoNFe, or that lacks what it takes
        to assemble it, is left as it is.

        Returns the events that were changed.
        """
        changed = self.browse()
        for event in self:
            answer = event.file_response_id.raw
            proc = event._nfe_build_proc_evento(answer, event.protocol_number)
            # it cannot be assembled, or the event already has it
            if not proc or proc.encode() == answer:
                continue
            event._save_event_file(proc, "xml", authorization=True)
            changed |= event
        return changed

    def _get_proc_evento_nfe(self):
        """Return the stored procEventoNFe of a registered correction letter.

        It is the signed event plus the answer of the tax authority, the file
        that feeds the DACCE. Events stored before it was kept (the answer
        was the SOAP envelope) have none: returns False.
        """
        self.ensure_one()
        if (
            self.type != CORRECTION_LETTER
            or self.document_id.document_type_id.code != "55"
            or not self.file_response_id
        ):
            return False
        raw = self.file_response_id.raw
        try:
            root = etree.fromstring(raw)
        except etree.XMLSyntaxError:
            return False
        if root.tag != "{%s}procEventoNFe" % NFE_XML_NAMESPACE["nfe"]:
            return False
        if (
            root.findtext(
                "nfe:evento/nfe:infEvento/nfe:tpEvento", namespaces=NFE_XML_NAMESPACE
            )
            != CORRECTION_LETTER_EVENT_CODE
            or root.find("nfe:retEvento", namespaces=NFE_XML_NAMESPACE) is None
        ):
            return False
        return raw

    def _get_dacce_issuer(self):
        """Issuer data of the DACCE header (the keys that the library reads).

        The CNPJ/CPF of the issuer comes from the XML, not from this dict.
        """
        self.ensure_one()
        partner = self.company_id.partner_id
        street = ", ".join(
            part for part in (partner.street_name, partner.street_number) if part
        )
        if partner.street_number2:
            street += " - " + partner.street_number2
        return {
            "nome": partner.legal_name or partner.name or "",
            "end": street or partner.street or "",
            "bairro": partner.district or "",
            "cidade": partner.city_id.name or partner.city or "",
            "uf": partner.state_id.code or "",
            "fone": partner.phone or "",
            "ie": partner.inscr_est or "",
        }

    @api.model
    def _reprocess_cce_protocol_date(self, apply=False):
        """Fix protocol_date of CC-e stored before dhRegEvento was converted to UTC.

        Called by hand (scripts/reprocess_cce_protocol_date.py); idempotent, and
        nothing is written unless apply is True."""
        events = self.search(
            [
                ("type", "=", "14"),
                ("state", "=", "done"),
                ("protocol_number", "!=", False),
            ],
            order="id",
        )
        report = []
        for event in events:
            line = {
                "event_id": event.id,
                "document_key": event.document_id.document_key,
                "sequence": event.sequence,
                "current": event.protocol_date
                and fields.Datetime.to_string(event.protocol_date),
                "expected": False,
            }
            registered = self._xml_values(
                event.file_response_id, "retEvento", event.protocol_number
            ).get("dhRegEvento")
            if not registered:
                line["action"] = "skipped (no dhRegEvento in the stored XML)"
            else:
                line["expected"] = tax_authority_date_to_utc(registered)
                if line["expected"] == line["current"]:
                    line["action"] = "ok"
                elif apply:
                    event.protocol_date = line["expected"]
                    line["action"] = "fixed"
                else:
                    line["action"] = "fix"
            report.append(line)
        return report
