# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

from odoo import models

# Credential and replay rows are not stock operations. The routes enforce the
# subscription before a scan or a catalog read. Exempting these models lets a
# locked company still obtain a token and call the status route.
_API_MODELS = frozenset({
    'flexi.barcode.api.token',
    'flexi.barcode.api.idempotency',
})


class Base(models.AbstractModel):
    _inherit = 'base'

    def _flexi_barcode_should_lock(self):
        if self._name in _API_MODELS:
            return False
        return super()._flexi_barcode_should_lock()
