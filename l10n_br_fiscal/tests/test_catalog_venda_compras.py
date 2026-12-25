# Copyright (C) 2026 KMEE
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html
"""Testes data-driven do catálogo de operações: venda / compras."""

from odoo.tests import tagged

from .operation_catalog_common import OperationCatalogCommon

M = "l10n_br_fiscal"

CFOP_CASES = [
    ("fo_venda_ativo_line", "5551", "6551", None),
    ("fo_complementar_valor_producao", "5101", "6101", "7101"),
    ("fo_compras_servico_icms", "1126", "2126", None),
    ("fo_compras_servico_iss", "1128", "2128", None),
    ("fo_devolucao_compras_servico", "5210", "6210", None),
    ("fo_venda_ativo_line_sn", "5551", "6551", None),
    ("fo_complementar_valor_revenda", "5102", "6102", "7102"),
    ("fo_complementar_icms_line", "5101", "6101", None),
    ("fo_complementar_icms_revenda", "5102", "6102", None),
]

TAX_DEF_CASES = [
    (
        "fo_venda_ativo_line",
        {"ICMS": "41", "PIS": "08", "COFINS": "08"},
        [],
        ["ICMS", "PIS"],
    ),
    (
        "fo_complementar_icms_line",
        {"PIS": "08", "COFINS": "08"},
        ["ICMS"],
        ["PIS", "COFINS"],
    ),
    (
        "fo_complementar_icms_revenda",
        {"IPI": "53", "PIS": "08", "COFINS": "08"},
        ["ICMS"],
        ["PIS", "COFINS"],
    ),
    (
        "fo_venda_ativo_line_sn",
        {"ICMS - Simples Nacional": "400", "PIS": "08"},
        [],
        [],
    ),
    ("fo_complementar_valor_revenda", {"IPI": "53"}, [], []),
]

ATTR_CASES = [
    ("fo_venda_ativo", "fiscal_type", "other"),
    ("fo_venda_ativo_line", "product_type", "08"),
    ("fo_venda_ativo_line_sn", "product_type", "08"),
    ("fo_complementar_valor", "edoc_purpose", "2"),
    ("fo_complementar_valor", "fiscal_type", "sale"),
    ("fo_complementar_icms", "edoc_purpose", "2"),
    ("fo_complementar_icms", "fiscal_type", "other"),
    ("fo_compras_servico_icms", "fiscal_operation_id.code", "CP-SERV-ICMS"),
    ("fo_compras_servico_iss", "fiscal_operation_id.code", "CP-SERV-ISS"),
    ("fo_devolucao_compras_servico", "fiscal_operation_id.code", "DVC-SERV"),
]

RETURN_LINKS = [
    ("fo_compras_prestacao_servico_icms", "fo_devolucao_compras_prestacao_servico"),
    ("fo_compras_prestacao_servico_iss", "fo_devolucao_compras_prestacao_servico"),
]


OPERATIONS = [
    "fo_venda_ativo",
    "fo_complementar_valor",
    "fo_complementar_icms",
    "fo_compras_prestacao_servico_icms",
    "fo_compras_prestacao_servico_iss",
    "fo_devolucao_compras_prestacao_servico",
]


@tagged("post_install", "-at_install", "op_catalog")
class TestCatalogVendaCompras(OperationCatalogCommon):
    def test_cfops(self):
        """CFOP resolvido por destino (interno/interestadual/exportação)."""
        for line, internal, external, export in CFOP_CASES:
            with self.subTest(line=line):
                self.assert_operation_cfops(f"{M}.{line}", internal, external, export)

    def test_tax_definitions(self):
        """CST por grupo, ausência de definition (default) e não incidência."""
        for line, csts, absent, not_taxed in TAX_DEF_CASES:
            with self.subTest(line=line):
                rec = self.env.ref(f"{M}.{line}")
                defs = {d.tax_group_id.name: d for d in rec.tax_definition_ids}
                for group, cst in csts.items():
                    self.assertEqual(defs[group].cst_id.code, cst, f"{line}/{group}")
                for group in absent:
                    self.assertNotIn(group, defs, f"{line}/{group}")
                for group in not_taxed:
                    self.assertFalse(defs[group].is_taxed, f"{line}/{group}")

    def test_attrs(self):
        """Atributos pontuais (finalidade de emissão, tipo fiscal, ISSQN...)."""
        for xmlid, path, expected in ATTR_CASES:
            with self.subTest(xmlid=xmlid, attr=path):
                value = self.env.ref(f"{M}.{xmlid}")
                for part in path.split("."):
                    value = getattr(value, part)
                self.assertEqual(value, expected)

    def test_return_links(self):
        """Encadeamento compra/devolução via return_fiscal_operation_id."""
        for op, ret in RETURN_LINKS:
            with self.subTest(op=op):
                self.assert_return_link(f"{M}.{op}", f"{M}.{ret}")

    def test_core_purchase_lines_still_selected(self):
        """No line of this catalog is added to the core purchase operations, so
        a service bought from a contributor keeps the core line."""
        partner = self.partner_interno.copy()
        # written after the copy: the fiscal profile inverse resets it
        partner.ind_ie_dest = "1"
        cases = [
            ("fo_compras", "issqn", "fo_compras_servico"),
            ("fo_compras", "icms", "fo_compras_servico_ind"),
        ]
        for operation, icms_or_issqn, expected in cases:
            with self.subTest(operation=operation, icms_or_issqn=icms_or_issqn):
                product = self.env["product.product"].create(
                    {
                        "name": f"Serviço {icms_or_issqn}",
                        "fiscal_type": "09",
                        "tax_icms_or_issqn": icms_or_issqn,
                    }
                )
                line = self.env.ref(f"{M}.{operation}").line_definition(
                    self.company, partner, product
                )
                self.assertEqual(line, self.env.ref(f"{M}.{expected}"))

    def test_complementar_icms_line_by_product_type(self):
        """The ICMS complementary invoice has a line for own production and
        one for resale."""
        partner = self.partner_interno.copy()
        # written after the copy: the fiscal profile inverse resets it
        partner.ind_ie_dest = "1"
        operation = self.env.ref(f"{M}.fo_complementar_icms")
        for product_type, expected in (
            ("04", "fo_complementar_icms_line"),
            ("00", "fo_complementar_icms_revenda"),
        ):
            with self.subTest(product_type=product_type):
                product = self.env["product.product"].create(
                    {
                        "name": f"Produto {product_type}",
                        "fiscal_type": product_type,
                        "tax_icms_or_issqn": "icms",
                    }
                )
                line = operation.line_definition(self.company, partner, product)
                self.assertEqual(line, self.env.ref(f"{M}.{expected}"))

    def test_declared_cst_is_the_one_of_the_tax(self):
        """O CST da nota vem do imposto pela direção, não da definição."""
        operations = self.env["l10n_br_fiscal.operation"]
        for xmlid in OPERATIONS:
            operations |= self.env.ref(f"{M}.{xmlid}")
        for definition in operations.line_ids.tax_definition_ids:
            line = definition.fiscal_operation_line_id
            with self.subTest(line=line.name, group=definition.tax_group_id.name):
                self.assertEqual(
                    definition.tax_id.cst_from_tax(
                        line.fiscal_operation_id.fiscal_operation_type
                    ),
                    definition.cst_id,
                )
