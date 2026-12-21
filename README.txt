# Warranty Tracker

IT asset warranty monitoring and reporting
with Snipe-IT integration.

## Features

- HP warranty lookup
- Lenovo warranty lookup
- Dell warranty lookup
- Zebra warranty lookup
- SQLite database
- MySQL and MariaDB integration
- Inventory synchronization
- Weekly warranty reports
- Monthly Excel reports
- Manual email reporting
- Desktop management interface
- Query history and error management

## Release status

Community release candidate.

A clean Windows installation test is required
before production use.

## Requirements

- Windows
- Python 3.12
- Google Chrome
- PowerShell
- MariaDB
- PHP
- Snipe-IT
- SMTP configured in Snipe-IT

## Installation

Use a clean Windows test machine first.

Expected installation paths:

    C:\WarrantyTracker
    C:\xampp\htdocs\snipe-it
    C:\xampp\php\php.exe

Review all paths before starting automation.

### Python environment

    cd C:\WarrantyTracker
    py -3.12 -m venv venv
    .\venv\Scripts\python.exe -m pip install -r requirements.txt
    $env:PLAYWRIGHT_BROWSERS_PATH = "$PWD\browsers"
    .\venv\Scripts\python.exe -m playwright install chromium

### MySQL configuration

    Copy-Item config.example.json config.json

Edit config.json with your database information.

Create separate least-privilege reader and writer
accounts. Do not use the database root account.

### SQLite initialization

    .\venv\Scripts\python.exe setup_database.py

The generated database contains no production
inventory or warranty records.

### Secure credentials

    powershell.exe -NoProfile -File .\setup_credentials.ps1

The Windows account running scheduled tasks must
be able to decrypt its saved credentials.

### Snipe-IT integration

Review and install the files in snipe-it-integration.

Back up Snipe-IT and its database before installing
the PHP files, MariaDB warranty columns or triggers.

Database grants and Snipe-IT UI integration must
be reviewed for your installed version.

Add to the Snipe-IT environment configuration:

    WARRANTY_REPORT_RECIPIENT=
    WARRANTY_REPORT_DIR=C:/WarrantyTracker/reports

Refresh Laravel configuration after making changes.

### First synchronization

After validating all configuration and permissions:

    powershell.exe -NoProfile -File .\auto_sync.ps1

### Desktop application

    .\venv\Scripts\python.exe warranty_app.py

### Weekly baseline

After the initial successful inventory sync:

    .\venv\Scripts\python.exe weekly_assets.py --init

Configure Windows scheduled tasks for your own
account and reporting schedule.

### Build executable

    .\venv\Scripts\python.exe -m pip install -r requirements-build.txt
    .\venv\Scripts\python.exe -m PyInstaller WarrantyTracker.spec

The executable still requires the external runtime
files and configured working environment.

## Privacy

Never commit production inventory, device identifiers,
credential files, actual environment files, logs,
Excel reports, browser profiles or database files.

Use warranty queries only for authorized devices
and permitted vendor website interactions.

## License

A distribution license must be selected by the
copyright holder before public distribution.


Additional installation guides:
- snipe-it-integration/VIEW-INSTALL.txt
- TASK-SCHEDULER.txt
