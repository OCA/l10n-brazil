Pré-requisitos nos Correios:

1. **Contrato comercial** (modalidade a faturar) e **cartão de postagem**
   com os serviços habilitados (ex.: 03220 SEDEX, 03298 PAC).
2. Conta no **Meu Correios** vinculada ao CNPJ do contrato.
3. **Código de Acesso às APIs**, gerado no portal CWS
   (<https://cws.correios.com.br> -> *Gestão de acesso a APIs*). Atenção:
   não é a senha do Meu Correios.
4. APIs habilitadas no contrato: **Token, Preço, Prazo e Pré-Postagem**.

No Odoo:

1. Vá em *Inventário -> Configuração -> Métodos de Entrega* e crie (ou
   edite) um método com **Provedor = Correios**.
2. Na aba **Correios**, informe o ambiente (comece por *Sandbox*),
   usuário, código de acesso e cartão de postagem.
3. Clique em **Testar Conexão** para validar as credenciais; o contrato é
   preenchido automaticamente.
4. Clique em **Sincronizar Serviços** para buscar os serviços do cartão e
   escolha o **Serviço** padrão.
5. Garanta que o endereço da empresa/armazém tenha **CEP, cidade e UF**
   preenchidos - ele é usado como remetente.
