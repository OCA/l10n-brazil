# @ 2020 KMEE INFORMATICA LTDA - www.kmee.com.br -
#   Gabriel Cardoso de Faria <gabriel.cardoso@kmee.com.br>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

import logging
import os
from datetime import datetime

from xmldiff import main

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase
from odoo.tools import config

from odoo.addons import l10n_br_mdfe

from .tools import load_mdfe_fixture_files

_logger = logging.getLogger(__name__)


class TestMDFeSerialize(TransactionCase):
    @classmethod
    def setUpClass(cls, mdfe_list):
        super().setUpClass()
        load_mdfe_fixture_files(cls.env)
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.mdfe_list = mdfe_list
        for mdfe_data in cls.mdfe_list:
            mdfe = cls.env.ref(mdfe_data["record_ref"])
            mdfe_data["mdfe"] = mdfe
            cls.prepare_test_mdfe(mdfe)

    @classmethod
    def prepare_test_mdfe(cls, mdfe):
        """
        Performs actions necessary to prepare an MDFe of the demo data to
        perform the tests
        """
        if mdfe.state != "em_digitacao":  # 2nd test run
            mdfe.action_document_back2draft()

        if mdfe.mdfe_modal == "1":
            cls.prepare_modal_rodoviario_data(mdfe)
        elif mdfe.mdfe_modal == "2":
            cls.prepare_modal_aereo_data(mdfe)
        elif mdfe.mdfe_modal == "3":
            cls.prepare_modal_aquaviario_data(mdfe)
        elif mdfe.mdfe_modal == "4":
            cls.prepare_modal_ferroviario_data(mdfe)

        mdfe.action_document_confirm()
        mdfe.document_date = datetime.strptime(
            "2020-01-01T11:00:00", "%Y-%m-%dT%H:%M:%S"
        )
        mdfe.mdfe30_cMDF = "20801844"

        mdfe._document_export()

    @classmethod
    def prepare_modal_rodoviario_data(cls, mdfe):
        mdfe.mdfe30_codAgPorto = "12345678"

        # infANTT
        mdfe.mdfe30_RNTRC = "12345678"
        mdfe.mdfe30_categCombVeic = "02"
        mdfe.mdfe30_infCIOT = [
            Command.create(
                {
                    "is_company": False,
                    "mdfe30_CIOT": "123456789101",
                    "mdfe30_CPF": "99999999999",
                },
            ),
        ]
        mdfe.mdfe30_disp = [
            Command.create(
                {
                    "mdfe30_CNPJForn": "99999999999999",
                    "mdfe30_CNPJPg": "99999999999999",
                    "mdfe30_nCompra": "1234",
                    "mdfe30_vValePed": 5,
                    "mdfe30_tpValePed": "01",
                },
            ),
        ]
        mdfe.mdfe30_infPag = [
            Command.create(
                {
                    "partner_id": mdfe.env.ref("l10n_br_base.res_partner_intel").id,
                    "mdfe30_vContrato": 5,
                    "mdfe30_indPag": "0",
                    "payment_type": "pix",
                    "mdfe30_PIX": "99999999999999",
                    "mdfe30_comp": [
                        (
                            0,
                            0,
                            {
                                "mdfe30_tpComp": "01",
                                "mdfe30_vComp": 5,
                            },
                        )
                    ],
                },
            ),
        ]

        # veicTracao
        mdfe.mdfe30_cInt = "1"
        mdfe.mdfe30_RENAVAM = "42423325472"
        mdfe.mdfe30_placa = "AAA1233"
        # The MDF-e is issued by the company itself, so no transport type /
        # owner is required. mdfe30_tpTransp may be defined as a related or
        # as a spec field depending on the model loading order, so clear both
        # the logical field and the spec field.
        mdfe.mdfe_transp_type = False
        mdfe.mdfe30_tpTransp = False
        mdfe.mdfe30_tara = 7500
        mdfe.mdfe30_capKG = 42500
        mdfe.mdfe30_capM3 = 300
        mdfe.mdfe30_tpRod = "03"
        mdfe.mdfe30_tpCar = "00"
        mdfe.rodo_vehicle_state_id = mdfe.env.ref("base.state_br_ac").id
        mdfe.mdfe30_condutor = [
            Command.create(
                {
                    "mdfe30_xNome": "Teste",
                    "mdfe30_CPF": "99999999999",
                },
            ),
            Command.create(
                {
                    "mdfe30_xNome": "Teste2",
                    "mdfe30_CPF": "99999999999",
                },
            ),
        ]

        # veicReboque
        mdfe.mdfe30_veicReboque = [
            Command.create(
                {
                    "mdfe30_cInt": "2",
                    "mdfe30_placa": "AAA4321",
                    "mdfe30_RENAVAM": "11557770179",
                    "mdfe30_tara": 7200,
                    "mdfe30_capKG": 42500,
                    "mdfe30_capM3": 300,
                    "mdfe30_tpCar": "00",
                    "mdfe30_UF": "AC",
                },
            )
        ]

    @classmethod
    def prepare_modal_aereo_data(cls, mdfe):
        mdfe.mdfe30_nac = "TEST"
        mdfe.mdfe30_matr = "TEST"
        mdfe.mdfe30_nVoo = "123456789"
        mdfe.mdfe30_cAerEmb = "OACI"
        mdfe.mdfe30_cAerDes = "OACI"
        mdfe.mdfe30_dVoo = datetime.strptime("2020-01-01", "%Y-%m-%d")

    @classmethod
    def prepare_modal_aquaviario_data(cls, mdfe):
        mdfe.mdfe30_irin = "1234567899"
        mdfe.mdfe30_tpEmb = "01"
        mdfe.mdfe30_cEmbar = "123456"
        mdfe.mdfe30_xEmbar = "teste"
        mdfe.mdfe30_nViag = "123456"
        mdfe.mdfe30_cPrtEmb = "BRADR"
        mdfe.mdfe30_cPrtDest = "BRAFU"
        mdfe.mdfe30_infTermCarreg = [
            Command.create({"loading_harbor": "BRADR"}),
            Command.create({"loading_harbor": "BRANT"}),
        ]
        mdfe.mdfe30_infTermDescarreg = [
            Command.create({"unloading_harbor": "BRAFU"}),
            Command.create({"unloading_harbor": "BRBZC"}),
        ]

    @classmethod
    def prepare_modal_ferroviario_data(cls, mdfe):
        mdfe.mdfe30_dhTrem = datetime.strptime(
            "2020-01-01T11:00:00", "%Y-%m-%dT%H:%M:%S"
        )
        mdfe.mdfe30_xPref = "TES"
        mdfe.mdfe30_xOri = "TES"
        mdfe.mdfe30_xDest = "TES"
        mdfe.mdfe30_qVag = 2
        mdfe.mdfe30_vag = [
            Command.create(
                {
                    "mdfe30_pesoBC": 500,
                    "mdfe30_pesoR": 1,
                    "mdfe30_tpVag": 123,
                    "mdfe30_serie": 123,
                    "mdfe30_nVag": 123,
                    "mdfe30_nSeq": 123,
                    "mdfe30_TU": 1,
                },
            ),
            Command.create(
                {
                    "mdfe30_pesoBC": 500,
                    "mdfe30_pesoR": 1,
                    "mdfe30_tpVag": 321,
                    "mdfe30_serie": 321,
                    "mdfe30_nVag": 321,
                    "mdfe30_nSeq": 321,
                    "mdfe30_TU": 1,
                },
            ),
        ]

    def serialize_xml(self, mdfe_data):
        mdfe = mdfe_data["mdfe"]
        xml_path = os.path.join(
            l10n_br_mdfe.__path__[0],
            "tests",
            "mdfe",
            "v3_00",
            "leiauteMDFe",
            mdfe_data["xml_file"],
        )
        output = os.path.join(
            config["data_dir"],
            "filestore",
            self.cr.dbname,
            mdfe.send_file_id.store_fname,
        )
        _logger.info(f"XML file saved at {output}")
        diff = main.diff_files(output, xml_path)
        return diff


