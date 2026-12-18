# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

from odoo import api, models


class FlexiBarcodeDevice(models.Model):
    _inherit = 'flexi.barcode.device'

    def _flexi_barcode_license_guard_enabled(self):
        return not (
            self.env.context.get('flexi_barcode_skip_license_lock')
            or self.env.context.get('install_mode')
            or self.env.context.get('module')
        )

    @api.model_create_multi
    def create(self, vals_list):
        if self._flexi_barcode_license_guard_enabled():
            pending = {}
            for vals in vals_list:
                if vals.get('active', True) is False:
                    continue
                company_id = vals.get('company_id') or self.env.company.id
                pending[company_id] = pending.get(company_id, 0) + 1
            companies = self.env['res.company'].browse(list(pending))
            for company in companies:
                company.flexi_barcode_assert_device_limit(extra=pending[company.id])
        return super().create(vals_list)

    def write(self, vals):
        if self._flexi_barcode_license_guard_enabled() and vals.get('active') is True:
            for company in self.mapped('company_id'):
                inactive = self.filtered(lambda device: device.company_id == company and not device.active)
                if inactive:
                    company.flexi_barcode_assert_device_limit(extra=len(inactive))
        return super().write(vals)
