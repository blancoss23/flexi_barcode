# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    flexi_barcode_label_width_mm = fields.Float(
        related='company_id.flexi_barcode_label_width_mm',
        readonly=False,
    )
    flexi_barcode_label_height_mm = fields.Float(
        related='company_id.flexi_barcode_label_height_mm',
        readonly=False,
    )
    flexi_barcode_label_margin_mm = fields.Float(
        related='company_id.flexi_barcode_label_margin_mm',
        readonly=False,
    )
    flexi_barcode_label_copies = fields.Integer(
        related='company_id.flexi_barcode_label_copies',
        readonly=False,
    )
    flexi_barcode_label_batch_qty = fields.Integer(
        related='company_id.flexi_barcode_label_batch_qty',
        readonly=False,
    )
    flexi_barcode_label_dpi = fields.Integer(
        related='company_id.flexi_barcode_label_dpi',
        readonly=False,
    )
    flexi_barcode_label_show_price = fields.Boolean(
        related='company_id.flexi_barcode_label_show_price',
        readonly=False,
    )
    flexi_barcode_label_price_source = fields.Selection(
        related='company_id.flexi_barcode_label_price_source',
        readonly=False,
    )
    flexi_barcode_label_pricelist_id = fields.Many2one(
        related='company_id.flexi_barcode_label_pricelist_id',
        readonly=False,
    )
