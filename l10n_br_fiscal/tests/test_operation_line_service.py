# Copyright (C) 2026-Today - KMEE (<https://kmee.com.br>).
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo.tests.common import TransactionCase

from odoo.addons.l10n_br_base.tests.tools import load_fixture_files

from .tools import load_fiscal_fixture_files


class TestOperationLineService(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        load_fiscal_fixture_files(cls.env)
        load_fixture_files(
            cls.env, "l10n_br_fiscal", file_names=["fiscal_document_nfse_demo.xml"]
        )
        cls.document = cls.env.ref("l10n_br_fiscal.demo_nfse_same_state")
        cls.line = cls.env.ref("l10n_br_fiscal.demo_nfse_line_same_state_1-1")
        cls.operation_line = cls.env.ref("l10n_br_fiscal.fo_venda_servico")
        cls.product = cls.line.product_id
        cls.city = cls.document.company_id.city_id
        ServiceType = cls.env["l10n_br_fiscal.service.type"]
        cls.other_service = ServiceType.search(
            [
                ("id", "!=", cls.product.service_type_id.id),
                ("internal_type", "=", "normal"),
            ],
            limit=1,
        )
        CityCode = cls.env["l10n_br_fiscal.city.taxation.code"]
        cls.product_code = CityCode.create(
            {"code": "TSTPRD", "name": "Product code", "city_id": cls.city.id}
        )
        cls.operation_code = CityCode.create(
            {"code": "TSTOPE", "name": "Operation code", "city_id": cls.city.id}
        )
        cls.other_city_code = CityCode.create(
            {
                "code": "TSTOTH",
                "name": "Code of another city",
                "city_id": cls.env["res.city"]
                .search([("id", "!=", cls.city.id)], limit=1)
                .id,
            }
        )
        cls.product.city_taxation_code_ids = cls.product_code

    def _new_line(self):
        line = self.line
        return self.env["l10n_br_fiscal.document.line"].create(
            {
                "document_id": line.document_id.id,
                "name": "Service",
                "product_id": line.product_id.id,
                "uom_id": line.uom_id.id,
                "quantity": 1,
                "fiscal_operation_type": "out",
                "fiscal_operation_id": line.fiscal_operation_id.id,
                "fiscal_operation_line_id": self.operation_line.id,
            }
        )

    def test_from_operation_line(self):
        self.operation_line.write(
            {
                "service_type_id": self.other_service.id,
                "city_taxation_code_ids": [(6, 0, self.operation_code.ids)],
            }
        )
        line = self._new_line()
        self.assertEqual(line.service_type_id, self.other_service)
        self.assertEqual(line.city_taxation_code_id, self.operation_code)

    def test_operation_line_code_of_another_city(self):
        self.operation_line.city_taxation_code_ids = self.other_city_code
        line = self._new_line()
        self.assertEqual(line.city_taxation_code_id, self.product_code)
