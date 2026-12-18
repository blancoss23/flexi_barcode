# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

from odoo import api, fields, models

# Feature key sent to the app, user field, label. Every switch is on by
# default so installing or updating the module takes nothing away.
FLEXI_APP_FEATURES = (
    ('stock', 'flexi_app_stock'),
    ('receive', 'flexi_app_receive'),
    ('deliver', 'flexi_app_deliver'),
    ('transfer', 'flexi_app_transfer'),
    ('count', 'flexi_app_count'),
    ('sales', 'flexi_app_sales'),
    ('sale_discount', 'flexi_app_sale_discount'),
    ('pos', 'flexi_app_pos'),
    ('labels', 'flexi_app_labels'),
    ('price_check', 'flexi_app_price_check'),
)

FLEXI_PUSH_TOPICS = (
    ('deliveries', 'flexi_push_deliveries'),
    ('orders', 'flexi_push_orders'),
    ('low_stock', 'flexi_push_low_stock'),
)


class ResUsers(models.Model):
    _inherit = 'res.users'

    flexi_app_stock = fields.Boolean(string='Products and stock', default=True,
                                     help='Product search, product pages, stock by location.')
    flexi_app_receive = fields.Boolean(string='Receive goods', default=True)
    flexi_app_deliver = fields.Boolean(string='Deliveries', default=True,
                                       help='Open, pick and validate deliveries.')
    flexi_app_transfer = fields.Boolean(string='Internal transfers', default=True)
    flexi_app_count = fields.Boolean(string='Inventory count and quantity edits', default=True)
    flexi_app_sales = fields.Boolean(string='Sales quotations', default=True)
    flexi_app_sale_discount = fields.Boolean(string='Prices, discounts and shipping', default=True,
                                             help='Change a line price, give an order discount and add shipping.')
    flexi_app_pos = fields.Boolean(string='Point of Sale', default=True)
    flexi_app_labels = fields.Boolean(string='Print labels', default=True)
    flexi_app_price_check = fields.Boolean(string='Price checker', default=True)

    flexi_push_deliveries = fields.Boolean(string='Delivery ready', default=True)
    flexi_push_orders = fields.Boolean(string='Order confirmed or changed', default=True)
    flexi_push_low_stock = fields.Boolean(string='Low stock', default=True)

    def flexi_barcode_app_permissions(self):
        """Feature switches the mobile app shows and the API enforces."""
        self.ensure_one()
        user = self.sudo()
        return {key: bool(user[field]) for key, field in FLEXI_APP_FEATURES}

    def flexi_barcode_app_allows(self, feature):
        self.ensure_one()
        field = dict(FLEXI_APP_FEATURES).get(feature)
        return bool(field and self.sudo()[field])

    def flexi_barcode_push_wanted(self, topic):
        self.ensure_one()
        field = dict(FLEXI_PUSH_TOPICS).get(topic)
        return bool(field is None or self.sudo()[field])

    @api.model
    def flexi_barcode_feature_fields(self):
        return [field for _key, field in FLEXI_APP_FEATURES]
