# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

from odoo import api, fields, models


class FlexiBarcodeLabelPrint(models.TransientModel):
    _name = 'flexi.barcode.label.print'
    _description = 'Print Barcode Labels'

    template_id = fields.Many2one(
        'flexi.barcode.label.template',
        required=True,
        default=lambda self: self._default_template_id(),
        domain="[('company_id', '=', company_id)]",
    )
    product_ids = fields.Many2many('product.product', string='Products', required=True)
    company_id = fields.Many2one(
        'res.company',
        required=True,
        default=lambda self: self.env.company,
    )
    zpl_preview = fields.Text(readonly=True)
    width_mm = fields.Float(related='template_id.width_mm', readonly=True)
    height_mm = fields.Float(related='template_id.height_mm', readonly=True)
    copies = fields.Integer(related='template_id.copies', readonly=True)
    show_price = fields.Boolean(related='template_id.show_price', readonly=True)

    @api.model
    def _default_template_id(self):
        return self.env['flexi.barcode.label.template'].search([
            ('company_id', '=', self.env.company.id),
        ], limit=1)

    def action_print_pdf(self):
        self.ensure_one()
        self.template_id.flexi_barcode_label_rows(self.product_ids)
        return self.env.ref('flexi_barcode_labels.action_report_label').report_action(self)

    def action_prepare_zpl(self):
        self.ensure_one()
        self.zpl_preview = self.template_id.flexi_barcode_render_zpl(self.product_ids)
        return {
            'type': 'ir.actions.act_window',
            'name': self.env._('Print Labels'),
            'res_model': self._name,
            'res_id': self.id,
            'view_mode': 'form',
            'target': 'new',
        }
