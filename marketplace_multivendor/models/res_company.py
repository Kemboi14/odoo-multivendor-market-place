from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    marketplace_commission_rate = fields.Float(
        string="Default Marketplace Commission (%)",
        digits=(5, 2),
        default=10.0,
        help="Commission kept by the marketplace on each vendor sale line, "
        "unless the vendor has a custom rate.",
    )
    marketplace_min_payout_amount = fields.Monetary(
        string="Minimum Payout Amount",
        currency_field="currency_id",
        default=0.0,
        help="Vendors cannot request a payout below this amount (0 = no minimum).",
    )
