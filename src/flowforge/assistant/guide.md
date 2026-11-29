# Krov WorkAgent guide (Krov AI knowledge)

Each "##" section is one topic. "Where" gives the place in the app; links like
/modules/banking open that section. Keep sections short and accurate: Krov AI answers
from them.

## What Krov WorkAgent is
Krov WorkAgent is one app that runs a small or mid-size business: bank accounts, bills to
pay, customer invoices and payments, accounting (general ledger), taxes, sales orders,
customers and deals, shipments, inventory, purchasing, employees and payroll, files, and
an audit trail. Every plan includes every feature; plans are a flat monthly price and differ
in how many people, how much storage and how many Krov AI questions they include. Moving
data in and keeping it in sync are free.

## Signing up and signing in
Where: the sign-in page (/login). Anyone can create an account with "Create an account": your business name,
your name, email and a password of 12 or more characters. Sign in with your email and
password. If your email belongs to more than one company workspace, a "Workspace" list
appears under the password: pick the company and sign in again. To switch companies, log
out (top right) and sign in choosing the other workspace. Forgot your password? Use
"Forgot your password?" on the sign-in page; a reset link is emailed to you.

## Two-step sign-in (authenticator app)
Where: Settings → Security (/modules/settings). Owners, and anyone who manages users or
billing, must use two-step sign-in. Install an authenticator app on your phone (Google
Authenticator, Microsoft Authenticator, Authy, 1Password or similar), scan the QR code
shown in Settings → Security, and type the 6-digit code to confirm. Save the recovery
codes somewhere safe: each works once if you lose your phone. After that, sign-in asks for
the current 6-digit code from the app. Each workspace you own is set up separately.

## The Home page
Where: Home (/modules/dashboard). Shows a setup checklist, quick actions (import a bank
statement, upload a bill, new sales order, run payroll, track a package, record a
payment), key figures (cash in the bank, customers owe you, bills to pay, packages on the
way, payroll waiting on you, journals to approve or post), latest bank activity and
shipments on the way. Any part can be hidden in Settings → Customize your screen.

## Customize your screen (show or hide sections)
Where: Settings → Customize your screen. Tick or untick any sidebar section or Home page
part to show or hide it for you. Hidden sections keep working and their data is kept;
show them again any time. Settings is always shown.

## Files and uploads
Where: the "📎 Files" button at the top of every section, and Files (/modules/documents)
for everything in one list. Upload PDFs, images, spreadsheets, CSV, OFX/QFX and documents
up to 20 MB each, by button or drag and drop. Uploading only stores a file. In Bank
accounts, Payroll, Shipments and Inventory, CSV or statement files show an "Import" button
next to them: click it to bring the file's data in through that section's importer (you
see a preview first). Files can be opened, downloaded or deleted (deleting needs the
documents.manage permission).

