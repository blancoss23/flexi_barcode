# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

from odoo.tests import tagged

from odoo.addons.flexi_barcode_core.tests.common import FlexiBarcodeCase


@tagged('post_install', '-at_install')
class TestFlexiBarcodePos(FlexiBarcodeCase):

    def test_repeated_scan_is_a_shop_setting(self):
        config = self.env['pos.config'].create({'name': 'Flexi Shop'})
        self.assertEqual(config.flexi_barcode_scan_behavior, 'increment')
        config.flexi_barcode_scan_behavior = 'notify'
        self.assertEqual(config.flexi_barcode_scan_behavior, 'notify')
        settings = self.env['res.config.settings'].create({
            'pos_config_id': config.id,
            'pos_flexi_barcode_scan_behavior': 'replace',
        })
        settings.execute()
        self.assertEqual(config.flexi_barcode_scan_behavior, 'replace')
        self.assertTrue(config.payment_method_ids)
