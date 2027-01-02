# Copyright 2026 Akretion - Raphael Valyi <raphael.valyi@akretion.com>
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.en.html).

import dataclasses
import re
from datetime import datetime
from enum import Enum
from importlib import resources

import nfelib
from nfelib.nfse.bindings.v1_0.dps_v1_01 import Dps
from nfelib.nfse.bindings.v1_0.nfse_v1_01 import Nfse

from odoo import Command, api
from odoo.orm.identifiers import NewId
from odoo.tests.common import TransactionCase

from ..models import spec_mixin

tz_datetime = re.compile(r".*[-+]0[0-9]:00$")


def new(self, values=None, origin=None, ref=None):
    """Build an in-memory record of an abstract spec model.

    BaseModel.new() refuses abstract models since Odoo 20.0, while the
    generated spec models are all abstract: this is core new() without the
    abstract check.
    """
    record = self.browse((NewId(origin and origin.id, ref),))
    record._update_cache(values or {}, validate=False)
    return record


@api.model
def build_fake(self, node, create=False):
    attrs = self.build_attrs_fake(node, create_m2o=True)
    return self.new(attrs)


def simple_type_value(fields, key, value):
    if isinstance(value, Enum):
        # the nfse bindings type their enumerations (e.g. TstipoAmbiente)
        # while the Selection fields expect the raw value
        value = value.value
    if fields[key]["type"] == "datetime":
        if "T" in value:
            if tz_datetime.match(value):
                value = value[:19]
            # naive on purpose: Odoo Datetime fields keep naive UTC
            # and the XML values without offset are already UTC
            value = datetime.strptime(value, "%Y-%m-%dT%H:%M:%S")  # noqa: DTZ007
    return value


@api.model
def build_attrs_fake(self, node, create_m2o=False):
    """
    Similar to build_attrs from spec_driven_model but simpler: assuming
    generated abstract mixins are not injected into concrete Odoo models.
    """
    fields = self.fields_get()
    vals = self.default_get(fields.keys())
    for fname, fspec in node.__dataclass_fields__.items():
        value = getattr(node, fname)
        if value is None or value == []:
            continue
        key = f"nfse10_{fspec.metadata.get('name', fname)}"
        # Value-driven dispatch (see spec_driven_model): classify from the
        # runtime binding value, which is stable across xsdata annotation
        # format changes (ForwardRef, PEP 585, PEP 563).
        if isinstance(value, list):
            items = [li for li in value if li]
            is_list = bool(items) and dataclasses.is_dataclass(items[0])
            is_complex = is_list
        else:
            items = None
            is_list = False
            is_complex = dataclasses.is_dataclass(value)
        if not is_complex:
            # SimpleType
            vals[key] = simple_type_value(fields, key, value)

        else:
            binding_value = items[0] if is_list else value
            binding_type = type(binding_value).__qualname__

            # ComplexType
            if fields.get(key) and fields[key].get("related"):
                key = fields[key]["related"][0]
                comodel_name = fields[key]["relation"]
            else:
                clean_type = binding_type.lower()
                comodel_name = f"nfse.10.{clean_type.split('.')[-1]}"
            comodel = self.env.get(comodel_name)
            if comodel is None:  # example skip an unused generated class
                continue

            if not is_list:
                # m2o
                new_value = comodel.build_attrs_fake(
                    value,
                    create_m2o=create_m2o,
                )
                if new_value is None:
                    continue
                if comodel._name == self._name:  # stacked m2o
                    vals.update(new_value)
                else:
                    vals[key] = self.match_or_create_m2o_fake(
                        comodel, new_value, create_m2o
                    )
            else:  # if attr.get_container() == 1:
                # o2m
                lines = []
                for line in items:
                    line_vals = comodel.build_attrs_fake(line, create_m2o=create_m2o)
                    lines.append(Command.create(line_vals))
                vals[key] = lines

    for k, v in fields.items():
        if (
            v.get("related") is not None
            and len(v["related"]) == 1
            and vals.get(k) is not None
        ):
            vals[v["related"][0]] = vals.get(k)

    return vals


@api.model
def match_or_create_m2o_fake(self, comodel, new_value, create_m2o=False):
    return comodel.new(new_value)._ids[0]


spec_mixin.NfseSpecMixin.new = new
spec_mixin.NfseSpecMixin.build_fake = build_fake
spec_mixin.NfseSpecMixin.build_attrs_fake = build_attrs_fake
spec_mixin.NfseSpecMixin.match_or_create_m2o_fake = match_or_create_m2o_fake


class NFSeImportTest(TransactionCase):
    # the generated spec models are abstract: the test builds them as new
    # (in memory) records, which does not require concrete models
    def setUp(self):
        super().setUp()
        self.env = self.env(context=dict(self.env.context, tracking_disable=True))

    def _binding(self, binding_class, sample_name):
        file = (
            resources.files(nfelib)
            .joinpath("nfse")
            .joinpath("samples")
            .joinpath("v1_0")
            .joinpath(sample_name)
        )
        with file.open("rb") as f:
            stream = f.read()
        return binding_class.from_xml(stream.decode())

    def _dps_binding(self):
        return self._binding(Dps, "dps-regime-normal.xml")

    def test_import_dps(self):
        binding = self._dps_binding()
        inf_dps = (
            self.env["nfse.10.tcinfdps"]
            .with_context(tracking_disable=True, edoc_type="in")
            .build_fake(binding.infDPS, create=False)
        )
        self.assertEqual(inf_dps.nfse10_tpAmb, "1")
        self.assertEqual(inf_dps.nfse10_serie, "00007")
        self.assertEqual(inf_dps.nfse10_nDPS, "2")
        self.assertEqual(inf_dps.nfse10_prest.nfse10_CNPJ, "00000000000000")
        self.assertEqual(
            inf_dps.nfse10_toma.nfse10_xNome, "XXXXXXX XXXXXXXXXXX LTDA ME"
        )
        self.assertEqual(inf_dps.nfse10_serv.nfse10_cServ.nfse10_cTribNac, "010101")
        self.assertEqual(inf_dps.nfse10_valores.nfse10_vServPrest.nfse10_vServ, "20.00")

    def test_import_dps_wrapped_in_tcdps(self):
        binding = self._dps_binding()
        dps = (
            self.env["nfse.10.tcdps"]
            .with_context(tracking_disable=True, edoc_type="in")
            .build_fake(binding, create=False)
        )
        self.assertEqual(dps.nfse10_versao, "1.00")
        self.assertEqual(dps.nfse10_infDPS.nfse10_serie, "00007")

    def test_import_nfse_ibscbs(self):
        binding = self._binding(Nfse, "nfse-ibscbs.xml")
        inf_nfse = (
            self.env["nfse.10.tcinfnfse"]
            .with_context(tracking_disable=True, edoc_type="in")
            .build_fake(binding.infNFSe, create=False)
        )
        self.assertEqual(inf_nfse.nfse10_nNFSe, "1")
        self.assertEqual(
            inf_nfse.nfse10_emit.nfse10_xNome, "EMPRESA PRESTADORA DE TESTE LTDA"
        )
        # the 1.01 layout: the RTC (IBS/CBS) group is on the NFS-e itself
        self.assertEqual(inf_nfse.nfse10_IBSCBS.nfse10_cLocalidadeIncid, "4202404")
        self.assertEqual(inf_nfse.nfse10_IBSCBS.nfse10_valores.nfse10_vBC, "1000.00")
        self.assertEqual(inf_nfse.nfse10_DPS.nfse10_infDPS.nfse10_serie, "00007")
