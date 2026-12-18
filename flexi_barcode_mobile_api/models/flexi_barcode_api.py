# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

import inspect
import json
import re

from psycopg2 import IntegrityError

from odoo import api, fields, models
from odoo.exceptions import AccessDenied, AccessError, UserError

from .api_error import ApiError

_KEY = re.compile(r'^[A-Za-z0-9._:-]{8,80}$')
MAX_SYNC = 20


class FlexiBarcodeApi(models.AbstractModel):
    _name = 'flexi.barcode.api'
    _description = 'Flexi Barcode Mobile API'

    @api.model
    def flexi_barcode_issue_token(self, payload, correlation):
        login = payload.get('login')
        password = payload.get('password')
        if not isinstance(login, str) or not login.strip() or not isinstance(password, str) or not password:
            raise ApiError('VALIDATION_ERROR', self.env._('Login and password are required.'), 422)
        if len(login) > 128 or len(password) > 256:
            raise ApiError('VALIDATION_ERROR', self.env._('Login or password is too long.'), 422)
        device = self._flexi_barcode_device_label(payload.get('device_identifier'))
        try:
            auth_info = self._flexi_barcode_check_password(login.strip(), password)
        except AccessDenied as error:
            raise ApiError('AUTH_INVALID', self.env._('The login or password is not valid.'), 401) from error
        user = self.env['res.users'].sudo().browse(auth_info['uid'])
        self._flexi_barcode_assert_operator(user)
        company = user.company_id
        token, raw = self.env['flexi.barcode.api.token'].flexi_barcode_issue(
            user, company, device, correlation,
        )
        return token.flexi_barcode_public(raw)

    @api.model
    def _flexi_barcode_check_password(self, login, password):
        """Odoo 18 still takes the database name. Odoo 20 does not.

        Odoo 17 takes ``(db, login, password, user_agent_env)`` and returns the
        user id; it is wrapped in the same ``{'uid': ...}`` shape.
        """
        users = self.env['res.users'].sudo()
        credential = {'type': 'password', 'login': login, 'password': password}
        agent = {'interactive': False}
        parameters = inspect.signature(type(users).authenticate).parameters
        if 'login' in parameters and 'password' in parameters:
            uid = users.authenticate(self.env.cr.dbname, login, password, agent)
            if not uid:
                raise AccessDenied()
            return {'uid': uid}
        if 'db' in parameters:
            return users.authenticate(self.env.cr.dbname, credential, agent)
        return users.authenticate(credential, agent)

    @api.model
    def flexi_barcode_authenticate(self, raw):
        tokens = self.env['flexi.barcode.api.token']
        token = tokens._flexi_barcode_find(raw)
        if not token:
            revoked = tokens._flexi_barcode_find(raw, include_revoked=True)
            if revoked and revoked.revoked_at:
                raise ApiError('TOKEN_REVOKED', self.env._('This token has been revoked.'), 401)
            raise ApiError('AUTH_INVALID', self.env._('The bearer token is not valid.'), 401)
        if token.expires_at <= fields.Datetime.now():
            raise ApiError('TOKEN_EXPIRED', self.env._('This token has expired.'), 401)
        user = token.user_id
        if not user.active:
            raise ApiError('AUTH_INVALID', self.env._('The bearer token is not valid.'), 401)
        self._flexi_barcode_assert_operator(user)
        company = token.company_id
        if company not in user.company_ids:
            raise ApiError('FORBIDDEN', self.env._('This token is not valid for the current company.'), 403)
        token.sudo().write({'last_used_at': fields.Datetime.now()})
        return self.env(user=user.id, context={
            'lang': user.lang or 'en_US',
            'tz': user.tz or 'UTC',
            'allowed_company_ids': [company.id],
            'flexi_barcode_correlation_id': self.env.context.get('flexi_barcode_correlation_id'),
        })

    @api.model
    def flexi_barcode_revoke(self, raw, correlation):
        token = self.env['flexi.barcode.api.token']._flexi_barcode_find(raw)
        if not token:
            revoked = self.env['flexi.barcode.api.token']._flexi_barcode_find(raw, include_revoked=True)
            if revoked and revoked.revoked_at:
                raise ApiError('TOKEN_REVOKED', self.env._('This token has been revoked.'), 401)
            raise ApiError('AUTH_INVALID', self.env._('The bearer token is not valid.'), 401)
        token.sudo().write({'revoked_at': fields.Datetime.now()})
        self._flexi_barcode_audit_auth(token, 'revoked', correlation)
        return {'revoked': True}

    @api.model
    def flexi_barcode_rotate(self, raw, correlation):
        token = self.env['flexi.barcode.api.token']._flexi_barcode_find(raw)
        if not token:
            raise ApiError('AUTH_INVALID', self.env._('The bearer token is not valid.'), 401)
        if token.expires_at <= fields.Datetime.now():
            raise ApiError('TOKEN_EXPIRED', self.env._('This token has expired.'), 401)
        self._flexi_barcode_assert_operator(token.user_id)
        replacement, secret = self.env['flexi.barcode.api.token'].flexi_barcode_issue(
            token.user_id,
            token.company_id,
            token.device_identifier,
            correlation,
            keep=token,
        )
        token.sudo().write({'revoked_at': fields.Datetime.now()})
        self._flexi_barcode_audit_auth(token, 'rotated', correlation)
        return replacement.flexi_barcode_public(secret)

    @api.model
    def flexi_barcode_subscription_status(self):
        company = self.env.company
        company.flexi_barcode_refresh_subscription()
        state = company.flexi_barcode_effective_state()
        active = state == 'active'
        message = company.flexi_barcode_subscription_message
        if not message and not active:
            message = company.flexi_barcode_renewal_message()
        return {
            'active': active,
            'state': state,
            'date_end': fields.Date.to_string(company.flexi_barcode_subscription_date_end) or None,
            'device_limit': int(company.flexi_barcode_subscription_device_limit or 0),
            'message': message or None,
        }

    @api.model
    def flexi_barcode_products(self, limit, cursor, images=False, locations=False, query=''):
        self._flexi_barcode_assert_subscription()
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1 or limit > 50:
            raise ApiError('VALIDATION_ERROR', self.env._('limit must be an integer from 1 to 50.'), 422)
        if isinstance(cursor, bool) or not isinstance(cursor, int) or cursor < 0:
            raise ApiError('VALIDATION_ERROR', self.env._('cursor must be an integer of zero or more.'), 422)
        domain = [
            '|', ('barcode', '!=', False), ('default_code', '!=', False),
            '|', ('company_id', '=', False), ('company_id', '=', self.env.company.id),
        ]
        if isinstance(query, str) and query.strip():
            text = query.strip()
            # An iPhone reads a 12-digit UPC-A as EAN-13 with a leading 0:
            # match the barcode in both forms.
            barcodes = self.env['product.product'].flexi_barcode_variants(text)
            domain = [
                '|', '|', '|',
                ('name', 'ilike', text),
                ('barcode', 'ilike', text),
                ('barcode', 'in', barcodes),
                ('default_code', 'ilike', text),
            ] + domain
        if cursor:
            domain.append(('id', '>', cursor))
        found = self.env['product.product'].search(domain, order='id', limit=limit + 1)
        page = found[:limit]
        next_cursor = page[-1].id if len(found) > limit and page else None
        rows = []
        for product in page:
            row = self._flexi_barcode_product_payload(product)
            if images:
                row['image'] = self._flexi_barcode_image(product)
            if locations:
                row['locations'] = self._flexi_barcode_product_locations(product)
            rows.append(row)
        return {
            'limit': limit,
            'next_cursor': next_cursor,
            'products': rows,
        }

    @api.model
    def flexi_barcode_apply_scan(self, payload, correlation):
        self._flexi_barcode_assert_subscription()
        parsed = self._flexi_barcode_parse_scan(payload)
        stored = self._flexi_barcode_replay(parsed)
        if stored:
            return stored
        outcome = self._flexi_barcode_perform_scan(parsed, correlation)
        self._flexi_barcode_remember(parsed, outcome, correlation)
        return outcome

    @api.model
    def flexi_barcode_sync(self, payload, correlation):
        self._flexi_barcode_assert_subscription()
        operations = payload.get('operations')
        if not isinstance(operations, list) or not operations:
            raise ApiError('VALIDATION_ERROR', self.env._('operations must be a non-empty list.'), 422)
        if len(operations) > MAX_SYNC:
            raise ApiError(
                'VALIDATION_ERROR',
                self.env._('A sync batch accepts at most %(count)s operations.', count=MAX_SYNC),
                422,
            )
        results = []
        for operation in operations:
            key = operation.get('idempotency_key') if isinstance(operation, dict) else None
            try:
                with self.env.cr.savepoint():
                    if not isinstance(operation, dict):
                        raise ApiError('VALIDATION_ERROR', self.env._('Each operation must be an object.'), 422)
                    if operation.get('type', 'scan') != 'scan':
                        raise ApiError('VALIDATION_ERROR', self.env._('This operation type is not supported.'), 422)
                    outcome = self.flexi_barcode_apply_scan(operation, correlation)
            except ApiError as error:
                outcome = {
                    'status': error.status,
                    'replayed': False,
                    'data': error.data,
                    'error': {'code': error.code, 'message': error.message},
                }
            results.append({
                'idempotency_key': key,
                'ok': not outcome.get('error'),
                'status': outcome['status'],
                'replayed': bool(outcome.get('replayed')),
                'data': outcome.get('data'),
                'error': outcome.get('error'),
            })
        return {'operations': results}

    @api.model
    def _flexi_barcode_user_has_group(self, user, xmlid):
        """Group membership by SQL. Reading groups in the ORM hits Odoo 18 user rules."""
        group = self.env.ref(xmlid, raise_if_not_found=False)
        if not group or not user.id:
            return False
        self.env.cr.execute("""
            WITH RECURSIVE membership(gid) AS (
                SELECT gid FROM res_groups_users_rel WHERE uid = %s
                UNION
                SELECT rel.hid
                FROM membership
                JOIN res_groups_implied_rel rel ON rel.gid = membership.gid
            )
            SELECT 1 FROM membership WHERE gid = %s LIMIT 1
        """, (user.id, group.id))
        return bool(self.env.cr.fetchone())

    @api.model
    def flexi_barcode_require(self, feature):
        """Refuse a feature switched off on the user (Settings > Users > Flexi Barcode app)."""
        if not self.env.user.flexi_barcode_app_allows(feature):
            raise ApiError(
                'FEATURE_DISABLED',
                self.env._('This feature is switched off for your user in Odoo. Ask your administrator.'),
                403,
            )

    def _flexi_barcode_assert_operator(self, user):
        if self._flexi_barcode_user_has_group(user, 'flexi_barcode_core.group_barcode_user'):
            return
        raise ApiError('FORBIDDEN', self.env._('You are not allowed to use Flexi Barcode.'), 403)

    @api.model
    def _flexi_barcode_assert_subscription(self):
        company = self.env.company
        company.flexi_barcode_refresh_subscription(max_age_minutes=5)
        if company.flexi_barcode_is_subscription_active():
            return
        raise ApiError('SUBSCRIPTION_INACTIVE', company.flexi_barcode_renewal_message(), 403)

    @api.model
    def _flexi_barcode_device_label(self, value):
        if value in (None, False, ''):
            return False
        if not isinstance(value, str) or len(value.strip()) > 128:
            raise ApiError('VALIDATION_ERROR', self.env._('device_identifier is too long.'), 422)
        return value.strip()

    @api.model
    def _flexi_barcode_parse_scan(self, payload):
        if not isinstance(payload, dict):
            raise ApiError('VALIDATION_ERROR', self.env._('The request body must be a JSON object.'), 422)
        code = payload.get('code')
        if not isinstance(code, str) or not code.strip() or len(code.strip()) > 128:
            raise ApiError('VALIDATION_ERROR', self.env._('A barcode is required.'), 422)
        key = payload.get('idempotency_key')
        if not isinstance(key, str) or not _KEY.match(key):
            raise ApiError(
                'VALIDATION_ERROR',
                self.env._('An idempotency key of 8 to 80 characters is required.'),
                422,
            )
        device = self._flexi_barcode_device_label(payload.get('device_identifier')) or ''
        warehouse_id = payload.get('warehouse_id', None)
        if warehouse_id is not None and (isinstance(warehouse_id, bool) or not isinstance(warehouse_id, int)):
            raise ApiError('VALIDATION_ERROR', self.env._('warehouse_id must be an integer.'), 422)
        return {
            'code': code.strip(),
            'idempotency_key': key,
            'device_identifier': device,
            'warehouse_id': warehouse_id,
        }

    @api.model
    def _flexi_barcode_payload_hash(self, parsed):
        canonical = json.dumps({
            'code': parsed['code'],
            'device_identifier': parsed['device_identifier'],
            'warehouse_id': parsed['warehouse_id'],
        }, sort_keys=True, separators=(',', ':'))
        return self.env['flexi.barcode.api.token']._flexi_barcode_hash(canonical)

    @api.model
    def _flexi_barcode_replay(self, parsed):
        row = self.env['flexi.barcode.api.idempotency'].sudo().search([
            ('company_id', '=', self.env.company.id),
            ('user_id', '=', self.env.user.id),
            ('idempotency_key', '=', parsed['idempotency_key']),
        ], limit=1)
        if not row:
            return None
        if row.payload_hash != self._flexi_barcode_payload_hash(parsed):
            raise ApiError(
                'IDEMPOTENCY_CONFLICT',
                self.env._('This idempotency key was already used for a different scan.'),
                409,
            )
        data = json.loads(row.response_json)
        error = None
        if row.error_code:
            error = {'code': row.error_code, 'message': row.error_message}
        return {
            'status': row.http_status,
            'replayed': True,
            'data': data,
            'error': error,
        }

    @api.model
    def _flexi_barcode_perform_scan(self, parsed, correlation):
        if parsed['device_identifier']:
            device = self.env['flexi.barcode.device'].search([
                ('identifier', '=', parsed['device_identifier']),
                ('company_id', '=', self.env.company.id),
                ('active', '=', True),
            ], limit=1)
            if not device:
                raise ApiError(
                    'DEVICE_UNKNOWN',
                    self.env._('This scanner is not registered for the current company.'),
                    422,
                )
        warehouse_id = self._flexi_barcode_warehouse_id(parsed['warehouse_id'])
        try:
            event = self.env['flexi.barcode.scan.event'].with_context(
                flexi_barcode_correlation_id=correlation,
            ).register_scan(
                parsed['code'],
                device_identifier=parsed['device_identifier'] or None,
                warehouse_id=warehouse_id,
            )
        except UserError as error:
            if not self.env.company.flexi_barcode_is_subscription_active():
                raise ApiError('SUBSCRIPTION_INACTIVE', str(error), 403) from error
            raise ApiError('VALIDATION_ERROR', str(error), 422) from error
        except AccessError as error:
            raise ApiError('FORBIDDEN', self.env._('You are not allowed to scan barcodes.'), 403) from error
        product = event.product_id
        data = {
            'result': event.result,
            'matched_by': event.matched_by or None,
            'event_id': event.id,
            'product': self._flexi_barcode_product_payload(product) if product else None,
        }
        if event.result == 'unknown':
            return self._outcome(404, data, 'UNKNOWN_BARCODE', self.env._('No product matches this barcode.'))
        if event.result == 'ambiguous':
            return self._outcome(409, data, 'AMBIGUOUS_BARCODE', self.env._('This barcode matches more than one product.'))
        return self._outcome(200, data, None, None)

    @api.model
    def _flexi_barcode_warehouse_id(self, warehouse_id):
        if warehouse_id is None:
            default = self.env.company.flexi_barcode_default_warehouse_id
            return default.id or None
        try:
            warehouse = self.env['stock.warehouse'].browse(warehouse_id)
            available = warehouse.exists() and warehouse.company_id == self.env.company
        except AccessError as error:
            raise ApiError(
                'WAREHOUSE_FORBIDDEN',
                self.env._('The warehouse is not available in the current company.'),
                403,
            ) from error
        if not available:
            raise ApiError(
                'WAREHOUSE_FORBIDDEN',
                self.env._('The warehouse is not available in the current company.'),
                403,
            )
        return warehouse.id

    @api.model
    def _flexi_barcode_product_payload(self, product):
        return {
            'id': product.id,
            'name': product.display_name,
            'barcode': product.barcode or None,
            'default_code': product.default_code or None,
            'uom': product.uom_id.name,
            'qty_on_hand': product.qty_available,
            'qty_forecast': product.virtual_available,
            'list_price': product.lst_price,
        }

    @api.model
    def _outcome(self, status, data, code, message):
        error = {'code': code, 'message': message} if code else None
        return {'status': status, 'replayed': False, 'data': data, 'error': error}

    @api.model
    def _flexi_barcode_remember(self, parsed, outcome, correlation):
        error = outcome.get('error') or {}
        values = {
            'company_id': self.env.company.id,
            'user_id': self.env.user.id,
            'idempotency_key': parsed['idempotency_key'],
            'payload_hash': self._flexi_barcode_payload_hash(parsed),
            'http_status': outcome['status'],
            'error_code': error.get('code'),
            'error_message': error.get('message'),
            'response_json': json.dumps(outcome['data']),
            'correlation_id': (correlation or '')[:64] or False,
        }
        try:
            with self.env.cr.savepoint():
                self.env['flexi.barcode.api.idempotency'].sudo().create(values)
        except IntegrityError:
            stored = self._flexi_barcode_replay(parsed)
            if stored:
                outcome.clear()
                outcome.update(stored)
                return
            raise

    @api.model
    def _flexi_barcode_audit_auth(self, token, result, correlation):
        self.env['flexi.barcode.audit.log'].sudo().with_context(
            flexi_barcode_skip_license_lock=True,
        ).create({
            'name': self.env._('API token %(result)s', result=result),
            'event_type': 'api',
            'result': result,
            'company_id': token.company_id.id,
            'user_id': token.user_id.id,
            'detail': 'prefix=%s' % token.token_prefix,
            'correlation_id': (correlation or '')[:64] or False,
        })
