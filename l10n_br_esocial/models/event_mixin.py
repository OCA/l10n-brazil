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
import re
from datetime import date

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.serialization import pkcs12

from odoo import _, fields, models
from odoo.exceptions import UserError

_ESOCIAL_PAYLOAD_FIELD = re.compile(r"^esocial\d{4}_")
_ESOCIAL_PAYLOAD_FIELDS: dict[str, frozenset[str]] = {}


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

    # Leiaute selections that do not use the Odoo values.
    _ESOCIAL_ENUM_MAPS = {
        "sexo": {"male": "M", "female": "F"},
        # eSocial estCiv: 1 solteiro, 2 casado, 3 divorciado, 4 separado, 5 viúvo.
        # It has no "união estável", so a cohabitant is left empty rather than
        # guessed.
        "estCiv": {"single": "1", "married": "2", "divorced": "3", "widower": "5"},
    }
    # Leiaute codes that are zero padded, and fields that only take digits.
    _ESOCIAL_CODE_WIDTH = {"racaCor": 1, "grauInstr": 2, "tpAdmissao": 1, "tpInsc": 1}
    _ESOCIAL_DIGITS_ONLY = ("nrInsc", "cpfTrab", "cnpjSindCategProf", "nrProcTrab")

    def _esocial_normalize(self, field_name, value):
        """Put an Odoo value in the shape the leiaute expects."""
        if not value:
            return value
        suffix = field_name.rsplit("_", 1)[-1]
        mapping = self._ESOCIAL_ENUM_MAPS.get(suffix)
        if mapping:
            return mapping.get(value)
        if isinstance(value, str):
            if suffix in self._ESOCIAL_DIGITS_ONLY:
                value = "".join(character for character in value if character.isdigit())
            width = self._ESOCIAL_CODE_WIDTH.get(suffix)
            if width and value.isdigit():
                value = value.zfill(width)
        return value

    def _esocial_fill_from(self, source, mapping):
        """Copy the values of another record into the event, where still empty.

        ``mapping`` is ``{event field: dotted path on source}``. Two reasons for
        the shape: nothing is overwritten (the event keeps what it declared, and
        a transmitted event must not follow a later rename or a corrected CPF),
        and the event fields stay editable, which is what covers a declaration
        about somebody who is not an Odoo record — a former employee, a third
        party, a worker that never was in the ERP.
        """
        if not source:
            return
        for event_field, path in mapping.items():
            if event_field not in self._fields or self[event_field]:
                continue
            value = source
            for attribute in path.split("."):
                if not value or attribute not in value._fields:
                    value = False
                    break
                value = value[attribute]
            value = self._esocial_normalize(event_field, value)
            if value:
                self[event_field] = value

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

    # ----------------------------------------------------------- payload lock

    # Once the XML is signed, the payload must keep matching it: the lot
    # transmits the stored file, so an edit here would silently declare
    # something else. A rectification is a new event, never a rewrite.
    _ESOCIAL_LOCKED_STATES = ("signed", "sent", "accepted")
    # evtInfoEmpregador declares the CNPJ root, except for these five legal
    # natures, which declare the full CNPJ (TS_nrInsc_8_11_14 in the official
    # XSD). The leiaute singles them out, so the copy does too.
    _ESOCIAL_FULL_CNPJ_LEGAL_NATURES = frozenset(
        {"1015", "1040", "1074", "1163", "1341"}
    )

    def _esocial_payload_field_names(self):
        """Model fields holding the leiaute payload (``esocial<code>_*``)."""
        cached = _ESOCIAL_PAYLOAD_FIELDS.get(self._name)
        if cached is None:
            cached = frozenset(
                name for name in self._fields if _ESOCIAL_PAYLOAD_FIELD.match(name)
            )
            _ESOCIAL_PAYLOAD_FIELDS[self._name] = cached
        return cached

    def _esocial_employer_inscription(self, company=None):
        """The employer inscription in the shape evtInfoEmpregador expects."""
        company = company or self.company_id
        digits = "".join(
            character
            for character in ((company and company.vat) or "")
            if character.isdigit()
        )
        if len(digits) != 14:
            return digits
        nature = getattr(company, "legal_nature_id", False)
        nature_code = "".join(
            character
            for character in ((nature and nature.code) or "")
            if character.isdigit()
        )
        if nature_code in self._ESOCIAL_FULL_CNPJ_LEGAL_NATURES:
            return digits
        return digits[:8]

    def write(self, vals):
        payload = set(vals) & self._esocial_payload_field_names()
        if payload:
            locked = self.filtered(
                lambda record: record.esocial_state in self._ESOCIAL_LOCKED_STATES
            )
            if locked:
                raise UserError(
                    _(
                        "Event %(events)s is signed already: changing its payload "
                        "would diverge from the XML that was transmitted. Issue a "
                        "rectification instead (a new event with indRetif=2, or an "
                        "S-3000 exclusion).",
                        events=", ".join(str(identifier) for identifier in locked.ids),
                    )
                )
        return super().write(vals)

    # Which family of declaration an event belongs to. The ownership matrix is
    # read per family, never per event: a bureau that declares the payroll
    # declares S-1200 and S-1299 together, they cannot be split.
    _ESOCIAL_FAMILIES: dict[str, tuple[str, ...]] = {
        "tabelas": ("1000", "1005", "1010", "1020", "1070"),
        "vinculos": (
            "2190",
            "2200",
            "2205",
            "2206",
            "2230",
            "2231",
            "2298",
            "2299",
            "8200",
            "8299",
        ),
        "periodicos": (
            "1200",
            "1202",
            "1207",
            "1210",
            "1260",
            "1270",
            "1280",
            "1298",
            "1299",
        ),
        "sst": ("2210", "2220", "2221", "2240"),
        "tsv": ("2300", "2306", "2399"),
        "processos": ("2500", "2501", "2555", "3500"),
        "beneficiarios": ("2400", "2405", "2410", "2416", "2418", "2420"),
        "retorno": (
            "5001",
            "5002",
            "5003",
            "5011",
            "5012",
            "5013",
            "5501",
            "5503",
        ),
    }

    def _esocial_code(self):
        """The four digit code of the event, from its model name."""
        return self._name.rsplit(".", 1)[-1]

    def _esocial_family(self):
        """The declaration family of this event, for the ownership matrix."""
        self.ensure_one()
        code = self._esocial_code()
        if code == "3000":
            # an exclusion follows the event it excludes, otherwise the matrix
            # would let a company exclude what a third party declared
            excluded = f"esocial{code}_tpEvento"
            if excluded in self._fields and self[excluded]:
                code = str(self[excluded])
        for family, codes in self._ESOCIAL_FAMILIES.items():
            if code in codes:
                return family
        return "outros"

    def _esocial_reference_date(self):
        """The date the ownership matrix has to be read at.

        A periodic event is declared for its competência, so November's payroll
        obeys November's declarant even when it is transmitted in December.
        """
        self.ensure_one()
        per_apur_field = f"esocial{self._esocial_code()}_perApur"
        per_apur = self[per_apur_field] if per_apur_field in self._fields else False
        if per_apur and len(per_apur) >= 7 and per_apur[4] == "-":
            return date(int(per_apur[:4]), int(per_apur[5:7]), 1)
        return fields.Date.context_today(self)

    def _esocial_declarant(self):
        """The third party declaring this event's family, if any."""
        self.ensure_one()
        return self.company_id._esocial_declarant(
            self._esocial_family(), self._esocial_reference_date()
        )

    def _esocial_filename(self):
        self.ensure_one()
        return f"{self._name.rsplit('.', 1)[-1]}_{self.id or 'new'}.xml"

    # ------------------------------------------------------------------ actions

    def action_esocial_generate(self):
        """Render + sign the event, validate it, and store the result."""
        esociallib = self._esocial_esociallib()
        for record in self:
            if record.esocial_state in record._ESOCIAL_LOCKED_STATES:
                raise UserError(
                    _(
                        "Event %s is signed: generate a rectification instead of "
                        "signing the same record again.",
                        record.id,
                    )
                )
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
