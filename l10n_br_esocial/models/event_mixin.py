# Copyright 2026 Akretion - Raphaël Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""Generate, sign and store the XML of any eSocial event.

Everything here is generic: ``spec_driven_model`` already knows how to turn an
Odoo record into the xsdata binding (``SpecModelExport._build_binding``), and
``esociallib`` knows how to serialize that binding, sign it and validate it
against the official XSD. So the event models only carry the fields — no
hand-written mapper per event, which is what the Kmee intermediaries (one file
per event) had to do.

Transmission is SOAP 1.1 + mutual TLS; the signing step below is what makes the
document transmittable later (see ``esociallib.comunicacao`` for the lote).
"""

import base64

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.serialization import pkcs12

from odoo import _, fields, models
from odoo.exceptions import UserError


class EsocialEventMixin(models.AbstractModel):
    _name = "l10n_br_esocial.event.mixin"
    _description = "eSocial event: signed XML"

    esocial_state = fields.Selection(
        selection=[
            ("draft", "Rascunho"),
            ("signed", "Assinado"),
            ("sent", "Enviado"),
            ("accepted", "Aceito"),
            ("rejected", "Rejeitado"),
        ],
        string="Situação eSocial",
        default="draft",
        readonly=True,
        copy=False,
    )
    esocial_xml = fields.Binary(
        string="XML assinado", attachment=True, readonly=True, copy=False
    )
    esocial_xml_filename = fields.Char(readonly=True, copy=False)
    esocial_signed_at = fields.Datetime(readonly=True, copy=False)
    esocial_last_error = fields.Text(string="Último erro", readonly=True, copy=False)
    company_id = fields.Many2one(
        "res.company",
        string="Empresa",
        required=True,
        default=lambda self: self.env.company,
        index=True,
    )

    # ------------------------------------------------------------------ helpers

    def _esocial_esociallib(self):
        try:
            import esociallib
        except ImportError as error:  # pragma: no cover - environment issue
            raise UserError(
                _(
                    "The python package 'esociallib' is required: %(error)s",
                    error=error,
                )
            ) from error
        return esociallib

    def _esocial_certificate_pem(self):
        """(certificate, private key) in PEM, from the company A1 PFX.

        eSocial requires mTLS with the employer's ICP-Brasil certificate (the
        same e-CNPJ used for the fiscal documents), and RSA-SHA1 signing with it.
        """
        # the record's company, not the user's: in a multi-company database the
        # event of B must not be signed with A's A1 certificate
        company = self.company_id or self.env.company
        if not company.esocial_pfx:
            raise UserError(
                _(
                    "Configure the eSocial A1 certificate (PFX) and its password "
                    "on the company first."
                )
            )
        pfx = base64.b64decode(company.esocial_pfx)
        password = (company.esocial_pfx_password or "").encode()
        try:
            key, certificate, _extra = pkcs12.load_key_and_certificates(pfx, password)
        except ValueError as error:
            raise UserError(_("Invalid PFX or wrong password: %s", error)) from error
        if not key or not certificate:
            raise UserError(_("The PFX has no private key / certificate pair."))
        cert_pem = certificate.public_bytes(serialization.Encoding.PEM)
        key_pem = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        return cert_pem, key_pem

    def _esocial_spec(self) -> tuple[str, str]:
        """(spec_schema, spec_version) of the event.

        eSocial has ONE schema and one version per event: the version is the
        last part of the model name (``l10n_br_esocial.event.3000`` -> S-3000)
        and matches ``spec_version`` in ``models/sXXXX/__init__.py``. Passing
        them explicitly is not cosmetic: without them the nested spec mixins do
        not know which registry they belong to and the export dies on
        ``KeyError: 'spec_schema'``.
        """
        return "esocial", self._name.rsplit(".", 1)[-1]

    def _esocial_binding(self):
        """The xsdata binding of this record, built by spec_driven_model."""
        self.ensure_one()
        schema, version = self._esocial_spec()
        return self._build_binding(spec_schema=schema, spec_version=version)

    def _esocial_event_id(self) -> str:
        """The ``Id`` attribute of the event payload (how the gateway names it)."""
        self.ensure_one()
        for name in self._fields:
            if name.endswith("_Id") and name.startswith("esocial"):
                return self[name] or ""
        return ""

    def _esocial_missing_required(self):
        """The mandatory fields of the leiaute that are still empty.

        The XSD does catch them, but as nested "Missing child element(s)"
        messages that do not say which field of the form is missing; naming it
        is what a user needs. Only the fields of this level are checked: a field
        of a nested group is mandatory only when that group is used.
        """
        self.ensure_one()
        spec_prefix = self._spec_prefix()
        missing = []
        for name, field in self._fields.items():
            if not name.startswith(f"{spec_prefix}_"):
                continue
            if field.type in ("many2one", "one2many", "many2many"):
                continue
            if name.endswith("_choice") or not getattr(field, "xsd_required", False):
                continue
            if not self[name]:
                missing.append(field.string or name)
        return missing

    def _esocial_filename(self):
        self.ensure_one()
        return f"{self._name.rsplit('.', 1)[-1]}_{self.id or 'new'}.xml"

    # ------------------------------------------------------------------ actions

    def action_esocial_generate(self):
        """Render + sign the event, validate it, and store the result."""
        esociallib = self._esocial_esociallib()
        for record in self:
            missing = record._esocial_missing_required()
            if missing:
                raise UserError(
                    _(
                        "Fill the mandatory fields of the leiaute first: %s",
                        ", ".join(missing),
                    )
                )
            binding = record._esocial_binding()
            xml = esociallib.render(binding)
            cert_pem, key_pem = record._esocial_certificate_pem()
            signed = esociallib.sign(xml, cert_pem, key_pem)
            errors = esociallib.validate(signed)
            if errors:
                # the UserError carries the text; writing the field first would
                # be rolled back with the exception anyway
                raise UserError(
                    _(
                        "The event does not validate against the official XSD:\n%s",
                        "\n".join(errors),
                    )
                )
            record.write(
                {
                    "esocial_xml": base64.b64encode(signed),
                    "esocial_xml_filename": record._esocial_filename(),
                    "esocial_state": "signed",
                    "esocial_signed_at": fields.Datetime.now(),
                    "esocial_last_error": False,
                }
            )
        return True

    def action_esocial_download(self):
        """Download the signed XML (the file as it must be archived/sent)."""
        self.ensure_one()
        if not self.esocial_xml:
            raise UserError(_("Generate the signed XML first."))
        return {
            "type": "ir.actions.act_url",
            "target": "self",
            "url": (
                f"/web/content/{self._name}/{self.id}/esocial_xml/"
                f"{self.esocial_xml_filename}?download=true"
            ),
        }
