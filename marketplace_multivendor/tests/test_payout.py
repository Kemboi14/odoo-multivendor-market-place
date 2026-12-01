from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from .common import MarketplaceCommon


@tagged("post_install", "-at_install", "marketplace")
class TestMarketplacePayout(MarketplaceCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # vendor A earns 1000 - 15% = 850
        cls._give_earnings(cls.vendor_a, cls.product_a1, 1000.0)
        cls.Payout_a = cls.env["marketplace.payout"].with_user(cls.user_a)

    def _request(self, amount):
        payout = self.Payout_a.create({"amount": amount})
        payout.action_request()
        return payout

    def test_full_payout_flow(self):
        vendor = self.vendor_a
        self.assertAlmostEqual(vendor.available_balance, 850.0)

        payout = self._request(500.0)
        self.assertEqual(payout.vendor_id, vendor, "defaults to the vendor's own account")
        self.assertEqual(payout.state, "requested")
        self.assertEqual(payout.payout_method, "mpesa")
        self.assertTrue(payout.name.startswith("PAY/"))
        vendor.invalidate_recordset()
        self.assertAlmostEqual(vendor.balance, 850.0)
        self.assertAlmostEqual(vendor.pending_payout_amount, 500.0)
        self.assertAlmostEqual(vendor.available_balance, 350.0)

        payout_m = payout.with_user(self.manager)
        payout_m.action_approve()
        self.assertEqual(payout.state, "approved")
        self.assertEqual(payout.approved_by_id, self.manager)
        self.assertEqual(payout.payout_destination, "+254700000001")

        payout_m.payment_reference = "QJK1ABC2DE"
        payout_m.action_mark_paid()
        self.assertEqual(payout.state, "paid")
        self.assertEqual(payout.ledger_id.amount, -500.0)
        self.assertEqual(payout.ledger_id.entry_type, "payout")
        vendor.invalidate_recordset()
        self.assertAlmostEqual(vendor.balance, 350.0)
        self.assertAlmostEqual(vendor.pending_payout_amount, 0.0)
        self.assertAlmostEqual(vendor.available_balance, 350.0)

    def test_cannot_exceed_available_balance(self):
        with self.assertRaises(ValidationError):
            self._request(850.01)
        self._request(600.0)
        with self.assertRaises(ValidationError):
            self._request(300.0)  # only 250 left once the first one is pending
        self._request(250.0)

    def test_reject_and_cancel_release_balance(self):
        payout = self._request(800.0)
        payout.with_user(self.manager).action_reject()
        self.vendor_a.invalidate_recordset()
        self.assertAlmostEqual(self.vendor_a.available_balance, 850.0)

        payout2 = self._request(800.0)
        payout2.action_cancel()  # vendor may withdraw a pending request
        self.assertEqual(payout2.state, "cancelled")
        self.vendor_a.invalidate_recordset()
        self.assertAlmostEqual(self.vendor_a.available_balance, 850.0)

    def test_vendor_cannot_approve_or_pay(self):
        payout = self._request(100.0)
        with self.assertRaises(AccessError):
            payout.action_approve()
        with self.assertRaises(AccessError):
            payout.write({"state": "paid"})
        payout.with_user(self.manager).action_approve()
        with self.assertRaises(AccessError):
            payout.action_mark_paid()

    def test_vendor_cannot_edit_after_request(self):
        payout = self._request(100.0)
        with self.assertRaises(UserError):
            payout.write({"amount": 800.0})
        with self.assertRaises(AccessError):
            self.Payout_a.create({"amount": 10.0, "state": "approved"})

    def test_minimum_payout(self):
        self.company.marketplace_min_payout_amount = 200.0
        with self.assertRaises(ValidationError):
            self._request(100.0)
        self._request(200.0)

    def test_unapproved_vendor_cannot_request(self):
        payout = (
            self.env["marketplace.payout"]
            .with_user(self.manager)
            .create({"vendor_id": self.vendor_c.id, "amount": 1.0})
        )
        with self.assertRaises(UserError):
            payout.action_request()

    def test_ledger_is_append_only(self):
        entry = self.vendor_a.ledger_ids[:1].with_user(self.manager)
        with self.assertRaises(UserError):
            entry.write({"amount": 1_000_000.0})
        with self.assertRaises(UserError):
            entry.unlink()
        adjustment = (
            self.env["marketplace.vendor.ledger"]
            .with_user(self.manager)
            .create({"vendor_id": self.vendor_a.id, "name": "Courier refund", "amount": 150.0})
        )
        self.assertEqual(adjustment.entry_type, "adjustment")
        self.vendor_a.invalidate_recordset()
        self.assertAlmostEqual(self.vendor_a.balance, 1000.0)
