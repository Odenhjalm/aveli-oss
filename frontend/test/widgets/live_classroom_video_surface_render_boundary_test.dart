import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/features/classrooms/application/live_classroom_failure_recovery_controller.dart';
import 'package:aveli/features/classrooms/presentation/live_classroom_video_surfaces.dart';
import 'package:aveli/shared/media/rendering/live_video_renderer.dart';

void main() {
  setUp(AveliObservability.resetForTesting);

  testWidgets(
    'learner surface render fault shows the canonical unavailable placeholder '
    'and raises rendererTrackLoss once',
    (tester) async {
      const track = _FakeVideoTrack('remote-teacher-track');
      final recovery = _RecordingFailureRecovery();

      Widget subject() {
        return _surface(
          LearnerTeacherVideoSurfaceView<_FakeVideoTrack>(
            remoteTrack: track,
            remoteVideoMuted: false,
            teacherDisconnected: false,
            waitingForTeacher: false,
            unavailable: false,
            onRenderError: liveClassroomRenderErrorRecoveryListener(
              () => recovery,
            ),
            trackBuilder: (context, activeTrack) =>
                throw StateError('render exploded'),
          ),
        );
      }

      await tester.pumpWidget(subject());

      expect(tester.takeException(), isNull);
      expect(find.byKey(liveVideoPlaceholderKey), findsOneWidget);
      expect(
        find.text('Lärarens bild kan inte visas just nu'),
        findsOneWidget,
      );
      expect(
        find.text('Lektionen är fortfarande igång. Du behöver inte göra något.'),
        findsOneWidget,
      );

      await tester.pump();
      expect(recovery.kinds, [LiveClassroomFailureKind.rendererTrackLoss]);
      expect(recovery.reasonCodes, ['live_classroom_render.renderer_failed']);

      await tester.pumpWidget(subject());
      await tester.pump();
      expect(recovery.kinds, hasLength(1));
      expect(find.byKey(liveVideoPlaceholderKey), findsOneWidget);
    },
  );

  testWidgets(
    'teacher surface render fault shows the canonical unavailable placeholder '
    'and raises rendererTrackLoss once',
    (tester) async {
      const track = _FakeVideoTrack('processed-track');
      final recovery = _RecordingFailureRecovery();

      await tester.pumpWidget(
        _surface(
          TeacherVideoSurfaceView<_FakeVideoTrack>(
            processedTrack: track,
            cameraEnabled: true,
            unavailable: false,
            onRenderError: liveClassroomRenderErrorRecoveryListener(
              () => recovery,
            ),
            trackBuilder: (context, activeTrack) =>
                throw StateError('render exploded'),
          ),
        ),
      );

      expect(tester.takeException(), isNull);
      expect(find.byKey(liveVideoPlaceholderKey), findsOneWidget);
      expect(find.text('Video är inte tillgänglig'), findsOneWidget);

      await tester.pump();
      expect(recovery.kinds, [LiveClassroomFailureKind.rendererTrackLoss]);
      expect(recovery.reasonCodes, ['live_classroom_render.renderer_failed']);
    },
  );

  testWidgets('a throwing recovery resolver never breaks the placeholder', (
    tester,
  ) async {
    const track = _FakeVideoTrack('remote-teacher-track');

    await tester.pumpWidget(
      _surface(
        LearnerTeacherVideoSurfaceView<_FakeVideoTrack>(
          remoteTrack: track,
          remoteVideoMuted: false,
          teacherDisconnected: false,
          waitingForTeacher: false,
          unavailable: false,
          onRenderError: liveClassroomRenderErrorRecoveryListener(
            () => throw StateError('recovery provider disposed'),
          ),
          trackBuilder: (context, activeTrack) =>
              throw StateError('render exploded'),
        ),
      ),
    );
    await tester.pump();

    expect(tester.takeException(), isNull);
    expect(find.byKey(liveVideoPlaceholderKey), findsOneWidget);
  });
}

Widget _surface(Widget child) {
  return MaterialApp(
    home: Scaffold(
      body: SizedBox(width: 320, height: 180, child: child),
    ),
  );
}

class _FakeVideoTrack {
  const _FakeVideoTrack(this.id);

  final String id;
}

final class _RecordingFailureRecovery
    implements LiveClassroomFailureRecoveryCommands {
  final List<LiveClassroomFailureKind> kinds = [];
  final List<String?> reasonCodes = [];

  @override
  Future<LiveClassroomFailureRecoveryRecord> recover(
    LiveClassroomFailureKind kind, {
    String? reasonCode,
    Object? error,
    StackTrace? stackTrace,
  }) async {
    kinds.add(kind);
    reasonCodes.add(reasonCode);
    return LiveClassroomFailureRecoveryRecord(
      plan: LiveClassroomFailureRecoveryPolicy.planFor(kind),
      outcome: LiveClassroomFailureRecoveryOutcome.delegatedToExistingPolicy,
      reasonCode: reasonCode,
    );
  }
}
