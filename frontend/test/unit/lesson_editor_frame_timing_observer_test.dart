import 'dart:ui' as ui;

import 'package:flutter/scheduler.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/core/observability/lesson_editor_frame_timing_observer.dart';
import 'package:aveli/core/observability/lesson_editor_observability.dart';

void main() {
  setUp(() {
    LessonEditorFrameTimingObserver.resetForTesting();
    AveliObservability.resetForTesting();
  });

  tearDown(() {
    LessonEditorFrameTimingObserver.resetForTesting();
    AveliObservability.resetForTesting();
  });

  test('maps synthetic FrameTiming fields and correlates by frame number', () {
    final observer = _newObserver();
    observer.start(
      editorSessionKey: 'session-a',
      lessonId: 'lesson-a',
      courseId: 'course-a',
      frameBudgetUs: 16667,
      budgetSource: lessonEditorFrameBudgetFallback60Hz,
    );
    _observeEditorEvent(
      eventName: 'lesson_document_editor.replace_target_text',
      sequence: 1,
      frameNumber: 10,
    );

    observer.handleTimingsForTesting(<ui.FrameTiming>[
      _timing(
        frameNumber: 11,
        buildDurationUs: 4000,
        rasterDurationUs: 3000,
        totalSpanUs: 10000,
        vsyncOverheadUs: 500,
      ),
    ]);

    final data = _lastData(lessonEditorFrameTimingObservedEvent);
    expect(data['frame_timing_session_id'], 'session-a');
    expect(data['lesson_id'], 'lesson-a');
    expect(data['course_id'], 'course-a');
    expect(data['frame_sequence'], 1);
    expect(data['flutter_frame_number'], 11);
    expect(data['build_duration_us'], 4000);
    expect(data['raster_duration_us'], 3000);
    expect(data['vsync_overhead_us'], 500);
    expect(data['total_span_us'], 10000);
    expect(data['frame_budget_us'], 16667);
    expect(data['budget_source'], lessonEditorFrameBudgetFallback60Hz);
    expect(data['jank_classification'], lessonEditorFrameWithinBudget);
    expect(
      data['preceding_editor_event_id'],
      'lesson_document_editor:replace_target_text',
    );
    expect(data['preceding_editor_event_sequence'], 1);
    expect(data['preceding_event_count'], 1);
    expect(data['correlation_confidence'], 'High');
    expect(data['timing_data_complete'], isTrue);
  });

  test('derives frame budget from display refresh rate with fallback', () {
    final highRefresh = LessonEditorFrameBudget.fromRefreshRate(120);
    expect(highRefresh.frameBudgetUs, 8333);
    expect(highRefresh.budgetSource, lessonEditorFrameBudgetDisplayRefreshRate);

    final fallback = LessonEditorFrameBudget.fromRefreshRate(0);
    expect(fallback.frameBudgetUs, 16667);
    expect(fallback.budgetSource, lessonEditorFrameBudgetFallback60Hz);

    const unavailable = LessonEditorFrameBudget.unavailable();
    expect(unavailable.frameBudgetUs, isNull);
    expect(unavailable.budgetSource, lessonEditorFrameBudgetUnavailable);
  });

  test('classifies timing against the frame budget deterministically', () {
    expect(
      _classification(build: 4000, raster: 5000, total: 7499, budget: 10000),
      lessonEditorFrameWithinBudget,
    );
    expect(
      _classification(build: 4000, raster: 5000, total: 7500, budget: 10000),
      lessonEditorFrameNearBudget,
    );
    expect(
      _classification(build: 10001, raster: 5000, total: 10000, budget: 10000),
      lessonEditorFrameOverBudget,
    );
    expect(
      analyzeLessonEditorFrameTiming(
        buildDurationUs: 10001,
        rasterDurationUs: 5000,
        totalSpanUs: 10000,
        frameBudgetUs: 10000,
      ).buildOverBudget,
      isTrue,
    );
    expect(
      analyzeLessonEditorFrameTiming(
        buildDurationUs: 4000,
        rasterDurationUs: 10001,
        totalSpanUs: 10000,
        frameBudgetUs: 10000,
      ).rasterOverBudget,
      isTrue,
    );
    expect(
      _classification(build: 4000, raster: 5000, total: 10001, budget: 10000),
      lessonEditorFrameOverBudget,
    );
    expect(
      analyzeLessonEditorFrameTiming(
        buildDurationUs: 4000,
        rasterDurationUs: 5000,
        totalSpanUs: 10001,
        frameBudgetUs: 10000,
      ).totalOverBudget,
      isTrue,
    );
    expect(
      _classification(build: 4000, raster: 5000, total: 20000, budget: 10000),
      lessonEditorFrameSevereJank,
    );
    expect(
      analyzeLessonEditorFrameTiming(
        buildDurationUs: 4000,
        rasterDurationUs: 5000,
        totalSpanUs: 10000,
        frameBudgetUs: null,
      ).classification,
      lessonEditorFrameTimingUnavailable,
    );
  });

  test('attaches idempotently, summarizes prior sessions, and detaches', () {
    final callbacks = <TimingsCallback>[];
    final removed = <TimingsCallback>[];
    final observer = LessonEditorFrameTimingObserver(
      addTimingsCallback: callbacks.add,
      removeTimingsCallback: (callback) {
        removed.add(callback);
        callbacks.remove(callback);
      },
    );

    observer.start(
      editorSessionKey: 'session-a',
      lessonId: 'lesson-a',
      courseId: 'course-a',
      frameBudgetUs: 16667,
      budgetSource: lessonEditorFrameBudgetFallback60Hz,
    );
    final registeredCallback = callbacks.single;

    observer.start(
      editorSessionKey: 'session-a',
      lessonId: 'lesson-a',
      courseId: 'course-a',
      frameBudgetUs: 16667,
      budgetSource: lessonEditorFrameBudgetFallback60Hz,
    );

    expect(callbacks, <TimingsCallback>[registeredCallback]);
    expect(removed, isEmpty);

    observer.handleTimingsForTesting(<ui.FrameTiming>[_timing()]);
    observer.start(
      editorSessionKey: 'session-b',
      lessonId: 'lesson-b',
      courseId: 'course-a',
      frameBudgetUs: 16667,
      budgetSource: lessonEditorFrameBudgetFallback60Hz,
    );

    expect(callbacks, <TimingsCallback>[registeredCallback]);
    expect(removed, <TimingsCallback>[registeredCallback]);
    expect(_frameEvents(lessonEditorFrameTimingSummaryEvent), hasLength(1));
    observer.handleTimingsForTesting(<ui.FrameTiming>[_timing(frameNumber: 2)]);
    expect(
      _lastData(lessonEditorFrameTimingObservedEvent)['frame_sequence'],
      1,
    );
    expect(
      _lastData(
        lessonEditorFrameTimingObservedEvent,
      )['frame_timing_session_id'],
      'session-b',
    );
    expect(
      _lastData(lessonEditorFrameTimingSummaryEvent)['reason'],
      'editor_frame_timing_session_changed',
    );

    observer.stop(reason: 'test_stop');
    expect(callbacks, isEmpty);
    expect(removed, <TimingsCallback>[registeredCallback, registeredCallback]);
    expect(_frameEvents(lessonEditorFrameTimingSummaryEvent), hasLength(2));
    expect(
      _lastData(lessonEditorFrameTimingSummaryEvent)['frames_observed'],
      1,
    );
  });

  test(
    'uses low-confidence monotonic fallback when frame number is unavailable',
    () {
      final observer = _newObserver();
      observer.start(
        editorSessionKey: 'session-a',
        lessonId: 'lesson-a',
        courseId: 'course-a',
        frameBudgetUs: 16667,
        budgetSource: lessonEditorFrameBudgetFallback60Hz,
      );
      _observeEditorEvent(
        eventName: 'lesson_document_editor.formatting_action_requested',
        sequence: 7,
        frameNumber: -1,
      );

      observer.handleTimingsForTesting(<ui.FrameTiming>[
        _timing(frameNumber: -1),
      ]);

      final data = _lastData(lessonEditorFrameTimingObservedEvent);
      expect(
        data['preceding_editor_event_id'],
        'lesson_document_editor:formatting_action_requested',
      );
      expect(data['correlation_confidence'], 'Low');
    },
  );

  test('classifies frames without preceding editor events as background', () {
    final observer = _newObserver();
    observer.start(
      editorSessionKey: 'session-a',
      lessonId: 'lesson-a',
      courseId: 'course-a',
      frameBudgetUs: 16667,
      budgetSource: lessonEditorFrameBudgetFallback60Hz,
    );

    observer.handleTimingsForTesting(<ui.FrameTiming>[_timing()]);

    final data = _lastData(lessonEditorFrameTimingObservedEvent);
    expect(
      data['preceding_editor_event_id'],
      'background_editor_session_frame',
    );
    expect(data['preceding_event_count'], 0);
    expect(data['correlation_confidence'], 'Low');
  });

  test('emits jank events and a derived bounded session summary', () {
    final observer = _newObserver(
      maxFrameSamples: 3,
      emitHealthyFrameDetails: false,
    );
    observer.start(
      editorSessionKey: 'session-a',
      lessonId: 'lesson-a',
      courseId: 'course-a',
      frameBudgetUs: 10000,
      budgetSource: lessonEditorFrameBudgetFallback60Hz,
    );

    observer.handleTimingsForTesting(<ui.FrameTiming>[
      _timing(frameNumber: 1, totalSpanUs: 6000),
      _timing(frameNumber: 2, totalSpanUs: 9000),
      _timing(frameNumber: 3, totalSpanUs: 11000),
      _timing(frameNumber: 4, totalSpanUs: 20000),
      _timing(frameNumber: 5, totalSpanUs: 30000),
    ]);
    observer.stop(reason: 'test_summary');

    expect(_frameEvents(lessonEditorFrameTimingObservedEvent), isEmpty);
    expect(_frameEvents(lessonEditorFrameTimingJankEvent), hasLength(3));

    final summary = _lastData(lessonEditorFrameTimingSummaryEvent);
    expect(summary['frames_observed'], 5);
    expect(summary['frames_with_complete_timing'], 5);
    expect(summary['frames_within_budget'], 1);
    expect(summary['near_budget_frames'], 1);
    expect(summary['over_budget_frames'], 1);
    expect(summary['severe_jank_frames'], 2);
    expect(summary['max_total_span_us'], 30000);
    expect(summary['average_total_span_us'], 15200);
    expect(summary['percentiles_available'], isFalse);
    expect(summary['percentile_samples_limited'], isTrue);
  });

  test('emits p50 and p95 only when enough complete samples exist', () {
    final observer = _newObserver(emitHealthyFrameDetails: false);
    observer.start(
      editorSessionKey: 'session-a',
      lessonId: 'lesson-a',
      courseId: 'course-a',
      frameBudgetUs: 10000,
      budgetSource: lessonEditorFrameBudgetFallback60Hz,
    );

    observer.handleTimingsForTesting(<ui.FrameTiming>[
      _timing(frameNumber: 1, totalSpanUs: 1000),
      _timing(frameNumber: 2, totalSpanUs: 2000),
      _timing(frameNumber: 3, totalSpanUs: 3000),
      _timing(frameNumber: 4, totalSpanUs: 4000),
      _timing(frameNumber: 5, totalSpanUs: 5000),
    ]);
    observer.stop(reason: 'test_percentiles');

    final summary = _lastData(lessonEditorFrameTimingSummaryEvent);
    expect(summary['percentiles_available'], isTrue);
    expect(summary['p50_total_span_us'], 3000);
    expect(summary['p95_total_span_us'], 5000);
    expect(summary['percentile_samples_limited'], isFalse);
  });

  test(
    'correlates media refresh and upload events without self-correlation',
    () {
      final observer = _newObserver();
      observer.start(
        editorSessionKey: 'session-a',
        lessonId: 'lesson-a',
        courseId: 'course-a',
        frameBudgetUs: 16667,
        budgetSource: lessonEditorFrameBudgetFallback60Hz,
      );

      LessonEditorFrameTimingObserver.observeEditorTracePayload(
        <String, Object?>{
          'event_name': lessonEditorFrameTimingObservedEvent,
          'sequence': 1,
          'monotonic_ms': 0.0,
          'data': const <String, Object?>{
            'lesson_id': 'lesson-a',
            'course_id': 'course-a',
            'flutter_frame_number': 1,
          },
        },
      );
      observer.handleTimingsForTesting(<ui.FrameTiming>[
        _timing(frameNumber: 2),
      ]);
      expect(
        _lastData(
          lessonEditorFrameTimingObservedEvent,
        )['preceding_editor_event_id'],
        'background_editor_session_frame',
      );

      _observeEditorEvent(
        eventName: 'course_editor.lesson_media_refresh.completed',
        sequence: 2,
        frameNumber: 3,
      );
      observer.handleTimingsForTesting(<ui.FrameTiming>[
        _timing(frameNumber: 4),
      ]);
      expect(
        _lastData(
          lessonEditorFrameTimingObservedEvent,
        )['preceding_editor_event_id'],
        'course_editor:lesson_media_refresh:completed',
      );

      _observeEditorEvent(
        eventName: 'course_editor.upload_queue_update_observed',
        sequence: 3,
        frameNumber: 5,
      );
      observer.handleTimingsForTesting(<ui.FrameTiming>[
        _timing(frameNumber: 6),
      ]);
      expect(
        _lastData(
          lessonEditorFrameTimingObservedEvent,
        )['preceding_editor_event_id'],
        'course_editor:upload_queue_update_observed',
      );
    },
  );

  test(
    'does not emit frame events when no editor timing session is attached',
    () {
      final observer = _newObserver();

      observer.handleTimingsForTesting(<ui.FrameTiming>[_timing()]);

      expect(_frameEvents(lessonEditorFrameTimingObservedEvent), isEmpty);
      expect(_frameEvents(lessonEditorFrameTimingJankEvent), isEmpty);
      expect(_frameEvents(lessonEditorFrameTimingSummaryEvent), isEmpty);
    },
  );

  test('does not emit raw editor content from frame timing events', () {
    final observer = _newObserver();
    observer.start(
      editorSessionKey: 'session-a',
      lessonId: 'lesson-a',
      courseId: 'course-a',
      frameBudgetUs: 10000,
      budgetSource: lessonEditorFrameBudgetFallback60Hz,
    );
    LessonEditorFrameTimingObserver.observeEditorTracePayload(<String, Object?>{
      'event_name': 'lesson_document_editor.replace_target_text',
      'sequence': 1,
      'monotonic_ms': 0.0,
      'data': const <String, Object?>{
        'lesson_id': 'lesson-a',
        'course_id': 'course-a',
        'flutter_frame_number': 1,
        'rawLessonText': 'secret authored paragraph',
        'mediaUrl': 'https://example.test/private?signed=token',
      },
    });

    observer.handleTimingsForTesting(<ui.FrameTiming>[
      _timing(frameNumber: 2, totalSpanUs: 30000),
    ]);

    final serialized = AveliObservability.exportJsonLines(
      category: ObservabilityCategory.editor,
    );
    expect(serialized, isNot(contains('secret authored paragraph')));
    expect(serialized, isNot(contains('signed=token')));
  });

  test('frame timing does not alter save-completed causal-chain semantics', () {
    final observer = _newObserver();
    observer.start(
      editorSessionKey: 'session-a',
      lessonId: 'lesson-a',
      courseId: 'course-a',
      frameBudgetUs: 10000,
      budgetSource: lessonEditorFrameBudgetFallback60Hz,
    );

    emitLessonEditorTrace(
      eventName: 'course_editor.save.requested',
      phase: 'save_lifecycle',
      owner: 'course_editor_screen',
      data: _baseTraceData(const <String, Object?>{'trigger': 'manual'}),
    );
    emitLessonEditorApiTrace(
      eventName: 'lesson_editor.network.lesson_content_save.completed',
      phase: 'network_complete',
      owner: 'studio_repository',
      data: const <String, Object?>{
        'endpoint_category': 'lesson_content_save',
        'target_type': 'lesson',
        'target_id': 'lesson-a',
        'elapsed_ms': 18,
        'status_code': 200,
        'status_class': '2xx',
      },
    );
    emitLessonEditorTrace(
      eventName: 'course_editor.save.acknowledge_completed',
      phase: 'save_lifecycle',
      owner: 'course_editor_screen',
      data: _baseTraceData(const <String, Object?>{
        'acknowledged': true,
        'acknowledgementStatus': 'equivalentPersisted',
      }),
    );
    observer.handleTimingsForTesting(<ui.FrameTiming>[
      _timing(frameNumber: 99, totalSpanUs: 30000),
    ]);

    final saveChain = _chains(finalEffect: 'Save Completed').single;
    expect(saveChain['root_cause'], 'User Action');
    expect(saveChain['final_effect'], 'Save Completed');
    expect(_chains(finalEffect: 'Document Replacement'), isEmpty);

    final jank = _lastData(lessonEditorFrameTimingJankEvent);
    expect(jank['preceding_causal_chain_id'], isNotNull);
  });
}

