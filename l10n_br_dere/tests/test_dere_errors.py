# Copyright 2026 - TODAY, Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from unittest.mock import patch

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import tagged

from odoo.addons.l10n_br_dere.models import xml_builder

from .common import DereCommon
from .test_dere_transmit import RETURN_D9001, _FakeResponse


@tagged("post_install", "-at_install")
class TestDereErrors(DereCommon):
    def test_branch_company_cannot_declare(self):
        # Hierarchy is frozen after create, and creating a child installs a
        # chart. Point parent_path at the test company so root_id resolves.
        branch = self.env["res.company"].create(
            {
                "name": "DeRE branch",
                "currency_id": self.company.currency_id.id,
            }
        )
        parent_path = self.company.parent_path or f"{self.company.id}/"
        self.env.cr.execute(
            """
            UPDATE res_company
               SET parent_id = %s,
                   parent_path = %s
             WHERE id = %s
            """,
            (self.company.id, f"{parent_path}{branch.id}/", branch.id),
        )
        branch.invalidate_recordset()
        self.assertEqual(branch.root_id, self.company)
        with self.assertRaises(UserError):
            self.env["l10n_br_dere.declaration"].create(
                {"company_id": branch.id, "per_apur": "2031-01"}
            )
        with self.assertRaises(UserError):
            self.env["l10n_br_dere.table.period"].create(
                {"company_id": branch.id, "ini_valid": "2031-01-01"}
            )
        declaration = self._create_declaration("2031-02")
        self.env.cr.execute(
            "UPDATE l10n_br_dere_declaration SET company_id = %s WHERE id = %s",
            (branch.id, declaration.id),
        )
        declaration.invalidate_recordset()
        with self.assertRaises(UserError):
            declaration.write({"ind_inexist_dedu": True})
        with self.assertRaises(UserError):
            declaration._header_vals(event_type="D-1101")
        root = self._create_declaration("2031-03")
        self.assertEqual(root.company_id, self.company)

    def test_company_validations_on_d1001(self):
        declaration = self._create_declaration("2026-08")
        self.company.dere_reg_trib_princ = False
        with self.assertRaises(UserError):
            self._table_period(declaration).action_generate_d1001()
        self.company.dere_reg_trib_princ = "2"
        self.company.dere_reg_trib_secund = "2"
        with self.assertRaises(UserError):
            self._table_period(declaration).action_generate_d1001()
        self.company.dere_reg_trib_secund = False
        self.company.dere_activity_ids = [Command.clear()]
        self.company.dere_reg_trib_princ = "1"
        with self.assertRaises(UserError):
            self._table_period(declaration).action_generate_d1001()
        self.company.dere_reg_trib_princ = "3"
        with self.assertRaises(UserError):
            self._table_period(declaration).action_generate_d1001()

    def test_invalid_cnpj_root(self):
        declaration = self._create_declaration("2026-07")
        with patch.object(type(self.company), "_dere_cnpj_root", return_value="12"):
            with self.assertRaises(UserError):
                self._table_period(declaration).action_generate_d1001()

    def test_pgcc_requires_chart_and_accounts(self):
        declaration = self._create_declaration("2026-06")
        self._table_period(declaration).action_generate_d1001()
        self.company.dere_plano_cta_ref = False
        with self.assertRaises(UserError):
            self._table_period(declaration).action_generate_d1011()
        self.company.dere_plano_cta_ref = "4"
        self.company.dere_freq_encerr = False
        with self.assertRaises(UserError):
            self._table_period(declaration).action_generate_d1011()
        self.company.dere_freq_encerr = "M"
        self.env["account.account"].search(
            [
                ("company_ids", "in", self.company.ids),
                ("l10n_br_dere_cta_ref", "!=", False),
            ]
        ).l10n_br_dere_cta_ref = False
        self.env["account.group"].search(
            [
                ("company_id", "=", self.company.root_id.id),
                ("l10n_br_dere_cta_ref", "!=", False),
            ]
        ).l10n_br_dere_cta_ref = False
        with self.assertRaises(UserError):
            self._table_period(declaration).action_generate_d1011()

    def test_missing_parent_account_is_rejected(self):
        declaration = self._create_declaration("2026-05")
        original = type(self.env["l10n_br_dere.table.period"])._pgcc_row_from_group

        def skip_parent(rec, group, codes):
            if group == self.parent_group:
                return False
            return original(rec, group, codes)

        with patch.object(
            type(self.env["l10n_br_dere.table.period"]),
            "_pgcc_row_from_group",
            skip_parent,
        ):
            with self.assertRaises(UserError):
                self._table_period(declaration).action_generate_d1011()

    def test_trial_requires_movement(self):
        declaration = self._create_declaration("2026-04")
        self._table_period(declaration).action_generate_tables()
        with self.assertRaises(UserError):
            declaration.action_generate_d1101()

    def test_d1199_no_deductions_when_subject(self):
        declaration = self._create_declaration("2026-03")
        self._table_period(declaration).action_generate_tables()
        self._post_entry("2026-03-10", self.receivable, self.fee_account, 10.0)
        declaration.action_generate_d1101()
        self.company.dere_subject_d1121 = True
        declaration.ind_inexist_dedu = True
        declaration.action_generate_d1199()
        xml = declaration.event_ids.filtered(
            lambda ev: ev.event_type == "D-1199"
        ).xml_content
        self.assertNotIn("indInexistDedu", xml)
        self.assertIn("evtFechMensal/v1_0_0", xml)

    def test_reopen_closed_period(self):
        declaration = self._create_declaration("2026-02")
        self._table_period(declaration).action_generate_tables()
        self._accept_tables(declaration)
        self._post_entry("2026-02-10", self.receivable, self.fee_account, 10.0)
        declaration.action_generate_d1101()
        declaration.event_ids.filtered(lambda ev: ev.event_type == "D-1101").write(
            {
                "state": "accepted",
                "nr_recibo": "1101-202602-0000000000000000001",
                "cd_retorno": "1",
            }
        )
        declaration.action_generate_d1199()
        self.assertEqual(declaration.state, "trial_ok")
        self.assertFalse(declaration.can_generate_trial)
        self.assertTrue(declaration.can_send_periodics)
        self.assertEqual(declaration.primary_action, "send_periodics")
        with self.assertRaises(UserError):
            declaration.action_mark_reopened()
        self._accept_closing(declaration)
        self.assertEqual(declaration.state, "closed")
        self.assertTrue(declaration.can_reopen_period)
        self.assertFalse(declaration.can_discard_local_closing)
        self.assertFalse(declaration.can_consult_results)
        declaration.action_mark_reopened()
        self.assertEqual(declaration.state, "closed")
        event = declaration.event_ids.filtered(lambda ev: ev.event_type == "D-1198")
        self.assertTrue(event.xml_content)
        self.assertIn("<evtReabertMensal", event.xml_content)
        self.assertIn(self._closing_receipt("2026-02"), event.xml_content)
        self.assertTrue(event.event_id_attr.startswith("DeRE11981"))
        self.assertTrue(declaration.can_discard_local_reopening)
        self.assertTrue(declaration.can_send_periodics)
        self.assertEqual(declaration.primary_action, "send_periodics")
        declaration.action_mark_reopened()
        self.assertEqual(
            declaration.event_ids.filtered(lambda ev: ev.event_type == "D-1198"),
            event,
        )
        with self.assertRaises(UserError):
            declaration.action_generate_d1101()
        self._accept_reopening(declaration)
        self.assertEqual(declaration.state, "reopened")
        self.assertFalse(declaration.can_discard_local_reopening)
        self.assertFalse(declaration.can_generate_trial)
        self.assertTrue(declaration.can_replace_trial)
        self.assertFalse(declaration.can_close_period)
        self.assertEqual(declaration.primary_action, "replace_trial")
        declaration.action_replace_d1101()
        replacement = declaration.event_ids.filtered(
            lambda ev: ev.event_type == "D-1101"
        ).sorted("id")[-1]
        self.assertEqual(replacement.tp_oper, "2")
        self.assertIn("<tpOper>2</tpOper>", replacement.xml_content)
        self.assertIn("<nrRecibo>", replacement.xml_content)
        self.assertEqual(declaration.state, "reopened")
        self.assertTrue(declaration.can_close_period)
        self.assertEqual(
            len(declaration.event_ids.filtered(lambda ev: ev.event_type == "D-1101")),
            2,
        )

    def test_accepted_tables_lock_pgcc_snapshot(self):
        declaration = self._create_declaration("2026-02")
        self._table_period(declaration).action_generate_tables()
        line = declaration.pgcc_account_ids[:1]
        line.write({"dere12_nomeCta": "Draft edit"})
        self.assertEqual(line.dere12_nomeCta, "Draft edit")
        self._accept_tables(declaration)
        with self.assertRaises(UserError):
            line.write({"dere12_nomeCta": "Accepted edit"})
        with self.assertRaises(UserError):
            line.unlink()

    def test_closed_declaration_cannot_change_company_or_period(self):
        declaration = self._create_declaration("2026-03")
        self._post_entry("2026-03-10", self.receivable, self.fee_account, 50.0)
        self._table_period(declaration).action_generate_tables()
        self._accept_tables(declaration)
        declaration.action_generate_d1101()
        with self.assertRaises(UserError):
            declaration.write({"per_apur": "2026-06"})
        declaration.action_generate_d1199()
        self.assertEqual(declaration.state, "trial_ok")
        self._accept_closing(declaration)
        self.assertEqual(declaration.state, "closed")
        with self.assertRaises(UserError):
            declaration.write({"company_id": declaration.company_id.id})
        with self.assertRaises(UserError):
            declaration.write({"table_period_id": declaration.table_period_id.id})
        with self.assertRaises(UserError):
            declaration.write({"ind_inexist_dedu": True})
        with self.assertRaises(UserError):
            declaration.pgcc_account_ids[:1].write({"dere12_nomeCta": "X"})
        with self.assertRaises(UserError):
            declaration.trial_line_ids[:1].write({"dere12_vApur": 1})

    def test_processed_event_cannot_be_edited_or_deleted(self):
        declaration = self._create_declaration("2026-04")
        self._table_period(declaration).action_generate_d1001()
        event = self._event(declaration, "D-1001")
        event.write({"state": "accepted", "cd_retorno": "1"})
        with self.assertRaises(UserError):
            event.write({"tp_oper": "2"})
        with self.assertRaises(UserError):
            event.unlink()

    def test_generated_event_can_be_deleted(self):
        declaration = self._create_declaration("2026-05")
        self._table_period(declaration).action_generate_d1001()
        event = self._event(declaration, "D-1001")
        self.assertEqual(event.state, "generated")
        event.unlink()
        self.assertFalse(self._event(declaration, "D-1001"))

    def test_generate_tables_rebuilds_only_the_deleted_event(self):
        declaration = self._create_declaration("2026-09")
        period = self._table_period(declaration)
        period.action_generate_tables()
        self._accept_event(declaration, "D-1001")
        self._event(declaration, "D-1011").unlink()
        self.assertFalse(period._can_include_event("D-1001"))
        self.assertTrue(period.can_generate_tables)
        period.action_generate_tables()
        d1001 = period.event_ids.filtered(lambda ev: ev.event_type == "D-1001")
        self.assertEqual(len(d1001), 1)
        self.assertEqual(d1001.state, "accepted")
        self.assertEqual(self._event(declaration, "D-1011").state, "generated")

    def test_deleting_unsent_replacement_restores_accepted_period(self):
        declaration = self._create_declaration("2026-04")
        period = self._table_period(declaration)
        period.action_generate_tables()
        self._accept_tables(declaration)
        period._dere_after_return(self._event(declaration, "D-1011"))
        self.assertEqual(period.state, "accepted")
        period._generate_table_event("D-1011", tp_oper="2")
        self.assertEqual(period.state, "generated")
        generated = period.event_ids.filtered(
            lambda ev: ev.event_type == "D-1011" and ev.state == "generated"
        )
        generated.action_delete_local_event()
        self.assertEqual(period.state, "accepted")
        period._generate_table_operation(tp_oper="3", extra={"motExcl": "2"})
        self.assertEqual(period.state, "generated")
        self._event(declaration, "D-1011").action_delete_local_event()
        self.assertEqual(period.state, "generated")
        self._event(declaration, "D-1001").action_delete_local_event()
        self.assertEqual(period.state, "accepted")

    def test_delete_generated_table_event_returns_empty_period_to_draft(self):
        declaration = self._create_declaration("2026-03")
        period = self._table_period(declaration)
        period.action_generate_tables()
        self.assertEqual(period.state, "generated")
        d1011 = self._event(declaration, "D-1011")
        d1011.action_delete_local_event()
        self.assertFalse(self._event(declaration, "D-1011"))
        self.assertTrue(self._event(declaration, "D-1001"))
        self.assertEqual(period.state, "generated")
        self._event(declaration, "D-1001").action_delete_local_event()
        self.assertFalse(period.event_ids)
        self.assertEqual(period.state, "draft")
        event_arch = self.env["l10n_br_dere.event"].get_view(view_type="list")["arch"]
        period_arch = period.get_view(view_type="form")["arch"]
        declaration_arch = declaration.get_view(view_type="form")["arch"]
        self.assertIn("action_delete_local_event", event_arch)
        self.assertIn("action_delete_local_event", period_arch)
        self.assertIn(
            "state != 'draft' and state != 'generated'",
            event_arch,
        )
        for arch in (event_arch, period_arch, declaration_arch):
            self.assertIn("decoration-danger=\"state == 'rejected'\"", arch)
            self.assertIn("decoration-success=\"state == 'accepted'\"", arch)
            self.assertIn("decoration-warning=\"state == 'sent'\"", arch)
        for arch in (period_arch, declaration_arch):
            self.assertIn("decoration-danger=\"state == 'error'\"", arch)
            self.assertIn(
                "decoration-warning=\"state in ('sent', 'unknown')\"",
                arch,
            )
        self.assertNotIn("action_discard_local_closing", declaration_arch)
        self.assertNotIn("action_discard_local_reopening", declaration_arch)

    def test_batch_form_shows_protocol_before_xml(self):
        arch = self.env["l10n_br_dere.batch"].get_view(view_type="form")["arch"]
        self.assertLess(arch.index('widget="statusbar"'), arch.index("xml_pretty"))
        self.assertLess(arch.index('name="protocol"'), arch.index("xml_pretty"))
        self.assertLess(arch.index("xml_pretty"), arch.index("response_pretty"))
        self.assertIn('widget="ace"', arch)
        self.assertIn('<page string="XML"', arch)
        self.assertIn('<page string="Response"', arch)

    def test_pretty_xml_indents_for_display_only(self):
        compact = "<DeRE><loteEventos/></DeRE>"
        pretty = xml_builder.pretty_xml(compact)
        self.assertIn("\n", pretty)
        self.assertIn("<loteEventos", pretty)
        self.assertFalse(xml_builder.pretty_xml(False))
        self.assertEqual(xml_builder.pretty_xml("gateway timeout"), "gateway timeout")
        self.assertEqual(xml_builder.pretty_xml("<DeRE"), "<DeRE")
        batch = self.env["l10n_br_dere.batch"].create(
            {
                "name": "Pretty",
                "tp_amb": "2",
                "xml_content": compact,
                "response_text": "gateway timeout",
            }
        )
        self.assertEqual(batch.xml_content, compact)
        self.assertIn("\n", batch.xml_pretty)
        self.assertEqual(batch.response_pretty, "gateway timeout")

    def test_delete_local_closing_event_heals_stale_closed_state(self):
        declaration = self._create_declaration("2026-02")
        self._table_period(declaration).action_generate_tables()
        self._post_entry("2026-02-10", self.receivable, self.fee_account, 10.0)
        declaration.action_generate_d1101()
        declaration.action_generate_d1199()
        declaration.write({"state": "closed"})
        self._event(declaration, "D-1199").action_delete_local_event()
        self.assertFalse(self._event(declaration, "D-1199"))
        self.assertEqual(declaration.state, "trial_ok")

    def test_delete_local_reopening_event_restores_closed_state(self):
        declaration = self._create_declaration("2026-01")
        self._table_period(declaration).action_generate_tables()
        self._post_entry("2026-01-10", self.receivable, self.fee_account, 10.0)
        declaration.action_generate_d1101()
        declaration.action_generate_d1199()
        self._accept_closing(declaration)
        declaration.action_mark_reopened()
        declaration.write({"state": "reopened"})
        self._event(declaration, "D-1198").action_delete_local_event()
        self.assertFalse(self._event(declaration, "D-1198"))
        self.assertEqual(declaration.state, "closed")

    def test_accepted_event_cannot_be_deleted_from_the_line(self):
        declaration = self._create_declaration("2025-11")
        self._table_period(declaration).action_generate_d1001()
        event = self._event(declaration, "D-1001")
        event.write({"state": "accepted", "cd_retorno": "1"})
        with self.assertRaises(UserError):
            event.action_delete_local_event()

    def test_discard_local_closing_unlocks_generated_d1199(self):
        declaration = self._create_declaration("2026-07")
        self._table_period(declaration).action_generate_tables()
        self._post_entry("2026-07-10", self.receivable, self.fee_account, 10.0)
        declaration.action_generate_d1101()
        declaration.action_generate_d1199()
        self.assertEqual(declaration.state, "trial_ok")
        declaration.action_discard_local_closing()
        self.assertFalse(
            declaration.event_ids.filtered(lambda ev: ev.event_type == "D-1199")
        )
        self.assertEqual(declaration.state, "trial_ok")
        self.assertFalse(declaration.can_discard_local_closing)
        declaration.action_generate_d1199()
        self.assertTrue(
            declaration.event_ids.filtered(lambda ev: ev.event_type == "D-1199")
        )

    def test_discard_local_closing_heals_stale_closed_state(self):
        declaration = self._create_declaration("2026-08")
        self._table_period(declaration).action_generate_tables()
        self._post_entry("2026-08-10", self.receivable, self.fee_account, 10.0)
        declaration.action_generate_d1101()
        declaration.action_generate_d1199()
        declaration.write({"state": "closed"})
        self.assertTrue(declaration.can_discard_local_closing)
        self.assertFalse(declaration.can_reopen_period)
        with self.assertRaises(UserError):
            declaration.action_mark_reopened()
        declaration.action_discard_local_closing()
        self.assertEqual(declaration.state, "trial_ok")
        self.assertFalse(
            declaration.event_ids.filtered(lambda ev: ev.event_type == "D-1199")
        )

    def test_local_closing_blocks_input_regeneration(self):
        declaration = self._create_declaration("2026-06")
        self._table_period(declaration).action_generate_tables()
        self._accept_tables(declaration)
        self._post_entry("2026-06-10", self.receivable, self.fee_account, 10.0)
        declaration.action_generate_d1101()
        declaration.action_generate_d1199()
        self.assertFalse(declaration.can_generate_trial)
        declaration.action_discard_local_closing()
        self.assertTrue(declaration.can_generate_trial)

    def test_discard_local_reopening_restores_closed_state(self):
        declaration = self._create_declaration("2026-12")
        self._table_period(declaration).action_generate_tables()
        self._post_entry("2026-12-10", self.receivable, self.fee_account, 10.0)
        declaration.action_generate_d1101()
        declaration.action_generate_d1199()
        self._accept_closing(declaration)
        declaration.action_mark_reopened()
        self.assertEqual(declaration.state, "closed")
        declaration.action_discard_local_reopening()
        self.assertEqual(declaration.state, "closed")
        self.assertFalse(
            declaration.event_ids.filtered(lambda ev: ev.event_type == "D-1198")
        )
        self.assertFalse(declaration.can_discard_local_reopening)
        self.assertTrue(declaration.can_reopen_period)
        self.assertEqual(declaration.primary_action, "reopen")

    def test_discard_local_reopening_heals_stale_reopened_state(self):
        declaration = self._create_declaration("2025-09")
        self._table_period(declaration).action_generate_tables()
        self._post_entry("2025-09-10", self.receivable, self.fee_account, 10.0)
        declaration.action_generate_d1101()
        declaration.action_generate_d1199()
        self._accept_closing(declaration)
        declaration.action_mark_reopened()
        declaration.write({"state": "reopened"})
        self.assertTrue(declaration.can_discard_local_reopening)
        declaration.action_discard_local_reopening()
        self.assertEqual(declaration.state, "closed")

    def test_discard_official_d1198_is_blocked(self):
        declaration = self._create_declaration("2025-08")
        self._table_period(declaration).action_generate_tables()
        self._post_entry("2025-08-10", self.receivable, self.fee_account, 10.0)
        declaration.action_generate_d1101()
        declaration.action_generate_d1199()
        self._accept_closing(declaration)
        declaration.action_mark_reopened()
        self._accept_reopening(declaration)
        self.assertEqual(declaration.state, "reopened")
        with self.assertRaises(UserError):
            declaration.action_discard_local_reopening()

    def test_discard_local_reopening_without_event(self):
        declaration = self._create_declaration("2025-07")
        with self.assertRaises(UserError):
            declaration.action_discard_local_reopening()

    def test_discard_official_d1199_is_blocked(self):
        declaration = self._create_declaration("2026-09")
        self._table_period(declaration).action_generate_tables()
        self._post_entry("2026-09-10", self.receivable, self.fee_account, 10.0)
        declaration.action_generate_d1101()
        declaration.action_generate_d1199()
        self._accept_closing(declaration)
        with self.assertRaises(UserError):
            declaration.action_discard_local_closing()
        self.assertEqual(declaration.state, "closed")
        self.assertFalse(declaration.can_consult_results)

    def test_send_without_events_or_token_error(self):
        declaration = self._create_declaration("2026-01")
        with self.assertRaises(UserError):
            self._table_period(declaration).action_send_tables()
        self._table_period(declaration).action_generate_d1001()
        with patch(
            "odoo.addons.l10n_br_dere.models.receita_integra.requests.post",
            return_value=_FakeResponse(status_code=401, text="unauthorized"),
        ):
            with self.assertRaises(UserError):
                self._table_period(declaration).action_send_tables()

    def test_signing_certificate_required(self):
        self.assertTrue(self.company._dere_has_signing_certificate())
        saved = self._company_certificate_vals()
        self._clear_company_certificate()
        self.assertFalse(self.company._dere_has_signing_certificate())
        with self.assertRaises(UserError) as error:
            self.company._dere_signing_certificate()
        self.assertIn("A1", str(error.exception))
        self._restore_company_certificate(saved)
        self.assertTrue(self.company._dere_has_signing_certificate())

    def test_send_without_certificate(self):
        declaration = self._create_declaration("2026-03")
        self._table_period(declaration).action_generate_d1001()
        self._clear_company_certificate()
        with patch(
            "odoo.addons.l10n_br_dere.models.receita_integra.requests.post",
            return_value=_FakeResponse(),
        ) as mocked:
            with self.assertRaises(UserError) as error:
                self._table_period(declaration).action_send_tables()
            self.assertIn("A1", str(error.exception))
            mocked.assert_not_called()

    def test_send_batch_http_error(self):
        declaration = self._create_declaration("2025-12")
        self._table_period(declaration).action_generate_d1001()

        def fake_post(url, **_kwargs):
            if "token" in url:
                return _FakeResponse(
                    payload={"access_token": "tok", "expires_in": 3600}
                )
            return _FakeResponse(status_code=400, text="batch rejected")

        with patch(
            "odoo.addons.l10n_br_dere.models.receita_integra.requests.post",
            side_effect=fake_post,
        ):
            try:
                action = self._table_period(declaration).action_send_tables()
            except UserError:
                return
        self.assertEqual(action["tag"], "display_notification")
        self.assertEqual(self._event(declaration, "D-1001").state, "rejected")

    def test_regenerate_after_reject_creates_new_event(self):
        declaration = self._create_declaration("2025-10")
        self._table_period(declaration).action_generate_d1001()
        event = self._event(declaration, "D-1001")
        declaration.apply_return(event, "0", desc_retorno="Erro")
        self.assertTrue(self._table_period(declaration).can_generate_tables)
        self._table_period(declaration).action_generate_d1001()
        events = self._table_period(declaration).event_ids.filtered(
            lambda ev: ev.event_type == "D-1001"
        )
        self.assertEqual(len(events), 2)
        self.assertTrue(events.filtered(lambda ev: ev.state == "rejected"))
        self.assertTrue(events.filtered(lambda ev: ev.state == "generated"))

    def test_apply_return_xml_and_builder_errors(self):
        declaration = self._create_declaration("2025-11")
        self._table_period(declaration).action_generate_d1001()
        declaration.action_apply_return_xml(RETURN_D9001.encode())
        event = self._event(declaration, "D-1001")
        self.assertEqual(event.state, "accepted")
        parsed = xml_builder.parse_return(RETURN_D9001.encode())
        self.assertEqual(parsed["tpEv"], "D-1001")
        with self.assertRaises(ValueError):
            xml_builder.build_d1001(
                {
                    "id": "x" * 42,
                    "tpOper": "1",
                    "tpAmb": "2",
                    "verAplic": "test",
                    "nrInsc": "12345678",
                    "iniValid": False,
                }
            )

    def test_production_uses_dere_host(self):
        self.company.dere_tp_amb = "1"
        self.company.dere_api_url = "https://api.receitafederal.gov.br/prr-dere"
        self.assertEqual(
            self.company._dere_api_base_url(),
            "https://api.receitafederal.gov.br/dere",
        )
        self.company.dere_api_url = False
        self.assertEqual(
            self.company._dere_api_base_url(),
            "https://api.receitafederal.gov.br/dere",
        )
        self.company.dere_api_url = "https://example.test/dere"
        self.assertEqual(self.company._dere_api_base_url(), "https://example.test/dere")
        self.company.dere_tp_amb = "2"
        self.company.dere_api_url = False
        self.assertEqual(
            self.company._dere_api_base_url(),
            "https://api.receitafederal.gov.br/prr-dere",
        )

    def test_credentials_hidden_from_user_and_readable_with_sudo(self):
        user = self.env["res.users"].create(
            {
                "name": "DeRE clerk",
                "login": "dere.clerk",
                "company_id": self.company.id,
                "company_ids": [Command.set(self.company.ids)],
                "groups_id": [Command.set(self.env.ref("l10n_br_dere.group_user").ids)],
            }
        )
        company = self.env["res.company"].with_user(user).browse(self.company.id)
        self.assertFalse(user.has_group("l10n_br_dere.group_manager"))
        with self.assertRaises(AccessError):
            self.assertFalse(company.dere_client_id)
        self.assertTrue(company.sudo().dere_client_id)
        self.env["l10n_br_dere.receita.integra"]._clear_token(self.company)
        with patch(
            "odoo.addons.l10n_br_dere.models.receita_integra.requests.post",
            return_value=_FakeResponse(
                payload={"access_token": "tok", "expires_in": 3600}
            ),
        ) as mocked:
            token = (
                self.env["l10n_br_dere.receita.integra"]
                .with_user(user)
                ._get_token(company)
            )
        self.assertEqual(token, "tok")
        self.assertEqual(
            mocked.call_args.kwargs.get("auth"), ("demo-client", "demo-secret")
        )
