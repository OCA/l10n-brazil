# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

import re
from contextlib import suppress
from datetime import datetime

from freezegun import freeze_time

from odoo import Command
from odoo.exceptions import ValidationError
from odoo.tests.common import TransactionCase

from odoo.addons.l10n_br_fiscal.constants.fiscal import DOCUMENT_STATE_DRAFT

NFE_REF = "l10n_br_nfe.demo_nfe_natural_icms_18_red_51_11"

# Some user time zones of Brazil, none, and others that would show the
# dependency more violently.
USER_TZS = (False, "America/Sao_Paulo", "America/Belem", "UTC", "Asia/Tokyo")

# (label, naive UTC document date, dhEmi, access key month): Brazil is UTC-3
# all year, so 23:30 of December 31st is already January 1st in UTC.
INSTANTS = (
    (
        "31/12 00:00 BRT",
        datetime(2026, 12, 31, 3, 0, 0),
        "2026-12-31T00:00:00-03:00",
        "2612",
    ),
    (
        "31/12 23:30 BRT",
        datetime(2027, 1, 1, 2, 30, 0),
        "2026-12-31T23:30:00-03:00",
        "2612",
    ),
    (
        "01/01 00:00 BRT",
        datetime(2027, 1, 1, 3, 0, 0),
        "2027-01-01T00:00:00-03:00",
        "2701",
    ),
)


class Rollback(Exception):
    """Undo what an export scenario did, so the demo document can be reused."""


