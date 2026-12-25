# Copyright 2026 - TODAY, Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import json
from datetime import datetime, timedelta, timezone
from unittest.mock import MagicMock, patch

from odoo import _, fields
from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase
from odoo.tools import mute_logger

from ..constants import POLL_LIMIT
from ..models import receita_integra_rtc
from .common import CLIENT_CLASS, CREDITS_FILE, DEBITS_FILE

CBS_REQUEST_LOG = (
    "odoo.addons.l10n_br_cbs_assisted_assessment.models.assisted_assessment_request"
)


class TestCbsTransport(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The gateway requires HTTPS; tests run on http://localhost and also
        # exercise refusals, invalid periods and a failed poll. Mute the
        # transport logger so checklog-odoo does not treat those as failures.
        mute = mute_logger(CBS_REQUEST_LOG)
        mute.__enter__()
        cls.addClassCleanup(lambda: mute.__exit__(None, None, None))
        cls.company = cls.env.company
        cls.company.write(
            {
                "cbs_assessment_client_id": "client-id",
                "cbs_assessment_client_secret": "client-secret",
            }
        )
        cls.company.partner_id.vat = "11.222.333/0001-81"
        cls.request_model = cls.env["l10n_br_assisted_assessment.request"]
        cls.period_model = cls.env["l10n_br_assisted_assessment.period"]
        cls.manager = cls.env.user.copy()
        cls.manager.groups_id |= cls.env.ref(
            "l10n_br_assisted_assessment.group_manager"
        )

    def _new_request(self, service="debits", **vals):
        return self.request_model.create(
            {
                "company_id": self.company.id,
                "tribute": "cbs",
                "service": service,
                **vals,
            }
        )

    def test_cnpj_root_uses_the_first_eight_digits(self):
        self.assertEqual(self.company._assessment_cnpj_root(), "11222333")

    def test_period_conversion(self):
        self.assertEqual(self.request_model._per_apur_from_pa("06/2026"), "2026-06")
        self.assertEqual(self.request_model._per_apur_from_pa("6/2026"), "2026-06")
        self.assertFalse(self.request_model._per_apur_from_pa("2026-06"))
        self.assertFalse(self.request_model._per_apur_from_pa(""))

    def test_parse_debits_groups_by_period(self):
        request = self._new_request(payload=json.dumps(DEBITS_FILE))
        parsed = request._parse_payload()
        self.assertEqual(sorted(parsed), ["2026-06", "2026-08"])
        line = parsed["2026-06"][0]
        self.assertEqual(line["value"], 80)
        self.assertEqual(line["value_balance"], 80)
        self.assertEqual(line["document_model"], 55)
        self.assertEqual(line["origin"], 0)
        self.assertEqual(
            fields.Datetime.to_string(line["date_emission"]), "2026-06-03 04:53:58"
        )
        self.assertEqual(line["value_detail"]["saldoDevedor"], 80)

    def test_parse_credits_flattens_the_appropriation_group(self):
        request = self._new_request(service="credits", payload=json.dumps(CREDITS_FILE))
        line = request._parse_payload()["2026-08"][0]
        self.assertEqual(line["value"], 15)
        self.assertEqual(line["value_suspended"], 3)
        self.assertEqual(line["value_balance"], 7)

    def test_parse_skips_unexpected_periods(self):
        payload = {"apuracao": [{"pa": "invalid", "debitos": [{"chave": "x"}]}]}
        request = self._new_request(payload=json.dumps(payload))
        self.assertEqual(request._parse_payload(), {})

    def test_parse_rejects_invalid_json(self):
        request = self._new_request(payload="not json")
        with self.assertRaises(UserError):
            request._parse_payload()

    def test_parse_rejects_a_service_without_lines(self):
        request = self._new_request(service="payments", payload="{}")
        with self.assertRaises(UserError):
            request._parse_payload()

    def test_transmit_stores_the_ticket(self):
        request = self._new_request()
        answer = {"tiqueteSolicitacao": "692b7b25.B5E08D55", "tEASegundos": "120"}
        with patch(f"{CLIENT_CLASS}._open_request", return_value=answer) as opened:
            request.action_transmit()
        self.assertEqual(request.state, "requested")
        self.assertEqual(request.ticket, "692b7b25.B5E08D55")
        self.assertEqual(request.estimated_seconds, 120)
        self.assertTrue(request.request_date)
        self.assertTrue(request.return_url)
        self.assertEqual(opened.call_args.args[1], "debits")

    def test_transmit_without_webhook_uses_the_polling_contract(self):
        self.company.cbs_assessment_use_webhook = False
        request = self._new_request()
        answer = {"tiqueteSolicitacao": "ticket-1", "tEASegundos": "120"}
        with patch(f"{CLIENT_CLASS}._open_request", return_value=answer) as opened:
            request.action_transmit()
        self.assertEqual(opened.call_args.args[2], "")
        self.assertFalse(request.return_url)
        self.assertEqual(request.state, "requested")

    def test_custom_return_url_is_independent_of_the_company_webhook(self):
        self.company.cbs_assessment_use_webhook = False
        return_url = "https://example.com/custom-callback"
        request = self._new_request(return_url=return_url)
        answer = {"tiqueteSolicitacao": "ticket-1", "tEASegundos": "120"}
        with patch(f"{CLIENT_CLASS}._open_request", return_value=answer) as opened:
            request.action_transmit()
        self.assertEqual(opened.call_args.args[2], return_url)
        self.assertEqual(request.return_url, return_url)

    def test_company_create_issues_the_webhook_token(self):
        company = self.env["res.company"].create({"name": "Token Co"})
        self.assertTrue(company.cbs_assessment_webhook_token)

    def test_transmit_does_not_issue_the_webhook_token(self):
        token = self.company.cbs_assessment_webhook_token
        self.assertTrue(token)
        answer = {"tiqueteSolicitacao": "a", "tEASegundos": "1"}
        with patch(f"{CLIENT_CLASS}._open_request", return_value=answer):
            self._new_request().action_transmit()
        self.assertEqual(self.company.cbs_assessment_webhook_token, token)

    def test_transmit_reports_a_refusal(self):
        request = self._new_request()
        answer = {"codigoErro": "APURACAO-001", "mensagemErro": "Invalid parameters"}
        with patch(f"{CLIENT_CLASS}._open_request", return_value=answer):
            request.action_transmit()
        self.assertEqual(request.state, "error")
        self.assertEqual(request.error_code, "APURACAO-001")
        self.assertEqual(request.error_message, "Invalid parameters")
        # The call was charged by the gateway, so it has to count for the quota.
        self.assertTrue(request.request_date)

    def test_status_poll_marks_the_request_ready(self):
        request = self._new_request(state="requested", ticket="692b7b25.B5E08D55")
        status = {"situacao": "CONCLUIDA"}
        link = {
            "urlAssinada": "https://storage.example.com/file.json?X-Amz-Signature=x",
            "urlAssinadaExpiraEm": "2026-08-26T14:30:00Z",
        }
        with (
            patch(f"{CLIENT_CLASS}._get_status", return_value=status),
            patch(f"{CLIENT_CLASS}._get_download_link", return_value=link) as fetched,
        ):
            request.action_check_status()
        fetched.assert_called_once()
        self.assertEqual(request.state, "notified")
        self.assertEqual(request.signed_url, link["urlAssinada"])
        self.assertIn("[redacted]", request.response_text)
        self.assertNotIn("X-Amz-Signature", request.response_text)

    def test_unavailable_download_link_keeps_the_ticket_retryable(self):
        request = self._new_request(state="requested", ticket="t")
        response = MagicMock()
        response.status_code = 503
        response.text = "Service unavailable"
        response.json.return_value = {"message": "Service unavailable"}
        link = {
            "urlAssinada": "https://storage.example.com/file.json",
            "urlAssinadaExpiraEm": "2099-01-01T00:00:00Z",
        }
        client = self.env["l10n_br_cbs_assisted_assessment.client"]
        with (
            patch(
                f"{CLIENT_CLASS}._get_status",
                return_value={"situacao": "CONCLUIDA"},
            ),
            patch.object(
                receita_integra_rtc.requests, "request", return_value=response
            ),
            patch.object(type(client), "_get_token", return_value="token"),
        ):
            self.assertFalse(request._check_status())
        self.assertEqual(request.state, "requested")
        self.assertEqual(request.ticket, "t")
        with (
            patch(
                f"{CLIENT_CLASS}._get_status",
                return_value={"situacao": "CONCLUIDA"},
            ),
            patch(f"{CLIENT_CLASS}._get_download_link", return_value=link),
        ):
            self.assertTrue(request._check_status())
        self.assertEqual(request.state, "notified")
        self.assertEqual(request.signed_url, link["urlAssinada"])

    def test_expired_link_survives_a_temporary_refresh_failure(self):
        request = self._new_request(
            state="notified",
            ticket="t",
            signed_url="https://storage.example.com/expired.json",
            signed_url_expires_at=datetime.now() - timedelta(hours=1),
        )
        response = MagicMock()
        response.status_code = 503
        response.text = "Service unavailable"
        response.json.return_value = {"message": "Service unavailable"}
        client = self.env["l10n_br_cbs_assisted_assessment.client"]
        with (
            patch(
                f"{CLIENT_CLASS}._get_status",
                return_value={"situacao": "CONCLUIDA"},
            ),
            patch.object(
                receita_integra_rtc.requests, "request", return_value=response
            ),
            patch.object(type(client), "_get_token", return_value="token"),
            self.assertRaises(UserError),
        ):
            request._download()
        self.assertEqual(request.state, "notified")
        self.assertEqual(request.ticket, "t")
        self.assertEqual(request.signed_url, "https://storage.example.com/expired.json")

    def test_status_poll_keeps_waiting_while_processing(self):
        request = self._new_request(state="requested", ticket="t")
        with (
            patch(
                f"{CLIENT_CLASS}._get_status",
                return_value={"situacao": "EM_PROCESSAMENTO"},
            ),
            patch(f"{CLIENT_CLASS}._get_download_link") as fetched,
        ):
            request.action_check_status()
        fetched.assert_not_called()
        self.assertEqual(request.state, "requested")

    def test_status_poll_reports_the_error(self):
        request = self._new_request(state="requested", ticket="t")
        answer = {
            "situacao": "ERRO",
            "codigoErro": "APURACAO-408",
            "mensagemErro": "Timeout",
        }
        with patch(f"{CLIENT_CLASS}._get_status", return_value=answer):
            request.action_check_status()
        self.assertEqual(request.state, "error")
        self.assertEqual(request.error_code, "APURACAO-408")

    def test_status_poll_reports_an_expired_request(self):
        request = self._new_request(state="requested", ticket="t")
        answer = {
            "situacao": "EXPIRADA",
            "codigoErro": "EXPIRADA",
            "mensagemErro": "Tempo limite de processamento excedido (240 minutos).",
        }
        with (
            patch(f"{CLIENT_CLASS}._get_status", return_value=answer),
            patch(f"{CLIENT_CLASS}._get_download_link") as fetched,
        ):
            request.action_check_status()
        fetched.assert_not_called()
        self.assertEqual(request.state, "error")
        self.assertEqual(request.error_code, "EXPIRADA")

    def test_status_poll_requires_a_ticket(self):
        with self.assertRaises(UserError):
            self._new_request(state="requested").action_check_status()

    def test_full_cycle_feeds_the_periods(self):
        request = self._new_request()
        opened = {"tiqueteSolicitacao": "692b7b25.B5E08D55", "tEASegundos": "120"}
        status = {"situacao": "CONCLUIDA"}
        link = {
            "urlAssinada": "https://storage.example.com/file.json",
            "urlAssinadaExpiraEm": "2099-01-01T00:00:00Z",
        }
        with (
            patch(f"{CLIENT_CLASS}._open_request", return_value=opened),
            patch(f"{CLIENT_CLASS}._get_status", return_value=status),
            patch(f"{CLIENT_CLASS}._get_download_link", return_value=link),
            patch(f"{CLIENT_CLASS}._download", return_value=json.dumps(DEBITS_FILE)),
        ):
            request.action_transmit()
            request.action_check_status()
            request.action_download()
            request.action_apply()
        self.assertEqual(request.state, "done")
        self.assertEqual(len(request.period_ids), 2)
        june = self.period_model._get_or_create(self.company, "cbs", "2026-06")
        self.assertEqual(june.fisco_debit, 80)
        self.assertEqual(june.state, "received")

    def test_poll_cron_advances_pending_requests(self):
        request = self._new_request(state="requested", ticket="692b7b25.B5E08D55")
        status = {"situacao": "CONCLUIDA"}
        link = {
            "urlAssinada": "https://storage.example.com/file.json",
            "urlAssinadaExpiraEm": "2099-01-01T00:00:00Z",
        }
        with (
            patch(f"{CLIENT_CLASS}._get_status", return_value=status),
            patch(f"{CLIENT_CLASS}._get_download_link", return_value=link),
            patch(f"{CLIENT_CLASS}._download", return_value=json.dumps(DEBITS_FILE)),
        ):
            self.request_model._cron_poll_requests()
            self.request_model._cron_poll_requests()
        self.assertEqual(request.state, "done")

    @mute_logger(CBS_REQUEST_LOG)
    def test_poll_cron_survives_a_transport_failure(self):
        request = self._new_request(state="requested", ticket="t")
        with patch(f"{CLIENT_CLASS}._get_status", side_effect=UserError("boom")):
            self.request_model._cron_poll_requests()
        self.assertEqual(request.state, "requested")

    def test_poll_cron_applies_an_already_downloaded_request(self):
        request = self._new_request(state="downloaded", payload=json.dumps(DEBITS_FILE))
        with patch(f"{CLIENT_CLASS}._download") as downloaded:
            self.request_model._cron_poll_requests()
        downloaded.assert_not_called()
        self.assertEqual(request.state, "done")
        self.assertEqual(len(request.period_ids), 2)

    @mute_logger(CBS_REQUEST_LOG)
    def test_poll_cron_rolls_back_only_a_failed_apply(self):
        request = self._new_request(
            state="notified",
            signed_url="https://storage.example.com/file.json",
        )
        payload = {
            "apuracao": [
                {
                    "pa": "06/2026",
                    "debitos": DEBITS_FILE["apuracao"][0]["debitos"],
                },
                {"pa": "invalid"},
            ]
        }
        real_upsert = type(self.period_model)._upsert_lines
        should_fail = True

        def fail_after_first_period(period, vals_list, service):
            result = real_upsert(vals_list, service)
            if should_fail:
                raise UserError(_("Invalid business data"))
            return result

        with (
            patch(
                f"{CLIENT_CLASS}._download", return_value=json.dumps(payload)
            ) as downloaded,
            patch.object(
                type(self.period_model),
                "_upsert_lines",
                autospec=True,
                side_effect=fail_after_first_period,
            ),
        ):
            self.request_model._cron_poll_requests()
        downloaded.assert_called_once()
        self.assertEqual(request.state, "downloaded")
        self.assertEqual(request.payload, json.dumps(payload))
        june = self.period_model._get_or_create(self.company, "cbs", "2026-06")
        self.assertFalse(june.line_ids)

        should_fail = False
        # The failed apply postpones the next attempt, so the retry is due
        # only after that moment.
        request.poll_retry_after = False
        with patch(f"{CLIENT_CLASS}._download") as downloaded:
            self.request_model._cron_poll_requests()
        downloaded.assert_not_called()
        self.assertEqual(request.state, "done")
        self.assertEqual(len(june.line_ids), 1)

    def test_discarded_download_is_not_retried_by_the_cron(self):
        request = self._new_request(
            state="downloaded", payload="<html>not a JSON file</html>"
        ).with_user(self.manager)
        with self.assertRaises(UserError):
            request.action_apply()
        self.assertEqual(request.state, "downloaded")
        request.action_discard("The signed URL returned HTML instead of JSON.")
        with patch(f"{CLIENT_CLASS}._download") as downloaded:
            self.request_model._cron_poll_requests()
        downloaded.assert_not_called()
        self.assertEqual(request.state, "error")
        self.assertEqual(request.payload, "<html>not a JSON file</html>")
        self.assertEqual(request.error_code, "DISCARDED")

    def test_client_requires_credentials(self):
        self.company.cbs_assessment_client_id = False
        with self.assertRaises(UserError):
            self.env["l10n_br_cbs_assisted_assessment.client"]._get_token(self.company)

    def test_client_requires_the_cnpj_root(self):
        self.company.partner_id.vat = False
        self.company.vat = False
        with patch(f"{CLIENT_CLASS}._get_token", return_value="token"):
            with self.assertRaises(UserError):
                self.env["l10n_br_cbs_assisted_assessment.client"]._open_request(
                    self.company, "debits", "https://example.com/hook"
                )

    def test_open_request_sends_an_empty_callback_when_polling(self):
        client = self.env["l10n_br_cbs_assisted_assessment.client"]
        with patch(f"{CLIENT_CLASS}._authorized_request", return_value={}) as called:
            client._open_request(self.company, "debits", "")
        self.assertEqual(called.call_args.kwargs["json"], {"urlRetorno": ""})

    def test_download_link_uses_the_ticket_endpoint(self):
        client = self.env["l10n_br_cbs_assisted_assessment.client"]
        with patch(f"{CLIENT_CLASS}._authorized_request", return_value={}) as called:
            client._get_download_link(self.company, "TQ-1")
        self.assertEqual(called.call_args.args[1], "GET")
        self.assertTrue(called.call_args.args[2].endswith("/download/TQ-1"))

    def test_client_rejects_an_unsupported_service(self):
        with self.assertRaises(UserError):
            self.env["l10n_br_cbs_assisted_assessment.client"]._open_request(
                self.company, "unknown", "https://example.com/hook"
            )

    def test_base_url_follows_the_environment(self):
        client = self.env["l10n_br_cbs_assisted_assessment.client"]
        self.assertTrue(client._base_url(self.company).endswith("/prr-apuracao-cbs/v2"))
        self.company.cbs_assessment_environment = "production"
        self.assertTrue(client._base_url(self.company).endswith("/apuracao-cbs/v2"))

    def test_token_is_cached(self):
        client = self.env["l10n_br_cbs_assisted_assessment.client"]
        receita_integra_rtc._TOKEN_CACHE.clear()
        token_response = MagicMock()
        token_response.status_code = 200
        token_response.json.return_value = {
            "access_token": "tok",
            "expires_in": 3600,
        }
        with patch.object(
            receita_integra_rtc.requests, "post", return_value=token_response
        ) as posted:
            first = client._get_token(self.company)
            second = client._get_token(self.company)
        self.assertEqual(first, "tok")
        self.assertEqual(second, "tok")
        self.assertEqual(posted.call_count, 1)

    def test_changing_credentials_invalidates_the_token(self):
        cache_key = (self.env.cr.dbname, self.company.id)
        receita_integra_rtc._TOKEN_CACHE[cache_key] = (
            "stale",
            datetime.now(timezone.utc) + timedelta(hours=1),
        )
        self.company.cbs_assessment_client_secret = "new-secret"
        self.assertNotIn(cache_key, receita_integra_rtc._TOKEN_CACHE)

    def test_authorized_request_retries_after_401(self):
        client = self.env["l10n_br_cbs_assisted_assessment.client"]
        cache_key = (self.env.cr.dbname, self.company.id)
        receita_integra_rtc._TOKEN_CACHE[cache_key] = (
            "stale",
            datetime.now(timezone.utc) + timedelta(hours=1),
        )
        unauthorized = MagicMock()
        unauthorized.status_code = 401
        unauthorized.json.return_value = {"codigoErro": "401"}
        unauthorized.text = "unauthorized"
        ok = MagicMock()
        ok.status_code = 200
        ok.json.return_value = {"situacao": "EM_PROCESSAMENTO"}
        ok.text = "{}"
        token_response = MagicMock()
        token_response.status_code = 200
        token_response.json.return_value = {
            "access_token": "fresh",
            "expires_in": 3600,
        }
        with (
            patch.object(
                receita_integra_rtc.requests,
                "request",
                side_effect=[unauthorized, ok],
            ) as called,
            patch.object(
                receita_integra_rtc.requests, "post", return_value=token_response
            ),
        ):
            payload = client._get_status(self.company, "ticket")
        self.assertEqual(payload["situacao"], "EM_PROCESSAMENTO")
        self.assertEqual(called.call_count, 2)

    def test_authorized_request_turns_connection_errors_into_user_errors(self):
        client = self.env["l10n_br_cbs_assisted_assessment.client"]
        with (
            patch.object(
                receita_integra_rtc.ReceitaIntegraRtc,
                "_get_token",
                return_value="tok",
            ),
            patch.object(
                receita_integra_rtc.requests,
                "request",
                side_effect=receita_integra_rtc.requests.ConnectionError("down"),
            ),
            self.assertRaises(UserError) as error,
        ):
            client._get_status(self.company, "ticket")
        self.assertIn("could not be reached", str(error.exception))

    def test_signed_download_turns_connection_errors_into_user_errors(self):
        client = self.env["l10n_br_cbs_assisted_assessment.client"]
        with (
            patch.object(
                receita_integra_rtc.requests,
                "get",
                side_effect=receita_integra_rtc.requests.ConnectionError("down"),
            ),
            self.assertRaises(UserError) as error,
        ):
            client._download("https://storage.example.com/file.json")
        self.assertIn("could not be reached", str(error.exception))

    def test_poll_cron_reaches_the_oldest_pending_request(self):
        queued = self.request_model.search(
            [("tribute", "=", "cbs"), ("state", "=", "requested")]
        )
        queued.write({"state": "draft"})
        oldest = self._new_request(state="requested", ticket="oldest")
        for index in range(POLL_LIMIT):
            self._new_request(state="requested", ticket=f"newer-{index}")
        seen = []
        with patch.object(
            type(self.request_model),
            "_check_status",
            autospec=True,
            side_effect=lambda request: seen.append(request.id),
        ):
            self.request_model._cron_poll_requests()
        self.assertEqual(seen[0], oldest.id)
        self.assertEqual(len(seen), POLL_LIMIT)
        self.assertLess(seen[0], seen[-1])

    def test_poll_cron_defers_failed_downloads_and_reaches_the_next_request(self):
        queued = self.request_model.search(
            [
                ("tribute", "=", "cbs"),
                ("state", "in", ("notified", "downloaded")),
            ]
        )
        queued.write({"state": "draft"})
        failed = self.request_model.browse()
        for _index in range(POLL_LIMIT):
            failed |= self._new_request(
                state="downloaded", payload="<html>not a JSON file</html>"
            )
        valid = self._new_request(state="downloaded", payload=json.dumps(DEBITS_FILE))
        self.request_model._cron_poll_requests()
        self.assertEqual(valid.state, "downloaded")
        self.assertTrue(all(failed.mapped("poll_retry_after")))
        self.request_model._cron_poll_requests()
        self.assertEqual(valid.state, "done")
        self.assertEqual(set(failed.mapped("state")), {"downloaded"})

    def test_daily_cron_discards_a_draft_when_transmission_fails(self):
        before = self.request_model.search([])
        with patch.object(
            type(self.request_model),
            "action_transmit",
            autospec=True,
            side_effect=UserError("gateway down"),
        ):
            self.request_model._cron_request_daily()
        self.assertFalse(self.request_model.search([]) - before)
