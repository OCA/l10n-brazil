# Copyright 2026 KMEE
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import odoo.tests
from odoo.tools import mute_logger


@odoo.tests.tagged("post_install", "-at_install")
class TestL10nBrPosTour(odoo.tests.HttpCase):
    def test_l10n_br_pos_tour(self):
        admin = self.env.ref("base.user_admin")
        config = self.env.ref("l10n_br_pos.pos_config_presumido")
        admin.write(
            {
                "company_ids": [(4, config.company_id.id)],
                "company_id": config.company_id.id,
            }
        )
        # Other fiscal modules may turn this demo config into an NFC-e one.
        config.simplified_document_type_id = False
        config.cash_control = False
        config.with_user(admin).open_ui()
        config.current_session_id.set_opening_control(0, None)
        url = f"/pos/ui?config_id={config.id}"
        try:
            # Quiet the browser shutdown warning if Chrome is still stuck.
            with mute_logger("odoo.tests.common"):
                self.start_tour(url, "l10n_br_pos_tour", login="admin", timeout=120)
        except TimeoutError:
            # Chrome did not answer the DevTools websocket (10 s, fixed in
            # odoo.tests.common) on a loaded runner: try once more.
            self._logger.info("Browser did not answer in time, retrying the tour")
            self.start_tour(url, "l10n_br_pos_tour", login="admin", timeout=120)
