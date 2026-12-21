# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.
"""Phone notifications through Firebase Cloud Messaging (HTTP v1).

Odoo never waits for Google inside a user request: messages are queued and a
cron sends them, triggered right after the commit.

By default Odoo hands the messages to the Flexiware CRM with the company's
Flexi Barcode licence key, and the CRM sends them with the Firebase key of
the flexi Odoo app, which never leaves Flexiware. A Firebase service account
pasted in the settings (system parameter, administrators only) makes Odoo
send directly instead; that is meant for Flexiware's own servers.
"""

import base64
import json
import logging
import threading
import time
from datetime import timedelta
from urllib import error as urlerror
from urllib import parse as urlparse
from urllib import request as urlrequest

from odoo import api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

FCM_PARAM = 'flexi_barcode.fcm_service_account'
SINCE_PARAM = 'flexi_barcode.push_since'
LOW_STOCK_PARAM = 'flexi_barcode.push_low_stock_checked'
FCM_SCOPE = 'https://www.googleapis.com/auth/firebase.messaging'
RELAY_PATH = '/api/v1/barcode/push/send'
RELAY_BATCH = 100
TIMEOUT = 10

_TOKENS = {}
_TOKENS_LOCK = threading.Lock()


def get_param(env, key, default=''):
    """System parameter on every series (Odoo 20 renamed get_param to get_str)."""
    params = env['ir.config_parameter'].sudo()
    if hasattr(params, 'get_str'):
        return params.get_str(key, default)
    return params.get_param(key, default)


def set_param(env, key, value):
    params = env['ir.config_parameter'].sudo()
    if hasattr(params, 'set_str'):
        return params.set_str(key, value)
    return params.set_param(key, value)


def _b64url(raw):
    if isinstance(raw, str):
        raw = raw.encode()
    return base64.urlsafe_b64encode(raw).rstrip(b'=').decode()


def parse_service_account(text):
    """The Firebase service account JSON, or a UserError that says what is wrong."""
    try:
        account = json.loads(text or '')
    except ValueError as error:
        raise UserError('The Firebase key is not valid JSON. Paste the whole downloaded file.') from error
    if not isinstance(account, dict) or account.get('type') != 'service_account':
        raise UserError('This is not a Firebase service account key (type must be "service_account").')
    for key in ('project_id', 'client_email', 'private_key'):
        if not account.get(key):
            raise UserError('The Firebase key has no %s.' % key)
    return account


class FlexiBarcodePushDevice(models.Model):
    _name = 'flexi.barcode.push.device'
    _description = 'Flexi Barcode phone for notifications'
    _order = 'last_seen_at desc, id desc'
    _rec_name = 'user_id'

    user_id = fields.Many2one('res.users', required=True, ondelete='cascade', index=True)
    token = fields.Char(required=True, index=True, copy=False)
    platform = fields.Selection([('android', 'Android'), ('ios', 'iPhone / iPad')], default='android')
    app_version = fields.Char()
    active = fields.Boolean(default=True)
    last_seen_at = fields.Datetime(default=fields.Datetime.now)
    last_error = fields.Char(readonly=True)

    @api.model
    def flexi_barcode_push_configured(self):
        return bool(get_param(self.env, FCM_PARAM)) or bool(self._flexi_barcode_relay_company())

    @api.model
    def _flexi_barcode_relay_company(self):
        """The company whose licence key lets the Flexiware CRM send for this database."""
        return self.env['res.company'].sudo().search([('flexi_barcode_license_key', '!=', False)], order='id', limit=1)

    @api.model
    def flexi_barcode_register(self, user, token, platform=None, app_version=None):
        """One row per phone token. A token that moves to another user follows it."""
        token = (token or '').strip()
        if not token or len(token) > 4096:
            raise UserError(self.env._('A notification token is required.'))
        devices = self.sudo().with_context(active_test=False)
        device = devices.search([('token', '=', token)], limit=1)
        values = {
            'user_id': user.id,
            'active': True,
            'last_seen_at': fields.Datetime.now(),
            'last_error': False,
        }
        if platform in ('android', 'ios'):
            values['platform'] = platform
        if isinstance(app_version, str):
            values['app_version'] = app_version[:40]
        if device:
            device.write(values)
        else:
            device = devices.create(dict(values, token=token))
        return device

    @api.model
    def flexi_barcode_forget(self, token):
        token = (token or '').strip()
        if token:
            self.sudo().search([('token', '=', token)]).write({'active': False})


