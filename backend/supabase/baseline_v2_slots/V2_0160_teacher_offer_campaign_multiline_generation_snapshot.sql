alter table app.teacher_offer_campaign_content_generations
  drop constraint teacher_offer_campaign_content_generations_source_shape_check,
  add constraint teacher_offer_campaign_content_generations_source_shape_check
    check (
      (
        input_schema_version = 'teacher_offer_campaign_occurrence_sequence_input_v1'
        and package_description_source_kind = 'selected_package_description_binding'
        and package_description_generation_id is not null
        and package_description_input_hash is not null
        and package_description_binding_event_id is null
        and package_description_moderation_event_id is null
        and direct_product_description_moderation_event_id is null
      )
      or (
        input_schema_version = 'teacher_offer_campaign_occurrence_sequence_input_v2'
        and package_description_text_snapshot is not null
        and char_length(btrim(package_description_text_snapshot)) between 1 and 4000
        and left(package_description_text_snapshot, 1) <> chr(10)
        and right(package_description_text_snapshot, 1) <> chr(10)
        and strpos(
          package_description_text_snapshot,
          chr(10) || chr(10) || chr(10)
        ) = 0
        and replace(
          package_description_text_snapshot,
          chr(10) || chr(10),
          ''
        ) !~ '[[:cntrl:]]'
        and strpos(package_description_text_snapshot, chr(8232)) = 0
        and strpos(package_description_text_snapshot, chr(8233)) = 0
        and package_description_text_hash = encode(
          sha256(convert_to(package_description_text_snapshot, 'UTF8')),
          'hex'
        )
        and (
          (
            package_description_source_kind = 'selected_package_description_binding'
            and package_description_generation_id is not null
            and package_description_input_hash is not null
            and package_description_binding_event_id is not null
            and package_description_moderation_event_id is not null
            and direct_product_description_moderation_event_id is null
          )
          or (
            package_description_source_kind = 'direct_product_description'
            and package_description_generation_id is null
            and package_description_input_hash is null
            and package_description_binding_event_id is null
            and package_description_moderation_event_id is null
            and direct_product_description_moderation_event_id is not null
          )
        )
      )
    );
