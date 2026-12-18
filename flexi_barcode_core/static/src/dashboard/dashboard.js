/** @odoo-module **/

import { Component, onWillStart, proxy, useProps } from "@odoo/owl";
import { registry } from "@web/core/registry";
import { deserializeDateTime, formatDateTime } from "@web/core/l10n/dates";
import { _t } from "@web/core/l10n/translation";
import { useService } from "@web/core/utils/hooks";
import { standardActionServiceProps } from "@web/webclient/actions/action_plugin";

export class FlexiBarcodeDashboard extends Component {
    static template = "flexi_barcode_core.Dashboard";
    props = useProps({
        ...standardActionServiceProps,
    });

    setup() {
        this.orm = useService("orm");
        this.action = useService("action");
        this.state = proxy({
            board: null,
            query: "",
            products: [],
            error: "",
        });
        onWillStart(() => this.load(false));
    }

    async load(warehouseId) {
        this.state.error = "";
        this.state.board = await this.orm.call(
            "flexi.barcode.scan.event",
            "flexi_barcode_operator_board",
            [warehouseId || false],
        );
    }

    async searchProducts() {
        const query = this.state.query.trim();
        this.state.products = [];
        if (!query) {
            return;
        }
        this.state.products = await this.orm.searchRead(
            "product.product",
            ["|", "|", ["barcode", "ilike", query], ["default_code", "ilike", query], ["name", "ilike", query]],
            ["display_name", "barcode", "default_code", "uom_id", "qty_available", "virtual_available", "lst_price"],
            { limit: 8 },
        );
    }

    async onSearchKey(event) {
        if (event.key === "Enter") {
            await this.searchProducts();
        }
    }

    async openOperation(operation) {
        const warehouse = this.state.board && this.state.board.warehouse;
        if (!warehouse) {
            this.state.error = _t("Choose a warehouse before opening an operation.");
            return;
        }
        const next = await this.orm.call(
            "flexi.barcode.stock.session",
            "action_open_floor",
            [operation, warehouse.id],
        );
        await this.action.doAction(next);
    }

    async openSession(sessionId) {
        await this.action.doAction({
            type: "ir.actions.act_window",
            res_model: "flexi.barcode.stock.session",
            res_id: sessionId,
            views: [[false, "form"]],
            target: "current",
        });
    }

    async openProducts() {
        await this.action.doAction("flexi_barcode_core.action_flexi_barcode_products");
    }

    async openLabels() {
        await this.action.doAction("flexi_barcode_labels.action_flexi_barcode_label_print");
    }

    async openSales() {
        await this.action.doAction({
            type: "ir.actions.act_window",
            name: "Quotations",
            res_model: "sale.order",
            views: [[false, "list"], [false, "form"]],
            domain: [["state", "in", ["draft", "sent"]]],
        });
    }

    async openPos() {
        await this.action.doAction("point_of_sale.action_pos_config_kanban");
    }

    onWarehouseChange(event) {
        const id = Number(event.target.value);
        if (id) {
            this.state.products = [];
            this.load(id);
        }
    }

    async openSessions(onlyReview) {
        const warehouse = this.state.board && this.state.board.warehouse;
        if (!this.state.board || !this.state.board.inventory) {
            return;
        }
        const domain = [["state", "in", onlyReview ? ["review"] : ["counting", "review"]]];
        if (warehouse) {
            domain.push(["warehouse_id", "=", warehouse.id]);
        }
        await this.action.doAction({
            type: "ir.actions.act_window",
            name: onlyReview ? _t("Waiting for approval") : _t("Open operations"),
            res_model: "flexi.barcode.stock.session",
            views: [[false, "list"], [false, "form"]],
            domain,
            target: "current",
        });
    }

    operationLabel(operation) {
        return {
            receipt: _t("Receipt"),
            internal: _t("Transfer"),
            delivery: _t("Delivery"),
            count: _t("Count"),
        }[operation] || operation;
    }

    stateLabel(state) {
        return {
            counting: _t("In progress"),
            review: _t("Needs approval"),
            done: _t("Done"),
            cancelled: _t("Cancelled"),
        }[state] || state;
    }

    stateClass(state) {
        return state === "review" ? "o_flexi_badge o_flexi_badge_warning" : "o_flexi_badge o_flexi_badge_info";
    }

    resultLabel(result) {
        return {
            found: _t("Found"),
            ambiguous: _t("Ambiguous"),
            unknown: _t("Unknown"),
            duplicate_scan: _t("Duplicate"),
        }[result] || result;
    }

    resultClass(result) {
        if (result === "found") {
            return "o_flexi_badge o_flexi_badge_success";
        }
        if (result === "duplicate_scan") {
            return "o_flexi_badge o_flexi_badge_neutral";
        }
        return "o_flexi_badge o_flexi_badge_danger";
    }

    formatWhen(value) {
        if (!value) {
            return "";
        }
        try {
            return formatDateTime(deserializeDateTime(value));
        } catch {
            return value;
        }
    }

    formatQty(value) {
        const number = Number(value || 0);
        return Number.isInteger(number) ? String(number) : number.toFixed(2);
    }
}

registry.category("actions").add("flexi_barcode_dashboard", FlexiBarcodeDashboard);
