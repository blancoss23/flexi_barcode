# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

from odoo import Command
from odoo.exceptions import AccessError, UserError
from odoo.tests import TransactionCase, tagged

from .common import FlexiBarcodeCase, activate_flexi_barcode_subscription, flexi_barcode_groups


@tagged('post_install', '-at_install')
class TestFlexiBarcodeSecurity(FlexiBarcodeCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_a = cls.env.company
        cls.company_b = cls.env['res.company'].create({'name': 'Barcode Company B'})
        activate_flexi_barcode_subscription(cls.env, cls.company_a)
        activate_flexi_barcode_subscription(cls.env, cls.company_b)
        cls.device_a = cls.env['flexi.barcode.device'].with_company(cls.company_a).create({
            'name': 'Device A',
            'identifier': 'device-a',
            'company_id': cls.company_a.id,
        })
        cls.user_a = cls.env['res.users'].create({
            'name': 'Barcode User A',
            'login': 'flexi_barcode_user_a',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            **flexi_barcode_groups(cls.env, ['flexi_barcode_core.group_barcode_user']),
        })
        cls.user_b = cls.env['res.users'].create({
            'name': 'Barcode User B',
            'login': 'flexi_barcode_user_b',
            'company_id': cls.company_b.id,
            'company_ids': [Command.set([cls.company_b.id])],
            **flexi_barcode_groups(cls.env, ['flexi_barcode_core.group_barcode_user']),
        })
        cls.plain_user = cls.env['res.users'].create({
            'name': 'Plain User',
            'login': 'flexi_barcode_plain',
            'company_id': cls.company_a.id,
            'company_ids': [Command.set([cls.company_a.id])],
            **flexi_barcode_groups(cls.env, ['base.group_user']),
        })

    def test_company_isolation(self):
        visible = self.env['flexi.barcode.device'].with_user(self.user_b).search([
            ('identifier', '=', 'device-a'),
        ])
        self.assertFalse(visible)
        own = self.env['flexi.barcode.device'].with_user(self.user_a).search([
            ('identifier', '=', 'device-a'),
        ])
        self.assertEqual(own, self.device_a)

    def test_user_without_group_cannot_read_devices(self):
        with self.assertRaises(AccessError):
            self.env['flexi.barcode.device'].with_user(self.plain_user).search([])

    def test_unregistered_device_is_rejected(self):
        with self.assertRaises(UserError):
            self.env['flexi.barcode.scan.event'].with_user(self.user_a).register_scan(
                'NOPE', device_identifier='not-registered',
            )


@tagged('post_install', '-at_install')
class TestFlexiBarcodeInstallHook(TransactionCase):
    """The administrator becomes a barcode manager even when another add-on's
    res.groups.write override fails without an HTTP request (install time)."""

    def _members(self, group):
        return group['user_ids' if 'user_ids' in group._fields else 'users']

    def test_administrator_is_a_barcode_manager(self):
        group = self.env.ref('flexi_barcode_core.group_barcode_manager')
        self.assertIn(self.env.ref('base.user_admin'), self._members(group))

    def test_post_init_keeps_the_link_when_an_override_fails(self):
        from unittest.mock import patch

        from odoo.addons.flexi_barcode_core import _flexi_barcode_post_init

        group = self.env.ref('flexi_barcode_core.group_barcode_manager')
        admin = self.env.ref('base.user_admin')
        field = 'user_ids' if 'user_ids' in group._fields else 'users'
        group.write({field: [(3, admin.id)]})
        self.assertNotIn(admin, self._members(group))
        groups_class = type(self.env['res.groups'])
        original = groups_class.write

        def failing_write(records, vals):
            result = original(records, vals)
            raise RuntimeError('object unbound')

        with patch.object(groups_class, 'write', failing_write):
            _flexi_barcode_post_init(self.env)
        group.invalidate_recordset()
        self.assertIn(admin, self._members(group))
