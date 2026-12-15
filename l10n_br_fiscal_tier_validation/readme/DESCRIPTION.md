Applies OCA tier validation to the main Brazilian fiscal objects. A fiscal
manager (the "Fiscal Manager" group) is notified and must approve:

- a fiscal document whose import degraded (a master-data record was created on
  the fly, skipped or linked to a placeholder) or whose line needs review,
- a fiscal tax definition before it can be approved.

Products, partners and document lines created or degraded during an import are
marked with a ``fiscal_review`` flag and aggregated into the document review,
so a single document approval clears them.
