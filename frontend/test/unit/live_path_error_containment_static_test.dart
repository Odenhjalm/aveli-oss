import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

void main() {
  test('main.dart wires unconditional unhandled-error reporting (B)', () {
    final source = File('lib/main.dart').readAsStringSync();

    expect(
      source,
      contains(
        "import 'package:aveli/core/observability/unhandled_error_reporter.dart';",
      ),
    );
    expect('reportUnhandledError('.allMatches(source).length, 3);
    expect(source, contains("source: 'flutter_error'"));
    expect(source, contains("source: 'platform_dispatcher'"));
    expect(source, contains("source: 'zone'"));
    expect(
      source,
      contains(
        "// Report-only: keep the engine's default propagation semantics.",
      ),
    );
    expect(source, contains('return false;'));
    for (final handlerSource in const [
      'flutter_error',
      'platform_dispatcher',
      'zone',
    ]) {
      final reportIndex = source.indexOf("source: '$handlerSource'");
      expect(reportIndex, greaterThan(0), reason: handlerSource);
      final gateIndex = source.indexOf('if (!kReleaseMode)', reportIndex);
      expect(gateIndex, greaterThan(reportIndex), reason: handlerSource);
    }
  });

  test('video surfaces wire the PR.4 renderer recovery resolvers (A)', () {
    final source = File(
      'lib/features/classrooms/presentation/live_classroom_video_surfaces.dart',
    ).readAsStringSync();

    expect(source, contains('liveClassroomRenderErrorRecoveryListener('));
    expect(
      source,
      contains('liveClassroomTeacherFailureRecoveryControllerProvider('),
    );
    expect(
      source,
      contains('liveClassroomLearnerFailureRecoveryControllerProvider('),
    );
    expect(source, contains('LiveClassroomFailureKind.rendererTrackLoss'));
    expect(
      source,
      contains("reasonCode: 'live_classroom_render.renderer_failed'"),
    );
  });

  test('live video renderer keeps its render-failure containment (A)', () {
    final source = File(
      'lib/shared/media/rendering/live_video_renderer.dart',
    ).readAsStringSync();

    expect(source, contains('class LiveVideoTrackRenderBoundary'));
    expect(source, contains("source: 'live_video.render_boundary'"));
    expect(source, contains('_guardedAttach'));
    expect(source, contains('_renderFailed'));
    expect(source, contains("source: 'live_video.local_track_renderer'"));
  });

  test('transport boundary contains live-map iteration and listener faults '
      '(C)', () {
    final source = File(
      'lib/features/classrooms/data/livekit_room_transport_boundary.dart',
    ).readAsStringSync();

    expect('.values.toList()'.allMatches(source).length, 4);
    expect(source, contains('_learnerEvents.addError(error, stackTrace)'));
  });

  test('boundary stream consumers attach onError containment (C)', () {
    final transportSource = File(
      'lib/features/classrooms/application/live_classroom_transport_controller.dart',
    ).readAsStringSync();
    final learnerSource = File(
      'lib/features/classrooms/application/live_classroom_learner_subscribe_controller.dart',
    ).readAsStringSync();

    expect(transportSource, contains('onError: _handleRoomEventStreamError'));
    expect(
      transportSource,
      contains("source: 'live_classroom_transport.room_event_stream'"),
    );
    expect(learnerSource, contains('onError: _handleSubscribeStreamError'));
    expect(
      learnerSource,
      contains("source: 'live_classroom_learner_subscribe.event_stream'"),
    );
    expect(
      learnerSource,
      contains("'live_classroom_learner_subscribe.event_stream_error'"),
    );
  });
}
