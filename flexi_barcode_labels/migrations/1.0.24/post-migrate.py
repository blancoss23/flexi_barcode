# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.
"""Labels that printed a pricelist price before "Price from" existed keep doing so."""


def migrate(cr, version):
    if not version:
        return
    cr.execute("""
        UPDATE flexi_barcode_label_template
           SET price_source = 'pricelist'
         WHERE show_price AND pricelist_id IS NOT NULL
    """)
    cr.execute("""
        UPDATE res_company
           SET flexi_barcode_label_price_source = 'pricelist'
         WHERE flexi_barcode_label_show_price AND flexi_barcode_label_pricelist_id IS NOT NULL
    """)
