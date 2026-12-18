# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

from odoo import api, models


class ProductProduct(models.Model):
    _inherit = 'product.product'

    @api.model
    def flexi_barcode_find(self, code, company):
        """Resolve a scan against standard product identifiers.

        Search order is product barcode, packaging barcode (``product.uom``),
        then internal reference. A typed code of 5 or 6 digits also matches the
        end of one product barcode. Products of another company are ignored.
        Shared products (no company) remain visible.

        Returns ``(products, result, matched_by)``. ``result`` is ``found``,
        ``ambiguous``, or ``unknown``.
        """
        code = (code or '').strip()
        empty = self.browse()
        if not code or not company:
            return empty, 'unknown', False

        barcodes = self.flexi_barcode_variants(code)
        products = self._flexi_barcode_search_company(
            [('barcode', 'in', barcodes)], company,
        )
        if len(products) > 1:
            exact = products.filtered(lambda product: product.barcode == code)
            if len(exact) == 1:
                return exact, 'found', 'barcode'
            return products, 'ambiguous', 'barcode'
        if len(products) == 1:
            return products, 'found', 'barcode'

        if 'product.uom' in self.env and 'barcode' in self.env['product.uom']._fields:
            packagings = self.env['product.uom'].search([('barcode', 'in', barcodes)], limit=2)
        else:
            packagings = self.env['product.packaging'].search([('barcode', 'in', barcodes)], limit=2)
        products = packagings.product_id.filtered(
            lambda product: not product.company_id or product.company_id == company
        )
        if len(products) > 1:
            return products, 'ambiguous', 'packaging'
        if len(products) == 1:
            return products, 'found', 'packaging'

        products = self._flexi_barcode_search_company(
            [('default_code', '=', code)], company,
        )
        if len(products) > 1:
            return products, 'ambiguous', 'internal_reference'
        if len(products) == 1:
            return products, 'found', 'internal_reference'
        if code.isdigit() and len(code) in (5, 6):
            products = self._flexi_barcode_search_company(
                [('barcode', '=like', '%%%s' % code)], company,
            )
            if len(products) > 1:
                return products, 'ambiguous', 'barcode'
            if len(products) == 1:
                return products, 'found', 'barcode'
        return empty, 'unknown', False

    @api.model
    def flexi_barcode_variants(self, code):
        """The code and its UPC-A / EAN-13 twin. A 12-digit UPC-A barcode is the
        EAN-13 with a leading 0, and phones read it either way (an iPhone adds
        the 0, Android does not), so both forms find the same product."""
        variants = [code]
        if code.isdigit():
            if len(code) == 13 and code.startswith('0'):
                variants.append(code[1:])
            elif len(code) == 12:
                variants.append('0' + code)
        return variants

    @api.model
    def _flexi_barcode_search_company(self, domain, company):
        return self.with_company(company).search(
            domain + [
                '|',
                ('company_id', '=', False),
                ('company_id', '=', company.id),
            ],
            limit=2,
        )
