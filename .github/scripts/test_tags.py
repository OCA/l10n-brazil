"""Print the --test-tags value of one slice of the test suite.

Usage: test_tags.py SLICE SLICES

Every CI job installs all the addons of the repository and runs the tests of
one slice, so the tests still run with every addon installed. The addons are
spread over the slices by the time their tests take; an addon missing from
WEIGHTS still lands in a slice, with the default weight.
"""

import subprocess
import sys

# seconds of tests per addon, from a CI run; only the heavy ones are listed
WEIGHTS = {
    "l10n_br_nfe": 219,
    "l10n_br_account": 188,
    "l10n_br_fiscal": 104,
    "l10n_br_stock_account": 85,
    "l10n_br_delivery_nfe": 83,
    "l10n_br_account_nfe": 78,
    "l10n_br_nfse_dfe": 76,
    "l10n_br_purchase_stock": 76,
    "l10n_br_sale": 71,
    "l10n_br_account_payment_order": 69,
    "l10n_br_account_payment_brcobranca": 52,
    "l10n_br_nfse_focus": 46,
    "l10n_br_dere": 40,
    "l10n_br_sale_stock": 39,
    "l10n_br_cnab_structure": 37,
    "spec_driven_model": 37,
    "l10n_br_nfe_dfe": 33,
    "l10n_br_coa_generic": 32,
    "l10n_br_account_due_list": 31,
    "l10n_br_purchase": 25,
}
DEFAULT_WEIGHT = 5


def split(addons, slices):
    """Spread the addons over the slices, heaviest first, always to the lightest."""
    result = [[] for _ in range(slices)]
    loads = [0] * slices
    for addon in sorted(addons, key=lambda a: (-WEIGHTS.get(a, DEFAULT_WEIGHT), a)):
        lightest = loads.index(min(loads))
        result[lightest].append(addon)
        loads[lightest] += WEIGHTS.get(addon, DEFAULT_WEIGHT)
    return result


def main():
    index, slices = int(sys.argv[1]), int(sys.argv[2])
    addons = subprocess.check_output(["oca_list_addons_to_test"], text=True)
    addons = [addon for addon in addons.strip().split(",") if addon]
    print(",".join(f"/{addon}" for addon in sorted(split(addons, slices)[index - 1])))


if __name__ == "__main__":
    main()
