# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo import models

from ..utils import digits


class ResPartner(models.Model):
    _inherit = "res.partner"

    def _l10n_br_payment_payer_data(self):
        """Return the payer as the Brazilian gateways ask for it.

        Documents, phone and zip code come as digits only; the phone is split
        into country code, area code and number.
        """
        self.ensure_one()
        partner = self.commercial_partner_id if not self.vat else self
        document = digits(partner.vat)
        phone = digits(self.mobile or self.phone or partner.mobile or partner.phone)
        if phone.startswith("55") and len(phone) > 11:
            phone = phone[2:]
        return {
            "name": self.name or partner.name,
            "email": self.email or partner.email or "",
            "document": document,
            "document_type": "CNPJ" if len(document) == 14 else "CPF",
            "phone": {
                "country_code": "55",
                "area_code": phone[:2],
                "number": phone[2:],
            },
            "address": {
                "street": self.street_name or self.street or "",
                "number": self.street_number or "S/N",
                "complement": self.street2 or "",
                "district": self.district or "",
                "city": self.city_id.name or self.city or "",
                "state": self.state_id.code or "",
                "zip": digits(self.zip),
                "country": self.country_id.code or "BR",
            },
        }
