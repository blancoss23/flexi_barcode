# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

from odoo import api, models

_SKIP_MODELS = frozenset({
    'res.company',
    'res.config.settings',
    'ir.config_parameter',
    'ir.cron',
    'ir.logging',
    'mail.message',
    'bus.bus',
})


class Base(models.AbstractModel):
    _inherit = 'base'

    def _flexi_barcode_should_lock(self):
        name = self._name or ''
        if name in _SKIP_MODELS:
            return False
        if self.env.context.get('flexi_barcode_skip_license_lock'):
            return False
        if self.env.context.get('install_mode') or self.env.context.get('module'):
            return False
        return name.startswith('flexi.barcode.')

    def _flexi_barcode_lock_companies(self):
        companies = self.env['res.company']
        if 'company_id' in self._fields:
            companies |= self.mapped('company_id')
        if not companies:
            companies = self.env.company
        return companies

    @api.model_create_multi
    def create(self, vals_list):
        if self._flexi_barcode_should_lock():
            company_ids = {
                vals.get('company_id') or self.env.company.id
                for vals in vals_list
            }
            for company in self.env['res.company'].browse(list(company_ids)):
                company.flexi_barcode_assert_subscription_active()
        return super().create(vals_list)

    def write(self, vals):
        if self._flexi_barcode_should_lock() and self:
            for company in self._flexi_barcode_lock_companies():
                if company:
                    company.flexi_barcode_assert_subscription_active()
        return super().write(vals)

    def unlink(self):
        if self._flexi_barcode_should_lock() and self:
            for company in self._flexi_barcode_lock_companies():
                if company:
                    company.flexi_barcode_assert_subscription_active()
        return super().unlink()
