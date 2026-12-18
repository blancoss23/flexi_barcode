# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

from odoo import api, fields, models
from odoo.exceptions import ValidationError


class FlexiBarcodeDevice(models.Model):
    _name = 'flexi.barcode.device'
    _description = 'Scanning Device'
    _order = 'name, id'

    name = fields.Char(required=True)
    identifier = fields.Char(
        string='Device Identifier',
        required=True,
        index=True,
        help='Stable identifier reported by the scanner or the mobile app.',
    )
    company_id = fields.Many2one(
        'res.company',
        required=True,
        index=True,
        default=lambda self: self.env.company,
    )
    warehouse_id = fields.Many2one(
        'stock.warehouse',
        string='Warehouse',
        check_company=True,
    )
    user_id = fields.Many2one('res.users', string='Assigned User', check_company=False)
    platform = fields.Selection(
        selection=[
            ('camera', 'Camera'),
            ('usb', 'USB keyboard wedge'),
            ('bluetooth', 'Bluetooth keyboard wedge'),
            ('other', 'Other'),
        ],
        default='other',
        required=True,
    )
    active = fields.Boolean(default=True)
    last_seen = fields.Datetime(readonly=True, copy=False)
    note = fields.Char()

    if hasattr(models, 'Constraint'):
        _identifier_company_unique = models.Constraint(
            'UNIQUE(company_id, identifier)',
            'This device identifier is already registered for the company.',
        )
    else:
        _sql_constraints = [
            (
                'identifier_company_unique',
                'UNIQUE(company_id, identifier)',
                'This device identifier is already registered for the company.',
            ),
        ]

    @api.constrains('warehouse_id', 'company_id')
    def _check_warehouse_company(self):
        for device in self:
            warehouse = device.warehouse_id
            if warehouse and warehouse.company_id != device.company_id:
                raise ValidationError(self.env._(
                    'The warehouse belongs to another company.',
                ))
