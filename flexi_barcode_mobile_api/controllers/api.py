# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

import json
import logging
import re
import uuid

from odoo import http
from odoo.exceptions import AccessDenied, AccessError, UserError
from odoo.http import request

from odoo.addons.flexi_barcode_mobile_api.models.api_error import ApiError

_logger = logging.getLogger(__name__)

MAX_BODY_BYTES = 32 * 1024
_CORRELATION = re.compile(r'^[A-Za-z0-9._:-]{1,64}$')


class FlexiBarcodeMobileApi(http.Controller):

    @http.route(
        '/flexi_barcode/v1/auth/token',
        type='http', auth='public', methods=['POST'], csrf=False, save_session=False,
    )
    def auth_token(self):
        return self._guard(self._auth_token)

    @http.route(
        '/flexi_barcode/v1/auth/revoke',
        type='http', auth='public', methods=['POST'], csrf=False, save_session=False,
    )
    def auth_revoke(self):
        return self._guard(self._auth_revoke)

    @http.route(
        '/flexi_barcode/v1/auth/rotate',
        type='http', auth='public', methods=['POST'], csrf=False, save_session=False,
    )
    def auth_rotate(self):
        return self._guard(self._auth_rotate)

    @http.route(
        '/flexi_barcode/v1/subscription',
        type='http', auth='public', methods=['GET'], csrf=False, save_session=False,
    )
    def subscription(self):
        return self._guard(self._subscription)

    @http.route(
        '/flexi_barcode/v1/products',
        type='http', auth='public', methods=['GET'], csrf=False, save_session=False,
    )
    def products(self):
        return self._guard(self._products)

    @http.route(
        '/flexi_barcode/v1/products/<int:product_id>',
        type='http', auth='public', methods=['GET'], csrf=False, save_session=False,
    )
    def product_detail(self, product_id):
        return self._guard(lambda correlation: self._product_detail(correlation, product_id))

    @http.route(
        '/flexi_barcode/v1/deliveries',
        type='http', auth='public', methods=['GET'], csrf=False, save_session=False,
    )
    def deliveries(self):
        return self._guard(self._deliveries)

    @http.route(
        '/flexi_barcode/v1/deliveries/<int:picking_id>/open',
        type='http', auth='public', methods=['POST'], csrf=False, save_session=False,
    )
    def delivery_open(self, picking_id):
        return self._guard(lambda correlation: self._delivery_open(correlation, picking_id))

    @http.route(
        '/flexi_barcode/v1/deliveries/<int:picking_id>/ship',
        type='http', auth='public', methods=['POST'], csrf=False, save_session=False,
    )
    def delivery_ship(self, picking_id):
        return self._guard(lambda correlation: self._delivery_ship(correlation, picking_id))

    @http.route(
        '/flexi_barcode/v1/scans',
        type='http', auth='public', methods=['POST'], csrf=False, save_session=False,
    )
    def scans(self):
        return self._guard(self._scans)

    @http.route(
        '/flexi_barcode/v1/sync',
        type='http', auth='public', methods=['POST'], csrf=False, save_session=False,
    )
    def sync(self):
        return self._guard(self._sync)

    @http.route(
        '/flexi_barcode/v1/home',
        type='http', auth='public', methods=['GET'], csrf=False, save_session=False,
    )
    def home(self):
        return self._guard(self._home)

    @http.route(
        '/flexi_barcode/v1/operations',
        type='http', auth='public', methods=['GET'], csrf=False, save_session=False,
    )
    def operations(self):
        return self._guard(self._operations)

    @http.route(
        '/flexi_barcode/v1/locations',
        type='http', auth='public', methods=['GET'], csrf=False, save_session=False,
    )
    def locations(self):
        return self._guard(self._locations)

    @http.route(
        '/flexi_barcode/v1/locations/<int:location_id>',
        type='http', auth='public', methods=['GET'], csrf=False, save_session=False,
    )
    def location_stock(self, location_id):
        return self._guard(lambda correlation: self._location_stock(correlation, location_id))

    @http.route(
        '/flexi_barcode/v1/operations',
        type='http', auth='public', methods=['POST'], csrf=False, save_session=False,
    )
    def operations_start(self):
        return self._guard(self._operations_start)

    @http.route(
        '/flexi_barcode/v1/operations/<int:session_id>/scan',
        type='http', auth='public', methods=['POST'], csrf=False, save_session=False,
    )
    def operation_scan(self, session_id):
        return self._guard(lambda correlation: self._operation_scan(correlation, session_id))

    @http.route(
        '/flexi_barcode/v1/operations/<int:session_id>/validate',
        type='http', auth='public', methods=['POST'], csrf=False, save_session=False,
    )
    def operation_validate(self, session_id):
        return self._guard(lambda correlation: self._operation_validate(correlation, session_id))

    @http.route(
        '/flexi_barcode/v1/operations/<int:session_id>/lines/<int:line_id>',
        type='http', auth='public', methods=['POST'], csrf=False, save_session=False,
    )
    def operation_line_qty(self, session_id, line_id):
        return self._guard(lambda correlation: self._operation_line_qty(correlation, session_id, line_id))

    @http.route(
        '/flexi_barcode/v1/operations/<int:session_id>/cancel',
        type='http', auth='public', methods=['POST'], csrf=False, save_session=False,
    )
    def operation_cancel(self, session_id):
        return self._guard(lambda correlation: self._operation_cancel(correlation, session_id))

    @http.route(
        '/flexi_barcode/v1/operations/<int:session_id>/print',
        type='http', auth='public', methods=['GET'], csrf=False, save_session=False,
    )
    def operation_print(self, session_id):
        return self._guard(lambda correlation: self._operation_print(correlation, session_id))

    @http.route(
        '/flexi_barcode/v1/lookup',
        type='http', auth='public', methods=['POST'], csrf=False, save_session=False,
    )
    def lookup(self):
        return self._guard(self._lookup)

    @http.route(
        '/flexi_barcode/v1/sales',
        type='http', auth='public', methods=['GET'], csrf=False, save_session=False,
    )
    def sales(self):
        return self._guard(self._sales)

    @http.route(
        '/flexi_barcode/v1/sales/form',
        type='http', auth='public', methods=['GET'], csrf=False, save_session=False,
    )
    def sales_form(self):
        return self._guard(self._sales_form)

    @http.route(
        '/flexi_barcode/v1/sales',
        type='http', auth='public', methods=['POST'], csrf=False, save_session=False,
    )
    def sales_create(self):
        return self._guard(self._sales_create)

    @http.route(
        '/flexi_barcode/v1/sales/<int:order_id>',
        type='http', auth='public', methods=['GET'], csrf=False, save_session=False,
    )
    def sale_detail(self, order_id):
        return self._guard(lambda correlation: self._sale_detail(correlation, order_id))

    @http.route(
        '/flexi_barcode/v1/sales/<int:order_id>/confirm',
        type='http', auth='public', methods=['POST'], csrf=False, save_session=False,
    )
    def sale_confirm(self, order_id):
        return self._guard(lambda correlation: self._sale_confirm(correlation, order_id))

    @http.route(
        '/flexi_barcode/v1/sales/<int:order_id>/draft',
        type='http', auth='public', methods=['POST'], csrf=False, save_session=False,
    )
    def sale_draft(self, order_id):
        return self._guard(lambda correlation: self._sale_draft(correlation, order_id))

    @http.route(
        '/flexi_barcode/v1/sales/<int:order_id>/return',
        type='http', auth='public', methods=['POST'], csrf=False, save_session=False,
    )
    def sale_return(self, order_id):
        return self._guard(lambda correlation: self._sale_return(correlation, order_id))

    @http.route(
        '/flexi_barcode/v1/sales/<int:order_id>/scan',
        type='http', auth='public', methods=['POST'], csrf=False, save_session=False,
    )
    def sale_scan(self, order_id):
        return self._guard(lambda correlation: self._sale_scan(correlation, order_id))

    @http.route(
        '/flexi_barcode/v1/sales/<int:order_id>/print',
        type='http', auth='public', methods=['GET'], csrf=False, save_session=False,
    )
    def sale_print(self, order_id):
        return self._guard(lambda correlation: self._sale_print(correlation, order_id))

    @http.route(
        '/flexi_barcode/v1/sales/<int:order_id>/lines/<int:line_id>',
        type='http', auth='public', methods=['POST'], csrf=False, save_session=False,
    )
    def sale_line_update(self, order_id, line_id):
        return self._guard(lambda correlation: self._sale_line_update(correlation, order_id, line_id))

    @http.route(
        '/flexi_barcode/v1/pos',
        type='http', auth='public', methods=['GET'], csrf=False, save_session=False,
    )
    def pos_orders(self):
        return self._guard(self._pos_orders)

    @http.route(
        '/flexi_barcode/v1/pos/orders/<int:order_id>/print',
        type='http', auth='public', methods=['GET'], csrf=False, save_session=False,
    )
    def pos_print(self, order_id):
        return self._guard(lambda correlation: self._pos_print(correlation, order_id))

    @http.route(
        '/flexi_barcode/v1/pos/orders/<int:order_id>/invoice',
        type='http', auth='public', methods=['GET'], csrf=False, save_session=False,
    )
    def pos_invoice_print(self, order_id):
        return self._guard(lambda correlation: self._pos_invoice_print(correlation, order_id))

    @http.route(
        '/flexi_barcode/v1/pos/products',
        type='http', auth='public', methods=['POST'], csrf=False, save_session=False,
    )
    def pos_product(self):
        return self._guard(self._pos_product)

    @http.route(
        '/flexi_barcode/v1/pos/catalog',
        type='http', auth='public', methods=['GET'], csrf=False, save_session=False,
    )
    def pos_catalog(self):
        return self._guard(self._pos_catalog)

    @http.route(
        '/flexi_barcode/v1/pos/orders',
        type='http', auth='public', methods=['POST'], csrf=False, save_session=False,
    )
    def pos_pay(self):
        return self._guard(self._pos_pay)

    @http.route(
        '/flexi_barcode/v1/pos/customers',
        type='http', auth='public', methods=['GET'], csrf=False, save_session=False,
    )
    def pos_customers(self):
        return self._guard(self._pos_customers)

    @http.route(
        '/flexi_barcode/v1/pos/customers',
        type='http', auth='public', methods=['POST'], csrf=False, save_session=False,
    )
    def pos_customer_create(self):
        return self._guard(self._pos_customer_create)

    @http.route(
        '/flexi_barcode/v1/pos/session/close',
        type='http', auth='public', methods=['POST'], csrf=False, save_session=False,
    )
    def pos_session_close(self):
        return self._guard(self._pos_session_close)

    @http.route(
        '/flexi_barcode/v1/price/check',
        type='http', auth='public', methods=['POST'], csrf=False, save_session=False,
    )
    def price_check(self):
        return self._guard(self._price_check)

    @http.route(
        '/flexi_barcode/v1/labels/preview',
        type='http', auth='public', methods=['POST'], csrf=False, save_session=False,
    )
    def label_preview(self):
        return self._guard(self._label_preview)

    @http.route(
        '/flexi_barcode/v1/labels/print',
        type='http', auth='public', methods=['POST'], csrf=False, save_session=False,
    )
    def label_print(self):
        return self._guard(self._label_print)

    @http.route(
        '/flexi_barcode/v1/labels/options',
        type='http', auth='public', methods=['GET'], csrf=False, save_session=False,
    )
    def label_options(self):
        return self._guard(self._label_options)

    @http.route(
        '/flexi_barcode/v1/sales/<int:order_id>/adjustments',
        type='http', auth='public', methods=['POST'], csrf=False, save_session=False,
    )
    def sale_adjustments(self, order_id):
        return self._guard(lambda correlation: self._sale_adjustments(correlation, order_id))

    @http.route(
        '/flexi_barcode/v1/push/register',
        type='http', auth='public', methods=['POST'], csrf=False, save_session=False,
    )
    def push_register(self):
        return self._guard(self._push_register)

    @http.route(
        '/flexi_barcode/v1/push/unregister',
        type='http', auth='public', methods=['POST'], csrf=False, save_session=False,
    )
    def push_unregister(self):
        return self._guard(self._push_unregister)

    def _guard(self, handler):
        correlation = self._correlation()
        try:
            if not request.db:
                raise ApiError(
                    'DATABASE_REQUIRED',
                    'Send the X-Odoo-Database header.',
                    400,
                )
            return handler(correlation)
        except ApiError as error:
            return self._respond(correlation, {
                'status': error.status,
                'data': error.data,
                'error': {'code': error.code, 'message': error.message},
            })
        except AccessDenied:
            return self._respond(correlation, {
                'status': 401,
                'error': {'code': 'AUTH_INVALID', 'message': 'The bearer token is not valid.'},
            })
        except AccessError:
            return self._respond(correlation, {
                'status': 403,
                'error': {'code': 'FORBIDDEN', 'message': 'You are not allowed to use Flexi Barcode.'},
            })
        except (UserError, ValueError) as error:
            return self._respond(correlation, {
                'status': 422,
                'error': {'code': 'VALIDATION_ERROR', 'message': str(error)},
            })
        except Exception:
            _logger.exception('Flexi Barcode API failed correlation=%s', correlation)
            return self._respond(correlation, {
                'status': 500,
                'error': {'code': 'INTERNAL', 'message': 'The request could not be completed.'},
            })

    def _auth_token(self, correlation):
        payload = self._read_json()
        data = request.env['flexi.barcode.api'].with_context(
            flexi_barcode_correlation_id=correlation,
        ).flexi_barcode_issue_token(payload, correlation)
        return self._respond(correlation, {'status': 200, 'data': data})

    def _auth_revoke(self, correlation):
        raw = self._bearer()
        data = request.env['flexi.barcode.api'].flexi_barcode_revoke(raw, correlation)
        return self._respond(correlation, {'status': 200, 'data': data})

    def _auth_rotate(self, correlation):
        raw = self._bearer()
        data = request.env['flexi.barcode.api'].flexi_barcode_rotate(raw, correlation)
        return self._respond(correlation, {'status': 200, 'data': data})

    def _subscription(self, correlation):
        env = self._user_env(correlation)
        data = env['flexi.barcode.api'].flexi_barcode_subscription_status()
        return self._respond(correlation, {'status': 200, 'data': data})

    def _products(self, correlation):
        env = self._user_env(correlation)
        args = request.httprequest.args
        limit = self._query_int(args.get('limit'), default=20)
        cursor = self._query_int(args.get('cursor'), default=0)
        images = args.get('images') in ('1', 'true')
        locations = args.get('locations') in ('1', 'true')
        data = env['flexi.barcode.api'].flexi_barcode_products(
            limit, cursor, images=images, locations=locations, query=args.get('q') or '',
        )
        return self._respond(correlation, {'status': 200, 'data': data})

    def _product_detail(self, correlation, product_id):
        env = self._user_env(correlation, 'stock')
        data = env['flexi.barcode.api'].flexi_barcode_product(product_id)
        return self._respond(correlation, {'status': 200, 'data': data})

    def _deliveries(self, correlation):
        env = self._user_env(correlation, 'deliver')
        data = env['flexi.barcode.api'].flexi_barcode_ready_deliveries()
        return self._respond(correlation, {'status': 200, 'data': data})

    def _delivery_open(self, correlation, picking_id):
        env = self._user_env(correlation, 'deliver')
        data = env['flexi.barcode.api'].flexi_barcode_open_delivery(picking_id)
        return self._respond(correlation, {'status': 200, 'data': data})

    def _delivery_ship(self, correlation, picking_id):
        env = self._user_env(correlation, 'deliver')
        data = env['flexi.barcode.api'].flexi_barcode_ship_delivery(picking_id)
        return self._respond(correlation, {'status': 200, 'data': data})

    def _scans(self, correlation):
        env = self._user_env(correlation)
        outcome = env['flexi.barcode.api'].flexi_barcode_apply_scan(self._read_json(), correlation)
        return self._respond(correlation, outcome)

    def _sync(self, correlation):
        env = self._user_env(correlation)
        data = env['flexi.barcode.api'].flexi_barcode_sync(self._read_json(), correlation)
        return self._respond(correlation, {'status': 200, 'data': data})

    def _home(self, correlation):
        env = self._user_env(correlation)
        args = request.httprequest.args
        data = env['flexi.barcode.api'].flexi_barcode_home(
            team_id=args.get('team_id'),
            config_id=args.get('config_id'),
        )
        return self._respond(correlation, {'status': 200, 'data': data})

    def _operations(self, correlation):
        env = self._user_env(correlation)
        operation = request.httprequest.args.get('operation') or ''
        data = env['flexi.barcode.api'].flexi_barcode_operations(operation)
        return self._respond(correlation, {'status': 200, 'data': data})

    def _locations(self, correlation):
        env = self._user_env(correlation)
        data = env['flexi.barcode.api'].flexi_barcode_locations()
        return self._respond(correlation, {'status': 200, 'data': data})

    def _location_stock(self, correlation, location_id):
        env = self._user_env(correlation, 'stock')
        data = env['flexi.barcode.api'].flexi_barcode_location_stock(location_id)
        return self._respond(correlation, {'status': 200, 'data': data})

    def _operations_start(self, correlation):
        env = self._user_env(correlation)
        data = env['flexi.barcode.api'].flexi_barcode_start_operation(self._read_json())
        return self._respond(correlation, {'status': 200, 'data': data})

    def _operation_scan(self, correlation, session_id):
        env = self._user_env(correlation)
        data = env['flexi.barcode.api'].flexi_barcode_operation_scan(session_id, self._read_json())
        return self._respond(correlation, {'status': 200, 'data': data})

    def _operation_validate(self, correlation, session_id):
        env = self._user_env(correlation)
        data = env['flexi.barcode.api'].flexi_barcode_operation_validate(session_id)
        return self._respond(correlation, {'status': 200, 'data': data})

    def _operation_line_qty(self, correlation, session_id, line_id):
        env = self._user_env(correlation)
        data = env['flexi.barcode.api'].flexi_barcode_operation_set_qty(session_id, line_id, self._read_json())
        return self._respond(correlation, {'status': 200, 'data': data})

    def _operation_cancel(self, correlation, session_id):
        env = self._user_env(correlation)
        data = env['flexi.barcode.api'].flexi_barcode_cancel_operation(session_id)
        return self._respond(correlation, {'status': 200, 'data': data})

    def _operation_print(self, correlation, session_id):
        env = self._user_env(correlation)
        data = env['flexi.barcode.api'].flexi_barcode_print_operation(session_id, self._base_url())
        return self._respond(correlation, {'status': 200, 'data': data})

    def _lookup(self, correlation):
        env = self._user_env(correlation)
        data = env['flexi.barcode.api'].flexi_barcode_lookup(self._read_json())
        return self._respond(correlation, {'status': 200, 'data': data})

    def _sales(self, correlation):
        env = self._user_env(correlation, 'sales')
        args = request.httprequest.args
        data = env['flexi.barcode.api'].flexi_barcode_sales(args.get('q') or '', team_id=args.get('team_id'))
        return self._respond(correlation, {'status': 200, 'data': data})

    def _sales_form(self, correlation):
        env = self._user_env(correlation, 'sales')
        query = request.httprequest.args.get('q') or ''
        data = env['flexi.barcode.api'].flexi_barcode_sale_form(query)
        return self._respond(correlation, {'status': 200, 'data': data})

    def _sales_create(self, correlation):
        env = self._user_env(correlation, 'sales')
        data = env['flexi.barcode.api'].flexi_barcode_create_sale(self._read_json())
        return self._respond(correlation, {'status': 200, 'data': data})

    def _sale_detail(self, correlation, order_id):
        env = self._user_env(correlation, 'sales')
        data = env['flexi.barcode.api'].flexi_barcode_sale(order_id)
        return self._respond(correlation, {'status': 200, 'data': data})

    def _sale_confirm(self, correlation, order_id):
        env = self._user_env(correlation, 'sales')
        data = env['flexi.barcode.api'].flexi_barcode_confirm_sale(order_id)
        return self._respond(correlation, {'status': 200, 'data': data})

    def _sale_draft(self, correlation, order_id):
        env = self._user_env(correlation, 'sales')
        data = env['flexi.barcode.api'].flexi_barcode_reset_sale(order_id)
        return self._respond(correlation, {'status': 200, 'data': data})

    def _sale_return(self, correlation, order_id):
        env = self._user_env(correlation, 'sales')
        data = env['flexi.barcode.api'].flexi_barcode_return_sale(order_id)
        return self._respond(correlation, {'status': 200, 'data': data})

    def _sale_scan(self, correlation, order_id):
        env = self._user_env(correlation, 'sales')
        data = env['flexi.barcode.api'].flexi_barcode_sale_scan(order_id, self._read_json())
        return self._respond(correlation, {'status': 200, 'data': data})

    def _sale_print(self, correlation, order_id):
        env = self._user_env(correlation, 'sales')
        data = env['flexi.barcode.api'].flexi_barcode_print_sale(order_id, self._base_url())
        return self._respond(correlation, {'status': 200, 'data': data})

    def _sale_line_update(self, correlation, order_id, line_id):
        env = self._user_env(correlation, 'sales')
        data = env['flexi.barcode.api'].flexi_barcode_sale_line_update(order_id, line_id, self._read_json())
        return self._respond(correlation, {'status': 200, 'data': data})

    def _pos_orders(self, correlation):
        env = self._user_env(correlation, 'pos')
        today = request.httprequest.args.get('today') in ('1', 'true')
        data = env['flexi.barcode.api'].flexi_barcode_pos_orders(
            today=today,
            config_id=request.httprequest.args.get('config_id'),
        )
        return self._respond(correlation, {'status': 200, 'data': data})

    def _pos_print(self, correlation, order_id):
        env = self._user_env(correlation, 'pos')
        data = env['flexi.barcode.api'].flexi_barcode_print_pos(order_id, self._base_url())
        return self._respond(correlation, {'status': 200, 'data': data})

    def _pos_invoice_print(self, correlation, order_id):
        env = self._user_env(correlation, 'pos')
        data = env['flexi.barcode.api'].flexi_barcode_print_pos_invoice(order_id, self._base_url())
        return self._respond(correlation, {'status': 200, 'data': data})

    def _pos_catalog(self, correlation):
        env = self._user_env(correlation, 'pos')
        data = env['flexi.barcode.api'].flexi_barcode_pos_catalog(
            config_id=request.httprequest.args.get('config_id'),
        )
        return self._respond(correlation, {'status': 200, 'data': data})

    def _pos_product(self, correlation):
        env = self._user_env(correlation, 'pos')
        payload = self._read_json()
        code = payload.get('code') if isinstance(payload, dict) else ''
        data = env['flexi.barcode.api'].flexi_barcode_pos_product(
            code,
            config_id=payload.get('config_id') if isinstance(payload, dict) else None,
        )
        return self._respond(correlation, {'status': 200, 'data': data})

    def _pos_pay(self, correlation):
        env = self._user_env(correlation, 'pos')
        data = env['flexi.barcode.api'].flexi_barcode_pos_pay(self._read_json())
        return self._respond(correlation, {'status': 200, 'data': data})

    def _pos_customers(self, correlation):
        env = self._user_env(correlation, 'pos')
        data = env['flexi.barcode.api'].flexi_barcode_pos_customers(request.httprequest.args.get('q') or '')
        return self._respond(correlation, {'status': 200, 'data': data})

    def _pos_customer_create(self, correlation):
        env = self._user_env(correlation, 'pos')
        data = env['flexi.barcode.api'].flexi_barcode_pos_create_customer(self._read_json())
        return self._respond(correlation, {'status': 200, 'data': data})

    def _pos_session_close(self, correlation):
        env = self._user_env(correlation, 'pos')
        body = self._read_json()
        data = env['flexi.barcode.api'].flexi_barcode_pos_close_session(
            config_id=body.get('config_id') if isinstance(body, dict) else None,
        )
        return self._respond(correlation, {'status': 200, 'data': data})

    def _price_check(self, correlation):
        env = self._user_env(correlation, 'price_check')
        data = env['flexi.barcode.api'].flexi_barcode_price_check(self._read_json())
        return self._respond(correlation, {'status': 200, 'data': data})

    def _label_preview(self, correlation):
        env = self._user_env(correlation, 'labels')
        data = env['flexi.barcode.api'].flexi_barcode_label_preview(self._read_json())
        return self._respond(correlation, {'status': 200, 'data': data})

    def _label_print(self, correlation):
        env = self._user_env(correlation, 'labels')
        data = env['flexi.barcode.api'].flexi_barcode_print_label(self._read_json(), self._base_url())
        return self._respond(correlation, {'status': 200, 'data': data})

    def _label_options(self, correlation):
        env = self._user_env(correlation, 'labels')
        data = env['flexi.barcode.api'].flexi_barcode_label_options()
        return self._respond(correlation, {'status': 200, 'data': data})

    def _sale_adjustments(self, correlation, order_id):
        env = self._user_env(correlation, 'sales')
        data = env['flexi.barcode.api'].flexi_barcode_sale_adjustments(order_id, self._read_json())
        return self._respond(correlation, {'status': 200, 'data': data})

    def _push_register(self, correlation):
        env = self._user_env(correlation)
        payload = self._read_json()
        device = env['flexi.barcode.push.device'].flexi_barcode_register(
            env.user, payload.get('token'), payload.get('platform'), payload.get('app_version'),
        )
        return self._respond(correlation, {'status': 200, 'data': {
            'registered': bool(device),
            'configured': env['flexi.barcode.push.device'].flexi_barcode_push_configured(),
        }})

    def _push_unregister(self, correlation):
        env = self._user_env(correlation)
        env['flexi.barcode.push.device'].flexi_barcode_forget(self._read_json().get('token'))
        return self._respond(correlation, {'status': 200, 'data': {'registered': False}})

    def _base_url(self):
        return (request.httprequest.host_url or '').rstrip('/')

    def _user_env(self, correlation, feature=None):
        env = request.env['flexi.barcode.api'].with_context(
            flexi_barcode_correlation_id=correlation,
        ).flexi_barcode_authenticate(self._bearer())
        if feature:
            env['flexi.barcode.api'].flexi_barcode_require(feature)
        return env

    def _bearer(self):
        header = request.httprequest.headers.get('Authorization') or ''
        scheme, _, value = header.partition(' ')
        if scheme.lower() != 'bearer' or not value.strip():
            raise ApiError('AUTH_REQUIRED', 'A bearer token is required.', 401)
        return value.strip()

    def _read_json(self):
        incoming = request.httprequest
        length = incoming.content_length
        if length is not None and length > MAX_BODY_BYTES:
            raise ApiError('PAYLOAD_TOO_LARGE', 'The request body exceeds 32 KiB.', 413)
        raw = incoming.get_data(cache=False, as_text=False) or b''
        if len(raw) > MAX_BODY_BYTES:
            raise ApiError('PAYLOAD_TOO_LARGE', 'The request body exceeds 32 KiB.', 413)
        if not raw:
            raise ApiError('VALIDATION_ERROR', 'A JSON object is required.', 422)
        try:
            payload = json.loads(raw.decode('utf-8'))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ApiError('VALIDATION_ERROR', 'The request body is not valid JSON.', 422) from error
        if not isinstance(payload, dict):
            raise ApiError('VALIDATION_ERROR', 'The request body must be a JSON object.', 422)
        return payload

    def _query_int(self, value, default):
        if value in (None, ''):
            return default
        if isinstance(value, str) and value.isdigit():
            return int(value)
        raise ApiError('VALIDATION_ERROR', 'Query values must be integers.', 422)

    def _correlation(self):
        incoming = (request.httprequest.headers.get('X-Correlation-Id') or '').strip()
        if _CORRELATION.match(incoming):
            return incoming
        return uuid.uuid4().hex

    def _respond(self, correlation, outcome):
        error = outcome.get('error')
        body = {
            'ok': not error,
            'correlation_id': correlation,
        }
        if outcome.get('replayed'):
            body['replayed'] = True
        if error:
            body['error'] = {'code': error['code'], 'message': error['message']}
        if 'data' in outcome and outcome['data'] is not None:
            body['data'] = outcome['data']
        response = request.make_response(
            json.dumps(body),
            headers=[
                ('Content-Type', 'application/json'),
                ('X-Correlation-Id', correlation),
            ],
            status=outcome.get('status') or 200,
        )
        return response
