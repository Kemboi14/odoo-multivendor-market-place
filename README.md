# Odoo Multi-Vendor Marketplace

[![CI](https://github.com/Kemboi14/odoo-multivendor-market-place/actions/workflows/ci.yml/badge.svg)](https://github.com/Kemboi14/odoo-multivendor-market-place/actions/workflows/ci.yml)
![Odoo 17.0](https://img.shields.io/badge/Odoo-17.0%20Community-714B67)
![License: LGPL-3](https://img.shields.io/badge/license-LGPL--3-blue)

`marketplace_multivendor` turns an Odoo 17 eCommerce shop into a multi-vendor
marketplace. Vendors apply from the website, get approved, sell their own
products, and see their sales, commissions, earnings and payouts in the portal.
Marketplace managers approve vendors and payouts from the backend.

It has Kenya-friendly defaults (M-Pesa payouts, KES demo pricelist,
`+254` phone formats), but nothing is hard-coded. It works with any currency
and country.

| | |
|---|---|
| **Odoo version** | 17.0 Community (also runs on Enterprise) |
| **Module version** | `17.0.1.0.0` |
| **Technical name** | `marketplace_multivendor` |
| **Depends on** | `account`, `mail`, `portal`, `sale`, `website`, `website_sale` |
| **License** | LGPL-3 |

## Features

### Vendors
- **Vendor model** (`marketplace.vendor`) linked to a contact (`res.partner`)
  and a portal (or internal) user.
- **Approval workflow:** *Draft → Pending Approval → Approved / Rejected*,
  with chatter and activity tracking.
- When a vendor is approved, its user automatically gets the
  *Marketplace Vendor* group. The group is removed when the vendor is
  rejected or reset.
- A **Grant Portal Access** button creates a portal user for the vendor
  contact.
- **Payout details:** M-Pesa (phone and registered name), bank transfer
  (bank, branch, account name and number, SWIFT), or free-form instructions.
- **Commission:** uses the company default from Settings, or a custom
  per-vendor rate (0–100%).

### Products
- Every `product.template` has a **Marketplace Vendor** field. Products
  without a vendor are sold by the marketplace itself (house products).
- Vendors can create, edit and delete only their own products. They can read
  house products, their own products and any published product, but not
  other vendors' unpublished drafts.
- The product page shows **"Sold by <vendor>"** with a link to the vendor
  shop.

### Orders, commissions and earnings
- When a sale order is confirmed (in the backend or through eCommerce
  checkout), each vendor line becomes a **vendor order line**
  (`marketplace.vendor.order.line`). The line freezes the quantity, untaxed
  subtotal, commission rate, commission amount and vendor share.
- `commission = round(subtotal × rate / 100)` in the order currency. The
  vendor gets `subtotal − commission`, so the two always add up to the
  subtotal exactly.
- Later changes to a vendor's commission rate do not affect lines that were
  already confirmed.
- **Earnings ledger** (`marketplace.vendor.ledger`): an append-only record in
  the company currency. Orders in other currencies are converted at the order
  date.
  - Earnings are credited when an order is confirmed.
  - Cancelling an order adds a reversal entry.
  - A paid payout adds a debit entry.
  - Managers can add manual adjustments. Ledger entries cannot be edited or
    deleted.
- **Balance** is the sum of ledger entries. **Available balance** is the
  balance minus payouts that are requested or approved.
- Sale orders show a **Vendor Lines** smart button and a vendor column on
  order lines. The backend also has pivot and graph reports per vendor and
  month.

### Payouts
- `marketplace.payout`: *Draft → Requested → Approved → Paid*, plus
  *Rejected* and *Cancelled*.
- Vendors request payouts from the portal. A request cannot be more than the
  available balance, and a minimum payout amount can be set.
- Managers approve the payout, which freezes the M-Pesa number or bank
  account it will be paid to. They then mark it **paid** with a payment
  reference such as the M-Pesa transaction code, which debits the ledger.
- Vendors can cancel their own requests until a manager approves them.

### Website and portal
- `/marketplace/vendors`: public directory of approved, published vendors.
  There is also a *Vendors* entry in the website menu.
- `/marketplace/vendor/<slug>`: public vendor shop page with the vendor's
  published products and website prices.
- `/marketplace/register`: vendor application form for logged-in users. It
  validates the form and creates a vendor in *Pending Approval*.
- Portal pages for vendors (also linked from `/my`):
  - `/my/vendor`: dashboard with total sales, commission, balance and
    available balance.
  - `/my/vendor/orders`: the vendor's order lines, with the customer and
    delivery city for fulfilment.
  - `/my/vendor/earnings`: ledger, payout history and a payout request form.
  - `/my/vendor/products`: list, create and edit own products (name, price,
    description, image, published).

## Security model

| Group | Can do |
|---|---|
| **Marketplace Vendor** | Read and edit their **own** vendor profile, but only the description, logo and payout details. Commission, status and linked user are manager-only. Read **own** vendor lines and ledger entries. Create, request and cancel **own** payouts. Create and edit **own** products. |
| **Marketplace Manager** | Everything: approve and reject vendors, approve and pay payouts, add ledger adjustments, set commissions. |
| Salesperson | Can confirm orders that contain vendor products (vendor lines are created by the system), and can read vendor lines. Has no access to the ledger or payouts. |

- Every model has `ir.model.access.csv` entries and record rules, including
  multi-company global rules. Isolation between vendors comes from record
  rules (`vendor_id.user_id = user.id`), so portal controllers run with the
  vendor's own rights and do not use `sudo()`.
- Code runs as superuser only in a few narrow places, each documented in
  the code:
  - creating vendor lines and ledger entries when an order is confirmed;
  - creating the vendor application, with whitelisted fields, bound to the
    current user;
  - public shop pages, which only render public fields of approved,
    published vendors;
  - a portal product edit, which happens only after the write access check
    has passed as the vendor.
- Vendors are website-published records, and Odoo serves published records'
  fields through `/web/content`. Private fields (contact details, M-Pesa and
  bank details, rejection reason) are therefore restricted to the
  marketplace groups. The tests check that they cannot be downloaded
  anonymously.
- Vendors get read-only access to taxes, units of measure and product
  categories, which Odoo needs when creating products.

## Installation

1. Clone this repository next to your other custom addons:
   ```bash
   git clone https://github.com/Kemboi14/odoo-multivendor-market-place.git /opt/odoo/custom/marketplace
   ```
2. Add the repository root (the folder that contains `marketplace_multivendor/`)
   to your `addons_path`:
   ```ini
   [options]
   addons_path = /opt/odoo/odoo/addons,/opt/odoo/odoo/odoo/addons,/opt/odoo/custom/marketplace
   ```
3. Restart Odoo, enable developer mode, go to **Apps → Update Apps List**,
   then search for **Multi-Vendor Marketplace** and install it. From the
   command line:
   ```bash
   ./odoo-bin -c odoo.conf -d mydb -i marketplace_multivendor
   ```

## Configuration

1. **Settings → Marketplace**: set the **Default Commission** (default 10%)
   and an optional **Minimum Payout**. These are stored per company.
2. **Users**: the administrator is a *Marketplace Manager* by default. Give
   the group to other staff who approve vendors and payouts. Vendor users get
   the *Marketplace Vendor* group automatically when their vendor is approved.
3. **Selling in KES**: either use a company whose currency is KES (for
   example with the Kenyan localisation `l10n_ke`), or activate KES and offer
   a KES pricelist on the website. The demo data does the latter.
4. Optionally, edit the **Vendors** website menu entry or add
   `/marketplace/register` to your footer.

## Demo data

Installing with demo data creates:
- two approved vendors:
  - *Nairobi Crafts*: M-Pesa payouts, 12.5% custom commission, portal login
    `vendor.nairobi` / `vendor.nairobi`;
  - *Mombasa Spice Traders*: Equity Bank payouts, company default
    commission, portal login `vendor.mombasa` / `vendor.mombasa`;
- one vendor pending approval: *Kisumu Fresh Produce*;
- Kenyan products such as Maasai beaded necklaces, kiondo baskets, pilau
  masala and AA coffee;
- an active KES pricelist;
- a confirmed KES order split between both vendors;
- a requested payout.

## Running the tests

The tests use `TransactionCase` and `HttpCase` and cover:
- **commission maths**: rounding, custom and default rates, unchanged
  history after a rate change, cancel and re-confirm, foreign-currency
  conversion, section lines;
- **record-rule isolation** between two vendors: profile, lines, ledger,
  payouts, products, and privilege escalation attempts;
- **the payout flow**: request, approve and pay; balance checks; reject and
  cancel; minimum amount; append-only ledger;
- **website and portal pages**: directory, shop, registration, portal
  isolation, payout requests, product editing, no leak through
  `/web/content`.

```bash
./odoo-bin -c odoo.conf -d test_marketplace -i marketplace_multivendor \
    --test-enable --test-tags /marketplace_multivendor --stop-after-init
```

GitHub Actions runs `ruff`, an XML lint and the full Odoo 17.0 test suite
against a PostgreSQL service on every push and pull request.

## Known limitations / roadmap

- Earnings are credited when the order is **confirmed**, not when it is
  delivered or paid. If you need a holding period, approve payouts only after
  delivery.
- Payouts are recorded but not sent automatically. There is no M-Pesa B2C
  (Daraja) API integration yet, so the manager records the M-Pesa or bank
  reference by hand.
- Vendor lines are not linked to stock pickings. Vendors fulfil orders using
  the order reference and delivery city shown in the portal.
- Product variants and attributes are managed from the backend only. The
  portal product form covers simple products.

## License

LGPL-3. See [LICENSE](LICENSE).
