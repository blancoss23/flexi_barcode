# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

{
    'name': 'Flexi Barcode Inventory',
    'version': '18.0.1.0.27',
    'category': 'Inventory/Inventory',
    'summary': 'Barcode receipts, transfers, deliveries, and physical counts',
    'description': """
Barcode-assisted inventory.

Receipts, internal transfers, and deliveries are stock pickings.
Physical counts apply through stock.quant inventory adjustment, which
posts stock moves. Quants are not edited directly.
    """,
    'author': 'Flexiware Technology',
    'images': ['static/description/banner.png'],
    'maintainer': 'Flexiware Technology',
    'website': 'https://flexiware.tech',
    'support': 'info@flexiware.tech',
    'license': 'LGPL-3',
    'depends': ['flexi_barcode_core', 'product_expiry'],
    'data': [
        'security/ir.model.access.csv',
        'security/flexi_barcode_company_rules.xml',
        'data/ir_sequence.xml',
        'views/flexi_barcode_stock_session_views.xml',
        'views/menus.xml',
    ],
    'installable': True,
    'application': False,
}
