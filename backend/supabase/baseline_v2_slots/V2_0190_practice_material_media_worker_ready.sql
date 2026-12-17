do $practice_material_media_worker_ready$
declare
  v_source text;
  v_before constant text := $before$v_asset.media_type = 'document'::app.media_type
          and v_asset.purpose::text in ('lesson_media', 'lesson_exercise_media', 'teacher_identity_media')
          and v_playback_format = 'pdf'$before$;
  v_after constant text := $after$v_asset.media_type = 'document'::app.media_type
          and v_asset.purpose::text in ('lesson_media', 'lesson_exercise_media', 'teacher_identity_media', 'practice_material')
          and v_playback_format = 'pdf'$after$;
begin
  select pg_get_functiondef(
    'app.canonical_worker_transition_media_asset(uuid,app.media_state,text,text,text,timestamptz,text,timestamptz)'::regprocedure
  ) into v_source;

  if (length(v_source) - length(replace(v_source, v_before, ''))) <> length(v_before)
     or position(v_after in v_source) <> 0 then
    raise exception 'practice material worker readiness requires the exact unmodified predecessor document branch';
  end if;

  execute replace(v_source, v_before, v_after);
end $practice_material_media_worker_ready$;
