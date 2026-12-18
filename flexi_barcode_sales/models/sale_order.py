# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

from odoo import fields, models
from odoo.exceptions import UserError


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    def action_flexi_barcode_scan(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._('Scan Barcode'),
            'res_model': 'flexi.barcode.sale.scan',
            'view_mode': 'form',
            'target': 'new',
            'context': {'default_order_id': self.id},
        }

    def flexi_barcode_scan(self, code, quantity=1.0):
        """Add or update a line from a barcode. The price is not an argument."""
        self.ensure_one()
        if self.state not in ('draft', 'sent'):
            raise UserError(self.env._('Barcode lines can be added on a quotation.'))
        if quantity <= 0:
            raise UserError(self.env._('The scanned quantity must be greater than zero.'))
        company = self.company_id
        if hasattr(company, 'flexi_barcode_assert_subscription_active'):
            company.flexi_barcode_assert_subscription_active()
        event = self.env['flexi.barcode.scan.event'].register_scan(code)
        if event.result == 'unknown':
            raise UserError(self.env._('No product matches this barcode.'))
        if event.result == 'ambiguous':
            raise UserError(self.env._('This barcode matches more than one product.'))
        product = event.product_id
        if event.result == 'duplicate_scan':
            return self.order_line.filtered(lambda line: line.product_id == product and not line.display_type)[:1]
        line = self.order_line.filtered(lambda item: item.product_id == product and not item.display_type)[:1]
        target_qty = company.flexi_barcode_repeated_quantity(
            line.product_uom_qty if line else 0.0,
            quantity,
            bool(line),
        )
        if line:
            if company.flexi_barcode_scan_behavior != 'notify':
                line.product_uom_qty = target_qty
            return line
        return self.env['sale.order.line'].create({
            'order_id': self.id,
            'product_id': product.id,
            'product_uom_qty': target_qty,
        })


class SaleOrderAdjustments(models.Model):
    """Order discount and shipping set from the Flexi Odoo app.

    The discount uses Odoo's own "Discount" button (sale.order.discount), so
    the lines are the ones a salesperson would get in the Odoo form. Shipping
    is one line of the Flexi shipping product with the amount typed in.
    """
    _inherit = 'sale.order'

    flexi_discount_type = fields.Selection(
        [('percent', 'Percentage'), ('amount', 'Fixed amount')],
        string='App discount type', copy=False,
    )
    flexi_discount_value = fields.Float(string='App discount', copy=False)

    def _flexi_barcode_shipping_product(self):
        return self.env.ref('flexi_barcode_sales.product_flexi_shipping', raise_if_not_found=False)

    def flexi_barcode_discount_lines(self):
        self.ensure_one()
        product = self.company_id.sale_discount_product_id
        if not product:
            return self.env['sale.order.line']
        return self.order_line.filtered(lambda line: line.product_id == product and not line.display_type)

    def flexi_barcode_shipping_lines(self):
        self.ensure_one()
        product = self._flexi_barcode_shipping_product()
        if not product:
            return self.env['sale.order.line']
        return self.order_line.filtered(lambda line: line.product_id == product and not line.display_type)

    def flexi_barcode_set_adjustments(self, discount_type=False, discount_value=0.0, shipping=None):
        """Replace the order discount and, when ``shipping`` is given, the shipping amount."""
        self.ensure_one()
        if self.state not in ('draft', 'sent'):
            raise UserError(self.env._('Discount and shipping can be changed on a quotation.'))
        if discount_type not in (False, 'percent', 'amount'):
            raise UserError(self.env._('Choose a percentage or a fixed amount.'))
        discount_value = float(discount_value or 0.0)
        if discount_type == 'percent' and not 0.0 <= discount_value <= 100.0:
            raise UserError(self.env._('A percentage discount is between 0 and 100.'))
        if discount_value < 0:
            raise UserError(self.env._('The discount cannot be negative.'))
        if not discount_value:
            discount_type = False
        self.with_context(flexi_barcode_no_push=True).write({
            'flexi_discount_type': discount_type,
            'flexi_discount_value': discount_value if discount_type else 0.0,
        })
        if shipping is not None:
            shipping = float(shipping or 0.0)
            if shipping < 0:
                raise UserError(self.env._('Shipping cannot be negative.'))
        self.flexi_barcode_apply_adjustments(shipping=shipping)
        return True

    def flexi_barcode_apply_adjustments(self, shipping=None):
        """Rebuild the discount and shipping lines. Called after the app changes
        products, so a percentage keeps matching the products on the order."""
        for order in self:
            if order.state not in ('draft', 'sent'):
                continue
            shipping_lines = order.flexi_barcode_shipping_lines()
            amount = sum(shipping_lines.mapped('price_unit')) if shipping is None else shipping
            discount_lines = order.flexi_barcode_discount_lines()
            if not order.flexi_discount_type and not discount_lines and shipping is None:
                continue
            # Shipping is taken off first so a percentage discount never applies to it.
            (discount_lines | shipping_lines).with_context(flexi_barcode_no_push=True).unlink()
            if order.flexi_discount_type and order.flexi_discount_value:
                values = {'sale_order_id': order.id}
                if order.flexi_discount_type == 'percent':
                    values.update(discount_type='so_discount', discount_percentage=order.flexi_discount_value / 100.0)
                else:
                    values.update(discount_type='amount', discount_amount=order.flexi_discount_value)
                wizard = order.env['sale.order.discount'].sudo().create(values)
                wizard.with_company(order.company_id).action_apply_discount()
            product = order._flexi_barcode_shipping_product()
            if amount and product:
                order.env['sale.order.line'].sudo().with_context(flexi_barcode_no_push=True).create({
                    'order_id': order.id,
                    'product_id': product.id,
                    'product_uom_qty': 1.0,
                    'price_unit': amount,
                    'sequence': 1000,
                })
        return True

    # ------------------------------------------------------------------
    # Phone notifications
    # ------------------------------------------------------------------

    def action_confirm(self):
        result = super().action_confirm()
        self._flexi_barcode_push_order('confirmed')
        return result

    def _action_cancel(self):
        result = super()._action_cancel()
        self._flexi_barcode_push_order('cancelled')
        return result

    def write(self, vals):
        confirmed = self.filtered(lambda order: order.state == 'sale') if 'order_line' in vals else self.browse()
        result = super().write(vals)
        if confirmed and not self.env.context.get('flexi_barcode_no_push'):
            confirmed._flexi_barcode_push_order('changed')
        return result

    def _flexi_barcode_push_order(self, kind):
        if 'flexi.barcode.push.message' not in self.env or self.env.context.get('flexi_barcode_no_push'):
            return
        Message = self.env['flexi.barcode.push.message'].sudo()
        Api = self.env['flexi.barcode.api']
        for order in self:
            users = self.env['res.users'].sudo().search([
                ('share', '=', False),
                ('company_ids', 'in', order.company_id.id),
            ]).filtered(lambda user: Api._flexi_barcode_user_has_group(user, 'sales_team.group_sale_manager'))
            users |= order.user_id
            users -= self.env.user
            users = users.filtered(lambda user: user.flexi_barcode_app_allows('sales'))
            if not users:
                continue
            name = order.name
            partner = order.partner_id.display_name or ''
            Message.flexi_barcode_queue(
                users, 'orders',
                lambda model, name=name, partner=partner: model._flexi_barcode_text_order(kind, name, partner),
                {'type': 'sale', 'id': order.id},
            )
