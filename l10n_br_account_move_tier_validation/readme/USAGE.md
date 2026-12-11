Install `account_move_tier_validation` (OCA/account-invoicing) together with
this module and `l10n_br_account_move_tier_validation`'s dependency on
`l10n_br_fiscal_tier_validation` is not required: the review is only requested
when the source fiscal document is flagged for review.

Generate a vendor bill from an imported fiscal document; if the document needs
a fiscal review, the bill is flagged and its posting is blocked until a
`l10n_br_fiscal` manager approves the review.
