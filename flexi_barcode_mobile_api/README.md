# Flexi Barcode Mobile API

Odoo 20 Community. Depends on `flexi_barcode_core` and `flexi_barcode_license`.

Authenticated routes are under `/flexi_barcode/v1/`. The contract is `docs/api.md`. Token storage, expiry, revocation, and rotation are described in `docs/security.md`.

A scan records a lookup. It does not post a stock move, change a price, or create an invoice. Client company, price, and quantity values are ignored. A warehouse is accepted only when it belongs to the token's company.
