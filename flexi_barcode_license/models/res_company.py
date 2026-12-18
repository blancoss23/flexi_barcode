# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

import json
import logging
from datetime import datetime, timedelta
from urllib import error as urlerror
from urllib import request as urlrequest

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import config

_logger = logging.getLogger(__name__)

DEFAULT_VENDOR_URL = 'https://crm.flexiware.tech'
CHECK_PATH = '/api/v1/barcode/subscription/check'
KNOWN_STATES = {'active', 'expired', 'suspended', 'missing', 'unknown'}


class ResCompany(models.Model):
    _inherit = 'res.company'

    flexi_barcode_license_key = fields.Char(
        string='Flexi Barcode License Key',
        copy=False,
        groups='base.group_system,flexi_barcode_core.group_barcode_manager',
    )
    flexi_barcode_vendor_url = fields.Char(
        string='Flexi Barcode Vendor URL',
        default=DEFAULT_VENDOR_URL,
        groups='base.group_system,flexi_barcode_core.group_barcode_manager',
        help='CRM base URL that owns Flexi Barcode subscriptions. Production uses https://.',
    )
    flexi_barcode_subscription_state = fields.Selection(
        selection=[
            ('unknown', 'Unknown'),
            ('active', 'Active'),
            ('expired', 'Expired'),
            ('suspended', 'Suspended'),
            ('missing', 'Missing'),
        ],
        string='Barcode Subscription State',
        default='unknown',
        copy=False,
        readonly=True,
        groups='base.group_system,flexi_barcode_core.group_barcode_manager,flexi_barcode_core.group_barcode_user',
    )
    flexi_barcode_subscription_date_end = fields.Date(
        string='Barcode Subscription End',
        copy=False,
        readonly=True,
        groups='base.group_system,flexi_barcode_core.group_barcode_manager,flexi_barcode_core.group_barcode_user',
    )
    flexi_barcode_subscription_device_limit = fields.Integer(
        string='Barcode Device Limit',
        default=0,
        copy=False,
        readonly=True,
        groups='base.group_system,flexi_barcode_core.group_barcode_manager,flexi_barcode_core.group_barcode_user',
    )
    flexi_barcode_subscription_checked_at = fields.Datetime(
        string='Barcode Subscription Last Check',
        copy=False,
        readonly=True,
        groups='base.group_system,flexi_barcode_core.group_barcode_manager',
    )
    flexi_barcode_subscription_message = fields.Char(
        string='Barcode Subscription Message',
        copy=False,
        readonly=True,
        groups='base.group_system,flexi_barcode_core.group_barcode_manager,flexi_barcode_core.group_barcode_user',
    )

    def flexi_barcode_effective_state(self):
        """State the app should enforce. A past end date is expired even if the last check still says active."""
        self.ensure_one()
        state = self.flexi_barcode_subscription_state or 'unknown'
        end = self.flexi_barcode_subscription_date_end
        if state == 'active' and end and end < fields.Date.context_today(self):
            return 'expired'
        return state

    def flexi_barcode_is_subscription_active(self):
        self.ensure_one()
        return self.flexi_barcode_effective_state() == 'active'

    def flexi_barcode_refresh_subscription(self, max_age_minutes=0):
        """Ask CRM for the current subscription. Tests skip the network unless forced."""
        self.ensure_one()
        if config.get('test_enable') and not self.env.context.get('flexi_barcode_force_subscription_check'):
            return self.flexi_barcode_is_subscription_active()
        if max_age_minutes:
            checked = self.flexi_barcode_subscription_checked_at
            if checked and checked >= fields.Datetime.now() - timedelta(minutes=max_age_minutes):
                return self.flexi_barcode_is_subscription_active()
        active = self._flexi_barcode_check_subscription()
        self.invalidate_recordset()
        return active

    def flexi_barcode_renewal_message(self):
        self.ensure_one()
        end = self.flexi_barcode_subscription_date_end
        state = self.flexi_barcode_effective_state()
        if state == 'suspended':
            return self.env._(
                'Flexi Barcode is suspended. Renew the subscription with Flexiware Technology.'
            )
        if state == 'expired':
            return self.env._(
                'Flexi Barcode subscription ended on %(date)s. Renew with Flexiware Technology.',
                date=end or '—',
            )
        if state == 'missing':
            return self.env._(
                'Flexi Barcode license key is missing or invalid. Enter the key from CRM and check again.'
            )
        return self.env._(
            'Flexi Barcode subscription is not active. Renew with Flexiware Technology.'
        )

    def flexi_barcode_assert_subscription_active(self):
        self.ensure_one()
        if self.flexi_barcode_is_subscription_active():
            return True
        raise UserError(self.flexi_barcode_renewal_message())

    def flexi_barcode_assert_device_limit(self, extra=1):
        """Raise when adding ``extra`` active devices would exceed the paid limit."""
        self.ensure_one()
        self.flexi_barcode_assert_subscription_active()
        limit = int(self.flexi_barcode_subscription_device_limit or 0)
        if limit <= 0:
            return True
        current = self.env['flexi.barcode.device'].sudo().search_count([
            ('company_id', '=', self.id),
            ('active', '=', True),
        ])
        if current + extra > limit:
            raise UserError(self.env._(
                'Device limit reached (%(limit)s). Upgrade the Flexi Barcode subscription.',
                limit=limit,
            ))
        return True

    def action_flexi_barcode_check_subscription(self):
        for company in self:
            company._flexi_barcode_check_subscription()
        return True

    @api.model
    def _cron_flexi_barcode_check_subscriptions(self):
        companies = self.sudo().search([])
        for company in companies:
            try:
                company._flexi_barcode_check_subscription()
            except Exception:
                _logger.exception(
                    'Flexi Barcode subscription check failed for company %s', company.id,
                )
        return True

    def _flexi_barcode_check_subscription(self):
        self.ensure_one()
        company = self.sudo()
        key = (company.flexi_barcode_license_key or '').strip()
        vendor = (company.flexi_barcode_vendor_url or DEFAULT_VENDOR_URL).strip().rstrip('/')
        database = self.env.cr.dbname

        if not key:
            company.write({
                'flexi_barcode_subscription_state': 'missing',
                'flexi_barcode_subscription_checked_at': fields.Datetime.now(),
                'flexi_barcode_subscription_message': self.env._('License key is not set.'),
            })
            return False
        if not vendor.startswith('https://') or ' ' in vendor:
            raise UserError(self.env._('The vendor URL must start with https://.'))

        url = '%s%s' % (vendor, CHECK_PATH)
        body = json.dumps({'license_key': key, 'database': database}).encode('utf-8')
        req = urlrequest.Request(
            url,
            data=body,
            headers={'Content-Type': 'application/json', 'Accept': 'application/json'},
            method='POST',
        )
        try:
            with urlrequest.urlopen(req, timeout=20) as response:
                raw = response.read().decode('utf-8')
                status = getattr(response, 'status', 200)
        except urlerror.HTTPError as exc:
            raw = exc.read().decode('utf-8', errors='replace')
            status = exc.code
        except urlerror.URLError as exc:
            _logger.warning('Flexi Barcode vendor unreachable for company %s', company.id)
            reason = exc.reason if hasattr(exc, 'reason') else exc
            company.write({
                'flexi_barcode_subscription_checked_at': fields.Datetime.now(),
                'flexi_barcode_subscription_message': self.env._(
                    'Could not reach the vendor (%(error)s). Last known state kept.',
                    error=str(reason),
                ),
            })
            return company.flexi_barcode_is_subscription_active()

        return company._flexi_barcode_apply_subscription_payload(status, raw, vendor)

    def _flexi_barcode_apply_subscription_payload(self, status, raw, vendor):
        self.ensure_one()
        company = self.sudo()
        try:
            payload = json.loads(raw) if raw and str(raw).strip() else {}
        except ValueError:
            payload = {}
        if not isinstance(payload, dict):
            payload = {}

        if status == 404 or payload.get('state') == 'missing':
            company.write({
                'flexi_barcode_subscription_state': 'missing',
                'flexi_barcode_subscription_date_end': False,
                'flexi_barcode_subscription_device_limit': 0,
                'flexi_barcode_subscription_checked_at': fields.Datetime.now(),
                'flexi_barcode_subscription_message': self.env._(
                    'License key or database not found at vendor.',
                ),
            })
            return False

        state = payload.get('state') or ('active' if payload.get('active') else 'expired')
        if state not in KNOWN_STATES:
            state = 'unknown'
        if payload.get('active') is False and state == 'active':
            state = 'expired'
        date_end = payload.get('date_end') or False
        if date_end in (False, None, ''):
            date_end = False
        elif isinstance(date_end, str):
            try:
                date_end = datetime.strptime(date_end[:10], '%Y-%m-%d').date()
            except ValueError:
                date_end = False
        if state == 'active' and date_end and date_end < fields.Date.context_today(company):
            state = 'expired'

        company.write({
            'flexi_barcode_subscription_state': state,
            'flexi_barcode_subscription_date_end': date_end,
            'flexi_barcode_subscription_device_limit': int(payload.get('device_limit') or 0),
            'flexi_barcode_subscription_checked_at': fields.Datetime.now(),
            'flexi_barcode_subscription_message': self.env._('Checked against %(url)s', url=vendor),
        })
        return company.flexi_barcode_is_subscription_active()
