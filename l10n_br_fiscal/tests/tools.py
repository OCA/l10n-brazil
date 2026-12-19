# Copyright (C) 2024 - TODAY Raphaël Valyi - Akretion
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from lxml import etree

from odoo import Command
from odoo.tests import new_test_user

from odoo.addons.l10n_br_base.tests.tools import load_fixture_files


def load_fiscal_fixture_files(env):
    # the following data is a minimal set of fixtures for the demo partners
    # of the base module when it's installed without demo data.
    partner_fixtures = {
        "res_partner_1": {},
        "res_partner_2": {},
        "res_partner_3": {},
        "res_partner_4": {},
        "res_partner_10": {},
        "res_partner_12": {},
        "res_partner_18": {},
    }
    for key, partner_data in partner_fixtures.items():
        if not env.ref(f"base.{key}", raise_if_not_found=False):
            if not partner_data.get("name"):
                partner_data["name"] = f"fixture_{key}"

            rec = env["res.partner"].create(partner_data)
            env["ir.model.data"].create(
                {
                    "name": key,
                    "res_id": rec.id,
                    "noupdate": True,
                    "module": "base",
                    "model": "res.partner",
                }
            )

    # the following data is a minimal set of fixtures for the demo products
    # of the product module when it's installed without demo data.
    product_fixtures = {
        "product_product_1": {},
        "product_product_2": {},
        "product_product_3": {},
        "product_product_4": {},
        "product_product_4b": {},
        "product_product_4c": {},
        "product_product_11b": {},
        "product_product_5": {},
        "product_product_6": {},
        "product_product_7": {},
        "product_product_8": {},
        "product_product_9": {},
        "product_product_10": {},
        "product_product_11": {},
        "product_product_12": {},
        "product_product_13": {},
        "product_product_16": {},
        "product_product_20": {},
        "product_product_22": {},
        "product_product_24": {},
        "product_product_25": {},
        "product_product_27": {},
        "expense_product": {},
        "expense_hotel": {},
        "product_delivery_01": {},
        "product_delivery_02": {},
        "product_delivery_03": {},
        "consu_delivery_01": {},
        "consu_delivery_02": {},
        "consu_delivery_03": {},
        "product_order_01": {},
    }
    for key, product_data in product_fixtures.items():
        if not env.ref(f"product.{key}", raise_if_not_found=False):
            if not product_data.get("name"):
                product_data["name"] = f"fixture_{key}"
            prod = env["product.product"].create(product_data)
            env["ir.model.data"].create(
                {
                    "name": key,
                    "res_id": prod.id,
                    "noupdate": True,
                    "module": "product",
                    "model": "product.product",
                }
            )
            if not env.ref(f"product.{key}_product_template", raise_if_not_found=False):
                env["ir.model.data"].create(
                    {
                        "name": f"{key}_product_template",
                        "res_id": prod.product_tmpl_id.id,
                        "noupdate": True,
                        "module": "product",
                        "model": "product.template",
                    }
                )
    if not env.ref("base.user_demo", raise_if_not_found=False):
        user_demo = env["res.users"].create(
            {
                "name": "Demo User",
                "login": "demo",
                "password": "demo",
                "email": "demo@yourcompany.com",
            }
        )
        env["ir.model.data"].create(
            {
                "name": "user_demo",
                "res_id": user_demo.id,
                "noupdate": True,
                "module": "base",
                "model": "res.users",
            }
        )

    load_fixture_files(
        env,
        "l10n_br_base",
        file_names=[
            "l10n_br_base_demo.xml",
            "res_company_demo.xml",
        ],
    )
    load_fixture_files(
        env,
        "l10n_br_fiscal",
        file_names=[
            "company_demo.xml",
            "partner_demo.xml",
            #            "l10n_br_fiscal.ncm-demo.csv",
            #            "l10n_br_fiscal.cest-demo.csv",
            "fiscal_operation_demo.xml",
            "icms_tax_definition_demo.xml",
            "product_demo.xml",
            "fiscal_document_demo.xml",
        ],
    )


def assert_line_edit_mode_follows_group(case, model, lines_field, groups, company):
    """Render the cached form view of model for a user without and with the
    fiscal detail group (the last of groups), in both orders: the lines list
    must be editable inline only without the group."""
    users = [
        new_test_user(
            case.env,
            login=f"{model}.{lines_field}.{detail}",
            groups=",".join(groups if detail else groups[:-1]),
            company_id=company.id,
            company_ids=[Command.set(company.ids)],
        )
        for detail in (False, True)
    ]
    for order in (users, users[::-1]):
        case.env.registry.clear_cache("templates")
        for user in order:
            arch = (
                case.env[model]
                .with_user(user)
                .with_company(company)
                .get_view(view_type="form")["arch"]
            )
            mode = (
                etree.fromstring(arch)
                .xpath(f"//field[@name='{lines_field}']/list")[0]
                .get("editable")
            )
            if user == users[1]:
                case.assertEqual(mode, "")
            else:
                case.assertTrue(mode)


def assert_document_type_form(case, form_xmlid, document_types, xpath, actions):
    """Check the form of an electronic document type, a primary view: the
    documents of its types and its actions open with it, and it shows the
    elements matching xpath that the generic form, left untouched, does not."""
    form = case.env.ref(form_xmlid)
    document_model = case.env["l10n_br_fiscal.document"]
    case.assertEqual(form.mode, "primary")
    for document_type in document_types:
        document = document_model.new(
            {"document_type_id": case.env.ref(document_type).id}
        )
        case.assertEqual(document.get_formview_id(), form.id)

    generic_arch = etree.fromstring(document_model.get_view(view_type="form")["arch"])
    form_arch = etree.fromstring(document_model.get_view(form.id, "form")["arch"])
    case.assertFalse(generic_arch.xpath(xpath))
    case.assertTrue(form_arch.xpath(xpath))

    document_list = case.env.ref("l10n_br_fiscal.document_tree")
    for action in actions:
        case.assertEqual(
            case.env.ref(action).views,
            [(document_list.id, "list"), (form.id, "form")],
        )
