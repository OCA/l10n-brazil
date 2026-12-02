Install the module and import a supplier document as usual.

The import wizard preselects, for each line, the order line or the receipt the
document refers to. The preselected source is written on the imported line as
the canonical reference (order name, 1-based position), which is what a bill
matching screen reconciles on.

The module has no hard dependency on ``purchase`` or ``stock``: the candidate
sources are built from the models actually installed. With neither of them the
feature is inert.
