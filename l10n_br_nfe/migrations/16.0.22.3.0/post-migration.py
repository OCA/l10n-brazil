# Copyright 2026 Engenere.
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import logging

from openupgradelib import openupgrade

from odoo.tools import split_every

from odoo.addons.l10n_br_fiscal.constants.fiscal import (
    MODELO_FISCAL_NFCE,
    MODELO_FISCAL_NFE,
)

_logger = logging.getLogger(__name__)


@openupgrade.migrate()
def migrate(env, version):
    """Store the procEventoNFe of the cancellations and correction letters.

    They were stored as the SOAP envelope of the answer of the tax authority,
    which does not have the signed event.
    """
    event_model = env["l10n_br_fiscal.event"]
    events = event_model.search(
        [
            # cancellation and correction letter
            ("type", "in", ["2", "14"]),
            ("state", "=", "done"),
            ("protocol_number", "!=", False),
            ("file_request_id", "!=", False),
            ("file_response_id", "!=", False),
            (
                "document_type_id.code",
                "in",
                [MODELO_FISCAL_NFE, MODELO_FISCAL_NFCE],
            ),
        ]
    )
    changed = 0
    for event_ids in split_every(1000, events.ids):
        changed += len(event_model.browse(event_ids)._nfe_store_proc_evento())
        # the files that were read do not have to stay in memory
        env.invalidate_all()
    _logger.info(
        "procEventoNFe stored in %s of the %s registered events",
        changed,
        len(events),
    )
