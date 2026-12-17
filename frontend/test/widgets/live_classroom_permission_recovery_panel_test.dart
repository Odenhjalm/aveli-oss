import 'package:flutter/material.dart';
import 'package:flutter/semantics.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/classrooms/application/live_classroom_permission_recovery_controller.dart';
import 'package:aveli/features/classrooms/presentation/live_classroom_permission_recovery_panel.dart';
import 'package:aveli/shared/media/capture/local_media_session.dart';
import 'package:aveli/shared/media/processing/video_processing_pipeline.dart';

void main() {
  testWidgets('teacher permission panel explains camera failure and retries', (
    tester,
  ) async {
    var retryCalls = 0;
    await tester.pumpWidget(
      _host(
        LiveClassroomPermissionRecoveryPanelView(
          state: _state(
            LiveClassroomPermissionRecoveryStatus.cameraPermissionDenied,
          ),
          busy: false,
          onRetry: () async {
            retryCalls += 1;
          },
        ),
      ),
    );

    expect(find.byKey(liveClassroomPermissionRecoveryPanelKey), findsOneWidget);
    expect(find.text('Kameran är blockerad'), findsOneWidget);
    expect(find.textContaining('eleverna ser ingen lärarbild'), findsOneWidget);
    expect(
      tester
          .getSize(find.byKey(liveClassroomPermissionRecoveryRetryKey))
          .height,
      greaterThanOrEqualTo(48),
    );
    final retry = tester.widget<TextButton>(
      find.byKey(liveClassroomPermissionRecoveryRetryKey),
    );
    expect(retry.autofocus, isTrue);
    final status = tester
        .widgetList<Semantics>(find.byType(Semantics))
        .where(
          (widget) =>
              widget.properties.role == SemanticsRole.status &&
              widget.properties.label ==
                  'Kameran är blockerad. Du är kvar i liveklassrummet, men eleverna ser ingen lärarbild. Tillåt kameran i webbläsaren och försök igen.',
        );
    expect(status, hasLength(1));

    await tester.tap(find.byKey(liveClassroomPermissionRecoveryRetryKey));
    await tester.pump();

    expect(retryCalls, 1);
  });

  testWidgets('teacher permission panel explains microphone failure', (
    tester,
  ) async {
    await tester.pumpWidget(
      _host(
        LiveClassroomPermissionRecoveryPanelView(
          state: _state(LiveClassroomPermissionRecoveryStatus.microphoneBusy),
          busy: false,
          onRetry: () async {},
        ),
      ),
    );

    expect(find.text('Mikrofonen används redan'), findsOneWidget);
    expect(find.textContaining('Eleverna är kvar'), findsOneWidget);
    expect(find.byIcon(Icons.mic_off_rounded), findsOneWidget);
  });

  testWidgets('teacher permission panel shows recovered state without retry', (
    tester,
  ) async {
    await tester.pumpWidget(
      _host(
        LiveClassroomPermissionRecoveryPanelView(
          state: _state(LiveClassroomPermissionRecoveryStatus.cameraRecovered),
          busy: false,
          onRetry: null,
        ),
      ),
    );

    expect(find.text('Kameran är tillbaka'), findsOneWidget);
    expect(find.text('Eleverna kan se dig igen.'), findsOneWidget);
    expect(find.byKey(liveClassroomPermissionRecoveryRetryKey), findsNothing);
    expect(find.byIcon(Icons.check_circle_outline_rounded), findsOneWidget);
  });

  testWidgets('teacher permission panel disables retry while busy', (
    tester,
  ) async {
    await tester.pumpWidget(
      _host(
        LiveClassroomPermissionRecoveryPanelView(
          state: _state(LiveClassroomPermissionRecoveryStatus.cameraBusy),
          busy: true,
          onRetry: () async {},
        ),
      ),
    );

    final retry = tester.widget<TextButton>(
      find.byKey(liveClassroomPermissionRecoveryRetryKey),
    );
    expect(retry.onPressed, isNull);
  });
}

Widget _host(Widget child) {
  return MaterialApp(
    home: Scaffold(body: Center(child: child)),
  );
}

LiveClassroomPermissionRecoveryViewState _state(
  LiveClassroomPermissionRecoveryStatus status,
) {
  return LiveClassroomPermissionRecoveryViewState.fromLocalMedia(
    runtimeEnabled: true,
    localMediaState: _localStateFor(status),
    recoveryState: _recoveryStateFor(status),
  );
}

LiveClassroomPermissionRecoveryState _recoveryStateFor(
  LiveClassroomPermissionRecoveryStatus status,
) {
  return switch (status) {
    LiveClassroomPermissionRecoveryStatus.cameraRecovered =>
      const LiveClassroomPermissionRecoveryState(
        phase: LiveClassroomPermissionRecoveryPhase.recovered,
        subject: LiveClassroomPermissionRecoverySubject.camera,
      ),
    LiveClassroomPermissionRecoveryStatus.microphoneRecovered =>
      const LiveClassroomPermissionRecoveryState(
        phase: LiveClassroomPermissionRecoveryPhase.recovered,
        subject: LiveClassroomPermissionRecoverySubject.microphone,
      ),
    _ => const LiveClassroomPermissionRecoveryState.initial(),
  };
}

LocalMediaSessionState<Object, Object> _localStateFor(
  LiveClassroomPermissionRecoveryStatus status,
) {
  final hasCameraTrack =
      status == LiveClassroomPermissionRecoveryStatus.cameraRecovered ||
      status == LiveClassroomPermissionRecoveryStatus.microphoneRecovered;
  final hasMicrophoneTrack = hasCameraTrack;
  return LocalMediaSessionState<Object, Object>(
    phase:
        status == LiveClassroomPermissionRecoveryStatus.cameraRecovered ||
            status == LiveClassroomPermissionRecoveryStatus.microphoneRecovered
        ? LocalMediaSessionPhase.ready
        : LocalMediaSessionPhase.failed,
    failureReasonCode: switch (status) {
      LiveClassroomPermissionRecoveryStatus.cameraPermissionDenied =>
        'local_media_capture.camera_permission_denied',
      LiveClassroomPermissionRecoveryStatus.cameraBusy =>
        'local_media_capture.camera_busy',
      LiveClassroomPermissionRecoveryStatus.microphoneBusy =>
        'local_media_capture.microphone_busy',
      _ => null,
    },
    cameras: const [
      LocalMediaDevice(
        id: 'camera-1',
        label: 'Camera 1',
        kind: LocalMediaDeviceKind.camera,
      ),
    ],
    microphones: const [
      LocalMediaDevice(
        id: 'microphone-1',
        label: 'Microphone 1',
        kind: LocalMediaDeviceKind.microphone,
      ),
    ],
    cameraEnabled: true,
    microphoneEnabled: true,
    microphoneMuted: false,
    cameraTrack: hasCameraTrack
        ? const LocalVideoTrackSlot<Object, Object>(
            id: 'camera-slot',
            deviceId: 'camera-1',
            rawTrack: Object(),
            processedTrack: Object(),
            processingMode: VirtualBackgroundMode.none,
            preservesRawTrackIdentity: true,
          )
        : null,
    microphoneTrack: hasMicrophoneTrack
        ? const LocalMediaTrackSlot<Object>(
            id: 'microphone-slot',
            deviceId: 'microphone-1',
            rawTrack: Object(),
          )
        : null,
  );
}
