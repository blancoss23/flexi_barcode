# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

import io

from odoo import api, models
from odoo.exceptions import UserError
from odoo.tools.pdf import PdfFileReader, PdfFileWriter

LABEL_REPORT = 'flexi_barcode_labels.label_document'


class IrActionsReport(models.Model):
    _inherit = 'ir.actions.report'

    def _render_qweb_pdf(self, report_ref, res_ids=None, data=None):
        report = self._get_report(report_ref)
        if report.report_name != LABEL_REPORT:
            return super()._render_qweb_pdf(report_ref, res_ids=res_ids, data=data)
        wizards = self.env['flexi.barcode.label.print'].browse(res_ids)
        if not wizards:
            raise UserError(self.env._('Select a label template and at least one product.'))
        blobs = [
            wizard.template_id.flexi_barcode_render_pdf(wizard.product_ids)
            for wizard in wizards
        ]
        return self._flexi_barcode_concat_pdfs(blobs), 'pdf'

    @api.model
    def _flexi_barcode_concat_pdfs(self, blobs):
        if len(blobs) == 1:
            return blobs[0]
        writer = PdfFileWriter()
        for blob in blobs:
            reader = PdfFileReader(io.BytesIO(blob))
            for page in reader.pages:
                writer.add_page(page)
        stream = io.BytesIO()
        writer.write(stream)
        return stream.getvalue()
