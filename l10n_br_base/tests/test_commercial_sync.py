# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo.tests import TransactionCase


class CommercialSyncTest(TransactionCase):
    """``_commercial_sync_to_children`` must accept several partners at once.

    partner_rank_commercial_entity (OCA/partner-contact) calls it on a contact
    and its company together after raising the customer or supplier rank
    (sale_customer_rank, purchase_supplier_rank). The Brazilian override read
    ``self.is_br_partner`` and failed with "Expected singleton".
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env["res.partner"].create(
            {
                "name": "Empresa Teste Sync",
                "is_company": True,
                "country_id": cls.env.ref("base.br").id,
                "vat": "06.990.590/0001-23",
            }
        )
        cls.contact = cls.env["res.partner"].create(
            {
                "name": "Contato Teste Sync",
                "parent_id": cls.company.id,
                "country_id": cls.env.ref("base.br").id,
            }
        )
        cls.industry = cls.env["res.partner.industry"].create(
            {"name": "Industry Teste Sync"}
        )

    def _set_industry_behind_orm(self, partner, industry):
        # _increase_rank writes the rank with SQL, bypassing the ORM; do the
        # same with a commercial field available in base
        partner.flush_recordset()
        self.env.cr.execute(
            "UPDATE res_partner SET industry_id = %s WHERE id = %s",
            (industry.id, partner.id),
        )
        partner.invalidate_recordset(["industry_id"])

    def test_sync_contact_and_company_together(self):
        self._set_industry_behind_orm(self.company, self.industry)
        partners = self.contact | self.company
        partners._commercial_sync_to_children(["industry_id"])
        self.assertEqual(self.contact.industry_id, self.industry)

    def test_sync_keeps_children_vat(self):
        self.assertFalse(self.contact.vat)
        (self.contact | self.company)._commercial_sync_to_children()
        self.assertFalse(self.contact.vat)
