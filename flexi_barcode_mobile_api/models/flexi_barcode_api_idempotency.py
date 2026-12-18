# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

from odoo import fields, models


class FlexiBarcodeApiIdempotency(models.Model):
    _name = 'flexi.barcode.api.idempotency'
    _description = 'Flexi Barcode API Idempotency Key'
    _order = 'id desc'

    company_id = fields.Many2one('res.company', required=True, index=True)
    user_id = fields.Many2one('res.users', required=True, index=True)
    idempotency_key = fields.Char(required=True, index=True)
    payload_hash = fields.Char(required=True)
    http_status = fields.Integer(required=True)
    error_code = fields.Char()
    error_message = fields.Char()
    response_json = fields.Text(required=True)
    correlation_id = fields.Char()

    if hasattr(models, 'Constraint'):
        _company_user_key_unique = models.Constraint(
            'UNIQUE(company_id, user_id, idempotency_key)',
            'This idempotency key was already stored.',
        )
    else:
        _sql_constraints = [
            (
                'company_user_key_unique',
                'UNIQUE(company_id, user_id, idempotency_key)',
                'This idempotency key was already stored.',
            ),
        ]
