# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

from datetime import timedelta

from odoo import api, fields, models
from odoo.exceptions import AccessError, UserError

from .flexi_barcode_compat import flexi_barcode_qty_compare


class FlexiBarcodeScanEvent(models.Model):
    _name = 'flexi.barcode.scan.event'
    _description = 'Barcode Scan Event'
    _order = 'scanned_at desc, id desc'

    barcode = fields.Char(required=True, index=True)
    result = fields.Selection(
        selection=[
            ('found', 'Found'),
            ('ambiguous', 'Ambiguous'),
            ('unknown', 'Unknown'),
            ('duplicate_scan', 'Duplicate scan'),
        ],
        required=True,
        index=True,
    )
    matched_by = fields.Selection(
        selection=[
            ('barcode', 'Product barcode'),
            ('packaging', 'Packaging barcode'),
            ('internal_reference', 'Internal reference'),
        ],
    )
    product_id = fields.Many2one('product.product', index=True)
    device_id = fields.Many2one('flexi.barcode.device', index=True)
    warehouse_id = fields.Many2one('stock.warehouse')
    company_id = fields.Many2one('res.company', required=True, index=True)
    user_id = fields.Many2one('res.users', required=True, default=lambda self: self.env.user)
    scanned_at = fields.Datetime(required=True, default=fields.Datetime.now, index=True)

    @api.model
    def register_scan(self, code, device_identifier=None, warehouse_id=None):
        """Record one scan for the current company.

        The caller must be a barcode user. Device and warehouse records are
        resolved with the caller's access rules before any elevated write.
        """
        self._flexi_barcode_check_operator()
        company = self.env.company
        device = self._flexi_barcode_match_device(device_identifier, company)
        warehouse = self._flexi_barcode_match_warehouse(warehouse_id, company)
        if device:
            device.sudo().write({'last_seen': fields.Datetime.now()})

        products, result, matched_by = self.env['product.product'].flexi_barcode_find(
            code, company,
        )
        product = products[:1]
        if result == 'found' and self._flexi_barcode_is_duplicate(company, code, device):
            result = 'duplicate_scan'

        event = self.sudo().create({
            'barcode': (code or '').strip()[:128] or '-',
            'result': result,
            'matched_by': matched_by,
            'product_id': product.id if result in ('found', 'duplicate_scan') else False,
            'device_id': device.id,
            'warehouse_id': warehouse.id,
            'company_id': company.id,
            'user_id': self.env.user.id,
        })
        self.env['flexi.barcode.audit.log'].flexi_barcode_log(
            name=self.env._('Scan %(code)s', code=event.barcode),
            event_type='scan',
            result=result,
            company_id=company.id,
            user_id=self.env.user.id,
            device_id=device.id,
            res_model=event._name,
            res_id=event.id,
            detail=matched_by or result,
        )
        return event.with_env(self.env)

    @api.model
    def _flexi_barcode_check_operator(self):
        user = self.env.user
        if user._is_superuser() or user.has_group('flexi_barcode_core.group_barcode_user'):
            return
        raise AccessError(self.env._('You are not allowed to scan barcodes.'))

    @api.model
    def _flexi_barcode_match_device(self, identifier, company):
        identifier = (identifier or '').strip()
        if not identifier:
            return self.env['flexi.barcode.device']
        device = self.env['flexi.barcode.device'].search([
            ('identifier', '=', identifier),
            ('company_id', '=', company.id),
            ('active', '=', True),
        ], limit=1)
        if not device:
            raise UserError(self.env._(
                'This scanner is not registered for the current company.',
            ))
        return device

    @api.model
    def _flexi_barcode_match_warehouse(self, warehouse_id, company):
        if warehouse_id:
            warehouse = self.env['stock.warehouse'].browse(int(warehouse_id)).exists()
            if not warehouse or warehouse.company_id != company:
                raise UserError(self.env._(
                    'The warehouse is not available in the current company.',
                ))
            return warehouse
        return company.flexi_barcode_default_warehouse_id

    @api.model
    def _flexi_barcode_is_duplicate(self, company, code, device):
        window = int(company.flexi_barcode_duplicate_window or 0)
        if window <= 0:
            return False
        cutoff = fields.Datetime.now() - timedelta(seconds=window)
        domain = [
            ('company_id', '=', company.id),
            ('barcode', '=', (code or '').strip()[:128]),
            ('result', '=', 'found'),
            ('scanned_at', '>=', cutoff),
            ('device_id', '=', device.id or False),
        ]
        return bool(self.search_count(domain, limit=1))

    @api.model
    def flexi_barcode_operator_board(self, warehouse_id=False):
        """Real counts for the operator dashboard. Missing rules are returned as an empty list."""
        self._flexi_barcode_check_operator()
        company = self.env.company
        warehouses = self.env['stock.warehouse'].search([('company_id', '=', company.id)])
        warehouse = warehouses.browse(int(warehouse_id or 0)).exists()
        if not warehouse or warehouse.company_id != company:
            warehouse = company.flexi_barcode_default_warehouse_id or warehouses[:1]
        inventory = 'flexi.barcode.stock.session' in self.env
        pending = []
        open_sessions = 0
        review_sessions = 0
        if inventory and warehouse:
            Session = self.env['flexi.barcode.stock.session']
            base = [('warehouse_id', '=', warehouse.id), ('company_id', '=', company.id)]
            open_sessions = Session.search_count(base + [('state', 'in', ('counting', 'review'))])
            review_sessions = Session.search_count(base + [('state', '=', 'review')])
            for session in Session.search(base + [('state', 'in', ('counting', 'review'))], limit=8):
                pending.append({
                    'id': session.id,
                    'name': session.name,
                    'operation': session.operation,
                    'state': session.state,
                    'lines': len(session.line_ids),
                    'discrepancies': len(session.line_ids.filtered('discrepancy')),
                })
        lows = []
        rules_configured = False
        if warehouse and 'stock.warehouse.orderpoint' in self.env:
            points = self.env['stock.warehouse.orderpoint'].search([
                ('warehouse_id', '=', warehouse.id),
                ('product_min_qty', '>', 0),
            ], limit=40)
            rules_configured = bool(points)
            for point in points:
                unit = point.uom_id if 'uom_id' in point._fields else point.product_uom
                if flexi_barcode_qty_compare(unit, point.qty_on_hand, point.product_min_qty) < 0:
                    lows.append({
                        'id': point.id,
                        'product': point.product_id.display_name,
                        'on_hand': point.qty_on_hand,
                        'minimum': point.product_min_qty,
                        'uom': (point.product_uom_name if 'product_uom_name' in point._fields else unit.name) or '',
                    })
                if len(lows) >= 5:
                    break
        events = []
        for event in self.search([('company_id', '=', company.id)], limit=6):
            events.append({
                'id': event.id,
                'barcode': event.barcode,
                'result': event.result,
                'product': event.product_id.display_name or '',
                'when': fields.Datetime.to_string(event.scanned_at),
            })
        product_domain = [
            ('company_id', 'in', (False, company.id)),
            '|', ('barcode', '!=', False), ('default_code', '!=', False),
        ]
        return {
            'warehouse': warehouse and {'id': warehouse.id, 'name': warehouse.display_name} or False,
            'warehouses': [{'id': item.id, 'name': item.display_name} for item in warehouses],
            'inventory': inventory,
            'labels': 'flexi.barcode.label.print' in self.env,
            'sales': 'sale.order' in self.env,
            'pos': 'pos.config' in self.env,
            'open_sessions': open_sessions,
            'review_sessions': review_sessions,
            'products': self.env['product.product'].search_count(product_domain),
            'pending': pending,
            'recent': events,
            'low_stock': lows,
            'reorder_rules': rules_configured,
        }
