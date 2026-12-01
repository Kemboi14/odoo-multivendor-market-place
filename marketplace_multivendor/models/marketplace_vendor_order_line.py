from odoo import _, api, fields, models
from odoo.tools import float_round


class MarketplaceVendorOrderLine(models.Model):
    """Snapshot of a confirmed sale order line belonging to a vendor.

    Amounts are frozen at confirmation time (commission rate included) so later
    changes to the vendor's commission or the product price never rewrite history.
    """

    _name = "marketplace.vendor.order.line"
    _description = "Marketplace Vendor Order Line"
    _order = "date_order desc, id desc"

    name = fields.Char(compute="_compute_name", store=True)
    vendor_id = fields.Many2one(
        "marketplace.vendor", required=True, ondelete="restrict", index=True, readonly=True
    )
    company_id = fields.Many2one("res.company", required=True, index=True, readonly=True)
    sale_line_id = fields.Many2one(
        "sale.order.line", string="Sale Order Line", ondelete="set null", index=True, readonly=True
    )
    order_id = fields.Many2one(
        "sale.order", string="Sale Order", ondelete="set null", index=True, readonly=True
    )
    order_name = fields.Char(string="Order Reference", readonly=True)
    date_order = fields.Datetime(string="Order Date", readonly=True)
    customer_name = fields.Char(readonly=True)
    delivery_city = fields.Char(readonly=True)
    product_id = fields.Many2one("product.product", readonly=True)
    description = fields.Text(readonly=True)
    product_uom_qty = fields.Float(
        string="Quantity", digits="Product Unit of Measure", readonly=True
    )
    price_unit = fields.Float(string="Unit Price", digits="Product Price", readonly=True)
    currency_id = fields.Many2one("res.currency", required=True, readonly=True)
    price_subtotal = fields.Monetary(string="Subtotal (excl. tax)", readonly=True)
    commission_rate = fields.Float(string="Commission (%)", digits=(5, 2), readonly=True)
    commission_amount = fields.Monetary(compute="_compute_amounts", store=True)
    vendor_amount = fields.Monetary(
        string="Vendor Earnings", compute="_compute_amounts", store=True
    )
    company_currency_id = fields.Many2one(
        related="company_id.currency_id", string="Company Currency"
    )
    company_price_subtotal = fields.Monetary(
        string="Subtotal (company currency)",
        currency_field="company_currency_id",
        compute="_compute_company_amounts",
        store=True,
    )
    company_commission_amount = fields.Monetary(
        string="Commission (company currency)",
        currency_field="company_currency_id",
        compute="_compute_company_amounts",
        store=True,
    )
    company_vendor_amount = fields.Monetary(
        string="Vendor Earnings (company currency)",
        currency_field="company_currency_id",
        compute="_compute_company_amounts",
        store=True,
    )
    state = fields.Selection(
        [("confirmed", "Confirmed"), ("cancelled", "Cancelled")],
        default="confirmed",
        required=True,
        readonly=True,
        index=True,
    )
    ledger_ids = fields.One2many("marketplace.vendor.ledger", "vendor_line_id", readonly=True)

    @api.depends("order_name", "product_id")
    def _compute_name(self):
        for line in self:
            line.name = "%s - %s" % (line.order_name or "", line.product_id.display_name or "")

    @staticmethod
    def _compute_commission(amount, rate, currency):
        """Commission rounded to the currency precision; the vendor gets the rest."""
        commission = (
            currency.round(amount * rate / 100.0)
            if currency
            else float_round(amount * rate / 100.0, precision_digits=2)
        )
        return commission, amount - commission

    @api.depends("price_subtotal", "commission_rate", "currency_id")
    def _compute_amounts(self):
        for line in self:
            line.commission_amount, line.vendor_amount = self._compute_commission(
                line.price_subtotal, line.commission_rate, line.currency_id
            )

    @api.depends(
        "price_subtotal", "commission_amount", "vendor_amount", "currency_id", "date_order"
    )
    def _compute_company_amounts(self):
        for line in self:
            company = line.company_id or self.env.company
            date = (line.date_order or fields.Datetime.now()).date()

            def convert(amount, line=line, company=company, date=date):
                if not line.currency_id or line.currency_id == company.currency_id:
                    return amount
                return line.currency_id._convert(amount, company.currency_id, company, date)

            line.company_price_subtotal = convert(line.price_subtotal)
            line.company_commission_amount = convert(line.commission_amount)
            # keep subtotal = commission + vendor amount after rounding
            line.company_vendor_amount = (
                line.company_price_subtotal - line.company_commission_amount
            )

    # ------------------------------------------------------------------
    # Ledger
    # ------------------------------------------------------------------
    def _create_earning_entries(self):
        Ledger = self.env["marketplace.vendor.ledger"].sudo()
        Ledger.create(
            [
                {
                    "vendor_id": line.vendor_id.id,
                    "company_id": line.company_id.id,
                    "date": (line.date_order or fields.Datetime.now()).date(),
                    "name": _("Earnings %s", line.name),
                    "entry_type": "earning",
                    "amount": line.company_vendor_amount,
                    "vendor_line_id": line.id,
                }
                for line in self
            ]
        )

    def _cancel(self):
        """Cancel vendor lines and reverse their earnings in the ledger."""
        lines = self.filtered(lambda line: line.state == "confirmed")
        if not lines:
            return
        lines.sudo().write({"state": "cancelled"})
        Ledger = self.env["marketplace.vendor.ledger"].sudo()
        Ledger.create(
            [
                {
                    "vendor_id": line.vendor_id.id,
                    "company_id": line.company_id.id,
                    "date": fields.Date.context_today(line),
                    "name": _("Reversal %s", line.name),
                    "entry_type": "reversal",
                    "amount": -sum(line.sudo().ledger_ids.mapped("amount")),
                    "vendor_line_id": line.id,
                }
                for line in lines
            ]
        )
