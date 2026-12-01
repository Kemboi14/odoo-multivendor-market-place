import re

from odoo.tests import HttpCase, new_test_user, tagged

from .common import MarketplaceCommon

CSRF_RE = re.compile(r'name="csrf_token" value="([^"]+)"')


@tagged("post_install", "-at_install", "marketplace")
class TestMarketplaceWebsite(HttpCase, MarketplaceCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.order_a = cls._give_earnings(cls.vendor_a, cls.product_a1, 1000.0)
        cls.order_b = cls._give_earnings(cls.vendor_b, cls.product_b1, 500.0)

    def _csrf(self, url):
        res = self.url_open(url)
        self.assertEqual(res.status_code, 200)
        return CSRF_RE.search(res.text).group(1)

    # ------------------------------------------------------------------
    # Public pages
    # ------------------------------------------------------------------
    def test_public_vendor_directory(self):
        res = self.url_open("/marketplace/vendors")
        self.assertEqual(res.status_code, 200)
        self.assertIn("Vendor A Crafts", res.text)
        self.assertIn("Vendor B Spices", res.text)
        self.assertNotIn("Vendor C Pending", res.text)

    def test_public_vendor_shop(self):
        res = self.url_open(self.vendor_b.website_url)
        self.assertEqual(res.status_code, 200)
        self.assertIn("B Pilau Masala", res.text)
        self.assertNotIn("B Secret Draft Product", res.text)
        self.assertNotIn("SECRET-ACC-998877", res.text)
        self.assertNotIn("A Beaded Necklace", res.text)

    def test_pending_vendor_shop_not_found(self):
        res = self.url_open("/marketplace/vendor/vendor-c-pending-%d" % self.vendor_c.id)
        self.assertEqual(res.status_code, 404)

    def test_private_fields_not_downloadable(self):
        """Published vendors' payout details must not leak via /web/content."""
        for field in ("bank_account_number", "mpesa_phone"):
            res = self.url_open("/web/content/marketplace.vendor/%d/%s" % (self.vendor_b.id, field))
            self.assertNotEqual(res.status_code, 200, field)
        # the logo stays public
        res = self.url_open("/web/image/marketplace.vendor/%d/image_128" % self.vendor_b.id)
        self.assertEqual(res.status_code, 200)

    def test_product_page_shows_vendor(self):
        res = self.url_open(self.product_a1.website_url)
        self.assertEqual(res.status_code, 200)
        self.assertIn("Sold by", res.text)
        self.assertIn("Vendor A Crafts", res.text)

    # ------------------------------------------------------------------
    # Registration
    # ------------------------------------------------------------------
    def test_registration_requires_login(self):
        res = self.url_open("/marketplace/register", allow_redirects=False)
        self.assertIn(res.status_code, (302, 303))
        self.assertIn("/web/login", res.headers["Location"])

    def test_vendor_registration(self):
        applicant = new_test_user(self.env, login="mkt_applicant", groups="base.group_portal")
        self.authenticate("mkt_applicant", "mkt_applicant")
        token = self._csrf("/marketplace/register")
        res = self.url_open(
            "/marketplace/register",
            data={
                "csrf_token": token,
                "shop_name": "Eldoret Honey",
                "phone": "+254720000000",
                "payout_method": "mpesa",
                "mpesa_phone": "+254720000000",
                "accept_terms": "1",
            },
        )
        self.assertEqual(res.status_code, 200)
        self.assertIn("pending review", res.text)
        vendor = self.env["marketplace.vendor"].search([("user_id", "=", applicant.id)])
        self.assertEqual(vendor.name, "Eldoret Honey")
        self.assertEqual(vendor.state, "pending")
        self.assertEqual(vendor.partner_id, applicant.partner_id)
        self.assertFalse(applicant.has_group("marketplace_multivendor.group_marketplace_vendor"))

    def test_vendor_registration_validation(self):
        new_test_user(self.env, login="mkt_applicant2", groups="base.group_portal")
        self.authenticate("mkt_applicant2", "mkt_applicant2")
        token = self._csrf("/marketplace/register")
        res = self.url_open(
            "/marketplace/register",
            data={"csrf_token": token, "shop_name": "", "phone": "abc", "payout_method": "bank"},
        )
        self.assertEqual(res.status_code, 200)
        self.assertIn("Please enter a shop name", res.text)
        self.assertFalse(
            self.env["marketplace.vendor"].search([("partner_id.name", "=", "mkt_applicant2")])
        )

    # ------------------------------------------------------------------
    # Vendor portal
    # ------------------------------------------------------------------
    def test_portal_pages_show_only_own_data(self):
        self.authenticate("mkt_vendor_a", "mkt_vendor_a")
        for url in (
            "/my/vendor",
            "/my/vendor/orders",
            "/my/vendor/earnings",
            "/my/vendor/products",
        ):
            res = self.url_open(url)
            self.assertEqual(res.status_code, 200, url)
            self.assertNotIn(self.order_b.name, res.text, url)
            self.assertNotIn("SECRET-ACC-998877", res.text, url)
        res = self.url_open("/my/vendor/orders")
        self.assertIn(self.order_a.name, res.text)
        res = self.url_open("/my/vendor/products")
        self.assertIn("A Beaded Necklace", res.text)
        self.assertNotIn("B Pilau Masala", res.text)
        # other vendor's product cannot be opened for editing
        res = self.url_open("/my/vendor/product/%d" % self.product_b1.id)
        self.assertEqual(res.status_code, 404)

    def test_portal_redirects_non_vendor(self):
        self.authenticate("mkt_vendor_c", "mkt_vendor_c")
        res = self.url_open("/my/vendor", allow_redirects=False)
        self.assertIn(res.status_code, (302, 303))
        self.assertIn("/marketplace/register", res.headers["Location"])

    def test_portal_payout_request(self):
        self.authenticate("mkt_vendor_a", "mkt_vendor_a")
        token = self._csrf("/my/vendor/earnings")
        res = self.url_open(
            "/my/vendor/payout/request", data={"csrf_token": token, "amount": "300"}
        )
        self.assertEqual(res.status_code, 200)
        self.assertIn("sent for approval", res.text)
        payout = self.env["marketplace.payout"].search([("vendor_id", "=", self.vendor_a.id)])
        self.assertEqual(payout.amount, 300.0)
        self.assertEqual(payout.state, "requested")

        res = self.url_open(
            "/my/vendor/payout/request", data={"csrf_token": token, "amount": "99999"}
        )
        self.assertIn("exceeds the available balance", res.text)
        self.assertEqual(
            self.env["marketplace.payout"].search_count([("vendor_id", "=", self.vendor_a.id)]), 1
        )

    def test_portal_product_create_and_edit(self):
        self.authenticate("mkt_vendor_a", "mkt_vendor_a")
        token = self._csrf("/my/vendor/product/new")
        self.url_open(
            "/my/vendor/product/new",
            data={
                "csrf_token": token,
                "name": "Soapstone Bowl",
                "list_price": "750",
                "is_published": "1",
            },
        )
        product = self.env["product.template"].search([("name", "=", "Soapstone Bowl")])
        self.assertEqual(product.marketplace_vendor_id, self.vendor_a)
        self.assertEqual(product.list_price, 750.0)
        self.assertTrue(product.is_published)

        self.url_open(
            "/my/vendor/product/%d" % product.id,
            data={"csrf_token": token, "name": "Soapstone Bowl (large)", "list_price": "900"},
        )
        self.assertEqual(product.name, "Soapstone Bowl (large)")
        self.assertEqual(product.list_price, 900.0)
        self.assertFalse(product.is_published)

        # posting to another vendor's product is refused
        res = self.url_open(
            "/my/vendor/product/%d" % self.product_b1.id,
            data={"csrf_token": token, "name": "Hacked", "list_price": "1"},
        )
        self.assertEqual(res.status_code, 404)
        self.assertEqual(self.product_b1.name, "B Pilau Masala")
