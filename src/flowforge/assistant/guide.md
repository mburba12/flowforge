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
up to 20 MB each, by button or drag and drop. Uploading stores the file; to bring its data
in, click "Import" next to it:
- In any section, a spreadsheet (CSV or Excel .xlsx) can be imported as records (customers,
  vendors, products, employees, accounts and so on): choose what each row creates, match
  your columns to the fields (choose "None" for anything your file does not have, or "Same
  value for every row"), check the preview, then import. Names work for linked records (for
  example a customer's name instead of its id). Rows that cannot be created are listed with
  the reason; the rest are imported.
- Bank accounts, Payroll, Shipments and Inventory also have their own importers (bank
  statements, payroll exports, tracking numbers, stock counts), shown as "Import" there.
Files can be opened, downloaded or deleted (deleting needs the documents.manage permission).

## How everything connects (orders, stock, purchasing, accounting, reports)
Krov WorkAgent is one connected system, so nothing is typed twice:
- Sales creates a customer order (Orders): if there is enough stock it is reserved straight
  away, so Inventory shows it as no longer available.
- When a product's available stock falls to its reorder point (set on Inventory ->
  Products), or orders are waiting for more than is in stock, it appears on Bills to pay ->
  Purchase orders -> "Low stock: reorder", with how many to order. One click creates the
  purchase order for a vendor. Home shows "Products to reorder".
- Receiving a purchase order line for a product adds it to stock, and orders that were
  waiting for it are reserved automatically.
- Shipping and invoicing an order takes the stock out and posts the revenue, the
  receivable and the cost of goods to the books (Accounting).
- Home's figures and Reports are worked out from the live records and refresh while open.
- Every one of these steps is recorded in the Audit trail.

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
Where: Bills to pay (/modules/ap). "Low stock: reorder" at the top lists products to buy
and creates a purchase order for them in one click. Add vendors; create purchase orders
(a line can be for a stocked product, so receiving it adds to stock) and submit them for
approval; approve; receive the goods ("Receive remaining"); record the vendor invoice
("Invoice this PO" or "Record vendor invoice"), which is matched to the PO and receipt;
post it to the ledger; record the payment. "Aging" shows what you owe by how overdue it
is, and "Reconcile AP to ledger" checks the payables account agrees with open bills.

## Invoices & payments (accounts receivable)
Where: Invoices & payments (/modules/ar). Add customers (with credit limits); create
sales orders (stock is reserved automatically when available); "Ship and invoice" creates the invoice and reduces stock;
"Record receipt" applies a customer payment. "Aging" shows what customers owe by age.

## Orders
Where: Orders (/modules/orders). Sales orders from creation to shipment and invoice:
new sales order (its stock is reserved straight away when there is enough), ship and
invoice (posts revenue and cost of goods to the books), and the order list with status.
Orders waiting for stock are reserved automatically when purchased stock is received.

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
and cost-of-goods accounts, and an optional reorder point and reorder quantity: when
available stock falls to the reorder point the product shows on Bills to pay -> Low stock:
reorder) and Warehouses & locations. "Adjust stock" records a quantity
in (+) or out (−) with a unit cost and can post the value to the ledger using the posting
context at the top (ledger, period, offset account).

## Importing stock counts from CSV
Where: Inventory → Stock → Import stock counts (CSV). Columns: sku, quantity, warehouse,
and optionally location, unit_cost, name, price. Choose CSV files from your computer or
"Use CSVs in Inventory files". A preview marks SKUs and warehouses that don't exist yet;
"Create the missing ones" is ticked for you, and the inventory and cost-of-goods accounts
for new products can be left on "None - choose for me". Choose whether the numbers are
counted stock (on hand is set to that number) or additions (added to on hand). The value is
posted to the ledger when a posting context is chosen at the top; otherwise only the stock
changes.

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
Where: Billing & plan (/modules/plan). Monthly plans, each with every feature:
- Starter: $199 a month. Up to 5 people, 100 GB storage, 250 GB archive, 500 Krov AI
  questions a month.
- Business: $499 a month. Up to 25 people, 500 GB storage, 1 TB archive, 2,500 Krov AI
  questions a month.
- Enterprise: $1,199 a month. Up to 50 people, 2 TB storage, 5 TB archive, 7,500 Krov AI
  questions a month.
