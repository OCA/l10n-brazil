# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import ValidationError
from odoo.tests import tagged

from .common import DOWN, LOST_ANSWER, MAKE_REQUEST, RedeCommon, authorization, query
from .test_pix import TID, pix_approved, pix_created

TID_CARD = "8345000363484052380"


@tagged("post_install", "-at_install")
class TestRedeRefund(RedeCommon):
    def _paid(self, **values):
        tx = self._create_rede_tx(**values)
        self._send(tx, authorization(amount=int(tx.amount_charged * 100)))
        self.assertEqual(tx.state, "done")
        return tx

    def _refund(self, tx, response, amount=None):
        with patch(MAKE_REQUEST, return_value=response) as request:
            refund = tx._send_refund_request(amount_to_refund=amount)
        return refund, request

    def test_full_refund_returns_what_the_payer_paid(self):
        tx = self._paid(
            installments=3,
            installment_interest_amount=50.0,
            installment_interest_bearer="customer",
        )
        refund, request = self._refund(
            tx, {"returnCode": "359", "returnMessage": "Refund successful"}
        )
        self.assertEqual(
            request.call_args.args,
            (f"transactions/{TID_CARD}/refunds", {"amount": 105000}),
        )
        self.assertEqual(refund.state, "done")
        self.assertEqual(refund.operation, "refund")
        self.assertEqual(refund.amount, -1000.0)

    def test_partial_refund(self):
        tx = self._paid()
        refund, request = self._refund(
            tx, {"returnCode": "359", "refundId": "r-1"}, amount=250.0
        )
        self.assertEqual(request.call_args.args[1], {"amount": 25000})
        self.assertEqual(refund.provider_reference, "r-1")

    def test_refund_in_processing_is_settled_later(self):
        tx = self._paid()
        refund, _request = self._refund(
            tx, {"returnCode": "360", "refundId": "r-2", "cancelId": "786524681"}
        )
        self.assertEqual(refund.state, "pending")
        self.assertEqual(refund.provider_reference, "r-2")
        done = {"refunds": [{"refundId": "r-2", "status": "Done", "amount": 100000}]}
        with patch(MAKE_REQUEST, return_value=done) as consult:
            refund._rede_sync_pending()
        self.assertEqual(consult.call_args.args[0], f"transactions/{TID_CARD}")
        self.assertEqual(refund.state, "done")

    def test_refund_denied_later(self):
        tx = self._paid()
        refund, _request = self._refund(tx, {"returnCode": "360", "refundId": "r-3"})
        response = {"refunds": {"refundId": "r-3", "status": "Denied"}}
        with patch(MAKE_REQUEST, return_value=response):
            refund._rede_sync_refund()
        self.assertEqual(refund.state, "error")

    def test_refund_still_processing_or_unlisted(self):
        tx = self._paid()
        refund, _request = self._refund(tx, {"returnCode": "360", "refundId": "r-4"})
        for refunds in (
            [{"refundId": "r-4", "status": "Processing"}],
            [{"refundId": "other", "status": "Done"}],
            None,
        ):
            with patch(MAKE_REQUEST, return_value={"refunds": refunds}):
                refund._rede_sync_refund()
            self.assertEqual(refund.state, "pending")

    def test_refund_refused(self):
        tx = self._paid()
        with self.assertRaises(ValidationError):
            self._refund(
                tx,
                {"returnCode": "365", "returnMessage": "Partial refund not available."},
            )

    def test_refund_without_id_uses_the_reference(self):
        tx = self._paid()
        refund, _request = self._refund(tx, {"returnCode": "359"})
        self.assertEqual(refund.provider_reference, refund.reference)


