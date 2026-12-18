# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.flexi_barcode_core.models.flexi_barcode_compat import flexi_barcode_move_name_values
from odoo.addons.flexi_barcode_core.tests.common import FlexiBarcodeCase, flexi_barcode_move_uom_values


@tagged('post_install', '-at_install')
class TestFlexiBarcodeSales(FlexiBarcodeCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env.company.flexi_barcode_duplicate_window = 0
        cls.env.company.flexi_barcode_scan_behavior = 'increment'
        cls.product = cls.env['product.product'].create({
            'name': 'Flexi Sale Goods',
            'type': 'consu',
            'is_storable': True,
            'barcode': 'FLEXI-SALE',
            'lst_price': 10.0,
            'sale_ok': True,
        })
        cls.pricelist = cls.env['product.pricelist'].create({
            'name': 'Flexi Sale Prices',
            'currency_id': cls.env.company.currency_id.id,
            'company_id': cls.env.company.id,
        })
        cls.env['product.pricelist.item'].create({
            'pricelist_id': cls.pricelist.id,
            'product_tmpl_id': cls.product.product_tmpl_id.id,
            'product_id': cls.product.id,
            'compute_price': 'fixed',
            'fixed_price': 7.5,
        })
        cls.partner = cls.env['res.partner'].create({'name': 'Flexi Buyer'})
        warehouse = cls.env['stock.warehouse'].search([
            ('company_id', '=', cls.env.company.id),
        ], limit=1)
        cls.location = warehouse.lot_stock_id

    def _order(self):
        return self.env['sale.order'].create({
            'partner_id': self.partner.id,
            'pricelist_id': self.pricelist.id,
        })

    def test_scan_uses_the_pricelist_price(self):
        order = self._order().with_context(flexi_barcode_client_price=999.99)
        line = order.flexi_barcode_scan('FLEXI-SALE')
        self.assertEqual(line.product_uom_qty, 1.0)
        self.assertAlmostEqual(line.price_unit, 7.5, places=2)
        self.assertNotAlmostEqual(line.price_unit, 10.0, places=2)
        self.assertFalse(order.invoice_ids)
        self.assertEqual(order.state, 'draft')
        self.assertNotIn('price', type(order).flexi_barcode_scan.__code__.co_varnames)
        self.assertNotIn('price', self.env['flexi.barcode.sale.scan']._fields)

    def test_repeat_behaviors(self):
        company = self.env.company
        order = self._order()
        order.flexi_barcode_scan('FLEXI-SALE', quantity=1.0)
        order.flexi_barcode_scan('FLEXI-SALE', quantity=2.0)
        self.assertEqual(order.order_line.product_uom_qty, 3.0)

        company.flexi_barcode_scan_behavior = 'replace'
        order.flexi_barcode_scan('FLEXI-SALE', quantity=1.0)
        self.assertEqual(order.order_line.product_uom_qty, 1.0)

        company.flexi_barcode_scan_behavior = 'notify'
        order.flexi_barcode_scan('FLEXI-SALE', quantity=5.0)
        self.assertEqual(order.order_line.product_uom_qty, 1.0)
        self.assertEqual(len(order.order_line), 1)

    def test_on_hand_and_forecast_stay_separate(self):
        quant = self.env['stock.quant'].with_context(inventory_mode=True).create({
            'product_id': self.product.id,
            'location_id': self.location.id,
            'inventory_quantity': 4.0,
        })
        quant.action_apply_inventory()
        customer = self.env.ref('stock.stock_location_customers')
        move = self.env['stock.move'].create({
            'product_id': self.product.id,
            'product_uom_qty': 1.0,
            'location_id': self.location.id,
            'location_dest_id': customer.id,
            **flexi_barcode_move_uom_values(self.env, self.product.uom_id),
            **flexi_barcode_move_name_values(self.env, self.product),
        })
        move._action_confirm()
        self.product.invalidate_recordset(['qty_available', 'virtual_available'])
        before_on_hand = self.product.qty_available
        before_forecast = self.product.virtual_available
        line = self._order().flexi_barcode_scan('FLEXI-SALE')
        self.assertEqual(before_on_hand, 4.0)
        self.assertEqual(before_forecast, 3.0)
        self.assertEqual(line.flexi_barcode_qty_on_hand, 4.0)
        self.assertEqual(line.flexi_barcode_qty_forecast, 3.0)
        self.assertEqual(self.product.qty_available, 4.0)
        self.assertEqual(line.product_uom_qty, 1.0)

    def test_unknown_barcode_adds_no_line(self):
        order = self._order()
        with self.assertRaises(UserError):
            order.flexi_barcode_scan('NO-SUCH-SALE')
        self.assertFalse(order.order_line)

    def test_wizard_adds_the_line(self):
        order = self._order()
        wizard = self.env['flexi.barcode.sale.scan'].create({
            'order_id': order.id,
            'code': 'FLEXI-SALE',
            'quantity': 2.0,
        })
        wizard.action_apply()
        self.assertEqual(order.order_line.product_uom_qty, 2.0)
        self.assertAlmostEqual(order.order_line.price_unit, 7.5, places=2)
