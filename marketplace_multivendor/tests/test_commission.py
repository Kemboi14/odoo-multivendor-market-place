from odoo import Command, fields
from odoo.exceptions import ValidationError
from odoo.tests import tagged

from .common import MarketplaceCommon


@tagged("post_install", "-at_install", "marketplace")
class TestMarketplaceCommission(MarketplaceCommon):
    def _lines(self, order, vendor):
        return order.marketplace_vendor_line_ids.filtered(lambda vl: vl.vendor_id == vendor)

    def test_effective_commission_rate(self):
        self.assertEqual(self.vendor_a.effective_commission_rate, 15.0)
        self.assertEqual(self.vendor_b.effective_commission_rate, 10.0)
        self.company.marketplace_commission_rate = 12.0
        self.vendor_b.invalidate_recordset(["effective_commission_rate"])
        self.assertEqual(self.vendor_b.effective_commission_rate, 12.0)
        self.assertEqual(self.vendor_a.effective_commission_rate, 15.0)

    def test_commission_rate_bounds(self):
        with self.assertRaises(ValidationError):
            self.vendor_a.commission_rate = 150.0

    def test_order_split_per_vendor(self):
        order = self._create_order(
            [
                (self.product_a1, 2, 1000.0),
                (self.product_a2, 3, 333.33),
                (self.product_b1, 1, 250.0),
                (self.product_house, 1, 500.0),
            ]
        )
        self.assertFalse(order.marketplace_vendor_line_ids, "nothing before confirmation")
        self.assertEqual(
            order.order_line.mapped("marketplace_vendor_id"), self.vendor_a | self.vendor_b
        )
        order.action_confirm()

        self.assertEqual(len(order.marketplace_vendor_line_ids), 3, "house product is not split")
        line_a1, line_a2 = self._lines(order, self.vendor_a).sorted("price_subtotal", reverse=True)
        line_b1 = self._lines(order, self.vendor_b)

        self.assertEqual(line_a1.price_subtotal, 2000.0)
        self.assertEqual(line_a1.commission_rate, 15.0)
        self.assertAlmostEqual(line_a1.commission_amount, 300.0)
        self.assertAlmostEqual(line_a1.vendor_amount, 1700.0)

        # 999.99 * 15% = 149.9985 -> rounded to the currency, vendor gets the rest
        self.assertAlmostEqual(line_a2.price_subtotal, 999.99)
        self.assertAlmostEqual(line_a2.commission_amount, self.currency.round(149.9985))
        self.assertAlmostEqual(
            line_a2.vendor_amount, 999.99 - self.currency.round(149.9985), places=2
        )

        self.assertEqual(line_b1.commission_rate, 10.0)
        self.assertAlmostEqual(line_b1.commission_amount, 25.0)
        self.assertAlmostEqual(line_b1.vendor_amount, 225.0)

        # commission + vendor share always equals the line subtotal
        for vl in order.marketplace_vendor_line_ids:
            self.assertAlmostEqual(vl.commission_amount + vl.vendor_amount, vl.price_subtotal)
            self.assertEqual(vl.order_name, order.name)
            self.assertEqual(vl.customer_name, self.customer.name)

        expected_a = line_a1.vendor_amount + line_a2.vendor_amount
        self.assertAlmostEqual(self.vendor_a.balance, expected_a)
        self.assertAlmostEqual(self.vendor_b.balance, 225.0)
        self.assertAlmostEqual(self.vendor_a.total_commission, 300.0 + line_a2.commission_amount)
        self.assertEqual(self.vendor_a.vendor_line_count, 2)

    def test_rate_change_does_not_rewrite_history(self):
        order = self._give_earnings(self.vendor_b, self.product_b1, 100.0)
        self.company.marketplace_commission_rate = 50.0
        vl = order.marketplace_vendor_line_ids
        self.assertEqual(vl.commission_rate, 10.0)
        self.assertAlmostEqual(vl.vendor_amount, 90.0)

    def test_confirm_is_idempotent(self):
        order = self._give_earnings(self.vendor_a, self.product_a1, 100.0)
        order._marketplace_create_vendor_lines()
        self.assertEqual(len(order.marketplace_vendor_line_ids), 1)
        self.assertEqual(len(self.vendor_a.ledger_ids), 1)

    def test_cancel_reverses_earnings_and_reconfirm(self):
        order = self._give_earnings(self.vendor_a, self.product_a1, 100.0)
        self.assertAlmostEqual(self.vendor_a.balance, 85.0)

        order._action_cancel()
        vl = order.marketplace_vendor_line_ids
        self.assertEqual(vl.state, "cancelled")
        self.assertEqual(
            sorted(self.vendor_a.ledger_ids.mapped("entry_type")), ["earning", "reversal"]
        )
        self.vendor_a.invalidate_recordset(["balance"])
        self.assertAlmostEqual(self.vendor_a.balance, 0.0)

        order.action_draft()
        order.action_confirm()
        self.assertEqual(len(order.marketplace_vendor_line_ids), 2)
        self.assertEqual(
            sorted(order.marketplace_vendor_line_ids.mapped("state")), ["cancelled", "confirmed"]
        )
        self.vendor_a.invalidate_recordset(["balance"])
        self.assertAlmostEqual(self.vendor_a.balance, 85.0)

    def test_salesman_confirms_vendor_order(self):
        """A salesman without marketplace rights can still confirm vendor orders."""
        order = self._create_order([(self.product_b1, 4, 250.0)], user_id=self.salesman.id)
        order.with_user(self.salesman).action_confirm()
        self.assertEqual(order.sudo().marketplace_vendor_line_ids.vendor_amount, 900.0)

    def test_foreign_currency_order(self):
        """Lines keep the order currency; the ledger is in company currency."""
        foreign = self.env.ref("base.KES")
        if foreign == self.currency:
            foreign = self.env.ref("base.USD")
        foreign.active = True
        self.env["res.currency.rate"].create(
            {
                "currency_id": foreign.id,
                "company_id": self.company.id,
                "name": fields.Date.today(),
                "rate": 2.0,  # 1 company currency unit = 2 foreign units
            }
        )
        pricelist = self.env["product.pricelist"].create(
            {"name": "Foreign", "currency_id": foreign.id}
        )
        order = self._create_order([(self.product_b1, 1, 200.0)], pricelist_id=pricelist.id)
        order.action_confirm()
        vl = order.marketplace_vendor_line_ids
        self.assertEqual(vl.currency_id, foreign)
        self.assertAlmostEqual(vl.price_subtotal, 200.0)
        self.assertAlmostEqual(vl.vendor_amount, 180.0)
        self.assertAlmostEqual(vl.company_price_subtotal, 100.0)
        self.assertAlmostEqual(vl.company_vendor_amount, 90.0)
        self.assertAlmostEqual(self.vendor_b.balance, 90.0)

    def test_section_lines_ignored(self):
        order = self._create_order([(self.product_a1, 1, 10.0)])
        order.write(
            {"order_line": [Command.create({"display_type": "line_section", "name": "Crafts"})]}
        )
        order.action_confirm()
        self.assertEqual(len(order.marketplace_vendor_line_ids), 1)
