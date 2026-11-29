KROV DOCUMENT CONTROL - READ FIRST
==================================

What it is
----------
Controlled documents for a regulated manufacturer (ISO 13485:2016, FDA QMSR 21 CFR 820,
21 CFR Part 11): numbered SOPs, work instructions and forms with revisions, review and
approval with electronic signatures, change orders, read-and-understood training,
periodic review, retirement with retention, audit trail, and import of an existing QMS.

Everything runs on this computer. Nothing is sent over the internet and nothing is
reachable from other computers. No other software is needed.

Requirements
------------
Windows 10 or 11 (64-bit), about 1 GB of free disk space. No administrator rights needed.

Getting started
---------------
1. Finish this installer. "Krov Document Control" starts and opens your browser.
   (Later: Start menu > Krov Document Control.) Keep its small window open while you
   work; closing it stops the program. The first start takes about a minute.
2. Choose "Create an account" to make your company workspace. You become the Owner.
3. Settings > Users: add at least one more person with the Approver role. Every approval
   needs a second person (nobody approves their own work) and an electronic signature
   (password re-entered).
4. Document control > Import existing QMS: load your current documents with all their
   revisions, or start new documents in Documents > New document.

Validation (ISO 13485 4.1.6, 21 CFR 11.10(a))
---------------------------------------------
Start menu > Krov Document Control > "Run validation (KDC-SVP-001)" runs the automated
test cases IQ-01 to OQ-16 against this installation in a separate test workspace and
saves the evidence report in Documents\Krov Document Control Validation. The plan and
protocol for the manual execution and sign-off is in the Start menu as well
("Validation plan and protocol (PDF)").

Windows SmartScreen
-------------------
This installer is not code-signed yet. If Windows shows "Windows protected your PC",
choose "More info" and then "Run anyway".

Your data
---------
Stored in %LOCALAPPDATA%\KrovDocumentControl (database, logs and config.json with the
random passwords created on first start). Back up this folder while the program is
stopped. Uninstalling the program keeps your data.

Included open-source software: Python, PostgreSQL, Node.js (licenses in the "licenses"
folder of the installation).

This sample is provided for evaluation. Your organisation remains responsible for its
procedures, its validation for its intended use and its records.
