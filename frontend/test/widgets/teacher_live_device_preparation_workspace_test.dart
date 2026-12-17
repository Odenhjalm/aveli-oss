import 'package:aveli/shared/media/processing/video_effects_observation.dart';
import 'package:aveli/shared/media/processing/video_processing_pipeline.dart';
import 'dart:async';
import 'package:dio/dio.dart';
import 'package:flutter/services.dart';
import 'package:aveli/core/bootstrap/app_version_check.dart';
import 'package:aveli/features/classrooms/application/live_classroom_preflight_controller.dart';
import 'package:aveli/features/classrooms/presentation/live_classroom_reload_guard.dart';
import 'package:flutter/material.dart';
import 'live_classroom_video_effects_controls_test.dart'
    show
        LiveBackgroundControlsTestRig,
        createLiveBackgroundControlsTestRig,
        LiveBackgroundPreparationTestPort,
        unavailableOwnerTrialOverride,
        liveBackgroundTeacherTestAccess,
        liveBackgroundPreparedTestResources;
import 'package:aveli/features/auth/application/user_access_provider.dart';
import 'package:aveli/features/classrooms/application/live_classroom_effect_preparation_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_teacher_publish_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_video_effects_controller.dart';
import 'package:aveli/features/classrooms/application/teacher_presence_assets_controller.dart';
import 'package:aveli/shared/media/processing/livekit_video_processing_mode_controller.dart';
import 'package:aveli/shared/media/processing/video_processing_capability.dart';
import 'package:aveli/shared/media/processing/video_processing_mode_controller.dart';
import 'package:aveli/shared/media/processing/video_effects_resource_preparation.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/classrooms/data/live_background_runtime_repository.dart';
import '../unit/live_background_runtime_repository_test.dart'
    show LiveBackgroundTestRepository, liveBackgroundPreflightTestPayload;
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/classrooms/presentation/live_classroom_video_effects_controls.dart';
import 'package:aveli/features/classrooms/presentation/live_classroom_video_surfaces.dart';
import 'package:aveli/features/studio/presentation/teacher_live_device_preparation.dart';

