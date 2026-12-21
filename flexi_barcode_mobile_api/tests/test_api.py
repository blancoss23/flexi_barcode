# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

import base64
import hashlib
import inspect
import json as json_lib
import traceback
from datetime import timedelta
from unittest.mock import patch

from odoo import Command, fields
from odoo.tests import HttpCase, tagged

from odoo.addons.flexi_barcode_mobile_api.models.flexi_barcode_push import set_param
from odoo.addons.flexi_barcode_core.tests.common import (
    activate_flexi_barcode_subscription,
    flexi_barcode_groups,
)


@tagged('post_install', '-at_install')
class TestFlexiBarcodeMobileApi(HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        activate_flexi_barcode_subscription(cls.env)
        cls.env.company.flexi_barcode_duplicate_window = 0
        cls.product = cls.env['product.product'].create({
            'name': 'Flexi API Goods',
            'type': 'consu',
            'is_storable': True,
            'barcode': 'FLEXI-API',
            'lst_price': 10.0,
        })
        cls.scanner = cls.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Flexi API Scanner',
            'login': 'flexi_barcode_api_scanner',
            'password': 'scanner-pass',
            'company_id': cls.env.company.id,
            'company_ids': [Command.set([cls.env.company.id])],
            **flexi_barcode_groups(cls.env, ['flexi_barcode_core.group_barcode_user']),
        })
        cls.plain = cls.env['res.users'].with_context(no_reset_password=True).create({
            'name': 'Flexi API Plain',
            'login': 'flexi_barcode_api_plain',
            'password': 'plain-pass',
            'company_id': cls.env.company.id,
            'company_ids': [Command.set([cls.env.company.id])],
            **flexi_barcode_groups(cls.env, ['base.group_user']),
        })

    def url_open(self, url, data=None, files=None, timeout=12, headers=None, json=None, params=None, allow_redirects=True, cookies=None, method=None, head=False):
        """Odoo 20 accepts ``json`` and ``method``. Odoo 18 only posts ``data``."""
        opener = super().url_open
        accepted = inspect.signature(opener).parameters
        if 'json' in accepted:
            kwargs = {
                'data': data,
                'files': files,
                'timeout': timeout,
                'headers': headers,
                'json': json,
                'allow_redirects': allow_redirects,
            }
            if 'params' in accepted:
                kwargs['params'] = params
            if 'cookies' in accepted:
                kwargs['cookies'] = cookies
            if 'method' in accepted:
                kwargs['method'] = method
            return opener(url, **kwargs)
        if json is not None or (method and str(method).upper() == 'POST' and data is None):
            hdrs = dict(headers or {})
            hdrs.setdefault('Content-Type', 'application/json')
            body = json_lib.dumps(json if json is not None else {})
            return opener(url, data=body, files=files, timeout=timeout, headers=hdrs, allow_redirects=allow_redirects)
        if head and 'head' in accepted:
            return opener(url, data=data, files=files, timeout=timeout, headers=headers, allow_redirects=allow_redirects, head=True)
        return opener(url, data=data, files=files, timeout=timeout, headers=headers, allow_redirects=allow_redirects)

    def _issue(self, login='flexi_barcode_api_scanner', password='scanner-pass'):
        response = self.url_open('/flexi_barcode/v1/auth/token', json={
            'login': login,
            'password': password,
        })
        return response, response.json()

    def _headers(self, token, correlation=None):
        headers = {'Authorization': 'Bearer %s' % token}
        if correlation:
            headers['X-Correlation-Id'] = correlation
        return headers

    def test_token_is_stored_as_a_hash(self):
        response, body = self._issue()
        self.assertEqual(response.status_code, 200, body)
        raw = body['data']['token']
        self.env.invalidate_all()
        token = self.env['flexi.barcode.api.token'].search([
            ('token_prefix', '=', raw[:8]),
        ])
        self.assertEqual(token.token_hash, hashlib.sha256(raw.encode()).hexdigest())
        self.assertNotEqual(token.token_hash, raw)
        self.assertNotIn(raw, token.name)
        audits = self.env['flexi.barcode.audit.log'].search([
            ('event_type', '=', 'api'),
            ('user_id', '=', self.scanner.id),
        ])
        self.assertTrue(audits)
        for audit in audits:
            self.assertNotIn(raw, audit.detail or '')
            self.assertNotIn(raw, audit.name or '')
        self.assertGreater(token.expires_at, fields.Datetime.now())
        token.sudo().write({'expires_at': fields.Datetime.now() - timedelta(days=1)})
        expired = self.url_open(
            '/flexi_barcode/v1/subscription',
            headers=self._headers(raw),
            method='GET',
        )
        self.assertEqual(expired.status_code, 401)
        self.assertEqual(expired.json()['error']['code'], 'TOKEN_EXPIRED')

    def test_user_without_barcode_group_gets_no_token(self):
        response, body = self._issue('flexi_barcode_api_plain', 'plain-pass')
        self.assertEqual(response.status_code, 403, body)
        self.assertEqual(body['error']['code'], 'FORBIDDEN')
        self.env.invalidate_all()
        self.assertFalse(self.env['flexi.barcode.api.token'].search([
            ('user_id', '=', self.plain.id),
        ]))

    def test_rotate_revokes_the_previous_token(self):
        issued, body = self._issue()
        self.assertEqual(issued.status_code, 200, body)
        raw = body['data']['token']
        rotated = self.url_open(
            '/flexi_barcode/v1/auth/rotate',
            method='POST',
            headers=self._headers(raw),
        )
        rotated_body = rotated.json()
        self.assertEqual(rotated.status_code, 200, rotated_body)
        secret = rotated_body['data']['token']
        self.assertNotEqual(secret, raw)
        stale = self.url_open(
            '/flexi_barcode/v1/subscription',
            headers=self._headers(raw),
            method='GET',
        )
        self.assertEqual(stale.status_code, 401)
        self.assertEqual(stale.json()['error']['code'], 'TOKEN_REVOKED')
        current = self.url_open(
            '/flexi_barcode/v1/subscription',
            headers=self._headers(secret),
            method='GET',
        )
        self.assertEqual(current.status_code, 200, current.text)

    def test_inactive_subscription_returns_subscription_inactive(self):
        self.env.company.sudo().write({
            'flexi_barcode_subscription_state': 'expired',
            'flexi_barcode_license_key': 'secret-license-key',
        })
        issued, body = self._issue()
        self.assertEqual(issued.status_code, 200, body)
        headers = self._headers(body['data']['token'])
        status = self.url_open('/flexi_barcode/v1/subscription', headers=headers, method='GET')
        status_body = status.json()
        self.assertEqual(status.status_code, 200, status_body)
        self.assertFalse(status_body['data']['active'])
        self.assertEqual(status_body['data']['state'], 'expired')
        self.assertNotIn('secret-license-key', status.text)
        scan = self.url_open('/flexi_barcode/v1/scans', json={
            'code': 'FLEXI-API',
            'idempotency_key': 'inactive-scan-1',
            'price': 1,
            'quantity': 5,
        }, headers=headers)
        scan_body = scan.json()
        self.assertEqual(scan.status_code, 403, scan_body)
        self.assertEqual(scan_body['error']['code'], 'SUBSCRIPTION_INACTIVE')
        self.env.invalidate_all()
        self.assertFalse(self.env['flexi.barcode.scan.event'].search([
            ('barcode', '=', 'FLEXI-API'),
        ]))

    def test_scan_ignores_client_price_quantity_and_company(self):
        other = self.env['res.company'].create({'name': 'API Client Company'})
        issued, body = self._issue()
        headers = self._headers(body['data']['token'], correlation='api-corr-12345')
        response = self.url_open('/flexi_barcode/v1/scans', json={
            'code': 'FLEXI-API',
            'idempotency_key': 'scan-price-1',
            'price': 1.25,
            'quantity': 999,
            'company_id': other.id,
        }, headers=headers)
        payload = response.json()
        self.assertEqual(response.status_code, 200, payload)
        self.assertEqual(response.headers['X-Correlation-Id'], 'api-corr-12345')
        self.assertEqual(payload['correlation_id'], 'api-corr-12345')
        product = payload['data']['product']
        self.assertEqual(product['id'], self.product.id)
        self.assertAlmostEqual(product['list_price'], 10.0, places=2)
        self.assertAlmostEqual(product['qty_on_hand'], 0.0, places=2)
        self.assertAlmostEqual(product['qty_forecast'], 0.0, places=2)
        self.assertNotIn('1.25', response.text)
        self.env.invalidate_all()
        self.assertEqual(self.product.qty_available, 0.0)
        audit = self.env['flexi.barcode.audit.log'].search([
            ('correlation_id', '=', 'api-corr-12345'),
            ('event_type', '=', 'scan'),
        ])
        self.assertTrue(audit)

    def test_repeated_idempotency_key_does_not_scan_again(self):
        issued, body = self._issue()
        headers = self._headers(body['data']['token'])
        first = self.url_open('/flexi_barcode/v1/scans', json={
            'code': 'FLEXI-API',
            'idempotency_key': 'same-key-0001',
        }, headers=headers).json()
        second = self.url_open('/flexi_barcode/v1/scans', json={
            'code': 'FLEXI-API',
            'idempotency_key': 'same-key-0001',
            'price': 4,
            'quantity': 8,
        }, headers=headers)
        second_body = second.json()
        self.assertEqual(second.status_code, 200, second_body)
        self.assertTrue(second_body['replayed'])
        self.assertEqual(second_body['data']['event_id'], first['data']['event_id'])
        conflict = self.url_open('/flexi_barcode/v1/scans', json={
            'code': 'OTHER-CODE',
            'idempotency_key': 'same-key-0001',
        }, headers=headers)
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(conflict.json()['error']['code'], 'IDEMPOTENCY_CONFLICT')
        self.env.invalidate_all()
        self.assertEqual(self.env['flexi.barcode.scan.event'].search_count([
            ('barcode', '=', 'FLEXI-API'),
            ('user_id', '=', self.scanner.id),
        ]), 1)

    def test_sync_keeps_a_successful_scan_when_another_code_is_unknown(self):
        issued, body = self._issue()
        headers = self._headers(body['data']['token'])
        response = self.url_open('/flexi_barcode/v1/sync', json={
            'company_id': 999999,
            'operations': [
                {
                    'type': 'scan',
                    'code': 'FLEXI-API',
                    'idempotency_key': 'sync-known-01',
                    'quantity': 99,
                    'price': 3,
                },
                {
                    'type': 'scan',
                    'code': 'MISSING-API',
                    'idempotency_key': 'sync-missing1',
                },
            ],
        }, headers=headers)
        payload = response.json()
        self.assertEqual(response.status_code, 200, payload)
        known, missing = payload['data']['operations']
        self.assertTrue(known['ok'])
        self.assertAlmostEqual(known['data']['product']['qty_on_hand'], 0.0, places=2)
        self.assertFalse(missing['ok'])
        self.assertEqual(missing['error']['code'], 'UNKNOWN_BARCODE')
        self.env.invalidate_all()
        self.assertEqual(self.product.qty_available, 0.0)
        self.assertTrue(self.env['flexi.barcode.scan.event'].search([
            ('barcode', '=', 'FLEXI-API'),
            ('result', '=', 'found'),
        ]))
        self.assertTrue(self.env['flexi.barcode.scan.event'].search([
            ('barcode', '=', 'MISSING-API'),
            ('result', '=', 'unknown'),
        ]))

    def test_product_page_is_capped(self):
        for index in range(3):
            self.env['product.product'].create({
                'name': 'Flexi Page %s' % index,
                'type': 'consu',
                'barcode': 'FLEXI-PAGE-%s' % index,
            })
        issued, body = self._issue()
        headers = self._headers(body['data']['token'])
        page = self.url_open('/flexi_barcode/v1/products?limit=2', headers=headers, method='GET')
        payload = page.json()
        self.assertEqual(page.status_code, 200, payload)
        self.assertEqual(len(payload['data']['products']), 2)
        self.assertTrue(payload['data']['next_cursor'])
        follow = self.url_open(
            '/flexi_barcode/v1/products?limit=2&cursor=%s' % payload['data']['next_cursor'],
            headers=headers,
            method='GET',
        )
        follow_body = follow.json()
        self.assertEqual(follow.status_code, 200, follow_body)
        self.assertTrue(all(
            item['id'] > payload['data']['next_cursor']
            for item in follow_body['data']['products']
        ))
        rejected = self.url_open('/flexi_barcode/v1/products?limit=51', headers=headers, method='GET')
        self.assertEqual(rejected.status_code, 422)
        self.assertEqual(rejected.json()['error']['code'], 'VALIDATION_ERROR')

    def test_product_search_finds_upc_a_scanned_with_a_leading_zero(self):
        product = self.env['product.product'].create({
            'name': 'Flexi UPC Cream',
            'type': 'consu',
            'barcode': '725272730706',
        })
        issued, body = self._issue()
        headers = self._headers(body['data']['token'])
        for code in ('0725272730706', '725272730706'):
            page = self.url_open('/flexi_barcode/v1/products?limit=50&q=%s' % code, headers=headers, method='GET')
            payload = page.json()
            self.assertEqual(page.status_code, 200, payload)
            self.assertIn(product.id, [item['id'] for item in payload['data']['products']], code)

    def test_oversized_body_is_rejected(self):
        issued, body = self._issue()
        response = self.url_open(
            '/flexi_barcode/v1/scans',
            data=b'{' + (b'x' * 40000),
            headers={
                **self._headers(body['data']['token']),
                'Content-Type': 'application/json',
            },
        )
        payload = response.json()
        self.assertEqual(response.status_code, 413, payload)
        self.assertEqual(payload['error']['code'], 'PAYLOAD_TOO_LARGE')
        self.env.invalidate_all()
        self.assertFalse(self.env['flexi.barcode.scan.event'].search([
            ('user_id', '=', self.scanner.id),
        ]))

    def test_missing_token_and_unknown_warehouse(self):
        bare = self.url_open('/flexi_barcode/v1/subscription', method='GET')
        self.assertEqual(bare.status_code, 401)
        self.assertEqual(bare.json()['error']['code'], 'AUTH_REQUIRED')
        unknown = self.url_open(
            '/flexi_barcode/v1/subscription',
            headers={'Authorization': 'Bearer not-a-real-token-value'},
            method='GET',
        )
        self.assertEqual(unknown.status_code, 401)
        self.assertEqual(unknown.json()['error']['code'], 'AUTH_INVALID')
        other = self.env['res.company'].create({'name': 'API Warehouse Co'})
        warehouse = self.env['stock.warehouse'].with_company(other).create({
            'name': 'API Other Warehouse',
            'code': 'AOW',
            'company_id': other.id,
        })
        issued, body = self._issue()
        response = self.url_open('/flexi_barcode/v1/scans', json={
            'code': 'FLEXI-API',
            'idempotency_key': 'warehouse-key1',
            'warehouse_id': warehouse.id,
        }, headers=self._headers(body['data']['token']))
        payload = response.json()
        self.assertEqual(response.status_code, 403, payload)
        self.assertEqual(payload['error']['code'], 'WAREHOUSE_FORBIDDEN')
        self.env.invalidate_all()
        self.assertFalse(self.env['flexi.barcode.scan.event'].search([
            ('barcode', '=', 'FLEXI-API'),
            ('user_id', '=', self.scanner.id),
        ]))

    def test_home_sums_confirmed_sales_and_ignores_drafts(self):
        partner = self.env['res.partner'].create({'name': 'Flexi Buyer'})
        self.env['sale.order'].create({
            'partner_id': partner.id,
            'order_line': [Command.create({
                'product_id': self.product.id,
                'product_uom_qty': 9,
            })],
        })
        confirmed = self.env['sale.order'].create({
            'partner_id': partner.id,
            'order_line': [Command.create({
                'product_id': self.product.id,
                'product_uom_qty': 2,
            })],
        })
        confirmed.action_confirm()
        issued, body = self._issue()
        self.assertEqual(issued.status_code, 200, body)
        response = self.url_open(
            '/flexi_barcode/v1/home',
            headers=self._headers(body['data']['token']),
            method='GET',
        )
        payload = response.json()
        self.assertEqual(response.status_code, 200, payload)
        data = payload['data']
        self.assertAlmostEqual(data['sales_today'], confirmed.amount_total, places=2)
        self.assertAlmostEqual(data['sales_week'], confirmed.amount_total, places=2)
        self.assertIsNone(data['sales_week_change'])
        self.assertEqual(len(data['series']), 7)
        self.assertEqual(data['recent_sales'][0]['name'], confirmed.name)
        self.assertNotIn('license_key', data)

    def test_receipt_scan_records_the_product_on_the_session(self):
        issued, body = self._issue()
        headers = self._headers(body['data']['token'])
        started = self.url_open(
            '/flexi_barcode/v1/operations',
            json={'operation': 'receipt'},
            headers=headers,
        )
        started_body = started.json()
        self.assertEqual(started.status_code, 200, started_body)
        scanned = self.url_open(
            '/flexi_barcode/v1/operations/%s/scan' % started_body['data']['id'],
            json={'code': 'FLEXI-API'},
            headers=headers,
        )
        scanned_body = scanned.json()
        self.assertEqual(scanned.status_code, 200, scanned_body)
        line = scanned_body['data']['lines'][0]
        self.assertEqual(line['product'], self.product.display_name)
        self.assertEqual(line['counted_qty'], 1)
        self.assertEqual(scanned_body['data']['state'], 'counting')
        self.assertIn('image', line)

    def test_sale_opens_with_quotation_fields(self):
        partner = self.env['res.partner'].create({'name': 'Flexi Buyer'})
        pricelist = self.env['product.pricelist'].search([
            '|', ('company_id', '=', False), ('company_id', '=', self.env.company.id),
        ], limit=1) or self.env['product.pricelist'].create({'name': 'Flexi Public'})
        order = self.env['sale.order'].create({
            'partner_id': partner.id,
            'client_order_ref': 'PO-9',
            'order_line': [Command.create({
                'product_id': self.product.id,
                'product_uom_qty': 2,
            })],
        })
        order.pricelist_id = pricelist
        issued, body = self._issue()
        headers = self._headers(body['data']['token'])
        response = self.url_open('/flexi_barcode/v1/sales/%s' % order.id, headers=headers, method='GET')
        payload = response.json()
        self.assertEqual(response.status_code, 200, payload)
        data = payload['data']
        self.assertEqual(data['partner'], 'Flexi Buyer')
        self.assertEqual(data['reference'], 'PO-9')
        self.assertEqual(data['pricelist'], pricelist.display_name)
        self.assertEqual(data['lines'][0]['product'], self.product.display_name)
        self.assertEqual(data['lines'][0]['qty'], 2)
        self.assertAlmostEqual(data['amount'], order.amount_total, places=2)

    def test_new_quotation_ignores_a_client_price(self):
        partner = self.env['res.partner'].create({'name': 'Flexi Buyer'})
        issued, body = self._issue()
        response = self.url_open('/flexi_barcode/v1/sales', json={
            'partner_id': partner.id,
            'client_order_ref': 'PO-1',
            'note': 'Rush',
            'amount': 999,
            'price': 1,
        }, headers=self._headers(body['data']['token']))
        payload = response.json()
        self.assertEqual(response.status_code, 200, payload)
        order = self.env['sale.order'].browse(payload['data']['id'])
        self.assertEqual(order.partner_id, partner)
        self.assertEqual(order.client_order_ref, 'PO-1')
        self.assertEqual(order.state, 'draft')
        self.assertFalse(order.order_line)
        self.assertEqual(order.amount_total, 0)

    def test_price_check_returns_the_pricelist_price(self):
        pricelist = self.env['product.pricelist'].create({
            'name': 'Flexi Shop List',
            'item_ids': [Command.create({
                'applied_on': '1_product',
                'product_tmpl_id': self.product.product_tmpl_id.id,
                'compute_price': 'fixed',
                'fixed_price': 7.5,
            })],
        })
        issued, body = self._issue()
        response = self.url_open('/flexi_barcode/v1/price/check', json={
            'code': 'FLEXI-API',
        }, headers=self._headers(body['data']['token']))
        payload = response.json()
        self.assertEqual(response.status_code, 200, payload)
        prices = {item['id']: item['price'] for item in payload['data']['pricelists']}
        self.assertEqual(payload['data']['list_price'], 10)
        self.assertEqual(prices[pricelist.id], 7.5)

    def test_product_image_is_base64_the_phone_can_show(self):
        png = 'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=='
        self.product.image_1920 = png
        issued, body = self._issue()
        response = self.url_open('/flexi_barcode/v1/price/check', json={
            'code': 'FLEXI-API',
        }, headers=self._headers(body['data']['token']))
        payload = response.json()
        self.assertEqual(response.status_code, 200, payload)
        image = payload['data']['image']
        self.assertTrue(image)
        self.assertTrue(base64.b64decode(image).startswith(b'\x89PNG'))

    def test_pos_payment_posts_on_the_odoo_session(self):
        self.product.available_in_pos = True
        config = self.env['pos.config'].create({'name': 'Flexi Mobile Shop'})
        session = self.env['pos.session'].create({
            'config_id': config.id,
            'user_id': self.env.user.id,
        })
        (getattr(session, 'set_opening_control', None) or session.set_cashbox_pos)(0, '')
        method = config.payment_method_ids[:1]
        issued, body = self._issue()
        response = self.url_open('/flexi_barcode/v1/pos/orders', json={
            'payment_method_id': method.id,
            'lines': [{'product_id': self.product.id, 'qty': 2}],
            'price': 1,
        }, headers=self._headers(body['data']['token']))
        payload = response.json()
        self.assertEqual(response.status_code, 200, payload)
        order = self.env['pos.order'].browse(payload['data']['id'])
        self.assertEqual(order.state, 'paid')
        self.assertEqual(order.session_id, session)
        self.assertAlmostEqual(order.lines.price_unit, 10)
        self.assertAlmostEqual(order.amount_total, order.lines.price_subtotal_incl)

    def _open_shop(self, **values):
        self.product.available_in_pos = True
        config = self.env['pos.config'].create({'name': 'Flexi Mobile Shop', **values})
        session = self.env['pos.session'].create({
            'config_id': config.id,
            'user_id': self.env.user.id,
        })
        (getattr(session, 'set_opening_control', None) or session.set_cashbox_pos)(0, '')
        return config, session

    def test_pos_price_discount_and_customer_follow_the_register(self):
        config, session = self._open_shop()
        base = self.env['product.pricelist'].create({'name': 'Flexi POS Base'})
        pricelist = self.env['product.pricelist'].create({
            'name': 'Flexi POS List',
            'item_ids': [Command.create({
                'applied_on': '1_product',
                'product_tmpl_id': self.product.product_tmpl_id.id,
                'compute_price': 'fixed',
                'fixed_price': 6,
            })],
        })
        config.write({
            'use_pricelist': True,
            'pricelist_id': base.id,
            'available_pricelist_ids': [Command.set([base.id, pricelist.id])],
        })
        partner = self.env['res.partner'].create({'name': 'Flexi POS Buyer'})
        # Odoo 18+ stores the company pricelist in specific_property_product_pricelist.
        pricelist_field = (
            'specific_property_product_pricelist'
            if 'specific_property_product_pricelist' in partner._fields
            else 'property_product_pricelist'
        )
        partner.with_company(self.env.company)[pricelist_field] = pricelist
        issued, body = self._issue()
        headers = self._headers(body['data']['token'])
        response = self.url_open('/flexi_barcode/v1/pos/orders', json={
            'payment_method_id': config.payment_method_ids[:1].id,
            'partner_id': partner.id,
            'lines': [{'product_id': self.product.id, 'qty': 2, 'discount': 10}],
        }, headers=headers)
        payload = response.json()
        self.assertEqual(response.status_code, 200, payload)
        order = self.env['pos.order'].browse(payload['data']['id'])
        self.assertEqual(order.partner_id, partner)
        self.assertEqual(order.pricelist_id, pricelist)
        self.assertAlmostEqual(order.lines.price_unit, 6)
        self.assertAlmostEqual(order.lines.discount, 10)
        self.assertEqual(order.session_id, session)
        self.assertEqual(payload['data']['partner'], 'Flexi POS Buyer')

    def test_pos_manager_restriction_blocks_a_changed_price(self):
        config, _session = self._open_shop(restrict_price_control=True, manual_discount=False)
        issued, body = self._issue()
        headers = self._headers(body['data']['token'])
        changed = self.url_open('/flexi_barcode/v1/pos/orders', json={
            'payment_method_id': config.payment_method_ids[:1].id,
            'lines': [{'product_id': self.product.id, 'qty': 1, 'price_unit': 4}],
        }, headers=headers)
        self.assertEqual(changed.status_code, 403, changed.json())
        self.assertEqual(changed.json()['error']['code'], 'FORBIDDEN')
        discounted = self.url_open('/flexi_barcode/v1/pos/orders', json={
            'payment_method_id': config.payment_method_ids[:1].id,
            'lines': [{'product_id': self.product.id, 'qty': 1, 'discount': 5}],
        }, headers=headers)
        self.assertEqual(discounted.status_code, 422, discounted.json())

    def test_pos_customer_can_be_created_and_the_session_closes(self):
        config, session = self._open_shop()
        issued, body = self._issue()
        headers = self._headers(body['data']['token'])
        created = self.url_open('/flexi_barcode/v1/pos/customers', json={
            'name': 'Flexi Walk In',
            'phone': '0500000000',
            'email': 'walkin@example.com',
        }, headers=headers)
        created_body = created.json()
        self.assertEqual(created.status_code, 200, created_body)
        partner = self.env['res.partner'].browse(created_body['data']['id'])
        self.assertEqual(partner.name, 'Flexi Walk In')
        self.assertEqual(partner.company_id, self.env.company)
        paid = self.url_open('/flexi_barcode/v1/pos/orders', json={
            'payment_method_id': config.payment_method_ids[:1].id,
            'partner_id': partner.id,
            'lines': [{'product_id': self.product.id, 'qty': 1, 'price_unit': 8}],
        }, headers=headers)
        self.assertEqual(paid.status_code, 200, paid.json())
        self.assertAlmostEqual(self.env['pos.order'].browse(paid.json()['data']['id']).lines.price_unit, 8)
        closed = self.url_open('/flexi_barcode/v1/pos/session/close', json={'confirm': True}, headers=headers)
        closed_body = closed.json()
        self.assertEqual(closed.status_code, 200, closed_body)
        self.assertTrue(closed_body['data']['closed'])
        self.assertEqual(session.state, 'closed')
        report = closed_body['data']['report']
        self.assertEqual(report['format'], 'html')
        self.assertIn('Z Report', report['content'])
        self.assertIn('pos-receipt', report['content'])
        moves = session.sale_move_ids if 'sale_move_ids' in session._fields else session.move_id
        self.assertTrue(moves)
        self.assertEqual(set(moves.mapped('state')), {'posted'})
        # Odoo 18+ marks the receivable lines as payment terms; Odoo 17 does not.
        terms = moves.line_ids.filtered(lambda line: line.display_type == 'payment_term') or moves.line_ids.filtered(
            lambda line: line.account_id.account_type == 'asset_receivable'
        )
        self.assertTrue(terms)
        self.assertTrue(all(line.reconciled for line in terms))

    def test_customer_account_payment_closes_without_an_empty_accounting_line(self):
        # Odoo 17 computes ``type`` from the journal (no journal: customer
        # account) and cannot search it; Odoo 18+ stores it.
        method = self.env['pos.payment.method'].search([
            ('company_id', '=', self.env.company.id),
        ]).filtered(lambda item: item.type == 'pay_later')[:1]
        if not method:
            values = {'name': 'Flexi Customer Account', 'company_id': self.env.company.id}
            if self.env['pos.payment.method']._fields['type'].store:
                values['type'] = 'pay_later'
            method = self.env['pos.payment.method'].create(values)
        config, session = self._open_shop(payment_method_ids=[Command.set([method.id])])
        partner = self.env['res.partner'].create({'name': 'Flexi Account Buyer'})
        issued, body = self._issue()
        headers = self._headers(body['data']['token'])
        paid = self.url_open('/flexi_barcode/v1/pos/orders', json={
            'payment_method_id': method.id,
            'partner_id': partner.id,
            'lines': [{'product_id': self.product.id, 'qty': 1}],
        }, headers=headers)
        self.assertEqual(paid.status_code, 200, paid.json())
        if 'is_singly_invoiced' in self.env['pos.order']._fields:
            stack = ''

            class _Rollback(Exception):
                pass

            # Try Odoo's own close and always roll it back, so the API close
            # below starts from the same open session.
            try:
                with self.env.cr.savepoint():
                    try:
                        session.close_session_from_ui({})
                    except IndexError:
                        stack = traceback.format_exc()
                    raise _Rollback()
            except _Rollback:
                pass
            self.env.invalidate_all()
            # Older Odoo 20 builds fail here (the reason the API invoices first);
            # current 20.0 closes. Either way the API close below must succeed.
            if stack:
                self.assertIn('tuple index out of range', stack)
                self.assertIn('pos_session.py', stack)
                self.assertIn('payment_lines', stack)
        closed = self.url_open('/flexi_barcode/v1/pos/session/close', json={'confirm': True}, headers=headers)
        closed_body = closed.json()
        self.assertEqual(closed.status_code, 200, closed_body)
        self.assertNotIn('tuple index', closed_body.get('error', {}).get('message', ''))
        self.assertEqual(session.state, 'closed')
        order = self.env['pos.order'].browse(paid.json()['data']['id'])
        if 'is_singly_invoiced' in order._fields:
            self.assertTrue(order.is_singly_invoiced)
        else:
            self.assertTrue(order.account_move)

    def test_scan_opens_a_transfer_and_a_product_shows_its_shelf(self):
        issued, body = self._issue()
        headers = self._headers(body['data']['token'])
        started = self.url_open('/flexi_barcode/v1/operations', json={'operation': 'receipt'}, headers=headers)
        started_body = started.json()
        self.assertEqual(started.status_code, 200, started_body)
        picking_name = started_body['data']['picking']
        self.assertTrue(picking_name)
        opened = self.url_open('/flexi_barcode/v1/lookup', json={'code': picking_name}, headers=headers)
        opened_body = opened.json()
        self.assertEqual(opened.status_code, 200, opened_body)
        self.assertEqual(opened_body['data']['kind'], 'operation')
        self.assertEqual(opened_body['data']['session']['id'], started_body['data']['id'])
        product = self.url_open('/flexi_barcode/v1/lookup', json={'code': 'FLEXI-API'}, headers=headers)
        product_body = product.json()
        self.assertEqual(product.status_code, 200, product_body)
        self.assertEqual(product_body['data']['kind'], 'product')
        locations = product_body['data']['product']['locations']
        self.assertTrue(locations)
        self.assertTrue(locations[0]['shelf'])
        self.assertIn('location', locations[0])

    def test_edited_receipt_quantity_is_the_demand_and_can_be_printed(self):
        issued, body = self._issue()
        headers = self._headers(body['data']['token'])
        started = self.url_open('/flexi_barcode/v1/operations', json={'operation': 'receipt'}, headers=headers)
        session_id = started.json()['data']['id']
        scanned = self.url_open(
            '/flexi_barcode/v1/operations/%s/scan' % session_id,
            json={'code': 'FLEXI-API'},
            headers=headers,
        )
        scanned_body = scanned.json()
        self.assertEqual(scanned.status_code, 200, scanned_body)
        line_id = scanned_body['data']['lines'][0]['id']
        edited = self.url_open(
            '/flexi_barcode/v1/operations/%s/lines/%s' % (session_id, line_id),
            json={'counted_qty': 4},
            headers=headers,
        )
        edited_body = edited.json()
        self.assertEqual(edited.status_code, 200, edited_body)
        self.assertEqual(edited_body['data']['lines'][0]['counted_qty'], 4)
        self.assertEqual(edited_body['data']['lines'][0]['expected_qty'], 4)
        self.assertFalse(edited_body['data']['lines'][0]['discrepancy'])
        self.assertIn('places', edited_body['data']['lines'][0])
        self.assertIn('qty_on_hand', edited_body['data']['lines'][0])
        printed = self.url_open(
            '/flexi_barcode/v1/operations/%s/print' % session_id,
            headers=headers,
            method='GET',
        )
        printed_body = printed.json()
        self.assertEqual(printed.status_code, 200, printed_body)
        document = printed_body['data']
        self.assertIn(document['format'], ('pdf', 'html'))
        self.assertIn(edited_body['data']['picking'].replace('/', '-'), document['filename'])
        payload = base64.b64decode(document['content']) if document['format'] == 'pdf' else document['content'].encode()
        self.assertTrue(payload)
        if document['format'] == 'html':
            self.assertIn('<body', document['content'].lower())
            self.assertNotIn('/web/assets', document['content'])

    def test_count_without_a_transfer_can_be_printed(self):
        issued, body = self._issue()
        headers = self._headers(body['data']['token'])
        started = self.url_open('/flexi_barcode/v1/operations', json={'operation': 'count'}, headers=headers)
        started_body = started.json()
        self.assertEqual(started.status_code, 200, started_body)
        printed = self.url_open(
            '/flexi_barcode/v1/operations/%s/print' % started_body['data']['id'],
            headers=headers,
            method='GET',
        )
        printed_body = printed.json()
        self.assertEqual(printed.status_code, 200, printed_body)
        self.assertIn('<body', printed_body['data']['content'].lower())

    def test_label_print_uses_the_odoo_label_pdf(self):
        if 'flexi.barcode.label.template' not in self.env:
            self.skipTest('Labels are not installed.')
        self.env['flexi.barcode.label.template'].create({
            'name': 'Flexi API Labels',
            'company_id': self.env.company.id,
            'width_mm': 50,
            'height_mm': 30,
            'margin_mm': 2,
            'copies': 1,
            'batch_qty': 1,
            'dpi': 203,
            'show_price': False,
        })
        _issued, body = self._issue()
        printed = self.url_open(
            '/flexi_barcode/v1/labels/print',
            json={'code': self.product.barcode},
            headers=self._headers(body['data']['token']),
        )
        printed_body = printed.json()
        self.assertEqual(printed.status_code, 200, printed_body)
        self.assertEqual(printed_body['data']['format'], 'pdf')
        payload = base64.b64decode(printed_body['data']['content'])
        self.assertTrue(payload.startswith(b'%PDF'))

    def test_sale_and_pos_print_use_the_odoo_documents(self):
        partner = self.env['res.partner'].create({'name': 'Flexi Print Buyer'})
        order = self.env['sale.order'].create({
            'partner_id': partner.id,
            'order_line': [Command.create({'product_id': self.product.id, 'product_uom_qty': 1})],
        })
        issued, body = self._issue()
        headers = self._headers(body['data']['token'])
        printed = self.url_open('/flexi_barcode/v1/sales/%s/print' % order.id, headers=headers, method='GET')
        printed_body = printed.json()
        self.assertEqual(printed.status_code, 200, printed_body)
        content = printed_body['data']['content']
        if printed_body['data']['format'] == 'pdf':
            content = base64.b64decode(content).decode('latin1')
        self.assertIn(order.name, content)
        config, _session = self._open_shop()
        paid = self.url_open('/flexi_barcode/v1/pos/orders', json={
            'payment_method_id': config.payment_method_ids[:1].id,
            'lines': [{'product_id': self.product.id, 'qty': 1}],
        }, headers=headers)
        self.assertEqual(paid.status_code, 200, paid.json())
        receipt = self.url_open(
            '/flexi_barcode/v1/pos/orders/%s/print' % paid.json()['data']['id'],
            headers=headers,
            method='GET',
        )
        receipt_body = receipt.json()
        self.assertEqual(receipt.status_code, 200, receipt_body)
        if receipt_body['data']['format'] == 'png':
            # Odoo's own receipt image (wkhtmltoimage available on this server).
            self.assertTrue(base64.b64decode(receipt_body['data']['content']).startswith(b'\x89PNG'))
        else:
            self.assertEqual(receipt_body['data']['format'], 'html')
            self.assertIn('id="pos-receipt"', receipt_body['data']['content'])
            self.assertIn('Ticket', receipt_body['data']['content'])
            self.assertIn('<body', receipt_body['data']['content'].lower())
        invoice = self.url_open(
            '/flexi_barcode/v1/pos/orders/%s/invoice' % paid.json()['data']['id'],
            headers=headers,
            method='GET',
        )
        self.assertEqual(invoice.status_code, 422, invoice.json())
        self.assertEqual(invoice.json()['error']['code'], 'NOT_INVOICED')
        order = self.env['pos.order'].browse(paid.json()['data']['id'])
        self.assertEqual(order.session_id, _session)
        self.assertEqual(order.config_id, config)
        self.assertEqual(order.state, 'paid')
        self.assertEqual(config.current_session_id, _session)

    def test_payment_joins_the_session_already_open_in_odoo(self):
        self.product.available_in_pos = True
        config = self.env['pos.config'].create({'name': 'Flexi Web Shop'})
        session = self.env['pos.session'].create({
            'config_id': config.id,
            'user_id': self.env.user.id,
        })
        # Odoo 17 opens a session without cash control at creation.
        self.assertIn(session.state, ('opening_control', 'opened'))
        issued, body = self._issue()
        paid = self.url_open('/flexi_barcode/v1/pos/orders', json={
            'payment_method_id': config.payment_method_ids[:1].id,
            'lines': [{'product_id': self.product.id, 'qty': 1}],
        }, headers=self._headers(body['data']['token']))
        paid_body = paid.json()
        self.assertEqual(paid.status_code, 200, paid_body)
        order = self.env['pos.order'].browse(paid_body['data']['id'])
        self.assertEqual(order.session_id, session)
        self.assertEqual(order.config_id, config)
        self.assertEqual(order.state, 'paid')
        self.assertEqual(session.state, 'opened')
        self.assertEqual(config.current_session_id, session)
        self.assertEqual(self.env['pos.session'].search_count([
            ('config_id', '=', config.id),
            ('state', '!=', 'closed'),
        ]), 1)

    def test_internal_transfer_needs_two_different_locations(self):
        warehouse = self.env['stock.warehouse'].search([('company_id', '=', self.env.company.id)], limit=1)
        shelf = self.env['stock.location'].create({
            'name': 'Flexi Shelf',
            'location_id': warehouse.lot_stock_id.id,
            'usage': 'internal',
        })
        issued, body = self._issue()
        headers = self._headers(body['data']['token'])
        missing = self.url_open('/flexi_barcode/v1/operations', json={'operation': 'internal'}, headers=headers)
        self.assertEqual(missing.status_code, 422, missing.json())
        opened = self.url_open('/flexi_barcode/v1/operations', json={
            'operation': 'internal',
            'location_id': warehouse.lot_stock_id.id,
            'location_dest_id': shelf.id,
        }, headers=headers)
        opened_body = opened.json()
        self.assertEqual(opened.status_code, 200, opened_body)
        self.assertTrue(opened_body['data']['picking'])
        self.assertIn('Flexi Shelf', opened_body['data']['destination'])
        session = self.env['flexi.barcode.stock.session'].browse(opened_body['data']['id'])
        self.assertEqual(session.picking_id.location_id, warehouse.lot_stock_id)
        self.assertEqual(session.picking_id.location_dest_id, shelf)
        scanned = self.url_open(
            '/flexi_barcode/v1/operations/%s/scan' % session.id,
            json={'code': self.product.barcode},
            headers=headers,
        )
        self.assertEqual(scanned.status_code, 200, scanned.json())
        move = session.picking_id.move_ids[:1]
        self.assertEqual(move.location_id, warehouse.lot_stock_id)
        self.assertEqual(move.location_dest_id, shelf)
        other = self.env['stock.warehouse'].create({'name': 'Flexi Second', 'code': 'FS2', 'company_id': self.env.company.id})
        listed = self.url_open('/flexi_barcode/v1/locations', headers=headers, method='GET')
        self.assertEqual(listed.status_code, 200, listed.json())
        names = [row['warehouse'] for row in listed.json()['data']['locations']]
        self.assertIn(other.display_name, names)
        between = self.url_open('/flexi_barcode/v1/operations', json={
            'operation': 'internal',
            'location_id': warehouse.lot_stock_id.id,
            'location_dest_id': other.lot_stock_id.id,
        }, headers=headers)
        between_body = between.json()
        self.assertEqual(between.status_code, 200, between_body)
        moved = self.env['flexi.barcode.stock.session'].browse(between_body['data']['id'])
        self.assertEqual(moved.picking_id.location_dest_id, other.lot_stock_id)

    def test_location_shows_its_stock_and_counts_only_that_shelf(self):
        warehouse = self.env['stock.warehouse'].search([('company_id', '=', self.env.company.id)], limit=1)
        shelf = self.env['stock.location'].create({
            'name': 'Flexi Count Shelf',
            'location_id': warehouse.lot_stock_id.id,
            'usage': 'internal',
        })
        self.env['stock.quant']._update_available_quantity(self.product, shelf, 4)
        issued, body = self._issue()
        headers = self._headers(body['data']['token'])
        listed = self.url_open('/flexi_barcode/v1/locations/%s' % shelf.id, headers=headers, method='GET')
        listed_body = listed.json()
        self.assertEqual(listed.status_code, 200, listed_body)
        self.assertEqual(listed_body['data']['id'], shelf.id)
        line = [row for row in listed_body['data']['lines'] if row['product_id'] == self.product.id]
        self.assertEqual(len(line), 1)
        self.assertEqual(line[0]['qty'], 4)
        detail = self.url_open('/flexi_barcode/v1/products/%s' % self.product.id, headers=headers, method='GET')
        self.assertEqual(detail.status_code, 200, detail.json())
        places = detail.json()['data']['locations']
        self.assertIn(shelf.id, [place.get('location_id') for place in places])
        counted = self.url_open('/flexi_barcode/v1/operations', json={'operation': 'count', 'location_id': shelf.id}, headers=headers)
        counted_body = counted.json()
        self.assertEqual(counted.status_code, 200, counted_body)
        session = self.env['flexi.barcode.stock.session'].browse(counted_body['data']['id'])
        self.assertEqual(session.operation, 'count')
        self.assertEqual(session.location_id, shelf)
        # The quantity is not changed by opening the count.
        self.assertEqual(self.env['stock.quant']._get_available_quantity(self.product, shelf), 4)
        outside = self.env['stock.location'].create({'name': 'Flexi Outside', 'usage': 'internal'})
        refused = self.url_open('/flexi_barcode/v1/locations/%s' % outside.id, headers=headers, method='GET')
        self.assertEqual(refused.status_code, 422, refused.json())

    def test_quotation_line_price_and_quantity_can_be_edited(self):
        partner = self.env['res.partner'].create({'name': 'Flexi Price Buyer'})
        order = self.env['sale.order'].create({
            'partner_id': partner.id,
            'order_line': [Command.create({'product_id': self.product.id, 'product_uom_qty': 1})],
        })
        line = order.order_line[:1]
        issued, body = self._issue()
        response = self.url_open(
            '/flexi_barcode/v1/sales/%s/lines/%s' % (order.id, line.id),
            json={'qty': 3, 'price_unit': 12.5},
            headers=self._headers(body['data']['token']),
        )
        payload = response.json()
        self.assertEqual(response.status_code, 200, payload)
        line.invalidate_recordset()
        self.assertEqual(line.product_uom_qty, 3)
        self.assertAlmostEqual(line.price_unit, 12.5)
        self.assertEqual(payload['data']['lines'][0]['qty'], 3)
        self.assertIn('qty_available', payload['data']['lines'][0])

    def test_switched_off_feature_is_hidden_and_refused(self):
        self.scanner.flexi_app_deliver = False
        _response, body = self._issue()
        headers = self._headers(body['data']['token'])
        refused = self.url_open('/flexi_barcode/v1/deliveries', headers=headers)
        self.assertEqual(refused.status_code, 403, refused.text)
        self.assertEqual(refused.json()['error']['code'], 'FEATURE_DISABLED')
        home = self.url_open('/flexi_barcode/v1/home', headers=headers).json()['data']
        self.assertFalse(home['permissions']['deliver'])
        self.assertTrue(home['permissions']['sales'])
        refused = self.url_open('/flexi_barcode/v1/operations', json={'operation': 'delivery'}, headers=headers)
        self.assertEqual(refused.status_code, 403, refused.text)
        self.scanner.flexi_app_deliver = True
        allowed = self.url_open('/flexi_barcode/v1/deliveries', headers=headers)
        self.assertEqual(allowed.status_code, 200, allowed.text)

    def test_phone_notifications_are_queued_and_sent(self):
        Message = self.env['flexi.barcode.push.message']
        set_param(self.env, 'flexi_barcode.fcm_service_account', json_lib.dumps({
            'type': 'service_account',
            'project_id': 'flexi-test',
            'client_email': 'push@flexi-test.iam.gserviceaccount.com',
            'private_key': 'not used in this test',
        }))
        _response, body = self._issue()
        headers = self._headers(body['data']['token'])
        registered = self.url_open('/flexi_barcode/v1/push/register', json={
            'token': 'phone-token-1', 'platform': 'android', 'app_version': '1.6.0',
        }, headers=headers)
        self.assertEqual(registered.status_code, 200, registered.text)
        self.assertTrue(registered.json()['data']['configured'])
        device = self.env['flexi.barcode.push.device'].search([('token', '=', 'phone-token-1')])
        self.assertEqual(device.user_id, self.scanner)

        posted = []

        def fake_post(model, url, body, headers):
            posted.append((url, json_lib.loads(body)))
            return 200, {'name': 'projects/flexi-test/messages/1'}

        wizard = self.env['flexi.barcode.push.wizard'].create({
            'title': 'Count tomorrow',
            'body': 'Bring scanners',
            'user_ids': [Command.set(self.scanner.ids)],
        })
        wizard.action_send()
        message = Message.search([('title', '=', 'Count tomorrow')])
        self.assertEqual(message.state, 'queued')
        with patch.object(type(Message), '_flexi_barcode_post', fake_post), \
                patch.object(type(Message), '_flexi_barcode_access_token', lambda model, account: 'access'):
            Message._cron_flexi_barcode_push()
        self.assertEqual(message.state, 'sent')
        self.assertEqual(message.sent_count, 1)
        sent = [body for url, body in posted if 'messages:send' in url]
        self.assertEqual(sent[0]['message']['token'], 'phone-token-1')
        self.assertEqual(sent[0]['message']['notification']['title'], 'Count tomorrow')

        # A phone Google no longer knows is switched off, not retried forever.
        def gone(model, url, body, headers):
            return 404, {'error': {'status': 'NOT_FOUND', 'details': [{'errorCode': 'UNREGISTERED'}]}}

        self.scanner.flexi_push_orders = True
        wizard = self.env['flexi.barcode.push.wizard'].create({'title': 'Again', 'body': 'x', 'user_ids': [Command.set(self.scanner.ids)]})
        wizard.action_send()
        with patch.object(type(Message), '_flexi_barcode_post', gone), \
                patch.object(type(Message), '_flexi_barcode_access_token', lambda model, account: 'access'):
            Message._cron_flexi_barcode_push()
        self.assertFalse(device.active)

        # A user who turned a topic off gets nothing for it.
        device.active = True
        self.scanner.flexi_push_low_stock = False
        self.assertFalse(Message.flexi_barcode_recipients(self.scanner, 'low_stock'))
        self.assertEqual(Message.flexi_barcode_recipients(self.scanner, 'admin'), self.scanner)

    def test_phone_notifications_go_through_flexiware_without_a_firebase_key(self):
        Message = self.env['flexi.barcode.push.message']
        Device = self.env['flexi.barcode.push.device']
        set_param(self.env, 'flexi_barcode.fcm_service_account', '')
        self.env['res.company'].sudo().search([]).write({'flexi_barcode_license_key': False})
        self.assertFalse(Device.flexi_barcode_push_configured())
        self.env.company.sudo().write({
            'flexi_barcode_license_key': 'secret-license-key',
            'flexi_barcode_vendor_url': 'https://crm.example.com',
        })
        self.assertTrue(Device.flexi_barcode_push_configured())
        keep = Device.sudo().create({'user_id': self.scanner.id, 'token': 'phone-token-keep', 'platform': 'ios'})
        gone = Device.sudo().create({'user_id': self.scanner.id, 'token': 'phone-token-gone', 'platform': 'android'})
        posted = []

        def relay(model, url, body, headers):
            payload = json_lib.loads(body)
            posted.append((url, payload))
            return 200, {'ok': True, 'results': [
                {'ok': item['token'] == 'phone-token-keep', 'unregistered': item['token'] == 'phone-token-gone', 'error': None}
                for item in payload['messages']
            ]}

        self.env['flexi.barcode.push.wizard'].create({
            'title': 'Count tomorrow', 'body': 'Bring scanners', 'user_ids': [Command.set(self.scanner.ids)],
        }).action_send()
        message = Message.search([('title', '=', 'Count tomorrow')])
        with patch.object(type(Message), '_flexi_barcode_post', relay):
            Message._cron_flexi_barcode_push()

        url, payload = posted[0]
        self.assertEqual(url, 'https://crm.example.com/api/v1/barcode/push/send')
        self.assertEqual(payload['license_key'], 'secret-license-key')
        self.assertEqual(payload['database'], self.env.cr.dbname)
        self.assertEqual(sorted(item['token'] for item in payload['messages']), ['phone-token-gone', 'phone-token-keep'])
        self.assertEqual(payload['messages'][0]['title'], 'Count tomorrow')
        self.assertEqual(message.state, 'sent')
        self.assertEqual(message.sent_count, 1)
        self.assertTrue(keep.active)
        self.assertFalse(gone.active)

        # A subscription the CRM refuses leaves the reason on the message.
        def refused(model, url, body, headers):
            return 403, {'ok': False, 'state': 'expired'}

        self.env['flexi.barcode.push.wizard'].create({
            'title': 'Expired', 'body': 'x', 'user_ids': [Command.set(self.scanner.ids)],
        }).action_send()
        expired = Message.search([('title', '=', 'Expired')])
        with patch.object(type(Message), '_flexi_barcode_post', refused):
            Message._cron_flexi_barcode_push()
        self.assertEqual(expired.state, 'failed')
        self.assertIn('expired', expired.error)

    def test_quotation_discount_and_shipping(self):
        partner = self.env['res.partner'].create({'name': 'Flexi Discount Buyer'})
        self.product.taxes_id = False
        order = self.env['sale.order'].create({
            'partner_id': partner.id,
            'order_line': [Command.create({'product_id': self.product.id, 'product_uom_qty': 2, 'price_unit': 10.0, 'tax_id' if 'tax_id' in self.env['sale.order.line']._fields else 'tax_ids': False})],
        })
        _response, body = self._issue()
        headers = self._headers(body['data']['token'])
        response = self.url_open('/flexi_barcode/v1/sales/%s/adjustments' % order.id, json={
            'discount_type': 'percent', 'discount_value': 10, 'shipping': 5,
        }, headers=headers)
        data = response.json()
        self.assertEqual(response.status_code, 200, data)
        data = data['data']
        self.assertEqual(data['discount_type'], 'percent')
        self.assertAlmostEqual(data['discount_amount'], 2.0)
        self.assertAlmostEqual(data['shipping_amount'], 5.0)
        self.assertAlmostEqual(data['products_total'], 20.0)
        self.assertEqual(len(data['lines']), 1, 'discount and shipping are not product lines')
        self.assertAlmostEqual(order.amount_untaxed, 23.0)

        # More of the product: the 10% follows, shipping stays.
        line = order.order_line.filtered(lambda item: item.product_id == self.product)
        response = self.url_open('/flexi_barcode/v1/sales/%s/lines/%s' % (order.id, line.id), json={'qty': 3}, headers=headers)
        data = response.json()['data']
        self.assertAlmostEqual(data['discount_amount'], 3.0)
        self.assertAlmostEqual(data['shipping_amount'], 5.0)
        self.assertAlmostEqual(order.amount_untaxed, 32.0)

        # A fixed discount and no shipping.
        data = self.url_open('/flexi_barcode/v1/sales/%s/adjustments' % order.id, json={
            'discount_type': 'amount', 'discount_value': 4, 'shipping': 0,
        }, headers=headers).json()['data']
        self.assertAlmostEqual(data['discount_amount'], 4.0)
        self.assertAlmostEqual(data['shipping_amount'], 0.0)
        self.assertAlmostEqual(order.amount_untaxed, 26.0)

        too_much = self.url_open('/flexi_barcode/v1/sales/%s/adjustments' % order.id, json={
            'discount_type': 'percent', 'discount_value': 150,
        }, headers=headers)
        self.assertEqual(too_much.status_code, 422, too_much.text)

        self.scanner.flexi_app_sale_discount = False
        refused = self.url_open('/flexi_barcode/v1/sales/%s/adjustments' % order.id, json={
            'discount_type': False, 'shipping': 0,
        }, headers=headers)
        self.assertEqual(refused.status_code, 403, refused.text)

    def test_price_check_lists_quantities_by_location(self):
        stock = self.env['stock.warehouse'].search([('company_id', '=', self.env.company.id)], limit=1).lot_stock_id
        self.env['stock.quant']._update_available_quantity(self.product, stock, 7.0)
        _response, body = self._issue()
        data = self.url_open('/flexi_barcode/v1/price/check', json={'code': 'FLEXI-API'},
                             headers=self._headers(body['data']['token'])).json()['data']
        self.assertTrue(data['locations'])
        self.assertIn(7.0, [row.get('qty') for row in data['locations']])

    def test_locations_have_short_names(self):
        _response, body = self._issue()
        data = self.url_open('/flexi_barcode/v1/locations', headers=self._headers(body['data']['token'])).json()['data']
        stock = [row for row in data['locations'] if row['is_stock']]
        self.assertTrue(stock)
        self.assertEqual(stock[0]['short_name'], 'Stock')
        self.assertNotIn('/', stock[0]['short_name'])

    def test_quotation_line_can_be_removed(self):
        partner = self.env['res.partner'].create({'name': 'Flexi Remove Buyer'})
        order = self.env['sale.order'].create({
            'partner_id': partner.id,
            'order_line': [
                Command.create({'product_id': self.product.id, 'product_uom_qty': 2}),
                Command.create({'product_id': self.product.id, 'product_uom_qty': 5}),
            ],
        })
        line = order.order_line[:1]
        kept = order.order_line[1:2]
        issued, body = self._issue()
        response = self.url_open(
            '/flexi_barcode/v1/sales/%s/lines/%s' % (order.id, line.id),
            json={'delete': True, 'qty': 0},
            headers=self._headers(body['data']['token']),
        )
        payload = response.json()
        self.assertEqual(response.status_code, 200, payload)
        self.assertFalse(line.exists())
        self.assertEqual(order.order_line, kept)
        self.assertEqual([row['id'] for row in payload['data']['lines']], [kept.id])
        order.action_confirm()
        refused = self.url_open(
            '/flexi_barcode/v1/sales/%s/lines/%s' % (order.id, kept.id),
            json={'delete': True},
            headers=self._headers(body['data']['token']),
        )
        self.assertEqual(refused.status_code, 422, refused.json())
        self.assertTrue(kept.exists())

    def test_sales_manager_can_return_a_confirmed_order_to_quotation(self):
        partner = self.env['res.partner'].create({'name': 'Flexi Reset Buyer'})
        order = self.env['sale.order'].create({
            'partner_id': partner.id,
            'order_line': [Command.create({'product_id': self.product.id, 'product_uom_qty': 1})],
        })
        order.action_confirm()
        issued, body = self._issue()
        headers = self._headers(body['data']['token'])
        denied = self.url_open('/flexi_barcode/v1/sales/%s/draft' % order.id, json={'confirm': True}, headers=headers)
        self.assertEqual(denied.status_code, 403, denied.json())
        self.scanner.write(flexi_barcode_groups(self.env, ['sales_team.group_sale_manager'], link=True))
        issued, body = self._issue()
        reset = self.url_open(
            '/flexi_barcode/v1/sales/%s/draft' % order.id,
            json={'confirm': True},
            headers=self._headers(body['data']['token']),
        )
        payload = reset.json()
        self.assertEqual(reset.status_code, 200, payload)
        order.invalidate_recordset()
        self.assertEqual(order.state, 'draft')
        self.assertTrue(payload['data']['state'] == 'draft')

    def test_draft_operation_can_be_cancelled_without_deleting_stock(self):
        issued, body = self._issue()
        headers = self._headers(body['data']['token'])
        opened = self.url_open('/flexi_barcode/v1/operations', json={'operation': 'receipt'}, headers=headers)
        self.assertEqual(opened.status_code, 200, opened.json())
        session = self.env['flexi.barcode.stock.session'].browse(opened.json()['data']['id'])
        picking = session.picking_id
        cancelled = self.url_open('/flexi_barcode/v1/operations/%s/cancel' % session.id, json={'confirm': True}, headers=headers)
        self.assertEqual(cancelled.status_code, 200, cancelled.json())
        self.assertTrue(session.exists())
        self.assertEqual(session.state, 'cancelled')
        self.assertEqual(picking.state, 'cancel')
        self.assertFalse(picking.move_ids.filtered(lambda move: move.state == 'done'))

    def test_sales_search_matches_the_customer(self):
        partner = self.env['res.partner'].create({'name': 'Flexi Search Buyer'})
        self.env['sale.order'].create({
            'partner_id': partner.id,
            'order_line': [Command.create({'product_id': self.product.id, 'product_uom_qty': 1, 'discount': 10})],
        })
        issued, body = self._issue()
        found = self.url_open('/flexi_barcode/v1/sales?q=Search%20Buyer', headers=self._headers(body['data']['token']), method='GET')
        payload = found.json()
        self.assertEqual(found.status_code, 200, payload)
        match = [row for row in payload['data']['orders'] if row['partner'] == 'Flexi Search Buyer']
        self.assertTrue(match)
        self.assertEqual(match[0]['lines'][0]['discount'], 10)

    def test_pos_barcode_returns_the_register_price(self):
        self.product.available_in_pos = True
        self._open_shop()
        issued, body = self._issue()
        found = self.url_open('/flexi_barcode/v1/pos/products', json={'code': self.product.barcode}, headers=self._headers(body['data']['token']))
        payload = found.json()
        self.assertEqual(found.status_code, 200, payload)
        self.assertEqual(payload['data']['id'], self.product.id)
        self.assertAlmostEqual(payload['data']['price'], self.product.lst_price)

    def test_delivered_sale_opens_a_return_receipt(self):
        warehouse = self.env['stock.warehouse'].search([('company_id', '=', self.env.company.id)], limit=1)
        self.env['stock.quant']._update_available_quantity(self.product, warehouse.lot_stock_id, 5)
        partner = self.env['res.partner'].create({'name': 'Flexi Return Buyer'})
        order = self.env['sale.order'].create({
            'partner_id': partner.id,
            'warehouse_id': warehouse.id,
            'order_line': [Command.create({'product_id': self.product.id, 'product_uom_qty': 1})],
        })
        order.action_confirm()
        picking = order.picking_ids.filtered(lambda item: item.state not in ('done', 'cancel'))[:1]
        picking.action_assign()
        for move in picking.move_ids:
            move.quantity = move.product_uom_qty
        picking.move_ids.picked = True
        picking.button_validate()
        self.assertEqual(picking.state, 'done')
        issued, body = self._issue()
        returned = self.url_open('/flexi_barcode/v1/sales/%s/return' % order.id, json={'confirm': True}, headers=self._headers(body['data']['token']))
        payload = returned.json()
        self.assertEqual(returned.status_code, 200, payload)
        session = self.env['flexi.barcode.stock.session'].browse(payload['data']['id'])
        self.assertEqual(session.state, 'counting')
        self.assertEqual(session.operation, 'receipt')
        self.assertNotEqual(session.picking_id, picking)
        self.assertEqual(order.state, 'sale')
        self.assertTrue(picking.move_ids.filtered(lambda move: move.state == 'done'))

    def test_ready_sale_delivery_is_reviewed_and_shipped(self):
        warehouse = self.env['stock.warehouse'].search([('company_id', '=', self.env.company.id)], limit=1)
        self.env['stock.quant']._update_available_quantity(self.product, warehouse.lot_stock_id, 5)
        partner = self.env['res.partner'].create({'name': 'Flexi Delivery Buyer'})
        order = self.env['sale.order'].create({
            'partner_id': partner.id,
            'warehouse_id': warehouse.id,
            'order_line': [Command.create({'product_id': self.product.id, 'product_uom_qty': 2})],
        })
        order.action_confirm()
        picking = order.picking_ids.filtered(lambda item: item.picking_type_id.code == 'outgoing' and item.state not in ('done', 'cancel'))[:1]
        picking.action_assign()
        self.assertEqual(picking.state, 'assigned')
        issued, body = self._issue()
        headers = self._headers(body['data']['token'])
        listed = self.url_open('/flexi_barcode/v1/deliveries', headers=headers, method='GET')
        payload = listed.json()
        self.assertEqual(listed.status_code, 200, payload)
        match = [row for row in payload['data']['deliveries'] if row['id'] == picking.id]
        self.assertTrue(match)
        self.assertTrue(match[0]['ready'])
        self.assertEqual(match[0]['partner'], 'Flexi Delivery Buyer')
        self.assertEqual(match[0]['lines'][0]['qty'], 2)
        detail = self.url_open('/flexi_barcode/v1/products/%s' % self.product.id, headers=headers, method='GET')
        product_page = detail.json()
        self.assertEqual(detail.status_code, 200, product_page)
        self.assertAlmostEqual(product_page['data']['qty_on_hand'], 5)
        self.assertAlmostEqual(product_page['data']['qty_reserved'], 2)
        self.assertTrue(product_page['data']['locations'])
        opened = self.url_open('/flexi_barcode/v1/deliveries/%s/open' % picking.id, json={'confirm': True}, headers=headers)
        opened_body = opened.json()
        self.assertEqual(opened.status_code, 200, opened_body)
        self.assertTrue(opened_body['data']['sale_delivery'])
        self.assertAlmostEqual(opened_body['data']['lines'][0]['expected_qty'], 2)
        refused = self.url_open(
            '/flexi_barcode/v1/operations/%s/cancel' % opened_body['data']['id'],
            json={'confirm': True},
            headers=headers,
        )
        self.assertEqual(refused.status_code, 422, refused.json())
        self.assertEqual(picking.state, 'assigned')
        shipped = self.url_open('/flexi_barcode/v1/deliveries/%s/ship' % picking.id, json={'confirm': True}, headers=headers)
        shipped_body = shipped.json()
        self.assertEqual(shipped.status_code, 200, shipped_body)
        self.assertEqual(picking.state, 'done')
        self.assertEqual(shipped_body['data']['state'], 'done')
        self.assertTrue(picking.move_ids.filtered(lambda move: move.state == 'done'))
        remaining = self.product.with_context(location=warehouse.lot_stock_id.id).qty_available
        self.assertAlmostEqual(remaining, 3)
        after = self.url_open('/flexi_barcode/v1/products/%s' % self.product.id, headers=headers, method='GET').json()
        self.assertIn(picking.name, [row['title'] for row in after['data']['activity']])

    def test_home_follows_the_selected_sales_team_and_register(self):
        team = self.env['crm.team'].create({'name': 'Flexi Counter'})
        other = self.env['crm.team'].create({'name': 'Flexi Floor'})
        partner = self.env['res.partner'].create({'name': 'Flexi Team Buyer'})

        def sale(team_record, qty):
            order = self.env['sale.order'].create({
                'partner_id': partner.id,
                'team_id': team_record.id,
                'order_line': [Command.create({
                    'product_id': self.product.id,
                    'product_uom_qty': qty,
                })],
            })
            order.action_confirm()
            return order

        own = sale(team, 2)
        floor = sale(other, 5)
        first = self.env['pos.config'].create({'name': 'Flexi First Shop'})
        second = self.env['pos.config'].create({'name': 'Flexi Second Shop'})
        issued, body = self._issue()
        self.assertEqual(issued.status_code, 200, body)
        headers = self._headers(body['data']['token'])
        home = self.url_open('/flexi_barcode/v1/home?team_id=%s' % team.id, headers=headers, method='GET')
        payload = home.json()
        self.assertEqual(home.status_code, 200, payload)
        self.assertAlmostEqual(payload['data']['sales_today'], own.amount_total, places=2)
        self.assertGreater(floor.amount_total, own.amount_total)
        names = [row['name'] for row in payload['data']['teams']]
        self.assertIn('Flexi Counter', names)
        self.assertIn('Flexi Floor', names)
        listed = self.url_open('/flexi_barcode/v1/sales?team_id=%s' % team.id, headers=headers, method='GET').json()
        self.assertEqual([row['id'] for row in listed['data']['orders']], [own.id])
        register_ids = [row['id'] for row in payload['data']['pos_registers']]
        self.assertIn(first.id, register_ids)
        self.assertIn(second.id, register_ids)
        catalog = self.url_open('/flexi_barcode/v1/pos/catalog?config_id=%s' % second.id, headers=headers, method='GET')
        catalog_body = catalog.json()
        self.assertEqual(catalog.status_code, 200, catalog_body)
        self.assertEqual(catalog_body['data']['config_id'], second.id)
        self.assertIn('Flexi Second Shop', catalog_body['data']['config'])
        self.assertGreaterEqual(len(catalog_body['data']['registers']), 2)
        missing = self.url_open('/flexi_barcode/v1/pos/catalog?config_id=999999', headers=headers, method='GET')
        self.assertEqual(missing.status_code, 404, missing.json())
        stale = self.url_open('/flexi_barcode/v1/home?team_id=999999', headers=headers, method='GET').json()
        self.assertAlmostEqual(stale['data']['sales_today'], own.amount_total + floor.amount_total, places=2)
