- O DANFSe do QWeb (l10n_br_nfse) ainda mostra os valores na moeda da
  fatura (lê doc.amount_* direto).
- A emissão direta pelo ADN (l10n_br_nfse_nacional) converte só o valor do
  serviço e os descontos: retenções e tributos da DPS ficam na moeda da fatura.
- Os campos de comércio exterior da NFS-e municipal do Focus NFe não existem
  na API documentada.
- A movimentação temporária de bens e o MDIC do comExt ficam fixos ("não" e
  "não enviar").