void main() {
  for (final width in [390.0, 1200.0]) {
    testWidgets(
      'preparation renders catalog observation honestly at $width / 1.6',
      (tester) async {
        var now = Duration.zero;
        final bus = VideoEffectsObservationBus(now: () => now);
        final repo = LiveBackgroundPreflightTestRepository(available: true);
        final preflight = LiveClassroomPreflightController(
          versionCheck: LiveBackgroundVersionTestCheck(),
          repository: repo,
          isCurrent: () => true,
          observationBus: bus,
        );
        final devices = _FakeTeacherLiveDevicePreparationController();
        await _pumpWorkspace(
          tester,
          devices,
          preflight: preflight,
          size: Size(width, 1400),
          textScaler: const TextScaler.linear(1.6),
        );
        final status = find.byKey(
          const ValueKey('teacher-live-effect-observation'),
        );
        expect(
          tester.widget<Text>(status).data,
          'Ingen bakgrundseffekt är vald.',
        );
        preflight.updateMediaContext(
          cameraEnabled: false,
          rawTrackIdentity: null,
          requestedMode: VirtualBackgroundMode.image,
          configurationIdentity: 'image',
          modeFailed: false,
        );
        await tester.pump();
        expect(
          tester.widget<Text>(status).data,
          'Slå på kameran för att kontrollera bakgrundseffekten.',
        );
        final raw = Object();
        preflight.updateMediaContext(
          cameraEnabled: true,
          rawTrackIdentity: raw,
          requestedMode: VirtualBackgroundMode.image,
          configurationIdentity: 'image',
          modeFailed: false,
          effectCommitted: true,
        );
        final identity = VideoEffectsObservationIdentity(
          inputGeneration: videoEffectsObservationInputGeneration(raw),
          processorGeneration: 10,
          configurationGeneration: 11,
          mode: VirtualBackgroundMode.image,
        );
        bus.add(
          VideoEffectsObservation(
            identity: identity,
            kind: VideoEffectsObservationKind.starting,
            stage: VideoEffectsObservationStage.module,
            occurredAt: now,
          ),
        );
        await tester.pump();
        expect(
          tester.widget<Text>(status).data,
          'Kontrollerar bakgrundseffekten…',
        );
        bus.add(
          VideoEffectsObservation(
            identity: identity,
            kind: VideoEffectsObservationKind.frame,
            stage: VideoEffectsObservationStage.output,
            occurredAt: now,
            frameSequence: 1,
            maskSequence: 1,
          ),
        );
        await tester.pump();
        expect(
          tester.widget<Text>(status).data,
          'Bakgrundseffekten bearbetar kamerabilden.',
        );
        now = const Duration(seconds: 3);
        await tester.pump(const Duration(seconds: 3));
        expect(
          tester.widget<Text>(status).data,
          'Bakgrundseffekten har slutat bearbeta kamerabilden. Du kan fortsätta utan effekt och försöka igen.',
        );
        expect(devices.startCalls, 1);
        expect(devices.cameraToggleChanges, 0);
        expect(tester.takeException(), isNull);
        await tester.pumpWidget(const SizedBox.shrink());
        await tester.pump();
        bus.dispose();
        repo.dispose();
      },
    );
  }

  for (final width in [390.0, 1200.0]) {
    testWidgets(
      'version reload uses backend label and keyboard at $width / 1.6',
      (tester) async {
        final guard = LiveClassroomReloadGuard();
        final devices = _FakeTeacherLiveDevicePreparationController();
        final check = LiveBackgroundVersionTestCheck();
        var reloaded = 0;
        await _pumpWorkspace(
          tester,
          devices,
          reloadGuard: guard,
          versionCheck: check,
          reload: () => reloaded++,
          size: Size(width, 1400),
          textScaler: const TextScaler.linear(1.6),
        );
        final update = find.byKey(const ValueKey('teacher-live-update-app'));
        expect(find.text('Det finns en ny appversion.'), findsOneWidget);
        expect(tester.widget<FilledButton>(update).onPressed, isNotNull);
        await tester.ensureVisible(update);
        await tester.pump();
        final buttonContext = tester.element(update);
        Focus.of(buttonContext).requestFocus();
        for (var i = 0; i < 50; i++) {
          final focused = FocusManager.instance.primaryFocus?.context;
          if (focused != null &&
              (identical(focused, buttonContext) ||
                  focused.findAncestorWidgetOfExactType<FilledButton>()?.key ==
                      const ValueKey('teacher-live-update-app'))) {
            break;
          }
          await tester.sendKeyEvent(LogicalKeyboardKey.tab);
          await tester.pump();
        }
        await tester.sendKeyEvent(LogicalKeyboardKey.enter);
        await tester.runAsync(() => Future<void>.delayed(Duration.zero));
        await tester.pump();
        expect(reloaded, 1);
        expect(check.calls, 1);
        expect(devices.startCalls, 1);
        expect(devices.cameraToggleChanges, 0);
        expect(tester.getSize(update).height, greaterThanOrEqualTo(48));
        expect(tester.takeException(), isNull);
        await tester.pumpWidget(const SizedBox.shrink());
        guard.dispose();
      },
    );
  }
  testWidgets(
    'edit-revert while cleanup waits cancels reload; explicit next try succeeds',
    (tester) async {
      final guard = LiveClassroomReloadGuard();
      final held = Completer<void>();
      final controller = LiveClassroomPreflightController(
        versionCheck: LiveBackgroundVersionTestCheck(),
        repository: LiveBackgroundPreflightTestRepository(available: true),
        isCurrent: () => true,
        cancelResources: () => held.future,
      );
      var reloaded = 0;
      await _pumpWorkspace(
        tester,
        _FakeTeacherLiveDevicePreparationController(),
        reloadGuard: guard,
        preflight: controller,
        reload: () => reloaded++,
      );
      final update = find.byKey(const ValueKey('teacher-live-update-app'));
      await tester.ensureVisible(update);
      await tester.tap(update);
      await tester.pump();
      expect(find.text('Uppdaterar sidan…'), findsOneWidget);
      final intent = guard.beginOperation();
      intent.finish();
      held.complete();
      await tester.pump();
      await tester.pump();
      expect(reloaded, 0);
      await tester.tap(update);
      await tester.pump();
      expect(reloaded, 1);
      await tester.pumpWidget(const SizedBox.shrink());
      guard.dispose();
    },
  );
  testWidgets(
    'unknown version or missing extension never offers reload and retains v1 devices',
    (tester) async {
      final devices = _FakeTeacherLiveDevicePreparationController();
      await _pumpWorkspace(
        tester,
        devices,
        versionCheck: LiveBackgroundVersionTestCheck(AppVersionStatus.unknown),
      );
      expect(
        find.text(
          'Appversionen kunde inte kontrolleras. Du kan fortsätta med kamera och mikrofon.',
        ),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey('teacher-live-update-app')),
        findsNothing,
      );
      expect(find.byKey(teacherLiveCameraToggleKey), findsOneWidget);
      await tester.pumpWidget(const SizedBox.shrink());
      await _pumpWorkspace(tester, devices);
      expect(
        find.byKey(const ValueKey('teacher-live-version-panel')),
        findsNothing,
      );
      expect(find.byKey(teacherLiveCameraToggleKey), findsOneWidget);
    },
  );
  testWidgets(
    'reload exception shows catalog recovery and releases the ticket',
    (tester) async {
      final guard = LiveClassroomReloadGuard();
      await _pumpWorkspace(
        tester,
        _FakeTeacherLiveDevicePreparationController(),
        reloadGuard: guard,
        versionCheck: LiveBackgroundVersionTestCheck(),
        reload: () => throw StateError('fixture'),
      );
      final update = find.byKey(const ValueKey('teacher-live-update-app'));
      await tester.ensureVisible(update);
      await tester.tap(update);
      await tester.runAsync(() => Future<void>.delayed(Duration.zero));
      await tester.pump();
      expect(
        find.text(
          'Sidan kunde inte uppdateras. Försök igen när det är säkert att lämna sidan.',
        ),
        findsOneWidget,
      );
      expect(tester.widget<FilledButton>(update).onPressed, isNotNull);
      await tester.pumpWidget(const SizedBox.shrink());
      guard.dispose();
    },
  );

  testWidgets(
    'actual preparation workspace warms resources without extra device or activation actions',
    (tester) async {
      final rig = createLiveBackgroundControlsTestRig();
      addTearDown(rig.dispose);
      final devices = _FakeTeacherLiveDevicePreparationController();
      final port = LiveBackgroundPreparationTestPort();
      await _pumpWorkspace(
        tester,
        devices,
        effectsRig: rig,
        preparationPort: port,
        size: const Size(900, 1200),
      );
      expect(port.requests, hasLength(1));
      expect(find.text('Förbereder bakgrund…'), findsOneWidget);
      expect(
        devices.startCalls,
        1,
        reason: 'The workspace already starts device preparation once.',
      );
      expect(devices.cameraToggleChanges, 0);
      port.responses.single.complete(liveBackgroundPreparedTestResources);
      await tester.pump();
      await tester.pump();
      expect(find.text('Bakgrunden är förberedd.'), findsOneWidget);
      expect(
        rig.modeController.currentState.phase,
        VideoProcessingModePhase.none,
      );
      expect(rig.presenceAssetsController.activationModes, isEmpty);
      expect(rig.imageDriver.initializeCalls, 0);
      expect(rig.publishSyncCalls, 0);
      expect(devices.startCalls, 1);
      expect(devices.cameraToggleChanges, 0);
      expect(devices.microphoneMuted, false);
      expect(find.byKey(teacherLiveCameraPreviewKey), findsOneWidget);
      Object? exception;
      while ((exception = tester.takeException()) != null) {
        if (exception is NetworkImageLoadException) continue;
        throw exception!;
      }
    },
  );

  testWidgets(
    'mounts Teacher Presence around the existing preview before devices',
    (tester) async {
      final controller = _FakeTeacherLiveDevicePreparationController();
      await _pumpWorkspace(tester, controller);

      final preparation = find.byKey(teacherLiveDevicePreparationWorkspaceKey);
      final presence = find.byKey(teacherPresenceWorkspaceKey);
      final stagePreview = find.byKey(teacherLiveStagePreviewKey);
      final processedPreview = find.byKey(teacherPresenceProcessedPreviewKey);

      expect(preparation, findsOneWidget);
      expect(presence, findsOneWidget);
      expect(
        find.descendant(
          of: presence,
          matching: find.byKey(teacherPresenceWorkspaceTitleKey),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: presence,
          matching: find.byKey(teacherPresenceWorkspaceContextKey),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(of: presence, matching: find.text('Lärarnärvaro')),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: presence,
          matching: find.text('Visuell identitet inför live.'),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: presence,
          matching: find.byKey(teacherPresenceModeSelectorKey),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(of: presence, matching: find.text('Närvaroläge')),
        findsOneWidget,
      );
      expect(
        find.descendant(of: presence, matching: find.text('Kamera')),
        findsOneWidget,
      );
      expect(
        find.descendant(of: presence, matching: find.text('Bakgrundsoskärpa')),
        findsOneWidget,
      );
      expect(
        find.descendant(of: presence, matching: find.text('Bakgrundsbild')),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: presence,
          matching: find.byKey(liveClassroomVideoEffectsDisableButtonKey),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: presence,
          matching: find.byKey(liveClassroomVideoEffectsBlurButtonKey),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: presence,
          matching: find.byKey(liveClassroomVideoEffectsImageButtonKey),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: presence,
          matching: find.byKey(teacherLiveCameraPreviewKey),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: presence,
          matching: find.byKey(teacherLiveStagePreviewKey),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: stagePreview,
          matching: find.byKey(liveClassroomVideoEffectsControlsKey),
        ),
        findsNothing,
      );
      expect(
        find.descendant(
          of: presence,
          matching: find.byKey(teacherPresenceProcessedPreviewKey),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: presence,
          matching: find.byKey(teacherLiveVideoSurfaceKey),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: processedPreview,
          matching: find.byKey(teacherLiveVideoSurfaceKey),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: presence,
          matching: find.byKey(liveClassroomVideoEffectsControlsKey),
        ),
        findsOneWidget,
      );
      expect(find.byKey(liveClassroomVideoEffectsControlsKey), findsOneWidget);
      expect(
        find.descendant(
          of: presence,
          matching: find.byKey(teacherPresenceLearnerVisibleLabelKey),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: presence,
          matching: find.text(
            'Det eleverna kommer att se när livelektionen börjar.',
          ),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: presence,
          matching: find.byKey(teacherPresenceExplanationKey),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: presence,
          matching: find.text(
            'Förhandsvisningen visar hur du kommer att se ut i livelektionen.',
          ),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: presence,
          matching: find.byKey(teacherPresenceReservedModesKey),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: presence,
          matching: find.text('Närvarobild · inte tillgänglig'),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: presence,
          matching: find.text('AI-närvaro · inte tillgänglig'),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: presence,
          matching: find.text('Avatar · inte tillgänglig'),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: presence,
          matching: find.text('Offlinenärvaro · inte tillgänglig'),
        ),
        findsOneWidget,
      );

      expect(
        find.descendant(
          of: presence,
          matching: find.byKey(teacherLiveCameraSelectKey),
        ),
        findsNothing,
      );
      expect(
        find.descendant(
          of: presence,
          matching: find.byKey(teacherLiveMicrophoneSelectKey),
        ),
        findsNothing,
      );
      expect(
        find.descendant(
          of: presence,
          matching: find.byKey(teacherLiveSpeakerSelectKey),
        ),
        findsNothing,
      );
      expect(
        find.descendant(
          of: preparation,
          matching: find.byKey(teacherLiveCameraSelectKey),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: preparation,
          matching: find.byKey(teacherLiveMicrophoneSelectKey),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: preparation,
          matching: find.byKey(teacherLiveSpeakerSelectKey),
        ),
        findsOneWidget,
      );

      expect(controller.startCalls, 1);
    },
  );

  testWidgets('preserves existing Teacher Preparation device actions', (
    tester,
  ) async {
    final controller = _FakeTeacherLiveDevicePreparationController();
    await _pumpWorkspace(tester, controller);

    final cameraToggle = find.byKey(teacherLiveCameraToggleKey);
    await tester.ensureVisible(cameraToggle);
    await tester.pump();
    await tester.tap(cameraToggle);
    await tester.pump();

    expect(controller.cameraToggleChanges, 1);
    expect(controller.cameraEnabled, isFalse);
    expect(find.byKey(teacherPresenceWorkspaceKey), findsOneWidget);
    expect(find.byKey(teacherLiveCameraPreviewKey), findsOneWidget);
  });

  testWidgets('preparation remains operable at 200 percent text scaling', (
    tester,
  ) async {
    final controller = _FakeTeacherLiveDevicePreparationController();
    await _pumpWorkspace(
      tester,
      controller,
      size: const Size(390, 1400),
      textScaler: const TextScaler.linear(2),
    );

    for (final key in [
      teacherLiveCameraToggleKey,
      teacherLiveMicrophoneToggleKey,
    ]) {
      await tester.ensureVisible(find.byKey(key));
      expect(tester.getSize(find.byKey(key)).height, greaterThanOrEqualTo(48));
    }
    final videoStatus = tester
        .widgetList<Semantics>(find.byType(Semantics))
        .where(
          (widget) =>
              widget.properties.label == 'Din kamera förbereds.' ||
              widget.properties.label == 'Din kamera visas i klassrummet.',
        );
    expect(videoStatus, hasLength(1));
    expect(tester.takeException(), isNull);
  });
}

