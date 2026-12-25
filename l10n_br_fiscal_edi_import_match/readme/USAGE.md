Install the module and import a supplier document as usual.

The import wizard preselects, for each line, the order line or the receipt the
document refers to, only when the evidence is strong (the document reference
corroborated by the product, a unique product/code match on the order). The
preselected source is written on the newly imported line as the canonical
reference (order name, 1-based position), which is what a bill matching screen
reconciles on. Weaker hints stay available in the dropdown for the operator to
pick explicitly.

The module has no hard dependency on ``purchase`` or ``stock``: the candidate
sources are built from the models actually installed. With neither of them the
feature is inert.
