# Flexi Barcode Labels

Odoo 20 Community. Depends on `flexi_barcode_core`.

PDF labels are drawn with `reportlab` (Code 128). `python-barcode` is not installed in the Odoo environment, so it is not used. ZPL is plain text: `^BC` encodes `product.barcode`.

The optional price is `product.pricelist._get_product_price`. The print wizard has no price field. Dimensions, margin, copies, batch quantity, and printer DPI are company settings and are copied onto each new template.

A physical scanner or printer was not used. Tests check the encoded barcode and the PDF page size only.
