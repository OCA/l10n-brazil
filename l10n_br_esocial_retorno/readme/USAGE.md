## Instalação

Instale depois do `l10n_br_esocial`. O menu aparece em *eSocial > Transmissão e
retorno > Totalizadores devolvidos*.

## Como os totalizadores chegam

1. Transmita o lote (S-1200, S-1210, S-1299...).
2. Em *Lotes*, use **Consultar** para buscar o processamento. O retorno é
   guardado no lote, e os fragmentos `<tot tipo="S-5001">` que ele contém viram
   linhas de totalizador automaticamente.
3. Abra *Totalizadores devolvidos* e compare: o valor totalizador é a soma dos
   elementos `vlr*` do fragmento, e o fragmento inteiro está na aba do registro.

## Conferência

A comparação que importa é com a sua folha: bases e contribuições do S-5001/
S-5011 contra o que foi declarado no S-1200. Divergência aqui é divergência na
DCTFWeb e no FGTS Digital — resolva antes de fechar a competência seguinte.

## Limite

O módulo **não calcula** totalizador, não assina e não transmite: ele recebe. Se
você precisa gerar os totalizadores, o caminho é a folha (a integração de folha
que a sua empresa usar).
