# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from odoo.addons.flexi_barcode_core.models.flexi_barcode_compat import flexi_barcode_qty_compare


class FlexiBarcodeStockLine(models.Model):
    _name = 'flexi.barcode.stock.line'
    _description = 'Barcode Inventory Line'
    _order = 'id'

    session_id = fields.Many2one(
        'flexi.barcode.stock.session',
        required=True,
        ondelete='cascade',
        index=True,
    )
    company_id = fields.Many2one(related='session_id.company_id', store=True, index=True)
    product_id = fields.Many2one('product.product', required=True, index=True)
    uom_id = fields.Many2one('uom.uom', required=True)
    expected_qty = fields.Float(digits='Product Unit')
    counted_qty = fields.Float(digits='Product Unit')
    lot_name = fields.Char()
    lot_id = fields.Many2one('stock.lot')
    package_id = fields.Many2one('stock.quant.package', string='Source Package')
    result_package_id = fields.Many2one('stock.quant.package', string='Destination Package')
    expiration_date = fields.Datetime()
    location_id = fields.Many2one('stock.location')
    move_id = fields.Many2one('stock.move', readonly=True)
    discrepancy = fields.Boolean(compute='_compute_discrepancy')

    @api.depends('expected_qty', 'counted_qty', 'uom_id')
    def _compute_discrepancy(self):
        for line in self:
            line.discrepancy = bool(
                line.uom_id and flexi_barcode_qty_compare(line.uom_id, line.expected_qty, line.counted_qty) != 0
            )

    @api.constrains('counted_qty', 'expected_qty')
    def _check_quantities(self):
        for line in self:
            if line.counted_qty < 0 or line.expected_qty < 0:
                raise ValidationError(self.env._('Quantities cannot be negative.'))

    def action_undo_scan(self):
        """Drop an uncommitted scan line, or clear its counted quantity when it is expected."""
        for line in self:
            if line.session_id.state not in ('counting', 'review'):
                raise UserError(self.env._('A completed session cannot be changed.'))
            if line.session_id.approved_by_id and line.session_id.state == 'review':
                raise UserError(self.env._('Clear the approval before changing a reviewed count.'))
        for line in self:
            if line.expected_qty:
                line.counted_qty = 0.0
            else:
                line.unlink()
        return True

    def _product_qty(self):
        """Counted quantity converted to the product unit."""
        self.ensure_one()
        return self.uom_id._compute_quantity(self.counted_qty, self.product_id.uom_id)
