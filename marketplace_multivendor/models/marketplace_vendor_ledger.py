from odoo import _, api, fields, models
from odoo.exceptions import UserError


class MarketplaceVendorLedger(models.Model):
    """Append-only earnings ledger, in company currency.

    balance(vendor) = sum(amount): earnings are positive, reversals and paid
    payouts are negative. Managers may add manual adjustments.
    """

    _name = "marketplace.vendor.ledger"
    _description = "Marketplace Vendor Earnings Ledger"
    _order = "date desc, id desc"

    name = fields.Char(string="Description", required=True)
    date = fields.Date(required=True, default=fields.Date.context_today, index=True)
    vendor_id = fields.Many2one(
        "marketplace.vendor", required=True, ondelete="restrict", index=True
    )
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company, index=True
    )
    currency_id = fields.Many2one(related="company_id.currency_id")
    entry_type = fields.Selection(
        [
            ("earning", "Sale Earnings"),
            ("reversal", "Sale Reversal"),
            ("payout", "Payout"),
            ("adjustment", "Manual Adjustment"),
        ],
        required=True,
        default="adjustment",
    )
    amount = fields.Monetary(required=True)
    vendor_line_id = fields.Many2one(
        "marketplace.vendor.order.line", ondelete="set null", index=True
    )
    payout_id = fields.Many2one("marketplace.payout", ondelete="set null", index=True)

    @api.model_create_multi
    def create(self, vals_list):
        if not self.env.su:
            for vals in vals_list:
                if vals.get("entry_type", "adjustment") != "adjustment":
                    raise UserError(_("Only manual adjustments can be created by hand."))
        return super().create(vals_list)

    def write(self, vals):
        if not self.env.su:
            raise UserError(_("Ledger entries cannot be modified; add an adjustment instead."))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_never(self):
        if not self.env.su:
            raise UserError(_("Ledger entries cannot be deleted; add an adjustment instead."))
