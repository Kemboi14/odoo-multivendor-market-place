from odoo.exceptions import AccessError
from odoo.tests import tagged

from .common import MarketplaceCommon


@tagged("post_install", "-at_install", "marketplace")
class TestMarketplaceSecurity(MarketplaceCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.order_a = cls._give_earnings(cls.vendor_a, cls.product_a1, 1000.0)
        cls.order_b = cls._give_earnings(cls.vendor_b, cls.product_b1, 500.0)
        cls.payout_b = (
            cls.env["marketplace.payout"]
            .with_user(cls.user_b)
            .create({"vendor_id": cls.vendor_b.id, "amount": 100.0})
        )
        cls.env_a = cls.env(user=cls.user_a)

    def test_groups_follow_approval(self):
        group = self.env.ref("marketplace_multivendor.group_marketplace_vendor")
        self.assertIn(group, self.user_a.groups_id)
        self.assertNotIn(group, self.user_c.groups_id, "pending vendor has no vendor rights")
        self.vendor_a.with_user(self.manager).action_reject()
        self.assertNotIn(group, self.user_a.groups_id)
        self.assertTrue(self.user_a.has_group("base.group_portal"))

    def test_vendor_profile_isolation(self):
        Vendor = self.env_a["marketplace.vendor"]
        self.assertEqual(Vendor.search([]), self.vendor_a)
        with self.assertRaises(AccessError):
            Vendor.browse(self.vendor_b.id).read(["name"])
        with self.assertRaises(AccessError):
            Vendor.browse(self.vendor_b.id).write({"mpesa_phone": "+254799999999"})

    def test_vendor_cannot_escalate_on_own_profile(self):
        vendor = self.vendor_a.with_user(self.user_a)
        vendor.write({"mpesa_phone": "+254711111111"})  # allowed
        self.assertEqual(self.vendor_a.mpesa_phone, "+254711111111")
        for vals in (
            {"commission_rate": 0.0},
            {"commission_override": False},
            {"state": "approved"},
            {"user_id": self.user_b.id},
        ):
            with self.assertRaises(AccessError):
                vendor.write(vals)
        with self.assertRaises(AccessError):
            vendor.action_approve()
        with self.assertRaises(AccessError):
            self.env_a["marketplace.vendor"].create(
                {"name": "Sneaky", "partner_id": self.user_a.partner_id.id}
            )

    def test_vendor_line_and_ledger_isolation(self):
        for model in ("marketplace.vendor.order.line", "marketplace.vendor.ledger"):
            records = self.env_a[model].search([])
            self.assertTrue(records)
            self.assertEqual(records.vendor_id, self.vendor_a, model)
            other = self.env[model].search([("vendor_id", "=", self.vendor_b.id)])
            with self.assertRaises(AccessError):
                other.with_user(self.user_a).read(["vendor_id"])
        # reading the full balance only sums own entries
        self.assertAlmostEqual(self.vendor_a.with_user(self.user_a).balance, 850.0)

    def test_payout_isolation(self):
        Payout = self.env_a["marketplace.payout"]
        self.assertFalse(Payout.search([("vendor_id", "=", self.vendor_b.id)]))
        with self.assertRaises(AccessError):
            self.payout_b.with_user(self.user_a).read(["amount"])
        with self.assertRaises(AccessError):
            self.payout_b.with_user(self.user_a).action_request()
        with self.assertRaises(AccessError):
            Payout.create({"vendor_id": self.vendor_b.id, "amount": 1.0})

    def test_product_isolation(self):
        Product = self.env_a["product.template"]
        # own, published, house products visible; other vendor's drafts are not
        visible = Product.search(
            [
                (
                    "id",
                    "in",
                    (
                        self.product_a1
                        | self.product_b1
                        | self.product_b_hidden
                        | self.product_house
                    ).ids,
                )
            ]
        )
        self.assertIn(self.product_a1, visible)
        self.assertIn(self.product_b1, visible)
        self.assertIn(self.product_house, visible)
        self.assertNotIn(self.product_b_hidden, visible)

        self.product_a1.with_user(self.user_a).write({"list_price": 1100.0})
        self.assertEqual(self.product_a1.list_price, 1100.0)
        with self.assertRaises(AccessError):
            self.product_b1.with_user(self.user_a).write({"list_price": 1.0})
        with self.assertRaises(AccessError):
            self.product_house.with_user(self.user_a).write({"list_price": 1.0})
        with self.assertRaises(AccessError):
            self.product_a1.with_user(self.user_a).write(
                {"marketplace_vendor_id": self.vendor_b.id}
            )
        with self.assertRaises(AccessError):
            self.product_b1.with_user(self.user_a).unlink()

    def test_vendor_creates_own_product(self):
        product = self.env_a["product.template"].create(
            {"name": "New Soapstone Bowl", "list_price": 800}
        )
        self.assertEqual(product.marketplace_vendor_id, self.vendor_a, "defaults to own vendor")
        with self.assertRaises(AccessError):
            self.env_a["product.template"].create(
                {"name": "Fake B product", "marketplace_vendor_id": self.vendor_b.id}
            )

    def test_unapproved_vendor_has_no_access(self):
        env_c = self.env(user=self.user_c)
        with self.assertRaises(AccessError):
            env_c["marketplace.vendor.order.line"].search([])
        with self.assertRaises(AccessError):
            env_c["marketplace.payout"].create({"vendor_id": self.vendor_c.id, "amount": 1.0})

    def test_salesman_cannot_read_ledger(self):
        with self.assertRaises(AccessError):
            self.env["marketplace.vendor.ledger"].with_user(self.salesman).search([])

    def test_grant_portal_access_and_approval(self):
        partner = self.env["res.partner"].create(
            {"name": "Nyeri Tea Growers", "email": "nyeri.tea@example.com"}
        )
        vendor = (
            self.env["marketplace.vendor"]
            .with_user(self.manager)
            .create({"name": "Nyeri Tea", "partner_id": partner.id, "mpesa_phone": "+254701234567"})
        )
        vendor.action_grant_portal_access()
        user = vendor.user_id
        self.assertTrue(user)
        self.assertEqual(user.partner_id, partner)
        self.assertTrue(user.has_group("base.group_portal"))
        self.assertFalse(user.has_group("marketplace_multivendor.group_marketplace_vendor"))
        vendor.action_submit()
        vendor.action_approve()
        self.assertTrue(user.has_group("marketplace_multivendor.group_marketplace_vendor"))
        self.assertTrue(vendor.is_published)
        self.assertEqual(self.env["marketplace.vendor"].with_user(user).search([]), vendor)
