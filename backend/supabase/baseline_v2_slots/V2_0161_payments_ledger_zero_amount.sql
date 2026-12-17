alter table app.payments
  drop constraint payments_amount_positive_check;

alter table app.payments
  add constraint payments_amount_positive_check
  check (amount_cents >= 0);
