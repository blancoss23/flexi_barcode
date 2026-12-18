/** @odoo-module **/

import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";
import { PosStore } from "@point_of_sale/app/store/pos_store";
import { ProductScreen } from "@point_of_sale/app/screens/product_screen/product_screen";

/**
 * Odoo 18 merges a repeated scan inside addLineToOrder.
 * increment keeps that merge. replace sets the line to the scanned quantity.
 * notify restores the previous quantity and selects the existing line.
 */
patch(PosStore.prototype, {
    async addLineToOrder(vals, order, opts = {}, configure = true) {
        const behavior = this.config.flexi_barcode_scan_behavior || "increment";
        const product = vals.product_id;
        const existing = behavior === "increment" || !product
            ? null
            : order.lines.find((line) => line.product_id?.id === product.id && !line.combo_parent_id);
        const previousQty = existing ? existing.get_quantity() : null;
        const scannedQty = vals.qty ?? 1;
        const result = await super.addLineToOrder(...arguments);
        if (!existing) {
            return result;
        }
        if (behavior === "replace") {
            existing.set_quantity(scannedQty);
        } else {
            existing.set_quantity(previousQty);
            this.notification.add(_t("This product is already on the order."), { type: "info" });
        }
        this.selectOrderLine(order, existing);
        return existing;
    },
});

patch(ProductScreen.prototype, {
    async _getProductByBarcode(code) {
        const product = await super._getProductByBarcode(...arguments);
        if (product) {
            return product;
        }
        const value = code.base_code;
        if (!value || !this.pos.models["product.product"]) {
            return product;
        }
        const match = this.pos.models["product.product"].find((item) => item.default_code === value);
        return match || false;
    },
});
