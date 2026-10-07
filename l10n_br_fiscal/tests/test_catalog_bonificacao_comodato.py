# Copyright (C) 2026 KMEE
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html
"""Testes data-driven do catálogo de operações: bonificacao / comodato."""

from odoo.tests import tagged

from ..constants.fiscal import TAX_DOMAIN_ICMS, TAX_DOMAIN_ISSQN
from .operation_catalog_common import OperationCatalogCommon

M = "l10n_br_fiscal"

CFOP_CASES = [
    ("fo_brinde_line", "5910", "6910", None),
    ("fo_doacao_line", "5910", "6910", None),
    ("fo_amostra_line", "5911", "6911", None),
    ("fo_ent_bonif_line", "1910", "2910", None),
    ("fo_ent_amostra_line", "1911", "2911", None),
    ("fo_remessa_comodato_line", "5908", "6908", None),
    ("fo_entrada_retorno_comodato_line", "1909", "2909", None),
    ("fo_entrada_comodato_line", "1908", "2908", None),
    ("fo_devolucao_comodato_line", "5909", "6909", None),
]

RETURN_LINKS = [
    ("fo_brinde", "fo_ent_bonif"),
    ("fo_amostra", "fo_ent_amostra"),
    ("fo_remessa_comodato", "fo_entrada_retorno_comodato"),
    ("fo_entrada_comodato", "fo_devolucao_comodato"),
    ("fo_doacao", "fo_ent_bonif"),
]

TAX_DEF_CASES = [
    ("fo_brinde_line", {"PIS": "08", "COFINS": "08"}, ["ICMS"], []),
    ("fo_amostra_line", {"ICMS": "40", "IPI": "52", "PIS": "08"}, [], []),
    ("fo_bonificacao_bonificacao", {"PIS": "08", "COFINS": "08"}, [], []),
    ("fo_remessa_comodato_line", {"ICMS": "41", "PIS": "08"}, [], ["ICMS"]),
    ("fo_entrada_comodato_line", {"ICMS": "41"}, [], ["ICMS"]),
    ("fo_locacao_line", {}, ["ICMS", "PIS", "COFINS"], ["ISSQN"]),
]

# operacao: linha do regime normal (a do Simples leva o sufixo _sn)
COMODATO_OPERATIONS = {
    "fo_remessa_comodato": "fo_remessa_comodato_line",
    "fo_entrada_retorno_comodato": "fo_entrada_retorno_comodato_line",
    "fo_entrada_comodato": "fo_entrada_comodato_line",
    "fo_devolucao_comodato": "fo_devolucao_comodato_line",
}


OPERATIONS = [
    "fo_ent_bonif",
    "fo_brinde",
    "fo_doacao",
    "fo_ent_amostra",
    "fo_amostra",
    "fo_entrada_retorno_comodato",
    "fo_remessa_comodato",
    "fo_devolucao_comodato",
    "fo_entrada_comodato",
]

ENTRY_OPERATIONS = [
    "fo_ent_bonif",
    "fo_ent_amostra",
    "fo_entrada_retorno_comodato",
    "fo_entrada_comodato",
]


