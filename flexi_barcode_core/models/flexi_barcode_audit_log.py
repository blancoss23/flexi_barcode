# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

from odoo import api, fields, models


class FlexiBarcodeAuditLog(models.Model):
    _name = 'flexi.barcode.audit.log'
    _description = 'Barcode Audit Log'
    _order = 'logged_at desc, id desc'

    name = fields.Char(required=True)
    event_type = fields.Selection(
        selection=[
            ('scan', 'Scan'),
            ('device', 'Device'),
            ('subscription', 'Subscription'),
        ],
        required=True,
        index=True,
    )
    result = fields.Char(index=True)
    company_id = fields.Many2one('res.company', required=True, index=True)
    user_id = fields.Many2one('res.users', readonly=True)
    device_id = fields.Many2one('flexi.barcode.device', readonly=True)
    res_model = fields.Char(readonly=True)
    res_id = fields.Integer(readonly=True)
    detail = fields.Char(readonly=True)
    logged_at = fields.Datetime(
        required=True,
        default=fields.Datetime.now,
        index=True,
    )

    @api.model
    def flexi_barcode_log(self, **values):
        """Append one audit row. Callers must already have checked authorization."""
        detail = (values.get('detail') or '')[:240]
        return self.sudo().create({
            'name': values.get('name') or self.env._('Barcode event'),
            'event_type': values.get('event_type') or 'scan',
            'result': values.get('result') or False,
            'company_id': values['company_id'],
            'user_id': values.get('user_id') or self.env.user.id,
            'device_id': values.get('device_id') or False,
            'res_model': values.get('res_model') or False,
            'res_id': values.get('res_id') or 0,
            'detail': detail,
        })
