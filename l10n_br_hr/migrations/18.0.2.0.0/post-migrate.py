# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html


def migrate(cr, version):
    """The single deficiency of the employees becomes the first of many.

    The column of the removed field is only dropped at the end of the update.
    """
    if not version:
        return
    cr.execute(
        """
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'hr_employee' AND column_name = 'deficiency_id'
        """
    )
    if not cr.fetchone():
        return
    cr.execute(
        """
        INSERT INTO hr_deficiency_hr_employee_rel (hr_employee_id, hr_deficiency_id)
        SELECT id, deficiency_id FROM hr_employee WHERE deficiency_id IS NOT NULL
        ON CONFLICT DO NOTHING
        """
    )
