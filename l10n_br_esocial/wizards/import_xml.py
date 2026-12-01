# Copyright 2026 Akretion - Raphaël Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""Import an eSocial XML: the "audit mode" entry point.

Paste/upload the XML a bureau transmitted (or a totalizer/receipt). The event is
persisted through the generated spec models, and for S-1200 the competences are
created here with `source = import`, keeping the original payload.
"""

import base64

from odoo import _, fields, models
from odoo.exceptions import UserError


class EsocialImportXml(models.TransientModel):
    _name = "l10n_br_esocial.import.xml"
    _description = "Importar XML do eSocial"

    xml_file = fields.Binary(string="Arquivo XML", required=True)
    filename = fields.Char()
    event_code = fields.Char(readonly=True)
    result = fields.Text(readonly=True)

    def action_import(self):
        self.ensure_one()
        import esociallib

        raw = base64.b64decode(self.xml_file)
        try:
            spec = esociallib.event_of(raw)  # EventSpec, not a string
            binding = esociallib.parse(raw)
        except Exception as error:  # noqa: BLE001 - surface it to the user
            raise UserError(_("XML não reconhecido: %s", error)) from error
        code = spec.code
        self.event_code = code
        version = spec.code.split("-")[-1]
        event = self.env[f"l10n_br_esocial.event.{version}"].build_from_binding(
            "esocial", version, binding
        )
        messages = [f"{code}: evento {event.id} importado"]
        if code == "S-1200":
            record = self.env["l10n_br_esocial.remuneracao"]
            competences = record._ensure_from_s1200(
                binding, source_xml=base64.b64encode(raw), source_ref=self.filename
            )
            messages.append(
                "competências: "
                + ", ".join(f"{c.employee_id.name} {c.per_apur}" for c in competences)
            )
        self.result = "\n".join(messages)
        return {
            "type": "ir.actions.act_window",
            "res_model": self._name,
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
        }
