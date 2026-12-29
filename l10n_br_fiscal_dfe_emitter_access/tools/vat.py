# Copyright 2026 Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import re


def vat_digits(value):
    """Return only the digits of a CNPJ, CPF or access key fragment."""
    return re.sub(r"\D", "", value or "")
