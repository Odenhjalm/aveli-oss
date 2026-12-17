alter table app.orders
  drop constraint orders_amount_positive_check;

alter table app.orders
  add constraint orders_amount_positive_check
  check (coalesce(
    amount_cents > 0
    or (
      amount_cents = 0
      and order_type::text = 'special_offer'
      and metadata #> '{special_offer_composition,format_version}' = '2'::jsonb
      and metadata #>> '{special_offer_composition,authority_generation}' =
        'teacher_special_offer_all_members_owned_course_credit_v2'
      and metadata #>> '{special_offer_composition,purchase_authority}' =
        'TEACHER-SPECIAL-OFFER-ALL-MEMBERS-OWNED-COURSE-CREDIT-AMENDMENT-2026-09-12-v1'
      and metadata #>> '{special_offer_composition,buyer_user_id}' = user_id::text
      and metadata #>> '{special_offer_composition,special_offer_id}' = special_offer_id::text
      and metadata #> '{special_offer_composition,total_amount_minor}' = '0'::jsonb
      and metadata #>> '{special_offer_composition,currency}' = currency
      and metadata #>> '{special_offer_composition,price_quote,buyer_user_id}' = user_id::text
      and metadata #>> '{special_offer_composition,price_quote,special_offer_id}' = special_offer_id::text
      and metadata #>> '{special_offer_composition,price_quote,currency}' = currency
      and metadata #> '{special_offer_composition,price_quote,payable_amount_cents}' = '0'::jsonb
      and metadata #> '{special_offer_composition,price_quote,all_courses_owned}' = 'false'::jsonb
      and metadata #>> '{special_offer_composition,price_quote,quote_id}' ~ '^[0-9a-f]{64}$'
      and jsonb_typeof(metadata #> '{special_offer_composition,price_quote,package_amount_cents}') = 'number'
      and jsonb_typeof(metadata #> '{special_offer_composition,price_quote,deduction_amount_cents}') = 'number'
      and jsonb_typeof(metadata #> '{special_offer_composition,price_quote,small_balance_credit_amount_cents}') = 'number'
      and metadata #>> '{special_offer_composition,price_quote,package_amount_cents}' ~ '^[1-9][0-9]*$'
      and metadata #>> '{special_offer_composition,price_quote,deduction_amount_cents}' ~ '^(0|[1-9][0-9]*)$'
      and metadata #>> '{special_offer_composition,price_quote,small_balance_credit_amount_cents}' ~ '^(0|[1-9][0-9]*)$'
      and (metadata #>> '{special_offer_composition,price_quote,deduction_amount_cents}')::numeric
        + (metadata #>> '{special_offer_composition,price_quote,small_balance_credit_amount_cents}')::numeric > 0
      and (metadata #>> '{special_offer_composition,price_quote,package_amount_cents}')::numeric
        - (metadata #>> '{special_offer_composition,price_quote,deduction_amount_cents}')::numeric
        - (metadata #>> '{special_offer_composition,price_quote,small_balance_credit_amount_cents}')::numeric = 0
      and (
        metadata #> '{special_offer_composition,price_quote,small_balance_credit_amount_cents}' = '0'::jsonb
        or (currency = 'sek'
          and jsonb_typeof(metadata #> '{special_offer_composition,price_quote,provider_minimum_charge_amount_cents}') = 'number'
          and metadata #>> '{special_offer_composition,price_quote,provider_minimum_charge_amount_cents}' ~ '^[1-9][0-9]*$'
          and (metadata #>> '{special_offer_composition,price_quote,small_balance_credit_amount_cents}')::numeric
            < (metadata #>> '{special_offer_composition,price_quote,provider_minimum_charge_amount_cents}')::numeric
          and (metadata #>> '{special_offer_composition,price_quote,small_balance_credit_amount_cents}')::numeric < 300)
      )
    ), false
  ));
