ALTER TABLE app.special_offer_stripe_price_mappings
  DROP CONSTRAINT special_offer_stripe_price_mappings_offer_state_price_key;
ALTER TABLE app.special_offer_stripe_price_mappings
  ADD CONSTRAINT special_offer_price_mappings_state_terms_price_key
  UNIQUE NULLS NOT DISTINCT
  (special_offer_id, state_hash, price_amount_cents, price_currency, commerce_terms_hash);
