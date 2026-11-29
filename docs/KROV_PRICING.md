# Krov WorkAgent: plans and cloud costs

Three flat monthly plans per workspace. **Every plan includes every feature**; plans differ
in how many people, how much storage and how many Krov AI questions they include. Moving
data in (payroll, bank statement and shipment imports) and keeping it in sync (bank feeds,
tracking refresh, Gusto) are free. The plans live in `src/flowforge/billing/plans.py`; the
website cards (`website/index.html`) and the guide must match them.

| Plan | Price | People | Storage | Archive | Krov AI questions / month |
|---|---|---|---|---|---|
| Starter | **$199 / month** | up to 5 | 100 GB | 250 GB | 500 |
| Business | **$499 / month** | up to 25 | 500 GB | 1 TB | 2,500 |
| Enterprise | **$1,199 / month** | up to 50 | 2 TB | 5 TB | 7,500 |
| Custom | **$1,199 + $22 per person beyond 50** | 51 to 5,000 | +40 GB each | +100 GB each | +150 each |

Custom is for companies bigger than Enterprise and is priced by size: it starts from
Enterprise and adds $22 a month for each person beyond 50, a little under Enterprise's own
~$24 per person (Business is ~$20), so a bigger company pays more in total but less per
person. Examples: 100 people $2,299; 200 people $4,499; 500 people $11,099. The same formula is in
`custom_plan()` in `src/flowforge/billing/plans.py`, on Billing & plan and in the
website (`website/index.html`, `website/estimate.html`, `website/signup.html`) and the app's
sign-up (`web/src/app/signup`).

* People pick a plan on sign-up (the website passes `?plan=`); the owner changes it in
  **Billing & plan**. A plan smaller than the number of active people is refused.
* Adding or reactivating a person beyond the plan is refused with a message to upgrade.
* When the month's Krov AI questions are used up, Krov AI answers "used up for this month"
  until the 1st. Storage is shown against the plan but not enforced.
* Workspaces that existed before plans (migration `ff_billing_002`) start on Starter.
* The app still measures storage and activity, to show usage and to work out your cost and
  margin on each invoice (`cost_basis`, `profit`, `margin` on the invoice record).

## 1. What running it in the cloud costs you (per month)

A launch-size setup that serves roughly 50–150 small businesses. Prices are list prices
found in November 2026; confirm them on each provider's pricing page before you sign up.

| Item | Choice | Monthly |
|---|---|---|
| App server | DigitalOcean Droplet, 4 vCPU / 8 GB | $48.00 |
| Database | DigitalOcean Managed PostgreSQL (about 4 GB RAM, ~30 GB used) | ~$60.00 |
| Server backups | Droplet weekly backups (20% of the droplet) | $9.60 |
| Invoice and notice email | Postmark, 10,000 emails | $15.00 |
| Public address, HTTPS, protection | Cloudflare Tunnel and DNS (free plan) | $0.00 |
| Domain name | about $12 a year | ~$1.00 |
| **Fixed total** | | **~$133.60** |

Costs per customer and per payment:

| Item | Cost |
|---|---|
| Card payments (Stripe, US cards) | 2.9% + $0.30 per monthly charge |
| Live bank feeds (Plaid, per connected account) | roughly $0.25+ per account per month; quote from Plaid sales. Not charged to customers, because data sync is free. Switch `FLOWFORGE_BILL_BANK_CONNECTIONS=true` to pass it on. |
| Gusto, FedEx, UPS, USPS, DHL APIs | $0 (customers use their own carrier accounts) |

While it runs on your own computer through the tunnel, the cloud servers cost nothing;
only Stripe, email and Plaid apply.

## 2. Cost of one unit (what the app meters)

| Unit | How it is measured | Your cost | How the cost is worked out |
|---|---|---|---|
| Storage, per GB-month | every workspace's rows and files, measured daily, averaged over the month | **$2.00** | database $60 ÷ ~30 GB of usable space |
| Activity, per 1,000 actions | every signed-in request, except sign-in, imports and sync | **$0.0245** | server + backups + email + domain ($73.60) ÷ ~3,000,000 actions the server handles comfortably |
| Card processing, per invoice | one charge per month | **$0.30 + 2.9%** | Stripe |

A person working in the app all day makes roughly 200–400 actions (each screen loads a few).

## 3. What a plan leaves you

Your cost of a typical customer is a few dollars of storage and activity a month (section 2)
plus Stripe's 2.9% + $0.30. For example:

| Plan | Price | Card fee | Typical usage cost | Profit | Margin |
|---|---|---|---|---|---|
| Starter (3–5 people, 0.5 GB, 60,000 actions) | $199.00 | $6.07 | ~$2.47 | ~$190.46 | ~96% |
| Business (10–25 people, 2 GB, 250,000 actions) | $499.00 | $14.77 | ~$10.13 | ~$474.10 | ~95% |
| Enterprise (up to 50 people, 10 GB, 1.2M actions) | $1,199.00 | $35.07 | ~$49.40 | ~$1,114.53 | ~93% |

With 50 Starter customers that is $9,950 a month in bills against the fixed ~$133.60 of
servers. Heavy Krov AI use runs on your own model server, so it costs electricity, not
per-question fees; the monthly question allowance keeps it bounded.

## 4. Things to know before launch

* **Your own workspace** (`flowforge-production`) is never billed and has no limits
  (`FLOWFORGE_BILLING_EXEMPT`).
* **The first month** is charged from the day the account opened (for example, opening on
  the 21st of a 30-day month pays 10/30 of the plan).
* **Changing a price:** edit `PLANS` in `src/flowforge/billing/plans.py`, the cards in
  `website/index.html`, the "Billing & plan" topic in `src/flowforge/assistant/guide.md`
  and the pricing rule in `cloudflare/krov-ai-worker/worker.template.js` (then run
  `scripts/website/build_krov_ai_worker.py` and redeploy the Worker).
* **Cheaper file storage later:** uploaded files are stored in the database today. Moving
  files to Cloudflare R2 ($0.015 per GB-month, no download fees) would cut the cost of
  file-heavy customers. That is a future change.

## 5. How billing runs

1. Usage is recorded all month: activity as it happens, storage once a day.
2. On the **1st of each month**, every customer gets an invoice for the month before. It
   is emailed to the workspace's owners for the plan's monthly price.
   It says which card will be charged, the amount, and the date: **3 business days after
   the invoice** (weekends and US bank holidays skipped).
3. On that date the saved card is **charged automatically**. If it is declined, the owners
   get an email and the charge is retried the next business day (3 tries in total). After
   that, the owner can pay from Billing & plan.
4. Customers add a card in **Billing & plan**. They first tick that they authorize
   automatic monthly charges, then type the card on Stripe's secure page. Krov WorkAgent
   only ever stores Stripe's reference, the brand, the last 4 digits and the expiry.

Turn it on: run `.\scripts\production\Set-FlowForgeConnections.ps1 -Only Stripe` and
`-Only Email`. Until email is set up, invoices are saved in the API's mail outbox
(`/data/mail-outbox`). Until Stripe is set up, invoices stay open and are not charged.

Sources: [DigitalOcean Droplet pricing](https://www.digitalocean.com/pricing/droplets),
[DigitalOcean managed database pricing](https://www.digitalocean.com/pricing/managed-databases),
[Cloudflare R2 pricing](https://developers.cloudflare.com/r2/pricing/),
[Stripe fees overview](https://checkoutpage.com/blog/stripe-processing-fees),
[Postmark pricing](https://postmarkapp.com/pricing),
[Plaid billing](https://plaid.com/docs/account/billing/).