LessonEditorFrameTimingObserver _newObserver({
  int maxFrameSamples = 1000,
  bool emitHealthyFrameDetails = true,
}) {
  return LessonEditorFrameTimingObserver(
    addTimingsCallback: (_) {},
    removeTimingsCallback: (_) {},
    maxFrameSamples: maxFrameSamples,
    emitHealthyFrameDetails: emitHealthyFrameDetails,
  );
}

ui.FrameTiming _timing({
  int frameNumber = 1,
  int buildDurationUs = 4000,
  int rasterDurationUs = 3000,
  int totalSpanUs = 10000,
  int vsyncOverheadUs = 500,
}) {
  return ui.FrameTiming(
    vsyncStart: 0,
    buildStart: vsyncOverheadUs,
    buildFinish: vsyncOverheadUs + buildDurationUs,
    rasterStart: totalSpanUs - rasterDurationUs,
    rasterFinish: totalSpanUs,
    rasterFinishWallTime: totalSpanUs,
    frameNumber: frameNumber,
  );
}

String _classification({
  required int build,
  required int raster,
  required int total,
  required int budget,
}) {
  return analyzeLessonEditorFrameTiming(
    buildDurationUs: build,
    rasterDurationUs: raster,
    totalSpanUs: total,
    frameBudgetUs: budget,
  ).classification;
}

void _observeEditorEvent({
  required String eventName,
  required int sequence,
  required int frameNumber,
}) {
  LessonEditorFrameTimingObserver.observeEditorTracePayload(<String, Object?>{
    'event_name': eventName,
    'sequence': sequence,
    'monotonic_ms': 0.0,
    'data': <String, Object?>{
      'lesson_id': 'lesson-a',
      'course_id': 'course-a',
      'sessionId': 'session-a',
      'flutter_frame_number': frameNumber,
    },
  });
}

Map<String, Object?> _baseTraceData(Map<String, Object?> additional) {
  return <String, Object?>{
    'lessonId': 'lesson-a',
    'sessionId': 'session-a',
    ...additional,
  };
}

Map<String, Object?> _lastData(String eventName) {
  final event = _frameEvents(eventName).last;
  return Map<String, Object?>.from(event['data']! as Map);
}

List<Map<String, Object?>> _frameEvents(String eventName) {
  return AveliObservability.eventsSnapshot(
    category: ObservabilityCategory.editor,
  ).where((event) => event['event_name'] == eventName).toList(growable: false);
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
