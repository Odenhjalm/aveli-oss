-- Provision in the dedicated KU90 cluster as the private schema owner.
-- The operator supplies authentication through the platform's secret store.
create role ku90_reporter_read login nosuperuser nocreatedb nocreaterole noreplication nobypassrls;
grant usage on schema ku90 to ku90_reporter_read;
grant select on ku90.current_mandate to ku90_reporter_read;
grant select (id, period, subject, kind, body, seq) on ku90.record to ku90_reporter_read;
grant insert on ku90.audit to ku90_reporter_read;
