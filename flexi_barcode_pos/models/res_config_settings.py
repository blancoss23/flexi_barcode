# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    pos_flexi_barcode_scan_behavior = fields.Selection(
        related='pos_config_id.flexi_barcode_scan_behavior',
        readonly=False,
    )
