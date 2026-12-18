# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

{
    'name': 'Flexi Barcode Sales',
    'version': '18.0.1.0.26',
    'category': 'Sales/Sales',
    'summary': 'Barcode sale order lines with pricelist prices',
    'description': """
Barcode entry on sales orders.

A scan resolves the product through Flexi Barcode lookup and adds or
updates a sale order line. The price is the order pricelist price.
On-hand and forecast quantities are shown separately and are not the
ordered quantity. Taxes and invoices stay on the standard sales flow.
    """,
    'author': 'Flexiware Technology',
    'images': ['static/description/banner.png'],
    'maintainer': 'Flexiware Technology',
    'website': 'https://flexiware.tech',
    'support': 'info@flexiware.tech',
    'license': 'LGPL-3',
    'depends': ['flexi_barcode_core', 'sale'],
    'data': [
        'security/ir.model.access.csv',
        'security/flexi_barcode_company_rules.xml',
        'data/flexi_barcode_sales_data.xml',
        'views/flexi_barcode_sale_scan_views.xml',
        'views/sale_order_views.xml',
    ],
    'installable': True,
    'application': False,
}