Future<void> _pumpWorkspace(
  WidgetTester tester,
  _FakeTeacherLiveDevicePreparationController controller, {
  Size? size,
  TextScaler? textScaler,
  LiveBackgroundControlsTestRig? effectsRig,
  VideoEffectsResourcePreparation? preparationPort,
  LiveClassroomReloadGuard? reloadGuard,
  LiveBackgroundVersionTestCheck? versionCheck,
  VoidCallback? reload,
  LiveClassroomPreflightController? preflight,
}) async {
  if (size != null) {
    tester.view.physicalSize = size;
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
  }
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        authSessionScopeProvider.overrideWithValue(
          const AuthSessionScope.authenticated(
            userId: 'teacher-1',
            generation: 1,
          ),
        ),
        liveBackgroundRuntimeRepositoryProvider.overrideWithValue(
          LiveBackgroundPreflightTestRepository(
            available: versionCheck != null || preflight != null,
          ),
        ),
        if (versionCheck != null)
          appVersionCheckProvider.overrideWithValue(() => versionCheck),
        if (reload != null) appVersionReloadProvider.overrideWithValue(reload),
        if (preflight != null)
          liveClassroomPreflightControllerProvider(
            'classroom-1',
          ).overrideWith((ref) => preflight),
        if (effectsRig != null) ...[
          unavailableOwnerTrialOverride(),
          userAccessProvider.overrideWithValue(liveBackgroundTeacherTestAccess),
          liveClassroomTeacherPublishFeatureFlagProvider.overrideWithValue(
            true,
          ),
          videoProcessingRuntimeEffectsFeatureFlagProvider.overrideWithValue(
            true,
          ),
          videoProcessingCapabilityProvider.overrideWithValue(
            effectsRig.capability,
          ),
          liveKitVideoProcessingModeControllerProvider.overrideWith(
            (ref) => effectsRig.modeController,
          ),
          liveClassroomVideoEffectsControllerProvider(
            'classroom-1',
          ).overrideWithValue(effectsRig.effectsController),
          teacherPresenceAssetsControllerProvider.overrideWith(
            () => effectsRig.presenceAssetsController,
          ),
          videoEffectsResourcePreparationFactoryProvider.overrideWithValue(
            () => preparationPort!,
          ),
        ],
        teacherLiveDevicePreparationControllerProvider.overrideWithValue(
          controller,
        ),
      ],
      child: MaterialApp(
        builder: textScaler == null
            ? null
            : (context, child) => MediaQuery(
                data: MediaQuery.of(context).copyWith(textScaler: textScaler),
                child: child!,
              ),
        home: LiveClassroomReloadScope(
          guard: reloadGuard ?? LiveClassroomReloadGuard(),
          child: Scaffold(
            body: SingleChildScrollView(
              child: TeacherLiveDevicePreparationWorkspace(
                classroomId: 'classroom-1',
                backendReadinessLabel: 'Live planerad',
                backendReadinessHelp:
                    'Du kan förbereda eller starta när klassrummet är redo.',
              ),
            ),
          ),
        ),
      ),
    ),
  );
  await tester.pump();
  await tester.pump();
}

