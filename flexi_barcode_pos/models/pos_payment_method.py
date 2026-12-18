# Part of Flexi Barcode. See LICENSE file for full copyright and licensing details.

from odoo import _, models
from odoo.exceptions import UserError
from odoo.tools import float_compare


class PosPaymentMethod(models.Model):
    _inherit = 'pos.payment.method'

    def _create_bank_payment_line(self, session, amount, account=None, message=None, partner=None, foreign_currency=None, amount_currency=None):
        """Post the bank payment in its final direction and always return its receivable line.

        Odoo creates a refund as an inbound payment and then flips it. Without
        the Accounting app the outstanding account is recomputed empty, the
        move has no receivable line, and closing the session indexes that
        empty recordset.
        """
        self.ensure_one()
        outstanding_account = self.outstanding_account_id or self._flexi_barcode_outstanding_account()
        pm_account = self.receivable_account_id
        try:
            session_account = session._get_receivable_account()
        except TypeError:
            session_account = False
        session_account = session_account or session.company_id.account_default_pos_receivable_account_id
        destination_account = account or pm_account or session_account
        if not destination_account:
            raise UserError(_(
                'Payment method "%(method)s" needs a receivable account before the session can close.',
                method=self.display_name,
            ))
        rounding = session.currency_id.rounding
        is_refund = float_compare(amount, 0, precision_rounding=rounding) < 0
        session_ref = _(
            '%(payment_method)s POS session %(session)s',
            payment_method=self.name,
            session=session.name,
        )
        payment_vals = {
            'amount': abs(amount),
            'payment_type': 'outbound' if is_refund else 'inbound',
            'journal_id': self.journal_id.id,
            'destination_account_id': destination_account.id,
            'memo': message or session_ref,
            'pos_payment_method_id': self.id,
            'pos_session_id': session.id,
            'partner_id': partner.id if partner else None,
            'company_id': self.company_id.id,
        }
        if outstanding_account:
            payment_vals['force_outstanding_account_id'] = outstanding_account.id
        if foreign_currency and amount_currency:
            payment_vals.update({
                'currency_id': foreign_currency,
                'amount': abs(amount_currency),
            })
        account_payment = self.env['account.payment'].sudo().create(payment_vals)
        account_payment.action_post()
        lines = account_payment.move_id.line_ids.filtered(lambda line: line.account_id == destination_account)
        if is_refund:
            debit_lines = lines.filtered(lambda line: line.debit > 0)
            lines = debit_lines or lines
        if not lines:
            raise UserError(_(
                'Payment method "%(method)s" did not create a receivable line. Set its outstanding account, then close the session again.',
                method=self.display_name,
            ))
        return lines[:1]

    def _create_cash_payment_line(self, session, amount, account=None, message=None, partner=None, foreign_currency=None, amount_currency=None):
        try:
            session_account = session._get_receivable_account()
        except TypeError:
            session_account = False
        receivable = account or session_account or session.company_id.account_default_pos_receivable_account_id
        lines = super()._create_cash_payment_line(
            session, amount, receivable, message, partner, foreign_currency, amount_currency,
        )
        if lines:
            return lines[:1]
        raise UserError(_(
            'Cash journal "%(journal)s" did not create a receivable line. Set its default account and the point of sale receivable account.',
            journal=self.journal_id.display_name,
        ))

    def _flexi_barcode_outstanding_account(self):
        company = self.company_id or self.env.company
        chart = self.env['account.chart.template'].with_company(company)
        outstanding = chart.ref('account_journal_payment_debit_account_id', raise_if_not_found=False)
        return outstanding or company.transfer_account_id