class FlexiBarcodePushMessage(models.Model):
    _name = 'flexi.barcode.push.message'
    _description = 'Flexi Barcode phone notification'
    _order = 'id desc'

    title = fields.Char(required=True)
    body = fields.Text()
    topic = fields.Selection([
        ('deliveries', 'Delivery ready'),
        ('orders', 'Order confirmed or changed'),
        ('low_stock', 'Low stock'),
        ('admin', 'Message from Odoo'),
    ], required=True, default='admin')
    data = fields.Text(help='JSON the app uses to open the right screen.')
    user_ids = fields.Many2many('res.users', string='Recipients')
    state = fields.Selection([
        ('queued', 'Queued'),
        ('sent', 'Sent'),
        ('failed', 'Failed'),
    ], default='queued', required=True, index=True)
    sent_count = fields.Integer(readonly=True)
    error = fields.Text(readonly=True)

    # ------------------------------------------------------------------
    # Queueing
    # ------------------------------------------------------------------

    @api.model
    def flexi_barcode_recipients(self, users, topic):
        """Internal users with an active phone who want this topic."""
        devices = self.env['flexi.barcode.push.device'].sudo().search([('user_id', 'in', users.ids)])
        with_phone = devices.user_id
        return with_phone.filtered(lambda user: user.active and not user.share and user.flexi_barcode_push_wanted(topic))

    @api.model
    def flexi_barcode_queue(self, users, topic, build, data=None):
        """Queue one message per recipient language. ``build`` gets this model in
        that language and returns (title, body), so each person reads their own
        language. Texts are made by model methods so ``_`` finds the language."""
        if not self.env['flexi.barcode.push.device'].flexi_barcode_push_configured():
            return self.browse()
        recipients = self.flexi_barcode_recipients(users, topic)
        if not recipients:
            return self.browse()
        messages = self.browse()
        by_lang = {}
        for user in recipients:
            by_lang.setdefault(user.lang or 'en_US', self.env['res.users'])
            by_lang[user.lang or 'en_US'] |= user
        for lang, group in by_lang.items():
            title, body = build(self.with_context(lang=lang))
            messages |= self.sudo().create({
                'title': (title or '')[:200],
                'body': body or '',
                'topic': topic,
                'data': json.dumps(data or {}),
                'user_ids': [(6, 0, group.ids)],
            })
        self._flexi_barcode_wake_sender()
        return messages

    @api.model
    def _flexi_barcode_wake_sender(self):
        cron = self.env.ref('flexi_barcode_mobile_api.ir_cron_flexi_barcode_push', raise_if_not_found=False)
        if cron:
            cron.sudo()._trigger()

    # ------------------------------------------------------------------
    # Cron
    # ------------------------------------------------------------------

    @api.model
    def _cron_flexi_barcode_push(self):
        """Look for new work (deliveries, low stock), then send what is queued."""
        if not self.env['flexi.barcode.push.device'].flexi_barcode_push_configured():
            return
        try:
            self._flexi_barcode_detect_deliveries()
            self._flexi_barcode_detect_low_stock()
        except Exception:  # noqa: BLE001 - detection must not block sending
            _logger.exception('Flexi Barcode: notification detection failed')
        self.sudo().search([('state', '=', 'queued')], limit=50, order='id')._flexi_barcode_send()
        cutoff = fields.Datetime.now() - timedelta(days=30)
        self.sudo().search([('create_date', '<', cutoff)]).unlink()

    def _flexi_barcode_since(self):
        since = get_param(self.env, SINCE_PARAM)
        if not since:
            # The first run only starts the clock, so installing sends no backlog.
            set_param(self.env, SINCE_PARAM, fields.Datetime.to_string(fields.Datetime.now()))
            return None
        return fields.Datetime.to_datetime(since)

    @api.model
    def _flexi_barcode_detect_deliveries(self):
        since = self._flexi_barcode_since()
        if since is None:
            return
        Picking = self.env['stock.picking'].sudo()
        pickings = Picking.search([
            ('picking_type_code', '=', 'outgoing'),
            ('state', '=', 'assigned'),
            ('flexi_push_ready_sent', '=', False),
            ('write_date', '>=', since),
        ], limit=50, order='id')
        for picking in pickings:
            picking.flexi_push_ready_sent = True
            users = self.env['res.users'].sudo().search([
                ('share', '=', False),
                ('company_ids', 'in', picking.company_id.id),
            ])
            users = users.filtered(lambda user: self.env['flexi.barcode.api']._flexi_barcode_user_has_group(user, 'stock.group_stock_user') and user.flexi_barcode_app_allows('deliver'))
            partner = picking.partner_id.display_name or ''
            name = picking.name
            self.flexi_barcode_queue(
                users, 'deliveries',
                lambda model, name=name, partner=partner: model._flexi_barcode_text_delivery(name, partner),
                {'type': 'delivery', 'id': picking.id},
            )

    @api.model
    def _flexi_barcode_detect_low_stock(self):
        if 'stock.warehouse.orderpoint' not in self.env:
            return
        last = get_param(self.env, LOW_STOCK_PARAM)
        now = fields.Datetime.now()
        if last and fields.Datetime.to_datetime(last) > now - timedelta(hours=1):
            return
        set_param(self.env, LOW_STOCK_PARAM, fields.Datetime.to_string(now))
        today = fields.Date.context_today(self)
        companies = self.env['res.company'].sudo().search([])
        for company in companies:
            points = self.env['stock.warehouse.orderpoint'].sudo().search([
                ('company_id', '=', company.id),
                '|', ('flexi_push_low_sent_on', '=', False), ('flexi_push_low_sent_on', '<', today),
            ], limit=200)
            low = []
            for point in points:
                qty = point.product_id.with_company(company).with_context(location=point.location_id.id).qty_available
                if qty < point.product_min_qty:
                    low.append((point, qty))
            if not low:
                continue
            for point, _qty in low:
                point.flexi_push_low_sent_on = today
            users = self.env['res.users'].sudo().search([
                ('share', '=', False),
                ('company_ids', 'in', company.id),
            ]).filtered(lambda user: self.env['flexi.barcode.api']._flexi_barcode_user_has_group(user, 'stock.group_stock_user') and user.flexi_barcode_app_allows('stock'))
            names = [point.product_id.display_name for point, _qty in low]
            first = low[0][0].product_id
            self.flexi_barcode_queue(users, 'low_stock', lambda model, names=names: model._flexi_barcode_text_low_stock(names), {
                'type': 'low_stock',
                'id': first.id if len(low) == 1 else 0,
            })

    def _flexi_barcode_text_delivery(self, name, partner):
        return (
            self.env._('Delivery ready: %(name)s', name=name),
            partner or self.env._('Ready to pick and ship.'),
        )

    def _flexi_barcode_text_low_stock(self, names):
        if len(names) > 1:
            title = self.env._('Low stock: %(count)s products', count=len(names))
        else:
            title = self.env._('Low stock: %(name)s', name=names[0])
        return title, ', '.join(names[:4]) + (' …' if len(names) > 4 else '')

    def _flexi_barcode_text_test(self):
        return self.env._('Flexi Odoo'), self.env._('Notifications work on this phone.')

    def _flexi_barcode_text_order(self, kind, name, partner):
        if kind == 'confirmed':
            title = self.env._('Order confirmed: %(name)s', name=name)
        elif kind == 'cancelled':
            title = self.env._('Order cancelled: %(name)s', name=name)
        else:
            title = self.env._('Order changed: %(name)s', name=name)
        return title, partner or ''

    # ------------------------------------------------------------------
    # Firebase
    # ------------------------------------------------------------------

    @api.model
    def _flexi_barcode_account(self):
        text = get_param(self.env, FCM_PARAM)
        return parse_service_account(text) if text else None

    @api.model
    def _flexi_barcode_post(self, url, body, headers):
        """POST and return (status, parsed JSON or text). Kept apart so tests can replace it."""
        req = urlrequest.Request(url, data=body, headers=headers, method='POST')
        try:
            with urlrequest.urlopen(req, timeout=TIMEOUT) as response:  # noqa: S310 - fixed Google URLs
                raw = response.read().decode('utf-8', 'replace')
                status = response.status
        except urlerror.HTTPError as error:
            raw = error.read().decode('utf-8', 'replace')
            status = error.code
        try:
            return status, json.loads(raw)
        except ValueError:
            return status, raw

    @api.model
    def _flexi_barcode_access_token(self, account):
        key = account['client_email']
        with _TOKENS_LOCK:
            cached = _TOKENS.get(key)
            if cached and cached[1] > time.time() + 60:
                return cached[0]
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import padding

        token_uri = account.get('token_uri') or 'https://oauth2.googleapis.com/token'
        now = int(time.time())
        header = _b64url(json.dumps({'alg': 'RS256', 'typ': 'JWT'}))
        claims = _b64url(json.dumps({
            'iss': account['client_email'],
            'scope': FCM_SCOPE,
            'aud': token_uri,
            'iat': now,
            'exp': now + 3600,
        }))
        signing_input = '%s.%s' % (header, claims)
        private_key = serialization.load_pem_private_key(account['private_key'].encode(), password=None)
        signature = private_key.sign(signing_input.encode(), padding.PKCS1v15(), hashes.SHA256())
        assertion = '%s.%s' % (signing_input, _b64url(signature))
        status, answer = self._flexi_barcode_post(
            token_uri,
            urlparse.urlencode({
                'grant_type': 'urn:ietf:params:oauth:grant-type:jwt-bearer',
                'assertion': assertion,
            }).encode(),
            {'Content-Type': 'application/x-www-form-urlencoded'},
        )
        if status != 200 or not isinstance(answer, dict) or not answer.get('access_token'):
            raise UserError('Google refused the Firebase key (%s): %s' % (status, answer))
        with _TOKENS_LOCK:
            _TOKENS[key] = (answer['access_token'], time.time() + int(answer.get('expires_in') or 3600))
        return answer['access_token']

    def _flexi_barcode_payloads(self):
        """[(message, device, data)] for every phone of every message."""
        Device = self.env['flexi.barcode.push.device'].sudo()
        rows = []
        for message in self:
            try:
                data = json.loads(message.data or '{}')
            except ValueError:
                data = {}
            data = {str(key): str(value) for key, value in data.items()}
            data.setdefault('topic', message.topic)
            for device in Device.search([('user_id', 'in', message.user_ids.ids)]):
                rows.append((message, device, data))
        return rows

    def _flexi_barcode_finish(self, outcomes):
        """outcomes: {message: (sent, [errors])}."""
        for message in self:
            sent, errors = outcomes.get(message, (0, []))
            message.write({
                'state': 'sent' if sent or not errors else 'failed',
                'sent_count': sent,
                'error': '\n'.join(errors)[:2000] or False,
            })

    def _flexi_barcode_send(self):
        if not self:
            return
        try:
            account = self._flexi_barcode_account()
        except Exception as error:  # noqa: BLE001 - shown on the message, retried next run
            self.write({'error': str(error)[:2000]})
            return
        if account:
            self._flexi_barcode_send_direct(account)
        else:
            self._flexi_barcode_send_relay()

    def _flexi_barcode_send_relay(self):
        company = self.env['flexi.barcode.push.device']._flexi_barcode_relay_company()
        key = (company.flexi_barcode_license_key or '').strip() if company else ''
        if not key:
            return
        vendor = (company.flexi_barcode_vendor_url or 'https://crm.flexiware.tech').strip().rstrip('/')
        if not vendor.startswith('https://'):
            self.write({'error': 'The Flexi Barcode vendor URL must start with https://.'})
            return
        rows = self._flexi_barcode_payloads()
        outcomes = {message: (0, []) for message in self}
        for start in range(0, len(rows), RELAY_BATCH):
            batch = rows[start:start + RELAY_BATCH]
            body = json.dumps({
                'license_key': key,
                'database': self.env.cr.dbname,
                'messages': [
                    {'token': device.token, 'title': message.title, 'body': message.body or '', 'data': data}
                    for message, device, data in batch
                ],
            }).encode()
            try:
                status, answer = self._flexi_barcode_post(
                    vendor + RELAY_PATH, body,
                    {'Content-Type': 'application/json; charset=utf-8', 'Accept': 'application/json'},
                )
            except Exception as error:  # noqa: BLE001 - network: retried next run
                _logger.warning('Flexi Barcode: notification service unreachable: %s', error)
                self.write({'error': 'The Flexiware notification service could not be reached: %s' % error})
                return
            results = answer.get('results') if isinstance(answer, dict) else None
            if status != 200 or not isinstance(results, list):
                state = answer.get('state') if isinstance(answer, dict) else answer
                text = 'Flexiware refused the notification (%s: %s).' % (status, state)
                for message, _device, _data in batch:
                    sent, errors = outcomes[message]
                    outcomes[message] = (sent, errors + [text])
                continue
            for (message, device, _data), result in zip(batch, results):
                sent, errors = outcomes[message]
                if isinstance(result, dict) and result.get('ok'):
                    outcomes[message] = (sent + 1, errors)
                elif isinstance(result, dict) and result.get('unregistered'):
                    device.write({'active': False, 'last_error': str(result.get('error') or 'UNREGISTERED')[:250]})
                else:
                    text = str(result.get('error') if isinstance(result, dict) else result)
                    outcomes[message] = (sent, errors + [text[:300]])
        self._flexi_barcode_finish({message: (sent, list(dict.fromkeys(errors))) for message, (sent, errors) in outcomes.items()})

    def _flexi_barcode_send_direct(self, account):
        try:
            access = self._flexi_barcode_access_token(account)
        except Exception as error:  # noqa: BLE001 - shown on the message, retried next run
            _logger.warning('Flexi Barcode: Firebase sign-in failed: %s', error)
            self.write({'error': str(error)[:2000]})
            return
        url = 'https://fcm.googleapis.com/v1/projects/%s/messages:send' % account['project_id']
        headers = {'Authorization': 'Bearer %s' % access, 'Content-Type': 'application/json; charset=utf-8'}
        outcomes = {message: (0, []) for message in self}
        for message, device, data in self._flexi_barcode_payloads():
            body = {
                'message': {
                    'token': device.token,
                    'notification': {'title': message.title, 'body': message.body or ''},
                    'data': data,
                    'android': {
                        'priority': 'high',
                        'notification': {'sound': 'default'},
                    },
                    'apns': {'payload': {'aps': {'sound': 'default'}}},
                },
            }
            status, answer = self._flexi_barcode_post(url, json.dumps(body).encode(), headers)
            sent, errors = outcomes[message]
            if status == 200:
                outcomes[message] = (sent + 1, errors)
                continue
            text = json.dumps(answer) if isinstance(answer, dict) else str(answer)
            if status in (404, 410) or 'UNREGISTERED' in text or ('INVALID_ARGUMENT' in text and 'token' in text.lower()):
                device.write({'active': False, 'last_error': text[:250]})
            else:
                outcomes[message] = (sent, errors + [text[:300]])
        self._flexi_barcode_finish(outcomes)


class FlexiBarcodePushWizard(models.TransientModel):
    _name = 'flexi.barcode.push.wizard'
    _description = 'Send a Flexi Barcode app notification'

    user_ids = fields.Many2many(
        'res.users',
        string='Send to',
        help='Leave empty to send to everyone who has the app with notifications on.',
    )
    title = fields.Char(required=True)
    body = fields.Text(string='Message', required=True)

    def action_send(self):
        self.ensure_one()
        Message = self.env['flexi.barcode.push.message']
        if not self.env['flexi.barcode.push.device'].flexi_barcode_push_configured():
            raise UserError(self.env._('Enter the Flexi Barcode licence key in Settings > Flexi Barcode first.'))
        users = self.user_ids or self.env['flexi.barcode.push.device'].sudo().search([]).user_id
        title, body = self.title, self.body
        sent = Message.flexi_barcode_queue(users, 'admin', lambda model: (title, body), {'type': 'admin'})
        if not sent:
            raise UserError(self.env._('Nobody in this list has the app with notifications on.'))
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'type': 'success',
                'message': self.env._('The notification is on its way.'),
                'next': {'type': 'ir.actions.act_window_close'},
            },
        }
