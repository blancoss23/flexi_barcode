# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

import io

from reportlab.graphics.barcode import code128
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfgen import canvas

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import float_round

from . import label_text

PRICE_MODES = ('none', 'list', 'pricelist')


class FlexiBarcodeLabelTemplate(models.Model):
    _name = 'flexi.barcode.label.template'
    _description = 'Barcode Label Template'
    _order = 'name, id'

    name = fields.Char(required=True)
    company_id = fields.Many2one(
        'res.company',
        required=True,
        default=lambda self: self.env.company,
        index=True,
    )
    width_mm = fields.Float(
        string='Width (mm)',
        required=True,
        default=lambda self: self.env.company.flexi_barcode_label_width_mm or 50.0,
    )
    height_mm = fields.Float(
        string='Height (mm)',
        required=True,
        default=lambda self: self.env.company.flexi_barcode_label_height_mm or 30.0,
    )
    margin_mm = fields.Float(
        string='Margin (mm)',
        required=True,
        default=lambda self: self.env.company.flexi_barcode_label_margin_mm or 2.0,
    )
    copies = fields.Integer(
        required=True,
        default=lambda self: self.env.company.flexi_barcode_label_copies or 1,
    )
    batch_qty = fields.Integer(
        string='Batch Quantity',
        required=True,
        default=lambda self: self.env.company.flexi_barcode_label_batch_qty or 1,
    )
    dpi = fields.Integer(
        string='Printer DPI',
        required=True,
        default=lambda self: self.env.company.flexi_barcode_label_dpi or 203,
    )
    show_price = fields.Boolean(
        string='Print Price',
        default=lambda self: self.env.company.flexi_barcode_label_show_price,
    )
    price_source = fields.Selection(
        [('list', 'Sales price'), ('pricelist', 'Pricelist price')],
        string='Price from',
        required=True,
        default=lambda self: self.env.company.flexi_barcode_label_price_source or 'list',
        help='Sales price is the price on the product form. Pricelist uses the pricelist below.',
    )
    pricelist_id = fields.Many2one(
        'product.pricelist',
        string='Pricelist',
        check_company=True,
        default=lambda self: self.env.company.flexi_barcode_label_pricelist_id,
    )

    @api.model_create_multi
    def create(self, vals_list):
        # A template given a pricelist without saying where the price comes
        # from prints that pricelist, as templates did before "Price from".
        for vals in vals_list:
            if vals.get('pricelist_id') and 'price_source' not in vals:
                vals['price_source'] = 'pricelist'
        return super().create(vals_list)

    @api.constrains(
        'width_mm', 'height_mm', 'margin_mm', 'copies', 'batch_qty', 'dpi',
        'show_price', 'pricelist_id', 'price_source',
    )
    def _flexi_barcode_check_template_geometry(self):
        checker = self.env['res.company']
        for template in self:
            checker._flexi_barcode_check_label_geometry(
                template.width_mm,
                template.height_mm,
                template.margin_mm,
                template.copies,
                template.batch_qty,
                template.dpi,
                template.show_price,
                template.pricelist_id,
                template.price_source,
            )

    def _flexi_barcode_price_mode(self, price_mode=None, pricelist=None):
        """(mode, pricelist) used for this print. The app may choose; the template is the default."""
        self.ensure_one()
        if price_mode is None:
            if not self.show_price:
                return 'none', self.env['product.pricelist']
            price_mode = self.price_source or 'list'
            pricelist = pricelist or self.pricelist_id
        if price_mode not in PRICE_MODES:
            raise UserError(self.env._('Choose no price, the sales price or a pricelist.'))
        pricelist = pricelist or self.pricelist_id or self.env['product.pricelist']
        if price_mode == 'pricelist' and not pricelist:
            raise UserError(self.env._('Select a pricelist before printing a pricelist price on the label.'))
        return price_mode, pricelist

    def flexi_barcode_label_rows(self, products, price_mode=None, pricelist=None, quantity=None):
        """Rows to print. Price is computed here (sales price or pricelist), never sent in."""
        self.ensure_one()
        self._flexi_barcode_check_operator()
        products = products if getattr(products, '_name', None) == 'product.product' else self.env['product.product'].browse(products)
        if not products:
            raise UserError(self.env._('Select at least one product.'))
        price_mode, pricelist = self._flexi_barcode_price_mode(price_mode, pricelist)
        rows = []
        for product in products:
            if product.company_id and product.company_id != self.company_id:
                raise UserError(self.env._('This product belongs to another company.'))
            code = product.barcode or product.default_code
            if not code:
                raise UserError(self.env._(
                    'Product %(product)s has no barcode or internal reference to encode.',
                    product=product.display_name,
                ))
            price = ''
            if price_mode == 'list':
                price = self._flexi_barcode_money_text(product.lst_price, self.company_id.currency_id)
            elif price_mode == 'pricelist':
                price = self._flexi_barcode_price_text(product, pricelist)
            rows.append({
                'name': product.name or '',
                'variant': ', '.join(product.product_template_attribute_value_ids.mapped('name')) if 'product_template_attribute_value_ids' in product._fields else '',
                'default_code': product.default_code or '',
                'barcode': code,
                'show_price': bool(price),
                'price': price,
            })
        repeat = int(quantity) if quantity else self.copies * self.batch_qty
        repeat = max(1, min(repeat, 500))
        return [row for row in rows for _repeat in range(repeat)]

    def flexi_barcode_render_pdf(self, products, price_mode=None, pricelist=None, quantity=None):
        """One PDF page per label. Page size is the template width and height."""
        self.ensure_one()
        rows = self.flexi_barcode_label_rows(products, price_mode=price_mode, pricelist=pricelist, quantity=quantity)
        width_pt = self.width_mm * mm
        height_pt = self.height_mm * mm
        margin_pt = self.margin_mm * mm
        buffer = io.BytesIO()
        pdf = canvas.Canvas(buffer, pagesize=(width_pt, height_pt), pageCompression=0)
        for index, row in enumerate(rows):
            if index:
                pdf.showPage()
            self._flexi_barcode_draw_page(pdf, row, width_pt, height_pt, margin_pt)
        pdf.save()
        return buffer.getvalue()

    def flexi_barcode_render_zpl(self, products):
        """ZPL text. The barcode command contains the product barcode and nothing else."""
        self.ensure_one()
        rows = self.flexi_barcode_label_rows(products)
        width_dots = self._flexi_barcode_dots(self.width_mm)
        height_dots = self._flexi_barcode_dots(self.height_mm)
        margin_dots = self._flexi_barcode_dots(self.margin_mm)
        blocks = [
            self._flexi_barcode_zpl_block(row, width_dots, height_dots, margin_dots)
            for row in rows
        ]
        return ''.join(blocks)

    def flexi_barcode_render_html(self, products):
        self.ensure_one()
        return self.env['ir.qweb']._render('flexi_barcode_labels.label_document', {
            'labels': self.flexi_barcode_label_rows(products),
        })

    def _flexi_barcode_price_text(self, product, pricelist=None):
        """Unit price from the pricelist. Caller values are not read."""
        self.ensure_one()
        pricelist = pricelist or self.pricelist_id
        amount = pricelist._get_product_price(product, 1.0)
        return self._flexi_barcode_money_text(amount, pricelist.currency_id)

    @api.model
    def _flexi_barcode_money_text(self, amount, currency):
        """The amount as Odoo shows it: the currency symbol, before or after
        the number as set on the currency (e.g. "$ 10.00", "49.50 د.إ")."""
        digits = currency.decimal_places if currency else 2
        rounded = float_round(amount, precision_digits=digits)
        number = f'{rounded:,.{digits}f}'
        symbol = (currency.symbol or currency.name or '') if currency else ''
        if not symbol:
            return number
        if currency.position == 'before':
            return f'{symbol} {number}'
        return f'{number} {symbol}'

    def _flexi_barcode_dots(self, millimeters):
        self.ensure_one()
        return int(round(millimeters * self.dpi / 25.4))

    def _flexi_barcode_draw_page(self, pdf, row, width_pt, height_pt, margin_pt):
        """A retail label: bold name, small reference, a barcode as wide as the
        label allows, the code under it and the price in a dark tag.
        Arabic names are joined and drawn right to left."""
        regular, bold = label_text.register_fonts()
        # Codes and prices in Latin script use the PDF base fonts: they stay
        # searchable text in the PDF and print crisply on thermal printers.
        code_font = regular if label_text.is_rtl(row['default_code']) else 'Helvetica'
        price_font = bold if label_text.is_rtl(row['price']) else 'Helvetica-Bold'
        ink = (0.067, 0.094, 0.153)
        muted = (0.42, 0.45, 0.50)
        left = margin_pt
        right = width_pt - margin_pt
        inner = right - left
        top = height_pt - margin_pt
        bottom = margin_pt
        usable = top - bottom
        name = row['name'] + (' (%s)' % row['variant'] if row.get('variant') else '')
        rtl = label_text.is_rtl(name)

        # Name: largest size (2 lines max) that fits the label width.
        name_size = max(5.5, min(11.0, usable * 0.16))
        while True:
            lines, fits = label_text.fit_lines(name, bold, name_size, inner, 2)
            if fits or name_size <= 5.5:
                break
            name_size -= 0.5
        cursor = top - name_size * 0.95
        pdf.setFillColorRGB(*ink)
        pdf.setFont(bold, name_size)
        for line in lines:
            text = label_text.visual(line)
            if rtl:
                pdf.drawRightString(right, cursor, text)
            else:
                pdf.drawString(left, cursor, text)
            cursor -= name_size * 1.12

        small = max(5.0, min(7.0, usable * 0.09))
        if row['default_code'] and row['default_code'] != row['barcode']:
            pdf.setFont(code_font, small)
            pdf.setFillColorRGB(*muted)
            text = label_text.visual(row['default_code'])
            if rtl:
                pdf.drawRightString(right, cursor + name_size * 0.12, text)
            else:
                pdf.drawString(left, cursor + name_size * 0.12, text)
            cursor -= small * 1.05

        # Bottom row: the code (left) and the price tag (right).
        price = row['price'] if row['show_price'] else ''
        price_size = max(7.0, min(14.0, usable * 0.2)) if price else 0
        row_height = max(small * 1.5, price_size * 1.45) if price else small * 1.4
        pdf.setFont('Helvetica', small)
        pdf.setFillColorRGB(*ink)
        code_y = bottom + (row_height - small) / 2.0
        if price:
            pdf.setFont(price_font, price_size)
            # A price reads left to right like in Odoo; an Arabic symbol is only joined.
            price_text = label_text.ltr_with_arabic(price)
            tag_w = min(inner * 0.62, pdfmetrics.stringWidth(price_text, price_font, price_size) + price_size * 1.0)
            while tag_w >= inner * 0.62 and price_size > 6.5:
                price_size -= 0.5
                pdf.setFont(price_font, price_size)
                tag_w = min(inner * 0.62, pdfmetrics.stringWidth(price_text, price_font, price_size) + price_size * 1.0)
            tag_h = price_size * 1.45
            pdf.setFillColorRGB(*ink)
            pdf.roundRect(right - tag_w, bottom, tag_w, tag_h, min(tag_h / 2.0, 2.2 * mm), stroke=0, fill=1)
            pdf.setFillColorRGB(1, 1, 1)
            pdf.drawCentredString(right - tag_w / 2.0, bottom + (tag_h - price_size) / 2.0 + price_size * 0.14, price_text)
            pdf.setFillColorRGB(*ink)
            pdf.setFont('Helvetica', small)
            pdf.drawString(left, code_y, self._flexi_barcode_pdf_text(row['barcode']))
        else:
            pdf.drawCentredString(width_pt / 2.0, code_y, self._flexi_barcode_pdf_text(row['barcode']))

        # Barcode fills the space left between the text and the bottom row.
        gap = 1.2 * mm if usable > 20 * mm else 0.6 * mm
        bar_top = cursor + name_size * 0.35 - gap
        bar_bottom = bottom + row_height + gap * 0.6
        bar_height = max(4 * mm, bar_top - bar_bottom)
        quiet = min(2.5 * mm, inner * 0.06)
        barcode = code128.Code128(
            row['barcode'],
            barHeight=bar_height,
            barWidth=1.0,
            humanReadable=False,
            quiet=False,
        )
        target = inner - 2 * quiet
        if barcode.width:
            barcode.barWidth = max(0.36, min(1.6, target / barcode.width))
            barcode = code128.Code128(
                row['barcode'],
                barHeight=bar_height,
                barWidth=barcode.barWidth,
                humanReadable=False,
                quiet=False,
            )
        barcode.drawOn(pdf, (width_pt - barcode.width) / 2.0, bar_bottom)

    def _flexi_barcode_zpl_block(self, row, width_dots, height_dots, margin_dots):
        name_y = margin_dots
        code_y = margin_dots + 28
        barcode_y = margin_dots + 52
        lines = [
            '^XA',
            f'^PW{width_dots}',
            f'^LL{height_dots}',
            f'^FO{margin_dots},{name_y}^A0N,22,22^FD{self._flexi_barcode_zpl_text(row["name"])}^FS',
            f'^FO{margin_dots},{code_y}^A0N,18,18^FD{self._flexi_barcode_zpl_text(row["default_code"])}^FS',
            f'^FO{margin_dots},{barcode_y}^BCN,70,N,N,N^FD{self._flexi_barcode_zpl_text(row["barcode"])}^FS',
        ]
        if row['show_price'] and row['price']:
            price_y = min(barcode_y + 90, max(height_dots - margin_dots - 24, barcode_y + 74))
            lines.append(
                f'^FO{margin_dots},{price_y}^A0N,22,22^FD{self._flexi_barcode_zpl_text(row["price"])}^FS'
            )
        lines.append('^XZ')
        return '\n'.join(lines) + '\n'

    @api.model
    def _flexi_barcode_pdf_text(self, value):
        return (value or '').encode('latin-1', 'replace').decode('latin-1')

    @api.model
    def _flexi_barcode_zpl_text(self, value):
        return (value or '').replace('^', ' ').replace('~', ' ').replace('\n', ' ').replace('\r', ' ')

    def _flexi_barcode_check_operator(self):
        user = self.env.user
        if user._is_superuser() or user.has_group('flexi_barcode_core.group_barcode_user'):
            return
        raise AccessError(self.env._('You are not allowed to print barcode labels.'))
