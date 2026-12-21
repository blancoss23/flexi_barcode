# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

{
    'name': 'Flexi Barcode Labels',
    'version': '18.0.1.0.27',
    'category': 'Inventory/Inventory',
    'summary': 'Product barcode labels as PDF and ZPL',
    'description': """
Product labels.

PDF pages are drawn with reportlab. ZPL is text for a thermal printer.
The printed price is the sales price or a pricelist price, chosen per
print. A client-supplied price is not accepted. Scanner readability on a physical printer is not
claimed by this module.
    """,
    'author': 'Flexiware Technology',
    'images': ['static/description/banner.png'],
    'maintainer': 'Flexiware Technology',
    'website': 'https://flexiware.tech',
    'support': 'info@flexiware.tech',
    'license': 'LGPL-3',
    'depends': ['flexi_barcode_core'],
    'data': [
        'security/ir.model.access.csv',
        'security/flexi_barcode_company_rules.xml',
        'data/flexi_barcode_label_template.xml',
        'report/label_report.xml',
        'views/flexi_barcode_label_template_views.xml',
        'views/flexi_barcode_label_print_views.xml',
        'views/res_config_settings_views.xml',
        'views/menus.xml',
    ],
    'installable': True,
    'application': False,
}
