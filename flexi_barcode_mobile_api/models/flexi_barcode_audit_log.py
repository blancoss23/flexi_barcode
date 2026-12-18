# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

from odoo import api, fields, models


class FlexiBarcodeAuditLog(models.Model):
    _inherit = 'flexi.barcode.audit.log'

    event_type = fields.Selection(
        selection_add=[('api', 'API')],
        ondelete={'api': 'cascade'},
    )
    correlation_id = fields.Char(index=True, readonly=True)

    @api.model
    def flexi_barcode_log(self, **values):
        correlation = values.pop('correlation_id', None) or self.env.context.get(
            'flexi_barcode_correlation_id',
        )
        record = super().flexi_barcode_log(**values)
        if correlation:
            record.sudo().write({'correlation_id': str(correlation)[:64]})
        return record
