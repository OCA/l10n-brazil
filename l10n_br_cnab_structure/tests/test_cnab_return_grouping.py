# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo.exceptions import UserError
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
        cls.structure.write(
            {
                "unique_seq_per_segment": False,
                "conf_optional_record_start_pos": 18,
                "conf_optional_record_end_pos": 19,
            }
        )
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

    def test_optional_record_not_configured(self):
        """Without the optional record position the J-52 is not detected:
        previous behavior, where it opens a record of its own."""
        self.structure.write(
            {
                "conf_optional_record_start_pos": 0,
                "conf_optional_record_end_pos": 0,
            }
        )
        wizard = self.env["cnab.import.wizard"].new(
            {"cnab_structure_id": self.structure.id}
        )
        lines = [
            detail_line(1, "J", "PAY001"),
            self._j52_line(2),
            detail_line(3, "J", "PAY002"),
        ]
        details = wizard._get_details(lines, self.batch_boleto)
        self.assertEqual([len(detail) for detail in details], [1, 1, 1])

    def test_optional_record_position_follows_configuration(self):
        """The detection uses the configured position, not a fixed one."""
        # Move the optional record id declared by the J-52 templates to 20-21.
        templates = self.batch_boleto.line_ids.filtered(
            lambda line: line.type == "segment" and line.segment_code != "J"
        )
        id_fields = templates.mapped("field_ids").filtered(
            lambda fld: fld.start_pos == 18 and fld.end_pos == 19 and fld.default_value
        )
        self.assertTrue(id_fields)
        id_fields.write({"start_pos": 20, "end_pos": 21})
        self.structure.write(
            {
                "conf_optional_record_start_pos": 20,
                "conf_optional_record_end_pos": 21,
            }
        )
        wizard = self.env["cnab.import.wizard"].new(
            {"cnab_structure_id": self.structure.id}
        )
        self.assertEqual(wizard._get_optional_record_pos(), (19, 21))

        def j52_at_20(seq):
            line = detail_line(seq, "J")
            return line[:19] + "52" + line[21:]

        lines = [
            detail_line(1, "J", "PAY001"),
            j52_at_20(2),
            detail_line(3, "J", "PAY002"),
        ]
        details = wizard._get_details(lines, self.batch_boleto)
        self.assertEqual([len(detail) for detail in details], [2, 1])
        # "52" at the old place 18-19 is no longer an optional record.
        lines = [
            detail_line(1, "J", "PAY001"),
            self._j52_line(2),
            detail_line(3, "J", "PAY002"),
        ]
        details = wizard._get_details(lines, self.batch_boleto)
        self.assertEqual([len(detail) for detail in details], [1, 1, 1])

    def test_optional_record_positions_are_validated(self):
        for start, end in [(18, 0), (0, 19), (-1, 19), (19, 18), (18, 241)]:
            self.structure.write(
                {
                    "conf_optional_record_start_pos": start,
                    "conf_optional_record_end_pos": end,
                }
            )
            with self.assertRaises(UserError, msg=f"{start}-{end}"):
                self.structure.check_structure()
        self.structure.write(
            {
                "conf_optional_record_start_pos": 18,
                "conf_optional_record_end_pos": 19,
            }
        )
        self.structure.check_structure()
