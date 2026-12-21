# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

{
    'name': 'Flexi Barcode Core',
    'version': '18.0.1.0.27',
    'category': 'Inventory/Inventory',
    'summary': 'Barcode lookup, devices, and audit for Flexi Barcode',
    'description': """
Flexi Barcode core.

Product lookup uses the standard product barcode, packaging barcode
(product.uom), and internal reference. It does not keep a second product
database.
    """,
    'author': 'Flexiware Technology',
    'images': ['static/description/banner.png'],
    'maintainer': 'Flexiware Technology',
    'website': 'https://flexiware.tech',
    'support': 'info@flexiware.tech',
    'license': 'LGPL-3',
    'depends': ['stock'],
    'data': [
        'security/flexi_barcode_security.xml',
        'security/ir.model.access.csv',
        'security/flexi_barcode_company_rules.xml',
        'views/flexi_barcode_device_views.xml',
        'views/flexi_barcode_scan_event_views.xml',
        'views/flexi_barcode_audit_log_views.xml',
        'views/res_config_settings_views.xml',
        'views/res_users_views.xml',
        'views/flexi_barcode_dashboard.xml',
        'views/menus.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'flexi_barcode_core/static/src/dashboard/dashboard.js',
            'flexi_barcode_core/static/src/dashboard/dashboard.xml',
            'flexi_barcode_core/static/src/dashboard/dashboard.scss',
        ],
        'web.assets_web_dark': [
            'flexi_barcode_core/static/src/dashboard/dashboard.dark.scss',
        ],
    },
    'post_init_hook': '_flexi_barcode_post_init',
    'installable': True,
    'application': False,
}
