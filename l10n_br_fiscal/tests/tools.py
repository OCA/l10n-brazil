# Copyright (C) 2024 - TODAY Raphaël Valyi - Akretion
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from lxml import etree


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
            [(document_list.id, "tree"), (form.id, "form")],
        )
