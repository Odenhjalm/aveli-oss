import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/core/observability/lesson_editor_observability.dart';

void main() {
  setUp(AveliObservability.resetForTesting);

  test('correlates typing into a document replacement chain', () {
    emitLessonEditorTrace(
      eventName: 'lesson_document_editor.replace_target_text',
      phase: 'lifecycle',
      owner: 'lesson_document_editor',
      data: _baseData(
        additional: const <String, Object?>{
          'incomingTextLength': 17,
          'selectionStartOffset': 17,
          'selectionEndOffset': 17,
        },
      ),
    );
    emitLessonEditorTrace(
      eventName: 'lesson_document_editor.apply_document.applied',
      phase: 'document_apply',
      owner: 'lesson_document_editor',
      data: _baseData(
        additional: const <String, Object?>{
          'previousRevision': 0,
          'nextRevision': 1,
        },
      ),
    );

    final chain = _lastChain(finalEffect: 'Document Replacement');

    expect(chain['root_cause'], 'User Action');
    expect(chain['final_effect'], 'Document Replacement');
    expect(chain['confidence'], 'High');
    expect(chain['editor_session_id'], 'lesson_trace_test:1');
    expect(chain['lesson_id'], 'lesson_trace_test');
    expect(
      chain['intermediate_causes'] as List<Object?>,
      everyElement(isNot(contains('.'))),
    );
    expect(
      chain['evidence_event_ids'],
      contains('lesson_document_editor:replace_target_text'),
    );
  });

  test('correlates formatting into a document replacement chain', () {
    emitLessonEditorTrace(
      eventName: 'lesson_document_editor.formatting_action_requested',
      phase: 'lifecycle',
      owner: 'lesson_document_editor',
      data: _baseData(
        additional: const <String, Object?>{
          'formatAction': 'inline_mark',
          'mark': 'bold',
          'selectionStartOffset': 0,
          'selectionEndOffset': 6,
        },
      ),
    );
    emitLessonEditorTrace(
      eventName: 'lesson_document_editor.apply_document.applied',
      phase: 'document_apply',
      owner: 'lesson_document_editor',
      data: _baseData(
        additional: const <String, Object?>{
          'previousRevision': 1,
          'nextRevision': 2,
        },
      ),
    );

    final chain = _lastChain(finalEffect: 'Document Replacement');

    expect(chain['root_cause'], 'User Action');
    expect(
      chain['final_event_id'],
      'lesson_document_editor:apply_document:applied',
    );
    expect(
      chain['evidence_event_ids'],
      contains('lesson_document_editor:formatting_action_requested'),
    );
  });

  test('correlates save acknowledgement into a save completed chain', () {
    emitLessonEditorTrace(
      eventName: 'course_editor.save.requested',
      phase: 'save_lifecycle',
      owner: 'course_editor_screen',
      data: _baseData(additional: const <String, Object?>{'trigger': 'manual'}),
    );
    emitLessonEditorApiTrace(
      eventName: 'lesson_editor.network.lesson_content_save.completed',
      phase: 'network_complete',
      owner: 'studio_repository',
      data: const <String, Object?>{
        'endpoint_category': 'lesson_content_save',
        'target_type': 'lesson',
        'target_id': 'lesson_trace_test',
        'elapsed_ms': 18,
        'status_code': 200,
        'status_class': '2xx',
      },
    );
    emitLessonEditorTrace(
      eventName: 'course_editor.save.acknowledge_completed',
      phase: 'save_lifecycle',
      owner: 'course_editor_screen',
      data: _baseData(
        additional: const <String, Object?>{
          'acknowledged': true,
          'backend_document_applied': true,
        },
      ),
    );

    final chain = _lastChain(finalEffect: 'Save Completed');

    expect(chain['root_cause'], 'User Action');
    expect(chain['final_effect'], 'Save Completed');
    expect(chain['confidence'], 'High');
    expect(chain['intermediate_causes'], contains('Network Response'));
  });

  test('save acknowledgement does not imply document replacement', () {
    emitLessonEditorTrace(
      eventName: 'course_editor.save.acknowledge_started',
      phase: 'save_lifecycle',
      owner: 'course_editor_screen',
      data: _baseData(
        additional: const <String, Object?>{'backend_document_applied': true},
      ),
    );
    emitLessonEditorTrace(
      eventName: 'lesson_document_editor.acknowledge_save.equivalent_persisted',
      phase: 'save_acknowledge',
      owner: 'lesson_document_editor',
      data: _baseData(
        additional: const <String, Object?>{
          'acknowledgementStatus': 'equivalentPersisted',
          'activeDraftSynchronized': false,
          'activeSynchronizationSkipped': true,
        },
      ),
    );

    expect(_chains(finalEffect: 'Document Replacement'), isEmpty);
  });

  test('navigation owns controller disposal after save acknowledgement', () {
    emitLessonEditorTrace(
      eventName: 'lesson_document_editor.acknowledge_save.equivalent_persisted',
      phase: 'save_acknowledge',
      owner: 'lesson_document_editor',
      data: _baseData(
        additional: const <String, Object?>{
          'acknowledgementStatus': 'equivalentPersisted',
          'activeDraftSynchronized': false,
        },
      ),
    );
    emitLessonEditorTrace(
      eventName: 'lesson_document_editor.dispose',
      phase: 'dispose',
      owner: 'lesson_document_editor',
      data: _baseData(),
    );
    emitLessonEditorTrace(
      eventName: 'lesson_document_editor.text_controller_dispose',
      phase: 'controller_lifecycle',
      owner: 'lesson_document_editor',
      data: _baseData(
        additional: const <String, Object?>{
          'controlKey': 'node_0',
          'selectedFocusTargetId': 'node_0',
          'selectionIsValid': true,
          'selectionStartOffset': 4,
          'selectionEndOffset': 4,
        },
      ),
    );

    final chain = _lastChain(finalEffect: 'Cursor Loss');

    expect(chain['root_cause'], 'Navigation');
  });

  test('correlates lesson switch rehydration into an editor reset chain', () {
    emitLessonEditorTrace(
      eventName: 'course_editor.selected_lesson_change',
      phase: 'selection_change',
      owner: 'course_editor_screen',
      data: const <String, Object?>{
        'previousLessonId': 'lesson_old',
        'nextLessonId': 'lesson_trace_test',
        'selectedLessonId': 'lesson_trace_test',
      },
    );
    emitLessonEditorTrace(
      eventName: 'course_editor.finish_lesson_document_boot.applied',
      phase: 'editor_boot',
      owner: 'course_editor_screen',
      data: _baseData(additional: const <String, Object?>{'requestId': 2}),
    );
    emitLessonEditorTrace(
      eventName: 'lesson_document_editor.start_new_session.applied',
      phase: 'session_reset',
      owner: 'lesson_document_editor',
      data: _baseData(
        additional: const <String, Object?>{
          'reason': 'same_lesson_rehydration',
          'dirtyCleared': false,
        },
      ),
    );

    final chain = _lastChain(finalEffect: 'Editor Reset');

    expect(chain['root_cause'], 'Lesson Switch');
    expect(chain['final_effect'], 'Editor Reset');
    expect(chain['confidence'], 'High');
    expect(chain['intermediate_causes'], contains('Rehydration'));
  });

  test('correlates explicit reload into an editor reset chain', () {
    emitLessonEditorTrace(
      eventName: 'course_editor.explicit_reload_requested',
      phase: 'editor_boot',
      owner: 'course_editor_screen',
      data: _baseData(
        additional: const <String, Object?>{
          'reason': 'reload_selected_lesson_document',
        },
      ),
    );
    emitLessonEditorTrace(
      eventName: 'course_editor.finish_lesson_document_boot.applied',
      phase: 'editor_boot',
      owner: 'course_editor_screen',
      data: _baseData(
        additional: const <String, Object?>{
          'explicitReload': true,
          'sessionId': 'lesson_trace_test:1',
        },
      ),
    );
    emitLessonEditorTrace(
      eventName: 'lesson_document_editor.start_new_session.applied',
      phase: 'session_reset',
      owner: 'lesson_document_editor',
      data: _baseData(
        additional: const <String, Object?>{'sessionId': 'lesson_trace_test:2'},
      ),
    );

    final chain = _lastChain(finalEffect: 'Editor Reset');

    expect(chain['root_cause'], 'Explicit Reload');
    expect(chain['root_event_id'], 'course_editor:explicit_reload_requested');
    expect(chain['final_effect'], 'Editor Reset');
    expect(chain['confidence'], 'High');
    expect(chain['intermediate_causes'], contains('Rehydration'));
  });

  test('classifies auth-session scoped provider churn as session change', () {
    emitLessonEditorTrace(
      eventName: 'lesson_editor.provider.created',
      phase: 'provider_lifecycle',
      owner: 'studioRepositoryProvider',
      data: const <String, Object?>{
        'provider_id': 'studioRepositoryProvider',
        'dependency_category': 'auth_session_scope',
        'lessonId': 'lesson_trace_test',
        'sessionId': 'lesson_trace_test:1',
      },
    );
    emitLessonEditorTrace(
      eventName: 'course_editor.build',
      phase: 'widget_build',
      owner: 'course_editor_screen',
      data: _baseData(),
    );

    final chain = _lastChain(finalEffect: 'Rebuild Only');

    expect(chain['root_cause'], 'Session Change');
    expect(chain['final_effect'], 'Rebuild Only');
    expect(chain['confidence'], 'High');
  });

  test('correlates media refresh without reset into a no-impact chain', () {
    emitLessonEditorTrace(
      eventName: 'course_editor.lesson_media_refresh.completed',
      phase: 'media_update',
      owner: 'course_editor_screen',
      data: _baseData(
        additional: const <String, Object?>{
          'elapsed_ms': 24,
          'mediaCount': 2,
          'session_reset_as_consequence': false,
        },
      ),
    );

    final chain = _lastChain(finalEffect: 'No User Impact');

    expect(chain['root_cause'], 'Media Refresh');
    expect(chain['final_effect'], 'No User Impact');
    expect(chain['confidence'], 'High');
  });

  test('does not correlate ordinary same-lesson transitions into reset', () {
    emitLessonEditorTrace(
      eventName: 'course_editor.lesson_title_change_observed',
      phase: 'text_editing',
      owner: 'course_editor_screen',
      data: _baseData(),
    );
    emitLessonEditorTrace(
      eventName: 'lesson_document_editor.replace_target_text',
      phase: 'text_editing',
      owner: 'lesson_document_editor',
      data: _baseData(
        additional: const <String, Object?>{
          'incomingTextLength': 24,
          'selectionStartOffset': 24,
          'selectionEndOffset': 24,
        },
      ),
    );
    emitLessonEditorTrace(
      eventName: 'lesson_document_editor.apply_document.applied',
      phase: 'document_apply',
      owner: 'lesson_document_editor',
      data: _baseData(
        additional: const <String, Object?>{
          'previousRevision': 1,
          'nextRevision': 2,
        },
      ),
    );
    emitLessonEditorTrace(
      eventName: 'lesson_document_editor.focus_change',
      phase: 'focus_lifecycle',
      owner: 'lesson_document_editor',
      data: _baseData(
        additional: const <String, Object?>{
          'hasFocus': true,
          'focusTargetId': 'lesson_document_editor_node_0',
          'selectionStartOffset': 4,
          'selectionEndOffset': 4,
        },
      ),
    );
    emitLessonEditorTrace(
      eventName: 'lesson_document_editor.formatting_action_requested',
      phase: 'text_editing',
      owner: 'lesson_document_editor',
      data: _baseData(
        additional: const <String, Object?>{
          'formatAction': 'inline_mark',
          'mark': 'bold',
          'selectionStartOffset': 0,
          'selectionEndOffset': 6,
        },
      ),
    );
    emitLessonEditorTrace(
      eventName: 'lesson_document_editor.apply_document.applied',
      phase: 'document_apply',
      owner: 'lesson_document_editor',
      data: _baseData(
        additional: const <String, Object?>{
          'previousRevision': 2,
          'nextRevision': 3,
        },
      ),
    );
    emitLessonEditorTrace(
      eventName: 'lesson_document_editor.acknowledge_save.equivalent_persisted',
      phase: 'save_acknowledge',
      owner: 'lesson_document_editor',
      data: _baseData(
        additional: const <String, Object?>{
          'acknowledgementStatus': 'equivalentPersisted',
          'activeDraftSynchronized': false,
          'activeSynchronizationSkipped': true,
        },
      ),
    );
    emitLessonEditorTrace(
      eventName: 'course_editor.lesson_media_refresh.completed',
      phase: 'media_update',
      owner: 'course_editor_screen',
      data: _baseData(
        additional: const <String, Object?>{
          'elapsed_ms': 21,
          'mediaCount': 2,
          'session_reset_as_consequence': false,
        },
      ),
    );
    emitLessonEditorTrace(
      eventName: 'course_editor.upload_queue_update_observed',
      phase: 'provider_lifecycle',
      owner: 'course_editor_screen',
      data: _baseData(
        additional: const <String, Object?>{
          'selected_lesson_job_count': 1,
          'session_reset_as_consequence': false,
        },
      ),
    );
    emitLessonEditorTrace(
      eventName: 'lesson_editor.provider.created',
      phase: 'provider_lifecycle',
      owner: 'studioRepositoryProvider',
      data: _baseData(
        additional: const <String, Object?>{
          'provider_id': 'studioRepositoryProvider',
        },
      ),
    );
    emitLessonEditorTrace(
      eventName: 'course_editor.lesson_editor_host.build',
      phase: 'widget_build',
      owner: 'course_editor_screen',
      data: _baseData(),
    );
    emitLessonEditorTrace(
      eventName: 'course_editor.finish_lesson_document_boot.applied',
      phase: 'editor_boot',
      owner: 'course_editor_screen',
      data: _baseData(
        additional: const <String, Object?>{
          'explicitReload': false,
          'requestId': 5,
        },
      ),
    );

    expect(_chains(finalEffect: 'Editor Reset'), isEmpty);
  });
}

Map<String, Object?> _baseData({
  Map<String, Object?> additional = const <String, Object?>{},
}) {
  return <String, Object?>{
    'sessionId': 'lesson_trace_test:1',
    'sessionLessonId': 'lesson_trace_test',
    'widgetLessonId': 'lesson_trace_test',
    'lessonId': 'lesson_trace_test',
    'revision': 1,
    'dirty': true,
    ...additional,
  };
}

Map<String, Object?> _lastChain({required String finalEffect}) {
  final chains = _chains(finalEffect: finalEffect);
  expect(chains, isNotEmpty);
  return chains.last;
}

List<Map<String, Object?>> _chains({required String finalEffect}) {
  return AveliObservability.eventsSnapshot(
        category: ObservabilityCategory.editor,
      )
      .where(
        (event) =>
            event['event_name'] == 'lesson_editor.causal_chain.completed',
      )
      .map((event) => Map<String, Object?>.from(event['data']! as Map))
      .where((data) => data['final_effect'] == finalEffect)
      .toList(growable: false);
}
