import base64
from urllib.parse import quote

from odoo import _, http
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.http import request

from odoo.addons.portal.controllers.portal import CustomerPortal
from odoo.addons.portal.controllers.portal import pager as portal_pager

PAGE_SIZE = 20


class MarketplaceVendorPortal(CustomerPortal):
    """Vendor area of the customer portal.

    Everything here runs with the logged-in user's rights: record rules limit
    vendors to their own lines, ledger entries, payouts and products.
    """

    def _get_marketplace_vendor(self):
        return request.env["marketplace.vendor"]._get_current_vendor()

    def _prepare_home_portal_values(self, counters):
        values = super()._prepare_home_portal_values(counters)
        if {"marketplace_vendor_line_count", "marketplace_payout_count"} & set(counters):
            vendor = self._get_marketplace_vendor()
            if "marketplace_vendor_line_count" in counters:
                values["marketplace_vendor_line_count"] = (
                    request.env["marketplace.vendor.order.line"].search_count([]) if vendor else 0
                )
            if "marketplace_payout_count" in counters:
                values["marketplace_payout_count"] = (
                    request.env["marketplace.payout"].search_count([]) if vendor else 0
                )
        return values

    def _vendor_or_redirect(self):
        vendor = self._get_marketplace_vendor()
        if not vendor:
            return None, request.redirect("/marketplace/register")
        return vendor, None

    # ------------------------------------------------------------------
    # Dashboard
    # ------------------------------------------------------------------
    @http.route("/my/vendor", type="http", auth="user", website=True)
    def portal_vendor_dashboard(self, **kw):
        vendor, redirect = self._vendor_or_redirect()
        if redirect:
            return redirect
        values = self._prepare_portal_layout_values()
        values.update(
            {
                "page_name": "marketplace_vendor",
                "vendor": vendor,
                "recent_lines": request.env["marketplace.vendor.order.line"].search([], limit=5),
            }
        )
        return request.render("marketplace_multivendor.portal_vendor_dashboard", values)

    # ------------------------------------------------------------------
    # Orders
    # ------------------------------------------------------------------
    @http.route(
        ["/my/vendor/orders", "/my/vendor/orders/page/<int:page>"],
        type="http",
        auth="user",
        website=True,
    )
    def portal_vendor_orders(self, page=1, **kw):
        vendor, redirect = self._vendor_or_redirect()
        if redirect:
            return redirect
        Line = request.env["marketplace.vendor.order.line"]
        total = Line.search_count([])
        pager = portal_pager(url="/my/vendor/orders", total=total, page=page, step=PAGE_SIZE)
        lines = Line.search([], limit=PAGE_SIZE, offset=pager["offset"])
        values = self._prepare_portal_layout_values()
        values.update(
            {
                "page_name": "marketplace_vendor_orders",
                "vendor": vendor,
                "lines": lines,
                "pager": pager,
                "default_url": "/my/vendor/orders",
            }
        )
        return request.render("marketplace_multivendor.portal_vendor_orders", values)

    # ------------------------------------------------------------------
    # Earnings & payouts
    # ------------------------------------------------------------------
    @http.route(
        ["/my/vendor/earnings", "/my/vendor/earnings/page/<int:page>"],
        type="http",
        auth="user",
        website=True,
    )
    def portal_vendor_earnings(self, page=1, **kw):
        vendor, redirect = self._vendor_or_redirect()
        if redirect:
            return redirect
        Ledger = request.env["marketplace.vendor.ledger"]
        total = Ledger.search_count([])
        pager = portal_pager(url="/my/vendor/earnings", total=total, page=page, step=PAGE_SIZE)
        values = self._prepare_portal_layout_values()
        values.update(
            {
                "page_name": "marketplace_vendor_earnings",
                "vendor": vendor,
                "entries": Ledger.search([], limit=PAGE_SIZE, offset=pager["offset"]),
                "payouts": request.env["marketplace.payout"].search([], limit=50),
                "pager": pager,
                "payout_error": kw.get("payout_error"),
                "payout_success": kw.get("payout_success"),
            }
        )
        return request.render("marketplace_multivendor.portal_vendor_earnings", values)

    @http.route(
        "/my/vendor/payout/request", type="http", auth="user", website=True, methods=["POST"]
    )
    def portal_vendor_payout_request(self, amount=None, note=None, **kw):
        vendor, redirect = self._vendor_or_redirect()
        if redirect:
            return redirect
        try:
            amount = float(amount or 0)
        except ValueError:
            amount = 0.0
        if amount <= 0:
            return request.redirect(
                "/my/vendor/earnings?payout_error=%s"
                % quote(_("The payout amount must be positive."))
            )
        Payout = request.env["marketplace.payout"]
        try:
            with request.env.cr.savepoint():
                payout = Payout.create(
                    {"vendor_id": vendor.id, "amount": amount, "note": note or False}
                )
                payout.action_request()
        except (UserError, ValidationError, AccessError) as e:
            return request.redirect("/my/vendor/earnings?payout_error=%s" % quote(str(e.args[0])))
        return request.redirect("/my/vendor/earnings?payout_success=1")

    @http.route(
        "/my/vendor/payout/<int:payout_id>/cancel",
        type="http",
        auth="user",
        website=True,
        methods=["POST"],
    )
    def portal_vendor_payout_cancel(self, payout_id, **kw):
        payout = request.env["marketplace.payout"].search([("id", "=", payout_id)], limit=1)
        if not payout:
            raise request.not_found()
        try:
            payout.action_cancel()
        except (UserError, AccessError) as e:
            return request.redirect("/my/vendor/earnings?payout_error=%s" % quote(str(e.args[0])))
        return request.redirect("/my/vendor/earnings")

    # ------------------------------------------------------------------
    # Products
    # ------------------------------------------------------------------
    @http.route("/my/vendor/products", type="http", auth="user", website=True)
    def portal_vendor_products(self, **kw):
        vendor, redirect = self._vendor_or_redirect()
        if redirect:
            return redirect
        products = request.env["product.template"].search(
            [("marketplace_vendor_id", "=", vendor.id)], order="name"
        )
        values = self._prepare_portal_layout_values()
        values.update(
            {"page_name": "marketplace_vendor_products", "vendor": vendor, "products": products}
        )
        return request.render("marketplace_multivendor.portal_vendor_products", values)

    @http.route(
        ["/my/vendor/product/new", "/my/vendor/product/<int:product_id>"],
        type="http",
        auth="user",
        website=True,
        methods=["GET", "POST"],
    )
    def portal_vendor_product_edit(self, product_id=None, **post):
        vendor, redirect = self._vendor_or_redirect()
        if redirect:
            return redirect
        Product = request.env["product.template"]
        product = Product.browse()
        if product_id:
            # search() applies record rules: other vendors' products are not found
            product = Product.search(
                [("id", "=", product_id), ("marketplace_vendor_id", "=", vendor.id)], limit=1
            )
            if not product:
                raise request.not_found()

        error = {}
        if request.httprequest.method == "POST":
            vals, error = self._prepare_product_vals(post)
            if not error:
                if product:
                    # Ownership is enforced with the vendor's own rights first.
                    # Some product.template write hooks (e.g. ratings) read
                    # internal-only fields, so the validated, whitelisted values
                    # are then written as superuser on this single record.
                    product.check_access_rights("write")
                    product.check_access_rule("write")
                    product.sudo().write(vals)
                else:
                    vals.update(
                        {"marketplace_vendor_id": vendor.id, "sale_ok": True, "type": "consu"}
                    )
                    product = Product.create(vals)
                return request.redirect("/my/vendor/products")

        values = self._prepare_portal_layout_values()
        values.update(
            {
                "page_name": "marketplace_vendor_product",
                "vendor": vendor,
                "product": product,
                "error": error,
                "post": post,
            }
        )
        return request.render("marketplace_multivendor.portal_vendor_product_form", values)

    def _prepare_product_vals(self, post):
        error = {}
        name = (post.get("name") or "").strip()
        if not name:
            error["name"] = _("A product name is required.")
        try:
            price = float(post.get("list_price") or 0)
            if price < 0:
                raise ValueError
        except ValueError:
            price = 0.0
            error["list_price"] = _("Please enter a valid price.")
        vals = {
            "name": name,
            "list_price": price,
            "description_sale": (post.get("description_sale") or "").strip() or False,
            "is_published": bool(post.get("is_published")),
        }
        image = post.get("image")
        if image and getattr(image, "filename", None):
            data = image.read()
            if data:
                vals["image_1920"] = base64.b64encode(data)
        return vals, error
