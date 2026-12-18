# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

from odoo import fields, models


class FlexiBarcodeSaleScan(models.TransientModel):
    _name = 'flexi.barcode.sale.scan'
    _description = 'Scan a Barcode onto a Sales Order'

    order_id = fields.Many2one('sale.order', required=True)
    code = fields.Char(string='Barcode', required=True)
    quantity = fields.Float(default=1.0, required=True)
    company_id = fields.Many2one(
        related='order_id.company_id',
        store=True,
    )

    def action_apply(self):
        self.ensure_one()
        self.order_id.flexi_barcode_scan(self.code, self.quantity)
        return {'type': 'ir.actions.act_window_close'}