class LiveBackgroundPreflightTestRepository
    extends LiveBackgroundTestRepository {
  LiveBackgroundPreflightTestRepository({this.available = false});
  final bool available;
  @override
  Future<LiveBackgroundPreflightSurface> fetchPreflightSurface({
    CancelToken? cancelToken,
  }) async {
    if (!available) throw StateError('preflight extension unavailable');
    return LiveBackgroundPreflightSurface.fromJson(
      liveBackgroundPreflightTestPayload(),
    );
  }
}

class LiveBackgroundVersionTestCheck extends AppVersionCheck {
  LiveBackgroundVersionTestCheck([this.status = AppVersionStatus.available]);
  AppVersionStatus status;
  int calls = 0;
  @override
  Future<AppVersionStatus> check() async {
    calls++;
    return status;
  }

  @override
  void cancel() {}
}

class _FakeTeacherLiveDevicePreparationController
    implements TeacherLiveDevicePreparationController {
  int startCalls = 0;
  int cameraToggleChanges = 0;
  bool cameraEnabled = true;
  bool microphoneMuted = false;

  @override
  Future<TeacherLiveDevicePreparationSnapshot> start() async {
    startCalls += 1;
    return _snapshot();
  }

  @override
  Future<TeacherLiveDevicePreparationSnapshot> selectCamera(
    String deviceId,
  ) async {
    return _snapshot();
  }

  @override
  Future<TeacherLiveDevicePreparationSnapshot> selectMicrophone(
    String deviceId,
  ) async {
    return _snapshot();
  }

  @override
  Future<TeacherLiveDevicePreparationSnapshot> selectSpeaker(
    String deviceId,
  ) async {
    return _snapshot();
  }

  @override
  Future<TeacherLiveDevicePreparationSnapshot> setCameraEnabled(
    bool enabled,
  ) async {
    cameraEnabled = enabled;
    cameraToggleChanges += 1;
    return _snapshot();
  }

  @override
  Future<TeacherLiveDevicePreparationSnapshot> setMicrophoneMuted(
    bool muted,
  ) async {
    microphoneMuted = muted;
    return _snapshot();
  }

  @override
  Future<void> dispose() async {}

  TeacherLiveDevicePreparationSnapshot _snapshot() {
    return TeacherLiveDevicePreparationSnapshot(
      cameras: const [
        TeacherLiveDevice(
          id: 'camera-built-in',
          label: 'Inbyggd kamera',
          kind: TeacherLiveDeviceKind.camera,
        ),
      ],
      microphones: const [
        TeacherLiveDevice(
          id: 'mic-built-in',
          label: 'Inbyggd mikrofon',
          kind: TeacherLiveDeviceKind.microphone,
        ),
      ],
      speakers: const [
        TeacherLiveDevice(
          id: 'speaker-computer',
          label: 'Datorhögtalare',
          kind: TeacherLiveDeviceKind.speaker,
        ),
      ],
      selectedCameraId: 'camera-built-in',
      selectedMicrophoneId: 'mic-built-in',
      selectedSpeakerId: 'speaker-computer',
      cameraEnabled: cameraEnabled,
      microphoneMuted: microphoneMuted,
      previewActive: cameraEnabled,
    );
  }
}