class TestNFeCompanyTimezone(TransactionCase):
    """dhEmi, the month of the access key and the check of the key against the
    emission date follow the time zone of the company, whatever the time zone
    of the user that exports the document."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.nfe = cls.env.ref(NFE_REF)
        cls.company = cls.nfe.company_id
        # the company has no time zone of its own, the default applies
        cls.company.partner_id.tz = False

    def _as_user_with_tz(self, tz):
        """What the web client does: the tz of the user goes to the context."""
        self.env.user.sudo().tz = tz
        return self.nfe.with_context(tz=tz, force_product_lang="en_US")

    def _prepare(self, nfe, document_date):
        if nfe.state_edoc != DOCUMENT_STATE_DRAFT:
            nfe.action_document_back2draft()
        nfe._register_hook()
        nfe.nfe40_detPag = [
            Command.clear(),
            Command.create(
                {
                    "nfe40_indPag": "0",
                    "nfe40_tPag": "01",
                    "nfe40_vPag": nfe.amount_financial_total,
                }
            ),
        ]
        nfe.write(
            {
                "document_key": False,
                "document_date": document_date,
                "date_in_out": document_date,
            }
        )

    def _export(self, tz, document_date):
        """Confirm and export the demo NF-e as a user with the given time zone
        and return what came out of it, undoing everything afterwards."""
        result = {}
        with suppress(Rollback):
            with self.env.cr.savepoint():
                nfe = self._as_user_with_tz(tz)
                self._prepare(nfe, document_date)
                nfe.action_document_confirm()
                nfe.nfe40_cNF = "06277716"
                nfe._document_export()
                xml = nfe.send_file_id.raw.decode()
                result["key"] = nfe.document_key
                result["state"] = nfe.state_edoc
                result["error"] = nfe.xml_error_message
                for tag in ("dhEmi", "dhSaiEnt"):
                    found = re.search(rf"<{tag}>([^<]+)</{tag}>", xml)
                    result[tag] = found.group(1) if found else None
                raise Rollback
        self.env.invalidate_all()
        return result

    def test_dhemi_and_key_follow_the_company_not_the_user(self):
        for label, document_date, dh_emi, key_month in INSTANTS:
            for tz in USER_TZS:
                with self.subTest(instant=label, user_tz=tz):
                    result = self._export(tz, document_date)
                    self.assertFalse(result["error"], result["error"])
                    self.assertEqual(result["dhEmi"], dh_emi)
                    self.assertEqual(result["dhSaiEnt"], dh_emi)
                    self.assertEqual(result["key"][2:6], key_month)

    def test_company_in_another_zone_drives_the_export(self):
        """The rule is the zone of the company, not a hard-coded -03:00."""
        self.company.partner_id.tz = "America/Manaus"
        for tz in (False, "America/Sao_Paulo"):
            with self.subTest(user_tz=tz):
                # 2027-01-01 03:30 UTC is 23:30 of December 31st in Manaus
                result = self._export(tz, datetime(2027, 1, 1, 3, 30, 0))
                self.assertFalse(result["error"], result["error"])
                self.assertEqual(result["dhEmi"], "2026-12-31T23:30:00-04:00")
                self.assertEqual(result["key"][2:6], "2612")

    def test_export_without_company_keeps_the_user_zone(self):
        """No company, no reference: spec_driven_model keeps its behaviour."""
        document = self.env["l10n_br_fiscal.document"].new(
            {"company_id": False, "document_date": datetime(2027, 1, 1, 2, 30, 0)}
        )
        self.env.user.sudo().tz = "America/Belem"
        document = document.with_context(tz="America/Belem")
        self.assertEqual(
            document._export_datetime("document_date"), "2026-12-31T23:30:00-03:00"
        )
        document = document.with_context(tz="Asia/Tokyo")
        self.assertEqual(
            document._export_datetime("document_date"), "2027-01-01T11:30:00+09:00"
        )

    def test_key_month_check_follows_the_company(self):
        """A document opened at 23:30 BRT of December 31st carries the key of
        2026 and the check of the key against the date accepts it for a user
        without time zone; a key of another month is still refused."""
        for tz in (False, "America/Belem"):
            with self.subTest(user_tz=tz):
                with suppress(Rollback):
                    with self.env.cr.savepoint():
                        nfe = self._as_user_with_tz(tz)
                        self._prepare(nfe, datetime(2027, 1, 1, 2, 30, 0))
                        nfe.action_document_confirm()
                        self.assertEqual(nfe.document_key[2:6], "2612")
                        nfe._check_document_date_key()  # must not raise
                        wrong_key = nfe.document_key[:2] + "2701" + nfe.document_key[6:]
                        with self.assertRaises(ValidationError):
                            nfe.document_key = wrong_key
                        raise Rollback
                self.env.invalidate_all()

    def _refresh_future_date(self, tz, now):
        """Document created for the 1st of January (future for the moment of
        ``now``), sent at ``now``: return the key before and after."""
        result = {}
        with suppress(Rollback):
            with self.env.cr.savepoint():
                nfe = self._as_user_with_tz(tz)
                self._prepare(nfe, datetime(2027, 1, 1, 5, 0, 0))
                nfe.action_document_confirm()
                result["key_before"] = nfe.document_key
                with freeze_time(now):
                    nfe._refresh_future_document_date()
                result["date"] = nfe.document_date
                result["key_after"] = nfe.document_key
                raise Rollback
        self.env.invalidate_all()
        return result

    def test_future_date_keeps_the_key_of_the_company_month(self):
        """Sent at 23:30 BRT of December 31st, a document dated 1st of January
        gets the current date: its key is rebuilt for December in the zone of
        the company, whatever the zone of the user (January in UTC)."""
        for tz in USER_TZS:
            with self.subTest(user_tz=tz):
                result = self._refresh_future_date(tz, "2027-01-01 02:30:00")
                self.assertEqual(result["date"], datetime(2027, 1, 1, 2, 30))
                self.assertEqual(result["key_before"][2:6], "2701")
                self.assertEqual(result["key_after"][2:6], "2612")

    def test_future_date_keeps_the_key_when_the_company_month_is_the_same(self):
        """The same document sent at 00:30 BRT of January 1st is still in the
        month of its key: the key is kept, for every user."""
        for tz in USER_TZS:
            with self.subTest(user_tz=tz):
                result = self._refresh_future_date(tz, "2027-01-01 03:30:00")
                self.assertEqual(result["date"], datetime(2027, 1, 1, 3, 30))
                self.assertEqual(result["key_after"], result["key_before"])

    def test_credit_adjustment_period_follows_the_company(self):
        """gAjusteCompet informs the period of the document (competApur)."""
        for tz in USER_TZS:
            for label, document_date, _dh_emi, key_month in INSTANTS:
                with self.subTest(instant=label, user_tz=tz):
                    with suppress(Rollback):
                        with self.env.cr.savepoint():
                            nfe = self._as_user_with_tz(tz)
                            nfe.document_date = document_date
                            export_dict = {}
                            nfe.fiscal_line_ids[0]._export_tag_nfe_40_gajustecompet(
                                None, None, export_dict
                            )
                            self.assertEqual(
                                str(export_dict["competApur"]),
                                f"20{key_month[:2]}-{key_month[2:]}",
                            )
                            raise Rollback
                    self.env.invalidate_all()
