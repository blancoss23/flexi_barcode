# Flexi Barcode License (customer)

Install on **customer** Odoo databases. The subscription register lives in
FlexiWare CRM (`https://crm.flexiware.tech` → اشتراكات Barcode). Do not
put a vendor register module on the customer database.

## Setup

1. Create the subscription in CRM and copy the license key.
2. Install `flexi_barcode_license` (depends on `flexi_barcode_core`).
3. Settings → Flexi Barcode License:
   - Vendor URL: `https://crm.flexiware.tech`
   - License key: paste from CRM
   - Click **Check subscription now**

## Enforcement

- Daily cron calls `POST /api/v1/barcode/subscription/check`.
- When state is not `active`, create/write/unlink on `flexi.barcode.*` models raise a renewal error.
- Device limit from CRM is enforced when a device is registered or reactivated. `0` means no cap.
- If the vendor cannot be reached, the last known state is kept.

The public contract matches Flexi HR, with `device_limit` in place of `employee_limit`.
