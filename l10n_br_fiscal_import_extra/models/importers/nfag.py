# Copyright (C) 2026 Akretion (Raphaël Valyi <raphael.valyi@akretion.com.br>)
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

"""NFAg (Nota Fiscal da Água e Saneamento Eletrônica, modelo 75) importer.

Binding structure (nfelib.nfag.bindings.v1_0):
    Nfag
      infNFAg
        ide        (cUF, tpAmb, mod, serie, nNF, cNF, cDV, dhEmi, tpEmis,
                    nSiteAutoriz, cMunFG, finNFAg, tpFat, verProc, ...)
        emit       (CNPJ, xNome, enderEmit)
        dest       (xNome, CNPJ, CPF, enderDest)
        ligacao    (water connection group)
        det[]      (nItem; prod, imposto, gTarif[], gProcRef, infAdProd, ...)
          prod     (indOrigemQtd, gMedicao, cProd, xProd, cClass, tpCategoria,
                    xCategoria, qEconomias, uMed, qFaturada, vItem,
                    fatorPoluicao, vProd, vItemLiq, vProdLiq, indDevolucao)
          imposto  (IBSCBS with CST, cClassTrib; NO ICMS/CFOP in NFAg)
        total      (vProd, vProdLiq, vRetTribTot, vCOFINS, vPIS, vTFS, vTFU,
                    vNF, IBSCBSTot, vTotDFe)
        gFat       (billing group)
        infAdic    (infAdFisco, infCpl[])

NOTE: NFAg lines carry NO CFOP. The fiscal operation has to be picked in
the wizard (default to the company purchase operation).

TODO: implement document_vals and line_vals following base.DocumentImporter.
"""

from .base import DocumentImporter

from nfelib.nfag.bindings.v1_0 import nfag_v1_00  # noqa: F401


class NfagImporter(DocumentImporter):
    """Importer of the NFAg water/sanitation document (modelo 75)."""

    document_type_code = "75"
    root_class_name = "Nfag"
    key_prefix = "NFAG"
    inf_attr = "infNFAg"

    # uMed enum of the NFAg XSD -> Odoo UoM codes (document specific)
    umed_uom_map = {
        # "1": "m3", ...
    }

    # TODO document_vals: ide, emit, dest, ligacao -> utility_contract,
    # gFat billing fields, total.vNF -> amount_total.

    # TODO line_vals: iterate inf.det[]; map prod (cProd, xProd, cClass,
    # uMed, qFaturada, vItem, vProd) and imposto (IBSCBS CST/cClassTrib
    # kept as raw codes for now).
