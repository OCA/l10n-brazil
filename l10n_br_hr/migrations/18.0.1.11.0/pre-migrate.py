# Copyright 2026 OCA
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from openupgradelib import openupgrade


def migrate_marital(env):
    openupgrade.logged_query(
        env.cr,
        """
        UPDATE hr_employee
           SET marital = 'cohabitant'
         WHERE marital = 'common_law_marriage'
        """,
    )


def clean_reservist_category(env):
    """Forget the former default category of who has no reservist number."""
    openupgrade.logged_query(
        env.cr,
        """
        UPDATE hr_employee
           SET cresv_categ = NULL
         WHERE cresv_categ = '3'
           AND (creservist IS NULL OR btrim(creservist) = '')
        """,
    )


def fill_country_of_birth(env):
    """The default country of birth only applies to new employees, and the form
    hides the birth city when the country of birth is not Brazil."""
    openupgrade.logged_query(
        env.cr,
        """
        UPDATE hr_employee e
           SET country_of_birth = c.country_id
          FROM res_city c
         WHERE c.id = e.birth_city_id
           AND e.country_of_birth IS NULL
        """,
    )


def migrate_identity_type(env):
    """hr.identity.type.employee_ids is now the inverse of identity_type_id:
    keep one type by employee before dropping the many2many table."""
    if not openupgrade.table_exists(env.cr, "hr_employee_hr_identity_type_rel"):
        return
    openupgrade.logged_query(
        env.cr,
        """
        UPDATE hr_employee e
           SET identity_type_id = r.hr_identity_type_id
          FROM (
                SELECT DISTINCT ON (hr_employee_id)
                       hr_employee_id, hr_identity_type_id
                  FROM hr_employee_hr_identity_type_rel
                 ORDER BY hr_employee_id, hr_identity_type_id
               ) r
         WHERE r.hr_employee_id = e.id
           AND e.identity_type_id IS NULL
        """,
    )
    openupgrade.logged_query(env.cr, "DROP TABLE hr_employee_hr_identity_type_rel")


@openupgrade.migrate()
def migrate(env, version):
    migrate_marital(env)
    clean_reservist_category(env)
    fill_country_of_birth(env)
    migrate_identity_type(env)
