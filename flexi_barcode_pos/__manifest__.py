# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

{
    'name': 'Flexi Barcode POS',
    'version': '18.0.1.0.27',
    'category': 'Sales/Point of Sale',
    'summary': 'Configurable repeated barcode scans in Point of Sale',
    'description': """
Point of Sale scan behavior.

A repeated scan adds one, replaces the quantity, or only selects the
existing line. The choice is stored on the POS configuration. Prices stay
on the POS pricelist. Payments stay on the native POS payment screen.
This module does not add a second offline accounting flow.
    """,
    'author': 'Flexiware Technology',
    'images': ['static/description/banner.png'],
    'maintainer': 'Flexiware Technology',
    'website': 'https://flexiware.tech',
    'support': 'info@flexiware.tech',
    'license': 'LGPL-3',
    'depends': ['flexi_barcode_core', 'point_of_sale'],
    'data': [
        'views/res_config_settings_views.xml',
    ],
    'assets': {
        'point_of_sale._assets_pos': [
            'flexi_barcode_pos/static/src/app/flexi_barcode_scan_behavior.js',
            'flexi_barcode_pos/static/src/app/product_screen.xml',
            'flexi_barcode_pos/static/src/app/product_screen.scss',
        ],
    },
    'installable': True,
    'application': False,
}
