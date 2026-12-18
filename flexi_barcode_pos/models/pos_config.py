# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

from odoo import fields, models


class PosConfig(models.Model):
    _inherit = 'pos.config'

    flexi_barcode_scan_behavior = fields.Selection(
        selection=[
            ('increment', 'Add one on each accepted scan'),
            ('replace', 'Replace the quantity with the scanned count'),
            ('notify', 'Identify the product only'),
        ],
        string='Repeated Scan',
        default='increment',
        required=True,
        help='How a second scan of a product already on the order changes the quantity. Payments are unchanged.',
    )
