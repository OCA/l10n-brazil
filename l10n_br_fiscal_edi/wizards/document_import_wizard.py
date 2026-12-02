# Copyright (C) 2026  Raphaël Valyi - Akretion
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from odoo import models


class DocumentImportWizard(models.TransientModel):
    """Extension points of the fiscal document import.

    A document importer may want to know which pre-existing document a line
    comes from (a purchase order line, a receipt). That matching is a feature
    of its own — it only means something for a company buying on orders or
    receiving goods — so it lives in the optional
    ``l10n_br_fiscal_edi_import_match`` module, not here, where every
    Brazilian electronic document user would carry it.

    These two hooks are the whole seam: without the optional module they do
    nothing, and the import behaves exactly as before.
    """

    _inherit = "l10n_br_fiscal.document.import.wizard"

    def _import_match_line_values(self, match_line, xml_product):
        """Extra values of a wizard line (implemented by the match module)."""
        return {}

    def _import_match_line(self, xml_product, product_id):
        """The pre-existing line a document line designates, if any."""
        return False

    def _match_po_line(self, xml_product, product=None):
        """The purchase order line the XML hints designate, if any.

        Read from the document itself (xPed / nItemPed), so it answers even
        when the order is not open anymore: an importer uses it to decide the
        product of a line, not only its match source.
        """
        return False