## Bank accounts
Where: Bank accounts (/modules/banking). See balances and transactions from all your
banks. Three ways to get them in: "Connect a bank" (live feed through Plaid, when your
server has it switched on), "Import a statement" (CSV, OFX or QFX downloaded from any
bank's website — works with every bank), or "Try with demo data". Search transactions by
description. Importing the same statement twice never creates duplicates.

## Importing a bank statement
Where: Bank accounts → Import a statement. On your bank's website download the account
activity as CSV, OFX or QFX (often under Download or Export). Choose the file, pick the
account it belongs to or "A new account…" and give it a name, then Import. Formats from
Chase, Bank of America, Wells Fargo (no header row), Capital One and most other banks are
recognised. For a credit card export where purchases show as positive numbers (for
example American Express), tick "This is a credit card". A statement already uploaded to
Bank accounts → Files can be imported with its "Import" button.

## Bills to pay (accounts payable)
Where: Bills to pay (/modules/ap). Add vendors; create purchase orders and submit them for
approval; approve; receive the goods ("Receive remaining"); record the vendor invoice
("Invoice this PO" or "Record vendor invoice"), which is matched to the PO and receipt;
post it to the ledger; record the payment. "Aging" shows what you owe by how overdue it
is, and "Reconcile AP to ledger" checks the payables account agrees with open bills.

## Invoices & payments (accounts receivable)
Where: Invoices & payments (/modules/ar). Add customers (with credit limits); create
sales orders; reserve stock; "Ship and invoice" creates the invoice and reduces stock;
"Record receipt" applies a customer payment. "Aging" shows what customers owe by age.

## Orders
Where: Orders (/modules/orders). Sales orders from creation to shipment and invoice:
new sales order, reserve stock, ship and invoice, and the order list with status.

## Customers & deals (CRM)
Where: Customers & deals (/modules/crm). Leads, contacts, opportunities and activities for
your sales pipeline. Customers you invoice are managed in Invoices & payments.

## Shipments and package tracking
Where: Shipments (/modules/shipping). Paste any FedEx, UPS, USPS or DHL tracking number
and press Track; the carrier is recognised automatically. All packages show in one list
with live status (label created, in transit, out for delivery, delivered, needs
attention). Add many at once from a CSV with a "Tracking number" column (optional
"Carrier" and "Reference"). For live tracking, connect your carrier accounts with
"Connect a carrier".

## Inventory
Where: Inventory (/modules/inventory). Tabs: Stock (on hand and reserved per product,
warehouse and location), Products (SKU, name, unit, sales price, standard cost, inventory
and cost-of-goods accounts) and Warehouses & locations. "Adjust stock" records a quantity
in (+) or out (−) with a unit cost and can post the value to the ledger using the posting
context at the top (ledger, period, offset account).

## Importing stock counts from CSV
Where: Inventory → Stock → Import stock counts (CSV). Columns: sku, quantity, warehouse,
and optionally location, unit_cost, name, price. Choose CSV files from your computer or
"Use CSVs in Inventory files". A preview marks SKUs and warehouses that don't exist yet;
tick "Create the missing ones" and choose the inventory and cost-of-goods accounts for new
products. Choose whether the numbers are counted stock (on hand is set to that number) or
additions (added to on hand). Optionally post the value to the ledger.

## Purchasing & warehouse
Where: Purchasing & warehouse (/modules/commerce). Quotes, purchase and receiving
documents and warehouse operations beyond the everyday Inventory screen.

## Accounting (general ledger)
Where: Accounting (/modules/finance). Tabs: Journals, Periods, Trial balance, Ledgers &
accounts. Set up a ledger with a base currency, a chart of accounts (asset, liability,
equity, revenue, expense; normal balance debit or credit), a fiscal calendar and
accounting periods. Create a journal entry whose debits equal credits, approve it, then
post it. Close a period to stop postings into it; reopen if needed. The trial balance
shows debits, credits and net by account.

## Approvals and two-person approval
Where: Approvals (/modules/approvals) and Settings → Roles & permissions. Journals,
purchase orders, payroll runs and tax returns are approved before they are posted or paid.
"Require a second approver" makes someone other than the creator approve. Owners can
always approve their own work; to let another person do so, open Settings → Users, select
the person and use "Let them approve their own work".

## Taxes
Where: Taxes (/modules/tax). Jurisdictions and versioned tax rules (all US states plus
federal are preloaded), a calculator for a payroll worker, liabilities created from a
posted payroll run, tax returns (create, approve), remit the payment and post it, and
reconcile the tax payable account to the ledger.

## Employees
Where: Employees (/modules/workforce). Everyone you pay: personal details, hire date,
pay rates, tax settings and bank accounts.

## Payroll
Where: Payroll (/modules/payroll). Set up pay groups (frequency) and pay periods, add
workers with pay type and rate, then create a payroll run for a period. Enter hours,
overtime, bonus and deductions, "Calculate" gross to net (employee and employer taxes,
pre- and post-tax deductions), approve, post to the ledger, and record payment. Tax
liabilities from a posted run flow to Taxes.

## Moving payroll from another provider
Where: Payroll → Move from another provider. Bring employees, pay rates, tax settings
and this year's totals over from ADP, Gusto, Paychex, QuickBooks and other providers.
Choose your provider, follow "Where to find it" to download its export, upload the CSV,
check the preview, and import. Gusto can also be connected directly by signing in to
Gusto. A Krov WorkAgent template CSV can be downloaded there. Nothing changes at your old
provider; cancel it after your first Krov WorkAgent payroll.

## Billing & plan (what it costs)
Where: Billing & plan (/modules/plan). Three monthly plans, each with every feature:
- Starter: $199 a month. Up to 5 people, 100 GB storage, 250 GB archive, 500 Krov AI
  questions a month.
- Business: $499 a month. Up to 25 people, 500 GB storage, 1 TB archive, 2,500 Krov AI
  questions a month.
- Enterprise: $999 a month. Up to 50 people, 2 TB storage, 5 TB archive, 7,500 Krov AI
  questions a month. Dedicated servers from $3,499 a month by arrangement.
No contracts or setup fees; moving your data in and syncing banks, payroll and carriers are
free. You pick a plan when you sign up and the owner can change it any time on Billing &
plan; the invoice on the 1st charges the plan you are on then (the first month only from the
day the account opened). The page shows what your plan includes and what you have used.
Adding more people than your plan includes is refused until you move to a larger plan; when
the month's Krov AI questions are used up, Krov AI pauses until the 1st. On the 1st an
invoice is emailed to the account's email, and the card on file is charged 3 business days
later. You can pay early with "Pay now", and add or remove the card there.

## Users, roles and permissions
Where: Settings → Users and Roles & permissions (/modules/settings). Create or invite
users with an initial password (12+ characters) and a role. Built-in roles include Owner,
Manager, Approver, Clerk and Viewer; create custom roles and tick exactly which
permissions they have. Deactivate a person to block sign-in immediately. Every operation
checks the person's permissions.

## Audit trail
Where: Audit trail (/modules/audit). Shows the latest 100 consequential changes (who,
what, when), newest first. "Export all changes" downloads the complete history as a file.
Failed sign-ins and failed signatures are recorded. Audit records cannot be edited or
deleted.

## 21 CFR Part 11 mode (FDA electronic records)
Where: Settings → Compliance: 21 CFR Part 11 (owners, with your password). Optional and
off by default. When on: every create, change and delete is recorded with old and new
values, user, server time and reason; history is sealed in a tamper-evident chain
("Check now" on the Audit trail verifies it); approve, post, close, release and similar
actions ask for an electronic signature (your password, plus the authenticator code if
you use one) recording printed name, time and meaning. Your organisation still needs its
own procedures, validation and an FDA certification letter.

## Connections (banks, payroll, carriers)
Where: Settings → Connections. Shows what is connected: banks (Plaid live feeds or
statement imports), payroll provider moves (file or Gusto), shipping carriers (FedEx, UPS,
USPS, DHL) and files. Each links to the section where you set it up.

## Security and privacy
Every company's data is kept separate by the database itself (row-level security), so one
company can never see another's. Passwords are hashed; bank, payroll and carrier
credentials and uploaded files are encrypted; backups are encrypted. Sign-ins use
two-step verification for owners, and signing out or changing your password ends all
sessions.

## Reports
Where: Reports (/modules/reports). Financial and operational reports, such as trial
balance and aging, built from your posted data.

## More tools
Where: the "More tools" group at the bottom of the sidebar. Specialist areas: Close,
budgets & assets; Reconciliation; Reports; Subscriptions & projects; Payroll filings &
adjustments; HR & talent; Manufacturing & quality; Contacts & master data; Entities;
Approvals; Work queue; Knowledge & copilot; Operations runs; Integrations; Governance &
controls; Audit trail; Support. Each lists its operations as forms; record fields offer a
drop-down of your records.

## Support
Where: Support (/modules/support). Open a support ticket and follow its replies.

## Krov AI (this assistant)
Krov AI answers questions about using Krov WorkAgent and, inside the app, about your own
company's data. It is a navigator: it explains and points you to the right screen, and it
never changes anything. It only sees what your own permissions allow, and in the app it
runs on your company's own server, so your data is not sent to an outside AI service.
Answers can be wrong; check important figures in the screen it links to.

## Demo company
On the website, "Try the demo" opens a private fake company with a year of sample
activity: bank transactions, customers and invoices, vendors and bills, products and
stock, employees and payroll runs, taxes and shipments. Everything works, including Krov
AI. Nothing is real, nothing is emailed or charged, and the demo is deleted automatically
after 24 hours; a banner at the top says how long is left. Coming back in the same browser
opens the same demo company. Things that would reach real people, money or outside
services are switched off in a demo: emails, card payments, real bank connections, Gusto,
carrier accounts, adding people, and password or two-step settings. Click "Get your own
account" in the banner (or Sign up on the website) to start your own company.
