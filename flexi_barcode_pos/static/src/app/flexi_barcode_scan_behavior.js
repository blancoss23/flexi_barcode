/** @odoo-module **/

import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";
import { ProductScreen } from "@point_of_sale/app/screens/product_screen/product_screen";

/**
 * Odoo 17 merges a repeated scan inside Order.add_product.
 * increment keeps that merge. replace sets the existing line to the scanned
 * quantity (1, or the quantity encoded in the barcode). notify only selects
 * the existing line and says so.
 */
patch(ProductScreen.prototype, {
    async _barcodeProductAction(code) {
        const behavior = this.pos.config.flexi_barcode_scan_behavior || "increment";
        const order = this.currentOrder;
        if (behavior !== "increment" && order) {
            const product = await this._getProductByBarcode(code);
            const existing = product
                ? order.get_orderlines().find((line) => line.get_product().id === product.id)
                : null;
            if (existing) {
                if (behavior === "replace") {
                    const qty = code.type === "quantity" || code.type === "weight" ? code.value : 1;
                    existing.set_quantity(qty);
                } else {
                    this.notification.add(_t("This product is already on the order."), 3000);
                }
                order.select_orderline(existing);
                this.numberBuffer.reset();
                return;
            }
        }
        return super._barcodeProductAction(...arguments);
    },

    async _getProductByBarcode(code) {
        const product = await super._getProductByBarcode(...arguments);
        if (product) {
            return product;
        }
        const value = code.base_code;
        if (!value) {
            return product;
        }
        const match = Object.values(this.pos.db.product_by_id || {}).find((item) => item.default_code === value);
        return match || product;
    },
});
