# Copyright 2026 Engenere (<https://engenere.one>).
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
import base64
import logging

from lxml import etree

from odoo import _, api, fields, models

from ..constants.dfe import DFE_DESCRIPTION_MAP, EVENT_TYPE_LABELS, OPERATION_TYPE

_logger = logging.getLogger(__name__)


class DFe(models.Model):
    """Generic DF-e payload record (one per NSU / schema received).

    Fiscal document agnostic: works for NF-e, CT-e or any document
    distributed by a SEFAZ DF-e distribution service.
    """

    _name = "l10n_br_fiscal_dfe.dfe"
    _description = "DF-e"
    _order = "id desc"

    dfe_document_id = fields.Many2one(
        comodel_name="l10n_br_fiscal_dfe.document", string="DF-e Document"
    )

    access_key = fields.Char(size=50, index=True)

    nsu = fields.Char(string="NSU", size=25, index=True)

    fiscal_type = fields.Selection(
        selection=[("nfe", "NF-e"), ("cte", "CT-e")],
        index=True,
    )

    schema_type = fields.Char(
        help="Type of the DF-e document according to the XML schema.",
    )

    operation_type = fields.Selection(
        selection=OPERATION_TYPE,
    )

    company_id = fields.Many2one(
        comodel_name="res.company",
        string="Company",
        default=lambda self: self.env.company,
        readonly=True,
    )

    document_type_dfe = fields.Selection(
        selection=[
            ("complete", "Complete"),
            ("summary", "Summary"),
            ("event", "Event"),
        ],
        string="DF-e Type",
    )

    attachment_id = fields.Many2one(
        comodel_name="ir.attachment",
        help="XML Attachment stored in Odoo.",
    )

    xml_pretty = fields.Text(string="XML Pretty", compute="_compute_xml_pretty")

    event_type_dfe = fields.Char(string="Event Type")

    event_type_dfe_label = fields.Char(
        string="Event",
        compute="_compute_event_type_dfe_label",
    )

    @api.depends("event_type_dfe")
    def _compute_event_type_dfe_label(self):
        for rec in self:
            code = rec.event_type_dfe
            if not code:
                rec.event_type_dfe_label = False
            elif code in EVENT_TYPE_LABELS:
                rec.event_type_dfe_label = EVENT_TYPE_LABELS[code]
            else:
                rec.event_type_dfe_label = _("Other (%(code)s)", code=code)

    @api.depends("access_key", "document_type_dfe")
    def _compute_display_name(self):
        for record in self:
            document_type = dict(record._fields["document_type_dfe"].selection).get(
                record.document_type_dfe
            )
            record.display_name = f"{record.access_key} - {document_type}"

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        for record in records.filtered("dfe_document_id"):
            record.dfe_document_id._log_dfe_history(
                record.document_type_dfe, dfe=record
            )
        return records

    def write(self, vals):
        """Audit records linked to an inbox document after they are created.

        The distribution processors create the payload first and add it to
        the inbox afterwards. The link itself is the point where the source
        and NSU can be logged for NF-e, NFS-e and other fiscal types.
        """
        before = {record.id: record.dfe_document_id for record in self}
        result = super().write(vals)
        for record in self:
            document = record.dfe_document_id
            if not document:
                continue
            if before.get(record.id) != document:
                document._log_dfe_history(record.document_type_dfe, dfe=record)
                continue
            if not {"nsu", "schema_type", "event_type_dfe"}.intersection(vals):
                continue
            changes = document._dfe_payload_log_values(record)
            if not changes:
                continue
            document._log_dfe_payload_update(record, changes)
        return result

    def create_xml_attachment(self, xml):
        self.sudo().attachment_id = self.env["ir.attachment"].create(
            {
                "name": f"{self.schema_type}_{self.access_key}.xml",
                "datas": base64.b64encode(xml),
                "description": DFE_DESCRIPTION_MAP.get(self.schema_type),
                "res_model": self._name,
                "res_id": self.id,
            }
        )

    def action_download_xml(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_url",
            "url": (
                f"/web/content/{self.attachment_id.id}"
                f"/{self.attachment_id.name}?download=true"
            ),
            "target": "self",
        }

    @api.depends("attachment_id")
    def _compute_xml_pretty(self):
        for rec in self:
            rec.xml_pretty = False
            data = rec.attachment_id.with_context(bin_size=False).datas
            if not data:
                continue
            try:
                xml_file = base64.b64decode(data)
                root = etree.fromstring(xml_file)
                rec.xml_pretty = etree.tostring(
                    root,
                    pretty_print=True,
                    encoding="unicode",
                )
            except Exception:
                _logger.debug("Could not parse XML for DFe %s", rec.id)
