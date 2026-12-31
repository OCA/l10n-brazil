import importlib.util

from odoo.exceptions import ValidationError
from odoo.tests import Form, TransactionCase, tagged
from odoo.tools import file_path


@tagged("post_install", "-at_install")
class TestL10nBr(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.country_id = cls.env.ref("base.br")

        cls.employee = cls.env["hr.employee"]
        cls.employee = cls.employee.create(
            {
                "address_id": cls.env["res.partner"].search([]).company_id.id,
                "company_id": cls.env["res.partner"].search([]).company_id.id,
                "department_id": cls.env["hr.department"],
                "civil_certificate_type_id": cls.env["hr.civil.certificate.type"],
                "deficiency_id": 1,
                "deficiency_description": "Deficiency in index finger",
                "name": "l10n brazil demo employee",
                "pis_pasep": "496.85994.95-6",
                "vat": "853.334.271-35",
            }
        )

        cls.assertTrue(cls.employee, "Error on create a l10n_br employee")

    def test_invalid_hr_employee_cpf(self):
        try:
            result = self.employee.write({"vat": "853.334.271-351"})
        except ValidationError:
            result = False

        self.assertFalse(result, "Error on update invalid employee cpf")

    def test_cpf_formatted(self):
        """The masked CPF is exposed by vat_formatted_cnpj while vat keeps
        the plain digits (l10n_br_base convention, eSocial ready)."""
        self.employee.write({"vat_formatted_cnpj": "780.048.630-35"})
        self.assertEqual(self.employee.vat, "78004863035")
        self.assertEqual(self.employee.vat_formatted_cnpj, "780.048.630-35")
        self.assertEqual(self.employee.work_contact_id.vat, "78004863035")

    def test_cpf_stored_unformatted(self):
        """The employee vat (CPF) is stored as plain digits and lands on
        the work contact vat, following the l10n_br_base convention
        (eSocial ready)."""
        self.employee.write({"vat": "780.048.630-35"})
        self.assertEqual(self.employee.vat, "78004863035")
        self.assertEqual(self.employee.work_contact_id.vat, "78004863035")

    def test_cpf_propagated_on_create(self):
        """A vat (CPF) given at creation time lands on the auto-created work
        contact vat (the hr module creates the work contact only after
        the related field inverse ran)."""
        employee = self.env["hr.employee"].create(
            {"name": "create-time cpf", "vat": "780.048.630-35"}
        )
        self.assertEqual(employee.vat, "78004863035")
        self.assertEqual(employee.work_contact_id.vat, "78004863035")

    def test_pis_pasep_sanitized(self):
        """PIS/PASEP is stored as plain digits (eSocial ready) while the
        formatted value is exposed by pis_pasep_formatted."""
        self.employee.write({"pis_pasep": "496.85994.95-6"})
        self.assertEqual(self.employee.pis_pasep, "49685994956")
        self.assertEqual(self.employee.pis_pasep_formatted, "496.85994.95-6")

    def test_pis_pasep_formatted_inverse(self):
        self.employee.write({"pis_pasep_formatted": "496.85994.95-6"})
        self.assertEqual(self.employee.pis_pasep, "49685994956")

    def test_invalid_employee_pis_pasep(self):
        try:
            result = self.employee.write({"pis_pasep": "496.851994.95-6"})
        except ValidationError:
            result = False

        self.assertFalse(result, "Error on update invalid employee pis_pasep")

    def test_ctps_sanitized(self):
        """The CTPS number is stored as plain digits (eSocial nrCtps)."""
        self.employee.write({"ctps": "123.456.789-01"})
        self.assertEqual(self.employee.ctps, "12345678901")

    def test_invalid_employee_ctps(self):
        for value in ("123456789012", "1234567890A"):
            with self.subTest(value=value), self.assertRaises(ValidationError):
                self.employee.write({"ctps": value})

    def test_document_fields_stored_as_digits(self):
        """Every fiscal identification document of the employee is stored
        as plain digits: this is the contract private modules and the
        eSocial payloads rely on, whatever the input format."""
        for fname, value in (
            ("vat", "780.048.630-35"),
            ("pis_pasep", "496.85994.95-6"),
            ("ctps", "123.456.789-01"),
        ):
            with self.subTest(field=fname):
                self.employee.write({fname: value})
                stored = self.employee[fname]
                self.assertTrue(
                    stored.isdigit(), f"{fname} stored as {stored!r}, not digits"
                )

    def test_formatted_companions_store_digits(self):
        """Editing through a formatted companion (the mask shown in the
        view) always writes the unformatted value in the database."""
        for fname, formatted, digits in (
            ("vat", "vat_formatted_cnpj", "78004863035"),
            ("pis_pasep", "pis_pasep_formatted", "49685994956"),
        ):
            with self.subTest(field=fname):
                self.employee.write({fname: digits})
                masked = self.employee[formatted]
                self.assertNotEqual(masked, digits, f"{formatted} shows no mask")
                self.employee.write({formatted: masked})
                self.assertEqual(self.employee[fname], digits)

    def test_l10n_br_hr_cbo(self):
        cbo = self.env.ref("l10n_br_hr.1")
        self.assertTrue(
            cbo.display_name == "010105 - Oficial general da aeronáutica",
            "The CBO name by display_name is not valid, expected 'code - name'",
        )

    def test_hr_deficiency(self):
        deficiency_name = self.env["hr.deficiency"].search([])[0].name
        self.assertEqual(
            deficiency_name,
            "Física",
            "The deficiency name get is not valid, expected 'Física'",
        )

    def test_hr_ethnicity(self):
        ethnicity = self.env["hr.ethnicity"].search([])[0].display_name
        self.assertEqual(
            ethnicity,
            "1 - Branca",
            "The ethnicity get is not valid, expectded '1 - Branca'",
        )

    def test_l10n_br_hr_cbo_obsolete(self):
        obsolete = self.env.ref("l10n_br_hr.912")  # 322105
        successor = self.env.ref("l10n_br_hr.2637")  # 322705
        self.assertFalse(obsolete.active)
        self.assertTrue(successor.active)
        job = self.env["hr.job"].create(
            {"name": "Acupuncturist", "cbo_id": obsolete.id}
        )
        path = file_path("l10n_br_hr/migrations/18.0.1.9.0/post-migration.py")
        spec = importlib.util.spec_from_file_location("cbo_post_migration", path)
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)
        migration.migrate(self.env.cr, "18.0.1.8.1")
        self.env.invalidate_all()
        self.assertEqual(job.cbo_id, successor)

    def test_document_uf_domains(self):
        """Only Brazilian states can issue the CTPS and the RG, whatever the
        nationality of the employee."""
        Employee = self.env["hr.employee"]
        br_states = self.env["res.country.state"].search(
            [("country_id", "=", self.env.ref("base.br").id)]
        )
        for fname in ("ctps_uf_id", "identity_uf_id"):
            with self.subTest(field=fname):
                domain = Employee._fields[fname].get_domain_list(Employee)
                self.assertTrue(domain)
                self.assertEqual(
                    self.env["res.country.state"].search(domain), br_states
                )

    def test_default_countries_follow_company(self):
        us = self.env.ref("base.us")
        us_company = self.env["res.company"].create(
            {"name": "US company", "country_id": us.id}
        )
        Employee = self.env["hr.employee"]
        for company, country in (
            (self.env.company, self.env.ref("base.br")),
            (us_company, us),
        ):
            with self.subTest(company=company.name):
                defaults = Employee.with_company(company).default_get(
                    ["country_id", "country_of_birth"]
                )
                self.assertEqual(defaults["country_id"], country.id)
                self.assertEqual(defaults["country_of_birth"], country.id)

    def test_form_fields_follow_company_country(self):
        """The Brazilian documents replace the generic identification number
        only in the companies established in Brazil."""
        us_company = self.env["res.company"].create(
            {"name": "US company", "country_id": self.env.ref("base.us").id}
        )
        for company, is_br in ((self.env.company, True), (us_company, False)):
            employee = (
                self.env["hr.employee"]
                .with_company(company)
                .create({"name": "Form employee", "company_id": company.id})
            )
            with self.subTest(company=company.name):
                form = Form(employee)
                for fname in ("vat_formatted_cnpj", "ctps", "voter_title"):
                    self.assertEqual(
                        bool(form._get_modifier(fname, "invisible")), not is_br, fname
                    )
                self.assertEqual(
                    bool(form._get_modifier("identification_id", "invisible")), is_br
                )

    def test_form_birth_place_follows_country_of_birth(self):
        employee = self.env["hr.employee"].create(
            {
                "name": "Birth place",
                "country_of_birth": self.env.ref("base.br").id,
                "birth_city_id": self.env["res.city"].search([], limit=1).id,
                "place_of_birth": "Typed by hand",
            }
        )
        form = Form(employee)
        self.assertFalse(form._get_modifier("birth_city_id", "invisible"))
        self.assertTrue(form._get_modifier("place_of_birth", "invisible"))
        form.country_of_birth = self.env.ref("base.us")
        self.assertTrue(form._get_modifier("birth_city_id", "invisible"))
        self.assertFalse(form._get_modifier("place_of_birth", "invisible"))
        self.assertFalse(form.birth_city_id)
        self.assertEqual(form.place_of_birth, "Typed by hand")

    def test_cpf_validation_without_country(self):
        emp_no_country = self.env["hr.employee"].create(
            {"name": "Employee Without Country", "country_id": False}
        )
        with self.assertRaises(ValidationError):
            emp_no_country.write({"vat": "123.456.789-00"})

    def test_foreign_employee_of_brazilian_company(self):
        """The vat of a foreigner working for a Brazilian company is a CPF. It
        may be left empty, but a foreign document is refused."""
        us = self.env.ref("base.us")
        employee = self.env["hr.employee"].create(
            {"name": "Foreign employee", "country_id": us.id}
        )
        self.assertFalse(employee.vat)
        employee.write({"vat": "780.048.630-35"})
        self.assertEqual(employee.vat, "78004863035")
        self.assertEqual(employee.vat_formatted_cnpj, "780.048.630-35")
        with self.assertRaises(ValidationError):
            employee.write({"vat": "C01X00T47"})

    def test_foreign_employee_of_foreign_company(self):
        us = self.env.ref("base.us")
        company = self.env["res.company"].create(
            {"name": "US company", "country_id": us.id}
        )
        employee = self.env["hr.employee"].create(
            {
                "name": "Foreign employee",
                "country_id": us.id,
                "company_id": company.id,
            }
        )
        # l10n_br_base validates the vat of the contact by its own country
        employee.work_contact_id.country_id = us
        employee.write({"vat": "C01X00T47"})
        self.assertEqual(employee.vat, "C01X00T47")

    def test_no_phantom_reservist_default_and_no_duplicate_marital(self):
        emp = self.env["hr.employee"].create({"name": "Test Defaults"})
        self.assertFalse(emp.cresv_categ)
        marital_keys = [
            key
            for key, _label in self.env["hr.employee"]._get_marital_status_selection()
        ]
        self.assertIn("cohabitant", marital_keys)
        self.assertNotIn("common_law_marriage", marital_keys)

    def _run_pre_migrate(self, *steps):
        path = file_path("l10n_br_hr/migrations/18.0.1.11.0/pre-migrate.py")
        spec = importlib.util.spec_from_file_location("pre_migrate_1_11", path)
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)
        self.env.flush_all()
        for step in steps:
            getattr(migration, step)(self.env)
        self.env.invalidate_all()

    def test_migration_country_of_birth(self):
        city = self.env["res.city"].search(
            [("country_id", "=", self.env.ref("base.br").id)], limit=1
        )
        us = self.env.ref("base.us")
        Employee = self.env["hr.employee"]
        missing, filled, no_city = Employee.create(
            [
                {"name": "A", "birth_city_id": city.id, "country_of_birth": False},
                {"name": "B", "birth_city_id": city.id, "country_of_birth": us.id},
                {"name": "C", "country_of_birth": False},
            ]
        )
        self._run_pre_migrate("fill_country_of_birth")
        self.assertEqual(missing.country_of_birth, city.country_id)
        self.assertEqual(filled.country_of_birth, us)
        self.assertFalse(no_city.country_of_birth)

    def test_migration_identity_type(self):
        types = self.env["hr.identity.type"].create(
            [{"name": "Type 1", "initials": "T1"}, {"name": "Type 2", "initials": "T2"}]
        )
        linked, filled = self.env["hr.employee"].create(
            [{"name": "A"}, {"name": "B", "identity_type_id": types[1].id}]
        )
        self.env.cr.execute(
            """
            CREATE TABLE hr_employee_hr_identity_type_rel (
                hr_identity_type_id integer, hr_employee_id integer
            )
            """
        )
        self.env.cr.executemany(
            "INSERT INTO hr_employee_hr_identity_type_rel VALUES (%s, %s)",
            [
                (types[1].id, linked.id),
                (types[0].id, linked.id),
                (types[0].id, filled.id),
            ],
        )
        self._run_pre_migrate("migrate_identity_type")
        self.assertEqual(linked.identity_type_id, types[0])
        self.assertEqual(filled.identity_type_id, types[1])
        self.env.cr.execute("SELECT to_regclass('hr_employee_hr_identity_type_rel')")
        self.assertFalse(self.env.cr.fetchone()[0])

    def test_migration_marital_and_reservist(self):
        phantom, real = self.env["hr.employee"].create(
            [
                {"name": "A", "cresv_categ": "3"},
                {"name": "B", "cresv_categ": "3", "creservist": "123"},
            ]
        )
        self.env.flush_all()
        self.env.cr.execute(
            "UPDATE hr_employee SET marital = 'common_law_marriage' WHERE id = %s",
            (phantom.id,),
        )
        self._run_pre_migrate("migrate_marital", "clean_reservist_category")
        self.assertEqual(phantom.marital, "cohabitant")
        self.assertFalse(phantom.cresv_categ)
        self.assertEqual(real.cresv_categ, "3")
