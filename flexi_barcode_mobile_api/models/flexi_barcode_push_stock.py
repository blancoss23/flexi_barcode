# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

from odoo import api, fields, models
from odoo.exceptions import UserError

from .flexi_barcode_push import FCM_PARAM, parse_service_account


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    flexi_push_ready_sent = fields.Boolean(copy=False, readonly=True)


class StockWarehouseOrderpoint(models.Model):
    _inherit = 'stock.warehouse.orderpoint'

    flexi_push_low_sent_on = fields.Date(copy=False, readonly=True)


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    flexi_barcode_fcm_service_account = fields.Char(
        string='Firebase service account key',
        config_parameter=FCM_PARAM,
        help='Only for Flexiware servers: Firebase console > Project settings > Service accounts > Generate new private key. '
             'Paste the whole JSON file here.',
    )
    flexi_barcode_fcm_project = fields.Char(
        string='Firebase project',
        compute='_compute_flexi_barcode_fcm_project',
    )

    @api.depends('flexi_barcode_fcm_service_account')
    def _compute_flexi_barcode_fcm_project(self):
        for settings in self:
            project = False
            text = settings.flexi_barcode_fcm_service_account
            if text:
                try:
                    project = parse_service_account(text)['project_id']
                except UserError:
                    project = False
            settings.flexi_barcode_fcm_project = project

    def set_values(self):
        for settings in self:
            text = (settings.flexi_barcode_fcm_service_account or '').strip()
            if text:
                parse_service_account(text)
        return super().set_values()

    def action_flexi_barcode_push_test(self):
        self.ensure_one()
        self.execute()
        Message = self.env['flexi.barcode.push.message']
        sent = Message.flexi_barcode_queue(
            self.env.user, 'admin',
            lambda model: model._flexi_barcode_text_test(),
            {'type': 'admin'},
        )
        if not sent:
            raise UserError(self.env._('Sign in to the app on your phone and allow notifications, then try again.'))
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {'type': 'success', 'message': self.env._('A test notification is on its way to your phone.')},
        }
