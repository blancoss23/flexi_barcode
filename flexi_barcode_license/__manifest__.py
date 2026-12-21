# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

{
    'name': 'Flexi Barcode License',
    'version': '20.0.1.0.27',
    'category': 'Inventory/Inventory',
    'summary': 'Customer-side Flexi Barcode subscription enforcement against CRM',
    'description': """
Stores the Flexiware license key on the customer database and checks
https://crm.flexiware.tech (or a configured vendor URL). When the
subscription is expired, suspended, or missing, Flexi Barcode features
are locked until renewed. The commercial cap is the number of active
scanning devices. Zero means no cap.

Do not install a vendor subscription register on customer databases.
The source of truth is the FlexiWare CRM.
    """,
    'author': 'Flexiware Technology',
    'images': ['static/description/banner.png'],
    'maintainer': 'Flexiware Technology',
    'website': 'https://flexiware.tech',
    'support': 'info@flexiware.tech',
    'license': 'LGPL-3',
    'depends': ['flexi_barcode_core'],
    'data': [
        'data/ir_cron.xml',
        'views/res_config_settings_views.xml',
    ],
    'installable': True,
    'application': False,
}
