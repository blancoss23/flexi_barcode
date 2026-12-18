/** @odoo-module **/

import { _t } from "@web/core/l10n/translation";
import { patch } from "@web/core/utils/patch";
import { PosStore } from "@point_of_sale/app/services/pos_store";
import { ProductScreen } from "@point_of_sale/app/screens/product_screen/product_screen";

/**
 * Same three outcomes as res.company.flexi_barcode_repeated_quantity.
 * increment: native merge adds the scanned quantity.
 * replace: the existing line quantity becomes the scanned quantity.
 * notify: the existing line quantity stays, and the line is selected.
 * Prices and payments stay on the native POS order.
 */
patch(PosStore.prototype, {
    tryMergeOrderline(order, line, merge, selectedOrderline) {
        const behavior = this.config.flexi_barcode_scan_behavior || "increment";
        if (behavior === "increment" || merge === false) {
            return super.tryMergeOrderline(...arguments);
        }
        let existing = null;
        for (const curLine of order.lines) {
            if (curLine.id !== line.id && curLine.canBeMergedWith(line)) {
                existing = curLine;
            }
        }
        if (!existing) {
            return super.tryMergeOrderline(...arguments);
        }
        if (behavior === "replace") {
            existing.setQuantity(line.getQuantity());
        } else {
            this.notification.add(_t("This product is already on the order."), { type: "info" });
        }
        line.delete();
        this.selectOrderLine(order, existing);
    },
});

patch(ProductScreen.prototype, {
    async _getProductByBarcode(code) {
        const product = await super._getProductByBarcode(...arguments);
        if (product) {
            return product;
        }
        const value = code.base_code;
        if (!value) {
            return product;
        }
        let match = this.pos.models["product.product"].find((item) => item.default_code === value);
        if (!match) {
            await this.pos.loadNewProducts([["product_variant_ids.default_code", "=", value]]);
            match = this.pos.models["product.product"].find((item) => item.default_code === value);
        }
        return match || false;
    },
});
