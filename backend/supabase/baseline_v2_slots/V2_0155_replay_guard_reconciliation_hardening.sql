create or replace function app.guard_canonical_gathering_replay_update()
returns trigger
language plpgsql
set search_path = pg_catalog, app
as $$
begin
  if old.id is distinct from new.id
     or old.gathering_id is distinct from new.gathering_id
     or old.recording_id is distinct from new.recording_id
     or old.completed_recording_version is distinct from new.completed_recording_version
     or old.recording_artifact_id is distinct from new.recording_artifact_id
     or old.media_id is distinct from new.media_id
     or old.creation_envelope_id is distinct from new.creation_envelope_id
     or old.created_event_id is distinct from new.created_event_id
     or old.request_id is distinct from new.request_id
     or old.request_fingerprint is distinct from new.request_fingerprint
     or old.policy_version is distinct from new.policy_version
  then
    raise exception 'canonical Replay identity, policy, and source lineage are immutable';
  end if;

  if old.last_proven_entity_state is distinct from new.last_proven_entity_state
  then
    raise exception 'last_proven_entity_state is guard-maintained and never caller-writable';
  end if;

  if old.entity_state = 'deleted' then
    raise exception 'deleted Replay tombstone is terminal';
  end if;

  if new.authority_version <> old.authority_version + 1 then
    raise exception 'canonical Replay authority_version must increase by exactly one';
  end if;

  if new.entity_state <> old.entity_state and not (
    (old.entity_state = 'hidden' and new.entity_state in (
      'published', 'archived', 'removed', 'reconciliation_required'
    ))
    or (old.entity_state = 'published' and new.entity_state in (
      'hidden', 'archived', 'reconciliation_required'
    ))
    or (old.entity_state = 'archived' and new.entity_state in (
      'hidden', 'removed', 'reconciliation_required'
    ))
    or (old.entity_state = 'removed' and new.entity_state in (
      'hidden', 'deleted', 'reconciliation_required'
    ))
    or (old.entity_state = 'reconciliation_required' and new.entity_state in (
      old.last_proven_entity_state
    ))
  ) then
    raise exception 'illegal canonical Replay lifecycle transition: % -> %',
      old.entity_state, new.entity_state;
  end if;

  if new.entity_state in ('hidden', 'published', 'archived', 'removed') then
    new.last_proven_entity_state := new.entity_state;
  end if;

  if new.entity_state = 'published' and new.published_at is null then
    new.published_at := clock_timestamp();
  elsif new.entity_state = 'archived' and new.archived_at is null then
    new.archived_at := clock_timestamp();
  elsif new.entity_state = 'removed' and new.removed_at is null then
    new.removed_at := clock_timestamp();
  elsif new.entity_state = 'reconciliation_required' then
    new.reconciliation_required_at := clock_timestamp();
  elsif new.entity_state = 'deleted' and new.deleted_at is null then
    new.deleted_at := clock_timestamp();
  end if;

  new.updated_at := clock_timestamp();
  return new;
end;
$$;
