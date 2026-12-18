# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

import hashlib
import hmac
import secrets
from datetime import timedelta

from odoo import api, fields, models

from .api_error import ApiError

TOKEN_LIMIT = 10


class FlexiBarcodeApiToken(models.Model):
    _name = 'flexi.barcode.api.token'
    _description = 'Flexi Barcode API Token'
    _order = 'id desc'

    name = fields.Char(required=True, readonly=True)
    user_id = fields.Many2one('res.users', required=True, index=True, readonly=True, ondelete='cascade')
    company_id = fields.Many2one('res.company', required=True, index=True, readonly=True)
    token_prefix = fields.Char(required=True, index=True, readonly=True)
    token_hash = fields.Char(required=True, index=True, readonly=True)
    device_identifier = fields.Char(readonly=True)
    expires_at = fields.Datetime(required=True, index=True, readonly=True)
    revoked_at = fields.Datetime(readonly=True)
    last_used_at = fields.Datetime(readonly=True)

    @api.model
    def _flexi_barcode_token_days(self):
        params = self.env['ir.config_parameter'].sudo()
        if hasattr(params, 'get_str'):
            raw = params.get_str('flexi_barcode.api_token_days', '30')
        else:
            raw = params.get_param('flexi_barcode.api_token_days', '30')
        try:
            days = int(raw)
        except (TypeError, ValueError):
            days = 30
        return min(90, max(1, days))

    @api.model
    def _flexi_barcode_hash(self, raw):
        return hashlib.sha256(raw.encode('utf-8')).hexdigest()

    @api.model
    def flexi_barcode_issue(self, user, company, device_identifier, correlation, keep=None):
        """Create a token and return the raw value once.

        ``keep`` is a token that is about to be revoked, so it does not count
        toward the active-token cap.
        """
        self._flexi_barcode_assert_capacity(user, company, keep=keep)
        raw = secrets.token_urlsafe(32)
        prefix = raw[:8]
        token = self.sudo().create({
            'name': self.env._('Mobile %(prefix)s', prefix=prefix),
            'user_id': user.id,
            'company_id': company.id,
            'token_prefix': prefix,
            'token_hash': self._flexi_barcode_hash(raw),
            'device_identifier': (device_identifier or '')[:128] or False,
            'expires_at': fields.Datetime.now() + timedelta(days=self._flexi_barcode_token_days()),
        })
        self.env['flexi.barcode.audit.log'].sudo().with_context(
            flexi_barcode_skip_license_lock=True,
        ).create({
            'name': self.env._('API token issued'),
            'event_type': 'api',
            'result': 'issued',
            'company_id': company.id,
            'user_id': user.id,
            'detail': 'prefix=%s' % prefix,
            'correlation_id': (correlation or '')[:64] or False,
        })
        return token, raw

    @api.model
    def _flexi_barcode_assert_capacity(self, user, company, keep=None):
        domain = [
            ('user_id', '=', user.id),
            ('company_id', '=', company.id),
            ('revoked_at', '=', False),
            ('expires_at', '>', fields.Datetime.now()),
        ]
        if keep:
            domain.append(('id', '!=', keep.id))
        if self.sudo().search_count(domain) >= TOKEN_LIMIT:
            raise ApiError(
                'TOKEN_LIMIT',
                self.env._('Revoke an existing token before issuing another.'),
                403,
            )

    @api.model
    def _flexi_barcode_find(self, raw, *, include_revoked=False):
        prefix = (raw or '')[:8]
        if len(prefix) < 8:
            return self.browse()
        digest = self._flexi_barcode_hash(raw)
        domain = [('token_prefix', '=', prefix)]
        if not include_revoked:
            domain.append(('revoked_at', '=', False))
        for token in self.sudo().search(domain):
            if hmac.compare_digest(token.token_hash, digest):
                return token
        return self.browse()

    def flexi_barcode_public(self, raw):
        self.ensure_one()
        return {
            'token': raw,
            'token_prefix': self.token_prefix,
            'expires_at': fields.Datetime.to_string(self.expires_at),
        }
