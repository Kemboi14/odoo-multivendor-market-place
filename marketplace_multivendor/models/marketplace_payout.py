from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import float_compare, float_is_zero

from .marketplace_vendor import PAYOUT_METHODS, is_marketplace_manager

# Fields a vendor may set on their own draft payout requests.
VENDOR_PAYOUT_FIELDS = {"vendor_id", "amount", "payout_method", "note"}


class MarketplacePayout(models.Model):
    _name = "marketplace.payout"
    _description = "Marketplace Vendor Payout"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "id desc"

    name = fields.Char(string="Reference", required=True, default="/", copy=False, readonly=True)
    vendor_id = fields.Many2one(
        "marketplace.vendor",
        required=True,
        ondelete="restrict",
        index=True,
        tracking=True,
        default=lambda self: self.env["marketplace.vendor"]._get_current_vendor(),
    )
    company_id = fields.Many2one(
        related="vendor_id.company_id", store=True, index=True, readonly=True
    )
    currency_id = fields.Many2one(related="company_id.currency_id")
    amount = fields.Monetary(required=True, tracking=True)
    state = fields.Selection(
        [
            ("draft", "Draft"),
            ("requested", "Requested"),
            ("approved", "Approved"),
            ("paid", "Paid"),
            ("rejected", "Rejected"),
            ("cancelled", "Cancelled"),
        ],
        default="draft",
        required=True,
        tracking=True,
        copy=False,
        index=True,
    )
    payout_method = fields.Selection(
        PAYOUT_METHODS,
        compute="_compute_payout_method",
        store=True,
        readonly=False,
        tracking=True,
    )
    payout_destination = fields.Char(
        compute="_compute_payout_destination",
        help="M-Pesa number or bank account the payout is sent to "
        "(frozen when the payout is approved).",
    )
    payout_destination_snapshot = fields.Char(readonly=True, copy=False)
    note = fields.Text()
    request_date = fields.Datetime(readonly=True, copy=False)
    approved_date = fields.Datetime(readonly=True, copy=False)
    approved_by_id = fields.Many2one("res.users", readonly=True, copy=False)
    paid_date = fields.Date(readonly=True, copy=False)
    payment_reference = fields.Char(
        copy=False,
        tracking=True,
        help="e.g. the M-Pesa transaction code or bank transfer reference.",
    )
    rejection_reason = fields.Text(copy=False, tracking=True)
    ledger_id = fields.Many2one("marketplace.vendor.ledger", readonly=True, copy=False)

    _sql_constraints = [
        ("amount_positive", "CHECK(amount > 0)", "The payout amount must be positive."),
    ]

    @api.depends("vendor_id")
    def _compute_payout_method(self):
        for payout in self:
            payout.payout_method = payout.vendor_id.payout_method or "mpesa"

    @api.depends("payout_method", "vendor_id", "payout_destination_snapshot")
    def _compute_payout_destination(self):
        for payout in self:
            if payout.payout_destination_snapshot:
                payout.payout_destination = payout.payout_destination_snapshot
            else:
                payout.payout_destination = payout._get_destination()

    def _get_destination(self):
        self.ensure_one()
        vendor = self.vendor_id
        if self.payout_method == "mpesa":
            return vendor.mpesa_phone or ""
        if self.payout_method == "bank":
            parts = [vendor.bank_name, vendor.bank_branch, vendor.bank_account_number]
            return " / ".join(p for p in parts if p)
        return vendor.payout_notes or ""

    # ------------------------------------------------------------------
    # ORM
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        manager = is_marketplace_manager(self.env)
        for vals in vals_list:
            if not manager:
                forbidden = set(vals) - VENDOR_PAYOUT_FIELDS
                if forbidden:
                    raise AccessError(
                        _("You cannot set these payout fields: %s", ", ".join(sorted(forbidden)))
                    )
            if vals.get("name", "/") == "/":
                vals["name"] = (
                    self.env["ir.sequence"].sudo().next_by_code("marketplace.payout") or "/"
                )
        # the record rule on create ensures vendors only create payouts for themselves
        return super(MarketplacePayout, self.with_context(mail_create_nosubscribe=True)).create(
            vals_list
        )

    def write(self, vals):
        if not is_marketplace_manager(self.env):
            forbidden = set(vals) - (VENDOR_PAYOUT_FIELDS - {"vendor_id"})
            if forbidden:
                raise AccessError(
                    _("You cannot modify these payout fields: %s", ", ".join(sorted(forbidden)))
                )
            if any(p.state != "draft" for p in self):
                raise UserError(_("Only draft payout requests can be modified."))
        return super().write(vals)

    @api.ondelete(at_uninstall=False)
    def _unlink_only_draft(self):
        if any(p.state not in ("draft", "cancelled") for p in self):
            raise UserError(_("Only draft or cancelled payouts can be deleted."))

    # ------------------------------------------------------------------
    # Checks
    # ------------------------------------------------------------------
    def _check_manager(self):
        if not is_marketplace_manager(self.env):
            raise AccessError(_("Only marketplace managers can perform this action."))

    def _check_owner_or_manager(self):
        self.check_access_rights("write")
        self.check_access_rule("write")

    def _check_amount_available(self):
        for payout in self:
            vendor = payout.vendor_id.sudo()  # this vendor only; access already checked
            rounding = payout.currency_id.rounding
            if float_is_zero(payout.amount, precision_rounding=rounding) or payout.amount < 0:
                raise ValidationError(_("The payout amount must be positive."))
            other_pending = sum(
                vendor.payout_ids.filtered(
                    lambda p, payout=payout: p.state in ("requested", "approved") and p != payout
                ).mapped("amount")
            )
            available = vendor.balance - other_pending
            if float_compare(payout.amount, available, precision_rounding=rounding) > 0:
                raise ValidationError(
                    _(
                        "Payout %(name)s of %(amount).2f exceeds the available balance "
                        "of %(available).2f.",
                        name=payout.name,
                        amount=payout.amount,
                        available=available,
                    )
                )
            minimum = payout.company_id.marketplace_min_payout_amount
            if minimum and float_compare(payout.amount, minimum, precision_rounding=rounding) < 0:
                raise ValidationError(
                    _("The minimum payout amount is %(minimum).2f.", minimum=minimum)
                )

    # ------------------------------------------------------------------
    # Workflow
    # ------------------------------------------------------------------
    def action_request(self):
        self._check_owner_or_manager()
        if any(p.state != "draft" for p in self):
            raise UserError(_("Only draft payouts can be requested."))
        if any(p.vendor_id.state != "approved" for p in self):
            raise UserError(_("Only approved vendors can request payouts."))
        self._check_amount_available()
        # state is protected in write(); transition validated above
        self.sudo().write({"state": "requested", "request_date": fields.Datetime.now()})
        return True

    def action_cancel(self):
        self._check_owner_or_manager()
        if any(p.state not in ("draft", "requested") for p in self):
            raise UserError(_("Only draft or requested payouts can be cancelled."))
        self.sudo().write({"state": "cancelled"})
        return True

    def action_approve(self):
        self._check_manager()
        if any(p.state != "requested" for p in self):
            raise UserError(_("Only requested payouts can be approved."))
        self._check_amount_available()
        for payout in self:
            payout.write(
                {
                    "state": "approved",
                    "approved_date": fields.Datetime.now(),
                    "approved_by_id": self.env.uid,
                    "payout_destination_snapshot": payout._get_destination(),
                }
            )
        return True

    def action_reject(self):
        self._check_manager()
        if any(p.state not in ("requested", "approved") for p in self):
            raise UserError(_("Only requested or approved payouts can be rejected."))
        self.write({"state": "rejected"})
        return True

    def action_mark_paid(self):
        self._check_manager()
        if any(p.state != "approved" for p in self):
            raise UserError(_("Only approved payouts can be marked as paid."))
        Ledger = self.env["marketplace.vendor.ledger"].sudo()
        today = fields.Date.context_today(self)
        for payout in self:
            entry = Ledger.create(
                {
                    "vendor_id": payout.vendor_id.id,
                    "company_id": payout.company_id.id,
                    "date": today,
                    "name": _("Payout %s", payout.name),
                    "entry_type": "payout",
                    "amount": -payout.amount,
                    "payout_id": payout.id,
                }
            )
            payout.write({"state": "paid", "paid_date": today, "ledger_id": entry.id})
        return True

    def action_reset_to_draft(self):
        self._check_manager()
        if any(p.state not in ("rejected", "cancelled") for p in self):
            raise UserError(_("Only rejected or cancelled payouts can be reset to draft."))
        self.write({"state": "draft"})
        return True
