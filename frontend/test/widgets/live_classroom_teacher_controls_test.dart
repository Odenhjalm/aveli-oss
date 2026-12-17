import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/classrooms/application/live_classroom_teacher_controls_controller.dart';
import 'package:aveli/features/classrooms/presentation/live_classroom_teacher_controls.dart';
import 'package:aveli/shared/media/capture/local_media_session.dart';

void main() {
  test('essential teaching controls retain AA contrast over bright video', () {
    final stage = Color.alphaBlend(
      Colors.black.withValues(alpha: 0.72),
      Colors.white,
    );
    final inactiveControl = Color.alphaBlend(
      Colors.white.withValues(alpha: 0.07),
      stage,
    );
    final inactiveLabel = Color.alphaBlend(
      Colors.white.withValues(alpha: 0.9),
      inactiveControl,
    );
    final activeControl = Color.alphaBlend(
      Colors.white.withValues(alpha: 0.16),
      stage,
    );

    expect(_contrastRatio(inactiveLabel, inactiveControl), greaterThan(4.5));
    expect(_contrastRatio(Colors.white, activeControl), greaterThan(4.5));
  });

  testWidgets('teacher live controls invoke mounted control controller', (
    tester,
  ) async {
    final commands = _FakeTeacherLiveControlCommands();

    await tester.pumpWidget(
      _host(
        overrides: [
          liveClassroomTeacherControlsStateProvider(
            'classroom-1',
          ).overrideWithValue(_activeState()),
          liveClassroomTeacherControlsControllerProvider(
            'classroom-1',
          ).overrideWithValue(commands),
        ],
        child: const TeacherLiveControls(classroomId: 'classroom-1'),
      ),
    );

    expect(find.byKey(teacherLiveControlsSurfaceKey), findsOneWidget);
    expect(find.text('Kamera på'), findsOneWidget);
    expect(find.text('Mikrofon på'), findsOneWidget);
    expect(
      tester.getSize(find.byKey(teacherLiveControlsCameraToggleKey)).height,
      greaterThanOrEqualTo(48),
    );
    expect(
      tester.getSize(find.byKey(teacherLiveControlsMicrophoneToggleKey)).height,
      greaterThanOrEqualTo(48),
    );
    expect(
      tester.getSize(find.byKey(teacherLiveControlsDeviceMenuKey)).height,
      greaterThanOrEqualTo(48),
    );

    await tester.tap(find.byKey(teacherLiveControlsMicrophoneToggleKey));
    await tester.pump();
    await tester.tap(find.byKey(teacherLiveControlsCameraToggleKey));
    await tester.pump();

    expect(find.byKey(teacherLiveControlsCameraSwitchKey), findsNothing);
    expect(find.byKey(teacherLiveControlsMicrophoneSwitchKey), findsNothing);
    await tester.tap(find.byKey(teacherLiveControlsDeviceMenuKey));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(teacherLiveControlsCameraSwitchKey));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(teacherLiveControlsDeviceMenuKey));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(teacherLiveControlsMicrophoneSwitchKey));
    await tester.pumpAndSettle();

    expect(commands.microphoneMutedValues, [true]);
    expect(commands.cameraEnabledValues, [false]);
    expect(commands.cameraSwitchCalls, 1);
    expect(commands.microphoneSwitchCalls, 1);
  });

  testWidgets('primary controls expose state and work without a pointer', (
    tester,
  ) async {
    final commands = _FakeTeacherLiveControlCommands();

    await tester.pumpWidget(
      _host(
        overrides: [
          liveClassroomTeacherControlsStateProvider(
            'classroom-1',
          ).overrideWithValue(_activeState()),
          liveClassroomTeacherControlsControllerProvider(
            'classroom-1',
          ).overrideWithValue(commands),
        ],
        child: const TeacherLiveControls(classroomId: 'classroom-1'),
      ),
    );

    final cameraState = tester
        .widgetList<Semantics>(
          find.descendant(
            of: find.byKey(teacherLiveControlsCameraToggleKey),
            matching: find.byType(Semantics),
          ),
        )
        .singleWhere((widget) => widget.properties.toggled != null);
    final microphoneState = tester
        .widgetList<Semantics>(
          find.descendant(
            of: find.byKey(teacherLiveControlsMicrophoneToggleKey),
            matching: find.byType(Semantics),
          ),
        )
        .singleWhere((widget) => widget.properties.toggled != null);
    expect(cameraState.properties.toggled, isTrue);
    expect(cameraState.properties.value, 'Kamera på');
    expect(microphoneState.properties.toggled, isTrue);
    expect(microphoneState.properties.value, 'Mikrofon på');
    final cameraButton = tester.widget<TextButton>(
      find.descendant(
        of: find.byKey(teacherLiveControlsCameraToggleKey),
        matching: find.byType(TextButton),
      ),
    );
    expect(cameraButton.style?.side?.resolve({WidgetState.focused})?.width, 2);

    await tester.sendKeyEvent(LogicalKeyboardKey.tab);
    await tester.sendKeyEvent(LogicalKeyboardKey.space);
    await tester.pump();
    expect(commands.cameraEnabledValues, [false]);

    await tester.sendKeyEvent(LogicalKeyboardKey.tab);
    await tester.sendKeyEvent(LogicalKeyboardKey.space);
    await tester.pump();
    expect(commands.microphoneMutedValues, [true]);
  });

  testWidgets('teacher live controls suppress duplicate actions while busy', (
    tester,
  ) async {
    final commands = _FakeTeacherLiveControlCommands()
      ..cameraToggleCompleter = Completer<void>();

    await tester.pumpWidget(
      _host(
        overrides: [
          liveClassroomTeacherControlsStateProvider(
            'classroom-1',
          ).overrideWithValue(_activeState()),
          liveClassroomTeacherControlsControllerProvider(
            'classroom-1',
          ).overrideWithValue(commands),
        ],
        child: const TeacherLiveControls(classroomId: 'classroom-1'),
      ),
    );

    await tester.tap(find.byKey(teacherLiveControlsCameraToggleKey));
    await tester.pump();
    expect(find.text('Ändrar…'), findsOneWidget);

    await tester.tap(
      find.byKey(teacherLiveControlsCameraToggleKey),
      warnIfMissed: false,
    );
    expect(commands.cameraEnabledValues, [false]);

    commands.cameraToggleCompleter!.complete();
    await tester.pumpAndSettle();
    expect(find.text('Ändrar…'), findsNothing);
  });

  testWidgets('teacher live controls reflect disabled camera and muted mic', (
    tester,
  ) async {
    await tester.pumpWidget(
      _host(
        overrides: [
          liveClassroomTeacherControlsStateProvider(
            'classroom-1',
          ).overrideWithValue(
            _activeState(cameraEnabled: false, micMuted: true),
          ),
          liveClassroomTeacherControlsControllerProvider(
            'classroom-1',
          ).overrideWithValue(_FakeTeacherLiveControlCommands()),
        ],
        child: const TeacherLiveControls(classroomId: 'classroom-1'),
      ),
    );

    expect(find.text('Kamera av'), findsOneWidget);
    expect(find.text('Mikrofon av'), findsOneWidget);
    expect(find.byIcon(Icons.videocam_off_rounded), findsOneWidget);
    expect(find.byIcon(Icons.mic_off_rounded), findsOneWidget);
  });

  testWidgets('teacher live controls explain unavailable media calmly', (
    tester,
  ) async {
    await tester.pumpWidget(
      _host(
        overrides: [
          liveClassroomTeacherControlsStateProvider(
            'classroom-1',
          ).overrideWithValue(
            _activeState(
              phase: LocalMediaSessionPhase.disposed,
              hasCameraTrack: false,
              hasMicrophoneTrack: false,
            ),
          ),
          liveClassroomTeacherControlsControllerProvider(
            'classroom-1',
          ).overrideWithValue(_FakeTeacherLiveControlCommands()),
        ],
        child: const TeacherLiveControls(classroomId: 'classroom-1'),
      ),
    );

    expect(find.text('Kamera väntar'), findsOneWidget);
    expect(find.text('Mikrofon väntar'), findsOneWidget);
    expect(
      find.text('Kamera och mikrofon är inte tillgängliga just nu.'),
      findsOneWidget,
    );
    expect(find.byKey(teacherLiveControlsDeviceMenuKey), findsNothing);
  });

  testWidgets('teacher live controls replace failures with recovery guidance', (
    tester,
  ) async {
    final commands = _FakeTeacherLiveControlCommands()
      ..cameraToggleError = StateError('provider-camera-raw-error');
    await tester.pumpWidget(
      _host(
        overrides: [
          liveClassroomTeacherControlsStateProvider(
            'classroom-1',
          ).overrideWithValue(_activeState()),
          liveClassroomTeacherControlsControllerProvider(
            'classroom-1',
          ).overrideWithValue(commands),
        ],
        child: const TeacherLiveControls(classroomId: 'classroom-1'),
      ),
    );

    await tester.tap(find.byKey(teacherLiveControlsCameraToggleKey));
    await tester.pumpAndSettle();

    expect(
      find.text('Kameran kunde inte ändras. Din tidigare inställning är kvar.'),
      findsOneWidget,
    );
    expect(find.textContaining('provider-camera-raw-error'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('teacher live controls stay hidden while runtime is disabled', (
    tester,
  ) async {
    await tester.pumpWidget(
      _host(
        overrides: [
          liveClassroomTeacherControlsStateProvider(
            'classroom-1',
          ).overrideWithValue(
            const LiveClassroomTeacherControlsState.disabled(),
          ),
          liveClassroomTeacherControlsControllerProvider(
            'classroom-1',
          ).overrideWithValue(_FakeTeacherLiveControlCommands()),
        ],
        child: const TeacherLiveControls(classroomId: 'classroom-1'),
      ),
    );

    expect(find.byKey(teacherLiveControlsSurfaceKey), findsOneWidget);
    expect(find.byType(IconButton), findsNothing);
  });
}

double _contrastRatio(Color foreground, Color background) {
  final brighter = foreground.computeLuminance();
  final darker = background.computeLuminance();
  final high = brighter > darker ? brighter : darker;
  final low = brighter > darker ? darker : brighter;
  return (high + 0.05) / (low + 0.05);
}

Widget _host({required Widget child, List<Override> overrides = const []}) {
  return ProviderScope(
    overrides: overrides,
    child: MaterialApp(
      home: Scaffold(body: Center(child: child)),
    ),
  );
}

LiveClassroomTeacherControlsState _activeState({
  bool cameraEnabled = true,
  bool micMuted = false,
  LocalMediaSessionPhase phase = LocalMediaSessionPhase.ready,
  bool? hasCameraTrack,
  bool hasMicrophoneTrack = true,
}) {
  return LiveClassroomTeacherControlsState(
    runtimeEnabled: true,
    phase: phase,
    cameras: const [
      LocalMediaDevice(
        id: 'camera-front',
        label: 'Front camera',
        kind: LocalMediaDeviceKind.camera,
      ),
      LocalMediaDevice(
        id: 'camera-side',
        label: 'Side camera',
        kind: LocalMediaDeviceKind.camera,
      ),
    ],
    microphones: const [
      LocalMediaDevice(
        id: 'microphone-built-in',
        label: 'Built-in microphone',
        kind: LocalMediaDeviceKind.microphone,
      ),
      LocalMediaDevice(
        id: 'microphone-desk',
        label: 'Desk microphone',
        kind: LocalMediaDeviceKind.microphone,
      ),
    ],
    selectedCameraId: 'camera-front',
    selectedMicrophoneId: 'microphone-built-in',
    cameraEnabled: cameraEnabled,
    microphoneEnabled: true,
    microphoneMuted: micMuted,
    hasCameraTrack: hasCameraTrack ?? cameraEnabled,
    hasMicrophoneTrack: hasMicrophoneTrack,
  );
}

final class _FakeTeacherLiveControlCommands
    implements LiveClassroomTeacherControlCommands {
  final List<bool> cameraEnabledValues = [];
  final List<bool> microphoneMutedValues = [];
  int cameraSwitchCalls = 0;
  int microphoneSwitchCalls = 0;
  Completer<void>? cameraToggleCompleter;
  Object? cameraToggleError;

  @override
  Future<void> setCameraEnabled(bool enabled) async {
    cameraEnabledValues.add(enabled);
    final error = cameraToggleError;
    if (error != null) throw error;
    await cameraToggleCompleter?.future;
  }

  @override
  Future<void> setMicrophoneMuted(bool muted) async {
    microphoneMutedValues.add(muted);
  }

  @override
  Future<void> switchCamera() async {
    cameraSwitchCalls += 1;
  }

  @override
  Future<void> switchMicrophone() async {
    microphoneSwitchCalls += 1;
  }
}
