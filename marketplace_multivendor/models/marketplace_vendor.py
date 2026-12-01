from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tools import email_normalize

from odoo.addons.http_routing.models.ir_http import slug

VENDOR_GROUP = "marketplace_multivendor.group_marketplace_vendor"
MANAGER_GROUP = "marketplace_multivendor.group_marketplace_manager"

PAYOUT_METHODS = [
    ("mpesa", "M-Pesa"),
    ("bank", "Bank Transfer"),
    ("other", "Other"),
]

# Fields a vendor may change on their own profile. Everything else
# (state, commission, linked user/partner, company...) is manager-only.
VENDOR_EDITABLE_FIELDS = {
    "description",
    "image_1920",
    "payout_method",
    "mpesa_phone",
    "mpesa_account_name",
    "bank_name",
    "bank_branch",
    "bank_account_name",
    "bank_account_number",
    "bank_swift_code",
    "payout_notes",
    # mail.thread bookkeeping
    "message_main_attachment_id",
}


# Private vendor fields. Vendors are website-published records, and Odoo serves
# fields of published records through /web/content; restricting the fields to
# marketplace groups keeps payout/contact details out of reach of the public.
PRIVATE_GROUPS = f"{VENDOR_GROUP},{MANAGER_GROUP}"


def is_marketplace_manager(env):
    return env.su or env.user.has_group(MANAGER_GROUP)


