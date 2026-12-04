This module matches the lines of an imported fiscal document (a supplier NF-e,
a CT-e, a utility bill...) with the documents the company already has: open
purchase order lines and pending incoming receipts.

A line is matched, in this order, by:

- the reference the document itself carries (the buyer order reference and the
  position of the item inside it), read in the spellings suppliers actually
  print it;
- a unique candidate for the (issuer, product) pair: one open order line or one
  pending receipt, with a PO line and its own receipt counting as one;
- nothing at all: an ambiguous match is never guessed, the operator picks.

Matching is delegated to the service model
``l10n_br_fiscal.document.import.match``, so other entry points (DF-e inbox,
batch import, queue worker) get the same answer without a form on the screen.