@tagged("post_install", "-at_install", "op_catalog")
class TestCatalogBonificacaoComodato(OperationCatalogCommon):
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

    def test_line_definition_non_contributor(self):
        """Lines do not restrict the recipient: non-contributors get a line."""
        self.company.tax_framework = "3"
        partner = self.partner_interno.copy({"ind_ie_dest": "9"})
        for line_xmlid in (
            "fo_brinde_line",
            "fo_doacao_line",
            "fo_amostra_line",
            "fo_remessa_comodato_line",
            "fo_entrada_comodato_line",
        ):
            with self.subTest(line=line_xmlid):
                line = self.env.ref(f"{M}.{line_xmlid}")
                product = self.env["product.product"].create(
                    {"name": line_xmlid, "fiscal_type": line.product_type}
                )
                found = line.fiscal_operation_id.line_definition(
                    self.company, partner, product
                )
                self.assertEqual(found, line)

    def test_entry_taxes_follow_the_definitions(self):
        """On the entries, the tax defined on the line prevails over the ones
        of the company, the NCM and the ICMS regulation, with the declared CST."""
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
        for xmlid in ENTRY_OPERATIONS:
            operations |= self.env.ref(f"{M}.{xmlid}")
        lines = operations.line_ids.filtered(
            lambda ln: ln.tax_definition_ids and not ln.company_tax_framework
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

    def _line_for(self, operation_xmlid, tax_framework, partner, product):
        self.company.tax_framework = tax_framework
        return self.env.ref(f"{M}.{operation_xmlid}").line_definition(
            company=self.company, partner=partner, product=product
        )

    def test_comodato_line_definition(self):
        """A linha casa com locatario nao contribuinte e bem de estoque.

        Construtora (nao contribuinte de ICMS) e o locatario tipico e a frota
        de uma locadora costuma ser estoque, nao ativo imobilizado.
        """
        partner = self.partner_interno
        partner.ind_ie_dest = "9"
        product = self.env["product.product"].create(
            {"name": "Betoneira 400 l", "fiscal_type": "00"}
        )
        for operation, line in COMODATO_OPERATIONS.items():
            with self.subTest(operation=operation, regime="normal"):
                self.assertEqual(
                    self._line_for(operation, "3", partner, product),
                    self.env.ref(f"{M}.{line}"),
                )
            with self.subTest(operation=operation, regime="simples"):
                self.assertEqual(
                    self._line_for(operation, "1", partner, product),
                    self.env.ref(f"{M}.{line}_sn"),
                )

    def test_comodato_tax_classification(self):
        """IBS/CBS: CST 410, cClassTrib 410029 (so obrigacao acessoria do ICMS)."""
        for line in COMODATO_OPERATIONS.values():
            for suffix in ("", "_sn"):
                with self.subTest(line=line + suffix):
                    rec = self.env.ref(f"{M}.{line}{suffix}")
                    self.assertEqual(rec.tax_classification_id.code, "410029")
                    self.assertEqual(
                        rec.tax_classification_id.tax_ibs_id.cst_out_id.code, "410"
                    )

    def test_locacao_line(self):
        """Fatura do aluguel: NFS-e, cClassTrib 000001, sem ISS."""
        line = self.env.ref(f"{M}.fo_locacao_line")
        self.assertEqual(line.document_type_id, self.env.ref(f"{M}.document_SE"))
        self.assertEqual(line.get_document_type(self.company).code, "SE")
        self.assertEqual(line.tax_classification_id.code, "000001")
        self.assertFalse(line.cfop_internal_id)

    def test_locacao_map_fiscal_taxes(self):
        """The rent is a service (09): ISSQN not taxed and no ICMS. A goods
        product does not match the rent line."""
        self.company.write(
            {
                "tax_framework": "3",
                "icms_regulation_id": self.env.ref(f"{M}.tax_icms_regulation").id,
            }
        )
        operation = self.env.ref(f"{M}.fo_locacao")
        line = self.env.ref(f"{M}.fo_locacao_line")
        Product = self.env["product.product"]
        rent = Product.create(
            {
                "name": "Aluguel de betoneira",
                "fiscal_type": "09",
                "tax_icms_or_issqn": TAX_DOMAIN_ISSQN,
            }
        )
        self.assertEqual(
            operation.line_definition(self.company, self.partner_interno, rent),
            line,
        )
        taxes = line.map_fiscal_taxes(
            company=self.company,
            partner=self.partner_interno,
            product=rent,
            nbm=self.env["l10n_br_fiscal.nbm"],
            nbs=self.env["l10n_br_fiscal.nbs"],
            cest=self.env["l10n_br_fiscal.cest"],
            city_taxation_code=self.env["l10n_br_fiscal.city.taxation.code"],
            national_taxation_code=self.env["l10n_br_fiscal.national.taxation.code"],
            service_type=self.env["l10n_br_fiscal.service.type"],
        )["taxes"]
        self.assertEqual(taxes.get(TAX_DOMAIN_ISSQN), self.env.ref(f"{M}.tax_issqn_nt"))
        self.assertNotIn(TAX_DOMAIN_ICMS, taxes)
        goods = Product.create(
            {
                "name": "Betoneira",
                "fiscal_type": "00",
                "tax_icms_or_issqn": TAX_DOMAIN_ICMS,
            }
        )
        self.assertFalse(
            operation.line_definition(self.company, self.partner_interno, goods)
        )
