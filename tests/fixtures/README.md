Sanitized public listing samples captured on 2026-10-22:

- `modanisa_uae_listing.html`: https://www.modanisa.com/en/flash-deals-12.list —
  three product cards after selecting UAE shipping (country 22, USD).
- `modanisa_tr_listing.html`: https://www.modanisa.com/outlet-12.list — one
  full-price card with a conditional basket promotion, after selecting Turkey
  shipping (country 1, TRY).
- `levelshoes_listing.html`: https://www.levelshoes.com/women/shoes — two
  full-price products from `__NEXT_DATA__`. Tests alter these prices explicitly
  to exercise discounts; the captured products did not have a discount.

Only product, market and pagination fields are retained. Session information,
tracking scripts, account configuration and decorative assets are removed.
