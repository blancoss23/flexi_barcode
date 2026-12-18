# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

from odoo import api, fields, models
from odoo.exceptions import ValidationError


class ResCompany(models.Model):
    _inherit = 'res.company'

    flexi_barcode_label_width_mm = fields.Float(
        string='Label Width (mm)',
        default=50.0,
        required=True,
    )
    flexi_barcode_label_height_mm = fields.Float(
        string='Label Height (mm)',
        default=30.0,
        required=True,
    )
    flexi_barcode_label_margin_mm = fields.Float(
        string='Label Margin (mm)',
        default=2.0,
        required=True,
    )
    flexi_barcode_label_copies = fields.Integer(
        string='Label Copies',
        default=1,
        required=True,
        help='How many times each label in the batch is repeated.',
    )
    flexi_barcode_label_batch_qty = fields.Integer(
        string='Label Batch Quantity',
        default=1,
        required=True,
        help='How many labels to print for each selected product before copies are applied.',
    )
    flexi_barcode_label_dpi = fields.Integer(
        string='Label Printer DPI',
        default=203,
        required=True,
        help='Used to convert millimetres into ZPL dots. PDF page size stays in millimetres.',
    )
    flexi_barcode_label_show_price = fields.Boolean(string='Print Price')
    flexi_barcode_label_price_source = fields.Selection(
        [('list', 'Sales price'), ('pricelist', 'Pricelist price')],
        string='Label Price From',
        default='list',
    )
    flexi_barcode_label_pricelist_id = fields.Many2one(
        'product.pricelist',
        string='Label Pricelist',
        check_company=True,
    )

    @api.constrains(
        'flexi_barcode_label_width_mm',
        'flexi_barcode_label_height_mm',
        'flexi_barcode_label_margin_mm',
        'flexi_barcode_label_copies',
        'flexi_barcode_label_batch_qty',
        'flexi_barcode_label_dpi',
        'flexi_barcode_label_show_price',
        'flexi_barcode_label_pricelist_id',
        'flexi_barcode_label_price_source',
    )
    def _flexi_barcode_check_label_settings(self):
        for company in self:
            company._flexi_barcode_check_label_geometry(
                company.flexi_barcode_label_width_mm,
                company.flexi_barcode_label_height_mm,
                company.flexi_barcode_label_margin_mm,
                company.flexi_barcode_label_copies,
                company.flexi_barcode_label_batch_qty,
                company.flexi_barcode_label_dpi,
                company.flexi_barcode_label_show_price,
                company.flexi_barcode_label_pricelist_id,
                company.flexi_barcode_label_price_source,
            )

    def _flexi_barcode_check_label_geometry(self, width, height, margin, copies, batch_qty, dpi, show_price, pricelist, price_source='pricelist'):
        if width <= 0 or height <= 0:
            raise ValidationError(self.env._('Label width and height must be greater than zero.'))
        if margin < 0:
            raise ValidationError(self.env._('Label margin cannot be negative.'))
        if margin * 2 >= width or margin * 2 >= height:
            raise ValidationError(self.env._('Label margin leaves no room for the barcode.'))
        if copies < 1 or batch_qty < 1:
            raise ValidationError(self.env._('Label copies and batch quantity must be at least 1.'))
        if dpi < 100 or dpi > 600:
            raise ValidationError(self.env._('Label printer DPI must be between 100 and 600.'))
        if show_price and price_source == 'pricelist' and not pricelist:
            raise ValidationError(self.env._('Select a pricelist, or print the sales price instead.'))
