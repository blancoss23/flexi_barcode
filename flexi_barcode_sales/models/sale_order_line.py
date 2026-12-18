# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

from odoo import fields, models


class SaleOrderLine(models.Model):
    _inherit = 'sale.order.line'

    flexi_barcode_qty_on_hand = fields.Float(
        string='On Hand',
        related='product_id.qty_available',
        digits='Product Unit',
    )
    flexi_barcode_qty_forecast = fields.Float(
        string='Forecast',
        related='product_id.virtual_available',
        digits='Product Unit',
    )
