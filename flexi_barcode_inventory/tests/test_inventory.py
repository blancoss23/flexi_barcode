# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

from datetime import timedelta

from odoo import Command, fields
from odoo.exceptions import AccessError
from odoo.tests import tagged

from odoo.addons.flexi_barcode_core.tests.common import (
    FlexiBarcodeCase,
    flexi_barcode_groups,
    flexi_barcode_tracking_values,
)


@tagged('post_install', '-at_install')
class TestFlexiBarcodeInventory(FlexiBarcodeCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.flexi_barcode_duplicate_window = 0
        cls.warehouse = cls.env['stock.warehouse'].search([
            ('company_id', '=', cls.env.company.id),
        ], limit=1)
        cls.stock_location = cls.warehouse.lot_stock_id
        cls.shelf = cls.env['stock.location'].create({
            'name': 'Flexi Shelf',
            'location_id': cls.stock_location.id,
            'usage': 'internal',
            'company_id': cls.env.company.id,
        })
        cls.goods = cls.env['product.product'].create({
            'name': 'Flexi Goods',
            'type': 'consu',
            'is_storable': True,
            'barcode': 'FLEXI-GOODS',
            **flexi_barcode_tracking_values(cls.env, 'quantity'),
        })
        lot_values = {
            'name': 'Flexi Lot Goods',
            'type': 'consu',
            'is_storable': True,
            'barcode': 'FLEXI-LOT',
            **flexi_barcode_tracking_values(cls.env, 'lot'),
        }
        if 'use_expiration_date' in cls.env['product.template']._fields:
            lot_values['use_expiration_date'] = True
        cls.lot_product = cls.env['product.product'].create(lot_values)
        cls.serial_product = cls.env['product.product'].create({
            'name': 'Flexi Serial Goods',
            'type': 'consu',
            'is_storable': True,
            'barcode': 'FLEXI-SERIAL',
            **flexi_barcode_tracking_values(cls.env, 'serial'),
        })
        cls.operator = cls.env['res.users'].create({
            'name': 'Barcode Operator',
            'login': 'flexi_barcode_operator_inv',
            'company_id': cls.env.company.id,
            'company_ids': [Command.set([cls.env.company.id])],
            **flexi_barcode_groups(cls.env, ['flexi_barcode_core.group_barcode_user']),
        })

    def _on_hand(self, product, location, lot=None, package=None):
        domain = [
            ('product_id', '=', product.id),
            ('location_id', '=', location.id),
            ('lot_id', '=', lot.id if lot else False),
            ('package_id', '=', package.id if package else False),
        ]
        return sum(self.env['stock.quant'].search(domain).mapped('quantity'))

    def test_receipt_increases_on_hand(self):
        session = self.env['flexi.barcode.stock.session'].start_transfer(
            'receipt', self.warehouse, [{
                'product_id': self.goods.id,
                'expected_qty': 10.0,
            }],
        )
        session.scan('FLEXI-GOODS', quantity=10.0)
        session.action_validate()
        self.assertEqual(session.state, 'done')
        self.assertEqual(session.picking_id.state, 'done')
        self.assertEqual(self._on_hand(self.goods, self.stock_location), 10.0)
        self.assertTrue(session.move_ids)
        self.assertTrue(all(move.state == 'done' for move in session.move_ids))
        self.assertEqual(session.user_id, self.env.user)
        self.assertIn(session.name, session.picking_id.origin)

    def test_partial_receipt_needs_approval(self):
        session = self.env['flexi.barcode.stock.session'].start_transfer(
            'receipt', self.warehouse, [{
                'product_id': self.goods.id,
                'expected_qty': 10.0,
            }],
        )
        session.scan('FLEXI-GOODS', quantity=8.0)
        session.action_validate()
        self.assertEqual(session.state, 'review')
        self.assertEqual(self._on_hand(self.goods, self.stock_location), 0.0)
        with self.assertRaises(AccessError):
            session.with_user(self.operator).action_approve()
        session.action_approve()
        self.assertEqual(session.approved_by_id, self.env.user)
        session.action_validate()
        self.assertEqual(session.picking_id.state, 'done')
        self.assertEqual(self._on_hand(self.goods, self.stock_location), 8.0)

    def test_delivery_and_internal_transfer(self):
        receipt = self.env['flexi.barcode.stock.session'].start_transfer(
            'receipt', self.warehouse, [{
                'product_id': self.goods.id,
                'expected_qty': 10.0,
            }],
        )
        receipt.scan('FLEXI-GOODS', quantity=10.0)
        receipt.action_validate()

        delivery = self.env['flexi.barcode.stock.session'].start_transfer(
            'delivery', self.warehouse, [{
                'product_id': self.goods.id,
                'expected_qty': 4.0,
            }],
        )
        delivery.scan('FLEXI-GOODS', quantity=4.0)
        delivery.action_validate()
        self.assertEqual(delivery.picking_id.state, 'done')
        self.assertEqual(self._on_hand(self.goods, self.stock_location), 6.0)

        internal = self.env['flexi.barcode.stock.session'].start_transfer(
            'internal',
            self.warehouse,
            [{'product_id': self.goods.id, 'expected_qty': 2.0}],
            location=self.stock_location,
            location_dest=self.shelf,
        )
        internal.scan('FLEXI-GOODS', quantity=2.0)
        internal.action_validate()
        self.assertEqual(internal.picking_id.state, 'done')
        self.assertEqual(self._on_hand(self.goods, self.stock_location), 4.0)
        self.assertEqual(self._on_hand(self.goods, self.shelf), 2.0)

    def test_count_discrepancy_posts_an_inventory_move(self):
        receipt = self.env['flexi.barcode.stock.session'].start_transfer(
            'receipt', self.warehouse, [{
                'product_id': self.goods.id,
                'expected_qty': 10.0,
            }],
        )
        receipt.scan('FLEXI-GOODS', quantity=10.0)
        receipt.action_validate()

        count = self.env['flexi.barcode.stock.session'].start_count(self.warehouse, self.stock_location)
        count.scan('FLEXI-GOODS', quantity=7.0)
        self.assertTrue(count._flexi_barcode_has_discrepancy())
        count.action_validate()
        self.assertEqual(count.state, 'review')
        self.assertEqual(self._on_hand(self.goods, self.stock_location), 10.0)
        count.action_approve()
        count.action_validate()
        self.assertEqual(count.state, 'done')
        self.assertEqual(self._on_hand(self.goods, self.stock_location), 7.0)
        self.assertTrue(count.move_ids)
        self.assertTrue(all(move.is_inventory and move.state == 'done' for move in count.move_ids))
        labels = count.move_ids.mapped('inventory_name' if 'inventory_name' in count.move_ids._fields else 'name')
        self.assertTrue(all(label == count.name or label.startswith('%s (' % count.name) for label in labels))

    def test_lot_receipt_keeps_expiration(self):
        when = fields.Datetime.now() + timedelta(days=30)
        session = self.env['flexi.barcode.stock.session'].start_transfer(
            'receipt', self.warehouse, [{
                'product_id': self.lot_product.id,
                'expected_qty': 5.0,
            }],
        )
        session.scan('FLEXI-LOT', quantity=5.0, lot_name='LOT-30', expiration_date=when)
        session.action_validate()
        lot = self.env['stock.lot'].search([
            ('name', '=', 'LOT-30'),
            ('product_id', '=', self.lot_product.id),
        ], limit=1)
        self.assertTrue(lot)
        self.assertEqual(self._on_hand(self.lot_product, self.stock_location, lot=lot), 5.0)
        if 'expiration_date' in lot._fields and 'use_expiration_date' in self.lot_product._fields:
            self.assertEqual(lot.expiration_date.replace(microsecond=0), when.replace(microsecond=0))

    def test_serial_receipt(self):
        session = self.env['flexi.barcode.stock.session'].start_transfer(
            'receipt', self.warehouse, [{
                'product_id': self.serial_product.id,
                'expected_qty': 2.0,
            }],
        )
        session.scan('FLEXI-SERIAL', quantity=1.0, lot_name='SN-1')
        session.scan('FLEXI-SERIAL', quantity=1.0, lot_name='SN-2')
        session.action_validate()
        self.assertEqual(session.picking_id.state, 'done')
        sn1 = self.env['stock.lot'].search([('name', '=', 'SN-1'), ('product_id', '=', self.serial_product.id)], limit=1)
        sn2 = self.env['stock.lot'].search([('name', '=', 'SN-2'), ('product_id', '=', self.serial_product.id)], limit=1)
        self.assertEqual(self._on_hand(self.serial_product, self.stock_location, lot=sn1), 1.0)
        self.assertEqual(self._on_hand(self.serial_product, self.stock_location, lot=sn2), 1.0)

    def test_receipt_puts_quantity_in_a_package(self):
        session = self.env['flexi.barcode.stock.session'].start_transfer(
            'receipt', self.warehouse, [{
                'product_id': self.goods.id,
                'expected_qty': 3.0,
            }],
        )
        session.scan('FLEXI-GOODS', quantity=3.0, package_name='PACK-3')
        session.action_validate()
        packages = self.env['stock.package'] if 'stock.package' in self.env else self.env['stock.quant.package']
        package = packages.search([('name', '=', 'PACK-3')], limit=1)
        self.assertTrue(package)
        self.assertEqual(self._on_hand(self.goods, self.stock_location, package=package), 3.0)

    def test_floor_scan_updates_the_dashboard_and_can_be_undone(self):
        action = self.env['flexi.barcode.stock.session'].action_open_floor('count', self.warehouse.id)
        session = self.env['flexi.barcode.stock.session'].browse(action['res_id'])
        self.assertEqual(session.operation, 'count')
        session.write({'scan_code': 'FLEXI-GOODS', 'scan_qty': 2.0})
        session.action_scan_barcode()
        self.assertEqual(session.line_ids.counted_qty, 2.0)
        self.assertFalse(session.scan_code)
        self.assertIn('Flexi Goods', session.scan_feedback)
        board = self.env['flexi.barcode.scan.event'].flexi_barcode_operator_board(self.warehouse.id)
        self.assertEqual(board['warehouse']['id'], self.warehouse.id)
        self.assertTrue(any(row['id'] == session.id for row in board['pending']))
        self.assertIsInstance(board['low_stock'], list)
        session.line_ids.action_undo_scan()
        self.assertFalse(session.line_ids)
        receipt = self.env['flexi.barcode.stock.session'].action_open_floor('receipt', self.warehouse.id)
        self.assertEqual(receipt['view_mode'], 'list,form')
        self.assertEqual(receipt['views'], [(False, 'list'), (False, 'form')])
        self.assertFalse(self.env['flexi.barcode.stock.session'].search([
            ('operation', '=', 'receipt'),
            ('warehouse_id', '=', self.warehouse.id),
        ]))
