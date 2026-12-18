# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

import io

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged
from odoo.tools.pdf import PdfFileReader

from odoo.addons.flexi_barcode_core.tests.common import FlexiBarcodeCase, flexi_barcode_groups


def _dots(millimeters, dpi):
    return int(round(millimeters * dpi / 25.4))


@tagged('post_install', '-at_install')
class TestFlexiBarcodeLabels(FlexiBarcodeCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.product = cls.env['product.product'].create({
            'name': 'Flexi Label Goods',
            'type': 'consu',
            'barcode': 'FLEXI-LABEL',
            'default_code': 'FL-1',
            'lst_price': 10.0,
        })
        cls.pricelist = cls.env['product.pricelist'].create({
            'name': 'Flexi Label Prices',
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
        cls.operator = cls.env['res.users'].create({
            'name': 'Barcode Label Operator',
            'login': 'flexi_barcode_operator_labels',
            'company_id': cls.env.company.id,
            'company_ids': [Command.set([cls.env.company.id])],
            **flexi_barcode_groups(cls.env, ['flexi_barcode_core.group_barcode_user']),
        })

    def test_pdf_page_matches_template_geometry(self):
        company = self.env.company
        company.write({
            'flexi_barcode_label_width_mm': 40.0,
            'flexi_barcode_label_height_mm': 25.0,
            'flexi_barcode_label_margin_mm': 3.0,
            'flexi_barcode_label_copies': 2,
            'flexi_barcode_label_batch_qty': 1,
        })
        template = self.env['flexi.barcode.label.template'].create({
            'name': 'From company defaults',
        })
        self.assertEqual(template.width_mm, 40.0)
        self.assertEqual(template.height_mm, 25.0)
        self.assertEqual(template.copies, 2)
        pdf = template.flexi_barcode_render_pdf(self.product)
        self.assertTrue(pdf.startswith(b'%PDF'))
        reader = PdfFileReader(io.BytesIO(pdf))
        self.assertEqual(len(reader.pages), 2)
        page = reader.pages[0]
        self.assertAlmostEqual(float(page.mediabox.width), 40.0 * 72.0 / 25.4, places=2)
        self.assertAlmostEqual(float(page.mediabox.height), 25.0 * 72.0 / 25.4, places=2)
        self.assertIn(b'FLEXI-LABEL', pdf)
        self.assertIn(b'FL-1', pdf)
        wizard = self.env['flexi.barcode.label.print'].create({
            'template_id': template.id,
            'product_ids': [Command.set(self.product.ids)],
        })
        rendered, report_type = self.env['ir.actions.report']._render_qweb_pdf(
            'flexi_barcode_labels.action_report_label',
            res_ids=wizard.ids,
        )
        self.assertEqual(report_type, 'pdf')
        report_reader = PdfFileReader(io.BytesIO(rendered))
        self.assertEqual(len(report_reader.pages), 2)
        self.assertAlmostEqual(float(report_reader.pages[0].mediabox.width), 40.0 * 72.0 / 25.4, places=2)

    def test_zpl_encodes_barcode_and_repeats_the_batch(self):
        template = self.env['flexi.barcode.label.template'].create({
            'name': 'ZPL 50x30',
            'width_mm': 50.0,
            'height_mm': 30.0,
            'margin_mm': 2.0,
            'copies': 2,
            'batch_qty': 3,
            'dpi': 203,
        })
        zpl = template.with_user(self.operator).flexi_barcode_render_zpl(self.product)
        self.assertEqual(zpl.count('^XA'), 6)
        self.assertEqual(zpl.count('^XZ'), 6)
        self.assertIn('^FDFLEXI-LABEL^FS', zpl)
        self.assertIn('^BCN,70,N,N,N^FDFLEXI-LABEL^FS', zpl)
        self.assertIn(f'^PW{_dots(50.0, 203)}', zpl)
        self.assertIn(f'^LL{_dots(30.0, 203)}', zpl)
        self.assertIn(f'^FO{_dots(2.0, 203)},', zpl)
        self.assertIn('Flexi Label Goods', zpl)
        self.assertIn('FL-1', zpl)
        self.assertNotIn('price', template.flexi_barcode_render_zpl.__code__.co_varnames)

    def test_price_comes_from_the_pricelist(self):
        template = self.env['flexi.barcode.label.template'].create({
            'name': 'Priced label',
            'show_price': True,
            'pricelist_id': self.pricelist.id,
            'copies': 1,
            'batch_qty': 1,
        })
        priced = template.with_context(flexi_barcode_label_price=999.99)
        zpl = priced.flexi_barcode_render_zpl(self.product)
        pdf = priced.flexi_barcode_render_pdf(self.product)
        html = str(priced.flexi_barcode_render_html(self.product))
        for payload in (zpl, html):
            self.assertIn('7.50', payload)
            self.assertNotIn('10.00', payload)
            self.assertNotIn('999.99', payload)
        self.assertIn(b'7.50', pdf)
        self.assertNotIn(b'10.00', pdf)
        self.assertNotIn(b'999.99', pdf)
        self.assertNotIn('price', self.env['flexi.barcode.label.print']._fields)
        wizard = self.env['flexi.barcode.label.print'].with_context(flexi_barcode_label_price=999.99).create({
            'template_id': template.id,
            'product_ids': [Command.set(self.product.ids)],
        })
        report_html, report_type = self.env['ir.actions.report']._render_qweb_html(
            'flexi_barcode_labels.action_report_label',
            wizard.ids,
        )
        report_html = report_html.decode() if isinstance(report_html, bytes) else str(report_html)
        self.assertEqual(report_type, 'html')
        self.assertIn('FLEXI-LABEL', report_html)
        self.assertIn('7.50', report_html)
        self.assertNotIn('999.99', report_html)

    def test_product_without_barcode_is_rejected(self):
        bare = self.env['product.product'].create({
            'name': 'No Barcode',
            'type': 'consu',
        })
        template = self.env['flexi.barcode.label.template'].create({'name': 'Reject empty'})
        with self.assertRaises(UserError):
            template.flexi_barcode_render_zpl(bare)

    def test_margin_must_leave_room_for_the_barcode(self):
        template = self.env['flexi.barcode.label.template'].create({'name': 'Tight'})
        with self.assertRaises(ValidationError):
            template.write({'margin_mm': 40.0})

    def test_user_without_group_cannot_print(self):
        plain = self.env['res.users'].create({
            'name': 'Plain Label User',
            'login': 'flexi_barcode_plain_labels',
            'company_id': self.env.company.id,
            'company_ids': [Command.set([self.env.company.id])],
            **flexi_barcode_groups(self.env, ['base.group_user']),
        })
        template = self.env['flexi.barcode.label.template'].create({'name': 'Restricted'})
        with self.assertRaises(AccessError):
            template.with_user(plain).flexi_barcode_render_pdf(self.product)

    def test_sales_price_without_a_pricelist(self):
        template = self.env['flexi.barcode.label.template'].create({
            'name': 'Sales price label',
            'show_price': True,
            'price_source': 'list',
        })
        self.assertFalse(template.pricelist_id)
        rows = template.flexi_barcode_label_rows(self.product)
        self.assertIn('10.00', rows[0]['price'])
        # The app may choose the pricelist for one print.
        rows = template.flexi_barcode_label_rows(self.product, price_mode='pricelist', pricelist=self.pricelist, quantity=3)
        self.assertEqual(len(rows), 3)
        self.assertIn('7.50', rows[0]['price'])
        rows = template.flexi_barcode_label_rows(self.product, price_mode='none')
        self.assertFalse(rows[0]['show_price'])
        with self.assertRaises(ValidationError):
            template.write({'price_source': 'pricelist'})

    def test_arabic_name_and_reference_only_product_print(self):
        product = self.env['product.product'].create({
            'name': 'زيت الورد الطبيعي Rose Oil',
            'type': 'consu',
            'default_code': 'ROSE-50',
            'lst_price': 25.0,
        })
        template = self.env['flexi.barcode.label.template'].create({
            'name': 'Arabic label',
            'show_price': True,
            'price_source': 'list',
        })
        pdf = template.flexi_barcode_render_pdf(product)
        self.assertTrue(pdf.startswith(b'%PDF'))
        self.assertIn(b'IBMPlexSansArabic', pdf)
        rows = template.flexi_barcode_label_rows(product)
        self.assertEqual(rows[0]['barcode'], 'ROSE-50')

    def test_price_uses_the_odoo_currency_symbol_and_position(self):
        Template = self.env['flexi.barcode.label.template']
        currency = self.env.company.currency_id
        before = Template._flexi_barcode_money_text(10.0, currency)
        if currency.position == 'before':
            self.assertTrue(before.startswith(currency.symbol))
        else:
            self.assertTrue(before.endswith(currency.symbol))
        aed = self.env['res.currency'].with_context(active_test=False).search([('name', '=', 'AED')], limit=1)
        if aed:
            aed.write({'symbol': 'د.إ', 'position': 'after'})
            self.assertEqual(Template._flexi_barcode_money_text(49.5, aed), '49.50 د.إ')
            template = Template.create({'name': 'AED label', 'show_price': True, 'price_source': 'list'})
            self.env.company.currency_id  # the label PDF still renders with an Arabic symbol
            pdf = template.flexi_barcode_render_pdf(self.product, price_mode='pricelist', pricelist=self.env['product.pricelist'].create({'name': 'AED list', 'currency_id': aed.id}))
            self.assertTrue(pdf.startswith(b'%PDF'))
