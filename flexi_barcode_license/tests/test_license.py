# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

import io
import json
from datetime import timedelta
from unittest.mock import patch
from urllib import error as urlerror

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.flexi_barcode_core.tests.common import (
    FlexiBarcodeCase,
    activate_flexi_barcode_subscription,
)


@tagged('post_install', '-at_install')
class TestFlexiBarcodeLicense(FlexiBarcodeCase):

    def test_inactive_subscription_blocks_device_create(self):
        self.env.company.sudo().write({'flexi_barcode_subscription_state': 'expired'})
        with self.assertRaises(UserError):
            self.env['flexi.barcode.device'].create({
                'name': 'Locked',
                'identifier': 'locked-1',
            })

    def test_suspended_subscription_blocks_scan(self):
        self.env.company.sudo().write({'flexi_barcode_subscription_state': 'suspended'})
        with self.assertRaises(UserError):
            self.env['flexi.barcode.scan.event'].register_scan('ANY')

    def test_device_limit(self):
        activate_flexi_barcode_subscription(self.env, device_limit=1)
        self.env['flexi.barcode.device'].create({
            'name': 'First',
            'identifier': 'limit-1',
        })
        with self.assertRaises(UserError):
            self.env['flexi.barcode.device'].create({
                'name': 'Second',
                'identifier': 'limit-2',
            })

    def test_archived_device_frees_a_seat(self):
        activate_flexi_barcode_subscription(self.env, device_limit=1)
        first = self.env['flexi.barcode.device'].create({
            'name': 'First',
            'identifier': 'seat-1',
        })
        first.active = False
        second = self.env['flexi.barcode.device'].create({
            'name': 'Second',
            'identifier': 'seat-2',
        })
        self.assertTrue(second.active)
        with self.assertRaises(UserError):
            first.active = True

    def test_missing_key_marks_missing(self):
        company = self.env.company.sudo()
        company.write({
            'flexi_barcode_license_key': False,
            'flexi_barcode_subscription_state': 'active',
        })
        company._flexi_barcode_check_subscription()
        self.assertEqual(company.flexi_barcode_subscription_state, 'missing')

    def test_vendor_payload_sets_device_limit(self):
        company = self.env.company.sudo()
        company.write({
            'flexi_barcode_license_key': 'test-key',
            'flexi_barcode_vendor_url': 'https://crm.flexiware.tech',
        })
        payload = json.dumps({
            'active': True,
            'state': 'active',
            'date_end': (fields.Date.context_today(company) + timedelta(days=10)).isoformat(),
            'device_limit': 4,
        }).encode()

        class Response:
            status = 200

            def read(self):
                return payload

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        with patch('odoo.addons.flexi_barcode_license.models.res_company.urlrequest.urlopen', return_value=Response()):
            company._flexi_barcode_check_subscription()
        self.assertEqual(company.flexi_barcode_subscription_state, 'active')
        self.assertEqual(company.flexi_barcode_subscription_device_limit, 4)

    def test_vendor_not_found(self):
        company = self.env.company.sudo()
        company.write({
            'flexi_barcode_license_key': 'missing-key',
            'flexi_barcode_vendor_url': 'https://crm.flexiware.tech',
            'flexi_barcode_subscription_state': 'active',
        })
        error = urlerror.HTTPError(
            'https://crm.flexiware.tech/api/v1/barcode/subscription/check',
            404,
            'Not Found',
            hdrs=None,
            fp=io.BytesIO(b'{"active": false, "state": "missing"}'),
        )
        with patch('odoo.addons.flexi_barcode_license.models.res_company.urlrequest.urlopen', side_effect=error):
            company._flexi_barcode_check_subscription()
        self.assertEqual(company.flexi_barcode_subscription_state, 'missing')

    def test_vendor_unreachable_keeps_active_state(self):
        company = self.env.company.sudo()
        company.write({
            'flexi_barcode_license_key': 'test-key',
            'flexi_barcode_vendor_url': 'https://crm.flexiware.tech',
            'flexi_barcode_subscription_state': 'active',
        })
        with patch(
            'odoo.addons.flexi_barcode_license.models.res_company.urlrequest.urlopen',
            side_effect=urlerror.URLError('offline'),
        ):
            company._flexi_barcode_check_subscription()
        self.assertEqual(company.flexi_barcode_subscription_state, 'active')
        self.assertIn('Last known state kept', company.flexi_barcode_subscription_message)

    def test_past_end_date_is_expired(self):
        company = self.env.company.sudo()
        company.write({
            'flexi_barcode_subscription_state': 'active',
            'flexi_barcode_subscription_date_end': fields.Date.context_today(company) - timedelta(days=1),
        })
        self.assertEqual(company.flexi_barcode_effective_state(), 'expired')
        self.assertFalse(company.flexi_barcode_is_subscription_active())

    def test_vendor_expired_and_suspended_replace_active(self):
        company = self.env.company.sudo()
        company.write({
            'flexi_barcode_license_key': 'test-key',
            'flexi_barcode_vendor_url': 'https://crm.flexiware.tech',
            'flexi_barcode_subscription_state': 'active',
        })

        class Response:
            def __init__(self, payload):
                self._payload = payload
                self.status = 200

            def read(self):
                return self._payload

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        for state in ('expired', 'suspended'):
            company.write({'flexi_barcode_subscription_state': 'active'})
            payload = json.dumps({'active': False, 'state': state, 'device_limit': 0}).encode()
            with patch(
                'odoo.addons.flexi_barcode_license.models.res_company.urlrequest.urlopen',
                return_value=Response(payload),
            ):
                company.with_context(
                    flexi_barcode_force_subscription_check=True,
                ).flexi_barcode_refresh_subscription()
            self.assertEqual(company.flexi_barcode_subscription_state, state)
            self.assertFalse(company.flexi_barcode_is_subscription_active())

        yesterday = (fields.Date.context_today(company) - timedelta(days=1)).isoformat()
        company.write({'flexi_barcode_subscription_state': 'active'})
        payload = json.dumps({
            'active': True,
            'state': 'active',
            'date_end': yesterday,
            'device_limit': 1,
        }).encode()
        with patch(
            'odoo.addons.flexi_barcode_license.models.res_company.urlrequest.urlopen',
            return_value=Response(payload),
        ):
            company.with_context(
                flexi_barcode_force_subscription_check=True,
            ).flexi_barcode_refresh_subscription()
        self.assertEqual(company.flexi_barcode_subscription_state, 'expired')
        self.assertFalse(company.flexi_barcode_is_subscription_active())
