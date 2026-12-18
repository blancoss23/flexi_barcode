# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

from odoo.tests import tagged

from .common import FlexiBarcodeCase


@tagged('post_install', '-at_install')
class TestFlexiBarcodeLookup(FlexiBarcodeCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.product = cls.env['product.product'].create({
            'name': 'Scanned Goods',
            'barcode': 'FLEXI-BC-001',
            'default_code': 'SKU-001',
            'type': 'consu',
        })
        cls.unit = cls.env.ref('uom.product_uom_unit')

    def test_lookup_by_product_barcode(self):
        event = self.env['flexi.barcode.scan.event'].register_scan('FLEXI-BC-001')
        self.assertEqual(event.result, 'found')
        self.assertEqual(event.matched_by, 'barcode')
        self.assertEqual(event.product_id, self.product)
        audit = self.env['flexi.barcode.audit.log'].search([
            ('res_model', '=', event._name),
            ('res_id', '=', event.id),
        ])
        self.assertEqual(len(audit), 1)
        self.assertEqual(audit.result, 'found')

    def test_lookup_by_internal_reference(self):
        event = self.env['flexi.barcode.scan.event'].register_scan('SKU-001')
        self.assertEqual(event.result, 'found')
        self.assertEqual(event.matched_by, 'internal_reference')
        self.assertEqual(event.product_id, self.product)

    def test_lookup_by_packaging_barcode(self):
        if 'product.uom' in self.env and 'barcode' in self.env['product.uom']._fields:
            self.env['product.uom'].create({
                'product_id': self.product.id,
                'uom_id': self.unit.id,
                'barcode': 'FLEXI-PACK-001',
            })
        else:
            self.env['product.packaging'].create({
                'name': 'Flexi Pack',
                'product_id': self.product.id,
                'qty': 1,
                'barcode': 'FLEXI-PACK-001',
            })
        event = self.env['flexi.barcode.scan.event'].register_scan('FLEXI-PACK-001')
        self.assertEqual(event.result, 'found')
        self.assertEqual(event.matched_by, 'packaging')
        self.assertEqual(event.product_id, self.product)

    def test_unknown_barcode(self):
        event = self.env['flexi.barcode.scan.event'].register_scan('DOES-NOT-EXIST')
        self.assertEqual(event.result, 'unknown')
        self.assertFalse(event.product_id)

    def test_duplicate_internal_reference_is_ambiguous(self):
        self.env['product.product'].create({
            'name': 'Second Goods',
            'default_code': 'SKU-DUP',
            'type': 'consu',
        })
        self.env['product.product'].create({
            'name': 'Third Goods',
            'default_code': 'SKU-DUP',
            'type': 'consu',
        })
        event = self.env['flexi.barcode.scan.event'].register_scan('SKU-DUP')
        self.assertEqual(event.result, 'ambiguous')
        self.assertFalse(event.product_id)

    def test_duplicate_scan_window(self):
        self.env.company.flexi_barcode_duplicate_window = 30
        device = self.env['flexi.barcode.device'].create({
            'name': 'Counter',
            'identifier': 'counter-1',
            'company_id': self.env.company.id,
        })
        first = self.env['flexi.barcode.scan.event'].register_scan(
            'FLEXI-BC-001', device_identifier='counter-1',
        )
        second = self.env['flexi.barcode.scan.event'].register_scan(
            'FLEXI-BC-001', device_identifier='counter-1',
        )
        self.assertEqual(first.result, 'found')
        self.assertEqual(second.result, 'duplicate_scan')
        self.assertEqual(second.product_id, self.product)
        self.assertEqual(device.last_seen.date(), first.scanned_at.date())
        accepted = self.env['flexi.barcode.scan.event'].search_count([
            ('barcode', '=', 'FLEXI-BC-001'),
            ('device_id', '=', device.id),
            ('result', '=', 'found'),
        ])
        self.assertEqual(accepted, 1)

    def test_other_company_product_is_unknown(self):
        other = self.env['res.company'].create({'name': 'Other Barcode Co'})
        self.env['product.product'].create({
            'name': 'Private Goods',
            'barcode': 'FLEXI-PRIVATE',
            'company_id': other.id,
            'type': 'consu',
        })
        event = self.env['flexi.barcode.scan.event'].register_scan('FLEXI-PRIVATE')
        self.assertEqual(event.result, 'unknown')

    def test_last_digits_of_a_barcode_find_one_product(self):
        self.env['product.product'].create({
            'name': 'Suffix Goods',
            'barcode': '6221234567890',
            'type': 'consu',
        })
        for code in ('67890', '567890'):
            event = self.env['flexi.barcode.scan.event'].register_scan(code)
            self.assertEqual(event.result, 'found', code)
            self.assertEqual(event.product_id.barcode, '6221234567890')
        short = self.env['flexi.barcode.scan.event'].register_scan('7890')
        self.assertEqual(short.result, 'unknown')
        self.env['product.product'].create({
            'name': 'Other Suffix',
            'barcode': '1000055555',
            'type': 'consu',
        })
        self.env['product.product'].create({
            'name': 'Second Suffix',
            'barcode': '2000055555',
            'type': 'consu',
        })
        clash = self.env['flexi.barcode.scan.event'].register_scan('55555')
        self.assertEqual(clash.result, 'ambiguous')


@tagged('post_install', '-at_install')
class TestFlexiBarcodeUpcEan(FlexiBarcodeCase):

    def test_upc_a_and_its_ean_13_form_find_the_same_product(self):
        company = self.env.company
        upc = self.env['product.product'].create({'name': 'UPC product', 'barcode': '012345678905'})
        Product = self.env['product.product']
        for code in ('012345678905', '0012345678905'):
            products, result, matched = Product.flexi_barcode_find(code, company)
            self.assertEqual((products, result, matched), (upc, 'found', 'barcode'), code)
        ean = self.env['product.product'].create({'name': 'EAN product', 'barcode': '0098765432109'})
        products, result, _matched = Product.flexi_barcode_find('098765432109', company)
        self.assertEqual((products, result), (ean, 'found'))
