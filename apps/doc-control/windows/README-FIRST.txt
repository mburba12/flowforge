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
   work; closing it stops the program. The first start takes a few minutes: it sets up
   an evaluation workspace with 50 example documents (SOPs, work instructions, forms).
2. No account is needed. On the start page, choose who you are:
     Alex Morgan - owner and document author
     Quinn Rivera - QA approver
   Every approval needs the other person (nobody approves their own work) and an
   electronic signature. In this evaluation copy the signature dialog shows the
   person's password. To switch person, choose Log out.
3. Try it: open a document, start a revision or a change order as Alex, then log out
   and approve it as Quinn. Document control > Import existing QMS loads more documents
   with all their revisions.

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

The evaluation copy shows its passwords on the screen, so anybody at this computer can
act as either person. That is right for trying the program, not for real quality
records: in production every person has their own account and private password
(21 CFR 11.100, 11.300).

This sample is provided for evaluation. Your organisation remains responsible for its
procedures, its validation for its intended use and its records.
