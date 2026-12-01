import re

from odoo import _, http
from odoo.http import request

from odoo.addons.http_routing.models.ir_http import slug, unslug

PHONE_RE = re.compile(r"^\+?[0-9 ]{9,15}$")


class MarketplaceWebsite(http.Controller):
    """Public marketplace pages and vendor registration."""

    # Public pages only ever expose approved, published vendors, and only their
    # public fields (name, logo, description) are rendered by the templates.
    def _public_vendor_domain(self):
        return [
            ("state", "=", "approved"),
            ("is_published", "=", True),
            ("company_id", "=", request.website.company_id.id),
        ]

    @http.route("/marketplace/vendors", type="http", auth="public", website=True, sitemap=True)
    def vendor_list(self, **kw):
        vendors = request.env["marketplace.vendor"].sudo().search(self._public_vendor_domain())
        return request.render("marketplace_multivendor.vendor_list_page", {"vendors": vendors})

    @http.route(
        "/marketplace/vendor/<string:vendor_slug>",
        type="http",
        auth="public",
        website=True,
        sitemap=False,
    )
    def vendor_shop(self, vendor_slug, **kw):
        vendor_id = unslug(vendor_slug)[1]
        if not vendor_id:
            raise request.not_found()
        vendor = (
            request.env["marketplace.vendor"]
            .sudo()
            .search([("id", "=", vendor_id)] + self._public_vendor_domain(), limit=1)
        )
        if not vendor:
            raise request.not_found()
        if vendor_slug != slug(vendor):
            return request.redirect(vendor.website_url, code=301)
        # products are read with the visitor's own rights (published only)
        products = request.env["product.template"].search(
            [
                ("marketplace_vendor_id", "=", vendor.id),
                ("sale_ok", "=", True),
                ("is_published", "=", True),
            ]
            + request.website.website_domain(),
            order="website_sequence, name",
        )
        return request.render(
            "marketplace_multivendor.vendor_shop_page",
            {"vendor": vendor, "products": products},
        )

    # ------------------------------------------------------------------
    # Registration
    # ------------------------------------------------------------------
    @http.route(
        "/marketplace/register",
        type="http",
        auth="user",
        website=True,
        methods=["GET", "POST"],
        sitemap=False,
    )
    def vendor_register(self, **post):
        user = request.env.user
        # the applicant may not have read access to vendors yet: look up only
        # the vendor linked to the current user.
        existing = (
            request.env["marketplace.vendor"].sudo().search([("user_id", "=", user.id)], limit=1)
        )
        if existing:
            return request.render(
                "marketplace_multivendor.vendor_register_status", {"vendor": existing}
            )

        values = {
            "error": {},
            "error_message": [],
            "post": post,
            "partner": user.partner_id,
        }
        if request.httprequest.method == "POST":
            error, messages = self._validate_registration(post)
            if error:
                values.update(error=error, error_message=messages)
            else:
                vendor = self._create_vendor_application(post)
                return request.render(
                    "marketplace_multivendor.vendor_register_status",
                    {"vendor": vendor, "just_registered": True},
                )
        return request.render("marketplace_multivendor.vendor_register_page", values)

    def _validate_registration(self, post):
        error, messages = {}, []
        if not (post.get("shop_name") or "").strip():
            error["shop_name"] = True
            messages.append(_("Please enter a shop name."))
        phone = (post.get("phone") or "").strip()
        if not phone or not PHONE_RE.match(phone):
            error["phone"] = True
            messages.append(_("Please enter a valid phone number, e.g. +254712345678."))
        method = post.get("payout_method")
        if method not in ("mpesa", "bank", "other"):
            error["payout_method"] = True
            messages.append(_("Please choose a payout method."))
        if method == "mpesa":
            mpesa = (post.get("mpesa_phone") or phone).strip()
            if not PHONE_RE.match(mpesa):
                error["mpesa_phone"] = True
                messages.append(_("Please enter a valid M-Pesa phone number."))
        if method == "bank":
            for field, label in (
                ("bank_name", _("bank name")),
                ("bank_account_number", _("account number")),
            ):
                if not (post.get(field) or "").strip():
                    error[field] = True
                    messages.append(_("Please enter the %s.", label))
        if not post.get("accept_terms"):
            error["accept_terms"] = True
            messages.append(_("You must accept the marketplace terms."))
        return error, messages

    def _create_vendor_application(self, post):
        """Create a pending vendor for the current user.

        Runs as superuser because applicants cannot create vendors themselves;
        only whitelisted, validated values are written and the record is always
        bound to the current user and their own contact.
        """
        user = request.env.user
        method = post["payout_method"]
        phone = post["phone"].strip()
        vals = {
            "name": post["shop_name"].strip(),
            "partner_id": user.partner_id.id,
            "user_id": user.id,
            "company_id": request.website.company_id.id,
            "payout_method": method,
            "description": post.get("description") or False,
            "state": "draft",
        }
        if method == "mpesa":
            vals["mpesa_phone"] = (post.get("mpesa_phone") or phone).strip()
            vals["mpesa_account_name"] = (post.get("mpesa_account_name") or user.name).strip()
        elif method == "bank":
            vals.update(
                {
                    "bank_name": post.get("bank_name", "").strip(),
                    "bank_branch": post.get("bank_branch", "").strip(),
                    "bank_account_name": post.get("bank_account_name", "").strip() or user.name,
                    "bank_account_number": post.get("bank_account_number", "").strip(),
                }
            )
        else:
            vals["payout_notes"] = post.get("payout_notes", "").strip()
        if not user.partner_id.phone:
            user.partner_id.sudo().phone = phone
        vendor = request.env["marketplace.vendor"].sudo().create(vals)
        vendor.action_submit()
        vendor.message_post(body=_("Vendor application submitted from the website."))
        return vendor
