# Copyright 2026 Engenere.
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo.tests import TransactionCase, tagged

from odoo.addons.l10n_br_fiscal.constants.fiscal import (
    SIMPLES_IBS_CBS_REGIME_REGULAR,
    SIMPLES_IBS_CBS_REGIME_UNIFIED,
    TAX_FRAMEWORK_NORMAL,
)

from .tools import load_nfe_fixture_files


@tagged("post_install", "-at_install")
class TestNFeSimplesRegime(TransactionCase):
    """IBS and CBS regime of the issuer (tpRegimeIBSCBS): only the Simples
    Nacional company under the regular regime of IBS and CBS informs it"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        load_nfe_fixture_files(cls.env)
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        # demo NF-e issued by a Simples Nacional company
        document = cls.env.ref("l10n_br_nfe.demo_nfe_national_sale_for_same_state")
        cls.company = document.company_id

    def _exported_regime(self):
        emit = self.company._build_binding(
            spec_schema="nfe", spec_version="40", class_name="nfe.40.emit"
        )
        return emit.tpRegimeIBSCBS

    def test_simples_under_the_regular_regime_informs(self):
        self.company.simples_ibs_cbs_regime = SIMPLES_IBS_CBS_REGIME_REGULAR
        self.assertEqual(self._exported_regime(), "1")

    def test_simples_under_the_unified_regime_does_not_inform(self):
        self.assertEqual(
            self.company.simples_ibs_cbs_regime, SIMPLES_IBS_CBS_REGIME_UNIFIED
        )
        self.assertIsNone(self._exported_regime())

    def test_regular_tax_framework_does_not_inform(self):
        self.company.simples_ibs_cbs_regime = SIMPLES_IBS_CBS_REGIME_REGULAR
        self.company.tax_framework = TAX_FRAMEWORK_NORMAL
        self.assertIsNone(self._exported_regime())