@tagged("post_install", "-at_install")
class TestRedeCron(RedeCommon):
    def _age(self, tx, minutes):
        self.env.cr.execute(
            "UPDATE payment_transaction SET create_date = %s WHERE id = %s",
            [fields.Datetime.now() - timedelta(minutes=minutes), tx.id],
        )
        tx.invalidate_recordset(["create_date"])

    def _challenge(self, minutes):
        self.rede.rede_three_d_secure = "optional"
        tx = self._create_rede_tx()
        self._send(
            tx,
            {"returnCode": "220", "threeDSecure": {"url": "https://example.com/3ds"}},
        )
        self._age(tx, minutes)
        return tx

    def test_challenge_left_unfinished_is_canceled(self):
        tx = self._challenge(120)
        with patch(MAKE_REQUEST, return_value={"returnCode": "78"}):
            self.env["payment.transaction"]._cron_rede_sync_transactions()
        self.assertEqual(tx.state, "cancel")

    def test_recent_challenge_waits(self):
        tx = self._challenge(5)
        with patch(MAKE_REQUEST, return_value={"returnCode": "78"}):
            self.env["payment.transaction"]._cron_rede_sync_transactions()
        self.assertEqual(tx.state, "pending")

    def test_challenge_finished_without_notification(self):
        tx = self._challenge(5)
        with patch(MAKE_REQUEST, return_value=query()):
            self.env["payment.transaction"]._cron_rede_sync_transactions()
        self.assertEqual(tx.state, "done")

    def test_pix_paid_without_webhook(self):
        tx = self._create_rede_tx(self.pix)
        with patch(MAKE_REQUEST, return_value=pix_created()):
            tx._rede_send_pix()
        with patch(MAKE_REQUEST, return_value=pix_approved()):
            self.env["payment.transaction"]._cron_rede_sync_transactions()
        self.assertEqual(tx.provider_reference, TID)
        self.assertEqual(tx.state, "done")

    def test_pix_not_found_waits(self):
        tx = self._create_rede_tx(self.pix)
        with patch(MAKE_REQUEST, return_value=pix_created()):
            tx._rede_send_pix()
        self._age(tx, 500)
        with patch(MAKE_REQUEST, return_value={"returnCode": "78"}):
            self.env["payment.transaction"]._cron_rede_sync_transactions()
        self.assertEqual(tx.state, "pending")

    def test_one_failure_does_not_stop_the_others(self):
        broken = self._challenge(5)
        other = self._create_rede_tx(self.pix, reference="Other")
        with patch(MAKE_REQUEST, return_value=pix_created()):
            other._rede_send_pix()

        def answer(endpoint, *args, **kwargs):
            if kwargs.get("params"):
                raise ValidationError(DOWN)
            return pix_approved()

        with (
            patch(MAKE_REQUEST, side_effect=answer),
            self.assertLogs(
                "odoo.addons.payment_rede.models.payment_transaction", "ERROR"
            ),
        ):
            self.env["payment.transaction"]._cron_rede_sync_transactions()
        self.assertEqual(broken.state, "pending")
        self.assertEqual(other.state, "done")

    def test_recovery_after_a_lost_answer(self):
        tx = self._create_rede_tx()
        answers = [ValidationError(LOST_ANSWER), query(reference=tx.rede_reference)]
        with patch(MAKE_REQUEST, side_effect=answers) as request:
            url = tx._rede_send_card_payment(
                {
                    "number": "4",
                    "holder": "J",
                    "expMonth": 1,
                    "expYear": 2030,
                    "cvv": "1",
                }
            )
        self.assertFalse(url)
        self.assertEqual(request.call_count, 2)
        self.assertEqual(tx.state, "done")

    def test_no_recovery_when_rede_knows_nothing(self):
        tx = self._create_rede_tx()
        for lookup in ({"returnCode": "78"}, ValidationError(DOWN)):
            with (
                patch(MAKE_REQUEST, side_effect=[ValidationError(LOST_ANSWER), lookup]),
                self.assertRaises(ValidationError),
            ):
                tx._rede_send_card_payment({"number": "4"})
        self.assertEqual(tx.state, "draft")
