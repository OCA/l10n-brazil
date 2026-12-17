Abra _Apuração Assistida > Apurações_ e crie um registro por tributo e período,
no formato `YYYY-MM`. A data de apresentação e o prazo são calculados a partir
do período e da configuração da empresa.

A rotina mensal tem três passos:

1. **Baixar** a apuração apresentada pela administração tributária, com
   _Solicitar Débitos_ e _Solicitar Créditos_. Os dois botões exigem um addon
   de transporte; sem ele, cole o arquivo na solicitação e aplique. Débitos e
   créditos são serviços separados, então uma direção que ainda não foi
   baixada (nem marcada como ausente) não gera divergência de documento só na
   escrituração. O selo da direção volta para em progresso quando uma nova
   solicitação é aberta, mesmo que um arquivo anterior já tenha sido aplicado.
2. **Conciliar** com o escriturado. Cada linha da apuração é casada pela chave
   de acesso a um documento fiscal autorizado e classificada como valor
   diferente, documento só na apuração, documento só na escrituração ou
   crédito não concedido. A aba _Escrituração_ lista o lado do ERP: valor
   esperado, valor do fisco e situação (aguardando download, confere, só no
   ERP ou valor diferente). Cada divergência traz a ação que a corrige, porque
   os ajustes se fazem emitindo documentos fiscais.
3. **Encerrar a revisão local**. Exige que toda divergência esteja tratada ou
   ignorada. Isso não constitui o crédito tributário nem confirma a apuração
   na RFB: o silêncio e a constituição são julgados lá. Tratar um documento
   só na apuração exige vincular o documento fiscal; tratar uma diferença de
   valor (ou um débito só na escrituração) exige vincular a nota de crédito
   ou de débito de ajuste, ou registrar o motivo em Reason; ignorar abre uma
   janela pedindo esse motivo. O mesmo botão, como *Edit Reason*, altera o
   texto enquanto a revisão local ainda não foi encerrada, sem trocar quem
   ignorou nem a data. Depois de encerrada, a divergência, o motivo e o
   saldo a recuperar ficam congelados, e não se inclui divergência à mão.

Uma ação agendada diária avisa os responsáveis quando o prazo se aproxima e
marca o período como expirado depois que ele passa. A expiração local não
constitui o crédito na RFB.

Se uma solicitação aberta não puder avançar ou ser importada, o gerente pode
abrir o registro em _Apuração Assistida > Solicitações_ e usar _Descartar
Solicitação_. A justificativa é obrigatória e o usuário e a data do descarte
ficam gravados. O arquivo e as linhas já importadas são preservados, mas as
tentativas automáticas cessam. Uma solicitação descartada não pode ser
transmitida novamente: abra uma nova pelo período, consumindo a cota diária.
