# Copyright (C) 2026 KMEE
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html
"""Testes data-driven do catálogo de operações: comex / armazem."""

from odoo.tests import tagged

from .operation_catalog_common import OperationCatalogCommon

M = "l10n_br_fiscal"

CFOP_CASES = [
    ("fo_remessa_export_producao", "5501", "6501", None),
    ("fo_remessa_export_revenda", "5502", "6502", None),
    ("fo_retorno_remessa_export_line", "1501", "2501", None),
    ("fo_remessa_deposito_line", "5905", "6905", None),
    ("fo_retorno_deposito_line", "1906", "2906", None),
    ("fo_remessa_vasilhame_line", "5920", "6920", None),
    ("fo_retorno_vasilhame_line", "1921", "2921", None),
    ("fo_entrada_vasilhame_line", "1920", "2920", None),
    ("fo_devolucao_vasilhame_line", "5921", "6921", None),
    ("fo_entrada_deposito_line", "1905", "2905", None),
    ("fo_retorno_depositante_line", "5906", "6906", None),
    ("fo_retorno_simbolico_depositante_line", "5907", "6907", None),
    ("fo_remessa_conta_ordem_depositante_line", "5923", "6923", None),
    ("fo_retorno_simbolico_deposito_line", "1907", "2907", None),
]

# linhas sem product_type: embalagem (02) e produto acabado (04) acham a linha
SINGLE_LINE_CASES = [
    "fo_remessa_deposito_line",
    "fo_retorno_deposito_line",
    "fo_remessa_vasilhame_line",
    "fo_retorno_vasilhame_line",
    "fo_entrada_vasilhame_line",
    "fo_devolucao_vasilhame_line",
    "fo_entrada_deposito_line",
    "fo_retorno_depositante_line",
    "fo_retorno_simbolico_depositante_line",
    "fo_remessa_conta_ordem_depositante_line",
    "fo_retorno_simbolico_deposito_line",
    "fo_retorno_remessa_export_line",
    "fo_baixa_estoque_line",
]

RETURN_LINKS = [
    ("fo_remessa_export", "fo_retorno_remessa_export"),
    ("fo_remessa_deposito", "fo_retorno_deposito"),
    ("fo_remessa_vasilhame", "fo_retorno_vasilhame"),
    ("fo_entrada_vasilhame", "fo_devolucao_vasilhame"),
    ("fo_entrada_deposito", "fo_retorno_depositante"),
]

TAX_DEF_CASES = [
    ("fo_remessa_export_producao", {"ICMS": "50", "IPI": "55", "PIS": "49"}, [], []),
    ("fo_baixa_estoque_line", {"ICMS": "90", "IPI": "99", "PIS": "49"}, [], []),
    ("fo_remessa_deposito_line", {"IPI": "53", "PIS": "08"}, ["ICMS"], []),
    (
        "fo_retorno_deposito_line",
        {"IPI": "03", "PIS": "98", "COFINS": "98"},
        ["ICMS"],
        [],
    ),
    ("fo_entrada_vasilhame_line", {"ICMS": "40", "IPI": "03", "PIS": "98"}, [], []),
    ("fo_retorno_remessa_export_line", {"IPI": "05", "COFINS": "98"}, [], []),
    ("fo_remessa_vasilhame_line", {"ICMS": "40", "PIS": "08"}, [], ["ICMS"]),
    ("fo_retorno_vasilhame_line", {"ICMS": "40"}, [], []),
    ("fo_devolucao_vasilhame_line", {"ICMS": "40"}, [], []),
    ("fo_entrada_deposito_line", {"IPI": "03", "PIS": "98"}, ["ICMS"], []),
    (
        "fo_retorno_depositante_line",
        {"IPI": "53", "PIS": "08", "COFINS": "08"},
        ["ICMS"],
        [],
    ),
    (
        "fo_retorno_simbolico_depositante_line",
        {"ICMS": "41", "PIS": "08"},
        [],
        ["ICMS"],
    ),
    ("fo_remessa_conta_ordem_depositante_line", {"PIS": "08"}, ["ICMS"], []),
    ("fo_retorno_simbolico_deposito_line", {"ICMS": "41", "PIS": "98"}, [], ["ICMS"]),
    ("fo_retorno_depositante_line_sn", {"ICMS - Simples Nacional": "400"}, [], []),
    ("fo_remessa_vasilhame_line_sn", {"ICMS - Simples Nacional": "400"}, [], []),
    ("fo_baixa_estoque_line_sn", {"ICMS - Simples Nacional": "900"}, [], []),
]


OPERATIONS = [
    "fo_remessa_export",
    "fo_retorno_remessa_export",
    "fo_baixa_estoque",
    "fo_remessa_deposito",
    "fo_retorno_deposito",
    "fo_remessa_vasilhame",
    "fo_retorno_vasilhame",
    "fo_devolucao_vasilhame",
    "fo_entrada_vasilhame",
    "fo_retorno_depositante",
    "fo_entrada_deposito",
    "fo_retorno_simbolico_depositante",
    "fo_remessa_conta_ordem_depositante",
    "fo_retorno_simbolico_deposito",
]

# depósito na mesma UF: não incidência pelo CFOP interno (Convênio SINIEF s/n de
# 1970); o interestadual não tem definição e toma o ICMS do regulamento
CFOP_ICMS_NT = ["5905", "1905", "5906", "1906", "5923"]
CFOP_ICMS_REGULATION = ["6905", "2905", "6906", "2906", "6923"]

