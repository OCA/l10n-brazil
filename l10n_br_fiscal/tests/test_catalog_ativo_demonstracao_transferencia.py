# Copyright (C) 2026 KMEE
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html
"""Testes data-driven do catálogo de operações: ativo / demonstracao / transferencia."""

from odoo.tests import tagged

from .operation_catalog_common import OperationCatalogCommon

M = "l10n_br_fiscal"

CFOP_CASES = [
    ("fo_remessa_ativo_uso_fora_line", "5554", "6554", None),
    ("fo_retorno_ativo_uso_fora_line", "1554", "2554", None),
    ("fo_remessa_ativo_conserto_line", "5915", "6915", None),
    ("fo_retorno_ativo_conserto_line", "1916", "2916", None),
    ("fo_remessa_demonstracao_line", "5912", "6912", None),
    ("fo_retorno_demonstracao_entrada_line", "1913", "2913", None),
    ("fo_retorno_demonstracao_saida_line", "5913", "6913", None),
    ("fo_entrada_demonstracao_line", "1912", "2912", None),
    ("fo_remessa_feira_line", "5914", "6914", None),
    ("fo_transf_saida_producao", "5151", "6151", None),
    ("fo_transf_saida_revenda", "5152", "6152", None),
    ("fo_transf_saida_ativo", "5552", "6552", None),
    ("fo_transf_saida_uso", "5557", "6557", None),
    ("fo_transf_entrada_producao", "1151", "2151", None),
    ("fo_transf_entrada_revenda", "1152", "2152", None),
    ("fo_dev_transf_ent_ind", "1208", "2208", None),
    ("fo_dev_transf_sai_com", "5209", "6209", None),
]

RETURN_LINKS = [
    ("fo_remessa_ativo_uso_fora", "fo_retorno_ativo_uso_fora"),
    ("fo_remessa_demonstracao", "fo_retorno_demonstracao_entrada"),
    ("fo_entrada_demonstracao", "fo_retorno_demonstracao_saida"),
    ("fo_remessa_feira", "fo_retorno_feira"),
    ("fo_transferencia_saida", "fo_devolucao_transferencia_entrada"),
    ("fo_transferencia_entrada", "fo_devolucao_transferencia_saida"),
]

TAX_DEF_CASES = [
    ("fo_remessa_ativo_uso_fora_line", {"ICMS": "41"}, [], ["ICMS"]),
    ("fo_remessa_demonstracao_line", {"ICMS": "50", "IPI": "55", "PIS": "49"}, [], []),
    ("fo_retorno_demonstracao_entrada_line", {"ICMS": "41"}, [], ["ICMS"]),
    ("fo_transf_saida_producao", {"PIS": "49", "COFINS": "49"}, ["ICMS"], []),
    ("fo_transf_saida_ativo", {"ICMS": "90"}, [], ["ICMS"]),
]

ATTR_CASES = [
    ("fo_remessa_ativo_uso_fora_line", "product_type", "08"),
    # conserto: assistência técnica não contribuinte e frota em estoque também
    ("fo_remessa_ativo_conserto_line", "ind_ie_dest", False),
    ("fo_remessa_ativo_conserto_line", "product_type", False),
    ("fo_retorno_ativo_conserto_line_sn", "ind_ie_dest", False),
    ("fo_retorno_ativo_conserto_line_sn", "product_type", False),
]


OPERATIONS = [
    "fo_retorno_ativo_uso_fora",
    "fo_remessa_ativo_uso_fora",
    "fo_retorno_ativo_conserto",
    "fo_remessa_ativo_conserto",
    "fo_retorno_demonstracao_entrada",
    "fo_remessa_demonstracao",
    "fo_retorno_demonstracao_saida",
    "fo_entrada_demonstracao",
    "fo_retorno_mostruario_entrada",
    "fo_remessa_mostruario",
    "fo_retorno_feira",
    "fo_remessa_feira",
    "fo_devolucao_transferencia_entrada",
    "fo_devolucao_transferencia_saida",
    "fo_transferencia_saida",
    "fo_transferencia_entrada",
]


