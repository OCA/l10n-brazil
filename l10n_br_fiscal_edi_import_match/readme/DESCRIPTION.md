This module matches the lines of an imported fiscal document (a supplier NF-e,
a CT-e, a utility bill...) with the documents the company already has: open
purchase order lines and pending incoming receipts.

A line is matched, in this order, by:

- the reference the document itself carries (the buyer order reference and the
  position of the item inside it), read in the spellings suppliers actually
  print it, the position being trusted only when the XML product corroborates
  it;
- a strong identity match on the order: the product, the product code / barcode
  or the supplier code declared by the issuer, always requiring a unique line;
- a unique candidate for the (issuer, product) pair: one open order line or one
  pending receipt, with a PO line and its own receipt counting as one;
- nothing at all: an ambiguous match is never guessed, the operator picks.
  Weak hints (quantity alone, a supplier code belonging to another vendor) keep
  the candidate available in the dropdown but are never preselected and never
  written on the document.

The reference is written on a newly imported document only: re-importing a
document already known by its access key never rewrites its origin.

The candidate list is filtered by company (record rule): a user only sees the
candidates of the companies allowed to them.

Matching is delegated to the service model
``l10n_br_fiscal.document.import.match``, so other entry points (DF-e inbox,
batch import, queue worker) get the same answer without a form on the screen.
