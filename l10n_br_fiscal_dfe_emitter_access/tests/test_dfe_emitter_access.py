# Copyright 2026 Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import base64

from odoo import Command
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import new_test_user, tagged
from odoo.tests.common import TransactionCase

SUPPLIER_CNPJ = "59594315000157"
OTHER_CNPJ = "33014556000196"
ISSUER_CPF = "39053344705"


def _nfe_access_key(cnpj, number, random_code="00000001"):
    """44-digit NF-e key whose check digit matches the first 43 digits."""
    body = f"352001{cnpj}55001{int(number):09d}2{random_code}"
    weights = [2, 3, 4, 5, 6, 7, 8, 9]
    total = 0
    for index, digit in enumerate(reversed(body)):
        total += int(digit) * weights[index % 8]
    rest = total % 11
    check = 0 if rest < 2 else 11 - rest
    return body + str(check)


@tagged("post_install", "-at_install")
class TestDfeEmitterAccess(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = (
            cls.env.ref(
                "l10n_br_base.empresa_lucro_presumido",
                raise_if_not_found=False,
            )
            or cls.env.company
        )
        cls.fiscal_user = new_test_user(
            cls.env,
            login="dfe_emitter_fiscal_user",
            groups="base.group_user,l10n_br_fiscal.group_user",
            company_id=cls.company.id,
        )
        cls.other_user = new_test_user(
            cls.env,
            login="dfe_emitter_other_user",
            groups="base.group_user,l10n_br_fiscal.group_user",
            company_id=cls.company.id,
        )
        cls.fiscal_manager = new_test_user(
            cls.env,
            login="dfe_emitter_fiscal_manager",
            groups="base.group_user,l10n_br_fiscal.group_manager",
            company_id=cls.company.id,
        )

    def _user_env(self, user):
        return self.env(
            user=user,
            context=dict(
                self.env.context,
                allowed_company_ids=self.company.ids,
            ),
        )

    def _inbox(self, vat_digits, number, vat=None, fiscal_type="nfe"):
        key_cnpj = vat_digits.zfill(14)
        key = _nfe_access_key(key_cnpj, number)
        document = self.env["l10n_br_fiscal_dfe.document"].create(
            {
                "access_key": key,
                "company_id": self.company.id,
                "fiscal_type": fiscal_type,
                "document_state": "1",
                "document_number": number,
                "vat": vat or vat_digits,
            }
        )
        attachment = self.env["ir.attachment"].create(
            {
                "name": f"{number}.xml",
                "datas": base64.b64encode(b"<nfe/>"),
                "mimetype": "application/xml",
            }
        )
        payload = self.env["l10n_br_fiscal_dfe.dfe"].create(
            {
                "dfe_document_id": document.id,
                "access_key": key,
                "company_id": self.company.id,
                "fiscal_type": fiscal_type,
                "document_type_dfe": "complete",
                "attachment_id": attachment.id,
                "nsu": number,
            }
        )
        return document, payload

    def _allow(self, user, vat, name=None):
        return self.env["l10n_br_fiscal_dfe.emitter.access.group"].create(
            {
                "name": name or f"Access {user.login} {vat}",
                "user_ids": [Command.link(user.id)],
                "line_ids": [Command.create({"vat": vat})],
            }
        )

    def _allow_res_group(self, group, vat, name=None):
        return self.env["l10n_br_fiscal_dfe.emitter.access.group"].create(
            {
                "name": name or f"Access {group.name} {vat}",
                "group_ids": [Command.link(group.id)],
                "line_ids": [Command.create({"vat": vat})],
            }
        )

    def test_user_outside_groups_keeps_current_visibility(self):
        allowed, _payload = self._inbox(SUPPLIER_CNPJ, "88101")
        other, _other_payload = self._inbox(OTHER_CNPJ, "88102")
        documents = self._user_env(self.fiscal_user)[
            "l10n_br_fiscal_dfe.document"
        ].search([("id", "in", (allowed | other).ids)])
        self.assertEqual(documents, allowed | other)

    def test_restricted_emitter_stays_visible_to_group_member(self):
        allowed, payload = self._inbox(SUPPLIER_CNPJ, "88103", vat="59.594.315/0001-57")
        other, other_payload = self._inbox(OTHER_CNPJ, "88104")
        self._allow(self.fiscal_user, SUPPLIER_CNPJ)
        env = self._user_env(self.fiscal_user)
        visible = env["l10n_br_fiscal_dfe.document"].search(
            [("id", "in", (allowed | other).ids)]
        )
        self.assertEqual(visible, allowed | other)
        self.assertEqual(
            env["l10n_br_fiscal_dfe.dfe"].search(
                [("id", "in", (payload | other_payload).ids)]
            ),
            payload | other_payload,
        )
        outsider = self._user_env(self.other_user)
        self.assertEqual(
            outsider["l10n_br_fiscal_dfe.document"].search(
                [("id", "in", (allowed | other).ids)]
            ),
            other,
        )
        with self.assertRaises(AccessError):
            hidden_as_user = outsider["l10n_br_fiscal_dfe.document"].browse(allowed.id)
            self.assertTrue(hidden_as_user.access_key)

    def test_two_users_in_the_same_group_see_the_same_emitter(self):
        document, _payload = self._inbox(SUPPLIER_CNPJ, "88115")
        hidden, _hidden_payload = self._inbox(OTHER_CNPJ, "88116")
        group = self._allow(self.fiscal_user, SUPPLIER_CNPJ)
        group.user_ids = [Command.link(self.other_user.id)]
        for user in (self.fiscal_user, self.other_user):
            visible = self._user_env(user)["l10n_br_fiscal_dfe.document"].search(
                [("id", "in", (document | hidden).ids)]
            )
            self.assertEqual(visible, document | hidden)

    def test_user_in_two_groups_sees_the_union(self):
        first, _payload = self._inbox(SUPPLIER_CNPJ, "88117")
        second, _second_payload = self._inbox(OTHER_CNPJ, "88118")
        unrestricted, _unrestricted_payload = self._inbox(ISSUER_CPF, "88119")
        self._allow(self.fiscal_user, SUPPLIER_CNPJ, name="Group A")
        self._allow(self.fiscal_user, OTHER_CNPJ, name="Group B")
        visible = self._user_env(self.fiscal_user)[
            "l10n_br_fiscal_dfe.document"
        ].search([("id", "in", (first | second | unrestricted).ids)])
        self.assertEqual(visible, first | second | unrestricted)
        outsider = self._user_env(self.other_user)[
            "l10n_br_fiscal_dfe.document"
        ].search([("id", "in", (first | second | unrestricted).ids)])
        self.assertEqual(outsider, unrestricted)

    def test_masked_vat_matches_digit_allow_list(self):
        document, _payload = self._inbox(
            SUPPLIER_CNPJ, "88105", vat="59.594.315/0001-57"
        )
        self.assertEqual(document.emitter_vat_digits, SUPPLIER_CNPJ)
        self._allow(self.fiscal_user, "59.594.315/0001-57")
        visible = self._user_env(self.fiscal_user)[
            "l10n_br_fiscal_dfe.document"
        ].search([("id", "=", document.id)])
        self.assertEqual(visible, document)

    def test_cpf_emitter_can_be_allowed(self):
        document, _payload = self._inbox(ISSUER_CPF, "88106", vat="390.533.447-05")
        other, _other_payload = self._inbox(SUPPLIER_CNPJ, "88107")
        self.assertEqual(document.emitter_vat_digits, ISSUER_CPF)
        self._allow(self.fiscal_user, ISSUER_CPF)
        visible = self._user_env(self.fiscal_user)[
            "l10n_br_fiscal_dfe.document"
        ].search([("id", "in", (document | other).ids)])
        self.assertEqual(visible, document | other)
        outsider = self._user_env(self.other_user)[
            "l10n_br_fiscal_dfe.document"
        ].search([("id", "in", (document | other).ids)])
        self.assertEqual(outsider, other)

    def test_leaving_the_group_hides_only_the_restricted_emitter(self):
        allowed, _payload = self._inbox(SUPPLIER_CNPJ, "88108")
        other, _other_payload = self._inbox(OTHER_CNPJ, "88109")
        group = self._allow(self.fiscal_user, SUPPLIER_CNPJ)
        group.user_ids = [Command.unlink(self.fiscal_user.id)]
        visible = self._user_env(self.fiscal_user)[
            "l10n_br_fiscal_dfe.document"
        ].search([("id", "in", (allowed | other).ids)])
        self.assertEqual(visible, other)

    def test_res_group_members_can_see_restricted_emitter(self):
        allowed, _payload = self._inbox(SUPPLIER_CNPJ, "88120")
        other, _other_payload = self._inbox(OTHER_CNPJ, "88121")
        access_group = self.env["res.groups"].create(
            {"name": "DF-e emitter purchase desk"}
        )
        self.fiscal_user.groups_id = [Command.link(access_group.id)]
        self._allow_res_group(access_group, SUPPLIER_CNPJ)
        visible = self._user_env(self.fiscal_user)[
            "l10n_br_fiscal_dfe.document"
        ].search([("id", "in", (allowed | other).ids)])
        self.assertEqual(visible, allowed | other)
        outsider = self._user_env(self.other_user)[
            "l10n_br_fiscal_dfe.document"
        ].search([("id", "in", (allowed | other).ids)])
        self.assertEqual(outsider, other)

    def test_implied_res_group_grants_restricted_emitter(self):
        allowed, _payload = self._inbox(SUPPLIER_CNPJ, "88122")
        other, _other_payload = self._inbox(OTHER_CNPJ, "88123")
        implied = self.env["res.groups"].create({"name": "DF-e implied user"})
        manager = self.env["res.groups"].create(
            {
                "name": "DF-e implied manager",
                "implied_ids": [Command.link(implied.id)],
            }
        )
        self.fiscal_manager.groups_id = [Command.link(manager.id)]
        self._allow_res_group(implied, SUPPLIER_CNPJ)
        visible = self._user_env(self.fiscal_manager)[
            "l10n_br_fiscal_dfe.document"
        ].search([("id", "in", (allowed | other).ids)])
        self.assertEqual(visible, allowed | other)
        outsider = self._user_env(self.fiscal_user)[
            "l10n_br_fiscal_dfe.document"
        ].search([("id", "in", (allowed | other).ids)])
        self.assertEqual(outsider, other)

    def test_leaving_res_group_hides_only_the_restricted_emitter(self):
        allowed, _payload = self._inbox(SUPPLIER_CNPJ, "88124")
        other, _other_payload = self._inbox(OTHER_CNPJ, "88125")
        access_group = self.env["res.groups"].create(
            {"name": "DF-e emitter temporary desk"}
        )
        self.fiscal_user.groups_id = [Command.link(access_group.id)]
        self._allow_res_group(access_group, SUPPLIER_CNPJ)
        self.fiscal_user.groups_id = [Command.unlink(access_group.id)]
        visible = self._user_env(self.fiscal_user)[
            "l10n_br_fiscal_dfe.document"
        ].search([("id", "in", (allowed | other).ids)])
        self.assertEqual(visible, other)

    def test_fiscal_manager_can_grant_emitter_access(self):
        menu = self.env.ref("l10n_br_fiscal_dfe_emitter_access.menu_dfe_emitter_access")
        self.assertEqual(
            menu.parent_id,
            self.env.ref("l10n_br_fiscal.configuration_menu"),
        )
        self.assertIn(
            self.env.ref("l10n_br_fiscal.group_manager"),
            menu.groups_id,
        )
        manager_env = self._user_env(self.fiscal_manager)
        group = manager_env["l10n_br_fiscal_dfe.emitter.access.group"].create(
            {
                "name": "Purchasing issuers",
                "user_ids": [Command.link(self.fiscal_user.id)],
                "group_ids": [
                    Command.link(self.env.ref("l10n_br_fiscal.group_user").id)
                ],
                "line_ids": [Command.create({"vat": SUPPLIER_CNPJ})],
            }
        )
        self.assertEqual(group.user_ids, self.fiscal_user)
        with self.assertRaises(AccessError):
            self._user_env(self.fiscal_user)[
                "l10n_br_fiscal_dfe.emitter.access.group"
            ].create(
                {
                    "name": "Forbidden group",
                    "user_ids": [Command.link(self.other_user.id)],
                    "line_ids": [Command.create({"vat": OTHER_CNPJ})],
                }
            )

    def test_invalid_and_duplicate_vat_are_rejected(self):
        with self.assertRaises(ValidationError):
            self._allow(self.fiscal_user, "123")
        group = self._allow(self.fiscal_user, SUPPLIER_CNPJ)
        with self.assertRaises(ValidationError):
            self.env["l10n_br_fiscal_dfe.emitter.access"].create(
                {
                    "group_id": group.id,
                    "vat": "59.594.315/0001-57",
                }
            )
        other_group = self.env["l10n_br_fiscal_dfe.emitter.access.group"].create(
            {
                "name": "Same issuer, other group",
                "line_ids": [Command.create({"vat": SUPPLIER_CNPJ})],
            }
        )
        self.assertEqual(other_group.line_ids.vat_digits, SUPPLIER_CNPJ)

    def test_banner_counts_only_visible_documents(self):
        company = self.company.with_user(self.fiscal_user).with_context(
            allowed_company_ids=self.company.ids
        )
        before = company.dfe_get_banner_data("nfe")["today_count"]
        self._inbox(SUPPLIER_CNPJ, "88110")
        self._inbox(OTHER_CNPJ, "88111")
        unrestricted = company.dfe_get_banner_data("nfe")["today_count"]
        self.assertEqual(unrestricted, before + 2)
        self._allow(self.other_user, SUPPLIER_CNPJ)
        restricted = company.dfe_get_banner_data("nfe")["today_count"]
        self.assertEqual(restricted, before + 1)

    def test_notification_skips_hidden_documents(self):
        self.fiscal_user.dfe_notification = True
        self.other_user.dfe_notification = True
        self.fiscal_user.lang = "en_US"
        self.other_user.lang = "en_US"
        allowed, _payload = self._inbox(SUPPLIER_CNPJ, "88112")
        hidden, _hidden_payload = self._inbox(OTHER_CNPJ, "88113")
        self._allow(self.other_user, SUPPLIER_CNPJ)
        before_restricted = self.env["mail.message"].search_count(
            [
                ("partner_ids", "in", self.fiscal_user.partner_id.id),
                ("message_type", "=", "user_notification"),
            ]
        )
        before_open = self.env["mail.message"].search_count(
            [
                ("partner_ids", "in", self.other_user.partner_id.id),
                ("message_type", "=", "user_notification"),
            ]
        )
        self.company._dfe_notify_users(allowed | hidden, "nfe")
        restricted_messages = self.env["mail.message"].search(
            [
                ("partner_ids", "in", self.fiscal_user.partner_id.id),
                ("message_type", "=", "user_notification"),
            ],
            order="id desc",
        )
        open_messages = self.env["mail.message"].search(
            [
                ("partner_ids", "in", self.other_user.partner_id.id),
                ("message_type", "=", "user_notification"),
            ],
            order="id desc",
        )
        self.assertEqual(len(restricted_messages), before_restricted + 1)
        self.assertEqual(len(open_messages), before_open + 1)
        self.assertIn("1 new third-party DF-e", restricted_messages[0].body)
        self.assertIn("2 new third-party DF-e", open_messages[0].body)

    def test_notification_reaches_user_without_dfe_read_access(self):
        user = new_test_user(
            self.env,
            login="dfe_emitter_internal_notify",
            groups="base.group_user",
            company_id=self.company.id,
        )
        user.dfe_notification = True
        document, _payload = self._inbox(SUPPLIER_CNPJ, "88126")
        with self.assertRaises(AccessError):
            hidden_as_user = self._user_env(user)["l10n_br_fiscal_dfe.document"].browse(
                document.id
            )
            self.assertTrue(hidden_as_user.access_key)
        before = self.env["mail.message"].search_count(
            [
                ("partner_ids", "in", user.partner_id.id),
                ("message_type", "=", "user_notification"),
            ]
        )
        self.company._dfe_notify_users(document, "nfe")
        messages = self.env["mail.message"].search(
            [
                ("partner_ids", "in", user.partner_id.id),
                ("message_type", "=", "user_notification"),
            ]
        )
        self.assertEqual(len(messages), before + 1)

    def test_notification_skips_restricted_emitter_without_dfe_read_access(self):
        user = new_test_user(
            self.env,
            login="dfe_emitter_internal_hidden",
            groups="base.group_user",
            company_id=self.company.id,
        )
        user.dfe_notification = True
        hidden, _payload = self._inbox(SUPPLIER_CNPJ, "88127")
        self._allow(self.other_user, SUPPLIER_CNPJ)
        before = self.env["mail.message"].search_count(
            [
                ("partner_ids", "in", user.partner_id.id),
                ("message_type", "=", "user_notification"),
            ]
        )
        self.company._dfe_notify_users(hidden, "nfe")
        after = self.env["mail.message"].search_count(
            [
                ("partner_ids", "in", user.partner_id.id),
                ("message_type", "=", "user_notification"),
            ]
        )
        self.assertEqual(after, before)

    def test_purchase_order_does_not_suggest_hidden_emitter(self):
        module = self.env["ir.module.module"].search(
            [
                ("name", "=", "l10n_br_purchase_dfe"),
                ("state", "=", "installed"),
            ],
            limit=1,
        )
        if not module:
            self.skipTest("l10n_br_purchase_dfe is not installed")
        purchase_user = new_test_user(
            self.env,
            login="dfe_emitter_purchase_user",
            groups="purchase.group_purchase_user",
            company_id=self.company.id,
        )
        partner = self.env["res.partner"].search(
            [("cnpj_cpf_stripped", "=", SUPPLIER_CNPJ)],
            limit=1,
        )
        if not partner:
            partner = self.env["res.partner"].create(
                {
                    "name": "Emitter access supplier",
                    "vat": "59.594.315/0001-57",
                    "country_id": self.env.ref("base.br").id,
                    "is_company": True,
                }
            )
        document, _payload = self._inbox(
            SUPPLIER_CNPJ, "88114", vat="59.594.315/0001-57"
        )
        if document.partner_id != partner:
            document.partner_id = partner
        product = self.env["product.product"].create(
            {
                "name": "Emitter access item",
                "purchase_ok": True,
                "type": "consu",
            }
        )
        order = (
            self.env["purchase.order"]
            .with_company(self.company)
            .create(
                {
                    "partner_id": partner.id,
                    "company_id": self.company.id,
                    "order_line": [
                        Command.create(
                            {
                                "product_id": product.id,
                                "name": product.display_name,
                                "product_qty": 1.0,
                                "price_unit": 10.0,
                                "product_uom": product.uom_po_id.id,
                            }
                        )
                    ],
                }
            )
        )
        purchase_env = self._user_env(purchase_user)
        purchase_order = purchase_env["purchase.order"].browse(order.id)
        visible = purchase_env["l10n_br_fiscal_dfe.document"].search(
            [("id", "=", document.id)]
        )
        self.assertEqual(visible, document)
        self.assertIn(document, purchase_order.dfe_candidate_ids)
        group = self._allow(self.other_user, SUPPLIER_CNPJ)
        self.env.invalidate_all()
        purchase_order = purchase_env["purchase.order"].browse(order.id)
        self.assertNotIn(document, purchase_order.dfe_candidate_ids)
        group.user_ids = [Command.link(purchase_user.id)]
        self.env.invalidate_all()
        purchase_order = purchase_env["purchase.order"].browse(order.id)
        self.assertIn(document, purchase_order.dfe_candidate_ids)
