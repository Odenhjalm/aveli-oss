do $$
begin
  if exists (
    select 1
      from information_schema.columns
     where table_schema = 'app'
       and table_name = 'e2e_trace_operator_authorities'
       and column_name = 'created_by'
  )
  and not exists (
    select 1
      from information_schema.columns
     where table_schema = 'app'
       and table_name = 'e2e_trace_operator_authorities'
       and column_name = 'granted_by_user_id'
  ) then
    alter table app.e2e_trace_operator_authorities
      rename column created_by to granted_by_user_id;
  end if;
end $$;

do $$
begin
  if exists (
    select 1
      from pg_constraint con
      join pg_class cls on cls.oid = con.conrelid
      join pg_namespace n on n.oid = cls.relnamespace
     where n.nspname = 'app'
       and cls.relname = 'e2e_trace_operator_authorities'
       and con.conname = 'e2e_trace_operator_authorities_created_by_fkey'
  )
  and not exists (
    select 1
      from pg_constraint con
      join pg_class cls on cls.oid = con.conrelid
      join pg_namespace n on n.oid = cls.relnamespace
     where n.nspname = 'app'
       and cls.relname = 'e2e_trace_operator_authorities'
       and con.conname = 'e2e_trace_operator_authorities_granted_by_user_id_fkey'
  ) then
    alter table app.e2e_trace_operator_authorities
      rename constraint e2e_trace_operator_authorities_created_by_fkey
      to e2e_trace_operator_authorities_granted_by_user_id_fkey;
  end if;
end $$;

comment on column app.e2e_trace_operator_authorities.granted_by_user_id is
  'Admin app subject that granted this temporary E2E trace-operator authority.';
