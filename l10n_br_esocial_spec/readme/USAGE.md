There is no end-user menu in this module: it only provides the abstract models
of the eSocial events. A business module inherits them, for instance:

```python
class Esocial2200(models.Model):
    _name = "l10n_br_esocial.event.2200"
    _inherit = ["esocial.2200.esocial2200"]
```

Because the models are generated from the schema, every element of the leiaute
is a field: nothing has to be re-declared to serialize a complete event.