class MarketplaceVendor(models.Model):
    _name = "marketplace.vendor"
    _description = "Marketplace Vendor"
    _inherit = [
        "mail.thread",
        "mail.activity.mixin",
        "image.mixin",
        "website.published.mixin",
    ]
    _order = "name, id"

    name = fields.Char(string="Shop Name", required=True, tracking=True)
    partner_id = fields.Many2one(
        "res.partner",
        string="Contact",
        required=True,
        ondelete="restrict",
        tracking=True,
        index=True,
    )
    user_id = fields.Many2one(
        "res.users",
        string="Vendor User",
        ondelete="set null",
        tracking=True,
        index=True,
        copy=False,
        help="Portal (or internal) user allowed to manage this vendor's products, "
        "orders and payouts.",
    )
    email = fields.Char(related="partner_id.email", groups=PRIVATE_GROUPS)
    phone = fields.Char(related="partner_id.phone", groups=PRIVATE_GROUPS)
    company_id = fields.Many2one(
        "res.company",
        required=True,
        default=lambda self: self.env.company,
        index=True,
    )
    currency_id = fields.Many2one(related="company_id.currency_id")
    active = fields.Boolean(default=True)
    state = fields.Selection(
        [
            ("draft", "Draft"),
            ("pending", "Pending Approval"),
            ("approved", "Approved"),
            ("rejected", "Rejected"),
        ],
        default="draft",
        required=True,
        tracking=True,
        copy=False,
        index=True,
    )
    rejection_reason = fields.Text(tracking=True, copy=False, groups=PRIVATE_GROUPS)
    description = fields.Html(
        string="Shop Description",
        translate=True,
        sanitize=True,
        help="Shown on the public vendor shop page.",
    )

    # Commission
    commission_override = fields.Boolean(
        string="Custom Commission",
        tracking=True,
        help="Use a vendor specific commission instead of the company default.",
    )
    commission_rate = fields.Float(
        string="Custom Commission (%)",
        digits=(5, 2),
        tracking=True,
    )
    effective_commission_rate = fields.Float(
        string="Commission (%)",
        digits=(5, 2),
        compute="_compute_effective_commission_rate",
    )

    # Payout details
    payout_method = fields.Selection(
        PAYOUT_METHODS,
        default="mpesa",
        required=True,
        tracking=True,
    )
    mpesa_phone = fields.Char(string="M-Pesa Phone Number", tracking=True, groups=PRIVATE_GROUPS)
    mpesa_account_name = fields.Char(string="M-Pesa Registered Name", groups=PRIVATE_GROUPS)
    bank_name = fields.Char(tracking=True, groups=PRIVATE_GROUPS)
    bank_branch = fields.Char(groups=PRIVATE_GROUPS)
    bank_account_name = fields.Char(groups=PRIVATE_GROUPS)
    bank_account_number = fields.Char(tracking=True, groups=PRIVATE_GROUPS)
    bank_swift_code = fields.Char(string="SWIFT / BIC", groups=PRIVATE_GROUPS)
    payout_notes = fields.Text(string="Payout Instructions", groups=PRIVATE_GROUPS)

    # Relations & stats
    product_ids = fields.One2many("product.template", "marketplace_vendor_id")
    product_count = fields.Integer(compute="_compute_product_count")
    vendor_line_ids = fields.One2many("marketplace.vendor.order.line", "vendor_id")
    vendor_line_count = fields.Integer(compute="_compute_sales_stats")
    total_sales = fields.Monetary(compute="_compute_sales_stats")
    total_commission = fields.Monetary(compute="_compute_sales_stats")
    ledger_ids = fields.One2many("marketplace.vendor.ledger", "vendor_id")
    payout_ids = fields.One2many("marketplace.payout", "vendor_id")
    payout_count = fields.Integer(compute="_compute_balance")
    balance = fields.Monetary(
        compute="_compute_balance",
        help="Earnings credited minus payouts already paid.",
    )
    pending_payout_amount = fields.Monetary(
        compute="_compute_balance",
        help="Payouts requested or approved but not yet paid.",
    )
    available_balance = fields.Monetary(
        compute="_compute_balance",
        help="Balance that can still be requested as a payout.",
    )

    _sql_constraints = [
        (
            "user_uniq",
            "unique(user_id)",
            "A user can only be linked to one marketplace vendor.",
        ),
    ]

    # ------------------------------------------------------------------
    # Computes & constraints
    # ------------------------------------------------------------------
    @api.depends("commission_override", "commission_rate", "company_id.marketplace_commission_rate")
    def _compute_effective_commission_rate(self):
        for vendor in self:
            if vendor.commission_override:
                vendor.effective_commission_rate = vendor.commission_rate
            else:
                vendor.effective_commission_rate = vendor.company_id.marketplace_commission_rate

    def _compute_product_count(self):
        data = self.env["product.template"]._read_group(
            [("marketplace_vendor_id", "in", self.ids)],
            ["marketplace_vendor_id"],
            ["__count"],
        )
        counts = {vendor.id: count for vendor, count in data}
        for vendor in self:
            vendor.product_count = counts.get(vendor.id, 0)

    def _compute_sales_stats(self):
        data = self.env["marketplace.vendor.order.line"]._read_group(
            [("vendor_id", "in", self.ids), ("state", "=", "confirmed")],
            ["vendor_id"],
            ["__count", "company_price_subtotal:sum", "company_commission_amount:sum"],
        )
        stats = {vendor.id: (count, sales, comm) for vendor, count, sales, comm in data}
        for vendor in self:
            count, sales, comm = stats.get(vendor.id, (0, 0.0, 0.0))
            vendor.vendor_line_count = count
            vendor.total_sales = sales
            vendor.total_commission = comm

    def _compute_balance(self):
        ledger = dict(
            self.env["marketplace.vendor.ledger"]._read_group(
                [("vendor_id", "in", self.ids)], ["vendor_id"], ["amount:sum"]
            )
        )
        pending = dict(
            self.env["marketplace.payout"]._read_group(
                [("vendor_id", "in", self.ids), ("state", "in", ("requested", "approved"))],
                ["vendor_id"],
                ["amount:sum"],
            )
        )
        payout_counts = dict(
            self.env["marketplace.payout"]._read_group(
                [("vendor_id", "in", self.ids)], ["vendor_id"], ["__count"]
            )
        )
        for vendor in self:
            vendor.balance = ledger.get(vendor, 0.0)
            vendor.pending_payout_amount = pending.get(vendor, 0.0)
            vendor.available_balance = vendor.balance - vendor.pending_payout_amount
            vendor.payout_count = payout_counts.get(vendor, 0)

    def _compute_website_url(self):
        super()._compute_website_url()
        for vendor in self:
            if vendor.id:
                vendor.website_url = "/marketplace/vendor/%s" % slug(vendor)

    @api.constrains("commission_override", "commission_rate")
    def _check_commission_rate(self):
        for vendor in self:
            if vendor.commission_override and not 0.0 <= vendor.commission_rate <= 100.0:
                raise ValidationError(_("The commission rate must be between 0 and 100%."))

    @api.constrains("payout_method", "mpesa_phone", "bank_account_number", "state")
    def _check_payout_details(self):
        for vendor in self.filtered(lambda v: v.state in ("pending", "approved")):
            if vendor.payout_method == "mpesa" and not vendor.mpesa_phone:
                raise ValidationError(
                    _(
                        "Vendor %s: an M-Pesa phone number is required for M-Pesa payouts.",
                        vendor.name,
                    )
                )
            if vendor.payout_method == "bank" and not vendor.bank_account_number:
                raise ValidationError(
                    _("Vendor %s: a bank account number is required for bank payouts.", vendor.name)
                )

    # ------------------------------------------------------------------
    # ORM overrides
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        if not is_marketplace_manager(self.env):
            raise AccessError(_("Only marketplace managers can create vendors."))
        vendors = super().create(vals_list)
        vendors._sync_vendor_group()
        return vendors

    def write(self, vals):
        if not is_marketplace_manager(self.env):
            forbidden = set(vals) - VENDOR_EDITABLE_FIELDS
            if forbidden:
                raise AccessError(
                    _(
                        "You are not allowed to modify these vendor fields: %s",
                        ", ".join(sorted(forbidden)),
                    )
                )
        old_users = self.user_id if "user_id" in vals else self.env["res.users"]
        res = super().write(vals)
        if {"state", "user_id", "active"} & set(vals):
            self._sync_vendor_group(old_users)
        return res

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _check_manager(self):
        if not is_marketplace_manager(self.env):
            raise AccessError(_("Only marketplace managers can perform this action."))

    def _check_owner_or_manager(self):
        """Raise unless the current user may act on these vendors."""
        self.check_access_rights("write")
        self.check_access_rule("write")

    def _sync_vendor_group(self, old_users=None):
        """Give the vendor group to users of approved vendors, remove it otherwise."""
        group = self.env.ref(VENDOR_GROUP).sudo()
        users = self.sudo().user_id
        if old_users:
            users |= old_users.sudo()
        for user in users:
            has_vendor = self.sudo().search_count(
                [("user_id", "=", user.id), ("state", "=", "approved")], limit=1
            )
            if has_vendor and group not in user.groups_id:
                user.write({"groups_id": [(4, group.id)]})
            elif not has_vendor and group in user.groups_id:
                user.write({"groups_id": [(3, group.id)]})

    @api.model
    def _get_current_vendor(self):
        """Approved vendor of the current user (empty recordset if none)."""
        if not self.env.user.has_group(VENDOR_GROUP):
            return self.browse()
        return self.search([("user_id", "=", self.env.uid), ("state", "=", "approved")], limit=1)

    # ------------------------------------------------------------------
    # Workflow
    # ------------------------------------------------------------------
    def action_submit(self):
        self._check_owner_or_manager()
        for vendor in self:
            if vendor.state not in ("draft", "rejected"):
                raise UserError(_("Only draft or rejected vendors can be submitted."))
        # state is manager-only in write(); the transition itself is checked above
        self.sudo().write({"state": "pending", "rejection_reason": False})
        return True

    def action_approve(self):
        self._check_manager()
        for vendor in self:
            if vendor.state != "pending":
                raise UserError(_("Only vendors pending approval can be approved."))
        self.write({"state": "approved", "is_published": True})
        for vendor in self:
            vendor.message_post(body=_("Vendor approved."))
        return True

    def action_reject(self):
        self._check_manager()
        for vendor in self:
            if vendor.state not in ("pending", "approved"):
                raise UserError(_("Only pending or approved vendors can be rejected."))
        self.write({"state": "rejected", "is_published": False})
        return True

    def action_reset_to_draft(self):
        self._check_manager()
        self.write({"state": "draft", "is_published": False})
        return True

    def action_grant_portal_access(self):
        """Create (or reuse) a portal user for the vendor contact."""
        self._check_manager()
        Users = self.env["res.users"].sudo()
        for vendor in self.filtered(lambda v: not v.user_id):
            partner = vendor.partner_id
            login = email_normalize(partner.email or "")
            if not login:
                raise UserError(
                    _("Vendor %s: set a valid email on the contact first.", vendor.name)
                )
            user = Users.with_context(active_test=False).search(
                ["|", ("partner_id", "=", partner.id), ("login", "=", login)], limit=1
            )
            if not user:
                user = Users.with_context(no_reset_password=True)._create_user_from_template(
                    {
                        "login": login,
                        "partner_id": partner.id,
                        "company_id": vendor.company_id.id,
                        "company_ids": [(6, 0, vendor.company_id.ids)],
                    }
                )
            vendor.user_id = user
        return True

    # ------------------------------------------------------------------
    # Smart buttons
    # ------------------------------------------------------------------
    def _action_open(self, xmlid, extra_domain=None):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id(xmlid)
        action["domain"] = [("vendor_id", "=", self.id)] + (extra_domain or [])
        action["context"] = {"default_vendor_id": self.id}
        return action

    def action_view_products(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id(
            "marketplace_multivendor.action_marketplace_products"
        )
        action["domain"] = [("marketplace_vendor_id", "=", self.id)]
        action["context"] = {"default_marketplace_vendor_id": self.id}
        return action

    def action_view_vendor_lines(self):
        return self._action_open("marketplace_multivendor.action_marketplace_vendor_order_line")

    def action_view_ledger(self):
        return self._action_open("marketplace_multivendor.action_marketplace_vendor_ledger")

    def action_view_payouts(self):
        return self._action_open("marketplace_multivendor.action_marketplace_payout")
