# @ 2020 Akretion - www.akretion.com.br -
#   Magno Costa <magno.costa@akretion.com.br>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html)

import base64
import datetime
import json
import logging

import requests

from odoo.exceptions import UserError

from odoo.addons.account_move_base_import.parser.file_parser import FileParser

from ..constants.br_cobranca import (
    DICT_SPLIT_PAYMENT_CHAR_FIELDS,
    DICT_SPLIT_PAYMENT_VALUE_FIELDS,
    TIMEOUT,
    get_brcobranca_api_url,
)

logger = logging.getLogger(__name__)

dict_brcobranca_bank = {
    "001": "banco_brasil",
    "041": "banrisul",
    "085": "ailos",
    "237": "bradesco",
    "104": "caixa",
    "399": "hsbc",
    "341": "itau",
    "033": "santander",
    "748": "sicredi",
    "004": "banco_nordeste",
    "021": "banestes",
    "756": "sicoob",
    "136": "unicred",
}


class CNABFileParser(FileParser):
    """CNAB parser that use a define format in CNAB to import
    bank statement.
    """

    def __init__(self, journal, *args, **kwargs):
        # The name of the parser as it will be called
        self.parser_name = journal.import_type
        # The result as a list of row. One row per line of data in the file,
        # but not the commission one!
        self.result_row_list = None
        # The file buffer on which to work on
        self.filebuffer = None
        # The profile record to access its parameters in any parser method
        self.journal = journal
        self.move_date = None
        self.move_name = None
        self.move_ref = None
        self.support_multi_moves = None
        self.commission_field = None
        self.env = journal.env
        self.bank = self.journal.bank_account_id.bank_id
        self.cnab_return_events = []

    @classmethod
    def parser_for(cls, parser_name):
        if parser_name == "cnab400":
            return parser_name == "cnab400"
        elif parser_name == "cnab240":
            return parser_name == "cnab240"

    def parse(self, filebuffer):
        files = {"data": base64.b64decode(filebuffer)}

        data = self._get_brcobranca_retorno(files)

        self.result_row_list = self.process_return_file(data)

        yield self.result_row_list

    def _get_brcobranca_retorno(self, files):
        bank_name_brcobranca = dict_brcobranca_bank[self.bank.code_bc]
        brcobranca_api_url = get_brcobranca_api_url(self.env)
        # Ex.: "http://boleto_cnab_api:9292/api/retorno"
        brcobranca_service_url = brcobranca_api_url + "/api/retorno"
        logger.info(
            "Connecting to %s to get CNAB-RETORNO of file name %s",
            brcobranca_service_url,
            self.env.context.get("file_name"),
        )
        res = requests.post(
            brcobranca_service_url,
            data={
                "type": self.journal.import_type,
                "bank": bank_name_brcobranca,
            },
            files=files,
            timeout=TIMEOUT,
        )

        if res.status_code != 201:
            raise UserError(res.text)

        data = res.json()
        if isinstance(data, str):
            data = json.loads(data)

        return data

    def _get_date_format(self, bank_name_brcobranca):
        # TODO: Idealmente o JSON de Retorno do BRCobranca deveria vir
        #  padronizado para não ser necessário ser feito esse tratamento aqui
        if bank_name_brcobranca in ("ailos", "santander", "sicredi") or (
            bank_name_brcobranca == "itau" and self.parser_name == "cnab240"
        ):
            # No Banco AILOS, Santander, Sicredi, e no Itau no CNAB 240 (o
            # CNAB 400 do Itau continua com 2 digitos), o formato da Data é
            # completo com os 4 digitos.
            zeros_date = "00000000"
            date_format = "%d%m%Y"
        else:
            # Outros Bancos mapeados é apenas 2 digitos.
            zeros_date = "000000"
            date_format = "%d%m%y"

        return zeros_date, date_format

    def process_return_file(self, data):
        #          Forma de Lançamento do Retorno
        # Em caso de Pagamento/Liquidação é feita a criação de uma Entrada de
        # Diário para cada linha do arquivo CNAB com os valores de desconto,
        # juros/mora, tarifa bancaria, abatimento, valor total
        #
        # Quando marcada a opção de Reconciliação Automatica no Diário
        # a Fatura será Reconciliada e a Entrada de Diário será movida
        # para o status Lançado

        #          Valor Recebido diferente do Valor no Odoo
        # Para que a Fatura/Nota Fiscal no Odoo seja completamente reconciliada
        # e o seu status seja alterado de Aberto para Pago é preciso que
        # a soma dos lançamentos(account.move.line) criados sejam iguais ao
        # valor da account_move_line em aberto.
        #
        #                      Valor Menor
        # Os valores de Desconto e Abatimento estão sendo adicionados no
        # lançamento referente ao pagamento para que o valor total fique
        # igual, exemplo:
        #        Odoo               Valores arquivo CNAB
        #    Valor Odoo   | Valor Recebido | Valor Abatimento |Valor Desconto
        #       100       |     80         |       10         |     10
        #
        # O Valor Recebido a ser lançado será 100.
        #
        # Caso o valor ainda seja menor nada pode ser feito aqui, pois
        # significa que o cliente pagou um valor menor sem relação com o
        # Abatimento e ou Desconto e que ainda está em Aberto junto ao banco.
        # TODO: Existe a possibilidade de Pagar um valor menor junto ao banco ?
        # Se for preciso Baixar esse valor o processo deverá ser utilizar o
        # wizard de atualizações do CNAB, na account.move.line referente,
        # pedindo a Baixa do Título o que irá gerar um nova Linha/Instrução
        # CNAB a ser enviada ao Banco.
        #
        #                   Valor Maior
        # Caso comum onde o devido o valor de Juros Mora/Multa faz com que
        # os valores fiquem diferentes, exemplo:
        #        Odoo               Valores arquivo CNAB
        #    Valor Odoo   | Valor Recebido | Juros Mora + Multa*
        #       100       |     110        |       10
        #
        # O Valor Recebido a ser lançado será 100.
        # *valores vem somados no CNAB Unicred 400, seria um padrão ?
        #
        # Não é possível relacionar esse lançamento contabil diretamente isso
        # causa erro, seria preciso "Cancelar o Lançamento" da account.move(
        # referente a invoice que gerou o CNAB) é criar uma nova linha
        # assim aumentando o valor original da Fatura, na primeira linha que
        # fosse recebida esse processo até poderia funcionar mas no caso de uma
        # segunda, terceira, etc acredito que o programa já não permitiria mais
        # Cancelar o Lançamento existindo reconciliações parciais.
        # Por isso Nesse caso é preciso alterar o Valor Recebido
        # ( Valor Recebido - Valor Juros Mora/Multa )
        # TODO: Deveria existir uma forma de mostrar o Valor de Juros/Multa na
        #  tela da Fatura/Invoice, e assim o usuário poder visualizar isso ?
        # Porque não vai existir um relacionamento direto de conciliação,
        # apenas a referencia no bank_payment_line_id da account.move.line,
        # e caso se queira saber os detalhes será preciso olhar a Entrada de
        # Diário referente.

        # Lista com os dados q poderão ser usados
        # na criação das account move line
        result_row_list = []

        bank_name_brcobranca = dict_brcobranca_bank[self.bank.code_bc]

        allowed_registration_code = self._get_allowed_registration_code(
            bank_name_brcobranca
        )

        for linha_cnab in data:
            if int(linha_cnab["codigo_registro"]) != allowed_registration_code:
                # Bradesco
                # Existe o codigo de registro 9 que eh um totalizador
                # porem os campos estao colocados em outras posicoes
                # que nao estao mapeadas no BRCobranca
                # Itau
                # 9 - Registro Trailer do Arquivo
                # 4 e 5 - Registro de Detalhe (Opcional)
                # continue
                continue

            valor_titulo = self.cnab_str_to_float(linha_cnab["valor_titulo"])

            zeros_date, date_format = self._get_date_format(bank_name_brcobranca)

            data_ocorrencia = self._get_occurrence_date(
                linha_cnab, date_format, zeros_date
            )

            cod_ocorrencia = str(linha_cnab["codigo_ocorrencia"])
            # Cada Banco pode possuir um Codigo de Ocorrencia distinto,
            # mesmo no caso do 240, ver Unicred na pasta de dados do
            # l10n_br_account_payment_order
            payment_method_cnab = self.env["account.payment.method"].search(
                [("payment_type", "=", "inbound"), ("code", "=", self.parser_name[4:7])]
            )

            descricao_ocorrencia = self._get_occurrence_description(
                payment_method_cnab, cod_ocorrencia
            )

            nosso_numero_sem_zeros = self._get_own_number_without_zfill(
                linha_cnab, bank_name_brcobranca
            )

            # Podem existir sequencias do nosso numero/own_number iguais entre
            # bancos diferentes, porém os Diario/account.journal
            # não pode ser o mesmo.
            account_move_line = self.env["account.move.line"].search(
                [
                    ("own_number_without_zfill", "=", nosso_numero_sem_zeros),
                    ("journal_payment_mode_id", "=", self.journal.id),
                ]
            )

            if len(account_move_line) > 1:
                # O mesmo Nosso Número pode acabar se repetindo no Diário,
                # ex.: sequência reiniciada/recriada, mais de um Modo de
                # Pagamento usando o mesmo Diário ou dados migrados. É usado
                # o título ainda em Aberto para evitar o erro
                # "Expected singleton" e uma baixa indevida.
                account_move_line = account_move_line.filtered(
                    lambda aml: not aml.reconciled and aml.amount_residual
                )
                if len(account_move_line) > 1:
                    # O Seu Número/Número do Documento vai na Remessa e volta
                    # no Retorno, podendo ser usado como desempate.
                    seu_numero = str(linha_cnab.get("documento_numero") or "").strip()
                    account_move_line = account_move_line.filtered_domain(
                        [("document_number", "=", seu_numero)]
                    )
                if len(account_move_line) > 1:
                    account_move_line = account_move_line.browse()

            # Linha não encontrada
            if not account_move_line:
                self.cnab_return_events.append(
                    {
                        "occurrences": descricao_ocorrencia,
                        "occurrence_date": data_ocorrencia,
                        "str_motiv_a": " * - BOLETO NÃO ENCONTRADO.",
                        "own_number": linha_cnab["nosso_numero"],
                        "your_number": linha_cnab["documento_numero"],
                        "title_value": valor_titulo,
                    }
                )
                continue

            payment_lines = self.env["account.payment.line"].search(
                [
                    ("move_line_id", "=", account_move_line.id),
                    ("state", "not in", ["cancel", "draft"]),
                ],
            )

            # Codigos de Movimento de Retorno - Liquidação
            cnab_liq_move_code = []
            for move_code in account_move_line.cnab_config_id.liq_return_move_code_ids:
                cnab_liq_move_code.append(move_code.code)

            favored_bank_account = (
                account_move_line.payment_mode_id.fixed_journal_id.bank_account_id
            )

            due_date = False
            # as vezes o vencimento pode ser branco
            if (
                linha_cnab.get("data_vencimento")
                and linha_cnab.get("data_vencimento") != zeros_date
            ):
                due_date = datetime.datetime.strptime(
                    str(linha_cnab.get("data_vencimento")), date_format
                ).date()

            cnab_return_log_event = {
                "occurrences": descricao_ocorrencia,
                "occurrence_date": data_ocorrencia,
                "own_number": account_move_line.own_number,
                "your_number": account_move_line.document_number,
                "title_value": valor_titulo,
                "payment_line_ids": payment_lines.ids,
                "invoice_id": account_move_line.move_id.id,
                "due_date": due_date,
                "move_line_id": account_move_line.id,
                "company_title_identification": linha_cnab["documento_numero"]
                or account_move_line.document_number,
                "favored_bank_account_id": favored_bank_account.id,
                # TODO: Campo Segmento é referente ao CNAB 240, o
                #  BRCobranca parece não informar esse campo no retorno,
                #  é preciso validar isso nesse caso.
                # 'segmento': evento.servico_segmento,
                # 'favorecido_nome':
                #    obj_account_move_line.company_id.partner_id.name,
                # 'tipo_moeda': evento.credito_moeda_tipo,
            }
            # Dados do Split Payment do IBS/CBS (Segmentos X-03 e X-04)
            cnab_return_log_event.update(self._get_split_payment_event_vals(linha_cnab))

            # Caso de Pagamento deve criar os Lançamentos de Diário
            if cod_ocorrencia in cnab_liq_move_code:
                row_list, log_event_payment = self._get_accounting_entries(
                    linha_cnab, account_move_line, payment_lines
                )
                if row_list:
                    result_row_list.append(row_list)
                cnab_return_log_event.update(log_event_payment)
            else:
                # Nos codigos de retorno cadastrados no Data do modulo
                # l10n_br_account_payment_order o 02 se refere a
                # Entrada Confirmada e 03 Entrada Rejeitada.
                # TODO: Estou considerando que seja um padrão, existem
                #  exceções ?
                #  Caso exista será preciso criar o campo no payment.mode
                #  para informa-lo como nos outros casos.
                if cod_ocorrencia == "02":
                    account_move_line.cnab_state = "accepted"
                elif cod_ocorrencia == "03":
                    # TODO - algo a mais a ser feito ?
                    account_move_line.cnab_state = "not_accepted"
                elif self.bank.code_bc == "004" and cod_ocorrencia == "51":
                    # Caso Banco Nordeste, não tem caso 03
                    account_move_line.cnab_state = "not_accepted"

            # Inclui o LOG do Evento CNAB
            self.cnab_return_events.append(cnab_return_log_event)

        return result_row_list

    def _get_allowed_registration_code(self, bank_name_brcobranca):
        if bank_name_brcobranca in ("ailos", "santander", "sicredi") or (
            bank_name_brcobranca == "itau" and self.parser_name == "cnab240"
        ):
            # No AILOS, Santander, Sicredi e Itau CNAB 240, o código de
            # registro onde ficam as linhas CNAB é o 3.
            allowed_registration_code = 3
        elif bank_name_brcobranca == "banco_brasil":
            # No Banco do Brasil o código do registro principal é o 7.
            # existem registros opcionais porém como não estão mapeados no BRCobrança
            # e serão ignorados aqui. Teoricamente a verificação do código do registro
            # nem deveria se feita aqui, cada dict retornado da lib era pra representar
            # um registro completo do boleto. Esse tratamento deveria estar lá.
            allowed_registration_code = 7
        else:
            allowed_registration_code = 1

        return allowed_registration_code

    def _get_occurrence_date(self, linha_cnab, date_format, zeros_date):
        # Idealmente o campo data_ocorrencia deve vir mapeado no JSON
        if (
            linha_cnab.get("data_ocorrencia")
            and linha_cnab.get("data_ocorrencia") != zeros_date
        ):
            data_ocorrencia = datetime.datetime.strptime(
                str(linha_cnab.get("data_ocorrencia")), date_format
            ).date()
        elif (
            linha_cnab.get("data_credito")
            and linha_cnab.get("data_credito") != zeros_date
        ):
            # Tenta usar a data de credito como refererencia,
            # se isso ocorre em uma caso especifico é algo a ser verificado
            # no BRCobranca se é possível mapear o campo data_ocorrencia
            data_ocorrencia = datetime.datetime.strptime(
                str(linha_cnab.get("data_credito")), date_format
            ).date()
        else:
            # Nada encontrado usa Hoje, teria mais algum campo que poderia
            # ser usado?
            data_ocorrencia = datetime.date.today()

        return data_ocorrencia

    def _get_occurrence_description(self, payment_method_cnab, cod_ocorrencia):
        cnab_return_move_code = self.env["l10n_br_cnab.code"].search(
            [
                ("bank_ids", "in", self.bank.id),
                ("payment_method_ids", "in", payment_method_cnab.id),
                ("code", "=", cod_ocorrencia),
                ("code_type", "=", "return_move_code"),
            ]
        )
        if cnab_return_move_code:
            descricao_ocorrencia = cod_ocorrencia + "-" + cnab_return_move_code.name
        else:
            descricao_ocorrencia = (
                cod_ocorrencia + "-" + "CÓDIGO DA DESCRIÇÃO NÃO ENCONTRADO"
            )

        return descricao_ocorrencia

    def _get_own_number_without_zfill(self, linha_cnab, bank_name_brcobranca):
        # Nosso numero vem com o Digito Verificador
        # ex.: 00000000000002010

        # Com exceção no itaú(341) que já vem sem o dígito verificador.
        if self.bank.code_bc == "341":
            nosso_numero_sem_dig = linha_cnab["nosso_numero"]
        elif bank_name_brcobranca == "ailos":
            # no AILOS o nosso número vem concatenado com o número da conta
            # porém o que importa aqui é apenas os últimos 9 digitos que é
            # de fato a sequência númerica.
            nosso_numero_sem_dig = linha_cnab["nosso_numero"][-9:]
        elif bank_name_brcobranca == "banco_brasil":
            # no banco do brasil o nosso numero vem concatenado com o código de
            # convênio, sendo apenas os últimos 10 dígitos a sequencia do nosso
            # número usado para procurar o move line.
            nosso_numero_sem_dig = linha_cnab["nosso_numero"][-10:]
        elif bank_name_brcobranca == "sicredi":
            # O Sicredi envia o Nosso Número no retorno no formato:
            # AA + Byte + Sequência + DV.
            # Para localizar o título no Odoo, utilizamos apenas a sequência.
            nosso_numero = linha_cnab["nosso_numero"][:-1]  # Remove DV
            nosso_numero_sem_dig = nosso_numero[3:]  # Remove AA + Byte
        else:
            nosso_numero_sem_dig = linha_cnab["nosso_numero"][:-1]

        # No arquivo de retorno do CNAB o campo pode ter um tamanho
        # diferente, o tamanho do campo é preenchido na totalidade
        # com zeros a esquerda, e no odoo o tamanho do sequencial pode
        # estar diferente
        # ex.: retorno cnab 0000000000000201 own_number 0000000201
        #
        # O campo own_number_without_zfill foi a forma que encontrei
        # para poder fazer um search o nosso_numero_cnab_retorno.lstrip("0") e
        # ter algo:
        # ex.:
        # arquivo retorno cnab 201 own_number_without_zfill 201
        #
        # É usado o lstrip() para manter os zeros a direita, exemplo:
        #  Valor '0000000090'
        #    | strip | rstrip    | lstrip |
        #    |   9   | 000000009 |   90   |
        #  Valor '00000000201'
        #    | strip | rstrip      | lstrip |
        #    |  201  | 00000000201 |   201  |

        return nosso_numero_sem_dig.lstrip("0")

    def _get_split_payment_event_vals(self, linha_cnab):
        """Dados do Split Payment do IBS/CBS dos registros Segmento X-03 e X-04.

        O BRCobranca informa esses dados em todas as linhas de título do
        retorno e devolve vazio quando o arquivo não tem os registros
        opcionais Segmento X-03/X-04, por isso apenas os campos preenchidos
        entram no Evento do Retorno. Veja
        https://github.com/OCA/l10n-brazil/issues/5146 .
        """
        char_field_pairs = DICT_SPLIT_PAYMENT_CHAR_FIELDS.items()
        value_field_pairs = DICT_SPLIT_PAYMENT_VALUE_FIELDS.items()
        vals = {
            event_field: linha_cnab[brcobranca_key]
            for brcobranca_key, event_field in char_field_pairs
            if linha_cnab.get(brcobranca_key)
        }
        vals.update(
            {
                event_field: self.cnab_str_to_float(linha_cnab[brcobranca_key])
                for brcobranca_key, event_field in value_field_pairs
                if linha_cnab.get(brcobranca_key)
            }
        )
        return vals

    def _get_accounting_entries(self, linha_cnab, account_move_line, payment_lines):
        row_list = []
        bank_name_brcobranca = dict_brcobranca_bank[self.bank.code_bc]
        valor_recebido = (
            valor_desconto
        ) = valor_juros_mora = valor_abatimento = valor_tarifa = 0.0

        if linha_cnab["valor_recebido"]:
            # Campo Valor Recebido vem com o Valor da Tarifa:
            # valor recebido = valor pago + valor da tarifa
            valor_recebido = self.cnab_str_to_float(linha_cnab["valor_recebido"])

        zeros_date, date_format = self._get_date_format(bank_name_brcobranca)

        if linha_cnab["data_credito"] == zeros_date or not linha_cnab["data_credito"]:
            data_credito = linha_cnab["data_credito"]
            if bank_name_brcobranca == "sicredi":
                if linha_cnab["codigo_ocorrencia"] in ["02", "09"]:
                    # No Sicredi (CNAB 240),
                    # os códigos de movimento que não possuem Data do Crédito
                    # são os códigos 02 e 09 e portanto a data de crédito
                    # deve ser a mesma da ocorrência.
                    data_credito = self._get_occurrence_date(
                        linha_cnab, date_format, zeros_date
                    )
        else:
            data_credito = datetime.datetime.strptime(
                str(linha_cnab["data_credito"]), date_format
            ).date()

        cnab_config = account_move_line.payment_mode_id.cnab_config_id
        # Na própria lib o desconto é tratado com duas keys diferentes
        # dependendo do banco e do formato. Também há um erro de escrita que foi tratado
        # aqui porque uma alteração da lib poderia quebrar outras implementações.
        desconto_linha = linha_cnab.get("desconto") or linha_cnab.get(
            "desconto_concedito"
        )
        if desconto_linha:
            valor_desconto = self.cnab_str_to_float(desconto_linha)
            if valor_desconto > 0.0:
                row_list.append(
                    {
                        "name": "Desconto (boleto) "
                        + account_move_line.document_number,
                        "debit": valor_desconto,
                        "credit": 0.0,
                        "account_id": cnab_config.discount_account_id.id,
                        "type": "desconto",
                        "payment_line_ids": payment_lines.ids,
                        "cnab_returned_ref": account_move_line.document_number,
                    }
                )

                row_list.append(
                    {
                        "name": "Desconto (boleto) "
                        + account_move_line.document_number,
                        "debit": 0.0,
                        "credit": valor_desconto,
                        "type": "desconto",
                        "account_id": self.journal.default_account_id.id,
                        "partner_id": account_move_line.partner_id.id,
                        "payment_line_ids": payment_lines.ids,
                        "cnab_returned_ref": account_move_line.document_number,
                    }
                )

        # Valor Juros Mora - valor de mora e multa pagos pelo sacado
        if linha_cnab.get("juros_mora"):
            valor_juros_mora = self.cnab_str_to_float(linha_cnab["juros_mora"])

            if valor_juros_mora > 0.0:
                row_list.append(
                    {
                        "name": "Valor Juros Mora (boleto) "
                        + account_move_line.document_number,
                        "debit": 0.0,
                        "credit": valor_juros_mora,
                        "type": "juros_mora",
                        "account_id": cnab_config.interest_fee_account_id.id,
                        "partner_id": account_move_line.partner_id.id,
                        "payment_line_ids": payment_lines.ids,
                        "cnab_returned_ref": account_move_line.document_number,
                    }
                )

                row_list.append(
                    {
                        "name": "Valor Juros Mora (boleto) "
                        + account_move_line.document_number,
                        "debit": valor_juros_mora,
                        "credit": 0.0,
                        "account_id": self.journal.default_account_id.id,
                        "journal_id": account_move_line.journal_id.id,
                        "type": "juros_mora",
                        "partner_id": account_move_line.partner_id.id,
                        "payment_line_ids": payment_lines.ids,
                        "cnab_returned_ref": account_move_line.document_number,
                    }
                )

        # Valor Tarifa
        if linha_cnab.get("valor_tarifa"):
            valor_tarifa = self.cnab_str_to_float(linha_cnab["valor_tarifa"])

            if valor_tarifa > 0.0:
                row_credito = {
                    "name": "Tarifas bancárias (boleto) "
                    + account_move_line.document_number,
                    "debit": 0.0,
                    "credit": valor_tarifa,
                    "account_id": self.journal.default_account_id.id,
                    "type": "tarifa",
                    "partner_id": account_move_line.company_id.partner_id.id,
                    "payment_line_ids": payment_lines.ids,
                    "cnab_returned_ref": account_move_line.document_number,
                }

                # Avoid error in pre commit
                tariff_charge_account = cnab_config.tariff_charge_account_id

                row_debito = {
                    "name": "Tarifas bancárias (boleto) "
                    + account_move_line.document_number,
                    "debit": valor_tarifa,
                    "credit": 0.0,
                    "type": "tarifa",
                    "account_id": tariff_charge_account.id,
                    "payment_line_ids": payment_lines.ids,
                    "cnab_returned_ref": account_move_line.document_number,
                }

                # Passa a chave 'date' APENAS se houver data_credito válida
                if data_credito:
                    row_credito["date"] = data_credito
                    row_debito["date"] = data_credito

                row_list.append(row_credito)
                row_list.append(row_debito)

        # Valor Abatimento
        if linha_cnab.get("valor_abatimento"):
            valor_abatimento = self.cnab_str_to_float(linha_cnab["valor_abatimento"])

            if valor_abatimento:
                row_list.append(
                    {
                        "name": "Abatimento (boleto) "
                        + account_move_line.document_number,
                        "debit": valor_abatimento,
                        "credit": 0.0,
                        "account_id": cnab_config.rebate_account_id.id,
                        "type": "abatimento",
                        "payment_line_ids": payment_lines.ids,
                        "cnab_returned_ref": account_move_line.document_number,
                    }
                )

                row_list.append(
                    {
                        "name": "Abatimento (boleto) "
                        + account_move_line.document_number,
                        "debit": 0.0,
                        "credit": valor_abatimento,
                        "type": "abatimento",
                        "account_id": self.journal.default_account_id.id,
                        "partner_id": account_move_line.partner_id.id,
                        "payment_line_ids": payment_lines.ids,
                        "cnab_returned_ref": account_move_line.document_number,
                    }
                )

        valor_cbs, valor_ibs = self._get_accounting_entries_split_payment(
            row_list, linha_cnab, account_move_line, payment_lines, data_credito
        )

        # Linha da Fatura a ser reconciliada com o Pagamento em Aberto,
        # necessário atualizar o Valor Recebido pois o Odoo não
        # aceita a conciliação nem com um Valor Menor ou Maior.
        valor_recebido_calculado = (
            valor_recebido + valor_desconto + valor_abatimento + valor_cbs + valor_ibs
        ) - valor_juros_mora

        # No itaú(341) o valor recebido (valor principal) já vem com a tarifa descontada
        # precisamos atualizar o valor recebido para que a reconcialiação feche.
        if self.bank.code_bc == "341":
            valor_recebido_calculado += valor_tarifa

        # Evita criar uma linha de liquidação quando o valor recebido
        # calculado é zero, mantendo apenas os lançamentos acessórios
        # (tarifas, descontos, juros etc.).
        if valor_recebido_calculado:
            row_list.append(
                {
                    "name": account_move_line.move_id.name,
                    "debit": 0.0,
                    "credit": valor_recebido_calculado,
                    "move_line": account_move_line,
                    "type": "liquidado",
                    "payment_line_ids": payment_lines.ids,
                    "account_id": account_move_line.account_id.id,
                    "partner_id": account_move_line.partner_id.id,
                    "date": data_credito,
                    "cnab_returned_ref": account_move_line.own_number,
                }
            )

        # CNAB LOG
        log_event_payment = {
            "real_payment_date": data_credito.strftime("%Y-%m-%d"),
            "payment_value": valor_recebido,
            "discount_value": valor_desconto,
            "interest_fee_value": valor_juros_mora,
            "rebate_value": valor_abatimento,
            "tariff_charge": valor_tarifa,
        }
        return row_list, log_event_payment

    def _get_accounting_entries_split_payment(
        self, row_list, linha_cnab, account_move_line, payment_lines, data_credito
    ):
        # Valor Imposto CBS
        valor_cbs = valor_ibs = 0.0
        cnab_config = account_move_line.payment_mode_id.cnab_config_id
        if linha_cnab.get("valor_cbs_informado"):
            valor_cbs = self.cnab_str_to_float(linha_cnab["valor_cbs_informado"])

            if valor_cbs > 0.0:
                row_credito = {
                    "name": "Imposto CBS (boleto) " + account_move_line.document_number,
                    "debit": 0.0,
                    "credit": valor_cbs,
                    "account_id": self.journal.default_account_id.id,
                    "type": "tarifa",
                    "partner_id": account_move_line.company_id.partner_id.id,
                    "payment_line_ids": payment_lines.ids,
                    "cnab_returned_ref": account_move_line.document_number,
                }

                row_debito = {
                    "name": "Imposto CBS (boleto) " + account_move_line.document_number,
                    "debit": valor_cbs,
                    "credit": 0.0,
                    "type": "tarifa",
                    "account_id": cnab_config.cbs_account_id.id,
                    "payment_line_ids": payment_lines.ids,
                    "cnab_returned_ref": account_move_line.document_number,
                }

                # Passa a chave 'date' APENAS se houver data_credito válida
                if data_credito:
                    row_credito["date"] = data_credito
                    row_debito["date"] = data_credito

                row_list.append(row_credito)
                row_list.append(row_debito)

        # Valor Imposto IBS
        if linha_cnab.get("valor_ibs_informado"):
            valor_ibs = self.cnab_str_to_float(linha_cnab["valor_ibs_informado"])

            if valor_ibs > 0.0:
                row_credito = {
                    "name": "Imposto IBS (boleto) " + account_move_line.document_number,
                    "debit": 0.0,
                    "credit": valor_ibs,
                    "account_id": self.journal.default_account_id.id,
                    "type": "tarifa",
                    "partner_id": account_move_line.company_id.partner_id.id,
                    "payment_line_ids": payment_lines.ids,
                    "cnab_returned_ref": account_move_line.document_number,
                }

                row_debito = {
                    "name": "Imposto IBS (boleto) " + account_move_line.document_number,
                    "debit": valor_ibs,
                    "credit": 0.0,
                    "type": "tarifa",
                    "account_id": cnab_config.ibs_account_id.id,
                    "payment_line_ids": payment_lines.ids,
                    "cnab_returned_ref": account_move_line.document_number,
                }

                # Passa a chave 'date' APENAS se houver data_credito válida
                if data_credito:
                    row_credito["date"] = data_credito
                    row_debito["date"] = data_credito

                row_list.append(row_credito)
                row_list.append(row_debito)

        return valor_cbs, valor_ibs

    def cnab_str_to_float(self, value):
        # Até onde vi independente do tamanho do campo os
        # 2 ultimos caracteres se referem ao decimal
        decimal_point = len(value) - 2
        value_float = float(str(value[0:decimal_point] + "." + value[decimal_point:]))
        return value_float

    def get_move_vals(self):
        """This method return a dict of vals that ca be passed to create method
        of statement.
        :return: dict of vals that represent additional infos for the statement
        """
        return {
            # O campo name precisa ser como abaixo ou não ser enviado
            # se não gera erro no metodo _check_unique_sequence_number,
            # na v12 estava indo nesse campo a informação que agora está
            # no campo ref
            # "name": self.move_name or "/",
            # TODO: Precisa de migração?
            "ref": "Retorno CNAB - Banco "
            + self.bank.short_name
            + " - Conta "
            + self.journal.bank_account_id.acc_number,
            "is_cnab": True,
        }

    def get_move_line_vals(self, line, *args, **kwargs):
        """This method must return a dict of vals that can be passed to create
        method of statement line in order to record it. It is the
        responsibility of every parser to give this dict of vals, so each one
        can implement his own way of recording the lines.
            :param:  line: a dict of vals that represent a line of
              result_row_list
            :return: dict of values to give to the create method of statement
              line, it MUST contain at least:
                {
                    'name':value,
                    'date':value,
                    'amount':value,
                    'ref':value,
                    'label':value,
                    'commission_amount':value,
                }
        """
        vals = {
            "name": line["name"] or line.get("source"),
            "credit": line["credit"],
            "debit": line["debit"],
            "partner_id": None,
            "account_id": line["account_id"],
            "already_completed": True,
            "payment_line_ids": line["payment_line_ids"],
            "cnab_returned_ref": line["cnab_returned_ref"],
        }
        if (
            line["type"]
            in ("liquidado", "tarifa", "juros_mora", "desconto", "abatimento")
            and line["credit"] > 0.0
        ):
            vals.update(
                {
                    "partner_id": line["partner_id"],
                }
            )

        return vals
