- One volume per package (today the delivery ships in a single box, the one set on
  the delivery method).
- Quote each product with its own dimensions, and take the box from the package
  types of the delivery instead of the delivery method.
- The shop asks the price of each delivery method in its own request, so each
  published service is one call to Melhor Envio.
- Keep the label PDF as an attachment (today the delivery keeps the public print link).
- Receipt notice and own hand as options of the delivery method.
- When the label is bought on validation (*Get Rate and Create Shipment*), an error
  raised by another module after the purchase rolls the delivery back: the paid order
  stays at Melhor Envio and has to be linked by hand.
