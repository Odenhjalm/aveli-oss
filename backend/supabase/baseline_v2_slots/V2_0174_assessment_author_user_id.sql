do $$
begin
  if exists (
    select 1
      from information_schema.columns
     where table_schema = 'app'
       and table_name = 'assessments'
       and column_name = 'created_by'
  )
  and not exists (
    select 1
      from information_schema.columns
     where table_schema = 'app'
       and table_name = 'assessments'
       and column_name = 'author_user_id'
  ) then
    alter table app.assessments
      rename column created_by to author_user_id;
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
       and cls.relname = 'assessments'
       and con.conname = 'assessments_created_by_fkey'
  )
  and not exists (
    select 1
      from pg_constraint con
      join pg_class cls on cls.oid = con.conrelid
      join pg_namespace n on n.oid = cls.relnamespace
     where n.nspname = 'app'
       and cls.relname = 'assessments'
       and con.conname = 'assessments_author_user_id_fkey'
  ) then
    alter table app.assessments
      rename constraint assessments_created_by_fkey
      to assessments_author_user_id_fkey;
  end if;
end $$;
