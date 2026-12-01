# Copyright 2026 Akretion - Raphaël Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""Document numbers for the tests.

The demo data ships partners owning the usual test CPF/CNPJ (52998224725,
12345678000195...), and l10n_br_base refuses a duplicate: a hard coded document
makes the suite fail on any database that loaded the demo data, which is exactly
what the CI does. These helpers build valid numbers nobody owns, and compare
digits only because a stored vat may be formatted or carry a "BR" prefix.
"""


def _cpf_digit(digits):
    total = sum(
        int(d) * weight
        for d, weight in zip(digits, range(len(digits) + 1, 1, -1), strict=False)
    )
    rest = (total * 10) % 11
    return 0 if rest == 10 else rest


def valid_cpf(seed):
    base = f"{seed:09d}"
    first = f"{base}{_cpf_digit(base)}"
    return f"{first}{_cpf_digit(first)}"


def _cnpj_digit(digits):
    weights = [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2][-len(digits) :]
    total = sum(int(d) * weight for d, weight in zip(digits, weights, strict=False))
    rest = total % 11
    return 0 if rest < 2 else 11 - rest


def valid_cnpj(seed):
    base = f"{seed:012d}"
    first = f"{base}{_cnpj_digit(base)}"
    return f"{first}{_cnpj_digit(first)}"


def _used_documents(env):
    env.cr.execute("SELECT vat FROM res_partner WHERE vat IS NOT NULL")
    return {
        "".join(character for character in (row[0] or "") if character.isdigit())
        for row in env.cr.fetchall()
    }


def unused_cpf(env, seed=10_000_000):
    used = _used_documents(env)
    while True:
        cpf = valid_cpf(seed)
        seed += 1
        if cpf not in used:
            return cpf


def unused_cnpj(env, seed=90_000_000_000):
    used = _used_documents(env)
    while True:
        cnpj = valid_cnpj(seed)
        seed += 1
        if cnpj not in used:
            return cnpj
