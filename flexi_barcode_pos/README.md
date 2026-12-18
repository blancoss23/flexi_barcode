# Flexi Barcode POS

Odoo 20 Community. Depends on `flexi_barcode_core` and `point_of_sale`.

`pos.config.flexi_barcode_scan_behavior` controls a repeated product scan:

- `increment` keeps the native POS merge, which adds the scanned quantity.
- `replace` sets the existing line quantity to the scanned quantity.
- `notify` selects the existing line and leaves its quantity unchanged.

The patch is `static/src/app/flexi_barcode_scan_behavior.js`, loaded in `point_of_sale._assets_pos`. Product lookup also falls back to the internal reference after the native barcode and packaging lookup. The price stays on `product.getPrice` for the order pricelist. The payment screen is not overridden.
