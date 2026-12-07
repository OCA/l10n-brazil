# Copyright 2026 Akretion (http://www.akretion.com).
# @author Raphaël Valyi <raphael.valyi@akretion.com>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import logging

from odoo import SUPERUSER_ID, api

_logger = logging.getLogger(__name__)

# security/fiscal_security.xml is declared ``noupdate="1"``, so a change of a
# record rule domain never reaches the databases that already have the rule.
# The multi-company domains were fixed in 18.0 to use the companies the user is
# allowed to work in instead of ``user.company_id`` (the user's *default*
# company), but the databases upgraded from 16.0 or older kept the old domain:
#
#   ['|', ('company_id', '=', False),
#         ('company_id', 'child_of', [user.company_id.id])]
#
# On a multi-company database whose companies are siblings rather than
# parent/child (typical of a group with one company per branch), the users then
# see the invoices of every company but their fiscal documents only for their
# default company, which raises on the invoice form:
#
#   Access Denied by record rules for operation: read
#     model: l10n_br_fiscal.document
#
# Reset them to the current definition.
CORRECT_DOMAIN = "[('company_id', 'in', company_ids + [False])]"

RULE_XMLIDS = (
    "l10n_br_fiscal.l10n_br_fiscal_tax_estimate_rule",
    "l10n_br_fiscal.l10n_br_fiscal_operation_rule",
    "l10n_br_fiscal.l10n_br_fiscal_document_serie_rule",
    "l10n_br_fiscal.l10n_br_fiscal_document_rule",
    "l10n_br_fiscal.l10n_br_fiscal_document_line_rule",
    "l10n_br_fiscal.l10n_br_fiscal_document_line_report_rule",
)


def migrate(cr, version):
    if not version:
        # fresh install: the XML already carries the right domain
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    for xmlid in RULE_XMLIDS:
        rule = env.ref(xmlid, raise_if_not_found=False)
        if not rule:
            continue
        if (rule.domain_force or "").strip() == CORRECT_DOMAIN:
            continue
        _logger.info(
            "l10n_br_fiscal: resetting the multi-company domain of %r (was %s)",
            rule.name,
            rule.domain_force,
        )
        cr.execute(
            "UPDATE ir_rule SET domain_force = %s WHERE id = %s",
            (CORRECT_DOMAIN, rule.id),
        )
