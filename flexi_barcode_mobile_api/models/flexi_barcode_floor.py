# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

import base64
import html
import inspect
import logging
import re
from datetime import datetime, time, timedelta

from odoo import Command, api, fields, models
from odoo.exceptions import AccessError, UserError
from odoo.tools import formatLang
from odoo.tools.image import image_data_uri

from odoo.addons.flexi_barcode_core.models.flexi_barcode_compat import (
    flexi_barcode_move_name_values,
    flexi_barcode_move_uom,
    flexi_barcode_uom_field,
)

_logger = logging.getLogger(__name__)

from .api_error import ApiError

OPERATIONS = ('receipt', 'internal', 'delivery', 'count')
# App permission switch each operation needs.
OPERATION_FEATURES = {'receipt': 'receive', 'internal': 'transfer', 'delivery': 'deliver', 'count': 'count'}
SALE_STATES = ('sale', 'done')
POS_STATES = ('paid', 'done')


class FlexiBarcodeApi(models.AbstractModel):
    _inherit = 'flexi.barcode.api'

    @api.model
    def flexi_barcode_home(self, team_id=None, config_id=None):
        """Company sales and open warehouse work. Amounts are summed from Odoo."""
        self._flexi_barcode_assert_subscription()
        company = self.env.company
        today = fields.Date.context_today(self)
        week_start = today - timedelta(days=6)
        previous_start = today - timedelta(days=13)
        month_start = today - timedelta(days=29)
        currency = company.currency_id
        team = self._flexi_barcode_scope_record('crm.team', team_id)
        config = self._flexi_barcode_scope_record('pos.config', config_id)
        team_domain = self._flexi_barcode_team_domain(team)
        config_domain = self._flexi_barcode_config_domain(config)
        sales_today = self._flexi_barcode_sale_total(company, today, today, team_domain)
        sales_week = self._flexi_barcode_sale_total(company, week_start, today, team_domain)
        sales_previous = self._flexi_barcode_sale_total(company, previous_start, today - timedelta(days=7), team_domain)
        sales_month = self._flexi_barcode_sale_total(company, month_start, today, team_domain)
        pos_today = self._flexi_barcode_pos_total(company, today, today, config_domain)
        pos_week = self._flexi_barcode_pos_total(company, week_start, today, config_domain)
        return {
            'user': self.env.user.name,
            'user_image': self._flexi_barcode_image(self.env.user),
            'currency': currency.name or '',
            'symbol': currency.symbol or '',
            'sales_today': self._flexi_barcode_money(sales_today),
            'sales_week': self._flexi_barcode_money(sales_week),
            'sales_month': self._flexi_barcode_money(sales_month),
            'sales_week_change': self._flexi_barcode_change(sales_week, sales_previous),
            'pos_today': self._flexi_barcode_money(pos_today),
            'pos_week': self._flexi_barcode_money(pos_week),
            'series': self._flexi_barcode_series(company, week_start, today, team_domain, config_domain),
            'operations': self._flexi_barcode_operation_counts(company),
            'recent_sales': self._flexi_barcode_recent_sales(company, team_domain),
            'recent_pos': self._flexi_barcode_recent_pos(company, extra=config_domain),
            'teams': self._flexi_barcode_sales_teams(),
            'pos_registers': self._flexi_barcode_pos_registers(),
            'team_id': team.id if team else False,
            'config_id': config.id if config else False,
            'sales_installed': 'sale.order' in self.env,
            'pos_installed': 'pos.order' in self.env,
            'inventory_installed': 'flexi.barcode.stock.session' in self.env,
            'labels_installed': 'flexi.barcode.label.template' in self.env,
            'company': company.name,
            'bestsellers': self._flexi_barcode_bestsellers(company),
            'low_stock': self._flexi_barcode_low_stock(company),
            'expiry': self._flexi_barcode_expiry(company),
            'can_sales': self._flexi_barcode_user_has_group(self.env.user, 'sales_team.group_sale_salesman'),
            'can_pos': 'pos.order' in self.env and self._flexi_barcode_user_has_group(self.env.user, 'point_of_sale.group_pos_user'),
            'can_stock': self._flexi_barcode_user_has_group(self.env.user, 'stock.group_stock_user'),
            'permissions': self.env.user.flexi_barcode_app_permissions(),
            'push_ready': self.env['flexi.barcode.push.device'].flexi_barcode_push_configured(),
        }

    @api.model
    def flexi_barcode_operations(self, operation):
        self._flexi_barcode_assert_subscription()
        if 'flexi.barcode.stock.session' not in self.env:
            return {'installed': False, 'sessions': []}
        if operation not in OPERATIONS:
            raise ApiError('VALIDATION_ERROR', self.env._('This operation is not available.'), 422)
        self.flexi_barcode_require(OPERATION_FEATURES[operation])
        sessions = self.env['flexi.barcode.stock.session'].search([
            ('company_id', '=', self.env.company.id),
            ('operation', '=', operation),
            ('state', 'in', ('counting', 'review')),
        ], limit=20)
        return {
            'installed': True,
            'operation': operation,
            'sessions': [self._flexi_barcode_session_payload(session) for session in sessions],
        }

    @api.model
    def flexi_barcode_start_operation(self, payload):
        self._flexi_barcode_assert_subscription()
        if 'flexi.barcode.stock.session' not in self.env:
            raise ApiError('UNAVAILABLE', self.env._('Inventory is not installed.'), 404)
        operation = payload.get('operation') if isinstance(payload, dict) else None
        if operation not in OPERATIONS:
            raise ApiError('VALIDATION_ERROR', self.env._('This operation is not available.'), 422)
        self.flexi_barcode_require(OPERATION_FEATURES[operation])
        Session = self.env['flexi.barcode.stock.session']
        warehouse = self._flexi_barcode_warehouse()
        if operation == 'count':
            # A count may target one internal location (counting a shelf to adjust
            # it). Without one it is the warehouse stock location, as before.
            location = warehouse.lot_stock_id
            chosen = payload.get('location_id') if isinstance(payload, dict) else None
            if chosen not in (None, False, ''):
                location = self._flexi_barcode_internal_location(warehouse, chosen)
                warehouse = self._flexi_barcode_warehouse_for_location(location) or warehouse
            session = Session.search([
                ('operation', '=', 'count'),
                ('warehouse_id', '=', warehouse.id),
                ('location_id', '=', location.id),
                ('state', '=', 'counting'),
                ('user_id', '=', self.env.user.id),
            ], limit=1)
            if not session:
                try:
                    session = Session.start_count(warehouse, location)
                except UserError as error:
                    raise ApiError('VALIDATION_ERROR', str(error), 422) from error
        else:
            source, destination = self._flexi_barcode_chosen_locations(warehouse, payload, operation)
            domain = [
                ('operation', '=', operation),
                ('warehouse_id', '=', warehouse.id),
                ('state', 'in', ('counting', 'review')),
                ('user_id', '=', self.env.user.id),
            ]
            if operation == 'internal':
                if not source or not destination or source == destination:
                    raise ApiError(
                        'VALIDATION_ERROR',
                        self.env._('An internal transfer needs a source and a different destination location.'),
                        422,
                    )
                source_warehouse = self._flexi_barcode_warehouse_for_location(source)
                if source_warehouse:
                    warehouse = source_warehouse
                domain += [('location_id', '=', source.id), ('location_dest_id', '=', destination.id)]
            session = Session.search(domain, limit=1)
            if not session and operation == 'internal':
                stale = Session.search([
                    ('operation', '=', 'internal'),
                    ('warehouse_id', '=', warehouse.id),
                    ('state', 'in', ('counting', 'review')),
                    ('user_id', '=', self.env.user.id),
                ], limit=1)
                if stale and not stale.line_ids and (not stale.picking_id or stale.picking_id.state not in ('done', 'cancel')):
                    self._flexi_barcode_set_transfer_locations(stale, source, destination)
                    session = stale
            if not session:
                session = self._flexi_barcode_open_transfer(operation, warehouse, source, destination)
        return self._flexi_barcode_session_payload(session)

    @api.model
    def flexi_barcode_locations(self):
        """Internal locations the operator can use as a transfer source or destination."""
        self._flexi_barcode_assert_subscription()
        if 'stock.location' not in self.env:
            return {'locations': []}
        company = self.env.company
        warehouses = self.env['stock.warehouse'].sudo().search([('company_id', '=', company.id)], order='name')
        rows = []
        seen = set()
        for warehouse in warehouses:
            for location in self._flexi_barcode_internal_locations(warehouse):
                if location.id in seen:
                    continue
                seen.add(location.id)
                rows.append({
                    'id': location.id,
                    'name': location.complete_name,
                    'short_name': location.name,
                    'parent': self._flexi_barcode_location_parent(location, warehouse),
                    'depth': max(0, location.complete_name.count('/') - warehouse.view_location_id.complete_name.count('/') - 1),
                    'warehouse_id': warehouse.id,
                    'warehouse': warehouse.display_name,
                    'is_stock': location == warehouse.lot_stock_id,
                })
        return {'warehouses': [{'id': warehouse.id, 'name': warehouse.display_name} for warehouse in warehouses], 'locations': rows}

    @api.model
    def flexi_barcode_location_stock(self, location_id):
        """What is on one internal location: on-hand and reserved per product and lot.

        Read only. Moving it goes through an internal transfer and correcting it
        through a count, so stock still changes only by Odoo moves.
        """
        self._flexi_barcode_assert_subscription()
        if 'stock.quant' not in self.env:
            raise ApiError('UNAVAILABLE', self.env._('Inventory is not installed.'), 404)
        location = self._flexi_barcode_internal_location(None, location_id)
        warehouse = self._flexi_barcode_warehouse_for_location(location)
        quants = self.env['stock.quant'].sudo().search([
            ('location_id', '=', location.id),
            ('company_id', '=', self.env.company.id),
            ('quantity', '!=', 0),
        ], order='product_id', limit=300)
        rows = []
        for quant in quants:
            product = quant.product_id
            unit = product.uom_id
            lot = quant.lot_id if 'lot_id' in quant._fields else False
            rows.append({
                'product_id': product.id,
                'product': product.display_name or '',
                'barcode': product.barcode or '',
                'default_code': product.default_code or '',
                'uom': unit.name if unit else '',
                'qty': quant.quantity,
                'reserved': quant.reserved_quantity if 'reserved_quantity' in quant._fields else 0.0,
                'lot': lot.name if lot else '',
                'image': self._flexi_barcode_image(product),
            })
        return {
            'id': location.id,
            'name': location.complete_name,
            'shelf': location.name,
            'warehouse_id': warehouse.id if warehouse else 0,
            'warehouse': warehouse.display_name if warehouse else '',
            'lines': rows,
        }

    @api.model
    def flexi_barcode_operation_scan(self, session_id, payload):
        self._flexi_barcode_assert_subscription()
        session = self._flexi_barcode_session(session_id)
        code = payload.get('code') if isinstance(payload, dict) else None
        if not isinstance(code, str) or not code.strip():
            raise ApiError('VALIDATION_ERROR', self.env._('A barcode is required.'), 422)
        try:
            session.scan(code.strip())
            self._flexi_barcode_ensure_transfer_move(session)
            self._flexi_barcode_follow_scanned_demand(session)
        except UserError as error:
            raise ApiError('VALIDATION_ERROR', str(error), 422) from error
        return self._flexi_barcode_session_payload(session)

    @api.model
    def flexi_barcode_operation_validate(self, session_id):
        self._flexi_barcode_assert_subscription()
        session = self._flexi_barcode_session(session_id)
        session.action_validate()
        return self._flexi_barcode_session_payload(session)

    @api.model
    def flexi_barcode_operation_set_qty(self, session_id, line_id, payload):
        """Set the counted quantity the way the Odoo barcode screen edits a line."""
        self._flexi_barcode_assert_subscription()
        session = self._flexi_barcode_session(session_id)
        if session.state not in ('counting', 'review'):
            raise ApiError('VALIDATION_ERROR', self.env._('This operation is already closed.'), 422)
        if session.approved_by_id:
            raise ApiError('VALIDATION_ERROR', self.env._('Clear the approval before changing a reviewed count.'), 422)
        if not isinstance(payload, dict):
            raise ApiError('VALIDATION_ERROR', self.env._('A JSON object is required.'), 422)
        quantity = payload.get('counted_qty')
        if isinstance(quantity, bool) or not isinstance(quantity, (int, float)) or quantity < 0:
            raise ApiError('VALIDATION_ERROR', self.env._('The quantity is not valid.'), 422)
        line = session.line_ids.filtered(lambda item: item.id == int(line_id))[:1]
        if not line:
            raise ApiError('NOT_FOUND', self.env._('This line was not found.'), 404)
        line.counted_qty = quantity
        self._flexi_barcode_follow_scanned_demand(session)
        return self._flexi_barcode_session_payload(session)

    @api.model
    def flexi_barcode_lookup(self, payload):
        """Open a transfer from its Odoo barcode, or return the product and its shelves."""
        self._flexi_barcode_assert_subscription()
        code = payload.get('code') if isinstance(payload, dict) else None
        if not isinstance(code, str) or not code.strip():
            raise ApiError('VALIDATION_ERROR', self.env._('A barcode is required.'), 422)
        code = code.strip()
        company = self.env.company
        if 'stock.picking' in self.env:
            picking = self.env['stock.picking'].sudo().search([
                ('company_id', '=', company.id),
                ('name', '=', code),
                ('state', '!=', 'cancel'),
            ], limit=1)
            if picking:
                session = self._flexi_barcode_session_for_picking(picking)
                return {'kind': 'operation', 'session': self._flexi_barcode_session_payload(session)}
        if 'flexi.barcode.stock.session' in self.env:
            session = self.env['flexi.barcode.stock.session'].search([
                ('company_id', '=', company.id),
                ('name', '=', code),
            ], limit=1)
            if session:
                return {'kind': 'operation', 'session': self._flexi_barcode_session_payload(session)}
        products, result, _matched = self.env['product.product'].flexi_barcode_find(code, company)
        if result == 'ambiguous':
            raise ApiError('AMBIGUOUS_BARCODE', self.env._('This barcode matches more than one product.'), 409)
        if result != 'found' or not products:
            raise ApiError('UNKNOWN_BARCODE', self.env._('No product or transfer matches this barcode.'), 404)
        return {'kind': 'product', 'product': self._flexi_barcode_lookup_product(products[:1].sudo())}

    @api.model
    def flexi_barcode_product(self, product_id):
        """On hand, free, reserved, shelves, and the latest done stock moves."""
        self._flexi_barcode_assert_subscription()
        product = self.env['product.product'].sudo().browse(int(product_id)).exists()
        company = self.env.company
        if not product or (product.company_id and product.company_id != company):
            raise ApiError('NOT_FOUND', self.env._('This product was not found.'), 404)
        return self._flexi_barcode_lookup_product(product)

    @api.model
    def flexi_barcode_ready_deliveries(self):
        """Outgoing transfers created by confirmed sales and not yet shipped."""
        self._flexi_barcode_assert_subscription()
        return {'deliveries': [self._flexi_barcode_delivery_card(picking) for picking in self._flexi_barcode_sale_pickings()]}

    @api.model
    def flexi_barcode_open_delivery(self, picking_id):
        """Review a sales delivery on the existing Odoo picking. No second transfer is created."""
        self._flexi_barcode_assert_subscription()
        picking = self._flexi_barcode_sale_picking(picking_id)
        return self._flexi_barcode_session_payload(self._flexi_barcode_session_for_picking(picking))

    @api.model
    def flexi_barcode_ship_delivery(self, picking_id):
        """Ship the demanded quantity through the picking. Stock changes only by the validated move."""
        self._flexi_barcode_assert_subscription()
        picking = self._flexi_barcode_sale_picking(picking_id)
        if picking.state != 'assigned':
            raise ApiError('VALIDATION_ERROR', self.env._('This delivery is not ready to ship.'), 422)
        session = self._flexi_barcode_session_for_picking(picking)
        if session.state not in ('counting', 'review') or not session.line_ids:
            raise ApiError('VALIDATION_ERROR', self.env._('This delivery has no quantity to ship.'), 422)
        for line in session.line_ids:
            line.counted_qty = line.expected_qty
        try:
            session.action_validate()
        except (UserError, AccessError) as error:
            raise ApiError('VALIDATION_ERROR', str(error), 422) from error
        if session.state != 'done' or picking.state != 'done':
            raise ApiError('VALIDATION_ERROR', self.env._('Odoo did not complete the delivery.'), 422)
        self._flexi_barcode_note(picking, self.env._(
            'Shipped for delivery from Flexi Barcode by %(user)s.',
            user=self.env.user.display_name,
        ))
        return self._flexi_barcode_session_payload(session)

    @api.model
    def flexi_barcode_print_sale(self, order_id, base_url):
        """The official Odoo quotation / order report."""
        self._flexi_barcode_assert_subscription()
        order = self._flexi_barcode_sale_order(order_id)
        return self._flexi_barcode_official_report(
            'sale.action_report_saleorder', order, order.name, base_url,
        )

    @api.model
    def flexi_barcode_print_pos(self, order_id, base_url):
        """The official Odoo point of sale receipt."""
        self._flexi_barcode_assert_subscription()
        if 'pos.order' not in self.env:
            raise ApiError('UNAVAILABLE', self.env._('Point of Sale is not installed.'), 404)
        order = self.env['pos.order'].sudo().browse(int(order_id)).exists()
        if not order or order.company_id != self.env.company:
            raise ApiError('NOT_FOUND', self.env._('This receipt was not found.'), 404)
        name = order.pos_reference or order.name
        # Odoo 19+ renders its own POS ticket to an image with the same engine the
        # POS uses for e-mailed receipts. That PNG is the receipt exactly as Odoo
        # prints it; the phone only places it on an 80 mm page.
        generate_image = getattr(order, 'order_receipt_generate_image', None)
        if callable(generate_image):
            try:
                png = generate_image()
            except Exception:  # noqa: BLE001 - wkhtmltoimage missing or failing: use the HTML below
                png = None
            if png:
                return {
                    'format': 'png',
                    'filename': '%s.png' % name.replace('/', '-'),
                    'content': base64.b64encode(png).decode(),
                    'base_url': '',
                }
        generate = getattr(order, 'order_receipt_generate_html', None)
        try:
            html_doc = generate() if callable(generate) else self._flexi_barcode_pos_ticket_html(order)
        except (UserError, AccessError, ValueError) as error:
            raise ApiError('VALIDATION_ERROR', str(error), 422) from error
        return {
            'format': 'html',
            'filename': '%s.html' % name,
            'content': self._flexi_barcode_printable_html(html_doc),
            'base_url': '',
        }

    @api.model
    def flexi_barcode_print_pos_invoice(self, order_id, base_url):
        """The official Odoo invoice (A4) of an invoiced POS order. Nothing is created here."""
        self._flexi_barcode_assert_subscription()
        if 'pos.order' not in self.env:
            raise ApiError('UNAVAILABLE', self.env._('Point of Sale is not installed.'), 404)
        order = self.env['pos.order'].sudo().browse(int(order_id)).exists()
        if not order or order.company_id != self.env.company:
            raise ApiError('NOT_FOUND', self.env._('This receipt was not found.'), 404)
        move = order.account_move
        if not move:
            raise ApiError('NOT_INVOICED', self.env._('This order has no invoice in Odoo. Print the receipt instead.'), 422)
        return self._flexi_barcode_official_report('account.account_invoices', move, move.name or order.name, base_url)

    @api.model
    def flexi_barcode_print_operation(self, session_id, base_url):
        """The official Odoo picking operations or delivery slip."""
        self._flexi_barcode_assert_subscription()
        session = self._flexi_barcode_session(session_id)
        picking = session.picking_id
        xmlid = 'stock.action_report_deliveryslip' if session.operation == 'delivery' else 'stock.action_report_picking'
        if picking:
            try:
                document = self._flexi_barcode_official_report(xmlid, picking, picking.name, base_url)
            except ApiError:
                document = None
            if document:
                if document.get('format') == 'html':
                    document['content'] = self._flexi_barcode_phone_html(document['content'])
                    document['base_url'] = ''
                return document
        return self._flexi_barcode_session_sheet(session)

    @api.model
    def flexi_barcode_cancel_operation(self, session_id):
        """Cancel a draft operation. A validated transfer and its stock moves stay."""
        self._flexi_barcode_assert_subscription()
        session = self._flexi_barcode_session(session_id)
        if session.state not in ('counting', 'review') or session.approved_by_id:
            raise ApiError('VALIDATION_ERROR', self.env._('Only a draft operation can be deleted.'), 422)
        picking = session.picking_id
        if picking and picking.state == 'done':
            raise ApiError('VALIDATION_ERROR', self.env._('A completed transfer cannot be deleted.'), 422)
        if picking and picking.origin != session.name:
            raise ApiError(
                'VALIDATION_ERROR',
                self.env._('This transfer belongs to an Odoo document. Ship it from the app, or cancel it in Odoo.'),
                422,
            )
        try:
            session.action_cancel()
        except UserError as error:
            raise ApiError('VALIDATION_ERROR', str(error), 422) from error
        if picking:
            self._flexi_barcode_note(picking, self.env._(
                'Cancelled from Flexi Barcode by %(user)s.',
                user=self.env.user.display_name,
            ))
        return {'cancelled': True, 'id': session.id, 'state': session.state}

    @api.model
    def flexi_barcode_return_sale(self, order_id):
        """Open an Odoo return picking for a delivered sale. Quantities stay at zero until they are scanned."""
        self._flexi_barcode_assert_subscription()
        order = self._flexi_barcode_sale_order(order_id)
        if order.state not in ('sale', 'done'):
            raise ApiError('VALIDATION_ERROR', self.env._('Confirm the order before returning the goods.'), 422)
        picking = self._flexi_barcode_returnable_picking(order)
        if not picking:
            raise ApiError('VALIDATION_ERROR', self.env._('Deliver the order before returning the goods.'), 422)
        returned = self._flexi_barcode_create_return(picking)
        warehouse = returned.picking_type_id.warehouse_id or order.warehouse_id or self._flexi_barcode_warehouse()
        session = self.env['flexi.barcode.stock.session'].sudo().create({
            'operation': 'receipt',
            'warehouse_id': warehouse.id,
            'company_id': order.company_id.id,
            'location_id': returned.location_id.id,
            'location_dest_id': returned.location_dest_id.id,
            'picking_id': returned.id,
            'user_id': self.env.user.id,
        })
        self._flexi_barcode_note(returned, self.env._(
            'Return opened from Flexi Barcode by %(user)s for %(order)s.',
            user=self.env.user.display_name,
            order=order.name,
        ))
        return self._flexi_barcode_session_payload(session)

    @api.model
    def flexi_barcode_pos_product(self, code, config_id=None):
        """One register product at the current pricelist price, ready for the cart."""
        self._flexi_barcode_assert_subscription()
        if 'pos.order' not in self.env:
            raise ApiError('UNAVAILABLE', self.env._('Point of Sale is not installed.'), 404)
        if not isinstance(code, str) or not code.strip():
            raise ApiError('VALIDATION_ERROR', self.env._('A barcode is required.'), 422)
        company = self.env.company
        products, result, _matched = self.env['product.product'].flexi_barcode_find(code.strip(), company)
        if result == 'ambiguous':
            raise ApiError('AMBIGUOUS_BARCODE', self.env._('This barcode matches more than one product.'), 409)
        product = products[:1].sudo()
        if result != 'found' or not product or (product.company_id and product.company_id != company):
            raise ApiError('UNKNOWN_BARCODE', self.env._('This product is not on the register.'), 404)
        if not product.available_in_pos and not product.sale_ok:
            raise ApiError('UNKNOWN_BARCODE', self.env._('This product is not on the register.'), 404)
        config, _session = self._flexi_barcode_pos_config(open_session=False, config_id=config_id)
        pricelist = config.pricelist_id
        price = pricelist._get_product_price(product, 1.0) if pricelist else product.lst_price
        category = product.pos_categ_ids[:1].display_name if 'pos_categ_ids' in product._fields else ''
        return {
            'id': product.id,
            'name': product.display_name,
            'barcode': product.barcode or None,
            'price': self._flexi_barcode_money(price),
            'category': category or product.categ_id.display_name,
            'uom': product.uom_id.name,
            'image': self._flexi_barcode_image(product),
        }

    @api.model
    def flexi_barcode_sales(self, query=None, team_id=None):
        self._flexi_barcode_assert_subscription()
        if 'sale.order' not in self.env:
            return {'installed': False, 'orders': [], 'teams': []}
        domain = [
            ('company_id', '=', self.env.company.id),
            ('state', 'in', ('draft', 'sent', 'sale', 'done')),
        ]
        domain.extend(self._flexi_barcode_team_domain(self._flexi_barcode_scope_record('crm.team', team_id)))
        if isinstance(query, str) and query.strip():
            term = query.strip()
            domain = (['&'] * len(domain)) + domain + [
                '|', '|', ('name', 'ilike', term), ('partner_id', 'ilike', term), ('client_order_ref', 'ilike', term),
            ]
        orders = self.env['sale.order'].sudo().search(domain, order='date_order desc, id desc', limit=20)
        return {
            'installed': True,
            'orders': [self._flexi_barcode_sale_payload(order) for order in orders],
            'teams': self._flexi_barcode_sales_teams(),
        }

    @api.model
    def flexi_barcode_sale_scan(self, order_id, payload):
        self._flexi_barcode_assert_subscription()
        if 'sale.order' not in self.env:
            raise ApiError('UNAVAILABLE', self.env._('Sales is not installed.'), 404)
        order = self.env['sale.order'].sudo().browse(int(order_id)).exists()
        if not order or order.company_id != self.env.company:
            raise ApiError('NOT_FOUND', self.env._('This quotation was not found.'), 404)
        if not hasattr(order, 'flexi_barcode_scan'):
            raise ApiError('UNAVAILABLE', self.env._('Sales scanning is not installed.'), 404)
        code = payload.get('code') if isinstance(payload, dict) else None
        if not isinstance(code, str) or not code.strip():
            raise ApiError('VALIDATION_ERROR', self.env._('A barcode is required.'), 422)
        try:
            order.flexi_barcode_scan(code.strip())
        except UserError as error:
            raise ApiError('VALIDATION_ERROR', str(error), 422) from error
        self._flexi_barcode_refresh_adjustments(order)
        return self._flexi_barcode_sale_payload(order, full=True)

    @api.model
    def flexi_barcode_sale(self, order_id):
        self._flexi_barcode_assert_subscription()
        return self._flexi_barcode_sale_payload(self._flexi_barcode_sale_order(order_id), full=True)

    @api.model
    def flexi_barcode_sale_form(self, query):
        """Header choices for a new quotation. Prices are not chosen here."""
        self._flexi_barcode_assert_subscription()
        if 'sale.order' not in self.env:
            return {'installed': False}
        company = self.env.company
        partner_domain = ['|', ('company_id', '=', False), ('company_id', '=', company.id)]
        if isinstance(query, str) and query.strip():
            partner_domain.append(('name', 'ilike', query.strip()))
        partners = self.env['res.partner'].sudo().search(partner_domain, limit=30, order='name')
        pricelists = self.env['product.pricelist'].sudo().search([
            '|', ('company_id', '=', False), ('company_id', '=', company.id),
        ], limit=30)
        terms = self.env['account.payment.term'].sudo().search([
            '|', ('company_id', '=', False), ('company_id', '=', company.id),
        ], limit=30)
        users = self.env['res.users'].sudo().search([
            ('share', '=', False),
            ('company_ids', 'in', company.id),
        ], limit=30)
        teams = self.env['crm.team'].sudo().search([
            '|', ('company_id', '=', False), ('company_id', '=', company.id),
        ], limit=20) if 'crm.team' in self.env else self.env['crm.team'].browse()
        warehouses = self.env['stock.warehouse'].sudo().search([
            ('company_id', '=', company.id),
        ]) if 'stock.warehouse' in self.env else self.env['stock.warehouse'].browse()
        return {
            'installed': True,
            'symbol': company.currency_id.symbol or '',
            'partners': [{'id': partner.id, 'name': partner.display_name} for partner in partners],
            'pricelists': [{'id': item.id, 'name': item.display_name} for item in pricelists],
            'payment_terms': [{'id': item.id, 'name': item.display_name} for item in terms],
            'salespeople': [{'id': user.id, 'name': user.display_name} for user in users],
            'teams': [{'id': team.id, 'name': team.display_name} for team in teams],
            'warehouses': [{'id': warehouse.id, 'name': warehouse.display_name} for warehouse in warehouses],
        }

    @api.model
    def flexi_barcode_create_sale(self, payload):
        """Create a draft quotation. The client does not send prices."""
        self._flexi_barcode_assert_subscription()
        if 'sale.order' not in self.env:
            raise ApiError('UNAVAILABLE', self.env._('Sales is not installed.'), 404)
        if not isinstance(payload, dict):
            raise ApiError('VALIDATION_ERROR', self.env._('A JSON object is required.'), 422)
        company = self.env.company
        partner = self._flexi_barcode_company_record('res.partner', payload.get('partner_id'), required=True)
        order = self.env['sale.order'].sudo().with_company(company).create({
            'partner_id': partner.id,
            'company_id': company.id,
        })
        values = {}
        pricelist = self._flexi_barcode_company_record('product.pricelist', payload.get('pricelist_id'))
        if pricelist:
            values['pricelist_id'] = pricelist.id
        term = self._flexi_barcode_company_record('account.payment.term', payload.get('payment_term_id'))
        if term:
            values['payment_term_id'] = term.id
        salesperson = self._flexi_barcode_company_record('res.users', payload.get('user_id'))
        if salesperson:
            values['user_id'] = salesperson.id
        if 'crm.team' in self.env:
            team = self._flexi_barcode_company_record('crm.team', payload.get('team_id'))
            if team:
                values['team_id'] = team.id
        if 'warehouse_id' in order._fields:
            warehouse = self._flexi_barcode_company_record('stock.warehouse', payload.get('warehouse_id'))
            if warehouse:
                values['warehouse_id'] = warehouse.id
        reference = payload.get('client_order_ref')
        if isinstance(reference, str) and reference.strip():
            values['client_order_ref'] = reference.strip()[:120]
        note = payload.get('note')
        if isinstance(note, str) and note.strip():
            values['note'] = note.strip()[:2000]
        validity = payload.get('validity_date')
        if isinstance(validity, str) and validity.strip():
            try:
                values['validity_date'] = fields.Date.to_date(validity.strip())
            except ValueError as error:
                raise ApiError('VALIDATION_ERROR', self.env._('The expiration date is not valid.'), 422) from error
        if values:
            order.write(values)
        return self._flexi_barcode_sale_payload(order, full=True)

    @api.model
    def flexi_barcode_confirm_sale(self, order_id):
        self._flexi_barcode_assert_subscription()
        order = self._flexi_barcode_sale_order(order_id)
        if order.state not in ('draft', 'sent'):
            raise ApiError('VALIDATION_ERROR', self.env._('Only a quotation can be confirmed.'), 422)
        try:
            order.action_confirm()
        except UserError as error:
            raise ApiError('VALIDATION_ERROR', str(error), 422) from error
        return self._flexi_barcode_sale_payload(order, full=True)

    @api.model
    def flexi_barcode_sale_line_update(self, order_id, line_id, payload):
        """Edit or remove a quotation line the way the Odoo form does."""
        self._flexi_barcode_assert_subscription()
        order = self._flexi_barcode_sale_order(order_id)
        if order.state not in ('draft', 'sent'):
            raise ApiError('VALIDATION_ERROR', self.env._('Only a quotation line can be edited.'), 422)
        if not isinstance(payload, dict):
            raise ApiError('VALIDATION_ERROR', self.env._('A JSON object is required.'), 422)
        line = order.order_line.filtered(lambda item: item.id == int(line_id) and not item.display_type)[:1]
        if not line:
            raise ApiError('NOT_FOUND', self.env._('This line was not found.'), 404)
        if payload.get('delete') is True:
            # Same as the bin icon on the Odoo quotation form.
            try:
                line.unlink()
            except (UserError, AccessError) as error:
                raise ApiError('VALIDATION_ERROR', str(error), 422) from error
            self._flexi_barcode_refresh_adjustments(order)
            return self._flexi_barcode_sale_payload(order, full=True)
        values = {}
        if 'qty' in payload and payload.get('qty') not in (None, False, ''):
            values['product_uom_qty'] = self._flexi_barcode_amount(payload.get('qty'), minimum=0.0)
        if 'price_unit' in payload and payload.get('price_unit') not in (None, False, ''):
            price = self._flexi_barcode_amount(payload.get('price_unit'), minimum=0.0)
            if price != line.price_unit:
                self.flexi_barcode_require('sale_discount')
            values['price_unit'] = price
        if not values:
            raise ApiError('VALIDATION_ERROR', self.env._('A quantity or a price is required.'), 422)
        line.write(values)
        if 'price_unit' in values and line.price_unit != values['price_unit']:
            line.price_unit = values['price_unit']
        self._flexi_barcode_refresh_adjustments(order)
        return self._flexi_barcode_sale_payload(order, full=True)

    @api.model
    def flexi_barcode_sale_adjustments(self, order_id, payload):
        """Order discount (percentage or fixed amount) and a typed shipping amount."""
        self._flexi_barcode_assert_subscription()
        self.flexi_barcode_require('sale_discount')
        order = self._flexi_barcode_sale_order(order_id)
        if not hasattr(order, 'flexi_barcode_set_adjustments'):
            raise ApiError('UNAVAILABLE', self.env._('Update the Flexi Barcode Sales module.'), 404)
        if order.state not in ('draft', 'sent'):
            raise ApiError('VALIDATION_ERROR', self.env._('Discount and shipping can be changed on a quotation.'), 422)
        if not isinstance(payload, dict):
            raise ApiError('VALIDATION_ERROR', self.env._('A JSON object is required.'), 422)
        discount_type = payload.get('discount_type') or False
        if discount_type not in (False, 'percent', 'amount'):
            raise ApiError('VALIDATION_ERROR', self.env._('Choose a percentage or a fixed amount.'), 422)
        value = self._flexi_barcode_amount(payload.get('discount_value') or 0, minimum=0.0)
        if discount_type == 'percent' and value > 100:
            raise ApiError('VALIDATION_ERROR', self.env._('A percentage discount is between 0 and 100.'), 422)
        shipping = None
        if 'shipping' in payload and payload.get('shipping') not in (None, ''):
            shipping = self._flexi_barcode_amount(payload.get('shipping'), minimum=0.0)
        if discount_type == 'amount':
            products = self._flexi_barcode_product_lines(order)
            if value > sum(products.mapped('price_total')) + 0.0001:
                raise ApiError('VALIDATION_ERROR', self.env._('The discount is larger than the products total.'), 422)
        try:
            order.flexi_barcode_set_adjustments(discount_type, value, shipping)
        except (UserError, AccessError) as error:
            raise ApiError('VALIDATION_ERROR', str(error), 422) from error
        return self._flexi_barcode_sale_payload(order, full=True)

    def _flexi_barcode_refresh_adjustments(self, order):
        if hasattr(order, 'flexi_barcode_apply_adjustments') and order.flexi_discount_type == 'percent':
            order.flexi_barcode_apply_adjustments()

    def _flexi_barcode_product_lines(self, order):
        lines = order.order_line.filtered(lambda item: not item.display_type)
        if hasattr(order, 'flexi_barcode_discount_lines'):
            lines -= order.flexi_barcode_discount_lines() | order.flexi_barcode_shipping_lines()
        return lines

    @api.model
    def flexi_barcode_reset_sale(self, order_id):
        """Return a confirmed order to a quotation when the user is a sales administrator."""
        self._flexi_barcode_assert_subscription()
        if not self._flexi_barcode_user_has_group(self.env.user, 'sales_team.group_sale_manager'):
            raise ApiError('FORBIDDEN', self.env._('Only a sales administrator can return an order to a quotation.'), 403)
        order = self._flexi_barcode_sale_order(order_id)
        if order.state != 'sale':
            raise ApiError('VALIDATION_ERROR', self.env._('Only a confirmed order can return to a quotation.'), 422)
        if order.picking_ids.filtered(lambda picking: picking.state == 'done') or order.invoice_ids.filtered(lambda invoice: invoice.state == 'posted'):
            raise ApiError('VALIDATION_ERROR', self.env._('This order has a completed delivery or invoice.'), 422)
        try:
            if order.locked:
                order.action_unlock()
            order.with_context(disable_cancel_warning=True).action_cancel()
            order.action_draft()
        except (UserError, AccessError) as error:
            raise ApiError('VALIDATION_ERROR', str(error), 422) from error
        return self._flexi_barcode_sale_payload(order, full=True)

    @api.model
    def flexi_barcode_price_check(self, payload):
        """List price plus every company pricelist price. Nothing is written."""
        self._flexi_barcode_assert_subscription()
        code = payload.get('code') if isinstance(payload, dict) else None
        if not isinstance(code, str) or not code.strip():
            raise ApiError('VALIDATION_ERROR', self.env._('A barcode is required.'), 422)
        products, result, _matched = self.env['product.product'].flexi_barcode_find(
            code.strip(), self.env.company,
        )
        if result == 'unknown':
            raise ApiError('UNKNOWN_BARCODE', self.env._('No product matches this barcode.'), 404)
        if result == 'ambiguous':
            raise ApiError('AMBIGUOUS_BARCODE', self.env._('This barcode matches more than one product.'), 409)
        product = products[:1].sudo()
        company = self.env.company
        pricelists = self.env['product.pricelist'].sudo().search([
            '|', ('company_id', '=', False), ('company_id', '=', company.id),
        ], limit=20)
        prices = []
        for pricelist in pricelists:
            try:
                price = pricelist._get_product_price(product, 1.0)
            except (UserError, ValueError):
                continue
            prices.append({
                'id': pricelist.id,
                'name': pricelist.display_name,
                'price': self._flexi_barcode_money(price),
            })
        return {
            'product': product.display_name,
            'barcode': product.barcode or product.default_code or code.strip(),
            'list_price': self._flexi_barcode_money(product.lst_price),
            'qty_on_hand': product.with_company(company).qty_available,
            'uom': product.uom_id.name,
            'image': self._flexi_barcode_image(product),
            'symbol': company.currency_id.symbol or '',
            'pricelists': prices,
            'locations': self._flexi_barcode_product_locations(product),
        }

    @api.model
    def flexi_barcode_pos_catalog(self, config_id=None):
        self._flexi_barcode_assert_subscription()
        registers = self._flexi_barcode_pos_registers()
        if 'pos.order' not in self.env:
            return {'installed': False, 'products': [], 'payments': [], 'registers': registers}
        company = self.env.company
        config, session = self._flexi_barcode_pos_config(open_session=False, config_id=config_id)
        pricelist = config.pricelist_id
        shared = ['|', ('company_id', '=', False), ('company_id', '=', company.id)]
        products = self.env['product.product'].sudo().search([
            ('available_in_pos', '=', True),
            ('sale_ok', '=', True),
            *shared,
        ], limit=60, order='name')
        if not products:
            products = self.env['product.product'].sudo().search([
                ('sale_ok', '=', True),
                ('barcode', '!=', False),
                *shared,
            ], limit=60, order='name')
        catalog = []
        for product in products:
            price = pricelist._get_product_price(product, 1.0) if pricelist else product.lst_price
            category = product.pos_categ_ids[:1].display_name if 'pos_categ_ids' in product._fields else ''
            catalog.append({
                'id': product.id,
                'name': product.display_name,
                'barcode': product.barcode or None,
                'price': self._flexi_barcode_money(price),
                'category': category or product.categ_id.display_name,
                'uom': product.uom_id.name,
                'image': self._flexi_barcode_image(product),
            })
        return {
            'installed': True,
            'config': config.display_name,
            'config_id': config.id,
            'session_open': bool(session and session.state == 'opened'),
            'session': session.name if session and session.state == 'opened' else '',
            'session_state': session.state if session else '',
            'symbol': company.currency_id.symbol or '',
            'manual_discount': bool(config.manual_discount),
            'price_control': self._flexi_barcode_pos_price_allowed(config),
            'global_discount': bool(config.discount_product_id) if 'discount_product_id' in config._fields else False,
            'products': catalog,
            'registers': registers,
            'payments': [
                {
                    'id': method.id,
                    'name': method.name,
                    'type': method.type,
                    'collected': self._flexi_barcode_money(self._flexi_barcode_pos_collected(session, method)),
                }
                for method in config.payment_method_ids
            ],
        }

    @api.model
    def flexi_barcode_pos_pay(self, payload):
        """Pay through the open Odoo POS session. The phone does not post a second journal."""
        self._flexi_barcode_assert_subscription()
        if 'pos.order' not in self.env:
            raise ApiError('UNAVAILABLE', self.env._('Point of Sale is not installed.'), 404)
        if not isinstance(payload, dict):
            raise ApiError('VALIDATION_ERROR', self.env._('A JSON object is required.'), 422)
        raw_lines = payload.get('lines')
        if not isinstance(raw_lines, list) or not raw_lines:
            raise ApiError('VALIDATION_ERROR', self.env._('Add at least one product.'), 422)
        config, session = self._flexi_barcode_pos_config(open_session=True, config_id=payload.get('config_id'))
        method = config.payment_method_ids.filtered(lambda item: item.id == self._flexi_barcode_int(payload.get('payment_method_id'), required=True))[:1]
        if not method:
            raise ApiError('VALIDATION_ERROR', self.env._('Choose a payment method from this register.'), 422)
        partner = self._flexi_barcode_company_record('res.partner', payload.get('partner_id'))
        order = self._flexi_barcode_pos_order(config, session, partner, raw_lines, payload.get('order_discount'))
        try:
            # _compute_prices on Odoo 18+, the amount onchange on Odoo 17.
            (getattr(order, '_compute_prices', None) or order._onchange_amount_all)()
            order.add_payment({
                'pos_order_id': order.id,
                'amount': order.amount_total,
                'payment_method_id': method.id,
            })
            order.action_pos_order_paid()
        except UserError as error:
            raise ApiError('VALIDATION_ERROR', str(error), 422) from error
        self._flexi_barcode_pos_notify(config, session, order)
        return self._flexi_barcode_pos_ticket(order, method.name)

    @api.model
    def flexi_barcode_pos_customers(self, query):
        """Customers the register can attach. Shared contacts and this company only."""
        self._flexi_barcode_assert_subscription()
        if 'res.partner' not in self.env:
            return {'customers': []}
        company = self.env.company
        domain = ['|', ('company_id', '=', False), ('company_id', '=', company.id)]
        if isinstance(query, str) and query.strip():
            term = query.strip()
            domain = ['&'] + domain + ['|', '|', ('name', 'ilike', term), ('phone', 'ilike', term), ('email', 'ilike', term)]
        partners = self.env['res.partner'].sudo().search(domain, limit=20, order='name')
        return {'customers': [self._flexi_barcode_pos_customer(partner) for partner in partners]}

    @api.model
    def flexi_barcode_pos_create_customer(self, payload):
        """Create the contact on this company. The phone does not choose the company."""
        self._flexi_barcode_assert_subscription()
        if not isinstance(payload, dict):
            raise ApiError('VALIDATION_ERROR', self.env._('A JSON object is required.'), 422)
        name = payload.get('name')
        if not isinstance(name, str) or not name.strip():
            raise ApiError('VALIDATION_ERROR', self.env._('A customer name is required.'), 422)
        values = {'name': name.strip()[:128], 'company_id': self.env.company.id}
        phone = payload.get('phone')
        email = payload.get('email')
        if phone not in (None, False, ''):
            if not isinstance(phone, str):
                raise ApiError('VALIDATION_ERROR', self.env._('The phone number is not valid.'), 422)
            values['phone'] = phone.strip()[:32]
        if email not in (None, False, ''):
            if not isinstance(email, str) or '@' not in email or ' ' in email.strip():
                raise ApiError('VALIDATION_ERROR', self.env._('The email address is not valid.'), 422)
            values['email'] = email.strip()[:128]
        partner = self.env['res.partner'].sudo().create(values)
        return self._flexi_barcode_pos_customer(partner)

    @api.model
    def flexi_barcode_pos_close_session(self, config_id=None):
        """Close the open register with the counted amounts Odoo already expects."""
        self._flexi_barcode_assert_subscription()
        if 'pos.session' not in self.env:
            raise ApiError('UNAVAILABLE', self.env._('Point of Sale is not installed.'), 404)
        _config, session = self._flexi_barcode_pos_config(open_session=False, config_id=config_id)
        if not session or session.state != 'opened':
            raise ApiError('VALIDATION_ERROR', self.env._('There is no open point of sale session.'), 422)
        session = session.sudo()
        self._flexi_barcode_pos_ensure_receivable(session.config_id)
        self._flexi_barcode_invoice_customer_account_orders(session)
        drafts = self._flexi_barcode_session_orders(session).filtered(lambda order: order.state == 'draft')
        empty = drafts.filtered(lambda order: not order.lines)
        if empty:
            empty.action_pos_order_cancel()
        drafts = self._flexi_barcode_session_orders(session).filtered(lambda order: order.state == 'draft')
        if drafts:
            raise ApiError(
                'VALIDATION_ERROR',
                self.env._('Pay or delete the draft orders before closing the session.'),
                422,
            )
        try:
            if hasattr(session, '_get_order_for_session_closing'):
                closing = {
                    str(method): amount
                    for method, amount in self._flexi_barcode_pos_expected_closing(session).items()
                }
                result = session.close_session_from_ui(closing)
            else:
                result = session.close_session_from_ui([])
        except (UserError, AccessError) as error:
            raise ApiError('VALIDATION_ERROR', str(error), 422) from error
        except IndexError as error:
            raise ApiError(
                'VALIDATION_ERROR',
                self.env._('The session could not be closed because a payment has no accounting line. Set the payment journal and the point of sale receivable account, then try again.'),
                422,
            ) from error
        except Exception as error:
            _logger.exception('Point of Sale session %s could not be closed', session.id)
            raise ApiError(
                'VALIDATION_ERROR',
                self.env._('The session could not be closed. Check the payment journal and the point of sale receivable account, then try again.'),
                422,
            ) from error
        closed = result.get('successful')
        if closed is None:
            closed = bool(result.get('status'))
        if not closed:
            message = result.get('message') or self.env._('The session could not be closed.')
            if result.get('type') == 'draft_orders':
                message = self.env._('Pay or delete the draft orders before closing the session.')
            raise ApiError('VALIDATION_ERROR', message, 422)
        return {
            'closed': True,
            'session': session.name,
            'state': session.state,
            'report': self._flexi_barcode_pos_z_report(session),
        }

    @api.model
    def flexi_barcode_pos_orders(self, today=False, config_id=None):
        self._flexi_barcode_assert_subscription()
        if 'pos.order' not in self.env:
            return {'installed': False, 'orders': []}
        extra = self._flexi_barcode_config_domain(self._flexi_barcode_scope_record('pos.config', config_id))
        if not today:
            return {'installed': True, 'orders': self._flexi_barcode_recent_pos(self.env.company, limit=20, extra=extra)}
        day = fields.Date.context_today(self)
        orders = self.env['pos.order'].sudo().search([
            ('company_id', '=', self.env.company.id),
            ('state', 'in', list(POS_STATES)),
            ('date_order', '>=', self._flexi_barcode_day_start(day)),
            ('date_order', '<=', self._flexi_barcode_day_end(day)),
            *extra,
        ], order='date_order desc, id desc', limit=40)
        return {'installed': True, 'orders': [self._flexi_barcode_pos_order_payload(order) for order in orders]}

    @api.model
    def flexi_barcode_label_preview(self, payload):
        """Product and template size for a label. This is not a printer confirmation."""
        self._flexi_barcode_assert_subscription()
        if 'flexi.barcode.label.template' not in self.env:
            raise ApiError('UNAVAILABLE', self.env._('Labels are not installed.'), 404)
        code = payload.get('code') if isinstance(payload, dict) else None
        if not isinstance(code, str) or not code.strip():
            raise ApiError('VALIDATION_ERROR', self.env._('A barcode is required.'), 422)
        products, result, _matched = self.env['product.product'].flexi_barcode_find(
            code.strip(), self.env.company,
        )
        if result == 'unknown':
            raise ApiError('UNKNOWN_BARCODE', self.env._('No product matches this barcode.'), 404)
        if result == 'ambiguous':
            raise ApiError('AMBIGUOUS_BARCODE', self.env._('This barcode matches more than one product.'), 409)
        product = products[:1]
        template = self._flexi_barcode_label_template(payload.get('template_id'))
        pricelist_prices = []
        for pricelist in self.env['product.pricelist'].sudo().search([
            '|', ('company_id', '=', False), ('company_id', '=', self.env.company.id),
        ], limit=30):
            try:
                pricelist_prices.append({'id': pricelist.id, 'price': self._flexi_barcode_money(pricelist._get_product_price(product.sudo(), 1.0))})
            except (UserError, ValueError):
                continue
        return {
            'printed': False,
            'product_id': product.id,
            'default_code': product.default_code or '',
            'image': self._flexi_barcode_image(product.sudo()),
            'pricelist_prices': pricelist_prices,
            'symbol': self.env.company.currency_id.symbol or '',
            'symbol_position': self.env.company.currency_id.position or 'after',
            'product': product.display_name,
            'barcode': product.barcode or product.default_code or code.strip(),
            'list_price': self._flexi_barcode_money(product.lst_price),
            'template': template.name if template else None,
            'width_mm': template.width_mm if template else None,
            'height_mm': template.height_mm if template else None,
            'copies': template.copies if template else None,
        }

    @api.model
    def flexi_barcode_label_options(self):
        """Templates and pricelists the app offers before printing."""
        self._flexi_barcode_assert_subscription()
        if 'flexi.barcode.label.template' not in self.env:
            raise ApiError('UNAVAILABLE', self.env._('Labels are not installed.'), 404)
        company = self.env.company
        templates = self.env['flexi.barcode.label.template'].search([('company_id', '=', company.id)])
        pricelists = self.env['product.pricelist'].sudo().search([
            '|', ('company_id', '=', False), ('company_id', '=', company.id),
        ], limit=30)
        default = templates[:1]
        price = 'none'
        if default and default.show_price:
            price = default.price_source if 'price_source' in default._fields else 'pricelist'
        return {
            'templates': [{
                'id': item.id,
                'name': item.name,
                'width_mm': item.width_mm,
                'height_mm': item.height_mm,
                'copies': item.copies * item.batch_qty,
            } for item in templates],
            'pricelists': [{'id': item.id, 'name': item.display_name} for item in pricelists],
            'default_price': price,
            'default_pricelist_id': default.pricelist_id.id if default and default.pricelist_id else False,
            'symbol': company.currency_id.symbol or '',
        }

    def _flexi_barcode_label_template(self, value=None):
        Template = self.env['flexi.barcode.label.template']
        if value not in (None, False, '', 0):
            template = Template.browse(self._flexi_barcode_int(value, required=True)).exists()
            if not template or template.company_id != self.env.company:
                raise ApiError('VALIDATION_ERROR', self.env._('Choose a label template of this company.'), 422)
            return template
        return Template.search([('company_id', '=', self.env.company.id)], limit=1)

    @api.model
    def flexi_barcode_print_label(self, payload, base_url):
        """The same label PDF the Odoo Print button renders for this company template."""
        self._flexi_barcode_assert_subscription()
        if 'flexi.barcode.label.template' not in self.env:
            raise ApiError('UNAVAILABLE', self.env._('Labels are not installed.'), 404)
        code = payload.get('code') if isinstance(payload, dict) else None
        if not isinstance(code, str) or not code.strip():
            raise ApiError('VALIDATION_ERROR', self.env._('A barcode is required.'), 422)
        products, result, _matched = self.env['product.product'].flexi_barcode_find(
            code.strip(), self.env.company,
        )
        if result == 'unknown':
            raise ApiError('UNKNOWN_BARCODE', self.env._('No product matches this barcode.'), 404)
        if result == 'ambiguous':
            raise ApiError('AMBIGUOUS_BARCODE', self.env._('This barcode matches more than one product.'), 409)
        product = products[:1]
        template = self._flexi_barcode_label_template(payload.get('template_id'))
        if not template:
            raise ApiError('VALIDATION_ERROR', self.env._('Create a label template in Odoo before printing.'), 422)
        price_mode = payload.get('price')
        if price_mode not in (None, 'none', 'list', 'pricelist'):
            raise ApiError('VALIDATION_ERROR', self.env._('Choose no price, the sales price or a pricelist.'), 422)
        pricelist = self._flexi_barcode_company_record('product.pricelist', payload.get('pricelist_id')) if price_mode == 'pricelist' else None
        quantity = payload.get('quantity')
        if quantity not in (None, '', 0):
            quantity = int(self._flexi_barcode_amount(quantity, minimum=1.0))
            if quantity > 500:
                raise ApiError('VALIDATION_ERROR', self.env._('Print at most 500 labels at a time.'), 422)
        else:
            quantity = None
        try:
            pdf = template.flexi_barcode_render_pdf(product, price_mode=price_mode, pricelist=pricelist, quantity=quantity)
        except (UserError, AccessError) as error:
            raise ApiError('VALIDATION_ERROR', str(error), 422) from error
        safe_name = (product.display_name or 'label').replace('/', '-')
        return {
            'format': 'pdf',
            'filename': '%s.pdf' % safe_name,
            'content': base64.b64encode(pdf).decode(),
            'base_url': base_url or '',
        }

    def _flexi_barcode_returnable_picking(self, order):
        pickings = order.picking_ids.filtered(lambda picking: picking.state == 'done' and picking.picking_type_id.code == 'outgoing')
        return pickings[:1]

    def _flexi_barcode_pos_collected(self, session, method):
        if not session or session.state != 'opened':
            return 0.0
        payments = session.order_ids.filtered(lambda order: order.state in ('paid', 'done', 'invoiced')).payment_ids
        return sum(payments.filtered(lambda payment: payment.payment_method_id == method).mapped('amount'))

    def _flexi_barcode_bestsellers(self, company):
        if 'pos.order.line' not in self.env:
            return []
        start = self._flexi_barcode_day_start(fields.Date.context_today(self) - timedelta(days=29))
        lines = self.env['pos.order.line'].sudo().search([
            ('order_id.company_id', '=', company.id),
            ('order_id.state', 'in', list(POS_STATES)),
            ('order_id.date_order', '>=', start),
        ], limit=300)
        totals = {}
        for line in lines:
            bucket = totals.setdefault(line.product_id.id, {
                'id': line.product_id.id,
                'name': line.product_id.display_name,
                'qty': 0.0,
                'amount': 0.0,
            })
            bucket['qty'] += line.qty
            bucket['amount'] += line.price_subtotal_incl
        ranked = sorted(totals.values(), key=lambda item: item['qty'], reverse=True)[:5]
        for item in ranked:
            item['qty'] = self._flexi_barcode_money(item['qty'])
            item['amount'] = self._flexi_barcode_money(item['amount'])
        return ranked

    def _flexi_barcode_low_stock(self, company):
        if 'stock.warehouse.orderpoint' not in self.env:
            return []
        alerts = []
        points = self.env['stock.warehouse.orderpoint'].sudo().search([
            ('company_id', '=', company.id),
        ], limit=40)
        for point in points:
            qty = point.product_id.with_context(location=point.location_id.id).qty_available
            if qty < point.product_min_qty:
                alerts.append({
                    'id': point.product_id.id,
                    'name': point.product_id.display_name,
                    'qty': self._flexi_barcode_money(qty),
                    'minimum': self._flexi_barcode_money(point.product_min_qty),
                    'location': point.location_id.complete_name if point.location_id else '',
                })
            if len(alerts) >= 8:
                break
        return alerts

    def _flexi_barcode_expiry(self, company):
        if 'stock.lot' not in self.env or 'expiration_date' not in self.env['stock.lot']._fields:
            return []
        horizon = fields.Datetime.now() + timedelta(days=30)
        lots = self.env['stock.lot'].sudo().search([
            ('expiration_date', '!=', False),
            ('expiration_date', '<=', horizon),
            '|', ('company_id', '=', False), ('company_id', '=', company.id),
        ], limit=8, order='expiration_date')
        rows = []
        for lot in lots:
            qty = lot.product_qty if 'product_qty' in lot._fields else 0.0
            if qty <= 0:
                continue
            rows.append({
                'id': lot.id,
                'name': lot.product_id.display_name,
                'lot': lot.name,
                'qty': self._flexi_barcode_money(qty),
                'date': fields.Datetime.to_string(lot.expiration_date),
            })
        return rows

    @api.model
    def _flexi_barcode_sale_total(self, company, start, end, extra=None):
        if 'sale.order' not in self.env:
            return 0.0
        return self._flexi_barcode_sum('sale.order', [
            ('company_id', '=', company.id),
            ('state', 'in', list(SALE_STATES)),
            ('date_order', '>=', self._flexi_barcode_day_start(start)),
            ('date_order', '<=', self._flexi_barcode_day_end(end)),
            *(extra or []),
        ])

    @api.model
    def _flexi_barcode_pos_total(self, company, start, end, extra=None):
        if 'pos.order' not in self.env:
            return 0.0
        return self._flexi_barcode_sum('pos.order', [
            ('company_id', '=', company.id),
            ('state', 'in', list(POS_STATES)),
            ('date_order', '>=', self._flexi_barcode_day_start(start)),
            ('date_order', '<=', self._flexi_barcode_day_end(end)),
            *(extra or []),
        ])

    @api.model
    def _flexi_barcode_aggregate(self, model_name, domain, groupby, aggregate):
        """Odoo 20 ``read_group`` returns tuples. Odoo 18 returns dictionaries."""
        model = self.env[model_name].sudo()
        if 'aggregates' in inspect.signature(model.read_group).parameters:
            return model.read_group(domain, groupby, [aggregate])
        rows = model.read_group(domain, [aggregate], groupby, lazy=False)
        field = aggregate.split(':', 1)[0]
        converted = []
        for row in rows:
            values = []
            spans = row.get('__range') or {}
            for spec in groupby:
                if spec in spans and spans[spec].get('from'):
                    values.append(str(spans[spec]['from'])[:10])
                else:
                    values.append(row.get(spec.split(':', 1)[0]))
            values.append(row.get(field))
            converted.append(tuple(values))
        return converted

    def _flexi_barcode_note(self, record, body):
        """Post an internal note. Odoo 18 refuses a message when the user has no email."""
        author = self.env.user.partner_id
        email = author.email_formatted or self.env.company.email or 'flexi-barcode@localhost'
        record.message_post(
            body=body,
            subtype_xmlid='mail.mt_note',
            author_id=author.id,
            email_from=email,
        )

    def _flexi_barcode_create_return(self, picking):
        """Odoo 20 creates the return on the picking. Odoo 17 and 18 use the wizard."""
        if hasattr(picking, '_create_return'):
            return picking.sudo()._create_return()
        wizard = self.env['stock.return.picking'].sudo().with_context(
            active_id=picking.id,
            active_ids=[picking.id],
            active_model='stock.picking',
        ).create({})
        for line in wizard.product_return_moves:
            move = line.move_id
            line.quantity = move.quantity or move.product_uom_qty
        if hasattr(wizard, '_create_return'):
            return wizard._create_return()
        # Odoo 17: _create_returns() answers (new picking id, operation type id).
        new_picking_id, _picking_type_id = wizard._create_returns()
        return self.env['stock.picking'].sudo().browse(new_picking_id)

    def _flexi_barcode_pos_ticket_html(self, order):
        """Odoo 18 prints the receipt in the browser. This page uses the paid order."""
        rows = []
        for line in order.lines:
            rows.append('<tr><td>%s</td><td>%s</td><td>%s</td></tr>' % (
                html.escape(line.full_product_name or line.product_id.display_name or ''),
                line.qty,
                line.price_subtotal_incl,
            ))
        title = html.escape(order.pos_reference or order.name or '')
        return (
            '<div id="pos-receipt"><h1>Ticket</h1><p>%s</p><table>%s</table><p>%s</p></div>'
        ) % (title, ''.join(rows), order.amount_total)

    def _flexi_barcode_sum(self, model_name, domain):
        rows = self._flexi_barcode_aggregate(model_name, domain, [], 'amount_total:sum')
        if not rows:
            return 0.0
        value = rows[0][0]
        return float(value or 0.0)

    @api.model
    def _flexi_barcode_series(self, company, start, end, team_domain=None, config_domain=None):
        sales = self._flexi_barcode_by_day('sale.order', company, start, end, list(SALE_STATES), team_domain)
        pos = self._flexi_barcode_by_day('pos.order', company, start, end, list(POS_STATES), config_domain)
        series = []
        day = start
        while day <= end:
            key = fields.Date.to_string(day)
            series.append({
                'day': key,
                'sales': self._flexi_barcode_money(sales.get(key, 0.0)),
                'pos': self._flexi_barcode_money(pos.get(key, 0.0)),
            })
            day += timedelta(days=1)
        return series

    @api.model
    def _flexi_barcode_by_day(self, model_name, company, start, end, states, extra=None):
        if model_name not in self.env:
            return {}
        rows = self._flexi_barcode_aggregate(model_name, [
            ('company_id', '=', company.id),
            ('state', 'in', states),
            ('date_order', '>=', self._flexi_barcode_day_start(start)),
            ('date_order', '<=', self._flexi_barcode_day_end(end)),
            *(extra or []),
        ], ['date_order:day'], 'amount_total:sum')
        found = {}
        for row in rows:
            if not row:
                continue
            found[str(row[0])[:10]] = float(row[1] or 0.0)
        return found

    @api.model
    def _flexi_barcode_operation_counts(self, company):
        counts = {operation: 0 for operation in OPERATIONS}
        if 'flexi.barcode.stock.session' not in self.env:
            return counts
        Session = self.env['flexi.barcode.stock.session']
        for operation in OPERATIONS:
            counts[operation] = Session.search_count([
                ('company_id', '=', company.id),
                ('operation', '=', operation),
                ('state', 'in', ('counting', 'review')),
            ])
        return counts

    @api.model
    def _flexi_barcode_recent_sales(self, company, extra=None):
        if 'sale.order' not in self.env:
            return []
        orders = self.env['sale.order'].sudo().search([
            ('company_id', '=', company.id),
            ('state', 'in', list(SALE_STATES)),
            *(extra or []),
        ], order='date_order desc, id desc', limit=5)
        return [self._flexi_barcode_sale_payload(order) for order in orders]

    @api.model
    def _flexi_barcode_recent_pos(self, company, limit=5, extra=None):
        if 'pos.order' not in self.env:
            return []
        orders = self.env['pos.order'].sudo().search([
            ('company_id', '=', company.id),
            ('state', 'in', list(POS_STATES)),
            *(extra or []),
        ], order='date_order desc, id desc', limit=limit)
        return [self._flexi_barcode_pos_order_payload(order) for order in orders]

    def _flexi_barcode_pos_order_payload(self, order):
        return {
            'id': order.id,
            'name': order.pos_reference or order.name,
            'amount': self._flexi_barcode_money(order.amount_total),
            'state': order.state,
            'date': fields.Datetime.to_string(order.date_order),
            'config': order.config_id.display_name if order.config_id else '',
        }

    @api.model
    def _flexi_barcode_sale_payload(self, order, full=False):
        lines = self._flexi_barcode_product_lines(order)
        adjusted = hasattr(order, 'flexi_barcode_discount_lines')
        discount_lines = order.flexi_barcode_discount_lines() if adjusted else order.order_line.browse()
        shipping_lines = order.flexi_barcode_shipping_lines() if adjusted else order.order_line.browse()
        if not full:
            lines = lines[:8]
        payload_lines = []
        for line in lines:
            available = None
            if full and line.product_id.is_storable:
                stocked = line.product_id.with_company(order.company_id)
                if order.warehouse_id:
                    stocked = stocked.with_context(warehouse_id=order.warehouse_id.id)
                available = stocked.qty_available
            payload_lines.append({
                'id': line.id,
                'product_id': line.product_id.id,
                'product': line.product_id.display_name,
                'barcode': line.product_id.barcode or None,
                'qty': line.product_uom_qty,
                'qty_available': available,
                'uom': line[flexi_barcode_uom_field(self.env, 'sale.order.line')].name or '',
                'price': self._flexi_barcode_money(line.price_unit),
                'discount': line.discount,
                'subtotal': self._flexi_barcode_money(line.price_subtotal),
                'image': self._flexi_barcode_image(line.product_id) if full else None,
            })
        warehouse = ''
        if 'warehouse_id' in order._fields and order.warehouse_id:
            warehouse = order.warehouse_id.display_name
        return {
            'id': order.id,
            'name': order.name,
            'partner': order.partner_id.display_name,
            'partner_id': order.partner_id.id,
            'invoice_address': order.partner_invoice_id.display_name if order.partner_invoice_id else '',
            'shipping_address': order.partner_shipping_id.display_name if order.partner_shipping_id else '',
            'amount': self._flexi_barcode_money(order.amount_total),
            'untaxed': self._flexi_barcode_money(order.amount_untaxed),
            'tax': self._flexi_barcode_money(order.amount_tax),
            'symbol': order.currency_id.symbol or '',
            'state': order.state,
            'date': fields.Datetime.to_string(order.date_order),
            'validity': fields.Date.to_string(order.validity_date) if order.validity_date else '',
            'pricelist': order.pricelist_id.display_name if order.pricelist_id else '',
            'payment_term': order.payment_term_id.display_name if order.payment_term_id else '',
            'salesperson': order.user_id.display_name if order.user_id else '',
            'team': order.team_id.display_name if order.team_id else '',
            'reference': order.client_order_ref or '',
            'note': self._flexi_barcode_plain(order.note),
            'warehouse': warehouse,
            'can_reset': bool(
                full
                and order.state == 'sale'
                and self._flexi_barcode_user_has_group(self.env.user, 'sales_team.group_sale_manager')
                and not order.picking_ids.filtered(lambda picking: picking.state == 'done')
                and not order.invoice_ids.filtered(lambda invoice: invoice.state == 'posted')
            ),
            'can_return': bool(full and self._flexi_barcode_returnable_picking(order)),
            'can_adjust': bool(adjusted and order.state in ('draft', 'sent') and self.env.user.flexi_barcode_app_allows('sale_discount')),
            'products_total': self._flexi_barcode_money(sum(lines.mapped('price_subtotal'))),
            'discount_type': (order.flexi_discount_type or '') if adjusted else '',
            'discount_value': (order.flexi_discount_value or 0.0) if adjusted else 0.0,
            'discount_amount': self._flexi_barcode_money(-sum(discount_lines.mapped('price_subtotal'))),
            'shipping_amount': self._flexi_barcode_money(sum(shipping_lines.mapped('price_subtotal'))),
            'lines': payload_lines,
        }

    @api.model
    def _flexi_barcode_session(self, session_id):
        if 'flexi.barcode.stock.session' not in self.env:
            raise ApiError('UNAVAILABLE', self.env._('Inventory is not installed.'), 404)
        session = self.env['flexi.barcode.stock.session'].browse(int(session_id)).exists()
        if not session or session.company_id != self.env.company:
            raise ApiError('NOT_FOUND', self.env._('This session was not found.'), 404)
        if session.operation in OPERATION_FEATURES:
            self.flexi_barcode_require(OPERATION_FEATURES[session.operation])
        return session

    @api.model
    def _flexi_barcode_session_payload(self, session):
        lines = []
        for line in session.line_ids:
            product = line.product_id.sudo()
            places = self._flexi_barcode_product_locations(product)
            lines.append({
                'id': line.id,
                'product': product.display_name,
                'barcode': product.barcode or None,
                'expected_qty': line.expected_qty,
                'counted_qty': line.counted_qty,
                'uom': line.uom_id.name,
                'discrepancy': bool(line.discrepancy),
                'location': line.location_id.complete_name if line.location_id else '',
                'qty_on_hand': product.with_company(self.env.company).qty_available,
                'places': places,
                'image': self._flexi_barcode_image(product),
            })
        picking = session.picking_id
        return {
            'id': session.id,
            'name': session.name,
            'operation': session.operation,
            'state': session.state,
            'warehouse': session.warehouse_id.display_name,
            'picking': picking.name if picking else '',
            'source': session.location_id.complete_name if session.location_id else '',
            'destination': session.location_dest_id.complete_name if session.location_dest_id else '',
            'can_edit': session.state in ('counting', 'review') and not session.approved_by_id,
            'operator': session.user_id.display_name if session.user_id else '',
            'approved_by': session.approved_by_id.display_name if session.approved_by_id else '',
            'picking_id': picking.id if picking else 0,
            'partner': picking.partner_id.display_name if picking and picking.partner_id else '',
            'origin': (picking.origin or '') if picking else '',
            'ready': bool(picking and picking.state == 'assigned'),
            'sale_delivery': bool(picking and picking.origin and picking.origin != session.name and self._flexi_barcode_is_sale_picking(picking)),
            'lines': lines,
        }

    @api.model
    def _flexi_barcode_chosen_locations(self, warehouse, payload, operation):
        if operation != 'internal':
            return self.env['stock.location'].browse(), self.env['stock.location'].browse()
        return (
            self._flexi_barcode_internal_location(warehouse, payload.get('location_id') if isinstance(payload, dict) else None),
            self._flexi_barcode_internal_location(warehouse, payload.get('location_dest_id') if isinstance(payload, dict) else None),
        )

    def _flexi_barcode_location_parent(self, location, warehouse):
        """Path between the warehouse and the location, without either end."""
        parts = (location.complete_name or '').split('/')
        root = (warehouse.view_location_id.complete_name or '').split('/')
        middle = parts[len(root):-1] if parts[:len(root)] == root else parts[:-1]
        return ' / '.join(part.strip() for part in middle if part.strip())

    def _flexi_barcode_internal_locations(self, warehouse):
        return self.env['stock.location'].sudo().search([
            ('id', 'child_of', warehouse.view_location_id.id),
            ('usage', '=', 'internal'),
            '|', ('company_id', '=', False), ('company_id', '=', warehouse.company_id.id),
        ], order='complete_name')

    def _flexi_barcode_warehouse_for_location(self, location):
        if not location:
            return self.env['stock.warehouse'].browse()
        warehouses = self.env['stock.warehouse'].sudo().search([('company_id', '=', self.env.company.id)])
        for warehouse in warehouses:
            if location in self._flexi_barcode_internal_locations(warehouse):
                return warehouse
        return self.env['stock.warehouse'].browse()

    def _flexi_barcode_company_internal_locations(self):
        locations = self.env['stock.location']
        warehouses = self.env['stock.warehouse'].sudo().search([('company_id', '=', self.env.company.id)])
        for warehouse in warehouses:
            locations |= self._flexi_barcode_internal_locations(warehouse)
        return locations

    def _flexi_barcode_internal_location(self, warehouse, value):
        if value in (None, False, ''):
            return self.env['stock.location'].browse()
        location = self.env['stock.location'].sudo().browse(self._flexi_barcode_int(value, required=True)).exists()
        if not location or location not in self._flexi_barcode_company_internal_locations():
            raise ApiError('VALIDATION_ERROR', self.env._('Choose an internal location in this company.'), 422)
        return location

    def _flexi_barcode_printable_html(self, html):
        """The POS receipt template has no body, so a phone printer creates no page."""
        text = html if isinstance(html, str) else str(html)
        if '<body' in text.lower():
            return text
        if '</head>' in text:
            head, rest = text.split('</head>', 1)
            rest = rest.replace('</html>', '')
            return '%s</head><body>%s</body></html>' % (head, rest)
        return '<!DOCTYPE html><html><head><meta charset="utf-8"></head><body>%s</body></html>' % text

    def _flexi_barcode_phone_html(self, raw):
        """Drop asset links the phone printer cannot load, and keep one finite page."""
        text = self._flexi_barcode_printable_html(raw)
        text = re.sub(r'<link\b[^>]*>', '', text, flags=re.IGNORECASE)
        text = re.sub(r'<script\b[^>]*>.*?</script>', '', text, flags=re.IGNORECASE | re.DOTALL)
        style = (
            '<style>'
            '@page{size:A4;margin:12mm;}'
            'body{font-family:sans-serif;margin:0;}'
            'table{width:100%;border-collapse:collapse;}'
            'td,th{border:1px solid #ccc;padding:4px;font-size:12px;}'
            '</style>'
        )
        if '</head>' in text.lower():
            return re.sub(r'</head>', style + '</head>', text, count=1, flags=re.IGNORECASE)
        return style + text

    def _flexi_barcode_session_sheet(self, session):
        """A printable page for a count, or when the Odoo picking report cannot render."""
        rows = []
        for line in session.line_ids:
            product = line.product_id
            places = self._flexi_barcode_product_locations(product)
            where = ', '.join(
                '%s (%s)' % (place.get('shelf') or place.get('location') or '', place.get('qty') or 0)
                for place in places
            )
            rows.append(
                '<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>' % (
                    html.escape(product.display_name or ''),
                    html.escape(product.barcode or ''),
                    html.escape(where),
                    line.expected_qty,
                    line.counted_qty,
                )
            )
        if not rows:
            rows.append('<tr><td colspan="5">%s</td></tr>' % html.escape(self.env._('No scanned lines yet.')))
        body = (
            '<h1>%s</h1><p>%s</p>'
            '<table><thead><tr><th>%s</th><th>%s</th><th>%s</th><th>%s</th><th>%s</th></tr></thead><tbody>%s</tbody></table>'
        ) % (
            html.escape(session.picking_id.name or session.name),
            html.escape(session.warehouse_id.display_name or ''),
            html.escape(self.env._('Product')),
            html.escape(self.env._('Barcode')),
            html.escape(self.env._('Locations')),
            html.escape(self.env._('Expected')),
            html.escape(self.env._('Counted')),
            ''.join(rows),
        )
        return {
            'format': 'html',
            'filename': '%s.html' % (session.picking_id.name or session.name).replace('/', '-'),
            'content': self._flexi_barcode_phone_html(
                '<!DOCTYPE html><html><head><meta charset="utf-8"></head><body>%s</body></html>' % body
            ),
            'base_url': '',
        }

    def _flexi_barcode_open_transfer(self, operation, warehouse, source=None, destination=None):
        """Open a draft picking. Moves are added on the first scan, not before."""
        Session = self.env['flexi.barcode.stock.session']
        if operation == 'internal':
            picking_type = warehouse.int_type_id
            src = source
            dest = destination
            if not src or not dest or src == dest or not picking_type:
                raise ApiError(
                    'VALIDATION_ERROR',
                    self.env._('An internal transfer needs a source and a different destination location.'),
                    422,
                )
        else:
            src, dest, picking_type = Session._flexi_barcode_transfer_locations(
                operation, warehouse, None, None,
            )
        session = Session.create({
            'operation': operation,
            'warehouse_id': warehouse.id,
            'company_id': warehouse.company_id.id,
            'location_id': src.id,
            'location_dest_id': dest.id,
        })
        picking = self.env['stock.picking'].create({
            'picking_type_id': picking_type.id,
            'location_id': src.id,
            'location_dest_id': dest.id,
            'origin': session.name,
            'company_id': warehouse.company_id.id,
            'user_id': self.env.user.id,
        })
        # Odoo recomputes both locations from the operation type. An internal
        # type often defaults to the same stock location for source and destination.
        self._flexi_barcode_set_transfer_locations(session, src, dest, picking)
        session.picking_id = picking.id
        return session

    def _flexi_barcode_set_transfer_locations(self, session, source, destination, picking=None):
        session.write({'location_id': source.id, 'location_dest_id': destination.id})
        picking = picking or session.picking_id
        if picking and picking.state not in ('done', 'cancel'):
            picking.write({'location_id': source.id, 'location_dest_id': destination.id})

    @api.model
    def _flexi_barcode_ensure_transfer_move(self, session):
        picking = session.picking_id
        if not picking or session.operation == 'count':
            return
        for line in session.line_ids.filtered('counted_qty'):
            product = line.product_id
            if picking.move_ids.filtered(lambda move, product=product: move.product_id == product):
                continue
            move_vals = {
                'picking_id': picking.id,
                'product_id': line.product_id.id,
                'product_uom_qty': line.counted_qty,
                'location_id': picking.location_id.id,
                'location_dest_id': picking.location_dest_id.id,
                'company_id': picking.company_id.id,
                **flexi_barcode_move_name_values(self.env, line.product_id),
            }
            move_vals[flexi_barcode_uom_field(self.env, 'stock.move')] = line.product_id.uom_id.id
            self.env['stock.move'].create(move_vals)
        if picking.state == 'draft' and picking.move_ids:
            picking.action_confirm()

    @api.model
    def _flexi_barcode_follow_scanned_demand(self, session):
        """A transfer opened on the phone has no prior demand, so the scan is the demand."""
        picking = session.picking_id
        if not picking or picking.origin != session.name:
            return
        for line in session.line_ids:
            if line.expected_qty != line.counted_qty:
                line.expected_qty = line.counted_qty
            move = picking.move_ids.filtered(
                lambda move, product=line.product_id: move.product_id == product and move.state not in ('done', 'cancel'),
            )[:1]
            if move and move.product_uom_qty != line.counted_qty:
                try:
                    move.product_uom_qty = line.counted_qty
                except (UserError, AccessError):
                    continue

    @api.model
    def _flexi_barcode_session_for_picking(self, picking):
        """Attach the phone to an existing Odoo transfer instead of creating another one."""
        Session = self.env['flexi.barcode.stock.session']
        session = Session.search([
            ('picking_id', '=', picking.id),
            ('company_id', '=', self.env.company.id),
        ], limit=1)
        if session:
            return session
        operation = {'incoming': 'receipt', 'outgoing': 'delivery', 'internal': 'internal'}.get(picking.picking_type_id.code)
        if not operation:
            raise ApiError('VALIDATION_ERROR', self.env._('This transfer cannot be opened from the barcode app.'), 422)
        warehouse = picking.picking_type_id.warehouse_id or self._flexi_barcode_warehouse()
        session = Session.create({
            'operation': operation,
            'warehouse_id': warehouse.id,
            'company_id': picking.company_id.id,
            'location_id': picking.location_id.id,
            'location_dest_id': picking.location_dest_id.id,
            'picking_id': picking.id,
            'state': 'done' if picking.state == 'done' else 'counting',
        })
        if session.state != 'counting':
            return session
        for move in picking.move_ids.filtered(lambda item: item.state != 'cancel'):
            product = move.product_id
            self.env['flexi.barcode.stock.line'].create({
                'session_id': session.id,
                'product_id': product.id,
                'uom_id': (flexi_barcode_move_uom(move) or product.uom_id).id,
                'expected_qty': move.product_uom_qty,
                'counted_qty': move.quantity if move.picked else 0.0,
                'location_id': move.location_id.id,
            })
        return session

    @api.model
    def _flexi_barcode_lookup_product(self, product):
        company = self.env.company
        priced = product.with_company(company)
        on_hand = priced.qty_available
        free = priced.free_qty if 'free_qty' in priced._fields else on_hand
        locations = self._flexi_barcode_product_locations(product)
        return {
            'id': product.id,
            'name': product.display_name,
            'barcode': product.barcode or None,
            'default_code': product.default_code or None,
            'uom': product.uom_id.name,
            'qty_on_hand': on_hand,
            'qty_free': free,
            'qty_reserved': max(on_hand - free, 0.0),
            'qty_forecast': priced.virtual_available,
            'list_price': product.lst_price,
            'image': self._flexi_barcode_image(product),
            'locations': locations,
            'activity': self._flexi_barcode_product_activity(product),
        }

    @api.model
    def _flexi_barcode_product_locations(self, product):
        if 'stock.quant' not in self.env:
            return []
        quants = self.env['stock.quant'].sudo().search([
            ('product_id', '=', product.id),
            ('company_id', '=', self.env.company.id),
            ('location_id.usage', '=', 'internal'),
            ('quantity', '!=', 0),
        ], limit=12)
        rows = []
        for quant in quants:
            location = quant.location_id
            warehouse = location.warehouse_id.display_name if 'warehouse_id' in location._fields and location.warehouse_id else ''
            rows.append({
                'location_id': location.id,
                'location': location.complete_name,
                'shelf': location.name,
                'warehouse': warehouse,
                'qty': quant.quantity,
                'reserved': quant.reserved_quantity if 'reserved_quantity' in quant._fields else 0.0,
                'current': False,
            })
        rows.sort(key=lambda row: row['qty'], reverse=True)
        if rows:
            rows[0]['current'] = True
            return rows
        try:
            stock = self._flexi_barcode_warehouse().lot_stock_id
        except ApiError:
            return []
        if not stock:
            return []
        warehouse = stock.warehouse_id.display_name if 'warehouse_id' in stock._fields and stock.warehouse_id else ''
        return [{
            'location_id': stock.id,
            'location': stock.complete_name,
            'shelf': stock.name,
            'warehouse': warehouse,
            'qty': 0.0,
            'reserved': 0.0,
            'current': True,
        }]

    @api.model
    def _flexi_barcode_product_activity(self, product):
        if 'stock.move' not in self.env:
            return []
        moves = self.env['stock.move'].sudo().search([
            ('product_id', '=', product.id),
            ('company_id', '=', self.env.company.id),
            ('state', '=', 'done'),
        ], order='date desc, id desc', limit=6)
        rows = []
        for move in moves:
            picking = move.picking_id
            user = picking.user_id if picking and picking.user_id else move.write_uid
            rows.append({
                'title': picking.name if picking else move.display_name,
                'detail': move.origin or (picking.partner_id.display_name if picking and picking.partner_id else ''),
                'date': fields.Datetime.to_string(move.date) if move.date else '',
                'qty': move.quantity if 'quantity' in move._fields else move.product_uom_qty,
                'uom': product.uom_id.name,
                'user': user.display_name if user else '',
            })
        return rows

    @api.model
    def _flexi_barcode_is_sale_picking(self, picking):
        if not picking or picking.state == 'cancel':
            return False
        if 'sale_id' in picking._fields and picking.sale_id and picking.sale_id.company_id == picking.company_id:
            return True
        origin = picking.origin or ''
        if not origin or 'sale.order' not in self.env:
            return False
        return bool(self.env['sale.order'].sudo().search_count([
            ('company_id', '=', picking.company_id.id),
            ('name', '=', origin),
        ]))

    @api.model
    def _flexi_barcode_sale_pickings(self):
        if 'stock.picking' not in self.env or 'sale_id' not in self.env['stock.picking']._fields:
            return self.env['stock.picking'].browse()
        return self.env['stock.picking'].sudo().search([
            ('company_id', '=', self.env.company.id),
            ('picking_type_id.code', '=', 'outgoing'),
            ('sale_id', '!=', False),
            ('state', 'in', ('assigned', 'confirmed', 'waiting')),
        ], order='scheduled_date asc, id asc', limit=30)

    def _flexi_barcode_sale_picking(self, picking_id):
        picking = self.env['stock.picking'].sudo().browse(int(picking_id)).exists()
        if (
            not picking
            or picking.company_id != self.env.company
            or picking.picking_type_id.code != 'outgoing'
            or not self._flexi_barcode_is_sale_picking(picking)
        ):
            raise ApiError('NOT_FOUND', self.env._('This delivery was not found.'), 404)
        if picking.state in ('done', 'cancel'):
            raise ApiError('VALIDATION_ERROR', self.env._('This delivery is already closed.'), 422)
        return picking

    def _flexi_barcode_delivery_card(self, picking):
        lines = []
        for move in picking.move_ids.filtered(lambda item: item.state != 'cancel'):
            uom = flexi_barcode_move_uom(move) or move.product_id.uom_id
            lines.append({
                'product': move.product_id.display_name,
                'qty': move.product_uom_qty,
                'uom': uom.name if uom else '',
            })
        sale = picking.sale_id if 'sale_id' in picking._fields else self.env['sale.order'].browse()
        return {
            'id': picking.id,
            'name': picking.name,
            'origin': picking.origin or (sale.name if sale else ''),
            'partner': picking.partner_id.display_name or '',
            'state': picking.state,
            'ready': picking.state == 'assigned',
            'scheduled': fields.Datetime.to_string(picking.scheduled_date) if picking.scheduled_date else '',
            'lines': lines,
        }

    @api.model
    def _flexi_barcode_official_report(self, xmlid, records, filename, base_url):
        action = self.env.ref(xmlid, raise_if_not_found=False)
        if not action:
            raise ApiError('UNAVAILABLE', self.env._('This Odoo document is not installed.'), 404)
        action = action.sudo()
        records = records.sudo()
        safe_name = (filename or 'document').replace('/', '-')
        try:
            pdf, _kind = action._render_qweb_pdf(action.report_name, records.ids)
        except Exception:
            pdf = None
        if pdf:
            return {
                'format': 'pdf',
                'filename': '%s.pdf' % safe_name,
                'content': base64.b64encode(pdf).decode(),
                'base_url': base_url or '',
            }
        try:
            html, _kind = action._render_qweb_html(action.report_name, records.ids)
        except Exception as error:
            raise ApiError(
                'VALIDATION_ERROR',
                self.env._('Odoo could not render this document. Install the same report tools used by the Odoo print button.'),
                422,
            ) from error
        text = html.decode() if isinstance(html, bytes) else str(html)
        return {
            'format': 'html',
            'filename': '%s.html' % safe_name,
            'content': self._flexi_barcode_printable_html(self._flexi_barcode_absolute_assets(text, base_url)),
            'base_url': base_url or '',
        }

    @api.model
    def _flexi_barcode_absolute_assets(self, html, base_url):
        base = (base_url or '').rstrip('/')
        if not base:
            return html
        return (
            html.replace('href="/', 'href="%s/' % base)
            .replace("href='/", "href='%s/" % base)
            .replace('src="/', 'src="%s/' % base)
        )

    @api.model
    def _flexi_barcode_sale_order(self, order_id):
        if 'sale.order' not in self.env:
            raise ApiError('UNAVAILABLE', self.env._('Sales is not installed.'), 404)
        order = self.env['sale.order'].sudo().browse(int(order_id)).exists()
        if not order or order.company_id != self.env.company:
            raise ApiError('NOT_FOUND', self.env._('This quotation was not found.'), 404)
        return order

    def _flexi_barcode_company_record(self, model_name, value, required=False):
        if value in (None, False, ''):
            if required:
                raise ApiError('VALIDATION_ERROR', self.env._('A customer is required.'), 422)
            return self.env[model_name].browse()
        record = self.env[model_name].sudo().browse(self._flexi_barcode_int(value, required=True)).exists()
        company = self.env.company
        if not record:
            raise ApiError('NOT_FOUND', self.env._('This record was not found.'), 404)
        if model_name == 'res.users':
            if record.share or company not in record.company_ids:
                raise ApiError('NOT_FOUND', self.env._('This record was not found.'), 404)
            return record
        record_company = record.company_id if 'company_id' in record._fields else self.env['res.company'].browse()
        if record_company and record_company != company:
            raise ApiError('NOT_FOUND', self.env._('This record was not found.'), 404)
        return record

    def _flexi_barcode_int(self, value, required=False):
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            if required or value not in (None, False, ''):
                raise ApiError('VALIDATION_ERROR', self.env._('A record id is required.'), 422)
            return 0
        return value

    def _flexi_barcode_image(self, product):
        """image_128 is a BinaryValue on Odoo 20 and raw or base64 bytes on Odoo 18."""
        try:
            raw = product.image_128
        except (AccessError, UserError, ValueError, AttributeError):
            return None
        if not raw:
            return None
        to_base64 = getattr(raw, 'to_base64', None)
        if callable(to_base64):
            try:
                encoded = to_base64()
            except (TypeError, ValueError):
                return None
            return encoded or None
        if isinstance(raw, str):
            return self._flexi_barcode_image_text(raw)
        if isinstance(raw, bytes):
            if raw.startswith((b'\x89PNG', b'\xff\xd8\xff', b'GIF8', b'RIFF')):
                return base64.b64encode(raw).decode()
            try:
                return self._flexi_barcode_image_text(raw.decode('ascii'))
            except UnicodeDecodeError:
                return base64.b64encode(raw).decode()
        return None

    def _flexi_barcode_image_text(self, value):
        compact = ''.join((value or '').split())
        if compact.startswith('data:'):
            compact = compact.split(',', 1)[-1]
        try:
            binary = base64.b64decode(compact, validate=True)
        except (ValueError, TypeError):
            return None
        if binary.startswith((b'\x89PNG', b'\xff\xd8\xff', b'GIF8', b'RIFF', b'<svg', b'<?xml')):
            return compact
        try:
            inner = base64.b64decode(binary, validate=True)
        except (ValueError, TypeError):
            return None
        if inner.startswith((b'\x89PNG', b'\xff\xd8\xff', b'GIF8', b'RIFF')):
            return base64.b64encode(inner).decode()
        return None

    def _flexi_barcode_plain(self, value):
        if not value:
            return ''
        return re.sub(r'<[^>]+>', ' ', str(value)).strip()

    def _flexi_barcode_pos_customer(self, partner):
        return {
            'id': partner.id,
            'name': partner.display_name,
            'phone': partner.phone or '',
            'email': partner.email or '',
        }

    def _flexi_barcode_pos_price_allowed(self, config):
        if not config.restrict_price_control:
            return True
        return self._flexi_barcode_user_has_group(self.env.user, 'point_of_sale.group_pos_manager')

    def _flexi_barcode_pos_pricelist(self, config, partner):
        pricelist = config.pricelist_id
        if not partner or not config.use_pricelist:
            return pricelist
        specific = partner.specific_property_product_pricelist if 'specific_property_product_pricelist' in partner._fields else False
        partner_list = specific or partner.property_product_pricelist
        if partner_list and partner_list in config.available_pricelist_ids:
            return partner_list
        return pricelist

    def _flexi_barcode_pos_fiscal_position(self, config, partner):
        default = config.default_fiscal_position_id
        if not partner:
            return default
        partner_position = partner.property_account_position_id
        if partner_position and partner_position in config.fiscal_position_ids:
            return partner_position
        return default

    def _flexi_barcode_pos_order(self, config, session, partner, raw_lines, order_discount):
        company = self.env.company
        pricelist = self._flexi_barcode_pos_pricelist(config, partner)
        fiscal_position = self._flexi_barcode_pos_fiscal_position(config, partner)
        order = self.env['pos.order'].sudo().with_company(company).create({
            'session_id': session.id,
            'company_id': company.id,
            'pricelist_id': pricelist.id if pricelist else False,
            'fiscal_position_id': fiscal_position.id if fiscal_position else False,
            'partner_id': partner.id if partner else False,
            'user_id': self.env.user.id,
            'amount_tax': 0.0,
            'amount_total': 0.0,
            'amount_paid': 0.0,
            'amount_return': 0.0,
        })
        price_allowed = self._flexi_barcode_pos_price_allowed(config)
        for raw in raw_lines:
            if not isinstance(raw, dict):
                raise ApiError('VALIDATION_ERROR', self.env._('Each line needs a product.'), 422)
            product = self.env['product.product'].sudo().browse(self._flexi_barcode_int(raw.get('product_id'), required=True)).exists()
            if not product or not product.sale_ok or (product.company_id and product.company_id != company):
                raise ApiError('NOT_FOUND', self.env._('This product is not on the register.'), 404)
            qty = raw.get('qty', 1)
            if isinstance(qty, bool) or not isinstance(qty, (int, float)) or qty <= 0:
                raise ApiError('VALIDATION_ERROR', self.env._('The quantity must be greater than zero.'), 422)
            catalog_price = pricelist._get_product_price(product, qty) if pricelist else product.lst_price
            price = catalog_price
            if 'price_unit' in raw and raw.get('price_unit') not in (None, False, ''):
                price = self._flexi_barcode_amount(raw.get('price_unit'), minimum=0.0)
                if not price_allowed and not self._flexi_barcode_same_money(price, catalog_price):
                    raise ApiError(
                        'FORBIDDEN',
                        self.env._('Only a point of sale manager can change the price on this register.'),
                        403,
                    )
            discount = 0.0
            if 'discount' in raw and raw.get('discount') not in (None, False, ''):
                discount = self._flexi_barcode_amount(raw.get('discount'), minimum=0.0, maximum=100.0)
            if discount and not config.manual_discount:
                raise ApiError('VALIDATION_ERROR', self.env._('Line discounts are disabled on this register.'), 422)
            taxes = product.taxes_id.filtered_domain(self.env['account.tax']._check_company_domain(company))
            line = self.env['pos.order.line'].sudo().create({
                'order_id': order.id,
                'product_id': product.id,
                'qty': qty,
                'price_unit': price,
                'discount': discount,
                'price_subtotal': 0.0,
                'price_subtotal_incl': 0.0,
                'full_product_name': product.display_name,
                'tax_ids': [Command.set(taxes.ids)],
            })
            line.write(line._compute_amount_line_all())
        self._flexi_barcode_pos_global_discount(order, config, order_discount)
        return order

    def _flexi_barcode_pos_global_discount(self, order, config, raw_discount):
        if raw_discount in (None, False, '', 0, 0.0):
            return
        percent = self._flexi_barcode_amount(raw_discount, minimum=0.0, maximum=100.0)
        if not percent:
            return
        product = config.discount_product_id if 'discount_product_id' in config._fields else self.env['product.product'].browse()
        if not product:
            raise ApiError('VALIDATION_ERROR', self.env._('Global discounts are not enabled on this register.'), 422)
        account_tax = self.env['account.tax']
        base_lines = []
        for line in order.lines:
            base_lines.append(account_tax._prepare_base_line_for_taxes_computation(
                line,
                quantity=line.qty,
                discount=line.discount,
                price_unit=line.price_unit,
                tax_ids=line.tax_ids,
                product_id=line.product_id,
                currency_id=order.currency_id or order.company_id.currency_id,
            ))
        account_tax._add_tax_details_in_base_lines(base_lines, order.company_id)
        account_tax._round_base_lines_tax_details(base_lines, order.company_id)
        discount_lines = account_tax._prepare_global_discount_lines(
            base_lines,
            order.company_id,
            'percent',
            percent,
            grouping_function=lambda base_line: {'product_id': product},
        )
        for base in discount_lines:
            taxes = base.get('tax_ids') or self.env['account.tax']
            tax_ids = taxes.ids if hasattr(taxes, 'ids') else list(taxes)
            line = self.env['pos.order.line'].sudo().create({
                'order_id': order.id,
                'product_id': product.id,
                'qty': base.get('quantity') or 1.0,
                'price_unit': base.get('price_unit') or 0.0,
                'discount': 0.0,
                'price_subtotal': 0.0,
                'price_subtotal_incl': 0.0,
                'full_product_name': product.display_name,
                'tax_ids': [Command.set(tax_ids)],
            })
            line.write(line._compute_amount_line_all())

    def _flexi_barcode_pos_ensure_receivable(self, config):
        """Give the POS customer a receivable account when the company has one and the customer does not."""
        company = config.company_id
        account = company.account_default_pos_receivable_account_id
        if not account:
            account = self.env['account.account'].with_company(company).search([
                ('account_type', '=', 'asset_receivable'),
                ('company_ids', 'in', company.id),
            ], limit=1)
            if account:
                company.sudo().account_default_pos_receivable_account_id = account
        partner = config.default_partner_id if 'default_partner_id' in config._fields else self.env['res.partner']
        if account and partner and not partner.with_company(company).property_account_receivable_id:
            partner.with_company(company).sudo().property_account_receivable_id = account
        if not account:
            raise ApiError(
                'VALIDATION_ERROR',
                self.env._('Set a receivable account for the point of sale before closing the session.'),
                422,
            )

    def _flexi_barcode_session_orders(self, session):
        """get_session_orders on Odoo 18+, the plain One2many on Odoo 17."""
        if hasattr(session, 'get_session_orders'):
            return session.get_session_orders()
        return session.order_ids

    def _flexi_barcode_invoice_customer_account_orders(self, session):
        """Customer-account orders are invoiced before closing, the same way the Odoo register does."""
        if hasattr(session, '_get_order_for_session_closing') and 'is_singly_invoiced' in self.env['pos.order']._fields:
            orders = session._get_order_for_session_closing().filtered(
                lambda order: not order.is_singly_invoiced and any(
                    payment.payment_method_id.type == 'pay_later' for payment in order.payment_ids
                )
            )
        else:
            orders = self._flexi_barcode_session_orders(session).filtered(
                lambda order: not order.account_move and any(
                    payment.payment_method_id.type == 'pay_later' for payment in order.payment_ids
                )
            )
        for order in orders:
            if not order.partner_id:
                raise ApiError(
                    'VALIDATION_ERROR',
                    self.env._('A customer account payment needs a customer before the session can close.'),
                    422,
                )
            if hasattr(order, '_generate_order_invoice'):
                # The Odoo register marks a customer-account order "to invoice";
                # current Odoo 20 invoices only orders flagged that way.
                if 'to_invoice' in order._fields:
                    order.to_invoice = True
                order._generate_order_invoice()
            else:
                order._generate_pos_order_invoice()

    def _flexi_barcode_pos_expected_closing(self, session):
        """The amounts the Odoo closing screen shows, so the counted difference stays zero."""
        orders = session._get_order_for_session_closing()
        payments = orders.payment_ids.filtered(lambda payment: payment.payment_method_id.type != 'pay_later')
        cash_method = session.config_id._get_cash_payment_method()
        closing = {}
        if cash_method:
            cash_payments = payments.filtered_domain([
                ('payment_method_id', '=', cash_method.id),
                ('pos_order_id.is_singly_invoiced', '=', False),
            ])
            closing[cash_method.id] = (session.bank_statement_id.balance_end or 0.0) + sum(cash_payments.mapped('amount'))
        for method in session.payment_method_ids - cash_method:
            method_payments = payments.filtered(lambda payment, method=method: payment.payment_method_id == method)
            closing[method.id] = sum(method_payments.mapped('amount'))
        return closing

    def _flexi_barcode_pos_ticket(self, order, payment):
        return {
            'id': order.id,
            'name': order.pos_reference or order.name,
            'amount': self._flexi_barcode_money(order.amount_total),
            'state': order.state,
            'date': fields.Datetime.to_string(order.date_order),
            'config': order.config_id.display_name if order.config_id else '',
            'payment': payment or '',
            'partner': order.partner_id.display_name or '',
            'invoiced': bool(order.account_move),
            'lines': [
                {
                    'product': line.full_product_name or line.product_id.display_name,
                    'qty': line.qty,
                    'price': self._flexi_barcode_money(line.price_unit),
                    'discount': line.discount,
                    'image': self._flexi_barcode_image(line.product_id),
                }
                for line in order.lines
            ],
        }

    def _flexi_barcode_amount(self, value, minimum=0.0, maximum=None):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ApiError('VALIDATION_ERROR', self.env._('A number is required.'), 422)
        number = float(value)
        if number < minimum or (maximum is not None and number > maximum):
            raise ApiError('VALIDATION_ERROR', self.env._('The number is outside the allowed range.'), 422)
        return number

    def _flexi_barcode_same_money(self, left, right):
        currency = self.env.company.currency_id
        if currency:
            return currency.compare_amounts(left or 0.0, right or 0.0) == 0
        return round(float(left or 0.0), 2) == round(float(right or 0.0), 2)

    def _flexi_barcode_pos_notify(self, config, session, order=None):
        """Tell an open Odoo register that this phone changed the session."""
        records = {'pos.order': order.ids} if order else {}
        notify = getattr(config.sudo(), 'notify_synchronisation', None)
        if not callable(notify):
            # Odoo 17 has no live register notice; the register reloads its orders.
            return
        try:
            with self.env.cr.savepoint():
                config.sudo().notify_synchronisation(session.id, 0, records)
        except Exception:
            _logger.exception('POS synchronisation notice failed for session %s', session.id)

    def _flexi_barcode_pos_z_report(self, session):
        """The same Z receipt the Odoo register prints after closing."""
        details = self.env['report.point_of_sale.report_saledetails'].sudo().get_sale_details(session_ids=[session.id])
        currency = session.currency_id or session.company_id.currency_id

        def money(amount):
            return formatLang(self.env, amount or 0.0, currency_obj=currency)

        def categories(groups):
            grouped = []
            for group in groups:
                products = {}
                for product in group.get('products') or []:
                    bucket = products.setdefault(product['product_id'], {
                        'name': product.get('product_name') or '',
                        'quantity': 0.0,
                        'total_paid': 0.0,
                    })
                    bucket['quantity'] += product.get('quantity') or 0.0
                    bucket['total_paid'] += product.get('total_paid') or 0.0
                grouped.append({
                    'category_name': group.get('name') or '',
                    'total_quantity': group.get('qty') or 0.0,
                    'total': money(group.get('total_paid')),
                    'products': [
                        {
                            'name': item['name'],
                            'quantity': item['quantity'],
                            'total_paid': money(item['total_paid']),
                        }
                        for item in products.values()
                    ],
                })
            return grouped

        config = session.config_id
        company = session.company_id
        logo = False
        if 'logo' in config._fields and config.logo:
            try:
                logo = image_data_uri(config.logo)
            except (TypeError, ValueError):
                logo = False
        if self.env.ref('point_of_sale.pos_sale_details_receipt', raise_if_not_found=False):
            html_doc = self.env['ir.qweb']._render('point_of_sale.pos_sale_details_receipt', {
                'company': {'vat': company.vat or '', 'name': company.name},
                'config': {
                    'name': config.name,
                    'receipt_address': config.receipt_address if 'receipt_address' in config._fields else '',
                    'phone': (config.phone if 'phone' in config._fields else '') or company.phone or '',
                    'email': (config.email if 'email' in config._fields else '') or company.email or '',
                    'website': (config.website if 'website' in config._fields else '') or (company.website if 'website' in company._fields else '') or '',
                },
                'image': {'logo': logo},
                'extra_data': {
                    'vat_label': company.country_id.vat_label or 'Tax ID',
                    'total_paid': money((details.get('currency') or {}).get('total_paid') if isinstance(details.get('currency'), dict) else details.get('total_paid')),
                    'taxes': [
                        {'name': tax.get('name') or '', 'tax_amount': money(tax.get('tax_amount'))}
                        for tax in details.get('taxes') or []
                    ],
                    'sold': categories(details.get('products') or []),
                    'refund': categories(details.get('refund_products') or []),
                    'cancel': categories(details.get('cancelled_products') or []),
                    'payments': [
                        {'name': payment.get('name') or '', 'total': money(payment.get('total'))}
                        for payment in details.get('payments') or []
                    ],
                    'session_state': session.state,
                    'date': fields.Datetime.to_string(fields.Datetime.now()),
                },
            })
        else:
            total = details.get('total_paid')
            html_doc = (
                '<div id="pos-receipt"><h1>Z Report</h1><p>%s</p><p>%s</p></div>'
            ) % (
                html.escape(session.name or ''),
                html.escape(money(total)),
            )
        return {
            'format': 'html',
            'filename': '%s-Z.html' % session.name,
            'content': self._flexi_barcode_printable_html(html_doc),
            'base_url': '',
        }

    def _flexi_barcode_sales_teams(self):
        if 'crm.team' not in self.env:
            return []
        teams = self.env['crm.team'].sudo().search([
            '|', ('company_id', '=', False), ('company_id', '=', self.env.company.id),
        ], order='name, id')
        return [{'id': team.id, 'name': team.display_name} for team in teams]

    def _flexi_barcode_pos_registers(self):
        if 'pos.config' not in self.env:
            return []
        configs = self.env['pos.config'].sudo().search([
            ('company_id', '=', self.env.company.id),
        ], order='name, id')
        Session = self.env['pos.session'].sudo()
        rows = []
        for config in configs:
            opened = Session.search_count([
                ('config_id', '=', config.id),
                ('state', '=', 'opened'),
            ])
            rows.append({
                'id': config.id,
                'name': config.display_name,
                'open': bool(opened),
            })
        return rows

    def _flexi_barcode_scope_record(self, model_name, value):
        if model_name not in self.env:
            return self.env['res.company'].browse()
        number = self._flexi_barcode_query_id(value)
        if not number:
            return self.env[model_name].browse()
        record = self.env[model_name].sudo().browse(number).exists()
        if not record:
            return self.env[model_name].browse()
        company = record.company_id if 'company_id' in record._fields else self.env['res.company'].browse()
        if company and company != self.env.company:
            return self.env[model_name].browse()
        return record

    def _flexi_barcode_team_domain(self, team):
        if not team or team._name != 'crm.team' or 'sale.order' not in self.env:
            return []
        if 'team_id' not in self.env['sale.order']._fields:
            return []
        return [('team_id', '=', team.id)]

    def _flexi_barcode_config_domain(self, config):
        if not config or config._name != 'pos.config' or 'pos.order' not in self.env:
            return []
        if 'config_id' not in self.env['pos.order']._fields:
            return []
        return [('config_id', '=', config.id)]

    def _flexi_barcode_query_id(self, value):
        if isinstance(value, bool) or value in (None, False, ''):
            return 0
        if isinstance(value, int):
            return value if value > 0 else 0
        if isinstance(value, float) and value == int(value):
            return int(value) if value > 0 else 0
        if isinstance(value, str) and value.strip().isdigit():
            return int(value.strip())
        return 0

    def _flexi_barcode_pos_config(self, open_session, config_id=None):
        company = self.env.company
        Session = self.env['pos.session'].sudo()
        Config = self.env['pos.config'].sudo()
        requested = self._flexi_barcode_query_id(config_id)
        if requested:
            config = Config.browse(requested).exists()
            if not config or config.company_id != company:
                raise ApiError('NOT_FOUND', self.env._('This point of sale was not found.'), 404)
            session = Session.search([
                ('config_id', '=', config.id),
                ('state', 'in', ('opened', 'opening_control')),
            ], order='state asc, id desc', limit=1)
        else:
            session = Session.search([
                ('company_id', '=', company.id),
                ('state', 'in', ('opened', 'opening_control')),
            ], order='state asc, id desc', limit=1)
            config = session.config_id if session else Config.search([
                ('company_id', '=', company.id),
            ], order='id', limit=1)
        if not config:
            raise ApiError('UNAVAILABLE', self.env._('No point of sale is configured for this company.'), 404)
        if open_session and (not session or session.state != 'opened'):
            session = self._flexi_barcode_open_pos_session(config)
        if open_session and (not session or session.state != 'opened'):
            raise ApiError(
                'VALIDATION_ERROR',
                self.env._('Open the point of sale session in Odoo before taking payment.'),
                422,
            )
        return config, session

    def _flexi_barcode_open_pos_session(self, config):
        """Open the register as the operator. sudo().open_ui() is refused outside tests."""
        session = config.current_session_id.sudo()
        if session and session.state in ('closing_control', 'closed'):
            session = self.env['pos.session'].browse()
        if not session:
            session = self.env['pos.session'].sudo().create({
                'config_id': config.id,
                'user_id': self.env.user.id,
            })
        if session.state == 'opening_control':
            # set_opening_control on Odoo 18+, set_cashbox_pos on Odoo 17.
            open_session = getattr(session, 'set_opening_control', None) or session.set_cashbox_pos
            try:
                open_session(0, '')
            except UserError as error:
                raise ApiError('VALIDATION_ERROR', str(error), 422) from error
        if session.state != 'opened':
            raise ApiError(
                'VALIDATION_ERROR',
                self.env._('Open the point of sale session in Odoo before taking payment.'),
                422,
            )
        self._flexi_barcode_pos_notify(config, session)
        return session

    def _flexi_barcode_warehouse(self):
        company = self.env.company
        warehouse = company.flexi_barcode_default_warehouse_id
        if not warehouse or warehouse.company_id != company:
            warehouse = self.env['stock.warehouse'].search([('company_id', '=', company.id)], limit=1)
        if not warehouse:
            raise ApiError('VALIDATION_ERROR', self.env._('No warehouse is configured for this company.'), 422)
        return warehouse

    @api.model
    def _flexi_barcode_money(self, value):
        currency = self.env.company.currency_id
        if currency:
            return float(currency.round(value or 0.0))
        return round(float(value or 0.0), 2)

    @api.model
    def _flexi_barcode_change(self, current, previous):
        if not previous:
            return None
        return round((current - previous) / previous * 100.0, 1)

    @api.model
    def _flexi_barcode_day_start(self, day):
        return fields.Datetime.to_string(datetime.combine(day, time.min))

    @api.model
    def _flexi_barcode_day_end(self, day):
        return fields.Datetime.to_string(datetime.combine(day, time.max))
