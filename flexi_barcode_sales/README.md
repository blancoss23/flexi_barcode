# Flexi Barcode Sales

Odoo 20 Community. Depends on `flexi_barcode_core` and `sale`.

`sale.order.flexi_barcode_scan` resolves the barcode and creates or updates a quotation line. `price_unit` is computed by the sales pricelist. The method does not take a price. On-hand (`qty_available`) and forecast (`virtual_available`) are read-only columns on the line. Confirming the order, taxes, and invoices stay on the standard sales flow.
