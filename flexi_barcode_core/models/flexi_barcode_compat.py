# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

from odoo.tools import float_compare


def flexi_barcode_qty_compare(uom, left, right):
    """Compare two quantities. Odoo 20 units have ``compare``; Odoo 18 uses rounding."""
    compare = getattr(uom, 'compare', None)
    if callable(compare):
        return compare(left, right)
    rounding = uom.rounding if uom else 0.01
    return float_compare(left or 0.0, right or 0.0, precision_rounding=rounding or 0.01)


def flexi_barcode_tracking(product):
    """Lot/serial mode. Odoo 20 calls it ``store_by``; Odoo 18 calls it ``tracking``."""
    if 'store_by' in product._fields:
        value = product.store_by or 'quantity'
        return 'none' if value == 'quantity' else value
    return product.tracking or 'none'


def flexi_barcode_uom_field(env, model_name):
    """Unit field name. Odoo 20 uses ``uom_id`` on moves; Odoo 18 still uses ``product_uom``."""
    model_fields = env[model_name]._fields
    if 'uom_id' in model_fields:
        return 'uom_id'
    if 'product_uom_id' in model_fields:
        return 'product_uom_id'
    return 'product_uom'


def flexi_barcode_move_uom(move):
    if 'uom_id' in move._fields and move.uom_id:
        return move.uom_id
    if 'product_uom' in move._fields and move.product_uom:
        return move.product_uom
    return move.product_id.uom_id


def flexi_barcode_package_model(env):
    if 'stock.package' in env:
        return env['stock.package']
    return env['stock.quant.package']


def flexi_barcode_move_name_values(env, product):
    """Odoo 18 requires ``stock.move.name``. Odoo 20 dropped that column."""
    if 'name' in env['stock.move']._fields:
        return {'name': product.display_name}
    return {}
