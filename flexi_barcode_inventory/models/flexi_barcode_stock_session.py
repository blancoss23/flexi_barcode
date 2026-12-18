# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

from odoo import Command, api, fields, models
from odoo.exceptions import AccessError, UserError

from odoo.addons.flexi_barcode_core.models.flexi_barcode_compat import (
    flexi_barcode_move_name_values,
    flexi_barcode_package_model,
    flexi_barcode_qty_compare,
    flexi_barcode_tracking,
    flexi_barcode_uom_field,
)


class FlexiBarcodeStockSession(models.Model):
    _name = 'flexi.barcode.stock.session'
    _description = 'Barcode Inventory Session'
    _order = 'id desc'

    name = fields.Char(
        required=True,
        copy=False,
        default=lambda self: self.env['ir.sequence'].next_by_code('flexi.barcode.stock.session') or 'FBS',
    )
    operation = fields.Selection(
        selection=[
            ('receipt', 'Receipt'),
            ('internal', 'Internal Transfer'),
            ('delivery', 'Delivery'),
            ('count', 'Physical Count'),
        ],
        required=True,
        index=True,
    )
    state = fields.Selection(
        selection=[
            ('counting', 'Counting'),
            ('review', 'Discrepancy Review'),
            ('done', 'Done'),
            ('cancelled', 'Cancelled'),
        ],
        default='counting',
        required=True,
        index=True,
    )
    company_id = fields.Many2one(
        'res.company',
        required=True,
        default=lambda self: self.env.company,
        index=True,
    )
    warehouse_id = fields.Many2one('stock.warehouse', required=True)
    location_id = fields.Many2one('stock.location')
    location_dest_id = fields.Many2one('stock.location')
    picking_id = fields.Many2one('stock.picking', readonly=True, copy=False)
    user_id = fields.Many2one(
        'res.users',
        string='Operator',
        default=lambda self: self.env.user,
        required=True,
        readonly=True,
    )
    approved_by_id = fields.Many2one('res.users', readonly=True, copy=False)
    approved_at = fields.Datetime(readonly=True, copy=False)
    line_ids = fields.One2many('flexi.barcode.stock.line', 'session_id')
    move_ids = fields.Many2many('stock.move', string='Resulting Moves', readonly=True, copy=False)
    note = fields.Char()
    scan_code = fields.Char(string='Barcode')
    scan_qty = fields.Float(string='Scan Quantity', default=1.0)
    scan_lot = fields.Char(string='Lot or Serial')
    scan_feedback = fields.Char(readonly=True)
    line_count = fields.Integer(compute='_compute_line_progress')
    discrepancy_count = fields.Integer(compute='_compute_line_progress')

    @api.depends('line_ids.discrepancy')
    def _compute_line_progress(self):
        for session in self:
            session.line_count = len(session.line_ids)
            session.discrepancy_count = len(session.line_ids.filtered('discrepancy'))

    @api.model
    def start_transfer(self, operation, warehouse, lines, location=None, location_dest=None):
        """Open a receipt, internal transfer, or delivery backed by a stock picking."""
        if operation not in ('receipt', 'internal', 'delivery'):
            raise UserError(self.env._('This operation is not a transfer.'))
        self._flexi_barcode_check_operator()
        warehouse = warehouse if warehouse._name == 'stock.warehouse' else self.env['stock.warehouse'].browse(warehouse)
        self._flexi_barcode_check_warehouse(warehouse)
        src, dest, picking_type = self._flexi_barcode_transfer_locations(
            operation, warehouse, location, location_dest,
        )
        session = self.create({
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
        for item in lines:
            product = self.env['product.product'].browse(item['product_id'])
            uom = self.env['uom.uom'].browse(item.get('uom_id')) or product.uom_id
            expected = uom._compute_quantity(item.get('expected_qty') or 0.0, product.uom_id)
            move_vals = {
                'picking_id': picking.id,
                'product_id': product.id,
                'product_uom_qty': expected,
                'location_id': src.id,
                'location_dest_id': dest.id,
                'company_id': warehouse.company_id.id,
                **flexi_barcode_move_name_values(self.env, product),
            }
            move_vals[flexi_barcode_uom_field(self.env, 'stock.move')] = product.uom_id.id
            self.env['stock.move'].create(move_vals)
            session.line_ids.create({
                'session_id': session.id,
                'product_id': product.id,
                'uom_id': uom.id,
                'expected_qty': item.get('expected_qty') or 0.0,
                'location_id': src.id if operation != 'receipt' else dest.id,
            })
        picking.action_confirm()
        picking.action_assign()
        session.picking_id = picking.id
        return session

    @api.model
    def start_count(self, warehouse, location):
        """Open a physical count. Counted quantities are applied with inventory moves."""
        self._flexi_barcode_check_operator()
        warehouse = warehouse if warehouse._name == 'stock.warehouse' else self.env['stock.warehouse'].browse(warehouse)
        location = location if location._name == 'stock.location' else self.env['stock.location'].browse(location)
        self._flexi_barcode_check_warehouse(warehouse)
        if not self._flexi_barcode_location_in_warehouse(location, warehouse):
            raise UserError(self.env._('The counted location is not in this warehouse.'))
        if location.usage not in ('internal', 'transit'):
            raise UserError(self.env._('Physical counts apply to internal locations.'))
        return self.create({
            'operation': 'count',
            'warehouse_id': warehouse.id,
            'company_id': warehouse.company_id.id,
            'location_id': location.id,
        })

    def scan(self, code, quantity=1.0, lot_name=None, package_name=None, uom_id=None, expiration_date=None):
        """Add a scan to the open session and mirror it onto the picking when there is one."""
        self.ensure_one()
        self._flexi_barcode_check_open()
        self._flexi_barcode_check_operator()
        event = self.env['flexi.barcode.scan.event'].register_scan(code)
        if event.result == 'unknown':
            raise UserError(self.env._('No product matches this barcode.'))
        if event.result == 'ambiguous':
            raise UserError(self.env._('This barcode matches more than one product.'))
        if event.result == 'duplicate_scan':
            return self.line_ids.filtered(lambda line: line.product_id == event.product_id)[:1]
        product = event.product_id
        if not product.is_storable:
            raise UserError(self.env._('This product is not tracked in stock.'))
        uom = self.env['uom.uom'].browse(uom_id) if uom_id else product.uom_id
        lot_name = (lot_name or '').strip()
        self._flexi_barcode_check_tracking(product, lot_name, quantity)
        package = self._flexi_barcode_package(package_name)
        line = self._flexi_barcode_scan_line(product, uom, lot_name, package, expiration_date)
        behavior = self.company_id.flexi_barcode_scan_behavior or 'increment'
        if behavior == 'replace':
            line.counted_qty = quantity
        elif behavior == 'increment':
            line.counted_qty += quantity
        return line

    def action_scan_barcode(self):
        """Record the barcode typed or wedged into the session form."""
        self.ensure_one()
        code = (self.scan_code or '').strip()
        if not code:
            raise UserError(self.env._('Scan or type a barcode first.'))
        quantity = self.scan_qty or 1.0
        self.scan(code, quantity=quantity, lot_name=self.scan_lot)
        event = self.env['flexi.barcode.scan.event'].search([
            ('barcode', '=', code[:128]),
            ('company_id', '=', self.company_id.id),
            ('user_id', '=', self.env.user.id),
        ], limit=1)
        product = event.product_id.display_name if event.product_id else code
        if event.result == 'duplicate_scan':
            feedback = self.env._('Duplicate scan. %(product)s was not counted again.', product=product)
        else:
            feedback = self.env._('Recorded %(product)s.', product=product)
        self.write({'scan_code': False, 'scan_feedback': feedback})
        return True

    @api.model
    def action_open_floor(self, operation, warehouse_id):
        """Open the counting session, or an existing open transfer. Do not create an empty picking."""
        self._flexi_barcode_check_operator()
        if operation not in ('receipt', 'internal', 'delivery', 'count'):
            raise UserError(self.env._('This operation is not available.'))
        warehouse = self.env['stock.warehouse'].browse(int(warehouse_id or 0)).exists()
        self._flexi_barcode_check_warehouse(warehouse)
        if operation == 'count':
            session = self.search([
                ('operation', '=', 'count'),
                ('warehouse_id', '=', warehouse.id),
                ('state', '=', 'counting'),
                ('user_id', '=', self.env.user.id),
            ], limit=1)
            if not session:
                session = self.start_count(warehouse, warehouse.lot_stock_id)
        else:
            session = self.search([
                ('operation', '=', operation),
                ('warehouse_id', '=', warehouse.id),
                ('state', 'in', ('counting', 'review')),
            ], limit=1)
            if not session:
                titles = {
                    'receipt': 'Receipts',
                    'internal': 'Internal Transfers',
                    'delivery': 'Deliveries',
                }
                return {
                    'type': 'ir.actions.act_window',
                    'name': self.env._(titles[operation]),
                    'res_model': self._name,
                    'view_mode': 'list,form',
                    'views': [(False, 'list'), (False, 'form')],
                    'domain': [('operation', '=', operation), ('warehouse_id', '=', warehouse.id)],
                    'context': {'default_operation': operation, 'default_warehouse_id': warehouse.id},
                    'target': 'current',
                }
        return {
            'type': 'ir.actions.act_window',
            'name': session.display_name,
            'res_model': self._name,
            'res_id': session.id,
            'view_mode': 'form',
            'views': [(False, 'form')],
            'target': 'current',
        }

    def action_approve(self):
        self._flexi_barcode_check_open()
        if not self._flexi_barcode_is_manager():
            raise AccessError(self.env._('Only a barcode manager can approve a discrepancy.'))
        for session in self:
            if not session._flexi_barcode_has_discrepancy():
                raise UserError(self.env._('There is no discrepancy to approve.'))
            session.with_context(flexi_barcode_allow_approval=True).write({
                'approved_by_id': self.env.user.id,
                'approved_at': fields.Datetime.now(),
            })
        return True

    def action_validate(self):
        for session in self:
            session._flexi_barcode_check_open()
            session._flexi_barcode_check_operator()
            if session._flexi_barcode_has_discrepancy() and not session.approved_by_id:
                # Stay in the same transaction. Raising here would roll the
                # state change back, including in the web client.
                session.write({'state': 'review'})
                continue
            if session.operation == 'count':
                session._flexi_barcode_apply_count()
            else:
                session._flexi_barcode_apply_transfer()
            session.state = 'done'
        return True

    def action_cancel(self):
        for session in self:
            if session.state == 'done':
                raise UserError(self.env._('A validated session cannot be cancelled.'))
            if session.picking_id and session.picking_id.state not in ('done', 'cancel'):
                session.picking_id.action_cancel()
            session.state = 'cancelled'
        return True

    def write(self, vals):
        if 'approved_by_id' in vals and not self.env.context.get('flexi_barcode_allow_approval'):
            if not self._flexi_barcode_is_manager():
                raise AccessError(self.env._('Only a barcode manager can approve a discrepancy.'))
        return super().write(vals)

    def _flexi_barcode_apply_transfer(self):
        self.ensure_one()
        picking = self.picking_id
        if not picking:
            raise UserError(self.env._('This session has no transfer.'))
        self._flexi_barcode_push_move_lines()
        result = picking.with_context(skip_backorder=True).button_validate()
        if isinstance(result, dict) and picking.state != 'done':
            raise UserError(self.env._(
                'Odoo did not validate the transfer. Complete the standard confirmation and try again.',
            ))
        if picking.state != 'done':
            raise UserError(self.env._('The transfer is %(state)s and was not validated.', state=picking.state))
        self.move_ids = [Command.set(picking.move_ids.ids)]
        picking.message_post(
            body=self.env._(
                'Validated from Flexi Barcode session %(session)s by %(user)s.',
                session=self.name,
                user=self.env.user.display_name,
            ),
            subtype_xmlid='mail.mt_note',
            author_id=self.env.user.partner_id.id,
            email_from=self.env.user.partner_id.email_formatted or self.env.company.email or 'flexi-barcode@localhost',
        )

    def _flexi_barcode_push_move_lines(self):
        self.ensure_one()
        picking = self.picking_id
        for move in picking.move_ids:
            lines = self.line_ids.filtered(lambda line: line.product_id == move.product_id and line.counted_qty)
            detailed = any(line.lot_name or line.lot_id or line.package_id or line.result_package_id for line in lines)
            if not detailed and len(lines) <= 1:
                qty = lines._product_qty() if lines else 0.0
                if move.move_line_ids:
                    move.move_line_ids.write({'quantity': qty, 'picked': True})
                else:
                    move.quantity = qty
                move.picked = True
                if lines:
                    lines.move_id = move.id
                continue
            move.move_line_ids.unlink()
            commands = []
            for line in lines:
                vals = {
                    'product_id': line.product_id.id,
                    'location_id': picking.location_id.id,
                    'location_dest_id': picking.location_dest_id.id,
                    'quantity': line._product_qty(),
                    'picked': True,
                    'company_id': picking.company_id.id,
                }
                vals[flexi_barcode_uom_field(self.env, 'stock.move.line')] = line.product_id.uom_id.id
                if line.lot_id:
                    vals['lot_id'] = line.lot_id.id
                elif line.lot_name:
                    vals['lot_name'] = line.lot_name
                if line.package_id:
                    vals['package_id'] = line.package_id.id
                if line.result_package_id:
                    vals['result_package_id'] = line.result_package_id.id
                if line.expiration_date and 'expiration_date' in self.env['stock.move.line']._fields:
                    vals['expiration_date'] = line.expiration_date
                commands.append(Command.create(vals))
            move.write({'move_line_ids': commands, 'picked': True})
            lines.move_id = move.id

    def _flexi_barcode_apply_count(self):
        self.ensure_one()
        if not self.line_ids:
            raise UserError(self.env._('Scan at least one product before validating the count.'))
        Quant = self.env['stock.quant'].with_context(inventory_mode=True, inventory_name=self.name)
        for line in self.line_ids:
            product = line.product_id
            location = line.location_id or self.location_id
            lot = line.lot_id
            if line.lot_name and not lot:
                lot = self._flexi_barcode_ensure_lot(product, line.lot_name, line.expiration_date)
                line.lot_id = lot.id
            package = line.package_id
            domain = [
                ('product_id', '=', product.id),
                ('location_id', '=', location.id),
                ('lot_id', '=', lot.id or False),
                ('package_id', '=', package.id or False),
            ]
            quant = self.env['stock.quant'].search(domain, limit=1)
            counted = line._product_qty()
            on_hand = sum(self.env['stock.quant'].search([
                ('product_id', '=', product.id),
                ('location_id', '=', location.id),
                ('lot_id', '=', lot.id or False),
                ('package_id', '=', package.id or False),
            ]).mapped('quantity'))
            if flexi_barcode_qty_compare(product.uom_id, on_hand, counted) == 0:
                continue
            if quant:
                quant.with_context(inventory_mode=True, inventory_name=self.name).inventory_quantity = counted
                quant.user_id = self.env.user.id
            else:
                quant = Quant.create({
                    'product_id': product.id,
                    'location_id': location.id,
                    'lot_id': lot.id or False,
                    'package_id': package.id or False,
                    'inventory_quantity': counted,
                    'user_id': self.env.user.id,
                })
            result = quant.with_context(inventory_mode=True, inventory_name=self.name).action_apply_inventory()
            if isinstance(result, dict):
                raise UserError(self.env._(
                    'The inventory adjustment conflicts with a newer count. Review it in Inventory before applying.',
                ))
            Move = self.env['stock.move']
            domain = [
                ('is_inventory', '=', True),
                ('product_id', '=', product.id),
            ]
            if 'inventory_name' in Move._fields:
                domain.append(('inventory_name', '=', self.name))
            else:
                domain.append(('name', 'in', [
                    self.name,
                    '%s (%s)' % (self.name, self.env.user.display_name),
                ]))
            moves = Move.search(domain)
            self.move_ids = [Command.link(move.id) for move in moves]
            line.move_id = moves[:1].id

    def _flexi_barcode_scan_line(self, product, uom, lot_name, package, expiration_date):
        self.ensure_one()
        domain = [
            ('session_id', '=', self.id),
            ('product_id', '=', product.id),
            ('lot_name', '=', lot_name or False),
        ]
        line = self.line_ids.filtered_domain(domain)[:1]
        package_vals = {}
        if package and self.operation == 'receipt':
            package_vals['result_package_id'] = package.id
        elif package:
            package_vals['package_id'] = package.id
        if line:
            line.write(package_vals)
            if expiration_date:
                line.expiration_date = expiration_date
            return line
        expected = 0.0
        if self.operation == 'count':
            expected = self._flexi_barcode_on_hand(product, lot_name, package)
        elif self.operation != 'count':
            planned = self.line_ids.filtered(lambda item: item.product_id == product and not item.lot_name)
            if planned and not lot_name:
                planned = planned[:1]
                planned.write(package_vals)
                return planned
        lot = self.env['stock.lot']
        if lot_name and flexi_barcode_tracking(product) in ('lot', 'serial'):
            lot = self._flexi_barcode_ensure_lot(product, lot_name, expiration_date)
        return self.env['flexi.barcode.stock.line'].create({
            'session_id': self.id,
            'product_id': product.id,
            'uom_id': uom.id,
            'expected_qty': expected,
            'lot_name': lot_name or False,
            'lot_id': lot.id,
            'expiration_date': expiration_date or False,
            'location_id': self.location_id.id if self.operation == 'count' else self.location_dest_id.id,
            **package_vals,
        })

    def _flexi_barcode_on_hand(self, product, lot_name, package):
        lot = self.env['stock.lot']
        if lot_name:
            lot = self.env['stock.lot'].search([
                ('name', '=', lot_name),
                ('product_id', '=', product.id),
                ('company_id', 'in', (False, self.company_id.id)),
            ], limit=1)
        domain = [
            ('product_id', '=', product.id),
            ('location_id', '=', self.location_id.id),
            ('lot_id', '=', lot.id or False),
            ('package_id', '=', package.id if package else False),
        ]
        quants = self.env['stock.quant'].search(domain)
        return sum(quants.mapped('quantity'))

    def _flexi_barcode_ensure_lot(self, product, lot_name, expiration_date):
        lot = self.env['stock.lot'].search([
            ('name', '=', lot_name),
            ('product_id', '=', product.id),
            ('company_id', 'in', (False, self.company_id.id)),
        ], limit=1)
        if lot:
            if expiration_date and self._flexi_barcode_lot_expires(product):
                lot.expiration_date = expiration_date
            return lot
        vals = {
            'name': lot_name,
            'product_id': product.id,
            'company_id': self.company_id.id,
        }
        if expiration_date and self._flexi_barcode_lot_expires(product):
            vals['expiration_date'] = expiration_date
        return self.env['stock.lot'].create(vals)

    def _flexi_barcode_lot_expires(self, product):
        return (
            'expiration_date' in self.env['stock.lot']._fields
            and 'use_expiration_date' in product._fields
            and product.use_expiration_date
        )

    def _flexi_barcode_package(self, package_name):
        package_name = (package_name or '').strip()
        packages = flexi_barcode_package_model(self.env)
        if not package_name:
            return packages.browse()
        package = packages.search([('name', '=', package_name)], limit=1)
        if package:
            return package
        return packages.create({'name': package_name})

    def _flexi_barcode_check_tracking(self, product, lot_name, quantity):
        if flexi_barcode_tracking(product) == 'serial':
            if abs(quantity - 1.0) > 1e-6:
                raise UserError(self.env._('A serial number is one unit.'))
            if not lot_name:
                raise UserError(self.env._('Scan the serial number for %(product)s.', product=product.display_name))
            existing = self.line_ids.filtered(lambda line: line.product_id == product and line.lot_name == lot_name and line.counted_qty)
            if existing:
                raise UserError(self.env._('Serial number %(serial)s is already in this session.', serial=lot_name))
        elif flexi_barcode_tracking(product) == 'lot' and not lot_name:
            raise UserError(self.env._('Scan the lot for %(product)s.', product=product.display_name))

    def _flexi_barcode_has_discrepancy(self):
        """Compare totals per product so lot and serial splits do not look like a shortage."""
        self.ensure_one()
        for product in self.line_ids.product_id:
            lines = self.line_ids.filtered(lambda line: line.product_id == product)
            expected = sum(
                line.uom_id._compute_quantity(line.expected_qty, product.uom_id) for line in lines
            )
            counted = sum(
                line.uom_id._compute_quantity(line.counted_qty, product.uom_id) for line in lines
            )
            if flexi_barcode_qty_compare(product.uom_id, expected, counted) != 0:
                return True
        return False

    def _flexi_barcode_check_open(self):
        self.ensure_one()
        if self.state not in ('counting', 'review'):
            raise UserError(self.env._('This session is already %(state)s.', state=self.state))

    @api.model
    def _flexi_barcode_check_operator(self):
        user = self.env.user
        if user._is_superuser() or user.has_group('flexi_barcode_core.group_barcode_user'):
            return
        raise AccessError(self.env._('You are not allowed to run barcode inventory operations.'))

    @api.model
    def _flexi_barcode_is_manager(self):
        user = self.env.user
        return user._is_superuser() or user.has_group('flexi_barcode_core.group_barcode_manager')

    @api.model
    def _flexi_barcode_check_warehouse(self, warehouse):
        if not warehouse or warehouse.company_id != self.env.company:
            raise UserError(self.env._('The warehouse is not available in the current company.'))

    @api.model
    def _flexi_barcode_transfer_locations(self, operation, warehouse, location, location_dest):
        # Odoo 17 leaves the vendor side of receipts and the customer side of
        # deliveries empty on the operation type; Odoo uses the partner
        # locations there, so the same fallback is used here.
        suppliers = self.env.ref('stock.stock_location_suppliers', raise_if_not_found=False)
        customers = self.env.ref('stock.stock_location_customers', raise_if_not_found=False)
        if operation == 'receipt':
            picking_type = warehouse.in_type_id
            src = location or picking_type.default_location_src_id or suppliers
            dest = location_dest or picking_type.default_location_dest_id
        elif operation == 'delivery':
            picking_type = warehouse.out_type_id
            src = location or picking_type.default_location_src_id
            dest = location_dest or picking_type.default_location_dest_id or customers
        else:
            picking_type = warehouse.int_type_id
            src = location
            dest = location_dest
            if not src or not dest:
                raise UserError(self.env._('An internal transfer needs a source and a destination location.'))
        if not src or not dest or not picking_type:
            raise UserError(self.env._('The warehouse is missing a location for this operation.'))
        for loc in (src, dest):
            if loc.company_id and loc.company_id != warehouse.company_id:
                raise UserError(self.env._('A location belongs to another company.'))
        return src, dest, picking_type

    @api.model
    def _flexi_barcode_location_in_warehouse(self, location, warehouse):
        current = location
        while current:
            if current in (warehouse.view_location_id, warehouse.lot_stock_id):
                return True
            current = current.location_id
        return False
