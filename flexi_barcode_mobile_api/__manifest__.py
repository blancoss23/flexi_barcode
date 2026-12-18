# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

{
    'name': 'Flexi Barcode Mobile API',
    'version': '18.0.1.0.26',
    'category': 'Inventory/Inventory',
    'summary': 'Authenticated HTTP API for the Flexi Barcode mobile client',
    'description': """
HTTP API for the Flexi Barcode mobile client.

Routes live under /flexi_barcode/v1/. Bearer tokens are stored as hashes.
Operational routes refuse an inactive subscription with SUBSCRIPTION_INACTIVE.
The subscription status route stays available so the client can show the reason.
Client company and stock quantity values are not applied.
A POS line price or discount is stored only when that register allows it.
    """,
    'author': 'Flexiware Technology',
    'images': ['static/description/banner.png'],
    'maintainer': 'Flexiware Technology',
    'website': 'https://flexiware.tech',
    'support': 'info@flexiware.tech',
    'license': 'LGPL-3',
    'depends': ['flexi_barcode_core', 'flexi_barcode_license'],
    'data': [
        'security/ir.model.access.csv',
        'security/flexi_barcode_company_rules.xml',
        'data/flexi_barcode_push_cron.xml',
        'views/flexi_barcode_push_views.xml',
    ],
    'installable': True,
    'application': False,
}