@tagged("post_install", "-at_install", "op_catalog")
class TestCatalogAtivoDemonstracaoTransferencia(OperationCatalogCommon):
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

    def test_attrs(self):
        """Atributos pontuais (finalidade de emissão, tipo fiscal, ISSQN...)."""
        for xmlid, path, expected in ATTR_CASES:
            with self.subTest(xmlid=xmlid, attr=path):
                value = self.env.ref(f"{M}.{xmlid}")
                for part in path.split("."):
                    value = getattr(value, part)
                self.assertEqual(value, expected)

    def test_line_definition(self):
        """Asset for use elsewhere also goes to a non-taxpayer (an employee),
        and demonstration, showroom and fair also take the company's own
        product (04)."""
        # written after the copy: the fiscal profile inverse resets it
        contributor = self.partner_interno.copy()
        contributor.ind_ie_dest = "1"
        non_contributor = self.partner_interno.copy()
        non_contributor.ind_ie_dest = "9"
        cases = [
            ("3", non_contributor, "08", "fo_remessa_ativo_uso_fora_line"),
            ("3", non_contributor, "08", "fo_retorno_ativo_uso_fora_line"),
            ("1", non_contributor, "08", "fo_remessa_ativo_uso_fora_line_sn"),
            ("1", non_contributor, "08", "fo_retorno_ativo_uso_fora_line_sn"),
            ("3", contributor, "04", "fo_remessa_demonstracao_line"),
            ("3", contributor, "04", "fo_entrada_demonstracao_line"),
            ("3", contributor, "04", "fo_retorno_demonstracao_saida_line"),
            ("3", contributor, "04", "fo_retorno_demonstracao_entrada_line"),
            ("1", contributor, "04", "fo_remessa_demonstracao_line_sn"),
            ("1", contributor, "04", "fo_entrada_demonstracao_line_sn"),
            ("3", contributor, "04", "fo_remessa_mostruario_line"),
            ("3", contributor, "04", "fo_retorno_mostruario_entrada_line"),
            ("3", contributor, "04", "fo_remessa_feira_line"),
            ("3", contributor, "04", "fo_retorno_feira_line"),
            ("1", contributor, "04", "fo_remessa_mostruario_line_sn"),
            ("1", contributor, "04", "fo_remessa_feira_line_sn"),
            ("1", contributor, "04", "fo_retorno_feira_line_sn"),
        ]
        for tax_framework, partner, product_type, line_xmlid in cases:
            with self.subTest(line=line_xmlid, tax_framework=tax_framework):
                self.company.tax_framework = tax_framework
                line = self.env.ref(f"{M}.{line_xmlid}")
                product = self.env["product.product"].create(
                    {
                        "name": line_xmlid,
                        "fiscal_type": product_type,
                        "tax_icms_or_issqn": "icms",
                    }
                )
                found = line.fiscal_operation_id.line_definition(
                    self.company, partner, product
                )
                self.assertEqual(found, line)

    def test_entry_taxes_follow_the_definitions(self):
        """On the returns and entries, the tax defined on the line prevails over
        the ones of the company, the NCM and the ICMS regulation, with the
        declared CST."""
        self.company.write(
            {
                "tax_framework": "3",
                "icms_regulation_id": self.env.ref(f"{M}.tax_icms_regulation").id,
            }
        )
        product = self.env["product.product"].create(
            {
                "name": "Bem recebido",
                "fiscal_type": "04",
                "tax_icms_or_issqn": "icms",
                "icms_origin": "0",
                "ncm_id": self.env.ref(f"{M}.ncm_48191000").id,
            }
        )
        operations = self.env["l10n_br_fiscal.operation"]
        for xmlid in OPERATIONS:
            operations |= self.env.ref(f"{M}.{xmlid}")
        lines = operations.line_ids.filtered(
            lambda ln: ln.fiscal_operation_type == "in"
            and ln.tax_definition_ids
            and not ln.company_tax_framework
        )
        self.assertTrue(lines)
        for line in lines:
            for partner in (self.partner_interno, self.partner_interestadual):
                taxes = line.map_fiscal_taxes(
                    company=self.company,
                    partner=partner,
                    product=product,
                    nbm=self.env["l10n_br_fiscal.nbm"],
                    nbs=self.env["l10n_br_fiscal.nbs"],
                    cest=self.env["l10n_br_fiscal.cest"],
                    city_taxation_code=self.env["l10n_br_fiscal.city.taxation.code"],
                    national_taxation_code=self.env[
                        "l10n_br_fiscal.national.taxation.code"
                    ],
                    service_type=self.env["l10n_br_fiscal.service.type"],
                )["taxes"]
                for definition in line.tax_definition_ids:
                    with self.subTest(
                        line=line.name,
                        partner=partner.name,
                        group=definition.tax_group_id.name,
                    ):
                        tax = taxes.get(definition.tax_domain)
                        self.assertEqual(tax, definition.tax_id)
                        self.assertEqual(
                            tax.cst_from_tax(line.fiscal_operation_type),
                            definition.cst_id,
                        )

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
