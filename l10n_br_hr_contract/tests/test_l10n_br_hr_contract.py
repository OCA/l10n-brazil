from odoo.tests import Form, TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestL10nBrContract(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.job_1, cls.job_2 = cls.env["hr.job"].create(
            [{"name": "Job Sync 1"}, {"name": "Job Sync 2"}]
        )
        cls.employee = cls.env["hr.employee"].create(
            {"name": "Job Sync Employee", "job_id": cls.job_1.id}
        )

    def _create_contract(self, state, date_start="2025-01-01", date_end=False):
        return self.env["hr.contract"].create(
            {
                "name": "Job Sync Contract",
                "employee_id": self.employee.id,
                "wage": 3000,
                "date_start": date_start,
                "date_end": date_end,
                "state": state,
                "admission_type_id": self.env["hr.contract.admission.type"]
                .search([], limit=1)
                .id,
                "labor_regime_id": self.env["hr.contract.labor.regime"]
                .search([], limit=1)
                .id,
                "salary_unit": self.env["hr.contract.salary.unit"]
                .search([], limit=1)
                .id,
            }
        )

    def test_hr_contract_create(self):
        contract = self.env["hr.contract"]
        contract = contract.create(
            {
                "name": "Test Contract",
                "employee_id": self.env["hr.employee"].search([])[0].id,
                "job_id": self.env["hr.job"].search([])[0].id,
                "wage": 2000,
                "notes": "Demo notes",
                "trial_date_end": "2016-03-01",
                "date_start": "2016-03-02",
                # "working_hours":
                #     self.env["resource.calendar"].search([])[0].id,
                "admission_type_id": self.env["hr.contract.admission.type"]
                .search([])[0]
                .id,
                "labor_bond_type_id": self.env["hr.contract.labor.bond.type"]
                .search([])[0]
                .id,
                "labor_regime_id": self.env["hr.contract.labor.regime"]
                .search([])[0]
                .id,
                "salary_unit": self.env["hr.contract.salary.unit"].search([])[0].id,
                "union_cnpj": "00.874.955/0001-78",
                "union_entity_code": "DU",
                "discount_union_contribution": True,
                "monthly_hours": 180,
                "weekly_hours": 45,
                "resignation_date": "2016-06-20",
                "resignation_cause_id": self.env["hr.contract.resignation.cause"]
                .search([])[0]
                .id,
                "notice_of_termination_id": self.env["hr.contract.notice.termination"]
                .search([])[0]
                .id,
                "notice_of_termination_date": "2016-06-20",
                "by_death": "143710 01 55 2011 4 08192 439 3151559-28",
            }
        )

        self.assertTrue(contract, "Error on create a l10n_br contract")

    def test_admission_type(self):
        admission_type = (
            self.env["hr.contract.admission.type"].search([])[0].display_name
        )
        self.assertEqual(
            admission_type,
            "1 - Admissão",
            "The admission type name by name_get is not valid, "
            "expected 'code - name'",
        )

    def test_labor_regime(self):
        labor_regime = self.env["hr.contract.labor.regime"].search([])[0].display_name
        self.assertEqual(
            labor_regime,
            "CLT - Consolidação das Leis de " "Trabalho",
            "The labor regime name by name_get is not valid," " expected 'code - name'",
        )

    def test_labor_bond_type(self):
        labor_bond_obj = self.env["hr.contract.labor.bond.type"]
        labor_bond = labor_bond_obj.search([])[0].display_name
        self.assertEqual(
            labor_bond,
            "10 - Trabalhador urbano vinculado a"
            " empregador pessoa jurídica por contrato"
            " de trabalho regido pela CLT, por prazo"
            " indeterminado",
            "The labor bond type name by name_get is not valid,"
            " expected 'code - name'",
        )

    def test_salary_unit(self):
        salary_unit = self.env["hr.contract.salary.unit"].search([])[0].display_name
        self.assertEqual(
            salary_unit,
            "1 - Hourly",
            "The salary unit name by name_get is not valid," " expected 'code - name'",
        )

    def test_resignation_cause(self):
        res_cause_obj = self.env["hr.contract.resignation.cause"]
        resignation_cause = res_cause_obj.search([])[0].display_name
        self.assertEqual(
            resignation_cause,
            "10 - Rescisão de contrato de"
            " trabalho por justa causa e"
            " iniciativa do empregador ou"
            " demissão de servidor",
            "The resignation cause name by name_get is not valid,"
            " expected 'code - name'",
        )

    def test_job_change_reaches_employee_only_on_save(self):
        contract = self._create_contract("open")
        form = Form(contract)
        form.job_id = self.job_2
        self.assertEqual(self.employee.job_id, self.job_1)
        form.save()
        self.assertEqual(self.employee.job_id, self.job_2)

    def test_clearing_contract_job_keeps_employee_job(self):
        contract = self._create_contract("open")
        with Form(contract) as form:
            form.job_id = self.env["hr.job"]
        self.assertFalse(contract.job_id)
        self.assertEqual(self.employee.job_id, self.job_1)

    def test_job_of_not_running_contract_keeps_employee_job(self):
        self._create_contract("open")
        contracts = [
            self._create_contract("draft"),
            self._create_contract("close", "2024-01-01", "2024-12-31"),
        ]
        for contract in contracts:
            with self.subTest(state=contract.state):
                with Form(contract) as form:
                    form.job_id = self.job_2
                self.assertEqual(contract.job_id, self.job_2)
                self.assertEqual(self.employee.job_id, self.job_1)

    def test_resignation_cause_10_and_11_distinct(self):
        cause_10 = self.env.ref("l10n_br_hr_contract.hr_contract_resignation_10")
        cause_11 = self.env.ref("l10n_br_hr_contract.hr_contract_resignation_11")
        self.assertEqual(cause_10.fgts_withdraw_code, "00")
        self.assertEqual(cause_11.fgts_withdraw_code, "01")
        self.assertNotEqual(cause_10.name, cause_11.name)
        self.assertIn("sem justa causa", cause_11.name)
