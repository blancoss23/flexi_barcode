# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

from odoo import fields, models


class ResCompany(models.Model):
    _inherit = 'res.company'

    flexi_barcode_scan_behavior = fields.Selection(
        selection=[
            ('increment', 'Add one on each accepted scan'),
            ('replace', 'Replace the quantity with the scanned count'),
            ('notify', 'Identify the product only'),
        ],
        string='Scan Behavior',
        default='increment',
        required=True,
        groups='flexi_barcode_core.group_barcode_user',
    )
    flexi_barcode_duplicate_window = fields.Integer(
        string='Duplicate Scan Window (seconds)',
        default=2,
        groups='flexi_barcode_core.group_barcode_user',
        help='A second scan of the same code on the same device inside this window is recorded as a duplicate and is not an accepted scan. Zero disables the window.',
    )
    flexi_barcode_default_warehouse_id = fields.Many2one(
        'stock.warehouse',
        string='Default Scanning Warehouse',
        check_company=True,
        groups='flexi_barcode_core.group_barcode_user',
    )

    def flexi_barcode_repeated_quantity(self, current_qty, scanned_qty, already_present):
        """Quantity after one accepted scan.

        The first scan of a product stores ``scanned_qty``. A later scan adds,
        replaces, or leaves the quantity unchanged. ``notify`` does not change
        a quantity that is already on the document.
        """
        self.ensure_one()
        scanned_qty = scanned_qty or 0.0
        if not already_present:
            return scanned_qty
        behavior = self.flexi_barcode_scan_behavior or 'increment'
        if behavior == 'replace':
            return scanned_qty
        if behavior == 'notify':
            return current_qty
        return current_qty + scanned_qty
