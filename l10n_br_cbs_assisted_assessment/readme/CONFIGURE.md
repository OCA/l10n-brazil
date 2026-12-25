Em _Configurações > Empresas_, abra a empresa e use a aba **Apuração
Assistida**, grupo **Transporte CBS**:

- **Ambiente**: produção restrita (`prr-apuracao-cbs/v2`) ou produção
  (`apuracao-cbs/v2`).
- **Client Id** e **Client Secret**: credenciais Receita Integra da matriz.
  Elas são pedidas por serviço, então não são necessariamente as mesmas da
  DeRE. O manual para gerá-las está em
  <https://arquivos.receitafederal.gov.br> em _Documentos > Técnicos >
  Receita Integra_.
- **Usar Webhook da Apuração CBS**: habilitado por padrão. Desabilite para
  enviar `urlRetorno` vazio e acompanhar a solicitação somente por consulta de
  situação. Esse modo dispensa uma URL pública; mantenha a ação agendada de
  consulta habilitada.
- **URL de Callback**: gerada ao salvar a empresa (e na instalação, para as
  que já existiam) e exibida para copiar quando o webhook está habilitado. Ela
  embute um segredo e é a URL informada como `urlRetorno`. Gire o token se a
  URL vazou; o giro invalida as solicitações ainda em processamento.

Quando o webhook estiver habilitado, estes requisitos vêm do gateway e não são
impostos pelo addon:

- a URL de callback precisa ser alcançável na internet em **HTTPS**, com
  certificado válido. Uma instância atrás de proxy reverso precisa de
  `web.base.url` apontando para o endereço público; uma URL HTTP só gera um
  aviso no log, para a homologação poder ser exercitada numa instância de
  desenvolvimento.
- a URL embute `?db=` com o nome do banco. Com `list_db = False`, o servidor
  não usa esse parâmetro para escolher o banco. O callback só entra se o
  próprio Odoo já tiver resolvido o banco da requisição.

O endpoint de abertura aceita **4 chamadas por dia** por credencial e API e
responde HTTP 429 acima disso. O addon conta as chamadas por empresa e serviço
e recusa ultrapassar a cota. Essa limitação não se aplica aos endpoints de
emissão de DARF, que não fazem parte deste addon.

A Receita recomenda restringir a origem do webhook no firewall, WAF ou gateway
de API. Para produção, a faixa publicada é `189.9.61.23/32`. Confira as faixas
de cada ambiente na documentação antes de criar a regra; o addon não limita o
IP porque o proxy de desenvolvimento e a produção restrita podem usar origens
diferentes.

Há duas ações agendadas. _Consultar e baixar solicitações pendentes_ roda a
cada 15 minutos e vem habilitada; _Abrir as solicitações diárias_ vem
desabilitada e abre as solicitações de débitos, créditos, pagamentos e
recolhimentos do período corrente para cada empresa que tiver credenciais.
