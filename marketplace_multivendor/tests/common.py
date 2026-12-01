from odoo import Command
from odoo.tests import TransactionCase, new_test_user


class MarketplaceCommon(TransactionCase):
    """Two approved portal vendors (A with a 15% custom rate, B on the 10%
    company default), a pending vendor, a manager, a salesman and a customer."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.env.company
        cls.company.marketplace_commission_rate = 10.0
        cls.company.marketplace_min_payout_amount = 0.0
        cls.currency = cls.company.currency_id

        cls.manager = new_test_user(
            cls.env,
            login="mkt_manager",
            groups="base.group_user,sales_team.group_sale_manager,"
            "marketplace_multivendor.group_marketplace_manager",
        )
        cls.salesman = new_test_user(
            cls.env, login="mkt_salesman", groups="base.group_user,sales_team.group_sale_salesman"
        )
        cls.user_a = new_test_user(cls.env, login="mkt_vendor_a", groups="base.group_portal")
        cls.user_b = new_test_user(cls.env, login="mkt_vendor_b", groups="base.group_portal")
        cls.user_c = new_test_user(cls.env, login="mkt_vendor_c", groups="base.group_portal")

        Vendor = cls.env["marketplace.vendor"].with_user(cls.manager)
        cls.vendor_a = Vendor.create(
            {
                "name": "Vendor A Crafts",
                "partner_id": cls.user_a.partner_id.id,
                "user_id": cls.user_a.id,
                "commission_override": True,
                "commission_rate": 15.0,
                "payout_method": "mpesa",
                "mpesa_phone": "+254700000001",
            }
        )
        cls.vendor_b = Vendor.create(
            {
                "name": "Vendor B Spices",
                "partner_id": cls.user_b.partner_id.id,
                "user_id": cls.user_b.id,
                "payout_method": "bank",
                "bank_name": "Equity Bank",
                "bank_account_number": "SECRET-ACC-998877",
            }
        )
        cls.vendor_c = Vendor.create(
            {
                "name": "Vendor C Pending",
                "partner_id": cls.user_c.partner_id.id,
                "user_id": cls.user_c.id,
                "payout_method": "mpesa",
                "mpesa_phone": "+254700000003",
            }
        )
        (cls.vendor_a | cls.vendor_b | cls.vendor_c).action_submit()
        (cls.vendor_a | cls.vendor_b).action_approve()

        Product = cls.env["product.template"]
        common = {"type": "consu", "sale_ok": True, "taxes_id": [Command.clear()]}
        cls.product_a1 = Product.create(
            dict(
                common,
                name="A Beaded Necklace",
                list_price=1000.0,
                marketplace_vendor_id=cls.vendor_a.id,
                is_published=True,
            )
        )
        cls.product_a2 = Product.create(
            dict(
                common,
                name="A Kiondo Basket",
                list_price=333.33,
                marketplace_vendor_id=cls.vendor_a.id,
                is_published=True,
            )
        )
        cls.product_b1 = Product.create(
            dict(
                common,
                name="B Pilau Masala",
                list_price=250.0,
                marketplace_vendor_id=cls.vendor_b.id,
                is_published=True,
            )
        )
        cls.product_b_hidden = Product.create(
            dict(
                common,
                name="B Secret Draft Product",
                list_price=99.0,
                marketplace_vendor_id=cls.vendor_b.id,
                is_published=False,
            )
        )
        cls.product_house = Product.create(
            dict(common, name="House Gift Card", list_price=500.0, is_published=True)
        )
        # explicit pricelist in company currency: other installed data (e.g. a
        # KES demo pricelist) must not change the order currency under test
        cls.pricelist = cls.env["product.pricelist"].create(
            {"name": "Marketplace Test", "currency_id": cls.currency.id, "sequence": 1}
        )
        cls.customer = cls.env["res.partner"].create(
            {"name": "Kiprotich Customer", "city": "Nakuru", "email": "kip@example.com"}
        )

    @classmethod
    def _create_order(cls, lines, **vals):
        """lines: iterable of (product_template, qty, price_unit)."""
        return cls.env["sale.order"].create(
            dict(
                {
                    "partner_id": cls.customer.id,
                    "pricelist_id": cls.pricelist.id,
                    "order_line": [
                        Command.create(
                            {
                                "product_id": tmpl.product_variant_id.id,
                                "product_uom_qty": qty,
                                "price_unit": price,
                                "tax_id": [Command.clear()],
                            }
                        )
                        for tmpl, qty, price in lines
                    ],
                },
                **vals,
            )
        )

    @classmethod
    def _give_earnings(cls, vendor, product, amount):
        """Confirm an order giving `vendor` some earnings; returns the order."""
        order = cls._create_order([(product, 1, amount)])
        order.action_confirm()
        return order
