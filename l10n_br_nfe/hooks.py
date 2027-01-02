# Copyright (C) 2019-2020 - Raphael Valyi Akretion
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html
import importlib.resources
import logging

import nfelib
from nfelib.nfe.bindings.v4_0.leiaute_nfe_v4_00 import TnfeProc

from odoo.exceptions import ValidationError

_logger = logging.getLogger(__name__)


def post_init_hook(env):
    # The companies created before the install don't get the field default,
    # as the profile record didn't exist yet when the column was created.
    env["res.company"].with_context(active_test=False).search(
        [("danfe_profile_id", "=", False)]
    ).danfe_profile_id = env.ref("l10n_br_nfe.danfe_profile_default")
    if env.ref("base.module_l10n_br_nfe").demo:
        import_demo_nfe(env)


def import_demo_nfe(env):
    """Import a sample supplier NF-e as demo data. Also used by the tests that
    load the demo data as fixtures, as Odoo 19 installs no demo data by
    default."""
    res_items = (
        "nfe",
        "samples",
        "v4_0",
        "leiauteNFe",
        "35180834128745000152550010000474491454651420-nfe.xml",
    )
    binding = TnfeProc.from_xml(
        importlib.resources.files(nfelib.__name__)
        .joinpath(*res_items)
        .read_bytes()
        .decode()
    )
    document_number = binding.NFe.infNFe.ide.nNF
    existing_nfes = env["l10n_br_fiscal.document"].search(
        [("document_number", "=", document_number)]
    )
    try:
        existing_nfes.unlink()
        env["l10n_br_fiscal.document"].with_context(
            allow_product_creation=True
        ).import_binding_nfe(binding, edoc_type="in", dry_run=False)
    except ValidationError:
        _logger.info(f"NF-e already {document_number} imported by hooks")
