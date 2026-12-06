# Copyright (C) 2026 Akretion (Raphaël Valyi <raphael.valyi@akretion.com.br>)
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

"""NF3e (Nota Fiscal de Energia Elétrica Eletrônica, modelo 66) importer.

Binding structure (nfelib.nf3e.bindings.v1_0):
    Nf3E
      infNF3e
        ide        (cUF, tpAmb, mod, serie, nNF, cNF, cDV, dhEmi, tpEmis,
                    nSiteAutoriz, cMunFG, finNF3e, verProc, ...)
        emit       (CNPJ, IE, xNome, xFant, enderEmit, ISUFEmit)
        dest       (xNome, CNPJ, CPF, indIEDest, IE, enderDest, ...)
        acessante  (idAcesso, idCodCliente, tpAcesso, xNomeUC, tpClasse,
                    tpSubClasse, tpFase, tpGrpTensao, tpModTar, latGPS,
                    longGPS, codRoteiroLeitura)
        gFat       (CompetFat, dVencFat, dApresFat, dProxLeitura, nFat,
                    codBarras, ...)
        NFdet[]    (one per billed period; each has det[] and chNF3eAnt)
          det[]    (nItem) with a detItem OR a detItemAnt child
            detItem      (prod, imposto, gTarif[], gAdBand[], infAdProd)
            detItemAnt   (values of a previous NF3e, adjustment; skipped
                          for the import, see below)
        total      (vProd, ICMSTot, vRetTribTot, vCOFINS, vPIS, vNF, ...)
        infAdic    (infAdFisco, infCpl[])

    detItem.prod   (indOrigemQtd, gMedicao, cProd, xProd, cClass, CFOP,
                    uMed, qFaturada, vItem, vProd, indDevolucao, ...)
    detItem.imposto (ICMS00/10/20/40/51/60/90 choice + orig, indSemCST,
                    PIS, PISEfet, COFINS, COFINSEfet, retTrib, IBSCBS)

TODO: implement document_vals and line_vals following base.DocumentImporter.
"""

from .base import DocumentImporter

# importing the nfelib binding module registers its dataclasses in the
# xsdata context so XmlParser().from_bytes resolves the {nf3e}NF3e root
from nfelib.nf3e.bindings.v1_0 import nf3e_v1_00  # noqa: F401


class Nf3eImporter(DocumentImporter):
    """Importer of the NF3e energy document (modelo 66)."""

    document_type_code = "66"
    root_class_name = "Nf3E"
    key_prefix = "NF3e"
    inf_attr = "infNF3e"

    # uMed enum of the NF3e XSD -> Odoo UoM codes (document specific)
    umed_uom_map = {
        # "1": "kWh", ...
    }

    # TODO document_vals: ide (number/serie/dhEmi/finNF3e), emit, dest,
    # acessante -> consumption_class_code(tpClasse)/connection_type(tpFase)/
    # tension_group_code(tpGrpTensao)/utility_contract(idAcesso),
    # gFat -> billing_competence/billing_number/billing_due_date,
    # total.vNF -> amount_total.

    # TODO line_vals: iterate inf.NFdet[].det[]; keep only detItem lines
    # (skip detItemAnt adjustment lines); map prod (cProd, xProd, cClass,
    # CFOP, uMed, qFaturada, vItem, vProd) and imposto (ICMS choice, PIS,
    # COFINS, retTrib).
