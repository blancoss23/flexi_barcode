# Flexi Barcode Inventory

Odoo 20 Community. Depends on `flexi_barcode_core` and `product_expiry`.

Receipts, internal transfers, and deliveries create a `stock.picking` and validate it with `button_validate`. Physical counts set `inventory_quantity` on `stock.quant` and call `action_apply_inventory`, which posts an inventory stock move. The addon does not write `stock.quant.quantity`.

A counted total that differs from the expected quantity stays in review until a Flexi Barcode manager approves it. The operator and, when needed, the approver are stored on the session. The picking origin and the inventory move name point back at the session.