- Custom, for more than 50 people, priced by the size of the company: $1,199 for the first
  50 people plus $22 a month for each person beyond that (for example 100 people: $2,299;
  200 people: $4,499). Each extra person also adds 40 GB storage, 100 GB archive and 150
  Krov AI questions a month. The website's estimate page (Pricing -> "Estimate your price")
  works out the right plan and price for your company, and Billing & plan has a calculator.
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
Where: Audit trail (/modules/audit). Every change anyone makes anywhere in Krov WorkAgent
is recorded: who, when, what was done, to which record, with details. It shows the latest
100, newest first, and updates by itself while open; search finds changes by person,
action, record type or record. Automatic steps are recorded too (stock reserved, low stock,
goods received into stock, revenue posted). "Export all changes" downloads the complete
history with full details as a spreadsheet. Failed sign-ins and failed signatures are
recorded. Audit records cannot be edited or deleted.

## 21 CFR Part 11 mode (FDA electronic records)
Where: Settings → Compliance: 21 CFR Part 11 (owners, with your password). Optional and
off by default. When on: every create, change and delete is recorded with old and new
values, user, server time and reason; history is sealed in a tamper-evident chain
("Check now" on the Audit trail verifies it); approve, post, close, release and similar
actions ask for an electronic signature (your password, plus the authenticator code if
you use one) recording printed name, time and meaning. Your organisation still needs its
own procedures, validation and an FDA certification letter.

## Document control (controlled documents, ISO 13485)
Where: sidebar → Quality → Document control. For SOPs, work instructions, policies,
forms, specifications, device files (medical device file, design and development file,
risk management file, labeling/IFU, process validation), external documents (standards,
supplier documents) and quality records FDA can inspect under the QMSR (internal audit
reports, management reviews, supplier audits).
- New document: pick the type; it is numbered by the type's prefix (SOP-0001) and starts
  as draft version 1.0. Attach files (PDF, Word...) to the draft.
- Lifecycle: Draft → In review → Approved → Effective → Superseded (or Obsolete). Only a
  draft can be edited; once in review its text is locked.
- Send for review: choose reviewers (optional) and at least one approver, and a due date.
  Reviewers decide first, then approvers. The author cannot approve their own work.
- Every decision is electronically signed (your password, plus authenticator code):
  accept a review, approve, ask for changes (needs a comment), release, make obsolete,
  and "I have read and understood". The signature shows printed name, date/time and
  meaning, and is tied to the exact text approved.
- When the last approval is signed the version becomes effective (or on its planned
  effective date; "Release now" makes it effective early). The previous version becomes
  superseded and is marked "not for use".
- New revision: "Start a new revision" (minor 1.0→1.1 or major 1.0→2.0) with the reason
  for change; text and files are copied. "What changed" shows the redline (added lines
  green, removed lines red) against the previous version.
- Change orders (DCO-0001): bundle draft revisions of several documents, give the reason
  and impact, and route them for approval together.
- Training: on a document, "Require training for…" a person or a role. Each time a new
  version becomes effective, everyone required gets a read-and-understood task (My work);
  overdue training shows on the Training tab.
- Periodic review: each type sets how often (e.g. every 24 months); "Record periodic
  review" (no change, or start a revision). Due reviews show on the counts and filter.
- Links: link a document to other documents or any record (product, CAPA, complaint).
- Search: by number, title, category or words in the text; filter by type and status.
- Make obsolete: signed, with a reason; the document and its history are kept for the
  type's retention period (default 15 years). Nothing is deleted.
- Export complete record: a full copy (every version's text, files, reviews, signatures,
  training and audit trail) for an inspector.
- Permissions: doccontrol.read (view, review, own training), doccontrol.write (draft and
  route), doccontrol.approve (approve, release, retire, certify imports), doccontrol.setup
  (document types, imports).
- Two-person rule without exceptions: nobody approves or certifies their own work, owners
  included.
- Import an existing QMS: tab "Import existing QMS" → download the manifest template (one
  row per revision: number, title, type, version, status effective/superseded/obsolete/
  draft, effective date, approved by, approved date, reason, files). "Check manifest"
  lists problems without writing anything; "Import" creates the documents with their whole
  history (old approvals are shown as "approved in previous system by … on …"). Upload the
  files named in the manifest, then a second person with doccontrol.approve certifies the
  import (signed) after comparing it with the old system. Until then the documents are
  locked; an uncertified import can be cancelled. Afterwards revise them as usual; letter
  revisions continue (C → D), numbered ones continue (3.0 → 3.1 or 4.0).
Your organisation still needs its own procedures, software validation (FDA's risk-based
Computer Software Assurance) and training on them.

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
