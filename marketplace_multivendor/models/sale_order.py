from odoo import api, fields, models


class SaleOrder(models.Model):
    _inherit = "sale.order"

    marketplace_vendor_line_ids = fields.One2many(
        "marketplace.vendor.order.line", "order_id", string="Vendor Lines", readonly=True
    )
    marketplace_vendor_line_count = fields.Integer(
        compute="_compute_marketplace_vendor_line_count", compute_sudo=True
    )

    @api.depends("marketplace_vendor_line_ids")
    def _compute_marketplace_vendor_line_count(self):
        for order in self:
            order.marketplace_vendor_line_count = len(order.marketplace_vendor_line_ids)

    def _action_confirm(self):
        res = super()._action_confirm()
        self._marketplace_create_vendor_lines()
        return res

    def _action_cancel(self):
        res = super()._action_cancel()
        # system bookkeeping: whoever cancels the order may not see vendor data
        self.sudo().marketplace_vendor_line_ids._cancel()
        return res

    def _marketplace_create_vendor_lines(self):
        """Split confirmed orders per vendor (one vendor line per sale line).

        Runs as superuser because orders are confirmed by salespeople or by the
        eCommerce checkout (public/portal customer), none of whom may write vendor
        data. Only the vendor lines derived from these orders are touched.
        """
        vals_list = []
        for order in self.sudo():
            for line in order.order_line:
                if line.display_type or not line.marketplace_vendor_id:
                    continue
                if any(vl.state == "confirmed" for vl in line.marketplace_vendor_line_ids):
                    continue
                vals_list.append(line._prepare_marketplace_vendor_line_vals())
        if vals_list:
            lines = self.env["marketplace.vendor.order.line"].sudo().create(vals_list)
            lines._create_earning_entries()

    def action_view_marketplace_vendor_lines(self):
        self.ensure_one()
        action = self.env["ir.actions.act_window"]._for_xml_id(
            "marketplace_multivendor.action_marketplace_vendor_order_line"
        )
        action["domain"] = [("order_id", "=", self.id)]
        action["context"] = {}
        return action


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    marketplace_vendor_id = fields.Many2one(
        "marketplace.vendor",
        string="Vendor",
        compute="_compute_marketplace_vendor_id",
        store=True,
        compute_sudo=True,
        index=True,
    )
    marketplace_vendor_line_ids = fields.One2many(
        "marketplace.vendor.order.line", "sale_line_id", readonly=True
    )

    @api.depends("product_id")
    def _compute_marketplace_vendor_id(self):
        # only depends on the product: re-assigning a product to another vendor
        # later must not move historical sales.
        for line in self:
            line.marketplace_vendor_id = line.product_id.product_tmpl_id.marketplace_vendor_id

    def _prepare_marketplace_vendor_line_vals(self):
        self.ensure_one()
        order = self.order_id
        vendor = self.marketplace_vendor_id
        return {
            "vendor_id": vendor.id,
            "company_id": order.company_id.id,
            "sale_line_id": self.id,
            "order_id": order.id,
            "order_name": order.name,
            "date_order": order.date_order,
            "customer_name": order.partner_id.name,
            "delivery_city": order.partner_shipping_id.city,
            "product_id": self.product_id.id,
            "description": self.name,
            "product_uom_qty": self.product_uom_qty,
            "price_unit": self.price_unit,
            "currency_id": order.currency_id.id,
            "price_subtotal": self.price_subtotal,
            "commission_rate": vendor.effective_commission_rate,
        }
