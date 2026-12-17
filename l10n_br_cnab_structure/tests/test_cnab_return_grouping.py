# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo.tests import tagged
from odoo.tests.common import TransactionCase


def detail_line(seq, segment, your_number=""):
    """Synthetic CNAB 240 detail record (bank 341, batch 0001), zero filled
    so that numeric and date fields parse."""
    line = f"34100013{seq:05d}{segment}".ljust(240, "0")
    if your_number:
        line = line[:73] + your_number.ljust(20) + line[93:]
    return line


@tagged("post_install", "-at_install")
class TestCnabReturnGrouping(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.structure = cls.env.ref("l10n_br_cnab_structure.cnab_itau_240")
        cls.structure.unique_seq_per_segment = False
        cls.batch_payment = cls.env.ref(
            "l10n_br_cnab_structure.cnab_itau_240_pagamentos"
        )
        cls.batch_boleto = cls.env.ref("l10n_br_cnab_structure.cnab_itau_240_boleto")

    def setUp(self):
        super().setUp()
        # A new record lives only in the cache, which is reset between tests.
        self.wizard = self.env["cnab.import.wizard"].new(
            {"cnab_structure_id": self.structure.id}
        )

    def _segment_codes(self, details):
        return [[segment["raw_line"][13] for segment in detail] for detail in details]

    def test_segment_b_shares_sequence_with_a(self):
        """Return echoing the remittance numbering: A=1, B=1, A=2, B=2."""
        lines = [
            detail_line(1, "A", "PAY001"),
            detail_line(1, "B"),
            detail_line(2, "A", "PAY002"),
            detail_line(2, "B"),
        ]
        details = self.wizard._get_details(lines, self.batch_payment)
        self.assertEqual(self._segment_codes(details), [["A", "B"], ["A", "B"]])
        self.assertEqual(details[0][0]["raw_line"][73:79], "PAY001")
        self.assertEqual(details[1][0]["raw_line"][73:79], "PAY002")

    def test_segment_b_with_its_own_sequence(self):
        """Return renumbering each physical segment: A=1, B=2, A=3, B=4.
        B must stay with its A instead of becoming an empty event."""
        lines = [
            detail_line(1, "A", "PAY001"),
            detail_line(2, "B"),
            detail_line(3, "A", "PAY002"),
            detail_line(4, "B"),
        ]
        details = self.wizard._get_details(lines, self.batch_payment)
        self.assertEqual(self._segment_codes(details), [["A", "B"], ["A", "B"]])
        self.assertEqual(details[0][0]["line_template"].segment_code, "A")
        self.assertEqual(details[0][1]["line_template"].segment_code, "B")

    def test_segment_j_one_event_per_record(self):
        """Boleto batch: J=1, J=2 are two records."""
        lines = [detail_line(1, "J", "PAY001"), detail_line(2, "J", "PAY002")]
        details = self.wizard._get_details(lines, self.batch_boleto)
        self.assertEqual(self._segment_codes(details), [["J"], ["J"]])

    def test_each_record_keeps_your_number(self):
        """A+B records with their own sequence numbers give one event value
        dict per record, each with its your_number (no empty B-only event)."""
        lines = [
            detail_line(1, "A", "PAY001"),
            detail_line(2, "B"),
            detail_line(3, "A", "PAY002"),
            detail_line(4, "B"),
        ]
        details = self.wizard._get_details(lines, self.batch_payment)
        your_numbers = [
            self.wizard._get_dict_value_from_line(detail[0]).get("your_number")
            for detail in details
        ]
        self.assertEqual(your_numbers, ["PAY001", "PAY002"])

    def _j52_line(self, seq):
        """Optional record J-52 (identified by "52" at positions 18-19)."""
        line = detail_line(seq, "J")
        return line[:17] + "52" + line[19:]

    def test_j52_with_its_own_sequence_stays_with_j(self):
        """Itau boleto return renumbering J=1, J-52=2, J=3, J-52=4: the J-52
        shares the segment letter J but is not a new record."""
        lines = [
            detail_line(1, "J", "PAY001"),
            self._j52_line(2),
            detail_line(3, "J", "PAY002"),
            self._j52_line(4),
        ]
        details = self.wizard._get_details(lines, self.batch_boleto)
        self.assertEqual(len(details), 2)
        self.assertEqual([len(detail) for detail in details], [2, 2])
        self.assertEqual(details[0][0]["raw_line"][73:79], "PAY001")
        self.assertEqual(details[1][0]["raw_line"][73:79], "PAY002")

    def test_j52_sharing_the_sequence_of_j(self):
        lines = [
            detail_line(1, "J", "PAY001"),
            self._j52_line(1),
            detail_line(2, "J", "PAY002"),
            self._j52_line(2),
        ]
        details = self.wizard._get_details(lines, self.batch_boleto)
        self.assertEqual([len(detail) for detail in details], [2, 2])

    def test_j52_pix_stays_with_j(self):
        """J, J-52 and J-52 PIX (way 47) of the same record: one event."""
        lines = [
            detail_line(1, "J", "PAY001"),
            self._j52_line(2),
            self._j52_line(3),
            detail_line(4, "J", "PAY002"),
            self._j52_line(5),
        ]
        details = self.wizard._get_details(lines, self.batch_boleto)
        self.assertEqual([len(detail) for detail in details], [3, 2])

    def test_j_after_j52_opens_a_new_record(self):
        lines = [
            detail_line(1, "J", "PAY001"),
            self._j52_line(2),
            detail_line(3, "J", "PAY002"),
        ]
        details = self.wizard._get_details(lines, self.batch_boleto)
        self.assertEqual([len(detail) for detail in details], [2, 1])
