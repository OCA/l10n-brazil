# Copyright 2026 KMEE
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import base64

from odoo import http
from odoo.exceptions import AccessError, MissingError
from odoo.http import content_disposition, request

from odoo.addons.portal.controllers.portal import CustomerPortal


class BoletoPortal(CustomerPortal):
    @http.route(
        "/my/invoices/<int:invoice_id>/boleto/<int:transaction_id>",
        type="http",
        auth="public",
    )
    def portal_boleto_pdf(
        self, invoice_id, transaction_id, access_token=None, download=False, **kw
    ):
        """PDF of a boleto of the invoice, with the access token of the invoice."""
        try:
            invoice_sudo = self._document_check_access(
                "account.move", invoice_id, access_token
            )
        except (AccessError, MissingError):
            return request.redirect("/my")
        transaction = invoice_sudo._boleto_report_transactions().filtered(
            lambda t: t.id == transaction_id
        )
        pdf = transaction._boleto_portal_pdf() if transaction else False
        if not pdf:
            raise request.not_found()
        filename = f"boleto-{transaction.id}.pdf"
        disposition = (
            content_disposition(filename)
            if download
            else f'inline; filename="{filename}"'
        )
        return request.make_response(
            base64.b64decode(pdf),
            headers=[
                ("Content-Type", "application/pdf"),
                ("Content-Disposition", disposition),
            ],
        )
