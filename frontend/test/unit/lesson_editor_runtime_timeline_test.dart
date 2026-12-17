import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/core/observability/lesson_editor_observability.dart';
import 'package:aveli/core/observability/lesson_editor_runtime_timeline.dart';

void main() {
  setUp(() {
    LessonEditorRuntimeTimelineCollector.resetForTesting();
    AveliObservability.resetForTesting();
  });

  tearDown(() {
    LessonEditorRuntimeTimelineCollector.resetForTesting();
    AveliObservability.resetForTesting();
  });

  test(
    'starts once, records existing source references, and summarizes once',
    () {
      final collector = LessonEditorRuntimeTimelineCollector(
        emitDetailedDiagnostic: true,
      );

      collector.start(
        timelineSessionId: 'course:course-a|target:lesson-a|reset:1',
        lessonId: 'lesson-a',
        courseId: 'course-a',
      );
      collector.start(
        timelineSessionId: 'course:course-a|target:lesson-a|reset:1',
        lessonId: 'lesson-a',
        courseId: 'course-a',
      );

      emitLessonEditorTrace(
        eventName: 'lesson_document_editor.replace_target_text',
        phase: 'lifecycle',
        owner: 'lesson_document_editor',
        data: _baseData(),
      );
      emitLessonEditorTrace(
        eventName: 'lesson_document_editor.apply_document.applied',
        phase: 'document_apply',
        owner: 'lesson_document_editor',
        data: _baseData(additional: const <String, Object?>{'nextRevision': 1}),
      );

      expect(collector.entries, hasLength(3));
      expect(
        collector.entries.take(2).map((entry) => entry.sourceEventName),
        <String>[
          'lesson_document_editor.replace_target_text',
          'lesson_document_editor.apply_document.applied',
        ],
      );
      expect(
        collector.entries.take(2).map((entry) => entry.sourceEventSequence),
        orderedEquals(<int>[1, 2]),
      );
      expect(
        collector.entries.first.normalizedCategory,
        LessonEditorRuntimeTimelineCategory.userInteraction,
      );
      expect(
        collector.entries[1].normalizedCategory,
        LessonEditorRuntimeTimelineCategory.documentState,
      );
      expect(
        collector.entries.last.normalizedCategory,
        LessonEditorRuntimeTimelineCategory.causalSummary,
      );

      collector.stop(reason: 'test_stop');
      collector.stop(reason: 'second_stop');

      final summaries = _events(lessonEditorRuntimeTimelineSummaryEvent);
      expect(summaries, hasLength(1));
      final data = _data(summaries.single);
      expect(
        data['timeline_session_id'],
        'course:course-a|target:lesson-a|reset:1',
      );
      expect(data['timeline_entries_observed'], 3);
      expect(data['timeline_entries_retained'], 3);
      expect(data['timeline_entries_dropped'], 0);
      expect(data['interaction_count'], 1);
      expect(data['content_safety_passed'], isTrue);
      expect(data['diagnostic_timeline'], isA<List<Object?>>());
    },
  );

  test(
    'session change closes the prior timeline and isolates new evidence',
    () {
      final collector = LessonEditorRuntimeTimelineCollector();

      collector.start(
        timelineSessionId: 'course:course-a|target:lesson-a|reset:1',
        lessonId: 'lesson-a',
        courseId: 'course-a',
      );
      emitLessonEditorTrace(
        eventName: 'course_editor.lesson_editor_host.build',
        phase: 'widget_build',
        owner: 'course_editor_screen',
        data: _baseData(),
      );

      collector.start(
        timelineSessionId: 'course:course-a|target:lesson-b|reset:2',
        lessonId: 'lesson-b',
        courseId: 'course-a',
      );

      expect(_events(lessonEditorRuntimeTimelineSummaryEvent), hasLength(1));
      expect(collector.entries, isEmpty);

      emitLessonEditorTrace(
        eventName: 'lesson_document_editor.replace_target_text',
        phase: 'lifecycle',
        owner: 'lesson_document_editor',
        data: _baseData(
          additional: const <String, Object?>{'lessonId': 'lesson-a'},
        ),
      );
      emitLessonEditorTrace(
        eventName: 'lesson_document_editor.replace_target_text',
        phase: 'lifecycle',
        owner: 'lesson_document_editor',
        data: _baseData(
          additional: const <String, Object?>{'lessonId': 'lesson-b'},
        ),
      );

      expect(collector.entries, hasLength(1));
      expect(collector.entries.single.lessonId, 'lesson-b');
    },
  );

  test('derives network save and media spans from existing evidence only', () {
    final collector = LessonEditorRuntimeTimelineCollector();
    collector.start(
      timelineSessionId: 'course:course-a|target:lesson-a|reset:1',
      lessonId: 'lesson-a',
      courseId: 'course-a',
    );

    final networkTrace = AveliObservability.traceContext(
      correlationId: 'corr-content-read',
    );
    emitLessonEditorApiTrace(
      eventName: 'lesson_editor.network.lesson_content_read.started',
      phase: 'network_start',
      owner: 'studio_repository',
      trace: networkTrace,
      data: const <String, Object?>{
        'endpoint_category': 'lesson_content_read',
        'target_type': 'lesson',
        'target_id': 'lesson-a',
      },
    );
    emitLessonEditorApiTrace(
      eventName: 'lesson_editor.network.lesson_content_read.completed',
      phase: 'network_complete',
      owner: 'studio_repository',
      trace: networkTrace,
      data: const <String, Object?>{
        'endpoint_category': 'lesson_content_read',
        'target_type': 'lesson',
        'target_id': 'lesson-a',
        'elapsed_ms': 12,
        'status_code': 200,
        'status_class': '2xx',
      },
    );
    emitLessonEditorTrace(
      eventName: 'course_editor.save.requested',
      phase: 'save_lifecycle',
      owner: 'course_editor_screen',
      data: _baseData(),
    );
    emitLessonEditorTrace(
      eventName: 'course_editor.save.serialization_started',
      phase: 'save_lifecycle',
      owner: 'course_editor_screen',
      data: _baseData(),
    );
    emitLessonEditorTrace(
      eventName: 'course_editor.save.serialization_completed',
      phase: 'save_lifecycle',
      owner: 'course_editor_screen',
      data: _baseData(additional: const <String, Object?>{'elapsed_ms': 2}),
    );
    emitLessonEditorTrace(
      eventName: 'course_editor.save.acknowledge_started',
      phase: 'save_lifecycle',
      owner: 'course_editor_screen',
      data: _baseData(),
    );
    emitLessonEditorTrace(
      eventName: 'course_editor.save.acknowledge_completed',
      phase: 'save_lifecycle',
      owner: 'course_editor_screen',
      data: _baseData(
        additional: const <String, Object?>{
          'acknowledgementStatus': 'equivalentPersisted',
          'activeDraftSynchronized': false,
        },
      ),
    );
    emitLessonEditorTrace(
      eventName: 'course_editor.lesson_media_poll_tick_observed',
      phase: 'media_update',
      owner: 'course_editor_screen',
      data: _baseData(additional: const <String, Object?>{'requestId': 7}),
    );
    emitLessonEditorTrace(
      eventName: 'course_editor.lesson_media_refresh.completed',
      phase: 'media_update',
      owner: 'course_editor_screen',
      data: _baseData(
        additional: const <String, Object?>{
          'requestId': 7,
          'elapsed_ms': 22,
          'session_reset_as_consequence': false,
        },
      ),
    );

    final spans = collector.completedSpans
        .map((span) => span.toJson())
        .toList();
    expect(
      spans,
      contains(
        allOf(
          containsPair('category', 'network:lesson_content_read'),
          containsPair('status', 'completed'),
          containsPair(
            'confidence',
            LessonEditorRuntimeTimelineConfidence.deterministic,
          ),
        ),
      ),
    );
    expect(spans, contains(containsPair('category', 'save')));
    expect(spans, contains(containsPair('category', 'serialization')));
    expect(spans, contains(containsPair('category', 'acknowledgement')));
    expect(spans, contains(containsPair('category', 'media_refresh')));

    collector.stop(reason: 'test_stop');
    final summary = _data(
      _events(lessonEditorRuntimeTimelineSummaryEvent).last,
    );
    expect(summary['network_operation_count'], 1);
    expect(summary['save_operation_count'], 1);
    expect(summary['incomplete_operations'], 0);
    expect(summary['longest_network_wait_ms'], isA<int>());
  });

  test(
    'missing completion becomes incomplete rather than synthetic completion',
    () {
      final collector = LessonEditorRuntimeTimelineCollector();
      collector.start(
        timelineSessionId: 'course:course-a|target:lesson-a|reset:1',
        lessonId: 'lesson-a',
        courseId: 'course-a',
      );

      emitLessonEditorTrace(
        eventName: 'course_editor.save.requested',
        phase: 'save_lifecycle',
        owner: 'course_editor_screen',
        data: _baseData(),
      );

      collector.stop(reason: 'test_stop');

      final summary = _data(
        _events(lessonEditorRuntimeTimelineSummaryEvent).last,
      );
      expect(summary['incomplete_operations'], 1);
      expect(summary['coverage_completeness'], 'partial_incomplete');
    },
  );

  test(
    'upload queue evidence is represented as unavailable per-upload coverage',
    () {
      final collector = LessonEditorRuntimeTimelineCollector();
      collector.start(
        timelineSessionId: 'course:course-a|target:lesson-a|reset:1',
        lessonId: 'lesson-a',
        courseId: 'course-a',
      );

      emitLessonEditorTrace(
        eventName: 'course_editor.upload_queue_update_observed',
        phase: 'media_update',
        owner: 'course_editor_screen',
        data: _baseData(
          additional: const <String, Object?>{
            'previous_job_count': 0,
            'next_job_count': 1,
            'success_transition_count': 1,
            'session_reset_as_consequence': false,
          },
        ),
      );

      final entry = collector.entries.singleWhere(
        (entry) =>
            entry.normalizedCategory ==
            LessonEditorRuntimeTimelineCategory.upload,
      );
      expect(
        entry.normalizedCategory,
        LessonEditorRuntimeTimelineCategory.upload,
      );
      expect(entry.timelineRole, LessonEditorRuntimeTimelineRole.unavailable);
      expect(
        entry.correlationConfidence,
        LessonEditorRuntimeTimelineConfidence.unavailable,
      );
      expect(collector.completedSpans, isEmpty);

      collector.stop(reason: 'test_stop');
      final summary = _data(
        _events(lessonEditorRuntimeTimelineSummaryEvent).last,
      );
      expect(summary['unavailable_coverage'], {'per_upload_lifecycle': 1});
    },
  );

  test('self events do not recursively enter the active timeline', () {
    final collector = LessonEditorRuntimeTimelineCollector();
    collector.start(
      timelineSessionId: 'course:course-a|target:lesson-a|reset:1',
      lessonId: 'lesson-a',
      courseId: 'course-a',
    );

    final payload = AveliObservability.emit(
      eventName: lessonEditorRuntimeTimelineSummaryEvent,
      category: ObservabilityCategory.editor,
      phase: 'runtime_timeline_summary',
      owner: 'lesson_editor_runtime_timeline',
      data: const <String, Object?>{'timeline_session_id': 'ignored'},
    );
    LessonEditorRuntimeTimelineCollector.observePayload(payload);

    expect(collector.entries, isEmpty);
  });

  test('normalization preserves explicit ordering ambiguity', () {
    final collector = LessonEditorRuntimeTimelineCollector();
    collector.start(
      timelineSessionId: 'course:course-a|target:lesson-a|reset:1',
      lessonId: 'lesson-a',
      courseId: 'course-a',
    );

    final first = Map<String, Object?>.from(
      AveliObservability.emit(
        eventName: 'course_editor.build',
        category: ObservabilityCategory.editor,
        phase: 'widget_build',
        owner: 'course_editor_screen',
        data: _baseData(),
      ),
    )..['monotonic_ms'] = 10.0;
    final second = Map<String, Object?>.from(
      AveliObservability.emit(
        eventName: 'course_editor.lesson_editor_host.build',
        category: ObservabilityCategory.editor,
        phase: 'widget_build',
        owner: 'course_editor_screen',
        data: _baseData(),
      ),
    )..['monotonic_ms'] = 10.0;

    LessonEditorRuntimeTimelineCollector.observePayload(first);
    LessonEditorRuntimeTimelineCollector.observePayload(second);

    expect(collector.entries, hasLength(2));
    expect(collector.entries.first.orderingAmbiguity, isFalse);
    expect(collector.entries.last.orderingAmbiguity, isTrue);
    expect(
      collector.entries.map((entry) => entry.sourceEventSequence),
      orderedEquals(<int>[1, 2]),
    );
  });

  test('safe references never copy raw content into entries or summaries', () {
    const rawTitle = 'SECRET TITLE SHOULD NOT APPEAR';
    const rawBody = 'SECRET BODY SHOULD NOT APPEAR';
    const signedUrl = 'https://cdn.example/file.pdf?token=abc&signature=def';
    const filename = 'private-file-name.pdf';
    const token = 'Bearer abc.def.ghi';

    final collector = LessonEditorRuntimeTimelineCollector(
      emitDetailedDiagnostic: true,
    );
    collector.start(
      timelineSessionId: 'course:course-a|target:lesson-a|reset:1',
      lessonId: 'lesson-a',
      courseId: 'course-a',
    );

    final payload = _sourcePayload(
      eventName: 'lesson_document_editor.replace_target_text',
      phase: 'lifecycle',
      owner: 'lesson_document_editor',
      data: _baseData(
        additional: const <String, Object?>{
          'title': rawTitle,
          'text': rawBody,
          'selected_text': rawBody,
          'content_document': {'paragraph': rawBody},
          'url': signedUrl,
          'filename': filename,
          'token': token,
          'selectionStartOffset': 1,
          'selectionEndOffset': 2,
        },
      ),
    );
    LessonEditorRuntimeTimelineCollector.observePayload(payload);

    final entryJson = jsonEncode(collector.entries.single.toJson());
    expect(entryJson, isNot(contains(rawTitle)));
    expect(entryJson, isNot(contains(rawBody)));
    expect(entryJson, isNot(contains(signedUrl)));
    expect(entryJson, isNot(contains(filename)));
    expect(entryJson, isNot(contains(token)));
    expect(entryJson, contains('selection_start_offset'));
    expect(collector.renderDiagnosticTimeline(), isNot(contains(rawBody)));

    collector.stop(reason: 'test_stop');
    final summaryJson = jsonEncode(
      _data(_events(lessonEditorRuntimeTimelineSummaryEvent).last),
    );
    expect(summaryJson, isNot(contains(rawTitle)));
    expect(summaryJson, isNot(contains(rawBody)));
    expect(summaryJson, isNot(contains(signedUrl)));
    expect(summaryJson, isNot(contains(filename)));
    expect(summaryJson, isNot(contains(token)));
  });
}

Map<String, Object?> _baseData({Map<String, Object?> additional = const {}}) {
  return <String, Object?>{
    'courseId': 'course-a',
    'lessonId': 'lesson-a',
    'selectedLessonId': 'lesson-a',
    'targetId': 'lesson-a',
    'sessionId': 'lesson-a:1',
    ...additional,
  };
}

Map<String, Object?> _sourcePayload({
  required String eventName,
  required String phase,
  required String owner,
  required Map<String, Object?> data,
}) {
  return <String, Object?>{
    'schema_version': 'global_observability_v1',
    'event_name': eventName,
    'category': 'EDITOR',
    'phase': phase,
    'owner': owner,
    'monotonic_ms': 1.0,
    'wall_time_utc': '2026-07-10T00:00:00.000Z',
    'sequence': 1,
    'data': data,
  };
}

List<Map<String, Object?>> _events(String eventName) {
  return AveliObservability.eventsSnapshot()
      .where((event) => event['event_name'] == eventName)
      .toList(growable: false);
}

Map<String, Object?> _data(Map<String, Object?> event) {
  return Map<String, Object?>.from(event['data']! as Map);
}