@tagged("post_install", "-at_install")
class TestMDFeRequiredFields(TransactionCase):
    """Negative tests: sending must be blocked when required fields are missing."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        load_mdfe_fixture_files(cls.env)
        cls.mdfe = cls.env.ref("l10n_br_mdfe.demo_mdfe_lc_modal_rodoviario")
        TestMDFeSerialize.prepare_modal_rodoviario_data(cls.mdfe)

    def test_missing_initial_state(self):
        self.mdfe.mdfe_initial_state_id = False
        with self.assertRaises(UserError) as cm:
            self.mdfe.action_document_confirm()
        self.assertIn("MDF-e Initial State", str(cm.exception))

    def test_missing_vehicle_plate(self):
        self.mdfe.mdfe30_placa = False
        with self.assertRaises(UserError) as cm:
            self.mdfe.action_document_confirm()
        self.assertIn("Vehicle Plate", str(cm.exception))

    def test_document_number_assigns_serie(self):
        self.mdfe.document_serie_id = False
        self.mdfe.document_serie = False
        self.mdfe._document_number()
        self.assertTrue(self.mdfe.document_serie_id)

    def test_check_with_cte_and_mdfe_descarga(self):
        demo_descarga = self.env.ref("l10n_br_mdfe.demo_mdfe_lc_descarga_rodoviario")
        self.mdfe.mdfe30_infMunDescarga = [
            Command.set(self.mdfe.mdfe30_infMunDescarga.ids),
            Command.create(
                {
                    "city_id": demo_descarga.city_id.id,
                    "document_type": "cte",
                },
            ),
            Command.create(
                {
                    "city_id": demo_descarga.city_id.id,
                    "document_type": "mdfe",
                },
            ),
        ]
        with self.assertRaises(UserError) as cm:
            self.mdfe.action_document_confirm()
        self.assertIn("CT-e documents for unloading city", str(cm.exception))
        self.assertIn("MDF-e transport documents for unloading city", str(cm.exception))

    def test_owner_equal_issuer(self):
        self.mdfe.mdfe30_prop = self.mdfe.company_id.partner_id
        self.mdfe.mdfe_transp_type = "1"
        with self.assertRaises(UserError) as cm:
            self.mdfe.action_document_confirm()
        self.assertIn("Vehicle Owner must be different", str(cm.exception))

    def test_owner_without_transp_type(self):
        partner = self.env.ref("l10n_br_base.res_partner_intel")
        partner.rntrc_code = "12345678"
        self.mdfe.mdfe30_prop = partner
        self.mdfe.mdfe_transp_type = False
        with self.assertRaises(UserError) as cm:
            self.mdfe.action_document_confirm()
        self.assertIn("Transport Type must be informed", str(cm.exception))

    def test_transp_type_without_owner(self):
        self.mdfe.mdfe_transp_type = "1"
        with self.assertRaises(UserError) as cm:
            self.mdfe.action_document_confirm()
        self.assertIn("Vehicle Owner is required", str(cm.exception))

    def test_owner_without_rntrc(self):
        self.mdfe.mdfe30_prop = self.env.ref("l10n_br_base.res_partner_intel")
        self.mdfe.mdfe_transp_type = "1"
        with self.assertRaises(UserError) as cm:
            self.mdfe.action_document_confirm()
        self.assertIn("Vehicle Owner RNTRC", str(cm.exception))

    def test_owner_invalid_rntrc(self):
        partner = self.env.ref("l10n_br_base.res_partner_intel")
        partner.rntrc_code = "123"
        self.mdfe.mdfe30_prop = partner
        self.mdfe.mdfe_transp_type = "1"
        with self.assertRaises(UserError) as cm:
            self.mdfe.action_document_confirm()
        self.assertIn("Owner RNTRC must contain exactly 8 digits", str(cm.exception))

    def test_missing_certificate(self):
        # The company has a single fiscal certificate (certificate_id) and
        # this one is not a branch of another company: the MDF-e cannot be
        # sent without it.
        self.mdfe.company_id.certificate_id = False
        self.mdfe.company_id.invalidate_recordset()
        with self.assertRaises(UserError) as cm:
            self.mdfe.action_document_confirm()
        self.assertIn("Digital Certificate", str(cm.exception))
