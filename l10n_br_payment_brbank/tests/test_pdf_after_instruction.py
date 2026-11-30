# Copyright 2026 KMEE
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""The boleto drawn by brbank after the bank accepted an instruction."""

import base64
import contextlib
import dataclasses
import re
import zlib
from decimal import Decimal
from unittest import skipUnless
from unittest.mock import patch

from brbank import Capacidade, Pessoa, TipoInstrucao, Titulo, TituloRegistrado
from brbank.pdf import BoletoPdf, Carteira

from odoo.tests import tagged

from odoo.addons.l10n_br_payment_brbank.models.payment_transaction import (
    _pdf_shows_rebate,
)

from .common import BrbankTransactionCase, in_days
from .fake_bank import FakeAdapter

# Boleto of R$ 15,00 from the Banco do Brasil test set: a valid barcode.
BARCODE_15 = "00195313800000015000000003051284190526000117"
FAKE_PDF = b"%PDF-1.4 fake"
NEW_LIBRARY = _pdf_shows_rebate(BoletoPdf)


@dataclasses.dataclass(frozen=True)
class BoletoPdfWithoutRebate:
    """`brbank.pdf.BoletoPdf` as brbank 0.0.19 has it: no rebate on the slip."""

    titulo: Titulo
    registrado: TituloRegistrado
    carteira: Carteira
    beneficiario: Pessoa | None = None
    instrucoes: tuple[str, ...] = ()


def _drawn_amounts(pdf):
    """Amounts drawn in the PDF, in drawing order."""
    text = ""
    for stream in re.findall(rb"stream\r?\n(.*?)\r?\nendstream", pdf, re.S):
        with contextlib.suppress(zlib.error):
            text += zlib.decompress(stream).decode("latin-1")
    return re.findall(r"\((\d{1,3}(?:\.\d{3})*,\d{2})\) Tj", text)


@tagged("post_install", "-at_install")
class TestPdfAfterInstruction(BrbankTransactionCase):
    def setUp(self):
        super().setUp()
        self.env.company.partner_id.vat = "91300766000147"
        self.tx = self.env["payment.transaction"].create(
            {
                "reference": self.env["payment.transaction"]._compute_reference(
                    "brbank", prefix="TESTE"
                ),
                "provider_id": self.provider.id,
                "payment_method_id": self.provider._brbank_payment_method().id,
                "partner_id": self.partner.id,
                "amount": 15.0,
                "currency_id": self.env.ref("base.BRL").id,
                "operation": "offline",
                "is_boleto_payment": True,
                "due_date": in_days(30),
            }
        )
        self.tx._brbank_register()
        self.assertEqual(self.tx.state, "authorized")
        self.captured = []

    def _send(self, **values):
        instruction = self.env["l10n_br.boleto.instruction"].create(
            dict(values, transaction_id=self.tx.id)
        )
        instruction.action_send()
        self.assertEqual(instruction.state, "done")
        self.assertFalse(self.tx.boleto_pdf)
        return instruction

    def _keep_the_bank_barcode(self):
        """The bank keeps the barcode of the registration (the fake has none)."""
        self.tx.write(
            {"boleto_pdf": False, "digitable_line": False, "barcode": BARCODE_15}
        )

    @contextlib.contextmanager
    def _bank_without_pdf(self):
        with patch.object(FakeAdapter, "capacidades", Capacidade.ALTERACAO):
            self.tx.provider_id.invalidate_recordset(["brbank_supports_pdf"])
            self.tx.invalidate_recordset(["brbank_supports_pdf"])
            yield
        self.tx.provider_id.invalidate_recordset(["brbank_supports_pdf"])
        self.tx.invalidate_recordset(["brbank_supports_pdf"])

    def _capture(self, boletos, config=None):
        self.captured.extend(boletos)
        return FAKE_PDF

    def _render_captured(self):
        """Draw the boleto and return the `BoletoPdf` brbank received."""
        with (
            self._bank_without_pdf(),
            patch("brbank.pdf.gerar_boleto_pdf", side_effect=self._capture),
        ):
            self.assertTrue(self.tx._brbank_fetch_pdf(raise_reason=True))
        self.assertEqual(base64.b64decode(self.tx.boleto_pdf), FAKE_PDF)
        self.assertEqual(len(self.captured), 1)
        return self.captured[0]

    @skipUnless(NEW_LIBRARY, "brbank without the rebate on the slip")
    def test_rebate_shows_document_value_rebate_and_net_amount(self):
        """The drawn slip kept the amount before the accepted rebate."""
        self._send(command="abatimento", amount=5.0)
        self.assertEqual(self.tx.amount, 10.0)
        self._keep_the_bank_barcode()
        with self._bank_without_pdf():
            self.assertTrue(self.tx._brbank_fetch_pdf(raise_reason=True))
        pdf = base64.b64decode(self.tx.boleto_pdf)
        # Receipt and slip: document value, rebate and amount charged.
        self.assertEqual(_drawn_amounts(pdf), ["15,00", "15,00", "5,00", "10,00"])

    @skipUnless(NEW_LIBRARY, "brbank without the rebate on the slip")
    def test_rebates_are_summed(self):
        self._send(command="abatimento", amount=2.0)
        self._send(command="abatimento", amount=3.5)
        boleto = self._render_captured()
        self.assertEqual(boleto.titulo.valor, Decimal("15.00"))
        self.assertEqual(boleto.abatimento, Decimal("5.50"))

    def test_rejected_rebate_is_not_on_the_slip(self):
        self.bank["unsupported"] = {TipoInstrucao.ABATIMENTO}
        instruction = self.env["l10n_br.boleto.instruction"].create(
            {"transaction_id": self.tx.id, "command": "abatimento", "amount": 5.0}
        )
        instruction.action_send()
        self.assertEqual(instruction.state, "rejected")
        self.tx.boleto_pdf = False
        boleto = self._render_captured()
        self.assertEqual(boleto.titulo.valor, Decimal("15.00"))
        self.assertIsNone(getattr(boleto, "abatimento", None))

    def test_extension_shows_the_new_due_date(self):
        new_date = in_days(60)
        self._send(command="prorrogacao", new_due_date=new_date)
        boleto = self._render_captured()
        self.assertEqual(boleto.titulo.vencimento, new_date)
        self.assertEqual(boleto.titulo.valor, Decimal("15.00"))
        self.assertIsNone(getattr(boleto, "abatimento", None))

    def test_without_instruction_the_slip_is_unchanged(self):
        self.tx.boleto_pdf = False
        boleto = self._render_captured()
        self.assertEqual(boleto.titulo.valor, Decimal("15.00"))
        self.assertEqual(boleto.titulo.vencimento, self.tx.due_date)
        self.assertIsNone(getattr(boleto, "abatimento", None))

    def test_library_without_the_rebate_falls_back_to_the_net_amount(self):
        self._send(command="abatimento", amount=5.0)
        with patch("brbank.pdf.BoletoPdf", BoletoPdfWithoutRebate):
            boleto = self._render_captured()
        self.assertIsInstance(boleto, BoletoPdfWithoutRebate)
        self.assertEqual(boleto.titulo.valor, Decimal("10.00"))
