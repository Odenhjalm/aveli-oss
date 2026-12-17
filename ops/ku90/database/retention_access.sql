create role ku90_retention login nosuperuser nocreatedb nocreaterole noreplication nobypassrls;
grant usage on schema ku90 to ku90_retention;
grant select (id, delete_on, kind), update (delete_on), delete on ku90.record to ku90_retention;
grant select (id, review_on) on ku90.hold to ku90_retention;
grant select (at), delete on ku90.audit, ku90.backup to ku90_retention;
grant select (at), insert, delete on ku90.erasure to ku90_retention;
grant select, insert, update on ku90.last_sweep to ku90_retention;
