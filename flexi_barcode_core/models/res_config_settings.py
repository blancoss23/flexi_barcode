# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    flexi_barcode_scan_behavior = fields.Selection(
        related='company_id.flexi_barcode_scan_behavior',
        readonly=False,
    )
    flexi_barcode_duplicate_window = fields.Integer(
        related='company_id.flexi_barcode_duplicate_window',
        readonly=False,
    )
    flexi_barcode_default_warehouse_id = fields.Many2one(
        related='company_id.flexi_barcode_default_warehouse_id',
        readonly=False,
    )
