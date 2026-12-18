# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

from datetime import timedelta

from odoo import Command, fields
from odoo.tests import TransactionCase, tagged


def flexi_barcode_groups(env, xmlids, link=False):
    """User group command. Odoo 20 uses ``group_ids``; Odoo 18 uses ``groups_id``."""
    field = 'group_ids' if 'group_ids' in env['res.users']._fields else 'groups_id'
    ids = [env.ref(xmlid).id for xmlid in xmlids]
    commands = [Command.link(item) for item in ids] if link else [Command.set(ids)]
    return {field: commands}


def flexi_barcode_tracking_values(env, mode):
    """``mode`` is ``quantity``, ``lot``, or ``serial``."""
    if 'store_by' in env['product.template']._fields:
        return {'store_by': mode}
    return {'tracking': 'none' if mode == 'quantity' else mode}


def flexi_barcode_move_uom_values(env, uom):
    field = 'uom_id' if 'uom_id' in env['stock.move']._fields else 'product_uom'
    return {field: uom.id}


def activate_flexi_barcode_subscription(env, company=None, device_limit=0):
    """Mark the customer subscription active when the license module is installed."""
    company = company or env.company
    if 'flexi_barcode_subscription_state' not in company._fields:
        return company
    company.sudo().write({
        'flexi_barcode_subscription_state': 'active',
        'flexi_barcode_subscription_device_limit': device_limit,
        'flexi_barcode_subscription_date_end': fields.Date.context_today(company) + timedelta(days=30),
    })
    return company


@tagged('post_install', '-at_install')
class FlexiBarcodeCase(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        activate_flexi_barcode_subscription(cls.env)