# linha, ICMS tributado na operação interestadual
DEPOSIT_ICMS_CASES = [
    ("fo_remessa_deposito_line", True),
    ("fo_retorno_depositante_line", True),
    ("fo_entrada_deposito_line", True),
    ("fo_retorno_deposito_line", True),
    ("fo_remessa_conta_ordem_depositante_line", True),
    ("fo_retorno_simbolico_depositante_line", False),
    ("fo_retorno_simbolico_deposito_line", False),
]


@tagged("post_install", "-at_install", "op_catalog")
class TestCatalogComexArmazem(OperationCatalogCommon):
    def test_cfops(self):
        """CFOP resolvido por destino (interno/interestadual/exportação)."""
        for line, internal, external, export in CFOP_CASES:
            with self.subTest(line=line):
                self.assert_operation_cfops(f"{M}.{line}", internal, external, export)

    def test_return_links(self):
        """Encadeamento remessa/retorno via return_fiscal_operation_id."""
        for op, ret in RETURN_LINKS:
            with self.subTest(op=op):
                self.assert_return_link(f"{M}.{op}", f"{M}.{ret}")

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
        for code in CFOP_ICMS_NT:
            cfop = self.env.ref(f"{M}.cfop_{code}")
            for definition in cfop.tax_definition_ids:
                with self.subTest(cfop=code):
                    self.assertEqual(
                        definition.tax_id.cst_from_tax(cfop.type_in_out),
                        definition.cst_id,
                    )

    def test_deposit_cfop_tax_definitions(self):
        """Só o CFOP interno do depósito define o ICMS (não incidência)."""
        icms_nt = self.env.ref(f"{M}.tax_icms_nt")
        for code in CFOP_ICMS_NT:
            with self.subTest(cfop=code):
                cfop = self.env.ref(f"{M}.cfop_{code}")
                self.assertEqual(cfop.tax_definition_ids.tax_id, icms_nt)
        for code in CFOP_ICMS_REGULATION:
            with self.subTest(cfop=code):
                cfop = self.env.ref(f"{M}.cfop_{code}")
                self.assertFalse(cfop.tax_definition_ids)

    def _map_icms(self, line, partner, product):
        taxes = line.map_fiscal_taxes(
            company=self.company,
            partner=partner,
            product=product,
            nbm=self.env["l10n_br_fiscal.nbm"],
            nbs=self.env["l10n_br_fiscal.nbs"],
            cest=self.env["l10n_br_fiscal.cest"],
            city_taxation_code=self.env["l10n_br_fiscal.city.taxation.code"],
            national_taxation_code=self.env["l10n_br_fiscal.national.taxation.code"],
            service_type=self.env["l10n_br_fiscal.service.type"],
        )["taxes"]
        return taxes.get("icms")

    def test_deposit_icms_by_destination(self):
        """Mesma UF: ICMS não incidente (CST 41); outra UF: ICMS do regulamento,
        exceto no retorno simbólico, que sai sem destaque nos dois casos."""
        self.company.write(
            {
                "tax_framework": "3",
                "icms_regulation_id": self.env.ref(f"{M}.tax_icms_regulation").id,
            }
        )
        product = self.env["product.product"].create(
            {
                "name": "Mercadoria em depósito",
                "fiscal_type": "04",
                "tax_icms_or_issqn": "icms",
                "icms_origin": "0",
                "ncm_id": self.env.ref(f"{M}.ncm_48191000").id,
            }
        )
        for xmlid, taxed_outside in DEPOSIT_ICMS_CASES:
            line = self.env.ref(f"{M}.{xmlid}")
            direction = line.fiscal_operation_id.fiscal_operation_type
            with self.subTest(line=xmlid, partner="interno"):
                icms = self._map_icms(line, self.partner_interno, product)
                self.assertEqual(icms.cst_from_tax(direction).code, "41")
            with self.subTest(line=xmlid, partner="interestadual"):
                icms = self._map_icms(line, self.partner_interestadual, product)
                if taxed_outside:
                    self.assertEqual(icms.cst_from_tax(direction).code, "00")
                    self.assertGreater(icms.percent_amount, 0)
                else:
                    self.assertEqual(icms.cst_from_tax(direction).code, "41")

    def test_line_definition_any_product_type(self):
        partner = self.partner_interno.copy({"name": "Contribuinte SP"})
        partner.ind_ie_dest = "1"
        for fiscal_type in ("02", "04"):
            product = self.env["product.product"].create(
                {"name": f"Produto {fiscal_type}", "fiscal_type": fiscal_type}
            )
            for xmlid in SINGLE_LINE_CASES:
                with self.subTest(line=xmlid, fiscal_type=fiscal_type):
                    expected = self.env.ref(f"{M}.{xmlid}")
                    line = expected.fiscal_operation_id.line_definition(
                        self.company, partner, product
                    )
                    self.assertEqual(line.cfop_internal_id, expected.cfop_internal_id)

    def test_baixa_estoque_so_interna(self):
        """Baixa de estoque (5927) não tem CFOP interestadual: é sempre interna."""
        line = self.env.ref(f"{M}.fo_baixa_estoque_line")
        self.assertEqual(self._cfop_code(line, self.partner_interno), "5927")
        self.assertFalse(line.cfop_external_id)
