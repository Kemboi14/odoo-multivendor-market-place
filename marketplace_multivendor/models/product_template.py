from odoo import _, api, fields, models
from odoo.exceptions import AccessError

from .marketplace_vendor import is_marketplace_manager


class ProductTemplate(models.Model):
    _inherit = "product.template"

    marketplace_vendor_id = fields.Many2one(
        "marketplace.vendor",
        string="Marketplace Vendor",
        index=True,
        ondelete="restrict",
        tracking=True,
        domain="[('state', '=', 'approved')]",
        default=lambda self: self._default_marketplace_vendor(),
        help="Vendor selling this product on the marketplace. Leave empty for "
        "products sold by the marketplace itself.",
    )
    # related fields are computed as superuser: lets public pages show the
    # vendor's public name without granting read access to vendor records.
    marketplace_vendor_name = fields.Char(related="marketplace_vendor_id.name", string="Sold By")
    marketplace_vendor_url = fields.Char(
        related="marketplace_vendor_id.website_url", string="Vendor Shop URL"
    )

    @api.model
    def _default_marketplace_vendor(self):
        if is_marketplace_manager(self.env):
            return False
        return self.env["marketplace.vendor"]._get_current_vendor()

    def _check_marketplace_vendor_change(self, vals_list):
        """Non-managers may only assign products to their own vendor."""
        if is_marketplace_manager(self.env):
            return
        if not self.env.user.has_group("marketplace_multivendor.group_marketplace_vendor"):
            return
        own_vendor = self.env["marketplace.vendor"]._get_current_vendor()
        for vals in vals_list:
            if "marketplace_vendor_id" in vals and vals["marketplace_vendor_id"] != own_vendor.id:
                raise AccessError(_("You can only sell products under your own vendor account."))

    @api.model_create_multi
    def create(self, vals_list):
        self._check_marketplace_vendor_change(vals_list)
        return super().create(vals_list)

    def write(self, vals):
        self._check_marketplace_vendor_change([vals])
        return super().write(vals)
