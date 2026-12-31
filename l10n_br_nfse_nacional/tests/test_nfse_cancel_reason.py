# Copyright 2026 KMEE INFORMATICA LTDA
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from unittest import mock

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, tagged

from odoo.addons.l10n_br_nfse_nacional.constants.nfse_nacional import (
    PROVEDOR_NFSE_NACIONAL,
)

NFSE_KEY = "42024042" + "1" + "5" * 41
ADN_CANCEL = (
    "odoo.addons.l10n_br_nfse_nacional.models.document.L10nBrFiscalDocument._adn_cancel"
)


@tagged("post_install", "-at_install")
class TestNfseCancelReason(TransactionCase):
    """The xMotivo goes out stripped and with 15 to 255 characters."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.doc = cls.env.ref(
            "l10n_br_nfse_nacional.demo_nfse_lc", raise_if_not_found=False
        )
        if cls.doc:
            cls.doc.company_id.write(
                {
                    "processador_edoc": "oca",
                    "provedor_nfse": PROVEDOR_NFSE_NACIONAL,
                }
            )

    def setUp(self):
        super().setUp()
        self.assertTrue(self.doc, "l10n_br_nfse_nacional demo data is not installed")

    def test_the_reason_is_stripped(self):
        clean = self.doc._nfse10_clean_cancel_reason("  TOMADOR NAO INFORMADO \n ")
        self.assertEqual(clean, "TOMADOR NAO INFORMADO")

    def test_the_length_is_counted_after_the_strip(self):
        # 14 characters plus padding is still too short
        with self.assertRaisesRegex(UserError, "between 15 and 255"):
            self.doc._nfse10_clean_cancel_reason("   " + "X" * 14 + "   ")
        self.assertEqual(
            self.doc._nfse10_clean_cancel_reason(" " + "X" * 15 + " "), "X" * 15
        )

    def test_upper_limit(self):
        self.assertEqual(self.doc._nfse10_clean_cancel_reason("X" * 255), "X" * 255)
        with self.assertRaisesRegex(UserError, "between 15 and 255"):
            self.doc._nfse10_clean_cancel_reason("X" * 256)

    def test_empty_reason(self):
        for value in (False, "", "    "):
            with self.assertRaisesRegex(UserError, "between 15 and 255"):
                self.doc._nfse10_clean_cancel_reason(value)

    def test_inner_line_breaks_and_non_latin1_are_cleaned(self):
        clean = self.doc._nfse10_clean_cancel_reason(
            "TOMADOR\tNAO\nINFORMADO \u2013 \u201cerro\u201d \u2713"
        )
        self.assertEqual(clean, 'TOMADOR NAO INFORMADO - "erro"')

    def test_the_length_is_counted_after_the_cleaning(self):
        with self.assertRaisesRegex(UserError, "between 15 and 255"):
            self.doc._nfse10_clean_cancel_reason("X" * 14 + " \u2713\u2713\u2713")

    def test_cancel_sends_the_stripped_reason(self):
        self.doc.write({"nfse_key": NFSE_KEY, "state_edoc": "autorizada"})
        with mock.patch(ADN_CANCEL, autospec=True) as adn_cancel:
            self.doc._document_cancel("TOMADOR NAO INFORMADO ")
        self.assertEqual(adn_cancel.call_args.args[1], "TOMADOR NAO INFORMADO")
        self.assertEqual(self.doc.cancel_reason, "TOMADOR NAO INFORMADO")

    def test_the_event_xml_carries_the_stripped_reason(self):
        self.doc.nfse_key = NFSE_KEY
        reason = self.doc._nfse10_clean_cancel_reason("  TOMADOR NAO INFORMADO  ")
        ped = self.doc._build_cancel_pedreg(reason, "1")
        xml = self.doc._serialize_pedreg(ped)
        self.assertIn("<xMotivo>TOMADOR NAO INFORMADO</xMotivo>", xml)

    def test_a_short_reason_stops_before_the_adn(self):
        self.doc.write({"nfse_key": NFSE_KEY, "state_edoc": "autorizada"})
        with mock.patch(ADN_CANCEL, autospec=True) as adn_cancel:
            with self.assertRaises(UserError):
                self.doc._document_cancel("curto")
        adn_cancel.assert_not_called()
        self.assertEqual(self.doc.state_edoc, "autorizada")

    def test_a_replaced_note_keeps_its_justification(self):
        # replaced through subst: no event is sent, nothing is cleaned or checked
        self.doc.write({"nfse_key": NFSE_KEY, "state_edoc": "autorizada"})
        with mock.patch(ADN_CANCEL, autospec=True) as adn_cancel:
            self.doc.with_context(
                nfse_replaced_xml=("<sent/>", "<answer/>", "123")
            )._document_cancel("  curto ")
        adn_cancel.assert_not_called()
        self.assertEqual(self.doc.cancel_reason, "  curto ")

    def test_other_documents_of_the_recordset_are_untouched(self):
        other = self.doc.copy({"nfse_key": False})
        self.doc.write({"nfse_key": NFSE_KEY, "state_edoc": "autorizada"})
        reason = "  " + "X" * 20 + "  "
        with (
            mock.patch(
                "odoo.addons.l10n_br_nfse_nacional.models.document.filter_nfse_nacional",
                side_effect=lambda record: record == self.doc,
            ),
            mock.patch(ADN_CANCEL, autospec=True) as adn_cancel,
        ):
            (self.doc | other)._document_cancel(reason)
        adn_cancel.assert_called_once()
        self.assertEqual(self.doc.cancel_reason, "X" * 20)
        self.assertEqual(other.cancel_reason, reason)
