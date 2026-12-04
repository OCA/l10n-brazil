# Copyright 2026 - TODAY, Raphaël Valyi <raphael.valyi@akretion.com>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo.tests import TransactionCase

from odoo.addons.spec_driven_model.models.spec_export import SpecMixinExport


class TestExportDispatchContract(TransactionCase):
    """The generic export dispatch methods must not be overridden.

    Several electronic document modules (l10n_br_nfe, l10n_br_cte,
    l10n_br_mdfe, l10n_br_nfse_nacional...) stack their own leiaute on the
    SAME models (l10n_br_fiscal.document, res.partner, res.company...), so
    an override of a generic export method in one module also runs for the
    sibling schemas and can silently alter their payloads. Customizations
    belong in the explicit hooks dispatched by the generic methods:

    - _export_m2o_<field_name>       (dispatched by _export_many2one)
    - _export_o2m_<field_name>       (dispatched by _export_one2many)
    - _export_value_<xsd_field>      (dispatched by _export_field)
    - _export_fields_<spec_class>    (dispatched by _export_fields)
    - _export_tag_<schema>_<version>_<tag> (dispatched for tag hooks)

    Overriding one of the dispatch methods listed below fails this test.
    """

    def test_export_dispatch_methods_not_overridden(self):
        protected_methods = (
            "_export_many2one",
            "_export_one2many",
            "_export_field",
            "_export_fields",
            "_export_date",
            "_export_datetime",
            "_export_float_monetary",
            "_export_m2o_generic",
            "_build_binding",
        )
        violations = []
        for model_name in self.env.registry:
            model = self.env[model_name]
            if not isinstance(model, SpecMixinExport):
                continue
            model_class = type(model)
            for method_name in protected_methods:
                method = getattr(model_class, method_name, None)
                if method is not None and method is not getattr(
                    SpecMixinExport, method_name
                ):
                    violations.append(
                        f"{model_name} overrides {method_name} "
                        f"(see {method.__module__})"
                    )
        self.assertEqual(
            violations,
            [],
            "These models override a generic spec_driven_model export "
            "dispatch method, which also runs for the sibling schemas "
            "stacked on the same models and can silently alter their "
            "payloads. Implement an explicit hook instead "
            "(_export_m2o_<field>, _export_o2m_<field>, "
            "_export_value_<xsd_field>, _export_fields_<spec_class>):\n"
            + "\n".join(violations),
        )
