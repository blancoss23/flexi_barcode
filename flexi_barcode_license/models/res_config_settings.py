# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    flexi_barcode_license_key = fields.Char(
        related='company_id.flexi_barcode_license_key',
        readonly=False,
    )
    flexi_barcode_vendor_url = fields.Char(
        related='company_id.flexi_barcode_vendor_url',
        readonly=False,
    )
    flexi_barcode_subscription_state = fields.Selection(
        related='company_id.flexi_barcode_subscription_state',
        readonly=True,
    )
    flexi_barcode_subscription_date_end = fields.Date(
        related='company_id.flexi_barcode_subscription_date_end',
        readonly=True,
    )
    flexi_barcode_subscription_device_limit = fields.Integer(
        related='company_id.flexi_barcode_subscription_device_limit',
        readonly=True,
    )
    flexi_barcode_subscription_checked_at = fields.Datetime(
        related='company_id.flexi_barcode_subscription_checked_at',
        readonly=True,
    )
    flexi_barcode_subscription_message = fields.Char(
        related='company_id.flexi_barcode_subscription_message',
        readonly=True,
    )

    def action_flexi_barcode_check_subscription(self):
        self.ensure_one()
        self.company_id.action_flexi_barcode_check_subscription()
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': self.env._('Subscription check'),
                'message': self.company_id.flexi_barcode_subscription_message
                or self.company_id.flexi_barcode_renewal_message(),
                'type': 'success' if self.company_id.flexi_barcode_is_subscription_active() else 'danger',
                'sticky': False,
            },
        }
