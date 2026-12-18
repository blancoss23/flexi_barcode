# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

from odoo import models

from .ir_actions_report import LABEL_REPORT


class ReportFlexiBarcodeLabel(models.AbstractModel):
    _name = 'report.%s' % LABEL_REPORT
    _description = 'Barcode Label QWeb Values'

    def _get_report_values(self, docids, data=None):
        wizards = self.env['flexi.barcode.label.print'].browse(docids)
        labels = []
        for wizard in wizards:
            labels.extend(wizard.template_id.flexi_barcode_label_rows(wizard.product_ids))
        return {
            'doc_ids': docids,
            'doc_model': 'flexi.barcode.label.print',
            'docs': wizards,
            'labels': labels,
        }
