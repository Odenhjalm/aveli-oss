import 'package:aveli/core/bootstrap/app_version_check.dart';
import 'package:aveli/features/classrooms/application/live_classroom_preflight_controller.dart';
import 'package:aveli/features/classrooms/presentation/live_classroom_reload_guard.dart';
import 'teacher_live_device_preparation_workspace_test.dart'
    show LiveBackgroundPreflightTestRepository, LiveBackgroundVersionTestCheck;
import 'package:aveli/shared/media/capture/livekit_local_media_capture_driver.dart';
import 'package:aveli/shared/media/processing/video_processing_mode_controller.dart';
import 'dart:async';
import 'package:file_picker/file_picker.dart';
import 'live_classroom_video_effects_controls_test.dart'
    show createLiveBackgroundControlsTestRig, LiveBackgroundProductionTestRig;
import 'package:aveli/features/classrooms/application/live_classroom_video_effects_controller.dart';
import 'package:aveli/shared/media/processing/livekit_video_processing_mode_controller.dart';
import 'package:aveli/shared/media/processing/background_image_replacement_processor.dart';
import 'package:aveli/shared/media/processing/video_processing_capability.dart';
import 'dart:convert';
import 'dart:io';
import 'dart:ui' show SemanticsAction;

import 'package:flutter/material.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/classrooms/data/live_background_runtime_repository.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:livekit_client/livekit_client.dart' as livekit;

import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/features/classrooms/application/classroom_entry_view_provider.dart';
import 'package:aveli/features/classrooms/application/live_classroom_teacher_publish_controller.dart';
import 'package:aveli/features/classrooms/application/teacher_presence_assets_controller.dart';
import 'package:aveli/features/classrooms/data/teacher_presence_assets_repository.dart';
import 'package:aveli/features/classrooms/application/classroom_state_delivery_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_join_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_runtime_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_transport_controller.dart';
import 'package:aveli/features/classrooms/application/live_conversation_socket_controller.dart';
import 'package:aveli/features/classrooms/data/classroom_entry_view_repository.dart';
import 'package:aveli/features/classrooms/data/live_conversation_delivered_message.dart';
import 'package:aveli/features/classrooms/data/live_conversation_socket_boundary.dart';
import 'package:aveli/features/classrooms/data/live_classroom_transport_authority_repository.dart';
import 'package:aveli/features/classrooms/data/live_classroom_teacher_publish_boundary.dart';
import 'package:aveli/features/classrooms/data/livekit_room_transport_boundary.dart';
import 'package:aveli/features/classrooms/presentation/live_classroom_connection_feedback.dart';
import 'package:aveli/features/classrooms/presentation/live_classroom_permission_recovery_panel.dart';
import 'package:aveli/features/classrooms/presentation/live_classroom_teacher_controls.dart';
import 'package:aveli/features/classrooms/presentation/live_classroom_video_effects_controls.dart';
import 'package:aveli/features/classrooms/presentation/live_classroom_video_surfaces.dart';
import 'package:aveli/features/classrooms/presentation/live_conversation_register.dart';
import 'package:aveli/features/studio/application/studio_providers.dart';
import 'package:aveli/features/studio/data/studio_models.dart';
import 'package:aveli/features/studio/data/studio_repository.dart';
import 'package:aveli/features/studio/presentation/teacher_classroom_page.dart';
import 'package:aveli/features/studio/presentation/teacher_live_device_preparation.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';
import 'package:aveli/shared/widgets/app_avatar.dart';

const AppRenderInputs _testAppRenderInputs = AppRenderInputs(
  brand: BrandRenderInputs(
    logo: BrandLogoRenderInput(resolvedUrl: 'https://cdn.test/logo.png'),
  ),
  ui: UiRenderInputs(
    backgrounds: UiBackgroundRenderInputs(
      defaultBackground: UiBackgroundRenderInput(
        resolvedUrl: 'https://cdn.test/default.jpg',
      ),
      lesson: UiBackgroundRenderInput(
        resolvedUrl: 'https://cdn.test/lesson.jpg',
      ),
      observatory: UiBackgroundRenderInput(
        resolvedUrl: 'https://cdn.test/observatory.jpg',
      ),
    ),
  ),
);

void main() {
  for (final width in [390.0, 1200.0]) {
    testWidgets(
      'actual parent version controls fit $width at text1.6',
      (tester) async {
        await _pumpTeacherClassroom(
          tester,
          size: Size(width, 1400),
          textScaler: const TextScaler.linear(1.6),
          extraOverrides: [
            liveBackgroundRuntimeRepositoryProvider.overrideWithValue(
              LiveBackgroundPreflightTestRepository(available: true),
            ),
            appVersionCheckProvider.overrideWithValue(
              () => LiveBackgroundVersionTestCheck(),
            ),
          ],
        );
        final update = find.byKey(const ValueKey('teacher-live-update-app'));
        await tester.ensureVisible(update);
        await tester.pump();
        expect(tester.widget<FilledButton>(update).onPressed, isNotNull);
        expect(tester.getSize(update).height, greaterThanOrEqualTo(48));
        expect(find.text('Det finns en ny appversion.'), findsOneWidget);
        _drainNetworkImageExceptions(tester);
        expect(tester.takeException(), isNull);
      },
    );
  }
  testWidgets(
    'auth change before next frame rejects reload from old page',
    (tester) async {
      final cleanup = Completer<void>();
      var reloads = 0;
      final auth = StateProvider(
        (ref) => const AuthSessionScope.authenticated(
          userId: 'teacher-1',
          generation: 1,
        ),
      );
      final preflight = LiveClassroomPreflightController(
        versionCheck: LiveBackgroundVersionTestCheck(),
        repository: LiveBackgroundPreflightTestRepository(available: true),
        isCurrent: () => true,
        cancelResources: () => cleanup.future,
      );
      await _pumpTeacherClassroom(
        tester,
        extraOverrides: [
          authSessionScopeProvider.overrideWith((ref) => ref.watch(auth)),
          liveClassroomPreflightControllerProvider(
            'classroom-1',
          ).overrideWith((ref) => preflight),
          appVersionReloadProvider.overrideWithValue(() => reloads++),
        ],
      );
      final element = tester.element(
        find.byType(TeacherLiveDevicePreparationWorkspace),
      );
      final guard = LiveClassroomReloadScope.maybeOf(element)!;
      expect(guard.canReload, isTrue);
      final container = ProviderScope.containerOf(element);
      final update = find.byKey(const ValueKey('teacher-live-update-app'));
      await tester.ensureVisible(update);
      await tester.tap(update);
      await tester.pump();
      container.read(auth.notifier).state = const AuthSessionScope.anonymous();
      cleanup.complete();
      await tester.idle();
      expect(reloads, 0);
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pump();
      _drainNetworkImageExceptions(tester);
    },
  );

  testWidgets(
    'audience-only draft survives canonical update and blocks reload',
    (tester) async {
      final repo = _FakeStudioRepository()
        ..entryViewPayload = _entryView(nextGathering: _scheduledGathering());
      await _pumpTeacherClassroom(
        tester,
        repository: repo,
        extraOverrides: [
          liveBackgroundRuntimeRepositoryProvider.overrideWithValue(
            LiveBackgroundPreflightTestRepository(available: true),
          ),
          appVersionCheckProvider.overrideWithValue(
            () => LiveBackgroundVersionTestCheck(),
          ),
        ],
      );
      await tester.ensureVisible(
        find.byKey(const ValueKey('next-gathering-audience-section')),
      );
      await tester.tap(find.text('Målgrupp'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Healing'));
      await tester.pumpAndSettle();
      final update = find.byKey(const ValueKey('teacher-live-update-app'));
      expect(tester.widget<FilledButton>(update).onPressed, isNull);
      final container = ProviderScope.containerOf(
        tester.element(find.byType(TeacherClassroomPage)),
      );
      repo.entryViewPayload = _entryView(
        nextGathering: _scheduledGathering(title: 'New canonical title'),
      );
      container.invalidate(classroomEntryViewProvider('classroom-1'));
      await tester.pump();
      await tester.pump();
      expect(
        tester
            .widget<CheckboxListTile>(
              find.byKey(
                const ValueKey(
                  'gathering-audience-course-family-course-family-healing',
                ),
              ),
            )
            .value,
        isTrue,
      );
      expect(tester.widget<FilledButton>(update).onPressed, isNull);
      _drainNetworkImageExceptions(tester);
    },
  );
  testWidgets(
    'actual material picker holds reload before upload begins',
    (tester) async {
      final picker = _HeldReloadFilePicker();
      FilePicker? previous;
      try {
        previous = FilePicker.platform;
      } catch (_) {}
      FilePicker.platform = picker;
      addTearDown(() {
        if (previous != null) {
          FilePicker.platform = previous;
        } else {
          FilePickerIO.registerWith();
        }
      });
      await _pumpTeacherClassroom(
        tester,
        extraOverrides: [
          liveBackgroundRuntimeRepositoryProvider.overrideWithValue(
            LiveBackgroundPreflightTestRepository(available: true),
          ),
          appVersionCheckProvider.overrideWithValue(
            () => LiveBackgroundVersionTestCheck(),
          ),
        ],
      );
      final update = find.byKey(const ValueKey('teacher-live-update-app'));
      expect(tester.widget<FilledButton>(update).onPressed, isNotNull);
      await tester.ensureVisible(find.text('Välj material'));
      await tester.tap(find.text('Välj material'));
      await tester.pump();
      expect(picker.calls, 1);
      expect(tester.widget<FilledButton>(update).onPressed, isNull);
      picker.result.complete(null);
      await tester.pump();
      await tester.pump();
      expect(tester.widget<FilledButton>(update).onPressed, isNotNull);
      _drainNetworkImageExceptions(tester);
    },
  );
  testWidgets('unknown live state blocks explicit reload', (
    tester,
  ) async {
    await _pumpTeacherClassroom(
      tester,
      payload: _entryView(
        liveState: const ClassroomLiveState(state: 'future_unknown'),
      ),
      extraOverrides: [
        liveBackgroundRuntimeRepositoryProvider.overrideWithValue(
          LiveBackgroundPreflightTestRepository(available: true),
        ),
        appVersionCheckProvider.overrideWithValue(
          () => LiveBackgroundVersionTestCheck(),
        ),
      ],
    );
    expect(
      tester
          .widget<FilledButton>(
            find.byKey(const ValueKey('teacher-live-update-app')),
          )
          .onPressed,
      isNull,
    );
    _drainNetworkImageExceptions(tester);
  });
  testWidgets(
    'fresh canonical state between cleanup and next frame rejects reload',
    (tester) async {
      final cleanup = Completer<void>();
      var reloads = 0;
      final canonical = StateProvider<ClassroomEntryViewPayload>(
        (ref) => _entryView(),
      );
      final preflight = LiveClassroomPreflightController(
        versionCheck: LiveBackgroundVersionTestCheck(),
        repository: LiveBackgroundPreflightTestRepository(available: true),
        isCurrent: () => true,
        cancelResources: () => cleanup.future,
      );
      await _pumpTeacherClassroom(
        tester,
        extraOverrides: [
          classroomEntryViewProvider.overrideWith(
            (ref, id) => ref.watch(canonical),
          ),
          liveClassroomPreflightControllerProvider(
            'classroom-1',
          ).overrideWith((ref) => preflight),
          appVersionReloadProvider.overrideWithValue(() => reloads++),
        ],
      );
      final container = ProviderScope.containerOf(
        tester.element(find.byType(TeacherClassroomPage)),
      );
      final update = find.byKey(const ValueKey('teacher-live-update-app'));
      await tester.ensureVisible(update);
      await tester.tap(update);
      await tester.pump();
      container.read(canonical.notifier).state = _entryView(
        liveState: const ClassroomLiveState(state: 'live'),
      );
      cleanup.complete();
      await tester.idle();
      expect(reloads, 0);
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pump();
      _drainNetworkImageExceptions(tester);
    },
  );

  testWidgets(
    'real parent version check creates no runtime owner and permits safe explicit reload',
    (tester) async {
      var reloads = 0;
      var rooms = 0;
      final check = LiveBackgroundVersionTestCheck();
      await _pumpTeacherClassroom(
        tester,
        extraOverrides: [
          liveBackgroundRuntimeRepositoryProvider.overrideWithValue(
            LiveBackgroundPreflightTestRepository(available: true),
          ),
          appVersionCheckProvider.overrideWithValue(() => check),
          appVersionReloadProvider.overrideWithValue(() => reloads++),
          liveClassroomTransportRoomBoundaryFactoryProvider.overrideWithValue(
            () {
              rooms++;
              return _FakeLiveClassroomRoomBoundary();
            },
          ),
        ],
      );
      final element = tester.element(
        find.byType(TeacherLiveDevicePreparationWorkspace),
      );
      final container = ProviderScope.containerOf(element);
      expect(
        container.exists(liveClassroomTransportSessionProvider('classroom-1')),
        isFalse,
      );
      expect(
        container.exists(
          liveClassroomTeacherPublishControllerProvider('classroom-1'),
        ),
        isFalse,
      );
      expect(rooms, 0);
      final update = find.byKey(const ValueKey('teacher-live-update-app'));
      expect(tester.widget<FilledButton>(update).onPressed, isNotNull);
      await tester.ensureVisible(update);
      await tester.tap(update);
      await tester.runAsync(() async {});
      await tester.pump();
      expect(reloads, 1);
      expect(check.calls, 1);
      expect(rooms, 0);
      _drainNetworkImageExceptions(tester);
    },
  );

  for (final field in [
    'teacher-board-draft-field',
    'course-material-title-field',
    'teacher-notification-message-field',
    'next-gathering-title-field',
  ]) {
    testWidgets(
      'real parent $field draft blocks update and edit-revert rejects pending reload',
      (tester) async {
        final held = Completer<void>();
        var reloads = 0;
        final preflight = LiveClassroomPreflightController(
          versionCheck: LiveBackgroundVersionTestCheck(),
          repository: LiveBackgroundPreflightTestRepository(available: true),
          isCurrent: () => true,
          cancelResources: () => held.future,
        );
        await _pumpTeacherClassroom(
          tester,
          extraOverrides: [
            liveClassroomPreflightControllerProvider(
              'classroom-1',
            ).overrideWith((ref) => preflight),
            appVersionReloadProvider.overrideWithValue(() => reloads++),
          ],
        );
        final update = find.byKey(const ValueKey('teacher-live-update-app'));
        final fieldRoot = find.byKey(ValueKey(field));
        final input = tester.widget(fieldRoot) is TextField
            ? fieldRoot
            : find.descendant(of: fieldRoot, matching: find.byType(TextField));
        final before = tester.widget<TextField>(input).controller!.text;
        await tester.ensureVisible(update);
        await tester.tap(update);
        await tester.pump();
        await tester.ensureVisible(input);
        await tester.enterText(input, 'unsaved draft');
        await tester.pump();
        expect(tester.widget<FilledButton>(update).onPressed, isNull);
        await tester.enterText(input, before);
        await tester.pump();
        held.complete();
        await tester.pump();
        await tester.pump();
        expect(reloads, 0);
        expect(tester.widget<FilledButton>(update).onPressed, isNotNull);
        _drainNetworkImageExceptions(tester);
      },
    );
  }

  testWidgets(
    'real parent lesson intent wins while reload cleanup waits',
    (tester) async {
      final cleanup = Completer<void>();
      final repo = _FakeStudioRepository()
        ..startLiveCompleter = Completer<StudioClassroomLiveLifecycleResult>();
      var reloads = 0;
      final preflight = LiveClassroomPreflightController(
        versionCheck: LiveBackgroundVersionTestCheck(),
        repository: LiveBackgroundPreflightTestRepository(available: true),
        isCurrent: () => true,
        cancelResources: () => cleanup.future,
      );
      await _pumpTeacherClassroom(
        tester,
        repository: repo,
        joinLive: false,
        payload: _entryView(
          liveState: const ClassroomLiveState(
            state: 'scheduled',
            gatheringId: 'gathering-1',
            allowedActions: ['start_live'],
          ),
        ),
        extraOverrides: [
          liveClassroomPreflightControllerProvider(
            'classroom-1',
          ).overrideWith((ref) => preflight),
          appVersionReloadProvider.overrideWithValue(() => reloads++),
        ],
      );
      final update = find.byKey(const ValueKey('teacher-live-update-app'));
      await tester.ensureVisible(update);
      await tester.tap(update);
      await tester.pump();
      final start = find.text('Starta livelektionen').last;
      await tester.ensureVisible(start);
      await tester.tap(start);
      await tester.pump();
      expect(repo.startLiveCalls, 1);
      cleanup.complete();
      await tester.pump();
      await tester.pump();
      expect(reloads, 0);
      repo.startLiveCompleter!.complete(
        _liveResult(
          state: 'live',
          gatheringId: 'gathering-1',
          allowedActions: ['end_live'],
        ),
      );
      await tester.pump();
      await tester.pump();
      expect(reloads, 0);
      _drainNetworkImageExceptions(tester);
    },
  );

  testWidgets(
    'latest recording state blocks update despite stale safe parent payload',
    (tester) async {
      final repo = _FakeStudioRepository(
        recordingResult: _recordingResult(
          status: 'recording',
          allowedActions: ['stop_recording'],
        ),
      );
      await _pumpTeacherClassroom(
        tester,
        repository: repo,
        joinLive: false,
        payload: _entryView(
          liveState: const ClassroomLiveState(
            state: 'scheduled',
            gatheringId: 'gathering-1',
            allowedActions: ['start_live'],
          ),
        ),
        extraOverrides: [
          liveBackgroundRuntimeRepositoryProvider.overrideWithValue(
            LiveBackgroundPreflightTestRepository(available: true),
          ),
          appVersionCheckProvider.overrideWithValue(
            () => LiveBackgroundVersionTestCheck(),
          ),
        ],
      );
      final update = find.byKey(const ValueKey('teacher-live-update-app'));
      expect(tester.widget<FilledButton>(update).onPressed, isNull);
      expect(
        find.text('Uppdatera sidan när lektionen är avslutad.'),
        findsOneWidget,
      );
      expect(repo.fetchRecordingStatusCalls, greaterThan(0));
      _drainNetworkImageExceptions(tester);
    },
  );

  for (final narrow in [false, true]) {
    testWidgets(
      'live parent exposes image chooser and keyboard switching ${narrow ? "390px scaled" : "wide"}',
      (tester) async {
        final rig = LiveBackgroundProductionTestRig();
        tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
          const MethodChannel('FlutterWebRTC.Method'),
          (_) => Completer<Object?>().future,
        );
        addTearDown(
          () => tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
            const MethodChannel('FlutterWebRTC.Method'),
            null,
          ),
        );
        await _pumpTeacherClassroom(
          tester,
          payload: _liveTeachingEntryView(),
          size: Size(narrow ? 390 : 1200, 1800),
          textScaler: TextScaler.linear(narrow ? 1.6 : 1),
          disableAnimations: true,
          extraOverrides: rig.overrides,
        );
        final container = ProviderScope.containerOf(
          tester.element(find.byType(TeacherClassroomPage)),
        );
        await container
            .read(liveClassroomTransportSessionProvider('classroom-1'))
            .controller
            .connect();
        final session = container.read(
          liveKitLocalMediaSessionProvider.notifier,
        );
        await session.start();
        await tester.pump();
        final rawCamera = session.state.cameraTrack!.rawTrack;
        final rawMicrophone = session.state.microphoneTrack!.rawTrack;
        final disclosure = find.byKey(
          const ValueKey<String>('teacher-shared-live-effects-disclosure'),
        );
        final header = find.byKey(
          const ValueKey<String>('live-background-disclosure-status'),
        );
        await Scrollable.ensureVisible(tester.element(header), alignment: 0.5);
        await tester.pump();
        expect(
          find.byKey(teacherPresenceAssetsPanelKey).hitTestable(),
          findsNothing,
        );
        await _focusWithKeyboard(tester, disclosure);
        await tester.sendKeyEvent(LogicalKeyboardKey.enter);
        await tester.pump(const Duration(milliseconds: 350));
        await tester.pump(const Duration(milliseconds: 350));
        final panel = find.byKey(teacherPresenceAssetsPanelKey);
        expect(panel, findsOneWidget);
        expect(find.text('Studio background'), findsOneWidget);
        expect(find.text('Second background'), findsOneWidget);
        for (final name in ['Studio background', 'Second background']) {
          final activate = find.byTooltip('Aktivera $name');
          await Scrollable.ensureVisible(
            tester.element(activate),
            alignment: 0.5,
          );
          await tester.pump();
          expect(activate.hitTestable(), findsOneWidget);
          await _focusWithKeyboard(tester, activate);
          await tester.sendKeyEvent(LogicalKeyboardKey.enter);
          for (var i = 0; i < 8; i++) {
            await tester.pump(const Duration(milliseconds: 1));
          }
          _drainNetworkImageExceptions(tester);
          final mode = container.read(
            liveKitVideoProcessingModeControllerProvider,
          );
          expect(mode.phase, VideoProcessingModePhase.imageReplacementEnabled);
          expect(
            mode.activeBackgroundImageAsset!.id,
            name == 'Studio background'
                ? 'presence-asset-1'
                : 'presence-asset-2',
          );
          expect(session.state.cameraTrack!.rawTrack, same(rawCamera));
          expect(session.state.microphoneTrack!.rawTrack, same(rawMicrophone));
        }
        expect(rig.configurations.length, 2);
        expect(rig.switchCalls, 1);
        expect(tester.takeException(), isNull);
        await tester.pumpWidget(const SizedBox());
        await tester.pump();
      },
    );
  }

  testWidgets(
    'T16 narrow scaled live header exposes status and keyboard retry after expansion',
    (tester) async {
      final rig = createLiveBackgroundControlsTestRig();
      addTearDown(rig.dispose);
      final semantics = tester.ensureSemantics();
      await _pumpTeacherClassroom(
        tester,
        payload: _liveTeachingEntryView(),
        size: const Size(390, 1800),
        textScaler: const TextScaler.linear(1.6),
        disableAnimations: true,
        extraOverrides: [
          liveClassroomTeacherPublishFeatureFlagProvider.overrideWithValue(
            true,
          ),
          liveBackgroundRuntimeRepositoryProvider.overrideWithValue(
            rig.runtimeRepository,
          ),
          videoProcessingCapabilityProvider.overrideWithValue(rig.capability),
          liveKitVideoProcessingModeControllerProvider.overrideWith(
            (ref) => rig.modeController,
          ),
          liveClassroomVideoEffectsControllerProvider(
            'classroom-1',
          ).overrideWithValue(rig.effectsController),
          teacherPresenceAssetsControllerProvider.overrideWith(
            () => rig.presenceAssetsController,
          ),
        ],
      );
      rig.imageDriver.initializeError = StateError('private-initialization');
      await expectLater(
        rig.effectsController.enableBackgroundImageReplacement(
          const BackgroundImageAsset(
            id: 'presence-asset-1',
            imageUrl:
                'https://api.test/api/teacher-presence/assets/presence-asset-1/render',
          ),
        ),
        throwsA(isA<LiveBackgroundEffectFailure>()),
      );
      await tester.pump();
      final header = find.byKey(
        const ValueKey<String>('live-background-disclosure-status'),
      );
      final disclosure = find.byKey(
        const ValueKey<String>('teacher-shared-live-effects-disclosure'),
      );
      await tester.ensureVisible(header);
      await tester.pump();
      expect(
        tester.widget<Text>(header).data,
        'Bakgrundseffekten kunde inte starta. Försök igen.',
      );
      expect(
        find.byKey(liveClassroomVideoEffectsRetryButtonKey).hitTestable(),
        findsNothing,
      );
      await _focusWithKeyboard(tester, disclosure);
      await tester.sendKeyEvent(LogicalKeyboardKey.enter);
      await tester.pump(const Duration(milliseconds: 300));
      final retry = find.byKey(liveClassroomVideoEffectsRetryButtonKey);
      await tester.ensureVisible(retry);
      await _focusWithKeyboard(tester, retry);
      expect(tester.getSize(retry).height, greaterThanOrEqualTo(48));
      expect(find.bySemanticsLabel('Försök igen'), findsWidgets);
      rig.imageDriver.initializeError = null;
      await tester.sendKeyEvent(LogicalKeyboardKey.enter);
      for (var i = 0; i < 6; i++) {
        await tester.pump(const Duration(milliseconds: 50));
      }
      expect(rig.imageDriver.initializeCalls, 2);
      expect(rig.imageDriver.assets.last.id, 'presence-asset-1');
      expect(
        tester.widget<Text>(header).data,
        'Bakgrundseffekten är vald. Slå på kameran för att använda den.',
      );
      _drainNetworkImageExceptions(tester);
      semantics.dispose();
    },
  );

  testWidgets(
    'T03 real teacher parent retains canonical library through live and accordion transitions',
    (tester) async {
      final assets = _LbgPresenceAssetsController();
      final repository = _FakeStudioRepository()
        ..entryViewPayload = _entryView(
          liveState: const ClassroomLiveState(
            state: 'scheduled',
            gatheringId: 'gathering-1',
            allowedActions: ['start_live'],
          ),
        );
      await _pumpTeacherClassroom(
        tester,
        repository: repository,
        joinLive: false,
        extraOverrides: [
          liveClassroomTeacherPublishFeatureFlagProvider.overrideWithValue(
            true,
          ),
          teacherPresenceAssetsControllerProvider.overrideWith(() => assets),
        ],
      );
      final container = ProviderScope.containerOf(
        tester.element(find.byType(TeacherClassroomPage)),
      );
      expect(
        find.byKey(teacherLiveDevicePreparationWorkspaceKey),
        findsOneWidget,
      );
      expect(assets.buildCalls, 1);
      final before = container
          .read(teacherPresenceAssetsControllerProvider)
          .requireValue;
      expect(
        before.backgroundCandidate?.presenceAssetId,
        'lbg-selected-background',
      );
      repository.entryViewPayload = _entryView(
        liveState: const ClassroomLiveState(
          state: 'live',
          gatheringId: 'gathering-1',
          allowedActions: ['end_live'],
        ),
      );
      container.invalidate(classroomEntryViewProvider('classroom-1'));
      for (var i = 0; i < 6; i += 1) {
        await tester.pump(const Duration(milliseconds: 100));
        _drainNetworkImageExceptions(tester);
      }
      expect(
        find.byKey(teacherLiveDevicePreparationWorkspaceKey),
        findsNothing,
      );
      expect(
        find.byKey(const ValueKey<String>('teacher-shared-live-workspace')),
        findsOneWidget,
      );
      final effects = find.byKey(
        const ValueKey<String>('teacher-shared-live-effects-disclosure'),
      );
      final tile = find
          .descendant(of: effects, matching: find.byType(ExpansionTile))
          .first;
      final tileContext = tester.element(
        find.descendant(
          of: tile,
          matching: find.byType(
            LiveClassroomVideoEffectsControls,
            skipOffstage: false,
          ),
          skipOffstage: false,
        ),
      );
      final expansion = ExpansibleController.of(tileContext);
      expansion.expand();
      await tester.pump(const Duration(milliseconds: 300));
      expansion.collapse();
      await tester.pump(const Duration(milliseconds: 300));
      expect(assets.buildCalls, 1);
      expect(assets.disposeCalls, 0);
      expect(
        identical(
          container.read(teacherPresenceAssetsControllerProvider).requireValue,
          before,
        ),
        isTrue,
      );
      expect(assets.activationCalls, 0);
      await tester.pumpWidget(const SizedBox());
      await tester.pump();
      expect(assets.disposeCalls, 1);
    },
  );

  _p279iRecordingControlsInvariant();
  _p279nPreparationNotice();
  _p291Step56RecordingEdgeRelocation();

  testWidgets('orders Teacher Classroom as one operating room workflow', (
    tester,
  ) async {
    await _pumpTeacherClassroom(tester);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 1));

    const workflowKeys = [
      'teacher-board-controls',
      'next-gathering-controls',
      'teacher-live-scene',
      'recording-controls',
      'course-material-controls',
      'replay-publication-controls',
      'teacher-conversation-controls',
      'teacher-notification-controls',
    ];

    var previousTop = double.negativeInfinity;
    for (final key in workflowKeys) {
      final finder = find.byKey(ValueKey<String>(key));
      expect(finder, findsOneWidget);
      final top = tester.getTopLeft(finder).dy;
      expect(top, greaterThan(previousTop));
      previousTop = top;
    }

    expect(
      find.descendant(
        of: find.byKey(const ValueKey<String>('replay-publication-controls')),
        matching: find.byKey(
          const ValueKey<String>('teacher-replay-transition'),
        ),
      ),
      findsOneWidget,
      reason: 'the transition surface lives inside the publication panel now',
    );

    final liveScene = find.byKey(const ValueKey<String>('teacher-live-scene'));
    expect(
      find.byKey(const ValueKey<String>('teacher-classroom-header')),
      findsNothing,
    );
    expect(
      find.byKey(const ValueKey<String>('teacher-preparation-panel')),
      findsNothing,
    );
    expect(find.text('Kursfamiljens klassrum'), findsNothing);
    expect(find.text('Led det viktigaste först.'), findsNothing);
    final preparationChecklist = find.byKey(
      const ValueKey<String>('teacher-preparation-missing-summary'),
    );
    final waitingRoom = find.byKey(
      const ValueKey<String>('teacher-waiting-room-participants'),
    );
    final devicePreparation = find.byKey(
      teacherLiveDevicePreparationWorkspaceKey,
    );
    final joinReadiness = find.byKey(
      const ValueKey<String>('teacher-live-join-readiness'),
    );
    final liveControls = find.byKey(
      const ValueKey<String>('live-lifecycle-controls'),
    );
    expect(
      find.descendant(of: liveScene, matching: devicePreparation),
      findsOneWidget,
    );
    expect(
      find.descendant(of: liveScene, matching: preparationChecklist),
      findsOneWidget,
    );
    expect(
      find.descendant(of: liveScene, matching: waitingRoom),
      findsOneWidget,
    );
    expect(
      find.descendant(of: liveScene, matching: joinReadiness),
      findsNothing,
    );
    expect(
      find.descendant(of: liveScene, matching: liveControls),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: preparationChecklist,
        matching: find.byType(DecoratedBox),
      ),
      findsNothing,
    );
    expect(
      find.descendant(
        of: preparationChecklist,
        matching: find.text('Förberedelsechecklista'),
      ),
      findsOneWidget,
    );
    final liveSceneOrder = [
      preparationChecklist,
      waitingRoom,
      devicePreparation,
      liveControls,
    ];
    var liveScenePreviousTop = double.negativeInfinity;
    for (final finder in liveSceneOrder) {
      final top = tester.getTopLeft(finder).dy;
      expect(top, greaterThan(liveScenePreviousTop));
      liveScenePreviousTop = top;
    }
    expect(
      find.descendant(
        of: liveScene,
        matching: find.byKey(
          const ValueKey<String>('teacher-waiting-room-observer'),
        ),
      ),
      findsOneWidget,
    );
    expect(
      find.byKey(
        const ValueKey<String>('teacher-lesson-preparation-workspace'),
      ),
      findsNothing,
    );
    expect(find.textContaining('LiveKit'), findsNothing);
    expect(find.textContaining('provider', findRichText: true), findsNothing);
    expect(find.textContaining('session', findRichText: true), findsNothing);
    expect(find.text('Ny notis'), findsOneWidget);
    expect(find.text('Skicka notis'), findsOneWidget);
    for (final prohibited in [
      'notisavsikt',
      'Transporten',
      'videospår',
      'leverantörsbevis',
      'Recording',
      'Replay',
      'placeholder',
    ]) {
      expect(find.textContaining(prohibited, findRichText: true), findsNothing);
    }
  });

  testWidgets('renders Teacher Live Stage from local devices', (tester) async {
    final controller = _FakeTeacherLiveDevicePreparationController();
    await _pumpTeacherClassroom(
      tester,
      deviceController: controller,
      payload: _entryView(
        liveState: const ClassroomLiveState(
          state: 'scheduled',
          gatheringId: 'gathering-1',
          allowedActions: ['start_live', 'abort_live'],
        ),
      ),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 1));

    final workspace = find.byKey(teacherLiveDevicePreparationWorkspaceKey);
    expect(workspace, findsOneWidget);
    expect(
      find.descendant(of: workspace, matching: find.text('Liveförberedelse')),
      findsOneWidget,
    );
    expect(find.byKey(teacherLiveCameraPreviewKey), findsOneWidget);
    expect(find.byKey(teacherLiveStagePreviewKey), findsOneWidget);
    expect(find.text('Förhandsvisning'), findsOneWidget);
    expect(find.text('Halvbild'), findsNothing);
    expect(find.byKey(teacherLiveVideoSurfaceKey), findsOneWidget);
    expect(find.byKey(liveClassroomVideoEffectsControlsKey), findsOneWidget);
    expect(
      find.text('Det eleverna kommer att se när livelektionen börjar.'),
      findsOneWidget,
    );
    expect(
      find.text(
        'Förhandsvisningen visar hur du kommer att se ut i livelektionen.',
      ),
      findsOneWidget,
    );
    expect(find.byKey(teacherPresenceModeSelectorKey), findsOneWidget);
    expect(find.byKey(teacherPresenceProcessedPreviewKey), findsOneWidget);
    expect(
      find.descendant(of: workspace, matching: find.text('Live planerad')),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: workspace,
        matching: find.text(
          'Du kan förbereda eller starta livelektionen när allt är klart.',
        ),
      ),
      findsOneWidget,
    );
    expect(find.text('Inbyggd kamera'), findsWidgets);
    expect(find.text('Inbyggd mikrofon'), findsWidgets);
    expect(find.text('Datorhögtalare'), findsWidgets);
    expect(controller.startCalls, 1);
    expect(controller.previewStarted, isTrue);
    expect(find.textContaining('provider', findRichText: true), findsNothing);
    expect(find.textContaining('transport', findRichText: true), findsNothing);
    expect(find.textContaining('WebRTC', findRichText: true), findsNothing);
    expect(find.textContaining('LiveKit'), findsNothing);
  });

  testWidgets(
    'active live uses the live video surface as presentation authority',
    (tester) async {
      await _pumpTeacherClassroom(
        tester,
        payload: _entryView(
          liveState: const ClassroomLiveState(
            state: 'live',
            gatheringId: 'gathering-1',
            allowedActions: ['end_live'],
          ),
        ),
      );
      await tester.pump();

      final liveScene = find.byKey(
        const ValueKey<String>('teacher-live-scene'),
      );
      expect(liveScene, findsOneWidget);
      expect(
        find.byKey(teacherLiveDevicePreparationWorkspaceKey),
        findsNothing,
      );
      expect(find.byKey(teacherLiveCameraPreviewKey), findsNothing);
      expect(find.byKey(teacherLiveStagePreviewKey), findsNothing);
      expect(
        find.descendant(
          of: liveScene,
          matching: find.byKey(
            const ValueKey<String>('teacher-shared-live-workspace'),
          ),
        ),
        findsOneWidget,
      );
      final primary = find.byKey(
        const ValueKey<String>('teacher-teaching-hierarchy-primary'),
      );
      final secondary = find.byKey(
        const ValueKey<String>('teacher-teaching-hierarchy-secondary'),
      );
      final tertiary = find.byKey(
        const ValueKey<String>('teacher-teaching-hierarchy-tertiary'),
      );
      final video = find.byKey(
        const ValueKey<String>('teacher-shared-live-teacher-video'),
      );
      final effects = find.byKey(
        const ValueKey<String>('teacher-shared-live-effects-disclosure'),
      );
      final lifecycle = find.byKey(
        const ValueKey<String>('live-lifecycle-controls'),
      );
      final endLesson = find.byKey(
        const ValueKey<String>('live-lifecycle-primary-action'),
      );
      expect(primary, findsOneWidget);
      expect(secondary, findsOneWidget);
      expect(tertiary, findsOneWidget);
      expect(video, findsOneWidget);
      expect(lifecycle, findsOneWidget);
      expect(endLesson, findsOneWidget);
      expect(find.text('Avsluta lektion'), findsOneWidget);
      expect(find.descendant(of: primary, matching: lifecycle), findsOneWidget);
      expect(tester.getSize(endLesson).height, greaterThanOrEqualTo(48));
      expect(
        tester.getTopLeft(primary).dy,
        lessThan(tester.getTopLeft(secondary).dy),
      );
      expect(
        tester.getTopLeft(secondary).dy,
        lessThan(tester.getTopLeft(tertiary).dy),
      );
      expect(
        find.descendant(
          of: video,
          matching: find.byKey(liveClassroomVideoEffectsControlsKey),
        ),
        findsNothing,
      );
      for (final tertiaryControl in [
        'teacher-board-controls',
        'next-gathering-controls',
        'replay-publication-controls',
        'teacher-notification-controls',
      ]) {
        expect(
          find.descendant(
            of: primary,
            matching: find.byKey(ValueKey<String>(tertiaryControl)),
          ),
          findsNothing,
        );
      }
      expect(
        find.descendant(
          of: primary,
          matching: find.byKey(const ValueKey<String>('recording-controls')),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: tertiary,
          matching: find.byKey(const ValueKey<String>('recording-controls')),
        ),
        findsNothing,
      );
      expect(
        find.byKey(const ValueKey<String>('recording-controls')),
        findsOneWidget,
      );
      expect(find.byKey(liveClassroomVideoEffectsControlsKey), findsNothing);
      await tester.ensureVisible(effects);
      await tester.tap(effects);
      await tester.pumpAndSettle();
      expect(find.byKey(liveClassroomVideoEffectsControlsKey), findsOneWidget);
    },
  );

  testWidgets(
    'active teaching keeps only essential controls over full-bleed video',
    (tester) async {
      await _pumpTeacherClassroom(
        tester,
        size: const Size(1180, 760),
        payload: _entryView(
          liveState: const ClassroomLiveState(
            state: 'live',
            gatheringId: 'gathering-1',
            allowedActions: ['end_live'],
          ),
        ),
      );
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 250));

      final primary = find.byKey(
        const ValueKey<String>('teacher-teaching-hierarchy-primary'),
      );
      final video = find.byKey(
        const ValueKey<String>('teacher-shared-live-teacher-video'),
      );
      final controls = find.byKey(teacherLiveControlsSurfaceKey);
      final recovery = find.byType(LiveClassroomPermissionRecoveryPanel);
      final connectedStatus = find.descendant(
        of: video,
        matching: find.text('Du är i klassrummet'),
      );

      expect(primary, findsOneWidget);
      expect(video, findsOneWidget);
      expect(controls, findsOneWidget);
      expect(recovery, findsOneWidget);
      expect(connectedStatus, findsOneWidget);
      expect(
        tester.getSize(video).width,
        greaterThan(tester.getSize(primary).width * 0.6),
      );
      expect(
        find.descendant(
          of: video,
          matching: find.textContaining('material nära'),
        ),
        findsNothing,
      );
      expect(
        find.descendant(of: video, matching: find.text('Lärarbild')),
        findsNothing,
      );
      expect(find.descendant(of: video, matching: recovery), findsNothing);
      expect(
        find.byKey(
          const ValueKey<String>('teacher-preparation-missing-summary'),
        ),
        findsNothing,
      );
      expect(
        find.byKey(const ValueKey<String>('teacher-waiting-room-participants')),
        findsNothing,
      );
      expect(
        tester.getRect(connectedStatus).overlaps(tester.getRect(controls)),
        isFalse,
      );
      _drainNetworkImageExceptions(tester);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'compact enlarged teaching keeps overlays separate and disclosures closed',
    (tester) async {
      tester.platformDispatcher.textScaleFactorTestValue = 1.6;
      addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
      await _pumpTeacherClassroom(
        tester,
        size: const Size(390, 600),
        payload: _entryView(
          liveState: const ClassroomLiveState(
            state: 'live',
            gatheringId: 'gathering-1',
            allowedActions: ['end_live'],
          ),
        ),
      );
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 250));

      final video = find.byKey(
        const ValueKey<String>('teacher-shared-live-teacher-video'),
      );
      final controls = find.byKey(teacherLiveControlsSurfaceKey);
      final connectedStatus = find.descendant(
        of: video,
        matching: find.text('Du är i klassrummet'),
      );
      expect(video, findsOneWidget);
      expect(controls, findsOneWidget);
      expect(connectedStatus, findsOneWidget);
      expect(
        tester.getRect(connectedStatus).overlaps(tester.getRect(controls)),
        isFalse,
      );
      expect(find.byKey(liveClassroomVideoEffectsControlsKey), findsNothing);
      expect(
        find.descendant(of: video, matching: find.byType(OverflowBox)),
        findsNothing,
      );
      _drainNetworkImageExceptions(tester);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('ending and finished states replace active teaching', (
    tester,
  ) async {
    for (final state in ['ending', 'ended']) {
      await _pumpTeacherClassroom(
        tester,
        joinLive: false,
        payload: _entryView(
          liveState: ClassroomLiveState(
            state: state,
            gatheringId: 'gathering-1',
            allowedActions: const [],
          ),
        ),
      );
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 250));

      final primary = find.byKey(
        const ValueKey<String>('teacher-teaching-hierarchy-primary'),
      );
      final tertiary = find.byKey(
        const ValueKey<String>('teacher-teaching-hierarchy-tertiary'),
      );
      expect(primary, findsOneWidget);
      expect(tertiary, findsOneWidget);
      expect(
        find.descendant(
          of: primary,
          matching: find.byKey(
            const ValueKey<String>('live-lifecycle-controls'),
          ),
        ),
        findsOneWidget,
      );
      final sharedWorkspace = find.byKey(
        const ValueKey<String>('teacher-shared-live-workspace'),
      );
      final recordingControls = find.byKey(
        const ValueKey<String>('recording-controls'),
      );
      final previewEdge = find.byKey(
        const ValueKey<String>('teacher-recording-preview-edge'),
      );
      final liveEdge = find.byKey(
        const ValueKey<String>('teacher-recording-live-edge'),
      );
      final endingEdge = find.byKey(
        const ValueKey<String>('teacher-recording-ending-edge'),
      );
      expect(recordingControls, findsOneWidget, reason: state);
      expect(previewEdge, findsNothing, reason: state);
      expect(
        find.descendant(of: tertiary, matching: recordingControls),
        findsNothing,
        reason: '$state must not restore the old management-panel mount',
      );
      if (state == 'ending') {
        expect(sharedWorkspace, findsOneWidget);
        expect(liveEdge, findsOneWidget);
        expect(
          find.descendant(of: liveEdge, matching: recordingControls),
          findsOneWidget,
        );
        expect(endingEdge, findsNothing);
      } else {
        expect(sharedWorkspace, findsNothing);
        expect(endingEdge, findsOneWidget);
        expect(
          find.descendant(of: endingEdge, matching: recordingControls),
          findsOneWidget,
        );
        expect(liveEdge, findsNothing);
      }
      expect(
        find.byKey(teacherLiveDevicePreparationWorkspaceKey),
        findsNothing,
      );
      expect(
        tester.getTopLeft(primary).dy,
        lessThan(tester.getTopLeft(tertiary).dy),
      );
      _drainNetworkImageExceptions(tester);
      expect(tester.takeException(), isNull);
      if (state == 'ending') {
        await tester.pumpWidget(const SizedBox.shrink());
        await tester.pump();
      }
    }
  });

  testWidgets(
    'overtime ending state keeps the end action reachable from the entry '
    'surface without a fake closing overlay',
    (tester) async {
      final repo = _FakeStudioRepository();
      await _pumpTeacherClassroom(
        tester,
        repository: repo,
        joinLive: false,
        payload: _entryView(
          joinGatheringId: 'gathering-1',
          liveState: const ClassroomLiveState(
            state: 'ending',
            gatheringId: 'gathering-1',
            allowedActions: ['end_live'],
          ),
        ),
      );
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 250));

      expect(
        find.byKey(const ValueKey<String>('live-classroom-closing-overlay')),
        findsNothing,
      );
      expect(find.text('Klassrummet avslutar lektionen'), findsNothing);
      expect(
        find.text(
          'Klassrummet rundar av lektionen och återgår till sitt lugna läge.',
        ),
        findsNothing,
      );
      expect(
        find.byKey(const ValueKey<String>('teacher-live-join-readiness')),
        findsNothing,
      );
      final sharedWorkspace = find.byKey(
        const ValueKey<String>('teacher-shared-live-workspace'),
      );
      final recordingControls = find.byKey(
        const ValueKey<String>('recording-controls'),
      );
      final liveEdge = find.byKey(
        const ValueKey<String>('teacher-recording-live-edge'),
      );
      expect(sharedWorkspace, findsOneWidget);
      expect(recordingControls, findsOneWidget);
      expect(liveEdge, findsOneWidget);
      expect(
        find.descendant(of: liveEdge, matching: recordingControls),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey<String>('teacher-recording-preview-edge')),
        findsNothing,
      );
      expect(
        find.byKey(const ValueKey<String>('teacher-recording-ending-edge')),
        findsNothing,
      );
      final lifecycle = find.byKey(
        const ValueKey<String>('live-lifecycle-controls'),
      );
      expect(lifecycle, findsOneWidget);
      final endAction = find.descendant(
        of: lifecycle,
        matching: find.text('Avsluta lektion'),
      );
      expect(endAction, findsOneWidget);

      await tester.ensureVisible(endAction);
      await tester.tap(endAction);
      await tester.pumpAndSettle();

      expect(repo.endLiveCalls, 1);
      expect(repo.lastLiveReasonCode, 'teacher_live_end');
      _drainNetworkImageExceptions(tester);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'in-room end action stays available when the backend reports ending',
    (tester) async {
      final repo = _FakeStudioRepository()
        ..endLiveCompleter = Completer<StudioClassroomLiveLifecycleResult>();
      await _pumpTeacherClassroom(
        tester,
        repository: repo,
        payload: _entryView(
          liveState: const ClassroomLiveState(
            state: 'live',
            gatheringId: 'gathering-1',
            allowedActions: ['end_live'],
          ),
        ),
      );
      await tester.pump();

      await tester.ensureVisible(find.text('Avsluta lektion'));
      await tester.tap(find.text('Avsluta lektion'));
      await tester.pump();

      expect(repo.endLiveCalls, 1);
      expect(
        find.byKey(const ValueKey<String>('live-classroom-closing-overlay')),
        findsOneWidget,
      );

      repo.endLiveCompleter!.complete(
        _liveResult(
          state: 'ending',
          gatheringId: 'gathering-1',
          allowedActions: ['end_live'],
        ),
      );
      await tester.pumpAndSettle();

      expect(
        find.byKey(const ValueKey<String>('live-classroom-closing-overlay')),
        findsNothing,
      );
      final endAgain = find.byKey(
        const ValueKey<String>('live-lifecycle-primary-action'),
      );
      expect(endAgain, findsOneWidget);
      await tester.ensureVisible(endAgain);
      await tester.tap(endAgain);
      await tester.pumpAndSettle();
      expect(repo.endLiveCalls, 2);
      _drainNetworkImageExceptions(tester);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('finished teaching state is announced without extra action', (
    tester,
  ) async {
    await _pumpTeacherClassroom(
      tester,
      joinLive: false,
      payload: _entryView(
        liveState: const ClassroomLiveState(
          state: 'ended',
          gatheringId: 'gathering-1',
        ),
      ),
    );
    await tester.pump();

    expect(
      tester
          .widgetList<Semantics>(find.byType(Semantics))
          .map((widget) => widget.properties.label)
          .whereType<String>(),
      contains('Live är inte tillgänglig. Den här livelektionen är avslutad.'),
    );
    _drainNetworkImageExceptions(tester);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'mounts production video effects without legacy framing surface',
    (tester) async {
      final controller = _FakeTeacherLiveDevicePreparationController();
      await _pumpTeacherClassroom(tester, deviceController: controller);
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 1));

      expect(find.byKey(liveClassroomVideoEffectsControlsKey), findsOneWidget);
      expect(find.text('Bakgrund'), findsNothing);
      expect(find.text('Bildutsnitt'), findsNothing);
      expect(find.text('Nära'), findsNothing);
      expect(find.text('Halvbild'), findsNothing);
      expect(find.text('Helbild'), findsNothing);
      expect(find.text('Scen inför lektionen'), findsNothing);

      expect(find.textContaining('provider', findRichText: true), findsNothing);
      expect(
        find.textContaining('transport', findRichText: true),
        findsNothing,
      );
      expect(find.textContaining('WebRTC', findRichText: true), findsNothing);
      expect(find.textContaining('LiveKit'), findsNothing);
    },
  );

  testWidgets('updates camera, microphone, speaker, and local toggles', (
    tester,
  ) async {
    final controller = _FakeTeacherLiveDevicePreparationController();
    await _pumpTeacherClassroom(tester, deviceController: controller);
    await tester.pumpAndSettle();

    await tester.ensureVisible(find.byKey(teacherLiveCameraSelectKey));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(teacherLiveCameraSelectKey));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Sidokamera').last);
    await tester.pumpAndSettle();

    await tester.ensureVisible(find.byKey(teacherLiveMicrophoneSelectKey));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(teacherLiveMicrophoneSelectKey));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Bordsmikrofon').last);
    await tester.pumpAndSettle();

    await tester.ensureVisible(find.byKey(teacherLiveSpeakerSelectKey));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(teacherLiveSpeakerSelectKey));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Hörlurar').last);
    await tester.pumpAndSettle();

    await tester.ensureVisible(find.byKey(teacherLiveCameraToggleKey));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(teacherLiveCameraToggleKey));
    await tester.pumpAndSettle();
    expect(find.text('Kameran är avstängd.'), findsOneWidget);
    expect(find.text('Sätt på kamera'), findsOneWidget);

    await tester.ensureVisible(find.byKey(teacherLiveMicrophoneToggleKey));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(teacherLiveMicrophoneToggleKey));
    await tester.pumpAndSettle();
    expect(find.text('Slå på mikrofon'), findsOneWidget);

    expect(controller.selectedCameraId, 'camera-side');
    expect(controller.selectedMicrophoneId, 'mic-desk');
    expect(controller.selectedSpeakerId, 'speaker-headphones');
    expect(controller.cameraEnabled, isFalse);
    expect(controller.microphoneMuted, isTrue);
    expect(controller.cameraChanges, 1);
    expect(controller.microphoneChanges, 1);
    expect(controller.speakerChanges, 1);
    expect(controller.cameraToggleChanges, 1);
    expect(controller.microphoneToggleChanges, 1);
    expect(find.textContaining('provider', findRichText: true), findsNothing);
    expect(find.textContaining('transport', findRichText: true), findsNothing);
  });

  testWidgets('renders device loading and permission recovery safely', (
    tester,
  ) async {
    final gate = Completer<void>();
    final controller = _FakeTeacherLiveDevicePreparationController(
      startGate: gate.future,
    );
    await _pumpTeacherClassroom(tester, deviceController: controller);

    expect(find.text('Förhandsvisningen öppnas.'), findsOneWidget);

    gate.completeError(const TeacherLiveDevicePermissionException());
    await tester.pumpAndSettle();

    expect(
      find.text(
        'Ge Aveli tillåtelse till kamera och mikrofon för att öppna förhandsvisningen.',
      ),
      findsOneWidget,
    );
    expect(find.byKey(teacherLiveDeviceRetryKey), findsOneWidget);
    expect(find.textContaining('provider', findRichText: true), findsNothing);
    expect(find.textContaining('transport', findRichText: true), findsNothing);
  });

  testWidgets('renders Teacher Live Preparation workspace from projections', (
    tester,
  ) async {
    final repo = _FakeStudioRepository();
    await _pumpTeacherClassroom(
      tester,
      repository: repo,
      payload: _entryView(
        nextGathering: const ClassroomNextGathering(
          state: 'scheduled',
          gatheringId: 'gathering-1',
          title: 'Kvällens samling',
          description: 'Vi samlas kring veckans tema.',
          startsAt: '2026-07-02T17:00:00Z',
          endsAt: '2026-07-02T18:00:00Z',
        ),
        liveState: const ClassroomLiveState(
          state: 'scheduled',
          gatheringId: 'gathering-1',
          allowedActions: ['start_live'],
        ),
        courseMaterial: const ClassroomCourseMaterial(
          state: 'available',
          visibility: 'visible',
          reasonCode: 'course_material_available',
          items: [
            ClassroomCourseMaterialItem(
              materialId: 'material-1',
              versionId: 'version-1',
              title: 'Practice sheet',
              description: 'A quiet handout.',
              groupLabel: 'Week 1',
              displayOrder: 1,
              mediaType: 'document',
              downloadEndpoint: '/classrooms/classroom-1/course-material/1',
              unread: false,
              effectiveVersion: 1,
              publishedAt: '2026-07-02T11:00:00Z',
            ),
          ],
          unreadCount: 0,
        ),
      ),
    );
    await tester.pumpAndSettle();

    final liveScene = find.byKey(const ValueKey<String>('teacher-live-scene'));
    final lifecycle = find.byKey(
      const ValueKey<String>('live-lifecycle-controls'),
    );
    expect(liveScene, findsOneWidget);
    expect(
      find.byKey(const ValueKey<String>('teacher-preparation-panel')),
      findsNothing,
    );
    expect(lifecycle, findsOneWidget);
    expect(find.descendant(of: liveScene, matching: lifecycle), findsOneWidget);
    expect(
      find.descendant(
        of: liveScene,
        matching: find.byKey(
          const ValueKey<String>('teacher-preparation-missing-summary'),
        ),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(of: liveScene, matching: find.text('Kvällens samling')),
      findsWidgets,
    );
    expect(
      find.descendant(of: liveScene, matching: find.text('Current guidance')),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: liveScene,
        matching: find.text('1 material publicerat'),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: lifecycle,
        matching: find.text('Förbered livelektionen'),
      ),
      findsNothing,
    );
    expect(
      find.descendant(
        of: lifecycle,
        matching: find.text('Starta livelektionen'),
      ),
      findsNWidgets(2),
    );
    expect(find.text('Starta livelektionen är tillgänglig'), findsNothing);
    expect(find.text('Kan förbereda live'), findsNothing);
    expect(find.text('Kan gå live'), findsNothing);
    expect(find.text('Liveberedskap'), findsNothing);
    expect(find.text('Nästa möjliga steg'), findsNothing);
    expect(repo.startLiveCalls, 0);
    expect(repo.publishTeacherBoardCalls, 0);
    expect(repo.publishCourseMaterialCalls, 0);
    expect(find.textContaining('provider', findRichText: true), findsNothing);
    expect(find.textContaining('transport', findRichText: true), findsNothing);
    expect(find.textContaining('LiveKit'), findsNothing);
  });

  testWidgets('renders compact preparation summary from backend projections', (
    tester,
  ) async {
    final repo = _FakeStudioRepository();
    await _pumpTeacherClassroom(
      tester,
      repository: repo,
      payload: _entryView(
        nextGathering: const ClassroomNextGathering(
          state: 'scheduled',
          gatheringId: 'gathering-1',
          title: 'Kvällens samling',
          description: 'Vi samlas kring veckans tema.',
          startsAt: '2026-07-02T17:00:00Z',
          endsAt: '2026-07-02T18:00:00Z',
        ),
        liveState: const ClassroomLiveState(
          state: 'scheduled',
          gatheringId: 'gathering-1',
          allowedActions: ['start_live'],
        ),
        courseMaterial: const ClassroomCourseMaterial(
          state: 'available',
          visibility: 'visible',
          reasonCode: 'course_material_available',
          items: [
            ClassroomCourseMaterialItem(
              materialId: 'material-2',
              versionId: 'version-2',
              title: 'Andra läsningen',
              description: 'Fördjupning efter öppningen.',
              groupLabel: 'Vecka 1',
              displayOrder: 2,
              mediaType: 'document',
              downloadEndpoint: '/classrooms/classroom-1/course-material/2',
              unread: false,
              effectiveVersion: 1,
              publishedAt: '2026-07-02T11:30:00Z',
            ),
            ClassroomCourseMaterialItem(
              materialId: 'material-1',
              versionId: 'version-1',
              title: 'Öppningsblad',
              description: 'Det första eleverna får.',
              groupLabel: 'Vecka 1',
              displayOrder: 1,
              mediaType: 'document',
              downloadEndpoint: '/classrooms/classroom-1/course-material/1',
              unread: false,
              effectiveVersion: 1,
              publishedAt: '2026-07-02T11:00:00Z',
            ),
          ],
          unreadCount: 0,
        ),
      ),
    );
    await tester.pumpAndSettle();

    final liveScene = find.byKey(const ValueKey<String>('teacher-live-scene'));
    final summary = find.byKey(
      const ValueKey<String>('teacher-preparation-missing-summary'),
    );
    final oldWorkspace = find.byKey(
      const ValueKey<String>('teacher-lesson-preparation-workspace'),
    );

    expect(liveScene, findsOneWidget);
    expect(
      find.byKey(const ValueKey<String>('teacher-preparation-panel')),
      findsNothing,
    );
    expect(summary, findsOneWidget);
    expect(find.descendant(of: liveScene, matching: summary), findsOneWidget);
    expect(oldWorkspace, findsNothing);
    expect(find.text('Lektionsförberedelse'), findsNothing);
    expect(
      find.descendant(
        of: summary,
        matching: find.text('Förberedelsechecklista'),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(of: summary, matching: find.text('Samling')),
      findsOneWidget,
    );
    expect(
      find.descendant(of: summary, matching: find.text('Kvällens samling')),
      findsOneWidget,
    );
    expect(
      find.descendant(of: summary, matching: find.text('Vägledning')),
      findsOneWidget,
    );
    expect(
      find.descendant(of: summary, matching: find.text('Current guidance')),
      findsOneWidget,
    );
    expect(
      find.descendant(of: summary, matching: find.text('Förberett material')),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: summary,
        matching: find.text('2 material publicerade'),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(of: summary, matching: find.text('Live')),
      findsNothing,
      reason: 'the Live checklist row restates the live panel (P279 S.4-5)',
    );
    expect(
      find.descendant(of: summary, matching: find.text('Live planerad')),
      findsNothing,
    );
    expect(repo.publishTeacherBoardCalls, 0);
    expect(repo.publishCourseMaterialCalls, 0);
    expect(repo.updateCourseMaterialCalls, 0);
    expect(find.textContaining('provider', findRichText: true), findsNothing);
    expect(find.textContaining('transport', findRichText: true), findsNothing);
    expect(find.textContaining('WebRTC', findRichText: true), findsNothing);
    expect(find.textContaining('LiveKit'), findsNothing);
  });

  testWidgets('renders Teacher Waiting Room from backend readiness', (
    tester,
  ) async {
    await _pumpTeacherClassroom(
      tester,
      payload: _entryView(
        waitingRoom: _waitingRoom(
          expectedCount: 4,
          joinedCount: 1,
          readyCount: 1,
          waitingCount: 1,
          pendingCount: 1,
        ),
      ),
    );
    await tester.pumpAndSettle();

    final oldWorkspace = find.byKey(
      const ValueKey<String>('teacher-waiting-room-workspace'),
    );
    final liveScene = find.byKey(const ValueKey<String>('teacher-live-scene'));
    final readiness = find.byKey(
      const ValueKey<String>('teacher-waiting-room-readiness'),
    );
    final participants = find.byKey(
      const ValueKey<String>('teacher-waiting-room-participants'),
    );

    expect(oldWorkspace, findsNothing);
    expect(liveScene, findsOneWidget);
    expect(
      find.byKey(const ValueKey<String>('teacher-preparation-panel')),
      findsNothing,
    );
    expect(readiness, findsNothing);
    expect(participants, findsOneWidget);
    expect(
      find.descendant(of: liveScene, matching: participants),
      findsOneWidget,
    );
    expect(find.text('Väntrum'), findsNothing);
    expect(find.text('Beredskap'), findsNothing);
    expect(
      find.descendant(
        of: participants,
        matching: find.text('4 elever inväntas'),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(of: participants, matching: find.text('Förväntade')),
      findsOneWidget,
    );
    expect(
      find.descendant(of: participants, matching: find.text('4')),
      findsOneWidget,
    );
    for (final label in <String>['Anslutna', 'Redo', 'Väntar']) {
      expect(
        find.descendant(of: participants, matching: find.text(label)),
        findsNothing,
        reason: 'the $label tile reads an unmeasured count',
      );
    }
    expect(
      find.descendant(of: participants, matching: find.text('På väg')),
      findsNothing,
      reason: 'the incoming participant count repeats the roster size',
    );
    expect(
      find.descendant(of: participants, matching: find.text('1')),
      findsNothing,
      reason: 'the expected participant label must omit unmeasured counts',
    );
    expect(find.textContaining('LiveKit'), findsNothing);
    expect(find.textContaining('provider', findRichText: true), findsNothing);
    expect(find.textContaining('transport', findRichText: true), findsNothing);
  });

  testWidgets('keeps the integrated Teacher Classroom responsive on mobile', (
    tester,
  ) async {
    await _pumpTeacherClassroom(tester, size: const Size(390, 900));
    await tester.pumpAndSettle();

    expect(
      find.byKey(const ValueKey<String>('teacher-classroom-shell')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('teacher-board-controls')),
      findsOneWidget,
    );
    final liveScene = find.byKey(const ValueKey<String>('teacher-live-scene'));
    expect(
      find.byKey(const ValueKey<String>('teacher-preparation-panel')),
      findsNothing,
    );
    expect(liveScene, findsOneWidget);
    expect(
      find.descendant(
        of: liveScene,
        matching: find.byKey(
          const ValueKey<String>('teacher-preparation-missing-summary'),
        ),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: liveScene,
        matching: find.byKey(teacherLiveDevicePreparationWorkspaceKey),
      ),
      findsOneWidget,
    );
    expect(find.byKey(teacherLiveCameraPreviewKey), findsOneWidget);
    expect(find.byKey(teacherLiveStagePreviewKey), findsOneWidget);
    expect(
      find.byKey(
        const ValueKey<String>('teacher-lesson-preparation-workspace'),
      ),
      findsNothing,
    );
    expect(
      find.byKey(const ValueKey<String>('teacher-waiting-room-workspace')),
      findsNothing,
    );
    expect(
      find.descendant(
        of: liveScene,
        matching: find.byKey(
          const ValueKey<String>('teacher-waiting-room-participants'),
        ),
      ),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('teacher-notification-controls')),
      findsOneWidget,
    );
    _drainNetworkImageExceptions(tester);
    expect(tester.takeException(), isNull);
  });

  testWidgets('keeps Teacher Classroom loading and error states calm', (
    tester,
  ) async {
    final completer = Completer<ClassroomEntryViewPayload>();

    await _pumpTeacherClassroomFuture(tester, future: completer.future);

    expect(find.text('Lärarklassrummet öppnas.'), findsOneWidget);
    expect(
      find.byKey(const ValueKey<String>('teacher-preparation-panel')),
      findsNothing,
    );

    completer.completeError(StateError('backend unavailable'));
    await tester.pumpAndSettle();

    expect(find.text('Lärarklassrummet kunde inte öppnas.'), findsOneWidget);
    expect(find.text('Försök igen'), findsOneWidget);
    expect(find.textContaining('provider', findRichText: true), findsNothing);
    expect(find.textContaining('transport', findRichText: true), findsNothing);
  });

  testWidgets('renders current publication and a separate draft editor', (
    tester,
  ) async {
    await _pumpTeacherClassroom(tester);
    final expectedPublishedAtLabel = _expectedPublishedAtLabel(
      '2026-07-02T10:00:00Z',
    );

    expect(
      find.byKey(const ValueKey<String>('teacher-board-controls')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('teacher-board-current-publication')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('teacher-board-draft-editor')),
      findsOneWidget,
    );
    expect(find.text('Nu publicerat'), findsOneWidget);
    expect(
      find.descendant(
        of: find.byKey(
          const ValueKey<String>('teacher-board-current-publication'),
        ),
        matching: find.text('Current guidance'),
      ),
      findsOneWidget,
    );
    expect(find.text('Publicerad $expectedPublishedAtLabel'), findsOneWidget);
    expect(find.text('Utkast'), findsOneWidget);
    expect(find.textContaining('teacher_board_published'), findsNothing);
    expect(find.textContaining('LiveKit'), findsNothing);
  });

  testWidgets('renders Next Gathering controls without session terminology', (
    tester,
  ) async {
    await _pumpTeacherClassroom(
      tester,
      payload: _entryView(
        nextGathering: const ClassroomNextGathering(
          state: 'scheduled',
          gatheringId: 'gathering-1',
          title: 'Kvällens samling',
          description: 'Vi samlas kring veckans tema.',
          startsAt: '2026-07-02T17:00:00Z',
          endsAt: '2026-07-02T18:00:00Z',
        ),
      ),
    );

    expect(
      find.byKey(const ValueKey<String>('next-gathering-controls')),
      findsOneWidget,
    );
    expect(find.text('Nästa samling'), findsOneWidget);
    expect(find.text('Kvällens samling'), findsWidgets);
    expect(find.text('Spara samling'), findsOneWidget);
    expect(
      find.byKey(const ValueKey<String>('next-gathering-calendar-button')),
      findsOneWidget,
    );
    expect(find.textContaining('session', findRichText: true), findsNothing);
    expect(find.textContaining('LiveKit'), findsNothing);
  });

  testWidgets('creates gathering through the studio repository', (
    tester,
  ) async {
    final repo = _FakeStudioRepository();
    await _pumpTeacherClassroom(tester, repository: repo);

    await tester.ensureVisible(
      find.byKey(const ValueKey<String>('next-gathering-title-field')),
    );
    await tester.enterText(
      find.byKey(const ValueKey<String>('next-gathering-title-field')),
      'Ny samling',
    );
    await tester.enterText(
      find.byKey(const ValueKey<String>('next-gathering-description-field')),
      'En stilla början.',
    );
    await tester.ensureVisible(
      find.byKey(const ValueKey<String>('next-gathering-calendar-button')),
    );
    await tester.tap(
      find.byKey(const ValueKey<String>('next-gathering-calendar-button')),
    );
    await tester.pumpAndSettle();

    expect(repo.fetchBookingCalendarProjectionCalls, 1);
    expect(repo.lastBookingCalendarViewMode, 'week');
    expect(
      find.byKey(const ValueKey<String>('booking-calendar-modal')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('booking-calendar-projection')),
      findsOneWidget,
    );
    expect(find.text('Egen bokning'), findsOneWidget);
    expect(find.text('Annan lärare'), findsOneWidget);
    expect(find.text('Planeringsinfo'), findsOneWidget);
    expect(find.textContaining('booking_calendar.advisory'), findsNothing);

    await tester.tap(
      find.byKey(const ValueKey<String>('booking-calendar-confirm')),
    );
    await tester.pumpAndSettle();

    await tester.ensureVisible(find.text('Skapa samling'));
    await tester.tap(find.text('Skapa samling'));
    await tester.pumpAndSettle();
    await _acceptAudienceConfirmation(tester);

    expect(
      find.byKey(const ValueKey<String>('booking-calendar-advisory-dialog')),
      findsNothing,
    );
    expect(repo.createGatheringCalls, 1);
    expect(repo.lastGatheringClassroomId, 'classroom-1');
    expect(repo.lastGatheringTitle, 'Ny samling');
    expect(repo.lastGatheringDescription, 'En stilla början.');
    expect(repo.lastGatheringDurationMinutes, 60);
    expect(find.text('Samlingen skapades.'), findsOneWidget);
  });

  testWidgets('teacher can explicitly invite every registered account', (tester) async {
    final repo = _FakeStudioRepository(gatheringAudienceOptions:
      const StudioGatheringAudienceOptions(supportsAllRegisteredAccounts: true, courseFamilies: [], audienceGroups: []));
    await _pumpTeacherClassroom(tester, repository: repo, payload: _entryView(nextGathering: _scheduledGathering()));
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text('Målgrupp'));
    await tester.tap(find.text('Målgrupp'));
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text('Alla registrerade konton'));
    await tester.tap(find.text('Alla registrerade konton'));
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text('Spara samling'));
    await tester.tap(find.text('Spara samling'));
    await tester.pumpAndSettle();
    await _acceptAudienceConfirmation(tester);
    expect(repo.lastGatheringAudienceSelection?.toRequestJson()['all_registered_accounts'], true);
    expect(repo.updateGatheringCalls, 1);
  });

  testWidgets('submits selected course family audience intent only', (
    tester,
  ) async {
    final repo = _FakeStudioRepository();
    await _pumpTeacherClassroom(
      tester,
      repository: repo,
      payload: _entryView(nextGathering: _scheduledGathering()),
    );
    await tester.pumpAndSettle();

    await tester.ensureVisible(
      find.byKey(const ValueKey<String>('next-gathering-audience-section')),
    );
    expect(
      find.byKey(const ValueKey<String>('next-gathering-audience-summary')),
      findsOneWidget,
    );
    expect(find.text('Nuvarande klassrum'), findsOneWidget);

    await tester.tap(find.text('Målgrupp'));
    await tester.pumpAndSettle();

    expect(find.text('Healing'), findsOneWidget);
    expect(find.text('Meditation'), findsOneWidget);
    expect(find.text('Alla Introkurser'), findsOneWidget);
    await tester.tap(find.text('Healing'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Meditation'));
    await tester.pumpAndSettle();

    expect(find.text('Healing, Meditation'), findsOneWidget);

    await tester.ensureVisible(find.text('Spara samling'));
    await tester.tap(find.text('Spara samling'));
    await tester.pumpAndSettle();
    await _acceptAudienceConfirmation(tester);

    expect(repo.fetchGatheringAudienceOptionsCalls, 1);
    expect(repo.updateGatheringCalls, 1);
    expect(repo.lastGatheringAudience, isNull);
    expect(repo.lastGatheringAudienceSelection?.courseFamilyIds, [
      'course-family-healing',
      'course-family-meditation',
    ]);
    expect(repo.lastGatheringAudienceSelection?.audienceGroups, isEmpty);
    expect(
      repo.lastGatheringAudienceSelection?.toRequestJson().toString(),
      isNot(contains('eligible_learner')),
    );
  });

  testWidgets('submits dynamic progression stage audience intent', (
    tester,
  ) async {
    final repo = _FakeStudioRepository();
    await _pumpTeacherClassroom(
      tester,
      repository: repo,
      payload: _entryView(nextGathering: _scheduledGathering()),
    );
    await tester.pumpAndSettle();

    await tester.ensureVisible(
      find.byKey(const ValueKey<String>('next-gathering-audience-section')),
    );
    await tester.tap(find.text('Målgrupp'));
    await tester.pumpAndSettle();

    expect(find.text('Alla Steg 4'), findsOneWidget);
    await tester.tap(find.text('Alla Steg 4'));
    await tester.pumpAndSettle();

    expect(find.text('Alla Steg 4'), findsWidgets);

    await tester.ensureVisible(find.text('Spara samling'));
    await tester.tap(find.text('Spara samling'));
    await tester.pumpAndSettle();
    await _acceptAudienceConfirmation(tester);

    expect(repo.updateGatheringCalls, 1);
    expect(repo.lastGatheringAudienceSelection?.courseFamilyIds, isEmpty);
    final submittedGroups =
        repo.lastGatheringAudienceSelection?.audienceGroups ??
        const <StudioGatheringAudienceGroupOption>[];
    expect(submittedGroups.length, 1);
    expect(submittedGroups.single.audienceType, 'progression_stage');
    expect(submittedGroups.single.criteria, {
      'stage_code': 'step_4',
      'group_position': 4,
    });
    expect(
      repo.lastGatheringAudienceSelection?.toRequestJson().toString(),
      isNot(contains('eligible_classroom')),
    );
  });

  testWidgets(
    'group options fill the classroom selection instead of replacing it',
    (tester) async {
      final repo = _FakeStudioRepository();
      await _pumpTeacherClassroom(
        tester,
        repository: repo,
        payload: _entryView(nextGathering: _scheduledGathering()),
      );
      await tester.pumpAndSettle();

      await tester.ensureVisible(
        find.byKey(const ValueKey<String>('next-gathering-audience-section')),
      );
      await tester.tap(find.text('Målgrupp'));
      await tester.pumpAndSettle();

      await tester.tap(find.text('Healing'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Meditation'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Alla Introkurser'));
      await tester.pumpAndSettle();

      final healingTile = tester.widget<CheckboxListTile>(
        find.byKey(
          const ValueKey<String>(
            'gathering-audience-course-family-course-family-healing',
          ),
        ),
      );
      expect(healingTile.value, isTrue);
      expect(
        find.byKey(const ValueKey<String>('next-gathering-audience-summary')),
        findsOneWidget,
      );
      expect(
        find.text('Alla Introkurser, Healing, Meditation'),
        findsOneWidget,
      );

      await tester.ensureVisible(find.text('Spara samling'));
      await tester.tap(find.text('Spara samling'));
      await tester.pumpAndSettle();
      await _acceptAudienceConfirmation(tester);

      expect(repo.updateGatheringCalls, 1);
      final selection = repo.lastGatheringAudienceSelection;
      expect(selection?.courseFamilyIds, [
        'course-family-healing',
        'course-family-meditation',
      ]);
      expect(selection?.audienceGroups.length, 1);
      expect(selection?.audienceGroups.single.audienceType, 'intro_learners');
      final submitted = selection!.toRequestJson().toString();
      expect(submitted, isNot(contains('classroom_count')));
      expect(submitted, isNot(contains('learner_count')));
    },
  );

  testWidgets('several group options can be ticked at once', (tester) async {
    final repo = _FakeStudioRepository();
    await _pumpTeacherClassroom(
      tester,
      repository: repo,
      payload: _entryView(nextGathering: _scheduledGathering()),
    );
    await tester.pumpAndSettle();

    await tester.ensureVisible(
      find.byKey(const ValueKey<String>('next-gathering-audience-section')),
    );
    await tester.tap(find.text('Målgrupp'));
    await tester.pumpAndSettle();

    await tester.tap(find.text('Alla Introkurser'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Alla Steg 4'));
    await tester.pumpAndSettle();

    await tester.ensureVisible(find.text('Spara samling'));
    await tester.tap(find.text('Spara samling'));
    await tester.pumpAndSettle();
    await _acceptAudienceConfirmation(tester);

    final groups =
        repo.lastGatheringAudienceSelection?.audienceGroups ??
        const <StudioGatheringAudienceGroupOption>[];
    expect(groups.length, 2);
    expect(groups.map((option) => option.audienceType).toSet(), {
      'intro_learners',
      'progression_stage',
    });
  });

  testWidgets('unticking a group leaves the remaining selection standing', (
    tester,
  ) async {
    final repo = _FakeStudioRepository();
    await _pumpTeacherClassroom(
      tester,
      repository: repo,
      payload: _entryView(nextGathering: _scheduledGathering()),
    );
    await tester.pumpAndSettle();

    await tester.ensureVisible(
      find.byKey(const ValueKey<String>('next-gathering-audience-section')),
    );
    await tester.tap(find.text('Målgrupp'));
    await tester.pumpAndSettle();

    await tester.tap(find.text('Healing'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Alla Introkurser'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Alla Introkurser'));
    await tester.pumpAndSettle();

    await tester.ensureVisible(find.text('Spara samling'));
    await tester.tap(find.text('Spara samling'));
    await tester.pumpAndSettle();
    await _acceptAudienceConfirmation(tester);

    final selection = repo.lastGatheringAudienceSelection;
    expect(selection?.courseFamilyIds, ['course-family-healing']);
    expect(selection?.audienceGroups, isEmpty);
  });

  testWidgets('nothing ticked still submits no audience selection', (
    tester,
  ) async {
    final repo = _FakeStudioRepository();
    await _pumpTeacherClassroom(
      tester,
      repository: repo,
      payload: _entryView(nextGathering: _scheduledGathering()),
    );
    await tester.pumpAndSettle();

    await tester.ensureVisible(
      find.byKey(const ValueKey<String>('next-gathering-audience-section')),
    );
    expect(find.text('Nuvarande klassrum'), findsOneWidget);

    await tester.ensureVisible(find.text('Spara samling'));
    await tester.tap(find.text('Spara samling'));
    await tester.pumpAndSettle();
    await _acceptAudienceConfirmation(tester);

    expect(repo.updateGatheringCalls, 1);
    expect(repo.lastGatheringAudienceSelection, isNull);
    expect(repo.lastGatheringAudience, isNull);
  });

  testWidgets('the audience is shown, and the save waits for a yes', (
    tester,
  ) async {
    final repo = _FakeStudioRepository()
      ..gatheringAudiencePreview = _gatheringAudiencePreview(
        learnerCount: 42,
        purchaseSourcedLearnerCount: 3,
        classrooms: const [
          StudioGatheringAudiencePreviewClassroom(
            classroomId: 'classroom-healing',
            label: 'Healing steg 1',
            learnerCount: 31,
            purchaseSourcedLearnerCount: 3,
          ),
          StudioGatheringAudiencePreviewClassroom(
            classroomId: 'classroom-meditation',
            label: 'Meditation steg 2',
            learnerCount: 11,
            purchaseSourcedLearnerCount: 0,
          ),
        ],
      );
    await _pumpTeacherClassroom(
      tester,
      repository: repo,
      payload: _entryView(nextGathering: _scheduledGathering()),
    );
    await tester.pumpAndSettle();

    await tester.ensureVisible(find.text('Spara samling'));
    await tester.tap(find.text('Spara samling'));
    await tester.pumpAndSettle();

    expect(
      find.byKey(
        const ValueKey<String>('gathering-audience-confirmation-dialog'),
      ),
      findsOneWidget,
    );
    expect(find.text('42 elever får den här samlingen.'), findsOneWidget);
    expect(find.text('3 av dem har betalat för sin kurs.'), findsOneWidget);
    expect(find.text('Healing steg 1 — 31 elever'), findsOneWidget);
    expect(find.text('Meditation steg 2 — 11 elever'), findsOneWidget);
    expect(repo.previewGatheringAudienceCalls, 1);
    expect(repo.updateGatheringCalls, 0);

    await _acceptAudienceConfirmation(tester);

    expect(repo.updateGatheringCalls, 1);
    expect(
      repo.lastGatheringAudienceConfirmation?.audienceFingerprint,
      repo.gatheringAudiencePreview.audienceFingerprint,
    );
  });

  testWidgets('an audience that moved is restated, and confirmed again', (
    tester,
  ) async {
    final restated = _gatheringAudiencePreview(
      learnerCount: 45,
      audienceFingerprint:
          'bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb',
    );
    final repo = _FakeStudioRepository()
      ..updateGatheringStaleOnce = StudioGatheringAudienceStaleException(
        audience: restated,
        difference: const StudioGatheringAudienceDifference(
          addedLearnerCount: 3,
          removedLearnerCount: 0,
          addedClassroomLabels: ['Healing steg 2'],
          removedClassroomLabels: [],
        ),
      );
    await _pumpTeacherClassroom(
      tester,
      repository: repo,
      payload: _entryView(nextGathering: _scheduledGathering()),
    );
    await tester.pumpAndSettle();

    await tester.ensureVisible(find.text('Spara samling'));
    await tester.tap(find.text('Spara samling'));
    await tester.pumpAndSettle();
    await _acceptAudienceConfirmation(tester);

    expect(find.text('Målgruppen har ändrats'), findsOneWidget);
    expect(find.textContaining('3 har tillkommit'), findsOneWidget);
    expect(find.textContaining('Healing steg 2'), findsOneWidget);
    expect(find.text('45 elever får den här samlingen.'), findsOneWidget);
    expect(repo.updateGatheringCalls, 1);

    await _acceptAudienceConfirmation(tester);

    expect(repo.updateGatheringCalls, 2);
    expect(
      repo.lastGatheringAudienceConfirmation?.audienceFingerprint,
      restated.audienceFingerprint,
    );
    expect(find.text('Samlingen uppdaterades.'), findsOneWidget);
  });

  testWidgets('declining the restated audience still creates nothing', (
    tester,
  ) async {
    final repo = _FakeStudioRepository()
      ..updateGatheringStaleOnce = StudioGatheringAudienceStaleException(
        audience: _gatheringAudiencePreview(learnerCount: 45),
        difference: const StudioGatheringAudienceDifference(
          addedLearnerCount: 0,
          removedLearnerCount: 2,
          addedClassroomLabels: [],
          removedClassroomLabels: ['Meditation steg 2'],
        ),
      );
    await _pumpTeacherClassroom(
      tester,
      repository: repo,
      payload: _entryView(nextGathering: _scheduledGathering()),
    );
    await tester.pumpAndSettle();

    await tester.ensureVisible(find.text('Spara samling'));
    await tester.tap(find.text('Spara samling'));
    await tester.pumpAndSettle();
    await _acceptAudienceConfirmation(tester);

    expect(find.textContaining('2 har fallit bort'), findsOneWidget);

    await tester.tap(
      find.byKey(
        const ValueKey<String>('gathering-audience-confirmation-cancel'),
      ),
    );
    await tester.pumpAndSettle();

    expect(repo.updateGatheringCalls, 1);
    expect(find.text('Samlingen uppdaterades.'), findsNothing);
  });

  testWidgets('declining the audience creates nothing', (tester) async {
    final repo = _FakeStudioRepository();
    await _pumpTeacherClassroom(
      tester,
      repository: repo,
      payload: _entryView(nextGathering: _scheduledGathering()),
    );
    await tester.pumpAndSettle();

    await tester.ensureVisible(find.text('Spara samling'));
    await tester.tap(find.text('Spara samling'));
    await tester.pumpAndSettle();

    await tester.tap(
      find.byKey(
        const ValueKey<String>('gathering-audience-confirmation-cancel'),
      ),
    );
    await tester.pumpAndSettle();

    expect(repo.updateGatheringCalls, 0);
    expect(repo.createGatheringCalls, 0);
  });

  testWidgets('an empty selection is shown as the outcome it is', (
    tester,
  ) async {
    final repo = _FakeStudioRepository()
      ..gatheringAudiencePreview = _gatheringAudiencePreview(
        audienceSource: 'current_classroom',
        learnerCount: 4,
      );
    await _pumpTeacherClassroom(
      tester,
      repository: repo,
      payload: _entryView(nextGathering: _scheduledGathering()),
    );
    await tester.pumpAndSettle();

    await tester.ensureVisible(find.text('Spara samling'));
    await tester.tap(find.text('Spara samling'));
    await tester.pumpAndSettle();

    expect(
      find.text(
        'Du har inte valt någon målgrupp, så samlingen går bara till det här '
        'klassrummet.',
      ),
      findsOneWidget,
    );
    expect(repo.lastPreviewedAudienceSelection, isNull);
  });

  testWidgets('an audience that cannot be shown is not saved', (tester) async {
    final repo = _FakeStudioRepository()
      ..previewGatheringAudienceError = StateError('audience unavailable');
    await _pumpTeacherClassroom(
      tester,
      repository: repo,
      payload: _entryView(nextGathering: _scheduledGathering()),
    );
    await tester.pumpAndSettle();

    await tester.ensureVisible(find.text('Spara samling'));
    await tester.tap(find.text('Spara samling'));
    await tester.pumpAndSettle();

    expect(
      find.byKey(
        const ValueKey<String>('gathering-audience-confirmation-dialog'),
      ),
      findsNothing,
    );
    expect(repo.updateGatheringCalls, 0);
    expect(
      find.text('Målgruppen kunde inte visas, så inget sparades.'),
      findsOneWidget,
    );
  });

  testWidgets('each option shows the coverage counted for this visit', (
    tester,
  ) async {
    final repo = _FakeStudioRepository();
    await _pumpTeacherClassroom(
      tester,
      repository: repo,
      payload: _entryView(nextGathering: _scheduledGathering()),
    );
    await tester.pumpAndSettle();

    await tester.ensureVisible(
      find.byKey(const ValueKey<String>('next-gathering-audience-section')),
    );
    await tester.tap(find.text('Målgrupp'));
    await tester.pumpAndSettle();

    expect(find.text('1 klassrum · 31 elever'), findsOneWidget);
    expect(find.text('5 klassrum · 103 elever'), findsOneWidget);
    expect(find.text('1 klassrum · 4 elever'), findsOneWidget);
    expect(repo.fetchGatheringAudienceOptionsCalls, 1);
  });

  testWidgets('reopening the classroom recounts the audience menu', (
    tester,
  ) async {
    final repo = _FakeStudioRepository();
    await _pumpTeacherClassroom(
      tester,
      repository: repo,
      payload: _entryView(nextGathering: _scheduledGathering()),
    );
    await tester.pumpAndSettle();
    expect(repo.fetchGatheringAudienceOptionsCalls, 1);

    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pumpAndSettle();

    repo.gatheringAudienceOptions = _gatheringAudienceOptions(
      courseFamilies: const [
        StudioGatheringAudienceCourseFamilyOption(
          courseFamilyId: 'course-family-healing',
          label: 'Healing',
          classroomCount: 1,
          learnerCount: 44,
        ),
      ],
      audienceGroups: const [],
    );

    await _pumpTeacherClassroom(
      tester,
      repository: repo,
      payload: _entryView(nextGathering: _scheduledGathering()),
    );
    await tester.pumpAndSettle();

    expect(repo.fetchGatheringAudienceOptionsCalls, 2);

    await tester.ensureVisible(
      find.byKey(const ValueKey<String>('next-gathering-audience-section')),
    );
    await tester.tap(find.text('Målgrupp'));
    await tester.pumpAndSettle();

    expect(find.text('1 klassrum · 44 elever'), findsOneWidget);
    expect(find.text('1 klassrum · 31 elever'), findsNothing);
  });

  testWidgets('booking calendar cancel keeps gathering draft unchanged', (
    tester,
  ) async {
    final repo = _FakeStudioRepository();
    await _pumpTeacherClassroom(
      tester,
      repository: repo,
      payload: _entryView(
        nextGathering: const ClassroomNextGathering(
          state: 'scheduled',
          gatheringId: 'gathering-1',
          title: 'Kvällens samling',
          description: 'Vi samlas kring veckans tema.',
          startsAt: '2026-07-02T17:00:00Z',
          endsAt: '2026-07-02T18:00:00Z',
        ),
      ),
    );

    await tester.ensureVisible(
      find.byKey(const ValueKey<String>('next-gathering-calendar-button')),
    );
    await tester.tap(
      find.byKey(const ValueKey<String>('next-gathering-calendar-button')),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.text('90 min'));
    await tester.pumpAndSettle();
    await tester.tap(
      find.byKey(const ValueKey<String>('booking-calendar-cancel')),
    );
    await tester.pumpAndSettle();

    await tester.ensureVisible(find.text('Spara samling'));
    await tester.tap(find.text('Spara samling'));
    await tester.pumpAndSettle();
    await _acceptAudienceConfirmation(tester);

    expect(repo.updateGatheringCalls, 1);
    expect(repo.lastGatheringId, 'gathering-1');
    expect(repo.lastGatheringDurationMinutes, 60);
  });

  testWidgets('normal booking calendar advisory proceeds without dialog', (
    tester,
  ) async {
    final repo = _FakeStudioRepository(
      bookingCalendarProjection: _bookingCalendarProjection(
        bookings: [
          _bookingCalendarBlock(
            bookingId: 'booking-normal',
            scheduledStartAt: DateTime.utc(2026, 7, 2, 17),
          ),
        ],
      ),
    );
    await _pumpTeacherClassroom(
      tester,
      repository: repo,
      payload: _entryView(nextGathering: _scheduledGathering()),
    );

    await tester.ensureVisible(
      find.byKey(const ValueKey<String>('next-gathering-calendar-button')),
    );
    await tester.tap(
      find.byKey(const ValueKey<String>('next-gathering-calendar-button')),
    );
    await tester.pumpAndSettle();
    expect(find.text('Nära annan bokning'), findsNothing);
    expect(find.text('Samtidig bokning'), findsNothing);

    await tester.tap(
      find.byKey(const ValueKey<String>('booking-calendar-confirm')),
    );
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text('Spara samling'));
    await tester.tap(find.text('Spara samling'));
    await tester.pumpAndSettle();
    await _acceptAudienceConfirmation(tester);

    expect(
      find.byKey(const ValueKey<String>('booking-calendar-advisory-dialog')),
      findsNothing,
    );
    expect(repo.updateGatheringCalls, 1);
  });

  testWidgets('adjacent advisory dialog can cancel existing save flow', (
    tester,
  ) async {
    final repo = _FakeStudioRepository(
      bookingCalendarProjection: _bookingCalendarProjection(
        bookings: [
          _bookingCalendarBlock(
            bookingId: 'booking-adjacent',
            scheduledStartAt: DateTime.utc(2026, 7, 2, 17),
            awarenessLevel: 'adjacent',
            recommendationCode:
                'booking_calendar.recommendation.consider_transition_time',
            relatedBookingIds: const ['booking-nearby'],
          ),
        ],
      ),
    );
    await _pumpTeacherClassroom(
      tester,
      repository: repo,
      payload: _entryView(nextGathering: _scheduledGathering()),
    );

    await tester.ensureVisible(
      find.byKey(const ValueKey<String>('next-gathering-calendar-button')),
    );
    await tester.tap(
      find.byKey(const ValueKey<String>('next-gathering-calendar-button')),
    );
    await tester.pumpAndSettle();
    expect(find.text('Nära annan bokning'), findsOneWidget);

    await tester.tap(
      find.byKey(const ValueKey<String>('booking-calendar-confirm')),
    );
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text('Spara samling'));
    await tester.tap(find.text('Spara samling'));
    await tester.pumpAndSettle();
    await _acceptAudienceConfirmation(tester);

    expect(
      find.byKey(const ValueKey<String>('booking-calendar-advisory-dialog')),
      findsOneWidget,
    );
    expect(find.text('Nära en annan bokning'), findsOneWidget);
    expect(find.text('Fortsätt boka'), findsOneWidget);
    expect(repo.updateGatheringCalls, 0);

    await tester.tap(
      find.byKey(const ValueKey<String>('booking-calendar-advisory-cancel')),
    );
    await tester.pumpAndSettle();

    expect(
      find.byKey(const ValueKey<String>('booking-calendar-advisory-dialog')),
      findsNothing,
    );
    expect(repo.updateGatheringCalls, 0);
  });

  testWidgets('overlapping advisory dialog can continue existing save flow', (
    tester,
  ) async {
    final repo = _FakeStudioRepository(
      bookingCalendarProjection: _bookingCalendarProjection(
        bookings: [
          _bookingCalendarBlock(
            bookingId: 'booking-overlap',
            scheduledStartAt: DateTime.utc(2026, 7, 2, 17),
            awarenessLevel: 'overlapping',
            recommendationCode:
                'booking_calendar.recommendation.simultaneous_live_classrooms',
            relatedBookingIds: const ['booking-same-time'],
          ),
        ],
      ),
    );
    await _pumpTeacherClassroom(
      tester,
      repository: repo,
      payload: _entryView(nextGathering: _scheduledGathering()),
    );

    await tester.ensureVisible(
      find.byKey(const ValueKey<String>('next-gathering-calendar-button')),
    );
    await tester.tap(
      find.byKey(const ValueKey<String>('next-gathering-calendar-button')),
    );
    await tester.pumpAndSettle();
    expect(find.text('Samtidig bokning'), findsOneWidget);

    await tester.tap(
      find.byKey(const ValueKey<String>('booking-calendar-confirm')),
    );
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text('Spara samling'));
    await tester.tap(find.text('Spara samling'));
    await tester.pumpAndSettle();
    await _acceptAudienceConfirmation(tester);

    expect(
      find.byKey(const ValueKey<String>('booking-calendar-advisory-dialog')),
      findsOneWidget,
    );
    expect(find.text('Samtidiga livelektioner'), findsOneWidget);
    expect(find.text('Boka ändå'), findsOneWidget);
    expect(repo.updateGatheringCalls, 0);

    await tester.tap(
      find.byKey(const ValueKey<String>('booking-calendar-advisory-continue')),
    );
    await tester.pumpAndSettle();
    await _acceptAudienceConfirmation(tester);

    expect(repo.updateGatheringCalls, 1);
    expect(repo.lastGatheringId, 'gathering-1');
    expect(find.text('Samlingen uppdaterades.'), findsOneWidget);
  });

  testWidgets('updates and cancels scheduled gathering through gathering API', (
    tester,
  ) async {
    final repo = _FakeStudioRepository();
    await _pumpTeacherClassroom(
      tester,
      repository: repo,
      payload: _entryView(
        nextGathering: const ClassroomNextGathering(
          state: 'scheduled',
          gatheringId: 'gathering-1',
          title: 'Kvällens samling',
          description: 'Vi samlas kring veckans tema.',
          startsAt: '2026-07-02T17:00:00Z',
          endsAt: '2026-07-02T18:00:00Z',
        ),
      ),
    );

    await tester.ensureVisible(
      find.byKey(const ValueKey<String>('next-gathering-title-field')),
    );
    await tester.enterText(
      find.byKey(const ValueKey<String>('next-gathering-title-field')),
      'Uppdaterad samling',
    );
    await tester.ensureVisible(find.text('Spara samling'));
    await tester.tap(find.text('Spara samling'));
    await tester.pumpAndSettle();
    await _acceptAudienceConfirmation(tester);

    expect(repo.updateGatheringCalls, 1);
    expect(repo.lastGatheringId, 'gathering-1');
    expect(repo.lastGatheringTitle, 'Uppdaterad samling');
    expect(find.text('Samlingen uppdaterades.'), findsOneWidget);

    await tester.ensureVisible(find.text('Ställ in'));
    await tester.tap(find.text('Ställ in'));
    await tester.pumpAndSettle();

    expect(repo.cancelGatheringCalls, 1);
    expect(repo.lastGatheringId, 'gathering-1');
    expect(repo.lastGatheringCancelReason, 'teacher_cancelled');
    expect(find.text('Samlingen ställdes in.'), findsOneWidget);
  });

  testWidgets('renders backend-owned Live lifecycle controls', (tester) async {
    await _pumpTeacherClassroom(
      tester,
      payload: _entryView(
        nextGathering: const ClassroomNextGathering(
          state: 'scheduled',
          gatheringId: 'gathering-1',
          title: 'Kvällens samling',
          startsAt: '2026-07-02T17:00:00Z',
          endsAt: '2026-07-02T18:00:00Z',
        ),
        liveState: const ClassroomLiveState(
          state: 'scheduled',
          gatheringId: 'gathering-1',
          allowedActions: ['start_live', 'abort_live'],
        ),
      ),
    );

    final liveScene = find.byKey(const ValueKey<String>('teacher-live-scene'));
    final lifecycle = find.byKey(
      const ValueKey<String>('live-lifecycle-controls'),
    );

    expect(liveScene, findsOneWidget);
    expect(
      find.byKey(const ValueKey<String>('teacher-preparation-panel')),
      findsNothing,
    );
    expect(lifecycle, findsOneWidget);
    expect(find.descendant(of: liveScene, matching: lifecycle), findsOneWidget);
    expect(
      find.descendant(of: lifecycle, matching: find.text('Nuvarande läge')),
      findsOneWidget,
    );
    expect(
      find.descendant(of: lifecycle, matching: find.text('Möjliga steg')),
      findsOneWidget,
    );
    expect(find.text('Live är planerad'), findsOneWidget);
    expect(find.text('Förbered livelektionen'), findsNothing);
    expect(find.text('Starta livelektionen'), findsNWidgets(2));
    expect(find.text('Avbryt livelektionen'), findsOneWidget);
    expect(find.textContaining('session', findRichText: true), findsNothing);
    expect(find.textContaining('LiveKit'), findsNothing);
  });

  testWidgets(
    'offers no preparation press even when a stale backend advertises it',
    (tester) async {
      final repo = _FakeStudioRepository();
      await _pumpTeacherClassroom(
        tester,
        repository: repo,
        payload: _entryView(
          nextGathering: const ClassroomNextGathering(
            state: 'scheduled',
            gatheringId: 'gathering-1',
            title: 'Kvällens samling',
            startsAt: '2026-07-02T17:00:00Z',
            endsAt: '2026-07-02T18:00:00Z',
          ),
          liveState: const ClassroomLiveState(
            state: 'scheduled',
            gatheringId: 'gathering-1',
            allowedActions: ['prepare_live', 'start_live', 'abort_live'],
          ),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.text('Förbered livelektionen'), findsNothing);
      expect(find.text('Starta livelektionen'), findsNWidgets(2));
      expect(find.text('Avbryt livelektionen'), findsOneWidget);
    },
  );

  testWidgets(
    'renders Go Live transition overlay while backend owns the transition',
    (tester) async {
      AveliObservability.resetForTesting();
      final repo = _FakeStudioRepository()
        ..startLiveCompleter = Completer<StudioClassroomLiveLifecycleResult>();
      await _pumpTeacherClassroom(
        tester,
        repository: repo,
        disableAnimations: true,
        payload: _entryView(
          nextGathering: const ClassroomNextGathering(
            state: 'scheduled',
            gatheringId: 'gathering-1',
            title: 'Kvällens samling',
            startsAt: '2026-07-02T17:00:00Z',
            endsAt: '2026-07-02T18:00:00Z',
          ),
          liveState: const ClassroomLiveState(
            state: 'preparing',
            gatheringId: 'gathering-1',
            allowedActions: ['start_live', 'abort_live'],
          ),
        ),
      );

      final startLiveAction = find
          .descendant(
            of: find.byKey(const ValueKey<String>('live-lifecycle-controls')),
            matching: find.text('Starta livelektionen'),
          )
          .last;
      await tester.ensureVisible(startLiveAction);
      await tester.tap(startLiveAction);
      await tester.pump();

      expect(repo.startLiveCalls, 1);
      expect(repo.lastLiveReasonCode, 'teacher_live_start');
      expect(
        find.byKey(const ValueKey<String>('live-classroom-transition-overlay')),
        findsOneWidget,
      );
      expect(find.text('Klassrummet börjar'), findsOneWidget);
      expect(find.text('Du har valt att starta'), findsOneWidget);
      final transitionOverlay = find.byKey(
        const ValueKey<String>('live-classroom-transition-overlay'),
      );
      final lifecycleFocusIsolation = tester.widget<ExcludeFocus>(
        find
            .ancestor(
              of: find.byKey(const ValueKey<String>('live-lifecycle-controls')),
              matching: find.byType(ExcludeFocus),
            )
            .first,
      );
      expect(lifecycleFocusIsolation.excluding, isTrue);
      expect(
        tester
            .widget<LinearProgressIndicator>(
              find.descendant(
                of: transitionOverlay,
                matching: find.byType(LinearProgressIndicator),
              ),
            )
            .value,
        0.5,
      );
      final transitionStatus = tester
          .widgetList<Semantics>(find.byType(Semantics))
          .where(
            (widget) =>
                widget.properties.label ==
                'Klassrummet börjar. Vi tar klassrummet från förberedelse till undervisning.',
          );
      expect(transitionStatus, hasLength(1));
      expect(find.textContaining('provider', findRichText: true), findsNothing);
      expect(
        find.textContaining('transport', findRichText: true),
        findsNothing,
      );
      expect(find.textContaining('LiveKit'), findsNothing);

      repo.startLiveCompleter!.complete(
        _liveResult(
          state: 'live',
          gatheringId: 'gathering-1',
          allowedActions: const ['end_live'],
        ),
      );
      await tester.pumpAndSettle();

      expect(
        find.text('Klassrummet är live. Du tas in i lektionen.'),
        findsOneWidget,
      );
      expect(find.text('Live pågår'), findsOneWidget);
      final eventNames = AveliObservability.eventsSnapshot()
          .map((event) => event['event_name'])
          .toList();
      expect(eventNames, contains('live_classroom_transition_requested'));
      expect(eventNames, contains('live_classroom_transition_accepted'));
      expect(eventNames, contains('live_classroom_projection_updated'));
      expect(eventNames, contains('live_classroom_transition_completed'));
    },
  );

  testWidgets('renders Go Live failure recovery without transport language', (
    tester,
  ) async {
    final repo = _FakeStudioRepository()
      ..startLiveError = StateError('backend rejected transition');
    await _pumpTeacherClassroom(
      tester,
      repository: repo,
      payload: _entryView(
        nextGathering: const ClassroomNextGathering(
          state: 'scheduled',
          gatheringId: 'gathering-1',
          title: 'Kvällens samling',
          startsAt: '2026-07-02T17:00:00Z',
          endsAt: '2026-07-02T18:00:00Z',
        ),
        liveState: const ClassroomLiveState(
          state: 'preparing',
          gatheringId: 'gathering-1',
          allowedActions: ['start_live'],
        ),
      ),
    );

    final startLiveAction = find
        .descendant(
          of: find.byKey(const ValueKey<String>('live-lifecycle-controls')),
          matching: find.text('Starta livelektionen'),
        )
        .last;
    await tester.ensureVisible(startLiveAction);
    await tester.tap(startLiveAction);
    await tester.pumpAndSettle();

    expect(repo.startLiveCalls, 1);
    expect(find.text('Klassrummet kunde inte börja.'), findsOneWidget);
    expect(
      find.byKey(const ValueKey<String>('live-classroom-transition-recovery')),
      findsOneWidget,
    );
    final recoveryButton = tester.widget<FilledButton>(
      find.descendant(
        of: find.byKey(
          const ValueKey<String>('live-classroom-transition-recovery'),
        ),
        matching: find.byType(FilledButton),
      ),
    );
    expect(recoveryButton.autofocus, isTrue);
    expect(find.textContaining('provider', findRichText: true), findsNothing);
    expect(find.textContaining('transport', findRichText: true), findsNothing);
    expect(find.textContaining('LiveKit'), findsNothing);
  });

  testWidgets(
    'renders Closing the Classroom feedback while backend ends the lesson',
    (tester) async {
      AveliObservability.resetForTesting();
      final repo = _FakeStudioRepository()
        ..endLiveCompleter = Completer<StudioClassroomLiveLifecycleResult>();
      await _pumpTeacherClassroom(
        tester,
        repository: repo,
        payload: _entryView(
          nextGathering: const ClassroomNextGathering(
            state: 'scheduled',
            gatheringId: 'gathering-1',
            title: 'Kvällens samling',
            startsAt: '2026-07-02T17:00:00Z',
            endsAt: '2026-07-02T18:00:00Z',
          ),
          liveState: const ClassroomLiveState(
            state: 'live',
            gatheringId: 'gathering-1',
            allowedActions: ['end_live'],
          ),
          recording: const ClassroomRecording(
            state: 'stopping',
            visibility: 'visible',
            reasonCode: 'classroom.recording.stopping',
          ),
        ),
      );

      await tester.ensureVisible(find.text('Avsluta lektion'));
      await tester.tap(find.text('Avsluta lektion'));
      await tester.pump();

      expect(repo.endLiveCalls, 1);
      expect(repo.lastLiveReasonCode, 'teacher_live_end');
      final overlay = find.byKey(
        const ValueKey<String>('live-classroom-closing-overlay'),
      );
      expect(overlay, findsOneWidget);
      expect(find.text('Klassrummet rundar av'), findsOneWidget);
      expect(find.text('Avslutet är mottaget'), findsOneWidget);
      expect(find.text('Inspelningen görs klar separat'), findsOneWidget);
      expect(
        find.descendant(
          of: overlay,
          matching: find.textContaining('provider', findRichText: true),
        ),
        findsNothing,
      );
      expect(
        find.descendant(
          of: overlay,
          matching: find.textContaining('transport', findRichText: true),
        ),
        findsNothing,
      );

      repo.endLiveCompleter!.complete(
        _liveResult(state: 'ended', gatheringId: 'gathering-1'),
      );
      await tester.pumpAndSettle();

      expect(find.text('Lektionen avslutades.'), findsOneWidget);
      expect(find.text('Klassrummet vilar'), findsOneWidget);
      final eventNames = AveliObservability.eventsSnapshot()
          .map((event) => event['event_name'])
          .toList();
      expect(eventNames, contains('lesson_ending_requested'));
      expect(eventNames, contains('lesson_ending_accepted'));
      expect(eventNames, contains('lesson_ending_projection_updated'));
      expect(eventNames, contains('recording_processing_continued'));
      expect(eventNames, contains('lesson_ended'));
    },
  );

  testWidgets('renders lesson ending recovery without transport language', (
    tester,
  ) async {
    final repo = _FakeStudioRepository()
      ..endLiveError = StateError('backend rejected ending');
    await _pumpTeacherClassroom(
      tester,
      repository: repo,
      payload: _entryView(
        nextGathering: const ClassroomNextGathering(
          state: 'scheduled',
          gatheringId: 'gathering-1',
          title: 'Kvällens samling',
          startsAt: '2026-07-02T17:00:00Z',
          endsAt: '2026-07-02T18:00:00Z',
        ),
        liveState: const ClassroomLiveState(
          state: 'live',
          gatheringId: 'gathering-1',
          allowedActions: ['end_live'],
        ),
      ),
    );

    await tester.ensureVisible(find.text('Avsluta lektion'));
    await tester.tap(find.text('Avsluta lektion'));
    await tester.pumpAndSettle();

    expect(repo.endLiveCalls, 1);
    expect(find.text('Klassrummet kunde inte avslutas.'), findsOneWidget);
    expect(
      find.byKey(const ValueKey<String>('live-classroom-closing-recovery')),
      findsOneWidget,
    );
    expect(find.textContaining('provider', findRichText: true), findsNothing);
    expect(find.textContaining('transport', findRichText: true), findsNothing);
    expect(find.textContaining('LiveKit'), findsNothing);
  });

  testWidgets(
    'renders Replay transition processing without ownership leakage',
    (tester) async {
      AveliObservability.resetForTesting();
      final repo = _FakeStudioRepository(
        teacherReplayPublication: const StudioReplayTeacherProjection(
          state: 'processing',
          reasonCode: 'classroom.replay.pending',
          items: [
            StudioReplayTeacherItem(
              replayId: null,
              recordingArtifactId: 'artifact-processing',
              title: 'Processing lesson',
              description: null,
              displayOrder: 1,
              publicationStatus: 'processing',
              mediaType: 'video',
              publishedAt: null,
              canPublish: false,
              canRemove: true,
              awaitingTeacherPublish: false,
            ),
          ],
        ),
      );
      await _pumpTeacherClassroom(
        tester,
        repository: repo,
        payload: _entryView(
          liveState: const ClassroomLiveState(state: 'ended'),
          recording: const ClassroomRecording(
            state: 'finalizing',
            visibility: 'visible',
            reasonCode: 'classroom.recording.processing',
          ),
        ),
      );
      await tester.pumpAndSettle();

      final transition = find.byKey(
        const ValueKey<String>('teacher-replay-transition'),
      );
      expect(transition, findsOneWidget);
      expect(
        find.descendant(of: transition, matching: find.text('Görs klar')),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: transition,
          matching: find.textContaining('Klassrummet gör återblicken klar'),
        ),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: transition,
          matching: find.widgetWithText(TextButton, 'Publicera'),
        ),
        findsNothing,
      );
      expect(repo.publishReplayCalls, 0);
      expect(find.textContaining('provider', findRichText: true), findsNothing);
      expect(
        find.textContaining('transport', findRichText: true),
        findsNothing,
      );
      expect(find.textContaining('storage', findRichText: true), findsNothing);
      expect(
        find.textContaining('recording_artifact', findRichText: true),
        findsNothing,
      );
      expect(find.textContaining('artifact-processing'), findsNothing);

      final eventNames = AveliObservability.eventsSnapshot()
          .map((event) => event['event_name'])
          .toList();
      expect(eventNames, contains('teacher_replay_transition_started'));
      expect(eventNames, contains('teacher_replay_processing'));
    },
  );

  testWidgets('renders Replay available transition state', (tester) async {
    AveliObservability.resetForTesting();
    await _pumpTeacherClassroom(
      tester,
      repository: _FakeStudioRepository(
        teacherReplayPublication: const StudioReplayTeacherProjection(
          state: 'published',
          reasonCode: 'classroom.replay.published',
          items: [
            StudioReplayTeacherItem(
              replayId: 'replay-ready',
              recordingArtifactId: 'artifact-ready',
              title: 'Ready lesson',
              description: null,
              displayOrder: 1,
              publicationStatus: 'published',
              mediaType: 'video',
              publishedAt: '2026-07-02T12:00:00Z',
              canPublish: false,
              canRemove: true,
              awaitingTeacherPublish: false,
            ),
          ],
        ),
      ),
      payload: _entryView(liveState: const ClassroomLiveState(state: 'ended')),
    );
    await tester.pumpAndSettle();

    final transition = find.byKey(
      const ValueKey<String>('teacher-replay-transition'),
    );
    expect(transition, findsOneWidget);
    expect(
      find.descendant(of: transition, matching: find.text('Publicerad')),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: transition,
        matching: find.text('Eleverna kan återvända till den här samlingen.'),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: transition,
        matching: find.textContaining('provider', findRichText: true),
      ),
      findsNothing,
    );
    expect(
      find.descendant(
        of: transition,
        matching: find.textContaining('storage', findRichText: true),
      ),
      findsNothing,
    );

    final eventNames = AveliObservability.eventsSnapshot()
        .map((event) => event['event_name'])
        .toList();
    expect(eventNames, contains('teacher_replay_transition_started'));
    expect(eventNames, contains('teacher_replay_available'));
  });

  testWidgets('renders Replay unavailable transition state', (tester) async {
    AveliObservability.resetForTesting();
    await _pumpTeacherClassroom(
      tester,
      repository: _FakeStudioRepository(
        teacherReplayPublication: const StudioReplayTeacherProjection(
          state: 'unavailable',
          reasonCode: 'classroom.replay.unavailable',
          items: [],
        ),
      ),
      payload: _entryView(liveState: const ClassroomLiveState(state: 'ended')),
    );
    await tester.pumpAndSettle();

    final transition = find.byKey(
      const ValueKey<String>('teacher-replay-transition'),
    );
    expect(transition, findsOneWidget);
    expect(
      find.descendant(
        of: transition,
        matching: find.textContaining('Här visas de repriser eleverna ser.'),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: transition,
        matching: find.textContaining('provider', findRichText: true),
      ),
      findsNothing,
    );
    expect(
      find.descendant(
        of: transition,
        matching: find.textContaining('storage', findRichText: true),
      ),
      findsNothing,
    );

    final eventNames = AveliObservability.eventsSnapshot()
        .map((event) => event['event_name'])
        .toList();
    expect(eventNames, contains('teacher_replay_transition_started'));
    expect(eventNames, contains('teacher_replay_unavailable'));
  });

  testWidgets('the teacher classroom reads the replay list exactly once', (
    tester,
  ) async {
    final repo = _FakeStudioRepository();
    await _pumpTeacherClassroom(
      tester,
      repository: repo,
      payload: _entryView(liveState: const ClassroomLiveState(state: 'ended')),
    );
    await tester.pumpAndSettle();

    expect(
      repo.fetchTeacherReplayCalls,
      1,
      reason: 'one panel over the route, so one read at mount',
    );
  });

  testWidgets('a broken replay read says so and never draws emptiness', (
    tester,
  ) async {
    final repo = _FakeStudioRepository()
      ..fetchTeacherReplaysError = StateError('list read failed');
    await _pumpTeacherClassroom(
      tester,
      repository: repo,
      payload: _entryView(liveState: const ClassroomLiveState(state: 'ended')),
    );
    await tester.pumpAndSettle();

    final transition = find.byKey(
      const ValueKey<String>('teacher-replay-transition'),
    );
    expect(transition, findsOneWidget);
    expect(
      find.descendant(
        of: transition,
        matching: find.text('Återblicken kunde inte hämtas just nu.'),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(of: transition, matching: find.text('Försök igen')),
      findsOneWidget,
    );
    expect(
      find.textContaining('just nu väntar ingen på publicering'),
      findsNothing,
      reason: 'a read failure is not emptiness',
    );

    repo.fetchTeacherReplaysError = null;
    final retry = find.descendant(
      of: transition,
      matching: find.text('Försök igen'),
    );
    await tester.ensureVisible(retry);
    await tester.pumpAndSettle();
    await tester.tap(retry);
    await tester.pumpAndSettle();

    expect(repo.fetchTeacherReplayCalls, 2);
    expect(find.text('Återblicken kunde inte hämtas just nu.'), findsNothing);
  });

  testWidgets(
    'go-live is the teacher Join intent: one press, teaching (JS-01 §2.1/§2.2)',
    (tester) async {
      AveliObservability.resetForTesting();
      final authoritySource = _CountingTeacherJoinAuthoritySource();
      final repo = _FakeStudioRepository()
        ..startLiveCompleter = Completer<StudioClassroomLiveLifecycleResult>();
      repo.entryViewPayload = _entryView(
        nextGathering: _scheduledGathering(),
        liveState: const ClassroomLiveState(
          state: 'scheduled',
          gatheringId: 'gathering-1',
          allowedActions: ['start_live'],
        ),
      );
      await _pumpTeacherClassroom(
        tester,
        repository: repo,
        joinAuthoritySource: authoritySource,
      );
      await tester.pump();

      expect(
        find.byKey(const ValueKey<String>('teacher-live-join-readiness')),
        findsNothing,
      );
      expect(find.text('Gå in i klassrummet'), findsNothing);
      expect(
        find.byKey(const ValueKey<String>('teacher-shared-live-workspace')),
        findsNothing,
      );

      final startAction = find.text('Starta livelektionen').last;
      await tester.ensureVisible(startAction);
      await tester.tap(startAction);
      await tester.pump();

      repo.entryViewPayload = _entryView(
        nextGathering: _scheduledGathering(),
        liveState: const ClassroomLiveState(
          state: 'live',
          gatheringId: 'gathering-1',
          allowedActions: ['end_live'],
        ),
      );
      repo.startLiveCompleter!.complete(
        _liveResult(
          state: 'live',
          gatheringId: 'gathering-1',
          allowedActions: ['end_live'],
        ),
      );
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 250));
      await tester.pump(const Duration(milliseconds: 250));
      _drainNetworkImageExceptions(tester);

      expect(repo.startLiveCalls, 1);
      expect(find.text('Gå in i klassrummet'), findsNothing);
      expect(
        find.byKey(
          const ValueKey<String>('teacher-live-join-readiness-action'),
        ),
        findsNothing,
      );
      final workspace = find.byKey(
        const ValueKey<String>('teacher-shared-live-workspace'),
      );
      expect(workspace, findsOneWidget);
      expect(
        find.descendant(
          of: workspace,
          matching: find.text('Du är i klassrummet'),
        ),
        findsOneWidget,
      );
      expect(authoritySource.requests, 1);
      expect(find.textContaining('token', findRichText: true), findsNothing);
      expect(find.textContaining('provider', findRichText: true), findsNothing);
      expect(find.textContaining('LiveKit'), findsNothing);

      final eventNames = AveliObservability.eventsSnapshot()
          .map((event) => event['event_name'])
          .toList();
      expect(eventNames, contains('live_classroom_transition_requested'));
      expect(eventNames, contains('teacher_live_join_requested'));
      expect(eventNames, contains('teacher_live_transport_connected'));
      expect(eventNames, contains('teacher_live_joined'));
    },
  );

  testWidgets(
    'teacher arriving at their own running lesson is taken in without a press '
    '(JS-01 §1: no separate press to enter the running lesson)',
    (tester) async {
      AveliObservability.resetForTesting();
      await _pumpTeacherClassroom(
        tester,
        joinLive: false,
        payload: _entryView(
          nextGathering: const ClassroomNextGathering(
            state: 'scheduled',
            gatheringId: 'gathering-1',
            title: 'Kvällens samling',
            startsAt: '2026-07-02T17:00:00Z',
            endsAt: '2026-07-02T18:00:00Z',
          ),
          liveState: const ClassroomLiveState(
            state: 'live',
            gatheringId: 'gathering-1',
            allowedActions: ['end_live'],
          ),
        ),
      );
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 250));
      _drainNetworkImageExceptions(tester);

      expect(find.text('Gå in i klassrummet'), findsNothing);
      expect(
        find.byKey(
          const ValueKey<String>('teacher-live-join-readiness-action'),
        ),
        findsNothing,
      );
      final workspace = find.byKey(
        const ValueKey<String>('teacher-shared-live-workspace'),
      );
      expect(workspace, findsOneWidget);
      expect(
        find.byKey(
          const ValueKey<String>('teacher-teaching-hierarchy-primary'),
        ),
        findsOneWidget,
      );

      final eventNames = AveliObservability.eventsSnapshot()
          .map((event) => event['event_name'])
          .toList();
      expect(eventNames, contains('teacher_live_join_requested'));
      expect(eventNames, contains('teacher_live_transport_connected'));
      expect(eventNames, contains('teacher_live_joined'));
    },
  );

  testWidgets(
    'a go-live connection that failed offers the reload beside the retry',
    (tester) async {
      var reloads = 0;
      final authoritySource = _CountingTeacherJoinAuthoritySource(failFirst: 1);
      await _pumpTeacherClassroom(
        tester,
        joinLive: false,
        joinAuthoritySource: authoritySource,
        extraOverrides: [
          liveClassroomTeacherReloadProvider.overrideWithValue(
            () => reloads += 1,
          ),
        ],
        payload: _entryView(
          liveState: const ClassroomLiveState(
            state: 'live',
            gatheringId: 'gathering-1',
            allowedActions: ['end_live'],
          ),
        ),
      );
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 250));
      _drainNetworkImageExceptions(tester);

      expect(find.text('Det gick inte att gå in'), findsOneWidget);
      final retry = find.byKey(
        const ValueKey<String>('teacher-live-join-readiness-action'),
      );
      final reload = find.byKey(
        const ValueKey<String>('teacher-live-join-reload-action'),
      );
      expect(retry, findsOneWidget);
      expect(reload, findsOneWidget);
      expect(
        find.descendant(of: reload, matching: find.text('Ladda om sidan')),
        findsOneWidget,
      );
      expect(tester.getSize(reload).height, greaterThanOrEqualTo(48));
      expect(
        find.byKey(const ValueKey<String>('live-lifecycle-controls')),
        findsOneWidget,
      );

      await tester.ensureVisible(reload);
      await tester.tap(reload);
      await tester.pump();

      expect(reloads, 1);
      expect(authoritySource.requests, 1);

      await tester.tap(reload, warnIfMissed: false);
      await tester.pump();
      expect(reloads, 1);
    },
  );

  testWidgets(
    'the failed card keeps only the retry where no document can be reloaded',
    (tester) async {
      final authoritySource = _CountingTeacherJoinAuthoritySource(failFirst: 1);
      await _pumpTeacherClassroom(
        tester,
        joinLive: false,
        joinAuthoritySource: authoritySource,
        payload: _entryView(
          liveState: const ClassroomLiveState(
            state: 'live',
            gatheringId: 'gathering-1',
            allowedActions: ['end_live'],
          ),
        ),
      );
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 250));
      _drainNetworkImageExceptions(tester);

      expect(find.text('Det gick inte att gå in'), findsOneWidget);
      expect(
        find.byKey(
          const ValueKey<String>('teacher-live-join-readiness-action'),
        ),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey<String>('teacher-live-join-reload-action')),
        findsNothing,
      );
      expect(find.text('Ladda om sidan'), findsNothing);
    },
  );

  for (final failureReason in [
    'live_classroom_transport.authority_unavailable',
    'live_classroom_transport.authority_denied',
  ]) {
    testWidgets(
      'go-live succeeds but $failureReason: the teacher is told the truth and '
      'the live controls stay reachable (JS-01 §4; R0)',
      (tester) async {
        AveliObservability.resetForTesting();
        final authoritySource = _CountingTeacherJoinAuthoritySource(
          failFirst: 1,
          failureReason: failureReason,
        );
        await _pumpTeacherClassroom(
          tester,
          joinLive: false,
          joinAuthoritySource: authoritySource,
          payload: _entryView(
            liveState: const ClassroomLiveState(
              state: 'live',
              gatheringId: 'gathering-1',
              allowedActions: ['end_live'],
            ),
          ),
        );
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 250));
        _drainNetworkImageExceptions(tester);

        expect(authoritySource.requests, 1);
        expect(
          find.byKey(const ValueKey<String>('teacher-shared-live-workspace')),
          findsNothing,
        );
        expect(find.text('Det gick inte att gå in'), findsOneWidget);
        expect(
          find.textContaining('Du undervisar inte än', findRichText: true),
          findsOneWidget,
        );
        expect(
          find.byKey(const ValueKey<String>('live-lifecycle-controls')),
          findsOneWidget,
        );
        final eventNames = AveliObservability.eventsSnapshot()
            .map((event) => event['event_name'])
            .toList();
        expect(eventNames, contains('teacher_live_transport_unavailable'));

        final retry = find.byKey(
          const ValueKey<String>('teacher-live-join-readiness-action'),
        );
        expect(retry, findsOneWidget);
        expect(
          find.descendant(of: retry, matching: find.text('Försök igen')),
          findsOneWidget,
        );
        await tester.pump(const Duration(seconds: 5));
        expect(authoritySource.requests, 1);
        await tester.ensureVisible(retry);
        await _focusWithKeyboard(tester, retry);
        await tester.sendKeyEvent(LogicalKeyboardKey.enter);
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 250));
        _drainNetworkImageExceptions(tester);

        expect(authoritySource.requests, 2);
        expect(
          find.byKey(const ValueKey<String>('teacher-shared-live-workspace')),
          findsOneWidget,
        );
      },
    );
  }

  testWidgets(
    'teacher shared live Classroom centers teaching without provider terms',
    (tester) async {
      AveliObservability.resetForTesting();
      final repository = _FakeStudioRepository();
      await _pumpTeacherClassroom(
        tester,
        repository: repository,
        payload: _entryView(
          nextGathering: const ClassroomNextGathering(
            state: 'scheduled',
            gatheringId: 'gathering-1',
            title: 'Kvällens samling',
            startsAt: '2026-07-02T17:00:00Z',
            endsAt: '2026-07-02T18:00:00Z',
          ),
          liveState: const ClassroomLiveState(
            state: 'live',
            gatheringId: 'gathering-1',
            allowedActions: ['end_live'],
          ),
          courseMaterial: const ClassroomCourseMaterial(
            state: 'available',
            visibility: 'visible',
            reasonCode: 'course_material_available',
            items: [
              ClassroomCourseMaterialItem(
                materialId: 'material-1',
                versionId: 'version-1',
                title: 'Live handout',
                description: 'A calm practice sheet.',
                groupLabel: 'Practice',
                displayOrder: 1,
                mediaType: 'document',
                downloadEndpoint: '/classrooms/classroom-1/material-1',
                unread: false,
                effectiveVersion: 1,
                publishedAt: '2026-07-02T11:00:00Z',
              ),
            ],
            unreadCount: 0,
          ),
          waitingRoom: _waitingRoom(
            state: 'ready',
            expectedCount: 8,
            joinedCount: 6,
            readyCount: 5,
            waitingCount: 1,
            pendingCount: 2,
          ),
        ),
      );
      await tester.pumpAndSettle();

      final workspace = find.byKey(
        const ValueKey<String>('teacher-shared-live-workspace'),
      );
      await tester.ensureVisible(workspace);
      await tester.pumpAndSettle();

      expect(workspace, findsOneWidget);
      expect(
        find.byKey(const ValueKey<String>('teacher-shared-live-teacher-video')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey<String>('teacher-shared-live-learner-video')),
        findsNothing,
      );
      expect(
        find.byKey(const ValueKey<String>('teacher-shared-live-participants')),
        findsOneWidget,
      );
      expect(
        find.descendant(
          of: find.byKey(
            const ValueKey<String>('teacher-shared-live-teacher-video'),
          ),
          matching: find.text('Väntar på video'),
        ),
        findsOneWidget,
      );
      expect(find.text('Elevernas plats'), findsNothing);
      expect(
        find.descendant(of: workspace, matching: find.text('Live handout')),
        findsNothing,
      );
      expect(
        find.descendant(of: workspace, matching: find.text('Current guidance')),
        findsNothing,
      );
      final boardDisclosure = find.byKey(
        const ValueKey<String>('teacher-shared-live-board-disclosure'),
      );
      final boardDisclosureAction = find.descendant(
        of: boardDisclosure,
        matching: find.text('Lärartavla i live'),
      );
      await tester.ensureVisible(boardDisclosureAction);
      await tester.tap(boardDisclosureAction);
      await tester.pumpAndSettle();
      final materialDisclosure = find.byKey(
        const ValueKey<String>('teacher-shared-live-material-disclosure'),
      );
      final materialDisclosureAction = find.descendant(
        of: materialDisclosure,
        matching: find.text('Material under lektionen'),
      );
      await tester.ensureVisible(materialDisclosureAction);
      await tester.tap(materialDisclosureAction);
      await tester.pumpAndSettle();
      expect(
        find.descendant(of: workspace, matching: find.text('Live handout')),
        findsOneWidget,
      );
      expect(
        find.descendant(of: workspace, matching: find.text('Current guidance')),
        findsNWidgets(2),
      );
      expect(repository.fetchTeacherConversationCalls, greaterThanOrEqualTo(1));
      expect(find.textContaining('token', findRichText: true), findsNothing);
      expect(find.textContaining('provider', findRichText: true), findsNothing);
      expect(
        find.textContaining('transport', findRichText: true),
        findsNothing,
      );
      expect(find.textContaining('LiveKit'), findsNothing);
      expect(
        find.textContaining('videomöte', findRichText: true),
        findsNothing,
      );

      final eventNames = AveliObservability.eventsSnapshot()
          .map((event) => event['event_name'])
          .toList();
      expect(eventNames, contains('teacher_live_joined'));
      expect(eventNames, contains('teacher_live_shared_classroom_active'));
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'same Gathering live transition refreshes recording through LC-01',
    (tester) async {
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      final repository = _FakeStudioRepository(
        recordingResult: _recordingResult(
          status: 'unavailable',
          allowedActions: const [],
        ),
      );
      repository.entryViewPayload = _entryView(
        liveState: const ClassroomLiveState(
          state: 'scheduled',
          reasonCode: 'live_scheduled',
          gatheringId: 'gathering-1',
          allowedActions: ['start_live'],
        ),
      );
      final initialProjection = const ClassroomLiveStateProjection(
        state: 'scheduled',
        visibility: 'visible',
        reasonCode: 'live_scheduled',
        gatheringId: 'gathering-1',
        startsAt: null,
        endsAt: null,
        allowedActions: <String>['start_live'],
      );
      final initialDeliverySignature =
          repository.entryViewPayload!.liveState.deliverySignature;
      final delivery = _P291DeliveryHarness(
        initialProjection: initialProjection,
      );

      await _pumpTeacherClassroom(
        tester,
        repository: repository,
        joinLive: false,
        extraOverrides: [delivery.override],
      );
      delivery.attach(tester);
      await tester.pump(const Duration(milliseconds: 10));
      expect(
        delivery.controller.isEligible,
        isTrue,
        reason: 'the open teacher page must activate canonical state delivery',
      );
      expect(repository.fetchRecordingStatusCalls, 1);
      expect(find.text('Inspelning är inte tillgänglig'), findsOneWidget);
      final liveStateRequestsBeforeTransition = delivery.liveStateRequestCount;
      final entryViewReadsBeforeTransition = delivery.entryViewReadCount;

      repository.entryViewPayload = _entryView(
        liveState: const ClassroomLiveState(
          state: 'live',
          reasonCode: 'live_active',
          gatheringId: 'gathering-1',
          allowedActions: ['end_live'],
        ),
      );
      repository.recordingResult = _recordingResult(
        status: 'available',
        allowedActions: const ['start_recording'],
      );
      delivery.projection = const ClassroomLiveStateProjection(
        state: 'live',
        visibility: 'visible',
        reasonCode: 'live_active',
        gatheringId: 'gathering-1',
        startsAt: null,
        endsAt: null,
        allowedActions: <String>['end_live'],
      );

      await delivery.advance(tester);

      expect(
        delivery.liveStateRequestCount,
        liveStateRequestsBeforeTransition + 1,
      );
      expect(delivery.entryViewReadCount, entryViewReadsBeforeTransition + 1);
      expect(
        repository.entryViewPayload!.liveState.deliverySignature,
        isNot(initialDeliverySignature),
      );
      expect(repository.fetchRecordingStatusCalls, 2);
      expect(repository.lastRecordingGatheringId, 'gathering-1');
      final semantics = tester.ensureSemantics();
      try {
        final startRecording = find.descendant(
          of: find.byKey(const ValueKey<String>('recording-controls')),
          matching: find.bySemanticsLabel('Starta inspelning'),
        );
        expect(startRecording, findsOneWidget);
        expect(
          tester
              .getSemantics(startRecording)
              .getSemanticsData()
              .hasAction(SemanticsAction.tap),
          isTrue,
        );
      } finally {
        semantics.dispose();
      }
    },
  );

  testWidgets('a stale pre-live GET cannot overwrite the live GET', (
    tester,
  ) async {
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    final stalePreLive = Completer<StudioClassroomRecordingControlResult>();
    final currentLive = Completer<StudioClassroomRecordingControlResult>();
    final repository = _FakeStudioRepository();
    repository
      ..entryViewPayload = _entryView(
        liveState: const ClassroomLiveState(
          state: 'scheduled',
          reasonCode: 'live_scheduled',
          gatheringId: 'gathering-1',
          allowedActions: ['start_live'],
        ),
      )
      ..recordingStatusResponses.addAll([
        stalePreLive.future,
        currentLive.future,
      ]);
    final delivery = _P291DeliveryHarness(
      initialProjection: const ClassroomLiveStateProjection(
        state: 'scheduled',
        visibility: 'visible',
        reasonCode: 'live_scheduled',
        gatheringId: 'gathering-1',
        startsAt: null,
        endsAt: null,
        allowedActions: <String>['start_live'],
      ),
    );

    await _pumpTeacherClassroom(
      tester,
      repository: repository,
      joinLive: false,
      extraOverrides: [delivery.override],
    );
    delivery.attach(tester);
    expect(repository.fetchRecordingStatusCalls, 1);
    final liveStateRequestsBeforeTransition = delivery.liveStateRequestCount;
    final entryViewReadsBeforeTransition = delivery.entryViewReadCount;

    repository.entryViewPayload = _entryView(
      liveState: const ClassroomLiveState(
        state: 'live',
        reasonCode: 'live_active',
        gatheringId: 'gathering-1',
        allowedActions: ['end_live'],
      ),
    );
    delivery.projection = const ClassroomLiveStateProjection(
      state: 'live',
      visibility: 'visible',
      reasonCode: 'live_active',
      gatheringId: 'gathering-1',
      startsAt: null,
      endsAt: null,
      allowedActions: <String>['end_live'],
    );
    await delivery.advance(tester);

    expect(
      delivery.liveStateRequestCount,
      liveStateRequestsBeforeTransition + 1,
    );
    expect(delivery.entryViewReadCount, entryViewReadsBeforeTransition + 1);
    expect(repository.fetchRecordingStatusCalls, 2);
    currentLive.complete(
      _recordingResult(
        status: 'available',
        allowedActions: const ['start_recording'],
      ),
    );
    await tester.pump();
    expect(find.text('Starta inspelning'), findsOneWidget);

    stalePreLive.complete(
      _recordingResult(status: 'unavailable', allowedActions: const []),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 10));

    expect(find.text('Starta inspelning'), findsOneWidget);
    expect(find.text('Inspelning är inte tillgänglig'), findsNothing);
  });

  testWidgets('a stale poll cannot overwrite a newer stop result', (
    tester,
  ) async {
    final stalePoll = Completer<StudioClassroomRecordingControlResult>();
    final repository = _FakeStudioRepository(
      recordingResult: _recordingResult(
        status: 'recording',
        allowedActions: const ['stop_recording'],
      ),
    );
    repository.recordingStatusResponses.addAll([
      Future<StudioClassroomRecordingControlResult>.value(
        _recordingResult(
          status: 'recording',
          allowedActions: const ['stop_recording'],
        ),
      ),
      stalePoll.future,
    ]);

    await _pumpTeacherClassroom(
      tester,
      repository: repository,
      payload: _entryView(
        liveState: const ClassroomLiveState(
          state: 'live',
          reasonCode: 'live_active',
          gatheringId: 'gathering-1',
          allowedActions: ['end_live'],
        ),
      ),
    );
    await tester.pump(const Duration(seconds: 3));
    await tester.pump();
    expect(repository.fetchRecordingStatusCalls, 2);

    await tester.ensureVisible(find.text('Stoppa inspelning'));
    await tester.tap(find.text('Stoppa inspelning'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 10));
    expect(repository.stopRecordingCalls, 1);
    expect(find.text('Inspelning stoppas'), findsOneWidget);

    stalePoll.complete(
      _recordingResult(
        status: 'recording',
        allowedActions: const ['stop_recording'],
      ),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 10));

    expect(find.text('Inspelning stoppas'), findsOneWidget);
    expect(find.text('Inspelning pågår'), findsNothing);
  });

  testWidgets('an old Gathering response cannot overwrite the new one', (
    tester,
  ) async {
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    final staleGathering = Completer<StudioClassroomRecordingControlResult>();
    final currentGathering = Completer<StudioClassroomRecordingControlResult>();
    final repository = _FakeStudioRepository();
    repository
      ..entryViewPayload = _entryView(
        liveState: const ClassroomLiveState(
          state: 'scheduled',
          reasonCode: 'live_scheduled',
          gatheringId: 'gathering-1',
          allowedActions: ['start_live'],
        ),
      )
      ..recordingStatusResponses.addAll([
        staleGathering.future,
        currentGathering.future,
      ]);
    final delivery = _P291DeliveryHarness(
      initialProjection: const ClassroomLiveStateProjection(
        state: 'scheduled',
        visibility: 'visible',
        reasonCode: 'live_scheduled',
        gatheringId: 'gathering-1',
        startsAt: null,
        endsAt: null,
        allowedActions: <String>['start_live'],
      ),
    );

    await _pumpTeacherClassroom(
      tester,
      repository: repository,
      joinLive: false,
      extraOverrides: [delivery.override],
    );
    delivery.attach(tester);
    expect(repository.fetchRecordingStatusCalls, 1);
    final liveStateRequestsBeforeTransition = delivery.liveStateRequestCount;
    final entryViewReadsBeforeTransition = delivery.entryViewReadCount;

    repository.entryViewPayload = _entryView(
      liveState: const ClassroomLiveState(
        state: 'scheduled',
        reasonCode: 'live_scheduled',
        gatheringId: 'gathering-2',
        allowedActions: ['start_live'],
      ),
    );
    delivery.projection = const ClassroomLiveStateProjection(
      state: 'scheduled',
      visibility: 'visible',
      reasonCode: 'live_scheduled',
      gatheringId: 'gathering-2',
      startsAt: null,
      endsAt: null,
      allowedActions: <String>['start_live'],
    );
    await delivery.advance(tester);
    expect(
      delivery.liveStateRequestCount,
      liveStateRequestsBeforeTransition + 1,
    );
    expect(delivery.entryViewReadCount, entryViewReadsBeforeTransition + 1);
    expect(repository.fetchRecordingStatusCalls, 2);

    currentGathering.complete(
      _recordingResult(
        gatheringId: 'gathering-2',
        status: 'available',
        allowedActions: const ['start_recording'],
      ),
    );
    await tester.pump();
    expect(find.text('Starta inspelning'), findsOneWidget);

    staleGathering.complete(
      _recordingResult(
        gatheringId: 'gathering-1',
        status: 'unavailable',
        allowedActions: const [],
      ),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 10));

    expect(find.text('Starta inspelning'), findsOneWidget);
    expect(find.text('Inspelning är inte tillgänglig'), findsNothing);
  });

  testWidgets('an already-live first build asks immediately', (
    tester,
  ) async {
    final repository = _FakeStudioRepository();

    await _pumpTeacherClassroom(
      tester,
      repository: repository,
      joinLive: false,
      payload: _entryView(
        liveState: const ClassroomLiveState(
          state: 'live',
          gatheringId: 'gathering-1',
          allowedActions: ['end_live'],
        ),
      ),
    );
    await tester.pump(const Duration(milliseconds: 50));

    expect(repository.fetchRecordingStatusCalls, greaterThan(0));
  });

  testWidgets('no lesson and backend refusal have different words', (
    tester,
  ) async {
    final noLessonRepository = _FakeStudioRepository();
    await _pumpTeacherClassroom(
      tester,
      repository: noLessonRepository,
      joinLive: false,
      payload: _entryView(
        liveState: const ClassroomLiveState(state: 'unavailable'),
      ),
    );
    await tester.pump(const Duration(milliseconds: 50));

    expect(find.text('Ingen livelektion att spela in ännu'), findsOneWidget);
    expect(
      find.text(
        'Klassrummet har ingen pågående livelektion att spela in ännu.',
      ),
      findsOneWidget,
    );
    expect(find.text('Inspelning är inte tillgänglig'), findsNothing);
    expect(noLessonRepository.fetchRecordingStatusCalls, 0);

    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pump();
    final refusedRepository = _FakeStudioRepository(
      recordingResult: _recordingResult(
        status: 'unavailable',
        allowedActions: const [],
      ),
    );
    await _pumpTeacherClassroom(
      tester,
      repository: refusedRepository,
      joinLive: false,
      payload: _entryView(
        liveState: const ClassroomLiveState(
          state: 'live',
          gatheringId: 'gathering-1',
          allowedActions: ['end_live'],
        ),
      ),
    );
    await tester.pump(const Duration(milliseconds: 50));

    expect(find.text('Inspelning är inte tillgänglig'), findsOneWidget);
    expect(
      find.text('Inspelning kan bara styras under en pågående livelektion.'),
      findsOneWidget,
    );
    expect(find.text('Ingen livelektion att spela in ännu'), findsNothing);
    expect(refusedRepository.fetchRecordingStatusCalls, greaterThan(0));
  });

  testWidgets('an unknown status renders no designed state', (
    tester,
  ) async {
    final repository = _FakeStudioRepository(
      recordingResult: _recordingResult(
        status: 'future_recording_state',
        allowedActions: const [],
      ),
    );
    await _pumpTeacherClassroom(
      tester,
      repository: repository,
      joinLive: false,
      payload: _entryView(
        liveState: const ClassroomLiveState(
          state: 'live',
          gatheringId: 'gathering-1',
          allowedActions: ['end_live'],
        ),
      ),
    );
    await tester.pump(const Duration(milliseconds: 50));

    expect(find.text('Okänt inspelningsläge'), findsOneWidget);
    expect(
      find.text(
        'Inspelningsläget kunde inte tolkas. Försök igen eller be om hjälp.',
      ),
      findsOneWidget,
    );
    expect(find.text('Okänt läge'), findsOneWidget);
    expect(find.text('Inspelning är inte tillgänglig'), findsNothing);
    expect(find.text('Redo för lärarens val'), findsNothing);
  });

  testWidgets(
    'compact recording edge preserves backend authority and semantics',
    (tester) async {
      await _pumpTeacherClassroom(
        tester,
        payload: _entryView(
          nextGathering: const ClassroomNextGathering(
            state: 'scheduled',
            gatheringId: 'gathering-1',
            title: 'Kvällens samling',
            startsAt: '2026-07-02T17:00:00Z',
            endsAt: '2026-07-02T18:00:00Z',
          ),
          liveState: const ClassroomLiveState(
            state: 'live',
            gatheringId: 'gathering-1',
            allowedActions: ['end_live'],
          ),
        ),
      );

      await tester.pumpAndSettle();

      expect(
        find.byKey(const ValueKey<String>('recording-controls')),
        findsOneWidget,
      );
      final controls = find.byKey(const ValueKey<String>('recording-controls'));
      for (final legacyText in const [
        'Liveinspelning',
        'Styr om lektionen spelas in och visa samma tydliga läge i klassrummet.',
        'Nuvarande läge',
        'Möjliga steg',
        'Inga inspelningssteg är öppna just nu.',
      ]) {
        expect(
          find.descendant(of: controls, matching: find.text(legacyText)),
          findsNothing,
          reason: legacyText,
        );
      }
      expect(find.text('Inspelning kan startas'), findsOneWidget);
      expect(find.text('Redo för lärarens val'), findsOneWidget);
      expect(find.text('Starta inspelning'), findsOneWidget);
      final semantics = tester.ensureSemantics();
      try {
        final startRecording = find.descendant(
          of: controls,
          matching: find.bySemanticsLabel('Starta inspelning'),
        );
        expect(startRecording, findsOneWidget);
        expect(
          tester
              .getSemantics(startRecording)
              .getSemanticsData()
              .hasAction(SemanticsAction.tap),
          isTrue,
        );
        final target = tester.getSize(
          find.byKey(
            const ValueKey<String>('recording-action-start_recording'),
          ),
        );
        expect(target.width, greaterThanOrEqualTo(48));
        expect(target.height, greaterThanOrEqualTo(48));
      } finally {
        semantics.dispose();
      }
      expect(
        find.descendant(
          of: controls,
          matching: find.textContaining('återspelning', findRichText: true),
        ),
        findsNothing,
      );
      expect(
        find.descendant(
          of: controls,
          matching: find.textContaining('publicerar', findRichText: true),
        ),
        findsNothing,
      );
      expect(find.textContaining('provider', findRichText: true), findsNothing);
      expect(find.textContaining('session', findRichText: true), findsNothing);
      expect(find.textContaining('LiveKit'), findsNothing);
    },
  );

  testWidgets(
    'every backend-permitted known action remains reachable',
    (tester) async {
      final repo = _FakeStudioRepository(
        recordingResult: _recordingResult(
          status: 'starting',
          allowedActions: const ['retry_recording', 'withdraw_recording'],
        ),
      );
      await _pumpTeacherClassroom(
        tester,
        repository: repo,
        joinLive: false,
        payload: _entryView(
          liveState: const ClassroomLiveState(
            state: 'live',
            gatheringId: 'gathering-1',
            allowedActions: ['end_live'],
          ),
        ),
      );
      await tester.pump(const Duration(milliseconds: 10));

      final controls = find.byKey(const ValueKey<String>('recording-controls'));
      final semantics = tester.ensureSemantics();
      try {
        for (final action in const {
          'retry_recording': 'Försök starta igen',
          'withdraw_recording': 'Dra tillbaka starten',
        }.entries) {
          final semanticAction = find.descendant(
            of: controls,
            matching: find.bySemanticsLabel(action.value),
          );
          expect(semanticAction, findsOneWidget, reason: action.key);
          expect(
            tester
                .getSemantics(semanticAction)
                .getSemanticsData()
                .hasAction(SemanticsAction.tap),
            isTrue,
            reason: action.key,
          );
          final target = tester.getSize(
            find.byKey(ValueKey<String>('recording-action-${action.key}')),
          );
          expect(target.width, greaterThanOrEqualTo(48), reason: action.key);
          expect(target.height, greaterThanOrEqualTo(48), reason: action.key);
        }
      } finally {
        semantics.dispose();
      }

      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pump();
      for (final action in const {
        'stop_recording': 'Stoppa inspelning',
        'start_recording': 'Starta inspelning',
      }.entries) {
        await _pumpTeacherClassroom(
          tester,
          repository: _FakeStudioRepository(
            recordingResult: _recordingResult(
              status: action.key == 'stop_recording'
                  ? 'recording'
                  : 'available',
              allowedActions: [action.key],
            ),
          ),
          joinLive: false,
          payload: _entryView(
            liveState: const ClassroomLiveState(
              state: 'live',
              gatheringId: 'gathering-1',
              allowedActions: ['end_live'],
            ),
          ),
        );
        await tester.pump(const Duration(milliseconds: 10));
        final handle = tester.ensureSemantics();
        try {
          final semanticAction = find.descendant(
            of: find.byKey(const ValueKey<String>('recording-controls')),
            matching: find.bySemanticsLabel(action.value),
          );
          expect(semanticAction, findsOneWidget, reason: action.key);
          expect(
            tester
                .getSemantics(semanticAction)
                .getSemanticsData()
                .hasAction(SemanticsAction.tap),
            isTrue,
            reason: action.key,
          );
        } finally {
          handle.dispose();
        }
        await tester.pumpWidget(const SizedBox.shrink());
        await tester.pump();
      }
    },
  );

  testWidgets('a busy recording action is single-flight', (
    tester,
  ) async {
    final pendingStart = Completer<StudioClassroomRecordingControlResult>();
    addTearDown(() {
      if (!pendingStart.isCompleted) {
        pendingStart.complete(
          _recordingResult(
            status: 'starting',
            allowedActions: const ['withdraw_recording'],
          ),
        );
      }
    });
    final repo = _FakeStudioRepository()
      ..startRecordingCompleter = pendingStart;
    await _pumpTeacherClassroom(
      tester,
      repository: repo,
      joinLive: false,
      payload: _entryView(
        liveState: const ClassroomLiveState(
          state: 'live',
          gatheringId: 'gathering-1',
          allowedActions: ['end_live'],
        ),
      ),
    );
    await tester.pump(const Duration(milliseconds: 10));

    final startAction = find.byKey(
      const ValueKey<String>('recording-action-start_recording'),
    );
    await tester.ensureVisible(startAction);
    await tester.tap(startAction);
    await tester.pump();

    expect(repo.startRecordingCalls, 1);
    expect(
      find.descendant(
        of: startAction,
        matching: find.byType(CircularProgressIndicator),
      ),
      findsOneWidget,
    );
    final semantics = tester.ensureSemantics();
    try {
      final busyStart = find.bySemanticsLabel('Starta inspelning');
      expect(busyStart, findsOneWidget);
      expect(
        tester
            .getSemantics(busyStart)
            .getSemanticsData()
            .hasAction(SemanticsAction.tap),
        isFalse,
      );
    } finally {
      semantics.dispose();
    }

    await tester.tap(startAction, warnIfMissed: false);
    await tester.pump();
    expect(repo.startRecordingCalls, 1);

    pendingStart.complete(
      _recordingResult(
        status: 'starting',
        allowedActions: const ['withdraw_recording'],
      ),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 1));
    expect(find.text('Inspelning startas'), findsOneWidget);
  });

  testWidgets('processing feedback remains visible', (
    tester,
  ) async {
    final repo = _FakeStudioRepository(
      recordingResult: _recordingResult(
        status: 'starting',
        allowedActions: const ['withdraw_recording'],
      ),
    );
    await _pumpTeacherClassroom(
      tester,
      repository: repo,
      payload: _entryView(
        nextGathering: const ClassroomNextGathering(
          state: 'scheduled',
          gatheringId: 'gathering-1',
          title: 'Kvällens samling',
          startsAt: '2026-07-02T17:00:00Z',
          endsAt: '2026-07-02T18:00:00Z',
        ),
        liveState: const ClassroomLiveState(
          state: 'live',
          gatheringId: 'gathering-1',
          allowedActions: ['end_live'],
        ),
      ),
    );

    await tester.pump();
    await tester.pump(const Duration(milliseconds: 1));

    final controls = find.byKey(const ValueKey<String>('recording-controls'));
    expect(controls, findsOneWidget);
    expect(
      find.descendant(
        of: controls,
        matching: find.text('Klassrummet startar inspelning'),
      ),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('recording-status-feedback')),
      findsOneWidget,
    );
  });

  testWidgets('support feedback remains immediately visible', (
    tester,
  ) async {
    final repo = _FakeStudioRepository(
      recordingResult: _recordingResult(
        gatheringId: 'gathering-2',
        status: 'support_required',
        allowedActions: const [],
      ),
    );
    await _pumpTeacherClassroom(
      tester,
      repository: repo,
      payload: _entryView(
        nextGathering: const ClassroomNextGathering(
          state: 'scheduled',
          gatheringId: 'gathering-2',
          title: 'Kvällens samling',
          startsAt: '2026-07-02T17:00:00Z',
          endsAt: '2026-07-02T18:00:00Z',
        ),
        liveState: const ClassroomLiveState(
          state: 'live',
          gatheringId: 'gathering-2',
          allowedActions: ['end_live'],
        ),
      ),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 1));

    expect(find.text('Inspelningen behöver kontrolleras'), findsOneWidget);
    expect(find.text('Åtgärd krävs'), findsOneWidget);
    expect(
      find.text(
        'Inspelningen kunde inte bekräftas. Försök igen eller be om hjälp.',
      ),
      findsOneWidget,
    );
  });

  testWidgets('compact actions wrap at narrow width', (
    tester,
  ) async {
    await _pumpTeacherClassroom(
      tester,
      size: const Size(320, 1200),
      joinLive: false,
      repository: _FakeStudioRepository(
        recordingResult: _recordingResult(
          status: 'starting',
          allowedActions: const ['retry_recording', 'withdraw_recording'],
        ),
      ),
      payload: _entryView(
        liveState: const ClassroomLiveState(
          state: 'live',
          gatheringId: 'gathering-1',
          allowedActions: ['end_live'],
        ),
      ),
    );
    await tester.pump(const Duration(milliseconds: 10));
    _drainNetworkImageExceptions(tester);

    final controls = find.byKey(const ValueKey<String>('recording-controls'));
    expect(controls, findsOneWidget);
    expect(find.text('Inspelning startas'), findsOneWidget);
    expect(find.text('Försök starta igen'), findsOneWidget);
    expect(find.text('Dra tillbaka starten'), findsOneWidget);
    final controlRect = tester.getRect(controls);
    expect(controlRect.width, lessThanOrEqualTo(320));
    for (final action in const ['retry_recording', 'withdraw_recording']) {
      final actionRect = tester.getRect(
        find.byKey(ValueKey<String>('recording-action-$action')),
      );
      expect(actionRect.left, greaterThanOrEqualTo(controlRect.left));
      expect(actionRect.right, lessThanOrEqualTo(controlRect.right));
    }
    expect(tester.takeException(), isNull);
  });

  testWidgets('every canonical status meaning remains visible', (
    tester,
  ) async {
    const states = <String, String>{
      'available': 'Inspelning kan startas',
      'starting': 'Inspelning startas',
      'recording': 'Inspelning pågår',
      'stopping': 'Inspelning stoppas',
      'finalizing': 'Inspelningen färdigställs',
      'completed': 'Inspelningen är klar',
      'failed': 'Inspelningen misslyckades',
      'cancelled': 'Inspelningen avbröts',
      'support_required': 'Inspelningen behöver kontrolleras',
    };

    for (final state in states.entries) {
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pump();
      await _pumpTeacherClassroom(
        tester,
        repository: _FakeStudioRepository(
          recordingResult: _recordingResult(
            status: state.key,
            allowedActions: state.key == 'recording'
                ? const ['stop_recording']
                : const [],
          ),
        ),
        payload: _entryView(
          liveState: const ClassroomLiveState(
            state: 'live',
            gatheringId: 'gathering-1',
            allowedActions: ['end_live'],
          ),
        ),
      );
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 1));

      final controls = find.byKey(const ValueKey<String>('recording-controls'));
      expect(
        find.descendant(of: controls, matching: find.text(state.value)),
        findsOneWidget,
        reason: state.key,
      );
      if (state.key == 'recording') {
        expect(find.text('Stoppa inspelning'), findsOneWidget);
      }
      if (const {'failed', 'support_required'}.contains(state.key)) {
        expect(
          find.descendant(of: controls, matching: find.text('Åtgärd krävs')),
          findsOneWidget,
          reason: state.key,
        );
      }
      if (const {'completed', 'failed', 'cancelled'}.contains(state.key)) {
        for (final action in const [
          'start_recording',
          'stop_recording',
          'retry_recording',
          'withdraw_recording',
        ]) {
          expect(
            find.descendant(
              of: controls,
              matching: find.byKey(
                ValueKey<String>('recording-action-$action'),
              ),
            ),
            findsNothing,
            reason: '${state.key}: $action',
          );
        }
      }
      expect(
        find.descendant(
          of: controls,
          matching: find.textContaining('LiveKit', findRichText: true),
        ),
        findsNothing,
      );
      expect(
        find.descendant(
          of: controls,
          matching: find.textContaining('storage', findRichText: true),
        ),
        findsNothing,
      );
    }
  });

  testWidgets('retry and withdraw callbacks remain reachable', (
    tester,
  ) async {
    final retryRepository = _FakeStudioRepository(
      recordingResult: _recordingResult(
        status: 'starting',
        allowedActions: const ['retry_recording'],
      ),
    );
    await _pumpTeacherClassroom(
      tester,
      repository: retryRepository,
      payload: _entryView(
        liveState: const ClassroomLiveState(
          state: 'live',
          gatheringId: 'gathering-1',
          allowedActions: ['end_live'],
        ),
      ),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 1));
    await tester.ensureVisible(find.text('Försök starta igen'));
    await tester.tap(find.text('Försök starta igen'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));

    expect(retryRepository.retryRecordingCalls, 1);
    expect(retryRepository.lastRecordingReasonCode, 'teacher_recording_retry');
    expect(find.text('Inspelningen försöker starta igen.'), findsOneWidget);

    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pump();
    final withdrawRepository = _FakeStudioRepository(
      recordingResult: _recordingResult(
        status: 'starting',
        allowedActions: const ['withdraw_recording'],
      ),
    );
    await _pumpTeacherClassroom(
      tester,
      repository: withdrawRepository,
      payload: _entryView(
        liveState: const ClassroomLiveState(
          state: 'live',
          gatheringId: 'gathering-1',
          allowedActions: ['end_live'],
        ),
      ),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 1));
    await tester.ensureVisible(find.text('Dra tillbaka starten'));
    await tester.tap(find.text('Dra tillbaka starten'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));

    expect(withdrawRepository.withdrawRecordingCalls, 1);
    expect(
      withdrawRepository.lastRecordingReasonCode,
      'teacher_recording_withdraw',
    );
    expect(find.text('Inspelningen startar inte.'), findsOneWidget);
    expect(find.text('Inspelningen avbröts'), findsOneWidget);
  });

  testWidgets('start callback remains reachable', (tester) async {
    final repo = _FakeStudioRepository();
    await _pumpTeacherClassroom(
      tester,
      repository: repo,
      payload: _entryView(
        nextGathering: const ClassroomNextGathering(
          state: 'scheduled',
          gatheringId: 'gathering-1',
          title: 'Kvällens samling',
          startsAt: '2026-07-02T17:00:00Z',
          endsAt: '2026-07-02T18:00:00Z',
        ),
        liveState: const ClassroomLiveState(
          state: 'live',
          gatheringId: 'gathering-1',
          allowedActions: ['end_live'],
        ),
      ),
    );

    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text('Starta inspelning'));
    await tester.tap(find.text('Starta inspelning'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));

    expect(repo.fetchRecordingStatusCalls, 1);
    expect(repo.startRecordingCalls, 1);
    expect(repo.lastRecordingClassroomId, 'classroom-1');
    expect(repo.lastRecordingGatheringId, 'gathering-1');
    expect(repo.lastRecordingReasonCode, 'teacher_recording_start');
    expect(find.text('Inspelningen startar.'), findsOneWidget);
    expect(find.text('Dra tillbaka starten'), findsOneWidget);
  });

  testWidgets('recording status follows the backend after the first answer', (
    tester,
  ) async {
    final repo = _FakeStudioRepository();
    await _pumpTeacherClassroom(
      tester,
      repository: repo,
      payload: _entryView(
        nextGathering: const ClassroomNextGathering(
          state: 'scheduled',
          gatheringId: 'gathering-1',
          title: 'Kvällens samling',
          startsAt: '2026-07-02T17:00:00Z',
          endsAt: '2026-07-02T18:00:00Z',
        ),
        liveState: const ClassroomLiveState(
          state: 'live',
          gatheringId: 'gathering-1',
          allowedActions: ['end_live'],
        ),
      ),
    );

    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text('Starta inspelning'));
    await tester.tap(find.text('Starta inspelning'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));

    expect(find.text('Inspelning startas'), findsOneWidget);
    final afterStart = repo.fetchRecordingStatusCalls;

    repo.recordingResult = _recordingResult(
      status: 'recording',
      allowedActions: const ['stop_recording'],
    );
    await tester.pump(const Duration(seconds: 3));
    await tester.pump(const Duration(milliseconds: 50));

    expect(repo.fetchRecordingStatusCalls, greaterThan(afterStart));
    expect(find.text('Inspelning pågår'), findsOneWidget);
    expect(find.text('Stoppa inspelning'), findsOneWidget);

    repo.recordingResult = _recordingResult(
      status: 'completed',
      allowedActions: const [],
    );
    await tester.pump(const Duration(seconds: 3));
    await tester.pump(const Duration(milliseconds: 50));

    expect(find.text('Inspelningen är klar'), findsOneWidget);

    final afterCompleted = repo.fetchRecordingStatusCalls;
    await tester.pump(const Duration(seconds: 3));
    await tester.pump(const Duration(seconds: 3));
    await tester.pump(const Duration(milliseconds: 50));

    expect(repo.fetchRecordingStatusCalls, afterCompleted);
  });

  testWidgets('a resting recording panel is never polled', (tester) async {
    final repo = _FakeStudioRepository();
    await _pumpTeacherClassroom(
      tester,
      repository: repo,
      payload: _entryView(
        nextGathering: const ClassroomNextGathering(
          state: 'scheduled',
          gatheringId: 'gathering-1',
          title: 'Kvällens samling',
          startsAt: '2026-07-02T17:00:00Z',
          endsAt: '2026-07-02T18:00:00Z',
        ),
        liveState: const ClassroomLiveState(
          state: 'live',
          gatheringId: 'gathering-1',
          allowedActions: ['end_live'],
        ),
      ),
    );

    await tester.pumpAndSettle();
    final settled = repo.fetchRecordingStatusCalls;

    await tester.pump(const Duration(seconds: 3));
    await tester.pump(const Duration(seconds: 3));
    await tester.pump(const Duration(milliseconds: 50));

    expect(repo.fetchRecordingStatusCalls, settled);
  });

  testWidgets('a recording awaiting reconciliation is asked about again', (
    tester,
  ) async {
    final repo = _FakeStudioRepository(
      recordingResult: _recordingResult(
        status: 'support_required',
        allowedActions: const [],
      ),
    );
    await _pumpTeacherClassroom(
      tester,
      repository: repo,
      payload: _entryView(
        nextGathering: const ClassroomNextGathering(
          state: 'scheduled',
          gatheringId: 'gathering-1',
          title: 'Kvällens samling',
          startsAt: '2026-07-02T17:00:00Z',
          endsAt: '2026-07-02T18:00:00Z',
        ),
        liveState: const ClassroomLiveState(
          state: 'live',
          gatheringId: 'gathering-1',
          allowedActions: ['end_live'],
        ),
      ),
    );

    await tester.pumpAndSettle();
    expect(find.text('Inspelningen behöver kontrolleras'), findsOneWidget);
    final settled = repo.fetchRecordingStatusCalls;

    repo.recordingResult = _recordingResult(
      status: 'recording',
      allowedActions: const ['stop_recording'],
    );
    await tester.pump(const Duration(seconds: 3));
    await tester.pump(const Duration(milliseconds: 50));

    expect(repo.fetchRecordingStatusCalls, greaterThan(settled));
    expect(find.text('Inspelning pågår'), findsOneWidget);
    expect(find.text('Inspelningen behöver kontrolleras'), findsNothing);

    repo.recordingResult = _recordingResult(
      status: 'completed',
      allowedActions: const [],
    );
    await tester.pump(const Duration(seconds: 3));
    await tester.pump(const Duration(milliseconds: 50));

    expect(find.text('Inspelningen är klar'), findsOneWidget);
    final afterCompleted = repo.fetchRecordingStatusCalls;
    await tester.pump(const Duration(seconds: 3));
    await tester.pump(const Duration(seconds: 3));
    await tester.pump(const Duration(milliseconds: 50));

    expect(repo.fetchRecordingStatusCalls, afterCompleted);
  });

  testWidgets('renders Course Material controls without storage terms', (
    tester,
  ) async {
    await _pumpTeacherClassroom(tester);
    await tester.pumpAndSettle();

    expect(
      find.byKey(const ValueKey<String>('course-material-controls')),
      findsOneWidget,
    );
    expect(find.text('Kursmaterial'), findsOneWidget);
    expect(find.text('Current handout'), findsOneWidget);
    expect(find.text('Välj material'), findsOneWidget);
    expect(find.textContaining('storage', findRichText: true), findsNothing);
    expect(find.textContaining('provider', findRichText: true), findsNothing);
    expect(
      find.textContaining('media_asset', findRichText: true),
      findsNothing,
    );
  });

  testWidgets('updates Course Material metadata through repository intent', (
    tester,
  ) async {
    final repo = _FakeStudioRepository();
    await _pumpTeacherClassroom(tester, repository: repo);
    await tester.pumpAndSettle();

    await tester.ensureVisible(find.text('Redigera'));
    await tester.tap(find.text('Redigera'));
    await tester.pump();
    await tester.enterText(
      find.byKey(const ValueKey<String>('course-material-title-field')),
      'Updated handout',
    );
    await tester.ensureVisible(find.text('Spara'));
    await tester.tap(find.text('Spara'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 250));

    expect(repo.updateCourseMaterialCalls, 1);
    expect(repo.lastCourseMaterialClassroomId, 'classroom-1');
    expect(repo.lastCourseMaterialId, 'material-1');
    expect(repo.lastCourseMaterialTitle, 'Updated handout');
  });

  testWidgets('hides and archives Course Material through repository intent', (
    tester,
  ) async {
    final repo = _FakeStudioRepository();
    await _pumpTeacherClassroom(tester, repository: repo);
    await tester.pumpAndSettle();
    final courseMaterialSection = find.byKey(
      const ValueKey<String>('course-material-controls'),
    );

    await tester.ensureVisible(
      find.descendant(of: courseMaterialSection, matching: find.text('Dölj')),
    );
    await tester.tap(
      find.descendant(of: courseMaterialSection, matching: find.text('Dölj')),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 250));
    expect(repo.hideCourseMaterialCalls, 1);
    expect(repo.lastCourseMaterialId, 'material-1');

    await tester.ensureVisible(
      find.descendant(
        of: courseMaterialSection,
        matching: find.text('Arkivera'),
      ),
    );
    await tester.tap(
      find.descendant(
        of: courseMaterialSection,
        matching: find.text('Arkivera'),
      ),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 250));
    expect(repo.archiveCourseMaterialCalls, 1);
    expect(repo.lastCourseMaterialId, 'material-1');
  });

  testWidgets('renders Replay publication controls without storage leakage', (
    tester,
  ) async {
    await _pumpTeacherClassroom(tester);
    await tester.pumpAndSettle();

    expect(
      find.byKey(const ValueKey<String>('replay-publication-controls')),
      findsOneWidget,
    );
    expect(find.text('Återblickar'), findsOneWidget);
    expect(find.text('Practice gathering'), findsOneWidget);
    expect(find.text('Redo att publiceras'), findsOneWidget);
    expect(find.textContaining('storage', findRichText: true), findsNothing);
    expect(find.textContaining('provider', findRichText: true), findsNothing);
    expect(
      find.textContaining('recording_artifact', findRichText: true),
      findsNothing,
    );
    expect(find.textContaining('replay-1', findRichText: true), findsNothing);
  });

  testWidgets('publishes Replay through repository intent', (tester) async {
    final repo = _FakeStudioRepository();
    await _pumpTeacherClassroom(tester, repository: repo);
    await tester.pumpAndSettle();
    final replaySection = find.byKey(
      const ValueKey<String>('replay-publication-controls'),
    );

    await tester.ensureVisible(find.text('Older gathering'));
    await tester.tap(
      find
          .descendant(of: replaySection, matching: find.text('Publicera'))
          .first,
    );
    await tester.pumpAndSettle();
    final confirmPublish = find
        .descendant(of: replaySection, matching: find.text('Publicera'))
        .last;
    await tester.ensureVisible(confirmPublish);
    await tester.pumpAndSettle();
    await tester.tap(confirmPublish);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 250));

    expect(repo.publishReplayCalls, 1);
    expect(repo.lastReplayClassroomId, 'classroom-1');
    expect(repo.lastReplayId, 'replay-1');
  });

  testWidgets(
    'a refused publish draws the fresh read, not the kept projection',
    (tester) async {
      final repo = _FakeStudioRepository();
      await _pumpTeacherClassroom(tester, repository: repo);
      await tester.pumpAndSettle();
      final replaySection = find.byKey(
        const ValueKey<String>('replay-publication-controls'),
      );

      await tester.ensureVisible(find.text('Older gathering'));
      await tester.tap(
        find.descendant(of: replaySection, matching: find.text('Ta bort')).last,
      );
      await tester.pumpAndSettle();
      await tester.tap(
        find.descendant(
          of: find.byType(AlertDialog),
          matching: find.widgetWithText(TextButton, 'Ta bort'),
        ),
      );
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 250));
      expect(repo.removeReplayCalls, 1);

      repo.publishReplayError = StateError('publish refused');
      repo.teacherReplayPublication = const StudioReplayTeacherProjection(
        state: 'pending',
        reasonCode: 'classroom.replay.pending',
        items: [
          StudioReplayTeacherItem(
            replayId: 'replay-1',
            recordingArtifactId: 'artifact-2',
            title: 'Efter omläsningen',
            description: null,
            displayOrder: 2,
            publicationStatus: 'hidden',
            mediaType: 'audio',
            publishedAt: '2026-07-02T11:00:00Z',
            canPublish: true,
            canRemove: true,
            awaitingTeacherPublish: true,
          ),
        ],
      );

      await tester.tap(
        find
            .descendant(of: replaySection, matching: find.text('Publicera'))
            .first,
      );
      await tester.pumpAndSettle();
      final confirmPublish = find
          .descendant(of: replaySection, matching: find.text('Publicera'))
          .last;
      await tester.ensureVisible(confirmPublish);
      await tester.pumpAndSettle();
      await tester.tap(confirmPublish);
      await tester.pumpAndSettle();

      expect(repo.publishReplayCalls, 1);
      expect(find.text('Efter omläsningen'), findsOneWidget);
      expect(find.text('Older gathering'), findsOneWidget);
    },
  );

  testWidgets('the empty replay list names the recording, promises nothing', (
    tester,
  ) async {
    await _pumpTeacherClassroom(
      tester,
      repository: _FakeStudioRepository(
        teacherReplayPublication: const StudioReplayTeacherProjection(
          state: 'hidden',
          reasonCode: 'classroom.replay.hidden',
          items: [],
        ),
      ),
    );
    await tester.pumpAndSettle();

    expect(
      find.text(
        'Här visas de repriser eleverna ser. En inspelning publiceras '
        'av sig själv när den är klar – just nu finns ingen.',
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(
        of: find.byKey(const ValueKey<String>('replay-publication-controls')),
        matching: find.textContaining('kommer'),
      ),
      findsNothing,
    );
  });

  testWidgets('a failed re-read after a refusal does not empty the list', (
    tester,
  ) async {
    final repo = _FakeStudioRepository();
    await _pumpTeacherClassroom(tester, repository: repo);
    await tester.pumpAndSettle();
    final replaySection = find.byKey(
      const ValueKey<String>('replay-publication-controls'),
    );

    await tester.ensureVisible(find.text('Older gathering'));
    await tester.tap(
      find.descendant(of: replaySection, matching: find.text('Ta bort')).last,
    );
    await tester.pumpAndSettle();
    await tester.tap(
      find.descendant(
        of: find.byType(AlertDialog),
        matching: find.widgetWithText(TextButton, 'Ta bort'),
      ),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 250));
    expect(repo.removeReplayCalls, 1);

    repo.publishReplayError = StateError('publish refused');
    repo.fetchTeacherReplaysError = StateError('list read failed');

    await tester.tap(
      find
          .descendant(of: replaySection, matching: find.text('Publicera'))
          .first,
    );
    await tester.pumpAndSettle();
    final confirmPublish = find
        .descendant(of: replaySection, matching: find.text('Publicera'))
        .last;
    await tester.ensureVisible(confirmPublish);
    await tester.pumpAndSettle();
    await tester.tap(confirmPublish);
    await tester.pumpAndSettle();

    expect(find.text('Older gathering'), findsNWidgets(2));
    expect(
      find.textContaining('just nu väntar ingen på publicering'),
      findsNothing,
    );
  });

  testWidgets(
    'publish is offered only for items carrying a replay id and can_publish',
    (tester) async {
      final repo = _FakeStudioRepository();
      await _pumpTeacherClassroom(tester, repository: repo);
      await tester.pumpAndSettle();
      final replaySection = find.byKey(
        const ValueKey<String>('replay-publication-controls'),
      );

      await tester.ensureVisible(find.text('Practice gathering'));
      final publishButtons = find.descendant(
        of: replaySection,
        matching: find.widgetWithText(TextButton, 'Publicera'),
      );
      expect(publishButtons, findsOneWidget);
      expect(
        tester.widget<TextButton>(publishButtons.first).onPressed,
        isNotNull,
      );

      expect(
        find.descendant(
          of: replaySection,
          matching: find.widgetWithText(TextButton, 'Ta bort'),
        ),
        findsNWidgets(2),
      );
    },
  );

  testWidgets('removes Replay through repository intent', (
    tester,
  ) async {
    final repo = _FakeStudioRepository(
      teacherReplayPublication: const StudioReplayTeacherProjection(
        state: 'published',
        reasonCode: 'classroom.replay.published',
        items: [
          StudioReplayTeacherItem(
            replayId: 'replay-1',
            recordingArtifactId: 'artifact-1',
            title: 'Published gathering',
            description: 'Return here after the live moment.',
            displayOrder: 1,
            publicationStatus: 'published',
            mediaType: 'video',
            publishedAt: '2026-07-02T11:00:00Z',
            canPublish: false,
            canRemove: true,
            awaitingTeacherPublish: false,
          ),
        ],
      ),
    );
    await _pumpTeacherClassroom(tester, repository: repo);
    await tester.pumpAndSettle();
    final replaySection = find.byKey(
      const ValueKey<String>('replay-publication-controls'),
    );

    expect(
      find.descendant(of: replaySection, matching: find.text('Dölj')),
      findsNothing,
    );
    expect(
      find.descendant(of: replaySection, matching: find.text('Arkivera')),
      findsNothing,
    );

    await tester.ensureVisible(
      find.descendant(of: replaySection, matching: find.text('Ta bort')).last,
    );
    await tester.tap(
      find.descendant(of: replaySection, matching: find.text('Ta bort')).last,
    );
    await tester.pumpAndSettle();

    expect(find.text('Ta bort reprisen för alla elever?'), findsOneWidget);
    expect(
      find.descendant(
        of: find.byType(AlertDialog),
        matching: find.text('Avbryt'),
      ),
      findsOneWidget,
    );
    await tester.tap(
      find.descendant(
        of: find.byType(AlertDialog),
        matching: find.widgetWithText(TextButton, 'Ta bort'),
      ),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 250));
    expect(repo.removeReplayCalls, 1);
    expect(repo.lastReplayId, 'replay-1');
  });

  testWidgets('cancelling the confirmation removes nothing', (
    tester,
  ) async {
    final repo = _FakeStudioRepository();
    await _pumpTeacherClassroom(tester, repository: repo);
    await tester.pumpAndSettle();
    final replaySection = find.byKey(
      const ValueKey<String>('replay-publication-controls'),
    );

    await tester.ensureVisible(
      find.descendant(of: replaySection, matching: find.text('Ta bort')).last,
    );
    await tester.tap(
      find.descendant(of: replaySection, matching: find.text('Ta bort')).last,
    );
    await tester.pumpAndSettle();

    expect(find.text('Ta bort reprisen för alla elever?'), findsOneWidget);
    await tester.tap(
      find.descendant(
        of: find.byType(AlertDialog),
        matching: find.widgetWithText(TextButton, 'Avbryt'),
      ),
    );
    await tester.pumpAndSettle();

    expect(repo.removeReplayCalls, 0);
    expect(find.text('Ta bort reprisen för alla elever?'), findsNothing);
  });

  testWidgets('renders teacher Conversation controls without health leakage', (
    tester,
  ) async {
    await _pumpTeacherClassroom(tester);
    await tester.pumpAndSettle();

    expect(
      find.byKey(const ValueKey<String>('teacher-conversation-controls')),
      findsOneWidget,
    );
    expect(find.text('Samtal'), findsOneWidget);
    expect(find.text('Fäst just nu'), findsOneWidget);
    expect(find.text('Pinned reflection'), findsWidgets);
    expect(find.text('A calm learner question.'), findsOneWidget);
    expect(find.text('Dela med samtalet'), findsOneWidget);
    expect(find.textContaining('Conversation Health'), findsNothing);
    expect(find.textContaining('moderation', findRichText: true), findsNothing);
    expect(find.textContaining('provider', findRichText: true), findsNothing);
    expect(find.textContaining('message-1', findRichText: true), findsNothing);
  });

  testWidgets('posts teacher Conversation intent through repository', (
    tester,
  ) async {
    final repo = _FakeStudioRepository();
    await _pumpTeacherClassroom(tester, repository: repo);
    await tester.pumpAndSettle();

    await tester.ensureVisible(
      find.byKey(const ValueKey<String>('teacher-conversation-composer-field')),
    );
    await tester.enterText(
      find.byKey(const ValueKey<String>('teacher-conversation-composer-field')),
      'A teacher reflection.',
    );
    await tester.ensureVisible(find.text('Dela reflektion'));
    await tester.tap(find.text('Dela reflektion'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 250));

    expect(repo.postTeacherConversationCalls, 1);
    expect(repo.lastTeacherConversationClassroomId, 'classroom-1');
    expect(repo.lastTeacherConversationMessageBody, 'A teacher reflection.');
    expect(find.text('Reflektionen delades.'), findsOneWidget);
  });

  testWidgets('pins and unpins through teacher Conversation authority', (
    tester,
  ) async {
    final repo = _FakeStudioRepository();
    await _pumpTeacherClassroom(tester, repository: repo);
    await tester.pumpAndSettle();
    final conversationSection = find.byKey(
      const ValueKey<String>('teacher-conversation-controls'),
    );

    await tester.ensureVisible(
      find
          .descendant(
            of: conversationSection,
            matching: find.widgetWithText(TextButton, 'Fäst'),
          )
          .first,
    );
    await tester.tap(
      find
          .descendant(
            of: conversationSection,
            matching: find.widgetWithText(TextButton, 'Fäst'),
          )
          .first,
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 250));

    expect(repo.pinTeacherConversationCalls, 1);
    expect(repo.lastTeacherConversationMessageId, 'message-1');
    expect(find.text('Reflektionen fästes.'), findsOneWidget);

    await tester.ensureVisible(
      find
          .descendant(
            of: conversationSection,
            matching: find.widgetWithText(TextButton, 'Ta bort fästning'),
          )
          .first,
    );
    await tester.tap(
      find
          .descendant(
            of: conversationSection,
            matching: find.widgetWithText(TextButton, 'Ta bort fästning'),
          )
          .first,
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 250));

    expect(repo.unpinTeacherConversationCalls, 1);
    expect(repo.lastTeacherConversationMessageId, 'message-1');
    expect(find.text('Fästningen togs bort.'), findsOneWidget);
  });

  testWidgets(
    'renders backend-resolved author identity on the Conversation timeline',
    (tester) async {
      final repo = _FakeStudioRepository(
        teacherConversation: _teacherConversationProjection(
          messages: const [
            ClassroomConversationMessage(
              messageId: 'message-1',
              threadId: 'thread-1',
              messageSequence: 1,
              authorSubjectId: 'learner-1',
              authorState: 'active',
              lifecycleStatus: 'accepted',
              visibility: 'visible',
              messageBody: 'A calm learner question.',
              pinned: false,
              createdAt: '2026-07-02T10:00:00Z',
              updatedAt: '2026-07-02T10:00:00Z',
              authorDisplayName: 'Eleven Rut',
              authorAvatarUrl: 'https://media.aveli.test/profile/rut.jpg',
            ),
          ],
          pinnedMessages: const [],
        ),
      );
      await _pumpTeacherClassroom(tester, repository: repo);
      await tester.pumpAndSettle();

      final conversationSection = find.byKey(
        const ValueKey<String>('teacher-conversation-controls'),
      );
      await tester.ensureVisible(conversationSection);
      await tester.pumpAndSettle();

      expect(
        find.descendant(
          of: conversationSection,
          matching: find.text('Eleven Rut'),
        ),
        findsOneWidget,
      );
      final avatar = tester.widget<AppAvatar>(
        find.byKey(
          const ValueKey<String>('teacher-conversation-avatar-message-1'),
        ),
      );
      expect(avatar.url, 'https://media.aveli.test/profile/rut.jpg');
      expect(
        find.descendant(
          of: conversationSection,
          matching: find.text('Deltagare'),
        ),
        findsNothing,
      );
      expect(
        find.descendant(
          of: conversationSection,
          matching: find.textContaining('kl.'),
        ),
        findsWidgets,
      );
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'a Conversation without author display renders exactly today\'s badges',
    (tester) async {
      final repo = _FakeStudioRepository();
      await _pumpTeacherClassroom(tester, repository: repo);
      await tester.pumpAndSettle();

      final conversationSection = find.byKey(
        const ValueKey<String>('teacher-conversation-controls'),
      );
      await tester.ensureVisible(conversationSection);
      await tester.pumpAndSettle();

      expect(
        find.descendant(
          of: conversationSection,
          matching: find.text('Deltagare'),
        ),
        findsWidgets,
      );
      expect(
        find.byKey(
          const ValueKey<String>('teacher-conversation-avatar-message-1'),
        ),
        findsNothing,
      );
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('the shared-live Conversation rows carry the time badge', (
    tester,
  ) async {
    AveliObservability.resetForTesting();
    final repository = _FakeStudioRepository();
    await _pumpTeacherClassroom(
      tester,
      repository: repository,
      payload: _entryView(
        nextGathering: const ClassroomNextGathering(
          state: 'scheduled',
          gatheringId: 'gathering-1',
          title: 'Kvällens samling',
          startsAt: '2026-07-02T17:00:00Z',
          endsAt: '2026-07-02T18:00:00Z',
        ),
        liveState: const ClassroomLiveState(
          state: 'live',
          gatheringId: 'gathering-1',
          allowedActions: ['end_live'],
        ),
      ),
    );
    await tester.pumpAndSettle();

    final workspace = find.byKey(
      const ValueKey<String>('teacher-shared-live-workspace'),
    );
    await tester.ensureVisible(workspace);
    await tester.pumpAndSettle();

    final conversationDisclosure = find.byKey(
      const ValueKey<String>('teacher-shared-live-conversation-disclosure'),
    );
    final disclosureAction = find
        .descendant(
          of: conversationDisclosure,
          matching: find.text('Samtal i rummet'),
        )
        .first;
    await tester.ensureVisible(disclosureAction);
    await tester.tap(disclosureAction);
    await tester.pumpAndSettle();

    expect(repository.fetchTeacherConversationCalls, greaterThanOrEqualTo(1));
    expect(
      find.descendant(
        of: conversationDisclosure,
        matching: find.text('Deltagare'),
      ),
      findsWidgets,
    );
    expect(
      find.descendant(
        of: conversationDisclosure,
        matching: find.textContaining('kl.'),
      ),
      findsWidgets,
    );
    expect(tester.takeException(), isNull);
  });

  testWidgets('publishes teacher intent through the studio repository', (
    tester,
  ) async {
    final repo = _FakeStudioRepository(
      publishedBoard: const ClassroomTeacherBoard(
        state: 'published',
        visibility: 'visible',
        reasonCode: 'teacher_board_published',
        message: 'New guidance for the room',
        effectiveVersion: 3,
        publishedAt: '2026-07-02T11:00:00Z',
      ),
    );
    await _pumpTeacherClassroom(tester, repository: repo);

    await tester.ensureVisible(
      find.byKey(const ValueKey<String>('teacher-board-draft-field')),
    );
    await tester.enterText(
      find.byKey(const ValueKey<String>('teacher-board-draft-field')),
      'New guidance for the room',
    );
    await tester.pump();
    final boardSection = find.byKey(
      const ValueKey<String>('teacher-board-controls'),
    );
    await tester.ensureVisible(
      find.descendant(of: boardSection, matching: find.text('Publicera')).last,
    );
    await tester.tap(
      find.descendant(of: boardSection, matching: find.text('Publicera')).last,
    );
    await tester.pumpAndSettle();

    expect(repo.publishTeacherBoardCalls, 1);
    expect(repo.lastClassroomId, 'classroom-1');
    expect(repo.lastMessage, 'New guidance for the room');
    expect(repo.lastVisibility, 'visible');
    expect(find.text('Lärartavlan publicerades.'), findsOneWidget);
  });

  testWidgets('cancel restores the current published board', (tester) async {
    final repo = _FakeStudioRepository();
    await _pumpTeacherClassroom(tester, repository: repo);

    final field = find.byKey(
      const ValueKey<String>('teacher-board-draft-field'),
    );
    await tester.ensureVisible(field);
    await tester.enterText(field, 'Temporary draft');
    await tester.pump();
    await tester.ensureVisible(find.text('Avbryt'));
    await tester.tap(find.text('Avbryt'));
    await tester.pump();

    final textField = tester.widget<TextField>(field);
    expect(textField.controller?.text, 'Current guidance');
    expect(repo.publishTeacherBoardCalls, 0);
  });

  testWidgets('renders a calm empty state before first publication', (
    tester,
  ) async {
    await _pumpTeacherClassroom(
      tester,
      payload: _entryView(
        teacherBoard: const ClassroomTeacherBoard(
          state: 'empty',
          visibility: 'visible',
          reasonCode: 'teacher_board_empty',
          message: null,
          effectiveVersion: null,
          publishedAt: null,
        ),
      ),
    );

    final currentBoard = find.byKey(
      const ValueKey<String>('teacher-board-current-publication'),
    );
    expect(
      find.descendant(
        of: currentBoard,
        matching: find.text('Ingen vägledning är publicerad ännu.'),
      ),
      findsOneWidget,
    );
    expect(
      find.text('När du publicerar ser eleverna texten på lärartavlan.'),
      findsNothing,
    );
    expect(find.text('Utkast'), findsOneWidget);
    expect(find.textContaining('teacher_board_empty'), findsNothing);
  });

  testWidgets('publish errors remain local and do not recreate authority', (
    tester,
  ) async {
    final repo = _FakeStudioRepository(
      publishError: StateError('backend down'),
    );
    await _pumpTeacherClassroom(tester, repository: repo);

    await tester.ensureVisible(
      find.byKey(const ValueKey<String>('teacher-board-draft-field')),
    );
    await tester.enterText(
      find.byKey(const ValueKey<String>('teacher-board-draft-field')),
      'New guidance after error',
    );
    await tester.pump();
    final boardSection = find.byKey(
      const ValueKey<String>('teacher-board-controls'),
    );
    await tester.ensureVisible(
      find.descendant(of: boardSection, matching: find.text('Publicera')).last,
    );
    await tester.tap(
      find.descendant(of: boardSection, matching: find.text('Publicera')).last,
    );
    await tester.pumpAndSettle();

    expect(repo.publishTeacherBoardCalls, 1);
    expect(find.text('Lärartavlan kunde inte publiceras.'), findsOneWidget);
    expect(find.textContaining('Version'), findsNothing);
    expect(find.textContaining('provider'), findsNothing);
  });

  testWidgets(
    'removes current board through confirmation and refreshes entry view',
    (tester) async {
      final removeCompleter = Completer<ClassroomTeacherBoard>();
      final repo = _FakeStudioRepository(removeCompleter: removeCompleter);
      await _pumpTeacherClassroom(tester, repository: repo);

      await tester.ensureVisible(
        find.byKey(
          const ValueKey<String>('teacher-board-remove-current-action'),
        ),
      );
      await tester.tap(
        find.byKey(
          const ValueKey<String>('teacher-board-remove-current-action'),
        ),
      );
      await tester.pumpAndSettle();

      expect(find.text('Ta bort aktuell vägledning?'), findsOneWidget);
      await tester.tap(find.text('Behåll'));
      await tester.pumpAndSettle();
      expect(repo.removeTeacherBoardCalls, 0);

      await tester.ensureVisible(
        find.byKey(
          const ValueKey<String>('teacher-board-remove-current-action'),
        ),
      );
      await tester.tap(
        find.byKey(
          const ValueKey<String>('teacher-board-remove-current-action'),
        ),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.widgetWithText(FilledButton, 'Ta bort'));
      await tester.pump();

      expect(repo.removeTeacherBoardCalls, 1);
      expect(repo.lastRemoveClassroomId, 'classroom-1');
      expect(
        find.descendant(
          of: find.byKey(
            const ValueKey<String>('teacher-board-current-publication'),
          ),
          matching: find.byType(CircularProgressIndicator),
        ),
        findsOneWidget,
      );

      removeCompleter.complete(repo.removedBoard);
      await tester.pumpAndSettle();

      expect(find.text('Lärartavlan togs bort.'), findsOneWidget);
      expect(
        find.descendant(
          of: find.byKey(
            const ValueKey<String>('teacher-board-current-publication'),
          ),
          matching: find.text('Ingen vägledning är publicerad ännu.'),
        ),
        findsOneWidget,
      );
      expect(find.text('Current guidance'), findsNothing);
      expect(find.textContaining('teacher_board'), findsNothing);
    },
  );

  testWidgets(
    'remove errors remain local and keep backend projection visible',
    (tester) async {
      final repo = _FakeStudioRepository(
        removeError: StateError('backend down'),
      );
      await _pumpTeacherClassroom(tester, repository: repo);

      await tester.ensureVisible(
        find.byKey(
          const ValueKey<String>('teacher-board-remove-current-action'),
        ),
      );
      await tester.tap(
        find.byKey(
          const ValueKey<String>('teacher-board-remove-current-action'),
        ),
      );
      await tester.pumpAndSettle();
      await tester.tap(find.widgetWithText(FilledButton, 'Ta bort'));
      await tester.pumpAndSettle();

      expect(repo.removeTeacherBoardCalls, 1);
      expect(find.text('Lärartavlan kunde inte tas bort.'), findsOneWidget);
      expect(
        find.descendant(
          of: find.byKey(
            const ValueKey<String>('teacher-board-current-publication'),
          ),
          matching: find.text('Current guidance'),
        ),
        findsOneWidget,
      );
      expect(find.textContaining('Version'), findsNothing);
      expect(find.textContaining('provider'), findsNothing);
    },
  );

  testWidgets(
    'an overrun lesson inside the grace bound still takes the teacher in',
    (tester) async {
      AveliObservability.resetForTesting();
      await _pumpTeacherClassroom(
        tester,
        payload: _entryView(
          joinGatheringId: 'gathering-1',
          liveState: const ClassroomLiveState(
            state: 'ending',
            reasonCode: 'live_ending',
            gatheringId: 'gathering-1',
            allowedActions: ['end_live'],
          ),
        ),
      );
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 250));

      expect(find.text('Du är i klassrummet'), findsWidgets);
      expect(find.text('Gå in i klassrummet'), findsNothing);
      expect(find.text('Lektionen håller på att stängas'), findsNothing);
      final eventNames = AveliObservability.eventsSnapshot()
          .map((event) => event['event_name'])
          .toList();
      expect(eventNames, contains('teacher_live_transport_connected'));
    },
  );

  testWidgets('past the grace bound the teacher is told it is being closed', (
    tester,
  ) async {
    await _pumpTeacherClassroom(
      tester,
      payload: _entryView(
        joinGatheringId: 'gathering-1',
        liveState: const ClassroomLiveState(
          state: 'ending',
          reasonCode: 'live_overtime_closure_pending',
          gatheringId: 'gathering-1',
          allowedActions: ['end_live'],
        ),
      ),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 1));

    expect(find.text('Lektionen håller på att stängas'), findsOneWidget);
    expect(find.text('Klassrummet är inte redo än'), findsNothing);
  });


  group('the teacher is not deaf in their own lesson', () {
    testWidgets('the register stands open on the teaching surface', (
      tester,
    ) async {
      final harness = _TeacherRegisterSocketHarness();
      addTearDown(harness.dispose);
      final repository = _FakeStudioRepository();

      await _pumpTeacherClassroom(
        tester,
        repository: repository,
        payload: _liveTeachingEntryView(),
        extraOverrides: harness.overrides(enabled: true),
      );

      final workspace = find.byKey(
        const ValueKey<String>('teacher-shared-live-workspace'),
      );
      expect(workspace, findsOneWidget);

      expect(
        find.byKey(
          const ValueKey<String>('teacher-shared-live-conversation-register'),
        ),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey<String>('live-conversation-register')),
        findsOneWidget,
      );
      expect(
        find.byKey(
          const ValueKey<String>('teacher-shared-live-conversation-disclosure'),
        ),
        findsNothing,
      );
      expect(
        find.descendant(of: workspace, matching: find.text('Samtal i rummet')),
        findsOneWidget,
      );
      expect(
        repository.fetchTeacherConversationCalls,
        _restingConversationRead,
      );
      expect(harness.connectCalls, 1);
    });

    testWidgets('the conversation arrives without the teacher acting', (
      tester,
    ) async {
      final harness = _TeacherRegisterSocketHarness();
      addTearDown(harness.dispose);

      await _pumpTeacherClassroom(
        tester,
        payload: _liveTeachingEntryView(),
        extraOverrides: harness.overrides(enabled: true),
      );

      await harness.deliver(tester, sequence: 1, body: 'Hörs jag?');
      await harness.deliver(tester, sequence: 2, body: 'Och jag?');

      expect(find.text('Hörs jag?'), findsOneWidget);
      expect(find.text('Och jag?'), findsOneWidget);
      expect(find.text('Rut Elev'), findsNWidgets(2));
      expect(find.text('Försök igen'), findsNothing);
      expect(find.text('Samtalet hämtas.'), findsNothing);
    });

    testWidgets('nothing is truncated to a sample of four', (tester) async {
      final harness = _TeacherRegisterSocketHarness();
      addTearDown(harness.dispose);

      await _pumpTeacherClassroom(
        tester,
        payload: _liveTeachingEntryView(),
        size: const Size(900, 1600),
        extraOverrides: harness.overrides(enabled: true),
      );

      for (var sequence = 1; sequence <= 7; sequence += 1) {
        await harness.deliver(
          tester,
          sequence: sequence,
          body: 'Rad $sequence.',
        );
      }

      final register = find.byType(LiveConversationRegister);
      expect(register, findsOneWidget);
      expect(
        find.descendant(
          of: find.byKey(
            const ValueKey<String>('teacher-shared-live-conversation-register'),
          ),
          matching: register,
        ),
        findsOneWidget,
      );

      final listFinder = find.byKey(
        const ValueKey<String>('live-conversation-register-list'),
      );
      expect(listFinder, findsOneWidget);
      final list = tester.widget<ListView>(listFinder);
      expect(list.childrenDelegate.estimatedChildCount, 7);

      final scrollable = find.descendant(
        of: listFinder,
        matching: find.byType(Scrollable),
      );
      final position = tester.state<ScrollableState>(scrollable).position;
      expect(position.maxScrollExtent, greaterThan(0));
      expect(position.pixels, closeTo(position.maxScrollExtent, 0.01));
      expect(find.text('Rad 7.'), findsOneWidget);

      final observedMessages = <String>{};
      void recordOnstageMessages() {
        for (final text in tester.widgetList<Text>(
          find.descendant(of: listFinder, matching: find.byType(Text)),
        )) {
          final data = text.data;
          if (data != null && data.startsWith('Rad ')) {
            observedMessages.add(data);
          }
        }
      }

      recordOnstageMessages();
      position.jumpTo(0);
      await tester.pump();
      expect(find.text('Rad 1.'), findsOneWidget);
      recordOnstageMessages();

      for (var sequence = 1; sequence <= 7; sequence += 1) {
        expect(
          observedMessages,
          contains('Rad $sequence.'),
          reason: 'message $sequence must remain reachable through scrolling',
        );
      }

      position.jumpTo(position.maxScrollExtent);
      await tester.pump();
      expect(position.pixels, closeTo(position.maxScrollExtent, 0.01));
      expect(find.text('Rad 7.'), findsOneWidget);
    });

    testWidgets('the teacher can answer, and it goes over the socket', (
      tester,
    ) async {
      final harness = _TeacherRegisterSocketHarness();
      addTearDown(harness.dispose);

      await _pumpTeacherClassroom(
        tester,
        payload: _liveTeachingEntryView(),
        size: const Size(900, 1600),
        extraOverrides: harness.overrides(enabled: true),
      );

      await harness.deliver(tester, sequence: 1, body: 'En fråga.');

      final input = find.byKey(
        const ValueKey<String>('live-conversation-composer-input'),
      );
      expect(input, findsOneWidget);
      await tester.enterText(input, 'Bra fråga — så här tänker jag.');
      final send = find.byKey(
        const ValueKey<String>('live-conversation-composer-send'),
      );
      await tester.ensureVisible(send);
      await tester.tap(send);
      await tester.pump();
      await tester.pump(Duration.zero);

      expect(harness.sentIntents, hasLength(1));
      final frame =
          jsonDecode(harness.sentIntents.single) as Map<String, dynamic>;
      expect(frame['type'], 'gathering_conversation.message_intent');
      expect(frame['message_body'], 'Bra fråga — så här tänker jag.');
      expect(frame.keys.toSet(), <String>{'type', 'message_body'});
    });

    testWidgets('where the backend denies authoring the teacher still reads', (
      tester,
    ) async {
      final harness = _TeacherRegisterSocketHarness();
      addTearDown(harness.dispose);

      await _pumpTeacherClassroom(
        tester,
        payload: _liveTeachingEntryView(
          liveConversationAuthoring: const ClassroomLiveConversationAuthoring(
            state: 'read_only',
            reasonCode: 'deny_beta_classroom_mutation',
            authoritySource: 'capability_route_registry',
            message:
                'Du följer lektionen live. Just nu kan du läsa samtalet '
                'men inte skriva.',
          ),
        ),
        size: const Size(900, 1600),
        extraOverrides: harness.overrides(enabled: true),
      );

      await harness.deliver(tester, sequence: 1, body: 'Ändå läsbart.');

      expect(find.text('Ändå läsbart.'), findsOneWidget);
      expect(
        find.byKey(const ValueKey<String>('live-conversation-composer')),
        findsNothing,
      );
      expect(harness.sentIntents, isEmpty);
    });

    testWidgets('the teaching surface builds no moderation affordance', (
      tester,
    ) async {
      final harness = _TeacherRegisterSocketHarness();
      addTearDown(harness.dispose);

      await _pumpTeacherClassroom(
        tester,
        payload: _liveTeachingEntryView(),
        size: const Size(900, 1600),
        extraOverrides: harness.overrides(enabled: true),
      );

      await harness.deliver(tester, sequence: 1, body: 'En reflektion.');

      final register = find.byKey(
        const ValueKey<String>('teacher-shared-live-conversation-register'),
      );
      for (final forbidden in <String>[
        'Fäst',
        'Lossa',
        'Dölj',
        'Ta bort',
        'Radera',
        'Återställ',
        'Maskera',
        'Moderera',
        'Endast lärare',
      ]) {
        expect(
          find.descendant(
            of: register,
            matching: find.textContaining(forbidden),
          ),
          findsNothing,
          reason: 'the live register may carry no "$forbidden"',
        );
      }
    });

    testWidgets('a build without the register keeps the shipped disclosure', (
      tester,
    ) async {
      final harness = _TeacherRegisterSocketHarness();
      addTearDown(harness.dispose);
      final repository = _FakeStudioRepository();

      await _pumpTeacherClassroom(
        tester,
        repository: repository,
        payload: _liveTeachingEntryView(),
        extraOverrides: harness.overrides(enabled: false),
      );

      expect(
        find.byKey(
          const ValueKey<String>('teacher-shared-live-conversation-disclosure'),
        ),
        findsOneWidget,
      );
      expect(
        find.byKey(
          const ValueKey<String>('teacher-shared-live-conversation-register'),
        ),
        findsNothing,
      );
      expect(
        find.byKey(const ValueKey<String>('live-conversation-register')),
        findsNothing,
      );
      expect(
        repository.fetchTeacherConversationCalls,
        _restingConversationRead + 1,
      );
      expect(harness.connectCalls, 0);
    });

    testWidgets('the surface holds together on a narrow teaching screen', (
      tester,
    ) async {
      final harness = _TeacherRegisterSocketHarness();
      addTearDown(harness.dispose);

      await _pumpTeacherClassroom(
        tester,
        payload: _liveTeachingEntryView(),
        size: const Size(420, 900),
        extraOverrides: harness.overrides(enabled: true),
      );

      for (var sequence = 1; sequence <= 8; sequence += 1) {
        await harness.deliver(
          tester,
          sequence: sequence,
          body: 'Rad $sequence.',
        );
      }

      expect(tester.takeException(), isNull);
      expect(
        find.byKey(const ValueKey<String>('live-conversation-composer')),
        findsOneWidget,
      );
    });

    test('the collapsed load-once disclosure has one way in, and it is the '
        'disabled build', () {
      final page = File(
        'lib/features/studio/presentation/teacher_classroom_page.dart',
      ).readAsStringSync();

      expect(
        'child: _TeacherSharedLiveConversationReference('
            .allMatches(page)
            .length,
        1,
      );
      final surface = page.substring(
        page.indexOf('class _TeacherSharedLiveConversationSurface'),
        page.indexOf('class _TeacherSharedLiveDisclosure'),
      );
      final guard = surface.indexOf('if (!registerEnabled) {');
      final shipped = surface.indexOf(
        '_TeacherSharedLiveConversationReference(',
      );
      final register = surface.indexOf('LiveConversationRegister(');
      expect(guard, greaterThan(-1));
      expect(shipped, greaterThan(guard));
      expect(register, greaterThan(shipped));

      final reference = page.substring(
        page.indexOf('class _TeacherSharedLiveConversationReferenceState'),
        page.indexOf('class _TeacherSharedLiveConversationMessage'),
      );
      for (final ended in <String>[
        'FutureBuilder<ClassroomConversationProjection>',
      ]) {
        expect(page.contains(ended), isTrue, reason: '$ended must still exist');
        expect(
          reference.contains(ended),
          isTrue,
          reason: '$ended may live only in the shipped disclosure',
        );
        expect(
          surface.contains(ended),
          isFalse,
          reason: '$ended must not reach the register surface',
        );
      }
      expect(reference.contains('messages.take(4)'), isFalse);
      expect(reference.contains('.take(2)'), isFalse);
    });

    test('the resting teacher Conversation surface is untouched', () {
      final page = File(
        'lib/features/studio/presentation/teacher_classroom_page.dart',
      ).readAsStringSync();

      expect(
        page.contains('class _TeacherConversationControls extends'),
        isTrue,
      );
      for (final shipped in <String>[
        'postTeacherConversationMessage',
        'pinTeacherConversationMessage',
        'unpinTeacherConversationMessage',
      ]) {
        expect(page.contains(shipped), isTrue, reason: shipped);
      }
      final surface = page.substring(
        page.indexOf('class _TeacherSharedLiveConversationSurface'),
        page.indexOf('class _TeacherSharedLiveDisclosure'),
      );
      for (final forbidden in <String>[
        'studioRepository',
        'TeacherConversationMessage',
        'teacherId',
        'ownerId',
        'capability',
        'canPublish',
        'segment',
        'role ==',
      ]) {
        expect(surface.contains(forbidden), isFalse, reason: forbidden);
      }
    });
  });


  group('the register is primary alongside the video', () {
    testWidgets(
      'it stands directly under the video at the video-column width',
      (tester) async {
        final harness = _TeacherRegisterSocketHarness();
        addTearDown(harness.dispose);

        await _pumpTeacherClassroom(
          tester,
          payload: _liveTeachingEntryView(),
          size: const Size(1000, 1800),
          extraOverrides: harness.overrides(enabled: true),
        );

        final register = find.byKey(
          const ValueKey<String>('teacher-shared-live-conversation-register'),
        );
        expect(register, findsOneWidget);

        final video = find.byKey(
          const ValueKey<String>('teacher-shared-live-teacher-video'),
        );
        final registerTop = tester.getTopLeft(register).dy;
        expect(
          registerTop,
          closeTo(tester.getBottomLeft(video).dy, 0.01),
          reason: 'nothing may sit between the teacher video and live chat',
        );

        for (final contextual in <String>[
          'teacher-shared-live-effects-disclosure',
          'teacher-shared-live-board-disclosure',
          'teacher-shared-live-material-disclosure',
        ]) {
          final surface = find.byKey(ValueKey<String>(contextual));
          expect(surface, findsOneWidget, reason: contextual);
          expect(
            registerTop,
            lessThan(tester.getTopLeft(surface).dy),
            reason: 'the register must stand above $contextual',
          );
        }

        final registerWidth = tester.getSize(register).width;
        expect(registerWidth, closeTo(tester.getSize(video).width, 0.01));
        expect(
          registerWidth,
          lessThan(
            tester
                .getSize(
                  find.byKey(
                    const ValueKey<String>(
                      'teacher-shared-live-material-disclosure',
                    ),
                  ),
                )
                .width,
          ),
        );
      },
    );

    testWidgets('a build without the register leaves the disclosure where it '
        'was', (tester) async {
      final harness = _TeacherRegisterSocketHarness();
      addTearDown(harness.dispose);

      await _pumpTeacherClassroom(
        tester,
        payload: _liveTeachingEntryView(),
        size: const Size(1000, 1800),
        extraOverrides: harness.overrides(enabled: false),
      );

      final disclosure = find.byKey(
        const ValueKey<String>('teacher-shared-live-conversation-disclosure'),
      );
      expect(disclosure, findsOneWidget);
      final disclosureTop = tester.getTopLeft(disclosure).dy;
      for (final contextual in <String>[
        'teacher-shared-live-effects-disclosure',
        'teacher-shared-live-board-disclosure',
        'teacher-shared-live-material-disclosure',
      ]) {
        expect(
          disclosureTop,
          greaterThan(
            tester.getTopLeft(find.byKey(ValueKey<String>(contextual))).dy,
          ),
          reason: 'the shipped disclosure still follows $contextual',
        );
      }
      expect(harness.connectCalls, 0);
    });

    testWidgets('the move carries the register unchanged', (tester) async {
      final harness = _TeacherRegisterSocketHarness();
      addTearDown(harness.dispose);
      final repository = _FakeStudioRepository();

      await _pumpTeacherClassroom(
        tester,
        repository: repository,
        payload: _liveTeachingEntryView(),
        size: const Size(1000, 1800),
        extraOverrides: harness.overrides(enabled: true),
      );

      for (var sequence = 1; sequence <= 3; sequence += 1) {
        await harness.deliver(
          tester,
          sequence: sequence,
          body: 'Rad $sequence.',
        );
      }

      expect(harness.connectCalls, 1);
      final list = find.byKey(
        const ValueKey<String>('live-conversation-register-list'),
      );
      expect(list, findsOneWidget);
      final rendered = tester
          .widgetList<Text>(
            find.descendant(of: list, matching: find.byType(Text)),
          )
          .map((text) => text.data ?? '')
          .toList();
      for (var sequence = 1; sequence <= 3; sequence += 1) {
        expect(rendered, contains('Rad $sequence.'));
      }
      expect(rendered.indexOf('Rad 1.'), lessThan(rendered.indexOf('Rad 3.')));
      expect(find.text('Rut Elev'), findsNWidgets(3));

      expect(
        find.descendant(
          of: find.byKey(
            const ValueKey<String>('teacher-shared-live-workspace'),
          ),
          matching: find.text('Samtal i rummet'),
        ),
        findsOneWidget,
      );
      expect(
        repository.fetchTeacherConversationCalls,
        _restingConversationRead,
      );

      await tester.enterText(
        find.byKey(const ValueKey<String>('live-conversation-composer-input')),
        'Så här tänker jag.',
      );
      final send = find.byKey(
        const ValueKey<String>('live-conversation-composer-send'),
      );
      await tester.ensureVisible(send);
      await tester.tap(send);
      await tester.pump();
      await tester.pump(Duration.zero);

      expect(harness.sentIntents, hasLength(1));
      final frame =
          jsonDecode(harness.sentIntents.single) as Map<String, dynamic>;
      expect(frame['type'], 'gathering_conversation.message_intent');
      expect(frame['message_body'], 'Så här tänker jag.');
    });

    const layouts = <String, Size>{
      'a wide screen with the fold close': Size(1280, 720),
      'a wide screen with room to spare': Size(1280, 2000),
      'a narrow screen with the fold close': Size(420, 640),
      'a narrow screen with room to spare': Size(420, 1400),
    };
    layouts.forEach((description, size) {
      testWidgets('the prominent register holds together on $description', (
        tester,
      ) async {
        final harness = _TeacherRegisterSocketHarness();
        addTearDown(harness.dispose);

        await _pumpTeacherClassroom(
          tester,
          payload: _liveTeachingEntryView(),
          size: size,
          extraOverrides: harness.overrides(enabled: true),
        );

        for (var sequence = 1; sequence <= 6; sequence += 1) {
          await harness.deliver(
            tester,
            sequence: sequence,
            body: 'Rad $sequence.',
          );
        }

        expect(tester.takeException(), isNull);
        expect(
          find.byKey(
            const ValueKey<String>('teacher-shared-live-conversation-register'),
          ),
          findsOneWidget,
        );
        expect(
          find.byKey(const ValueKey<String>('live-conversation-composer')),
          findsOneWidget,
        );
      });
    });
  });

  group('live-surface composition', () {
    const primaryColumn = ValueKey<String>(
      'teacher-shared-live-primary-column',
    );
    const sideRail = ValueKey<String>('teacher-shared-live-side-rail');
    const gathering = ValueKey<String>('teacher-shared-live-gathering');
    const video = ValueKey<String>('teacher-shared-live-teacher-video');
    const conversation = ValueKey<String>(
      'teacher-shared-live-conversation-register',
    );
    const recordingEdge = ValueKey<String>('teacher-recording-live-edge');
    const recordingControls = ValueKey<String>('recording-controls');

    testWidgets(
      'wide live classroom keeps video and right rail '
      'above full-width chat',
      (tester) async {
        final harness = _TeacherRegisterSocketHarness();
        addTearDown(harness.dispose);

        await _pumpTeacherClassroom(
          tester,
          payload: _liveTeachingEntryView(),
          size: const Size(1280, 1800),
          extraOverrides: harness.overrides(enabled: true),
        );

        final primary = find.byKey(primaryColumn);
        final rail = find.byKey(sideRail);
        final teacherVideo = find.byKey(video);
        final chat = find.byKey(conversation);
        final recording = find.byKey(recordingControls);
        expect(primary, findsOneWidget);
        expect(rail, findsOneWidget);
        expect(teacherVideo, findsOneWidget);
        expect(chat, findsOneWidget);
        expect(recording, findsOneWidget);
        expect(
          find.byKey(const ValueKey<String>('live-conversation-register')),
          findsOneWidget,
        );
        expect(
          find.descendant(of: primary, matching: teacherVideo),
          findsOneWidget,
        );
        expect(find.descendant(of: primary, matching: chat), findsOneWidget);
        expect(find.descendant(of: rail, matching: recording), findsOneWidget);
        expect(
          find.descendant(of: rail, matching: find.text('Närvaro')),
          findsOneWidget,
        );
        expect(
          find.descendant(of: rail, matching: find.text('Samling')),
          findsOneWidget,
        );
        expect(find.text('Elevernas plats'), findsNothing);
        expect(
          tester.getTopLeft(chat).dy,
          closeTo(tester.getBottomLeft(teacherVideo).dy, 0.01),
          reason: 'no administrative surface may separate video and chat',
        );
        expect(
          tester.getSize(chat).width,
          closeTo(tester.getSize(teacherVideo).width, 0.01),
        );
        expect(
          tester.getTopLeft(rail).dy,
          lessThan(tester.getTopLeft(chat).dy),
          reason: 'the right rail belongs to the top primary live row',
        );
        expect(harness.connectCalls, 1);
        expect(tester.takeException(), isNull);
      },
    );

    testWidgets(
      'recording control is attached below Samling in '
      'right rail',
      (tester) async {
        await _pumpTeacherClassroom(
          tester,
          payload: _liveTeachingEntryView(),
          size: const Size(1280, 1800),
        );

        final rail = find.byKey(sideRail);
        final attendance = find.byKey(
          const ValueKey<String>('teacher-shared-live-participants'),
        );
        final gatheringCard = find.byKey(gathering);
        final edge = find.byKey(recordingEdge);
        final controls = find.byKey(recordingControls);
        expect(rail, findsOneWidget);
        expect(attendance, findsOneWidget);
        expect(gatheringCard, findsOneWidget);
        expect(edge, findsOneWidget);
        expect(controls, findsOneWidget);
        for (final surface in <Finder>[attendance, gatheringCard, edge]) {
          expect(find.descendant(of: rail, matching: surface), findsOneWidget);
        }
        expect(find.descendant(of: edge, matching: controls), findsOneWidget);
        expect(
          tester.getTopLeft(attendance).dy,
          lessThan(tester.getTopLeft(gatheringCard).dy),
        );
        expect(
          tester.getTopLeft(edge).dy,
          closeTo(tester.getBottomLeft(gatheringCard).dy + 12, 0.1),
        );
        expect(
          find.descendant(of: find.byKey(primaryColumn), matching: controls),
          findsNothing,
          reason: 'recording no longer consumes the under-video column',
        );
        expect(
          find.byKey(
            const ValueKey<String>('teacher-recording-connected-video-edge'),
          ),
          findsNothing,
        );
      },
    );

    testWidgets(
      'teacher live surface does not render Elevernas plats',
      (tester) async {
        await _pumpTeacherClassroom(
          tester,
          payload: _liveTeachingEntryView(),
          size: const Size(1280, 1800),
        );

        expect(find.text('Elevernas plats'), findsNothing);
        expect(
          find.byKey(
            const ValueKey<String>('teacher-shared-live-learner-video'),
          ),
          findsNothing,
        );
        expect(find.byKey(sideRail), findsOneWidget);
      },
    );

    testWidgets(
      'live chat sits directly below teacher video',
      (tester) async {
        final harness = _TeacherRegisterSocketHarness();
        addTearDown(harness.dispose);
        await _pumpTeacherClassroom(
          tester,
          payload: _liveTeachingEntryView(),
          size: const Size(1280, 1800),
          extraOverrides: harness.overrides(enabled: true),
        );

        final primary = find.byKey(primaryColumn);
        final teacherVideo = find.byKey(video);
        final chat = find.byKey(conversation);
        final feedback = find.descendant(
          of: primary,
          matching: find.byType(LiveClassroomConnectionFeedback),
        );
        expect(primary, findsOneWidget);
        expect(chat, findsOneWidget);
        expect(find.descendant(of: primary, matching: chat), findsOneWidget);
        expect(
          tester.getTopLeft(chat).dy,
          closeTo(tester.getBottomLeft(teacherVideo).dy, 0.01),
        );
        expect(
          tester.getSize(chat).width,
          closeTo(tester.getSize(teacherVideo).width, 0.01),
        );
        expect(feedback, findsOneWidget);
        expect(
          tester.getTopLeft(feedback).dy,
          greaterThanOrEqualTo(tester.getBottomLeft(chat).dy),
        );
        expect(
          find.descendant(of: primary, matching: find.byKey(recordingControls)),
          findsNothing,
        );
      },
    );

    testWidgets(
      'narrow live classroom stacks video recording and '
      'chat without hiding chat',
      (tester) async {
        final harness = _TeacherRegisterSocketHarness();
        addTearDown(harness.dispose);
        await _pumpTeacherClassroom(
          tester,
          payload: _liveTeachingEntryView(),
          size: const Size(390, 1800),
          extraOverrides: harness.overrides(enabled: true),
        );

        final teacherVideo = find.byKey(video);
        final edge = find.byKey(recordingEdge);
        final chat = find.byKey(conversation);
        final rail = find.byKey(sideRail);
        final input = find.byKey(
          const ValueKey<String>('live-conversation-composer-input'),
        );
        expect(teacherVideo, findsOneWidget);
        expect(edge, findsOneWidget);
        expect(chat, findsOneWidget);
        expect(rail, findsOneWidget);
        expect(input, findsOneWidget);
        expect(find.byKey(recordingControls), findsOneWidget);
        expect(
          find.byKey(const ValueKey<String>('live-conversation-register')),
          findsOneWidget,
        );
        expect(find.text('Elevernas plats'), findsNothing);
        expect(
          tester.getTopLeft(edge).dy,
          closeTo(tester.getBottomLeft(teacherVideo).dy, 0.01),
        );
        expect(
          tester.getTopLeft(chat).dy,
          closeTo(tester.getBottomLeft(edge).dy, 0.01),
        );
        expect(
          tester.getTopLeft(rail).dy,
          greaterThanOrEqualTo(tester.getBottomLeft(chat).dy),
        );
        expect(
          tester.getSize(chat).width,
          closeTo(tester.getSize(teacherVideo).width, 0.01),
        );
        await tester.ensureVisible(input);
        await tester.pump();
        expect(input.hitTestable(), findsOneWidget);
        expect(harness.connectCalls, 1);
        expect(tester.takeException(), isNull);
      },
    );

    testWidgets(
      'responsive layout does not remount live chat',
      (tester) async {
        final harness = _TeacherRegisterSocketHarness();
        addTearDown(harness.dispose);
        await _pumpTeacherClassroom(
          tester,
          payload: _liveTeachingEntryView(),
          size: const Size(1280, 1800),
          extraOverrides: harness.overrides(enabled: true),
        );

        StatefulElement chatStateOwner() {
          StatefulElement? owner;
          tester
              .element(
                find.byKey(
                  const ValueKey<String>('live-conversation-register'),
                ),
              )
              .visitAncestorElements((ancestor) {
                if (ancestor is StatefulElement) {
                  owner = ancestor;
                  return false;
                }
                return true;
              });
          expect(owner, isNotNull);
          return owner!;
        }

        final input = find.byKey(
          const ValueKey<String>('live-conversation-composer-input'),
        );
        await tester.enterText(input, 'Behåll mitt utkast.');
        final elementBefore = chatStateOwner();
        final stateBefore = elementBefore.state;
        expect(harness.connectCalls, 1);

        tester.view.physicalSize = const Size(390, 1800);
        await tester.pump();
        await tester.pump();

        final elementAfter = chatStateOwner();
        expect(elementAfter, same(elementBefore));
        expect(elementAfter.state, same(stateBefore));
        expect(find.text('Behåll mitt utkast.'), findsOneWidget);
        expect(
          find.byKey(const ValueKey<String>('live-conversation-register')),
          findsOneWidget,
        );
        expect(find.byKey(recordingControls), findsOneWidget);
        expect(
          harness.connectCalls,
          1,
          reason: 'responsive movement reuses the socket owner',
        );
        expect(tester.takeException(), isNull);
      },
    );
  });

  testWidgets('a teacher whose window has opened can still press go live', (
    tester,
  ) async {
    final semantics = tester.ensureSemantics();
    final repo = _FakeStudioRepository()
      ..startLiveCompleter = Completer<StudioClassroomLiveLifecycleResult>();
    await _pumpTeacherClassroom(
      tester,
      repository: repo,
      disableAnimations: true,
      payload: _entryView(
        nextGathering: const ClassroomNextGathering(
          state: 'scheduled',
          gatheringId: 'gathering-1',
          title: 'Kvällens samling',
          startsAt: '2026-07-02T17:00:00Z',
          endsAt: '2026-07-02T18:00:00Z',
        ),
        liveState: const ClassroomLiveState(
          state: 'opening',
          gatheringId: 'gathering-1',
          allowedActions: ['start_live', 'abort_live'],
        ),
      ),
    );

    expect(find.bySemanticsLabel('Starta livelektionen'), findsWidgets);

    expect(find.text('Du tas in i klassrummet'), findsNothing);
    expect(find.text('Klassrummet öppnar'), findsNothing);

    final startLiveAction = find
        .descendant(
          of: find.byKey(const ValueKey<String>('live-lifecycle-controls')),
          matching: find.text('Starta livelektionen'),
        )
        .last;
    await tester.ensureVisible(startLiveAction);
    await tester.tap(startLiveAction);
    await tester.pump();

    expect(repo.startLiveCalls, 1);
    expect(repo.lastLiveReasonCode, 'teacher_live_start');
    expect(tester.takeException(), isNull);
    semantics.dispose();
  });

  testWidgets(
    'the live presence panel states only what is measured: the label stays and '
    'the three unmeasured tiles are gone',
    (tester) async {
      await _pumpTeacherClassroom(
        tester,
        payload: _entryView(
          liveState: const ClassroomLiveState(
            state: 'live',
            gatheringId: 'gathering-1',
            allowedActions: ['end_live'],
          ),
          waitingRoom: _waitingRoom(
            state: 'waiting',
            expectedCount: 8,
            joinedCount: 6,
            readyCount: 5,
            waitingCount: 1,
            pendingCount: 2,
          ),
        ),
      );
      await tester.pumpAndSettle();

      final presence = find.byKey(
        const ValueKey<String>('teacher-shared-live-participants'),
      );
      await tester.ensureVisible(presence);
      await tester.pumpAndSettle();
      expect(presence, findsOneWidget);

      expect(
        find.descendant(of: presence, matching: find.text('Närvaro')),
        findsOneWidget,
      );
      expect(
        find.descendant(of: presence, matching: find.text('8 elever inväntas')),
        findsOneWidget,
      );

      for (final label in <String>['Här', 'Redo', 'Väntar']) {
        expect(
          find.descendant(of: presence, matching: find.text(label)),
          findsNothing,
          reason: 'the $label tile reads an unmeasured count',
        );
      }
      for (final value in <String>['6', '5', '1']) {
        expect(
          find.descendant(of: presence, matching: find.text(value)),
          findsNothing,
          reason: 'no count value may be drawn in the presence panel',
        );
      }
    },
  );


  Future<Finder> pumpOccupancy(
    WidgetTester tester,
    ClassroomRoomOccupancy? occupancy,
  ) async {
    AveliObservability.resetForTesting();
    await _pumpTeacherClassroom(
      tester,
      repository: _FakeStudioRepository(),
      payload: _entryView(
        liveState: const ClassroomLiveState(
          state: 'live',
          gatheringId: 'gathering-1',
          allowedActions: ['end_live'],
        ),
        roomOccupancy: occupancy,
      ),
    );
    await tester.pumpAndSettle();
    final presence = find.byKey(
      const ValueKey<String>('teacher-shared-live-participants'),
    );
    await tester.ensureVisible(presence);
    await tester.pumpAndSettle();
    return presence;
  }

  testWidgets('the teacher sees how many learners are in the room', (
    tester,
  ) async {
    final presence = await pumpOccupancy(
      tester,
      const ClassroomRoomOccupancy(
        state: 'counted',
        reasonCode: 'room_occupancy_counted',
        label: '3 elever är i rummet',
        learnerCount: 3,
      ),
    );

    expect(
      find.descendant(
        of: presence,
        matching: find.text('3 elever är i rummet'),
      ),
      findsOneWidget,
    );
  });

  testWidgets('an unreadable room says so and never draws a nought', (
    tester,
  ) async {
    final presence = await pumpOccupancy(
      tester,
      const ClassroomRoomOccupancy(
        state: 'unknown',
        reasonCode: 'room_occupancy_provider_unreachable',
        label: 'Antalet i rummet kunde inte läsas',
      ),
    );

    expect(
      find.descendant(
        of: presence,
        matching: find.text('Antalet i rummet kunde inte läsas'),
      ),
      findsOneWidget,
    );
    expect(
      find.descendant(of: presence, matching: find.text('0')),
      findsNothing,
    );
  });

  testWidgets('no occupancy on the payload renders nothing at all', (
    tester,
  ) async {
    final presence = await pumpOccupancy(tester, null);

    expect(presence, findsOneWidget);
    expect(
      find.byKey(const ValueKey<String>('teacher-shared-live-room-occupancy')),
      findsNothing,
    );
  });
}

String _expectedPublishedAtLabel(String value) {
  const months = <String>[
    'januari',
    'februari',
    'mars',
    'april',
    'maj',
    'juni',
    'juli',
    'augusti',
    'september',
    'oktober',
    'november',
    'december',
  ];
  final dateTime = DateTime.parse(value).toLocal();
  final hour = dateTime.hour.toString().padLeft(2, '0');
  final minute = dateTime.minute.toString().padLeft(2, '0');
  return '${dateTime.day} ${months[dateTime.month - 1]} ${dateTime.year} kl. $hour:$minute';
}

Future<void> _focusWithKeyboard(WidgetTester tester, Finder target) async {
  for (var step = 0; step < 80; step += 1) {
    await tester.sendKeyEvent(LogicalKeyboardKey.tab);
    await tester.pump();
    final focused = FocusManager.instance.primaryFocus?.context;
    if (focused is Element &&
        target.evaluate().any((root) => _elementContains(root, focused))) {
      return;
    }
  }
  fail('Target was not reachable through keyboard traversal.');
}

bool _elementContains(Element root, Element target) {
  if (identical(root, target)) return true;
  var contains = false;
  root.visitChildElements((child) {
    if (!contains && _elementContains(child, target)) contains = true;
  });
  return contains;
}

const _restingConversationRead = 1;

ClassroomEntryViewPayload _liveTeachingEntryView({
  ClassroomLiveConversationAuthoring? liveConversationAuthoring,
  ClassroomLiveConversationModeration? liveConversationModeration,
}) {
  return _entryView(
    joinGatheringId: 'gathering-1',
    liveState: const ClassroomLiveState(
      state: 'live',
      reasonCode: 'live_active',
      gatheringId: 'gathering-1',
      allowedActions: ['end_live'],
    ),
    liveConversationAuthoring: liveConversationAuthoring,
    liveConversationModeration: liveConversationModeration,
  );
}

final class _TeacherRegisterSocketHarness {
  final List<_TeacherRegisterFakeLink> links = <_TeacherRegisterFakeLink>[];
  LiveConversationSocketController? _controller;

  int get connectCalls => links.length;

  List<String> get sentIntents =>
      links.expand((link) => link.sent).toList(growable: false);

  List<Override> overrides({required bool enabled}) {
    return <Override>[
      liveConversationRegisterFeatureFlagProvider.overrideWithValue(enabled),
      liveConversationSocketControllerProvider.overrideWith((ref, classroomId) {
        final controller = LiveConversationSocketController(
          classroomId: classroomId,
          boundary: _TeacherRegisterFakeBoundary(links),
          resolveEndpoint: (afterMessageSequence) =>
              liveConversationSocketEndpoint(
                apiBaseUrl: Uri.parse('https://api.example.test'),
                classroomId: classroomId,
              ),
          readCredential: () async => 'access-token',
        );
        _controller = controller;
        return controller;
      }),
    ];
  }

  Future<void> deliver(
    WidgetTester tester, {
    required int sequence,
    required String body,
  }) async {
    links.single.deliver(
      jsonEncode(<String, Object?>{
        'type': liveConversationDeliveryFrameType,
        'gathering_id': 'gathering-1',
        'message': <String, Object?>{
          'message_id': 'message-$sequence',
          'message_sequence': sequence,
          'author_subject_id': 'learner-1',
          'author_state': 'active',
          'author_display': <String, Object?>{
            'display_name': 'Rut Elev',
            'avatar_url': null,
          },
          'visibility_state': 'accepted',
          'message_body': body,
          'created_at': '2026-08-05T12:00:00+00:00',
          'updated_at': '2026-08-05T12:00:00+00:00',
        },
      }),
    );
    await tester.pump();
    await tester.pump(Duration.zero);
    await tester.pump();
  }

  void dispose() {
    unawaited(_controller?.disposeSocket());
  }
}

final class _TeacherRegisterFakeBoundary
    implements LiveConversationSocketBoundary {
  _TeacherRegisterFakeBoundary(this.links);

  final List<_TeacherRegisterFakeLink> links;

  @override
  Future<LiveConversationSocketLink> connect({
    required Uri endpoint,
    required String authorization,
  }) async {
    final link = _TeacherRegisterFakeLink();
    links.add(link);
    return link;
  }
}

final class _TeacherRegisterFakeLink implements LiveConversationSocketLink {
  final StreamController<Object?> _inbound = StreamController<Object?>();
  final List<String> sent = <String>[];

  @override
  Stream<Object?> get inbound => _inbound.stream;

  @override
  int? get closeCode => null;

  @override
  void send(String frame) => sent.add(frame);

  @override
  Future<void> close() async {
    if (!_inbound.isClosed) await _inbound.close();
  }

  void deliver(Object? frame) => _inbound.add(frame);
}

void _p279nPreparationNotice() {
  const preparationKey = ValueKey<String>('teacher-replay-preparation');
  const replayPanelKey = ValueKey<String>('replay-publication-controls');
  const recordingKey = ValueKey<String>('recording-controls');

  Future<_FakeStudioRepository> pumpWith(
    WidgetTester tester,
    StudioTeacherReplayPreparation preparation,
  ) async {
    final repo = _FakeStudioRepository()
      ..teacherReplayPreparation = preparation;
    await _pumpTeacherClassroom(
      tester,
      repository: repo,
      payload: _entryView(
        liveState: const ClassroomLiveState(
          state: 'ended',
          gatheringId: 'gathering-1',
        ),
        recording: const ClassroomRecording(
          state: 'completed',
          visibility: 'visible',
          reasonCode: 'classroom.recording.completed',
        ),
      ),
    );
    await tester.pumpAndSettle();
    return repo;
  }

  testWidgets(
    'a preparation failure displays next to the replay',
    (tester) async {
      await pumpWith(
        tester,
        const StudioTeacherReplayPreparation(
          state: 'preparation_failed',
          reasonCode: 'classroom.replay.preparation.failed',
          label: 'Återblicken kunde inte bli klar',
          detail:
              'Inspelningen blev klar, men klassrummet kunde inte göra den '
              'till en återblick.',
        ),
      );

      final notice = find.byKey(preparationKey);
      expect(notice, findsOneWidget);
      expect(
        find.descendant(of: find.byKey(replayPanelKey), matching: notice),
        findsOneWidget,
      );
      expect(
        find.descendant(of: find.byKey(recordingKey), matching: notice),
        findsNothing,
        reason: 'the two sentences are one story, not a contradiction',
      );
      expect(find.text('Återblicken kunde inte bli klar'), findsOneWidget);
      expect(
        find.textContaining('Inspelningen blev klar'),
        findsOneWidget,
        reason: 'the word affirms the recording rather than retracting it',
      );
      expect(find.byType(LinearProgressIndicator), findsNothing);
      expect(find.textContaining('%'), findsNothing);

      _drainNetworkImageExceptions(tester);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('an empty status renders no message', (tester) async {
    await pumpWith(
      tester,
      const StudioTeacherReplayPreparation(
        state: 'silent',
        reasonCode: 'classroom.replay.preparation.replay_exists',
      ),
    );
    expect(find.byKey(preparationKey), findsNothing);
  });

  testWidgets('pending preparation shows status and keeps polling', (
    tester,
  ) async {
    final repo = await pumpWith(
      tester,
      const StudioTeacherReplayPreparation(
        state: 'processing',
        reasonCode: 'classroom.replay.preparation.processing',
        label: 'Återblicken förbereds',
        detail: 'Inspelningen är klar och klassrummet arbetar vidare med den.',
      ),
    );
    expect(find.byKey(preparationKey), findsOneWidget);
    expect(repo.fetchTeacherReplayPreparationCalls, 1);

    await tester.pump(const Duration(seconds: 59));
    expect(repo.fetchTeacherReplayPreparationCalls, 1);
    await tester.pump(const Duration(seconds: 2));
    expect(repo.fetchTeacherReplayPreparationCalls, 2);
  });

  testWidgets('a final status stops polling', (tester) async {
    final repo = await pumpWith(
      tester,
      const StudioTeacherReplayPreparation(
        state: 'preparation_failed',
        reasonCode: 'classroom.replay.preparation.failed',
        label: 'Återblicken kunde inte bli klar',
        detail:
            'Inspelningen blev klar, men klassrummet kunde inte göra den '
            'till en återblick.',
      ),
    );
    expect(repo.fetchTeacherReplayPreparationCalls, 1);
    await tester.pump(const Duration(minutes: 5));
    expect(
      repo.fetchTeacherReplayPreparationCalls,
      1,
      reason:
          'preparation_failed is an answer, not a wait — no code path drives '
          'any state the failure row names onward',
    );
  });

  testWidgets('reaching the replay re-reads the list exactly once', (
    tester,
  ) async {
    final repo = _FakeStudioRepository()
      ..teacherReplayPreparation = const StudioTeacherReplayPreparation(
        state: 'processing',
        reasonCode: 'classroom.replay.preparation.processing',
        label: 'Återblicken förbereds',
        detail: 'Inspelningen är klar och klassrummet arbetar vidare.',
      );
    await _pumpTeacherClassroom(
      tester,
      repository: repo,
      payload: _entryView(
        liveState: const ClassroomLiveState(
          state: 'ended',
          gatheringId: 'gathering-1',
        ),
      ),
    );
    await tester.pumpAndSettle();
    expect(repo.fetchTeacherReplayCalls, 1);

    repo.teacherReplayPreparation = const StudioTeacherReplayPreparation(
      state: 'silent',
      reasonCode: 'classroom.replay.preparation.replay_exists',
    );
    await tester.pump(const Duration(seconds: 61));
    await tester.pumpAndSettle();

    expect(repo.fetchTeacherReplayPreparationCalls, 2);
    expect(repo.fetchTeacherReplayCalls, 2);
    expect(find.byKey(preparationKey), findsNothing);

    await tester.pump(const Duration(minutes: 5));
    expect(repo.fetchTeacherReplayCalls, 2);
  });
}

void _p279iRecordingControlsInvariant() {
  const recordingControls = ValueKey<String>('recording-controls');
  const liveWorkspace = ValueKey<String>('teacher-shared-live-workspace');

  const teacherLiveStates = <String>[
    'unavailable',
    'scheduled',
    'opening',
    'live',
    'ending',
    'ended',
  ];

  for (final state in teacherLiveStates) {
    for (final joinLive in <bool>[false, true]) {
      testWidgets('exactly one recording panel in "$state", teacher '
          '${joinLive ? "joined" : "not joined"}', (tester) async {
        await _pumpTeacherClassroom(
          tester,
          joinLive: joinLive,
          joinAuthoritySource: joinLive
              ? null
              : _CountingTeacherJoinAuthoritySource(failFirst: 1000),
          payload: _entryView(
            liveState: ClassroomLiveState(
              state: state,
              gatheringId: 'gathering-1',
            ),
          ),
        );
        await tester.pumpAndSettle();

        expect(
          find.byKey(recordingControls),
          findsOneWidget,
          reason:
              'the teacher must be able to start and stop a recording in '
              'every state she can stand in — never nought, never two',
        );

        final insideThePicture =
            const {'live', 'ending'}.contains(state) && joinLive;
        expect(
          find.descendant(
            of: find.byKey(liveWorkspace),
            matching: find.byKey(recordingControls),
          ),
          insideThePicture ? findsOneWidget : findsNothing,
          reason: insideThePicture
              ? 'joined media: the panel rides the picture'
              : 'without connected media: the panel uses another live seam',
        );

        _drainNetworkImageExceptions(tester);
        expect(tester.takeException(), isNull);
      });
    }
  }

  test('the recording panel uses the expected sequence of status messages', () {
    final source = File(
      'lib/features/studio/presentation/teacher_classroom_page.dart',
    ).readAsStringSync();
    final labels = RegExp(r"case '(\w+)':\s*\n\s*return '([^']+)';").allMatches(
      source.substring(source.indexOf('String _recordingActionLabel(')),
    );
    final vocabulary = <String, String>{};
    for (final m in labels.take(4)) {
      vocabulary[m.group(1)!] = m.group(2)!;
    }
    expect(
      vocabulary,
      <String, String>{
        'start_recording': 'Starta inspelning',
        'retry_recording': 'Försök starta igen',
        'stop_recording': 'Stoppa inspelning',
        'withdraw_recording': 'Dra tillbaka starten',
      },
      reason: 'recording_lifecycle_surface_contract.md owns these four',
    );
  });

  test('the surface carries exactly the pollers it is authorised to carry', () {
    final source = File(
      'lib/features/studio/presentation/teacher_classroom_page.dart',
    ).readAsStringSync();
    expect(RegExp(r'Timer\.periodic').allMatches(source).length, 3);
    expect(
      source,
      contains(
        'const _replayPreparationRefreshInterval = Duration(seconds: 60);',
      ),
      reason: 'Polling must wait at least 60 seconds',
    );
    expect(
      source,
      contains('const _recordingStatusRefreshInterval = Duration(seconds: 3);'),
    );
  });

  test('going live still starts no recording', () {
    final source = File(
      'lib/features/studio/presentation/teacher_classroom_page.dart',
    ).readAsStringSync();
    final goLive = source.indexOf("'start_live'");
    expect(goLive, greaterThan(-1));
    final window = source.substring(goLive, goLive + 2000);
    for (final forbidden in <String>[
      'startRecording',
      'start_recording',
      'submitRecording',
    ]) {
      expect(
        window.contains(forbidden),
        isFalse,
        reason: 'going live must never reach $forbidden',
      );
    }
  });
}

void _p291Step56RecordingEdgeRelocation() {
  const recordingControls = ValueKey<String>('recording-controls');
  const preview = teacherLiveCameraPreviewKey;
  const previewEdge = ValueKey<String>('teacher-recording-preview-edge');
  const teacherVideo = ValueKey<String>('teacher-shared-live-teacher-video');
  const sideRail = ValueKey<String>('teacher-shared-live-side-rail');
  const gathering = ValueKey<String>('teacher-shared-live-gathering');
  const liveEdge = ValueKey<String>('teacher-recording-live-edge');
  const endingEdge = ValueKey<String>('teacher-recording-ending-edge');

  void expectImmediatelyBelow(
    WidgetTester tester, {
    required Finder upper,
    required Finder lower,
    required String reason,
  }) {
    expect(lower, findsOneWidget);
    expect(
      tester.getTopLeft(lower).dy,
      closeTo(tester.getBottomLeft(upper).dy, 0.01),
      reason: reason,
    );
  }

  Future<void> settleJoinAttempt(WidgetTester tester) async {
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 250));
    _drainNetworkImageExceptions(tester);
  }

  testWidgets(
    'exactly one recording control is mounted before connection',
    (tester) async {
      await _pumpTeacherClassroom(
        tester,
        joinLive: false,
        payload: _entryView(
          liveState: const ClassroomLiveState(
            state: 'scheduled',
            gatheringId: 'gathering-1',
            allowedActions: ['start_live'],
          ),
        ),
      );
      await tester.pump(const Duration(milliseconds: 10));

      final controls = find.byKey(recordingControls);
      final edge = find.byKey(previewEdge);
      expect(find.byKey(preview), findsOneWidget);
      expect(controls, findsOneWidget);
      expect(
        find.descendant(of: edge, matching: controls),
        findsOneWidget,
        reason: 'the preview edge is the sole pre-connection owner',
      );
      expectImmediatelyBelow(
        tester,
        upper: find.byKey(preview),
        lower: edge,
        reason: 'the recording edge must touch the local preview',
      );
      expect(find.byKey(liveEdge), findsNothing);
      expect(find.byKey(endingEdge), findsNothing);
    },
  );

  testWidgets(
    'connected teacher recording control is below Samling',
    (tester) async {
      await _pumpTeacherClassroom(
        tester,
        payload: _entryView(
          liveState: const ClassroomLiveState(
            state: 'live',
            gatheringId: 'gathering-1',
            allowedActions: ['end_live'],
          ),
        ),
      );
      await settleJoinAttempt(tester);

      final controls = find.byKey(recordingControls);
      final edge = find.byKey(liveEdge);
      final rail = find.byKey(sideRail);
      final gatheringCard = find.byKey(gathering);
      expect(find.byKey(teacherVideo), findsOneWidget);
      expect(rail, findsOneWidget);
      expect(gatheringCard, findsOneWidget);
      expect(controls, findsOneWidget);
      expect(
        find.descendant(of: edge, matching: controls),
        findsOneWidget,
        reason: 'the live edge is the sole connected owner',
      );
      expect(
        find.descendant(of: rail, matching: edge),
        findsOneWidget,
        reason: 'the connected recording edge belongs to the right rail',
      );
      expect(
        tester.getTopLeft(edge).dy,
        closeTo(tester.getBottomLeft(gatheringCard).dy + 12, 0.1),
        reason: 'recording must follow Samling in the right rail',
      );
      expect(find.byKey(previewEdge), findsNothing);
      expect(find.byKey(endingEdge), findsNothing);
    },
  );

  testWidgets(
    'connection relocation preserves recording State',
    (tester) async {
      final repository = _FakeStudioRepository(
        recordingResult: _recordingResult(
          status: 'available',
          allowedActions: const ['start_recording'],
        ),
      );
      final authoritySource = _CountingTeacherJoinAuthoritySource(failFirst: 1);
      await _pumpTeacherClassroom(
        tester,
        repository: repository,
        joinLive: false,
        joinAuthoritySource: authoritySource,
        payload: _entryView(
          liveState: const ClassroomLiveState(
            state: 'live',
            gatheringId: 'gathering-1',
            allowedActions: ['end_live'],
          ),
        ),
      );
      await settleJoinAttempt(tester);

      final controls = find.byKey(recordingControls);
      StatefulElement recordingStateOwner() {
        StatefulElement? owner;
        tester.element(controls).visitAncestorElements((ancestor) {
          if (ancestor is StatefulElement) {
            owner = ancestor;
            return false;
          }
          return true;
        });
        expect(owner, isNotNull);
        return owner!;
      }

      expect(find.byKey(previewEdge), findsOneWidget);
      expect(repository.fetchRecordingStatusCalls, 1);
      final elementBefore = recordingStateOwner();
      final stateBefore = elementBefore.state;

      final retry = find.byKey(
        const ValueKey<String>('teacher-live-join-readiness-action'),
      );
      expect(retry, findsOneWidget);
      await tester.ensureVisible(retry);
      await tester.tap(retry);
      await settleJoinAttempt(tester);

      expect(find.byKey(liveEdge), findsOneWidget);
      expect(find.byKey(previewEdge), findsNothing);
      expect(controls, findsOneWidget);
      final elementAfter = recordingStateOwner();
      expect(elementAfter, same(elementBefore));
      expect(elementAfter.state, same(stateBefore));
      expect(find.text('Starta inspelning'), findsOneWidget);
      expect(
        repository.fetchRecordingStatusCalls,
        1,
        reason: 'connection-only relocation must not issue another status GET',
      );
    },
  );

  testWidgets(
    'canonical context change during relocation still refreshes',
    (tester) async {
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      final initialPayload = _entryView(
        liveState: const ClassroomLiveState(
          state: 'live',
          gatheringId: 'gathering-1',
          allowedActions: ['end_live'],
        ),
      );
      final repository = _FakeStudioRepository(
        recordingResult: _recordingResult(
          status: 'available',
          allowedActions: const ['start_recording'],
        ),
      )..entryViewPayload = initialPayload;
      final authoritySource = _CountingTeacherJoinAuthoritySource(failFirst: 1);
      final delivery = _P291DeliveryHarness(
        initialProjection: const ClassroomLiveStateProjection(
          state: 'live',
          visibility: 'visible',
          reasonCode: 'live_active',
          gatheringId: 'gathering-1',
          startsAt: null,
          endsAt: null,
          allowedActions: ['end_live'],
        ),
      );

      await _pumpTeacherClassroom(
        tester,
        repository: repository,
        joinLive: false,
        joinAuthoritySource: authoritySource,
        extraOverrides: [delivery.override],
      );
      delivery.attach(tester);
      await settleJoinAttempt(tester);
      expect(repository.fetchRecordingStatusCalls, 1);
      final initialSignature = initialPayload.liveState.deliverySignature;

      final retry = find.byKey(
        const ValueKey<String>('teacher-live-join-readiness-action'),
      );
      await tester.ensureVisible(retry);
      await tester.tap(retry);
      await settleJoinAttempt(tester);
      expect(find.byKey(liveEdge), findsOneWidget);
      expect(
        repository.fetchRecordingStatusCalls,
        1,
        reason: 'the relocation itself is not a canonical refresh',
      );

      repository.entryViewPayload = _entryView(
        liveState: const ClassroomLiveState(
          state: 'live',
          gatheringId: 'gathering-1',
          allowedActions: ['end_live', 'abort_live'],
        ),
      );
      delivery.projection = const ClassroomLiveStateProjection(
        state: 'live',
        visibility: 'visible',
        reasonCode: 'live_active',
        gatheringId: 'gathering-1',
        startsAt: null,
        endsAt: null,
        allowedActions: ['end_live', 'abort_live'],
      );
      await delivery.advance(tester);

      expect(
        repository.entryViewPayload!.liveState.deliverySignature,
        isNot(initialSignature),
      );
      expect(repository.fetchRecordingStatusCalls, 2);
      expect(find.byKey(liveEdge), findsOneWidget);
      expect(find.byKey(recordingControls), findsOneWidget);
    },
  );

  testWidgets('ending with media keeps control below video', (
    tester,
  ) async {
    tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
    final repository = _FakeStudioRepository()
      ..entryViewPayload = _entryView(
        liveState: const ClassroomLiveState(
          state: 'live',
          gatheringId: 'gathering-1',
          allowedActions: ['end_live'],
        ),
      );
    final delivery = _P291DeliveryHarness(
      initialProjection: const ClassroomLiveStateProjection(
        state: 'live',
        visibility: 'visible',
        reasonCode: 'live_active',
        gatheringId: 'gathering-1',
        startsAt: null,
        endsAt: null,
        allowedActions: ['end_live'],
      ),
    );
    await _pumpTeacherClassroom(
      tester,
      repository: repository,
      extraOverrides: [delivery.override],
    );
    delivery.attach(tester);
    await settleJoinAttempt(tester);
    expect(find.byKey(liveEdge), findsOneWidget);

    repository.entryViewPayload = _entryView(
      liveState: const ClassroomLiveState(
        state: 'ending',
        gatheringId: 'gathering-1',
        allowedActions: ['end_live'],
      ),
    );
    delivery.projection = const ClassroomLiveStateProjection(
      state: 'ending',
      visibility: 'visible',
      reasonCode: 'live_ending',
      gatheringId: 'gathering-1',
      startsAt: null,
      endsAt: null,
      allowedActions: ['end_live'],
    );
    await delivery.advance(tester);

    final edge = find.byKey(liveEdge);
    expect(find.byKey(recordingControls), findsOneWidget);
    expect(find.byKey(teacherVideo), findsOneWidget);
    expect(
      find.descendant(of: edge, matching: find.byKey(recordingControls)),
      findsOneWidget,
    );
    expect(
      find.descendant(of: find.byKey(sideRail), matching: edge),
      findsOneWidget,
      reason: 'ending keeps recording in the live rail while media exists',
    );
    expect(
      tester.getTopLeft(edge).dy,
      closeTo(tester.getBottomLeft(find.byKey(gathering)).dy + 12, 0.1),
      reason: 'ending keeps recording directly after Samling',
    );
    expect(find.byKey(previewEdge), findsNothing);
    expect(find.byKey(endingEdge), findsNothing);
  });

  testWidgets('ending without media uses compact ending seam', (
    tester,
  ) async {
    for (final state in const ['ending', 'ended']) {
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pump();
      await _pumpTeacherClassroom(
        tester,
        joinLive: false,
        joinAuthoritySource: _CountingTeacherJoinAuthoritySource(
          failFirst: 1000,
        ),
        payload: _entryView(
          liveState: ClassroomLiveState(
            state: state,
            gatheringId: 'gathering-1',
          ),
        ),
      );
      await settleJoinAttempt(tester);

      final controls = find.byKey(recordingControls);
      final edge = find.byKey(endingEdge);
      expect(find.byKey(teacherVideo), findsNothing, reason: state);
      expect(
        find.byKey(teacherLiveDevicePreparationWorkspaceKey),
        findsNothing,
        reason: state,
      );
      expect(controls, findsOneWidget, reason: state);
      expect(edge, findsOneWidget, reason: state);
      expect(
        find.descendant(of: edge, matching: controls),
        findsOneWidget,
        reason: state,
      );
      expect(
        find.descendant(
          of: find.byKey(const ValueKey<String>('teacher-live-scene')),
          matching: edge,
        ),
        findsOneWidget,
        reason: '$state keeps the compact control in the live scene',
      );
      expect(find.byKey(previewEdge), findsNothing, reason: state);
      expect(find.byKey(liveEdge), findsNothing, reason: state);
    }
  });

  testWidgets(
    'no lifecycle state mounts two recording controls',
    (tester) async {
      const cases = <({String state, bool connected})>[
        (state: 'scheduled', connected: false),
        (state: 'opening', connected: false),
        (state: 'live', connected: false),
        (state: 'live', connected: true),
        (state: 'ending', connected: false),
        (state: 'ending', connected: true),
        (state: 'ended', connected: false),
      ];

      for (final testCase in cases) {
        await tester.pumpWidget(const SizedBox.shrink());
        await tester.pump();
        await _pumpTeacherClassroom(
          tester,
          joinLive: testCase.connected,
          joinAuthoritySource: testCase.connected
              ? null
              : _CountingTeacherJoinAuthoritySource(failFirst: 1000),
          payload: _entryView(
            liveState: ClassroomLiveState(
              state: testCase.state,
              gatheringId: 'gathering-1',
              allowedActions: const ['end_live'],
            ),
          ),
        );
        await settleJoinAttempt(tester);

        expect(
          find.byKey(recordingControls),
          findsOneWidget,
          reason: '${testCase.state}/${testCase.connected}',
        );
        final destinationCount =
            <ValueKey<String>>[previewEdge, liveEdge, endingEdge].fold<int>(
              0,
              (count, key) => count + find.byKey(key).evaluate().length,
            );
        expect(
          destinationCount,
          1,
          reason:
              '${testCase.state}/${testCase.connected} must select one seam',
        );
        expect(tester.takeException(), isNull);
      }
    },
  );
}

final class _P291DeliveryHarness {
  _P291DeliveryHarness({
    required ClassroomLiveStateProjection initialProjection,
  }) : projection = initialProjection {
    controller =
        ClassroomStateDeliveryController(
            classroomId: 'classroom-1',
            fetchLiveState: () async {
              liveStateRequestCount += 1;
              return projection;
            },
            reconcileEntryView: () async {
              entryViewReadCount += 1;
              _container.invalidate(classroomEntryViewProvider('classroom-1'));
              final payload = await _container.read(
                classroomEntryViewProvider('classroom-1').future,
              );
              return payload.liveState.deliverySignature;
            },
            policy: ClassroomStateDeliveryPolicy(
              pollInterval: const Duration(milliseconds: 20),
              retryBaseDelay: const Duration(days: 1),
              maxRetryDelay: const Duration(days: 1),
              freshnessTimeout: const Duration(days: 1),
            ),
          )
          ..setAuthenticated(true)
          ..setNetworkEligible(true);
  }

  ClassroomLiveStateProjection projection;
  late final ClassroomStateDeliveryController controller;
  late ProviderContainer _container;
  int liveStateRequestCount = 0;
  int entryViewReadCount = 0;

  Override get override => classroomStateDeliveryControllerProvider
      .overrideWith((ref, classroomId) => controller);

  void attach(WidgetTester tester) {
    _container = ProviderScope.containerOf(
      tester.element(find.byType(TeacherClassroomPage)),
    );
  }

  Future<void> advance(WidgetTester tester) async {
    await tester.pump(
      const Duration(seconds: 1) + const Duration(milliseconds: 21),
    );
    for (var index = 0; index < 5; index += 1) {
      await tester.pump(const Duration(milliseconds: 1));
    }
  }
}

Future<void> _pumpTeacherClassroom(
  WidgetTester tester, {
  ClassroomEntryViewPayload? payload,
  _FakeStudioRepository? repository,
  TeacherLiveDevicePreparationController? deviceController,
  Size size = const Size(900, 900),
  bool joinLive = true,
  LiveClassroomTransportAuthoritySource? joinAuthoritySource,
  TextScaler? textScaler,
  bool disableAnimations = false,
  List<Override> extraOverrides = const <Override>[],
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final studioRepository = repository ?? _FakeStudioRepository();
  final renderedPayload =
      studioRepository.entryViewPayload ?? payload ?? _entryView();
  final joinGatheringId =
      renderedPayload.liveState.gatheringId ?? 'gathering-1';
  final joinTransport = LiveClassroomTransportController(
    classroomId: 'classroom-1',
    authoritySource: joinAuthoritySource ?? _TeacherJoinTestAuthoritySource(),
    roomBoundary: _FakeLiveClassroomRoomBoundary(),
    enabled: true,
    timerFactory: (duration, callback) => _TeacherJoinTestTimer(),
  );
  addTearDown(joinTransport.disposeTransport);
  final joinController = LiveClassroomJoinController(
    gatheringId: joinGatheringId,
    runtimeController: _TeacherJoinTestRuntimeController(joinTransport),
    transportController: joinTransport,
  );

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
          LiveBackgroundPreflightTestRepository(),
        ),
        appConfigProvider.overrideWithValue(
          const AppConfig(
            apiBaseUrl: 'http://localhost:8080',
            subscriptionsEnabled: true,
          ),
        ),
        appRenderInputsProvider.overrideWith(
          (ref) async => _testAppRenderInputs,
        ),
        brandLogoRenderInputProvider.overrideWith(
          (ref) async => _testAppRenderInputs.brand.logo,
        ),
        uiBackgroundRenderInputProvider.overrideWith(
          (ref, key) async =>
              _testAppRenderInputs.ui.backgrounds.defaultBackground,
        ),
        studioRepositoryProvider.overrideWithValue(studioRepository),
        liveClassroomTransportRoomBoundaryFactoryProvider.overrideWithValue(
          () => _FakeLiveClassroomRoomBoundary(),
        ),
        teacherLiveDevicePreparationControllerProvider.overrideWithValue(
          deviceController ?? _FakeTeacherLiveDevicePreparationController(),
        ),
        classroomEntryViewProvider.overrideWith(
          (ref, classroomId) async =>
              studioRepository.entryViewPayload ?? payload ?? _entryView(),
        ),
        liveClassroomTeacherJoinControllerProvider((
          classroomId: 'classroom-1',
          gatheringId: joinGatheringId,
        )).overrideWith((ref) => joinController),
        ...extraOverrides,
      ],
      child: MaterialApp(
        builder: textScaler == null && !disableAnimations
            ? null
            : (context, child) {
                final media = MediaQuery.of(context);
                return MediaQuery(
                  data: media.copyWith(
                    textScaler: textScaler ?? media.textScaler,
                    disableAnimations:
                        disableAnimations || media.disableAnimations,
                  ),
                  child: child!,
                );
              },
        home: const TeacherClassroomPage(classroomId: 'classroom-1'),
      ),
    ),
  );
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 1));
  _drainNetworkImageExceptions(tester);
  if (joinLive && _teacherAutoJoinApplies(renderedPayload)) {
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 250));
    _drainNetworkImageExceptions(tester);
    final scrollView = find.byType(SingleChildScrollView);
    if (scrollView.evaluate().isNotEmpty) {
      await tester.drag(scrollView.first, const Offset(0, 10000));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 250));
      _drainNetworkImageExceptions(tester);
    }
  }
}

bool _teacherAutoJoinApplies(ClassroomEntryViewPayload payload) {
  return payload.liveState.gatheringId != null &&
      const {'opening', 'live', 'ending'}.contains(payload.liveState.state);
}

Future<void> _pumpTeacherClassroomFuture(
  WidgetTester tester, {
  required Future<ClassroomEntryViewPayload> future,
  TeacherLiveDevicePreparationController? deviceController,
  Size size = const Size(900, 900),
}) async {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);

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
          LiveBackgroundPreflightTestRepository(),
        ),
        appConfigProvider.overrideWithValue(
          const AppConfig(
            apiBaseUrl: 'http://localhost:8080',
            subscriptionsEnabled: true,
          ),
        ),
        appRenderInputsProvider.overrideWith(
          (ref) async => _testAppRenderInputs,
        ),
        brandLogoRenderInputProvider.overrideWith(
          (ref) async => _testAppRenderInputs.brand.logo,
        ),
        uiBackgroundRenderInputProvider.overrideWith(
          (ref, key) async =>
              _testAppRenderInputs.ui.backgrounds.defaultBackground,
        ),
        studioRepositoryProvider.overrideWithValue(_FakeStudioRepository()),
        liveClassroomTransportRoomBoundaryFactoryProvider.overrideWithValue(
          () => _FakeLiveClassroomRoomBoundary(),
        ),
        teacherLiveDevicePreparationControllerProvider.overrideWithValue(
          deviceController ?? _FakeTeacherLiveDevicePreparationController(),
        ),
        classroomEntryViewProvider.overrideWith((ref, classroomId) => future),
      ],
      child: const MaterialApp(
        home: TeacherClassroomPage(classroomId: 'classroom-1'),
      ),
    ),
  );
  await tester.pump();
  _drainNetworkImageExceptions(tester);
}

ClassroomEntryViewPayload _entryView({
  ClassroomTeacherBoard? teacherBoard,
  ClassroomNextGathering? nextGathering,
  ClassroomLiveState? liveState,
  ClassroomCourseMaterial? courseMaterial,
  ClassroomWaitingRoom? waitingRoom,
  ClassroomRecording? recording,
  ClassroomRoomOccupancy? roomOccupancy,
  String? joinGatheringId,
  ClassroomLiveConversationAuthoring? liveConversationAuthoring,
  ClassroomLiveConversationModeration? liveConversationModeration,
}) {
  final resolvedLiveState =
      liveState ?? const ClassroomLiveState(state: 'unavailable');
  return ClassroomEntryViewPayload(
    classroomId: 'classroom-1',
    courseGroupId: 'course-family-1',
    classroomIdentity: const ClassroomIdentity(courseFamilyName: 'Meditation'),
    authorizedCourses: const [
      ClassroomAuthorizedCourse(
        courseId: 'course-1',
        slug: 'course-one',
        title: 'Course One',
        groupPosition: 1,
        progressionLabel: 'Introduktion',
        entry: ClassroomAuthorizedCourseEntry(
          cover: null,
          lessonTitle: 'Lesson One',
          lessonLabel: 'Introduktion',
          cta: ClassroomAuthorizedCourseEntryCta(
            type: 'open_course_entry',
            label: 'Fortsätt',
            enabled: true,
            reasonCode: null,
            reasonText: null,
            action: ClassroomAuthorizedCourseEntryCtaAction(
              type: 'open_course_entry',
              route: '/course/course-one',
              courseId: 'course-1',
              courseSlug: 'course-one',
            ),
          ),
        ),
        accessSource: 'course_access',
      ),
    ],
    teacherBoard:
        teacherBoard ??
        const ClassroomTeacherBoard(
          state: 'published',
          visibility: 'visible',
          reasonCode: 'teacher_board_published',
          message: 'Current guidance',
          effectiveVersion: 2,
          publishedAt: '2026-07-02T10:00:00Z',
        ),
    nextGathering:
        nextGathering ??
        const ClassroomNextGathering(
          state: 'unavailable',
          startsAt: null,
          endsAt: null,
        ),
    conversation: const ClassroomConversationSummary(
      state: 'active',
      unreadCount: 0,
      pinnedCount: 0,
    ),
    liveConversationAuthoring:
        liveConversationAuthoring ??
        const ClassroomLiveConversationAuthoring(
          state: 'available',
          reasonCode: 'authoring_available',
          authoritySource: 'classroom_access_authority',
        ),
    liveConversationModeration:
        liveConversationModeration ??
        const ClassroomLiveConversationModeration(
          state: 'unavailable',
          reasonCode: 'subject_does_not_own_parent_gathering',
          authoritySource: 'gathering_teacher_ownership',
        ),
    courseMaterial:
        courseMaterial ??
        const ClassroomCourseMaterial(
          state: 'empty',
          visibility: 'visible',
          reasonCode: 'course_material_empty',
          items: [],
          unreadCount: 0,
        ),
    liveState: resolvedLiveState,
    timelyArea: const ClassroomTimelyArea(
      visibility: 'hidden',
      reasonCode: 'timely_area.no_current_event',
      event: null,
    ),
    roomOccupancy: roomOccupancy,
    waitingRoom: waitingRoom ?? _waitingRoom(),
    recording:
        recording ??
        const ClassroomRecording(
          state: 'unavailable',
          visibility: 'visible',
          reasonCode: 'classroom.recording.unavailable',
        ),
    replay: const ClassroomReplay(
      state: 'unavailable',
      visibility: 'visible',
      reasonCode: 'classroom.replay.unavailable',
      items: [],
      pendingCount: 0,
    ),
    joinPresence: null,
    cta: const ClassroomEntryCta.unavailable(),
  );
}

ClassroomNextGathering _scheduledGathering({
  String gatheringId = 'gathering-1',
  String title = 'Kvällens samling',
  String description = 'Vi samlas kring veckans tema.',
  String startsAt = '2026-07-02T17:00:00Z',
  String endsAt = '2026-07-02T18:00:00Z',
}) {
  return ClassroomNextGathering(
    state: 'scheduled',
    gatheringId: gatheringId,
    title: title,
    description: description,
    startsAt: startsAt,
    endsAt: endsAt,
  );
}

ClassroomWaitingRoom _waitingRoom({
  String state = 'waiting',
  int expectedCount = 2,
  int joinedCount = 0,
  int readyCount = 0,
  int waitingCount = 0,
  int pendingCount = 2,
}) {
  return ClassroomWaitingRoom(
    state: state,
    visibility: 'visible',
    reasonCode: 'classroom.waiting_room.$state',
    label: state == 'ready'
        ? 'Klassrummet är redo'
        : state == 'unavailable'
        ? 'Väntrummet är inte tillgängligt'
        : 'Väntrummet väntar',
    summary: 'Klassrummet väntar på att alla delar ska bli redo.',
    teacher: const ClassroomWaitingRoomReadinessItem(
      state: 'ready',
      reasonCode: 'classroom.waiting_room.teacher.ready',
      label: 'Läraren är redo',
      detail: 'Läraråtkomsten är bekräftad av klassrummet.',
    ),
    gathering: const ClassroomWaitingRoomReadinessItem(
      state: 'ready',
      reasonCode: 'classroom.waiting_room.gathering.ready',
      label: 'Samlingen är vald',
      detail: 'Nästa samling är förberedd för klassrummet.',
    ),
    live: const ClassroomWaitingRoomReadinessItem(
      state: 'ready',
      reasonCode: 'classroom.waiting_room.live.ready',
      label: 'Live är redo',
      detail: 'Klassrummet tillåter nästa live-steg.',
    ),
    participants: ClassroomWaitingRoomParticipantReadiness(
      state: state == 'unavailable'
          ? 'unavailable'
          : state == 'ready'
          ? 'ready'
          : 'waiting',
      reasonCode: state == 'unavailable'
          ? 'classroom.waiting_room.participants.unavailable'
          : state == 'ready'
          ? 'classroom.waiting_room.participants.ready'
          : 'classroom.waiting_room.participants.waiting',
      label: state == 'unavailable'
          ? 'Deltagarberedskap saknas'
          : '$expectedCount elever inväntas',
      detail: 'Deltagarberedskap är klassrumsägd.',
      expectedCount: expectedCount,
      joinedCount: joinedCount,
      readyCount: readyCount,
      waitingCount: waitingCount,
      pendingCount: pendingCount,
    ),
  );
}

class _FakeTeacherLiveDevicePreparationController
    implements TeacherLiveDevicePreparationController {
  _FakeTeacherLiveDevicePreparationController({this.startGate});

  final Future<void>? startGate;
  int startCalls = 0;
  int cameraChanges = 0;
  int microphoneChanges = 0;
  int speakerChanges = 0;
  int cameraToggleChanges = 0;
  int microphoneToggleChanges = 0;
  bool cameraEnabled = true;
  bool microphoneMuted = false;
  bool previewStarted = false;
  String selectedCameraId = 'camera-built-in';
  String selectedMicrophoneId = 'mic-built-in';
  String selectedSpeakerId = 'speaker-computer';

  final cameras = const [
    TeacherLiveDevice(
      id: 'camera-built-in',
      label: 'Inbyggd kamera',
      kind: TeacherLiveDeviceKind.camera,
    ),
    TeacherLiveDevice(
      id: 'camera-side',
      label: 'Sidokamera',
      kind: TeacherLiveDeviceKind.camera,
    ),
  ];

  final microphones = const [
    TeacherLiveDevice(
      id: 'mic-built-in',
      label: 'Inbyggd mikrofon',
      kind: TeacherLiveDeviceKind.microphone,
    ),
    TeacherLiveDevice(
      id: 'mic-desk',
      label: 'Bordsmikrofon',
      kind: TeacherLiveDeviceKind.microphone,
    ),
  ];

  final speakers = const [
    TeacherLiveDevice(
      id: 'speaker-computer',
      label: 'Datorhögtalare',
      kind: TeacherLiveDeviceKind.speaker,
    ),
    TeacherLiveDevice(
      id: 'speaker-headphones',
      label: 'Hörlurar',
      kind: TeacherLiveDeviceKind.speaker,
    ),
  ];

  @override
  Future<TeacherLiveDevicePreparationSnapshot> start() async {
    startCalls += 1;
    final gate = startGate;
    if (gate != null) {
      await gate;
    }
    previewStarted = true;
    return _snapshot();
  }

  @override
  Future<TeacherLiveDevicePreparationSnapshot> selectCamera(
    String deviceId,
  ) async {
    selectedCameraId = deviceId;
    cameraEnabled = true;
    cameraChanges += 1;
    return _snapshot();
  }

  @override
  Future<TeacherLiveDevicePreparationSnapshot> selectMicrophone(
    String deviceId,
  ) async {
    selectedMicrophoneId = deviceId;
    microphoneChanges += 1;
    return _snapshot();
  }

  @override
  Future<TeacherLiveDevicePreparationSnapshot> selectSpeaker(
    String deviceId,
  ) async {
    selectedSpeakerId = deviceId;
    speakerChanges += 1;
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
    microphoneToggleChanges += 1;
    return _snapshot();
  }

  @override
  Future<void> dispose() async {}

  TeacherLiveDevicePreparationSnapshot _snapshot() {
    return TeacherLiveDevicePreparationSnapshot(
      cameras: cameras,
      microphones: microphones,
      speakers: speakers,
      selectedCameraId: selectedCameraId,
      selectedMicrophoneId: selectedMicrophoneId,
      selectedSpeakerId: selectedSpeakerId,
      cameraEnabled: cameraEnabled,
      microphoneMuted: microphoneMuted,
      previewActive: cameraEnabled,
    );
  }
}

class _FakeStudioRepository extends StudioRepository {
  _FakeStudioRepository({
    ClassroomTeacherBoard? publishedBoard,
    StudioClassroomRecordingControlResult? recordingResult,
    StudioCourseMaterialTeacherProjection? teacherCourseMaterial,
    StudioReplayTeacherProjection? teacherReplayPublication,
    BookingCalendarProjection? bookingCalendarProjection,
    StudioGatheringAudienceOptions? gatheringAudienceOptions,
    ClassroomConversationProjection? teacherConversation,
    this.publishError,
    this.removeError,
    this.removeCompleter,
  }) : publishedBoard =
           publishedBoard ??
           const ClassroomTeacherBoard(
             state: 'published',
             visibility: 'visible',
             reasonCode: 'teacher_board_published',
             message: 'Published guidance',
             effectiveVersion: 3,
             publishedAt: '2026-07-02T11:00:00Z',
           ),
       removedBoard = const ClassroomTeacherBoard(
         state: 'empty',
         visibility: 'visible',
         reasonCode: 'teacher_board_empty',
         message: null,
         effectiveVersion: null,
         publishedAt: null,
       ),
       recordingResult =
           recordingResult ??
           _recordingResult(
             status: 'available',
             allowedActions: const ['start_recording'],
           ),
       teacherCourseMaterial =
           teacherCourseMaterial ??
           const StudioCourseMaterialTeacherProjection(
             state: 'available',
             reasonCode: 'course_material_teacher_available',
             items: [
               StudioCourseMaterialTeacherItem(
                 materialId: 'material-1',
                 versionId: 'version-1',
                 title: 'Current handout',
                 description: 'A quiet practice sheet.',
                 groupLabel: 'Week 1',
                 displayOrder: 1,
                 visibility: 'visible',
                 materialStatus: 'active',
                 mediaType: 'document',
                 effectiveVersion: 1,
                 publishedAt: '2026-07-02T11:00:00Z',
               ),
             ],
           ),
       teacherReplayPublication =
           teacherReplayPublication ??
           const StudioReplayTeacherProjection(
             state: 'pending',
             reasonCode: 'classroom.replay.pending',
             items: [
               StudioReplayTeacherItem(
                 replayId: null,
                 recordingArtifactId: 'artifact-1',
                 title: 'Practice gathering',
                 description: 'Return here after the live moment.',
                 displayOrder: 1,
                 publicationStatus: 'pending',
                 mediaType: 'video',
                 publishedAt: null,
                 canPublish: true,
                 canRemove: true,
                 awaitingTeacherPublish: false,
               ),
               StudioReplayTeacherItem(
                 replayId: 'replay-1',
                 recordingArtifactId: 'artifact-2',
                 title: 'Older gathering',
                 description: null,
                 displayOrder: 2,
                 publicationStatus: 'hidden',
                 mediaType: 'audio',
                 publishedAt: '2026-07-02T11:00:00Z',
                 canPublish: true,
                 canRemove: true,
                 awaitingTeacherPublish: true,
               ),
             ],
           ),
       bookingCalendarProjection =
           bookingCalendarProjection ?? _bookingCalendarProjection(),
       gatheringAudienceOptions =
           gatheringAudienceOptions ?? _gatheringAudienceOptions(),
       teacherConversation =
           teacherConversation ?? _teacherConversationProjection(),
       super(
         client: ApiClient(
           baseUrl: 'https://api.test',
           tokenStorage: const _FakeTokenStorage(),
         ),
       );

  ClassroomTeacherBoard publishedBoard;
  ClassroomTeacherBoard removedBoard;
  StudioClassroomRecordingControlResult recordingResult;
  final List<Future<StudioClassroomRecordingControlResult>>
  recordingStatusResponses = <Future<StudioClassroomRecordingControlResult>>[];
  StudioCourseMaterialTeacherProjection teacherCourseMaterial;
  StudioReplayTeacherProjection teacherReplayPublication;
  BookingCalendarProjection bookingCalendarProjection;
  StudioGatheringAudienceOptions gatheringAudienceOptions;
  ClassroomConversationProjection teacherConversation;
  ClassroomEntryViewPayload? entryViewPayload;
  Object? publishError;
  Object? removeError;
  Object? startLiveError;
  Object? endLiveError;
  Object? publishReplayError;
  Object? fetchTeacherReplaysError;
  Completer<ClassroomTeacherBoard>? removeCompleter;
  Completer<StudioClassroomLiveLifecycleResult>? startLiveCompleter;
  Completer<StudioClassroomLiveLifecycleResult>? endLiveCompleter;
  Completer<StudioClassroomRecordingControlResult>? startRecordingCompleter;
  int publishTeacherBoardCalls = 0;
  int removeTeacherBoardCalls = 0;
  int fetchTeacherCourseMaterialCalls = 0;
  int publishCourseMaterialCalls = 0;
  int updateCourseMaterialCalls = 0;
  int hideCourseMaterialCalls = 0;
  int archiveCourseMaterialCalls = 0;
  int fetchTeacherReplayCalls = 0;
  int fetchTeacherReplayPreparationCalls = 0;
  StudioTeacherReplayPreparation? teacherReplayPreparation;
  Object? fetchTeacherReplayPreparationError;
  int fetchBookingCalendarProjectionCalls = 0;
  int fetchGatheringAudienceOptionsCalls = 0;
  int publishReplayCalls = 0;
  int removeReplayCalls = 0;
  int fetchTeacherConversationCalls = 0;
  int postTeacherConversationCalls = 0;
  int pinTeacherConversationCalls = 0;
  int unpinTeacherConversationCalls = 0;
  int createGatheringCalls = 0;
  int updateGatheringCalls = 0;
  int cancelGatheringCalls = 0;
  int startLiveCalls = 0;
  int endLiveCalls = 0;
  int abortLiveCalls = 0;
  int fetchRecordingStatusCalls = 0;
  int startRecordingCalls = 0;
  int stopRecordingCalls = 0;
  int retryRecordingCalls = 0;
  int withdrawRecordingCalls = 0;
  String? lastClassroomId;
  String? lastMessage;
  String? lastVisibility;
  String? lastRemoveClassroomId;
  String? lastCourseMaterialClassroomId;
  String? lastCourseMaterialId;
  String? lastCourseMaterialTitle;
  String? lastCourseMaterialMediaAssetId;
  String? lastReplayClassroomId;
  String? lastBookingCalendarViewMode;
  DateTime? lastBookingCalendarRangeStartAt;
  DateTime? lastBookingCalendarRangeEndAt;
  String? lastReplayId;
  String? lastRecordingArtifactId;
  String? lastReplayTitle;
  String? lastTeacherConversationClassroomId;
  String? lastTeacherConversationMessageId;
  String? lastTeacherConversationMessageBody;
  String? lastGatheringClassroomId;
  String? lastGatheringId;
  String? lastGatheringTitle;
  String? lastGatheringDescription;
  int? lastGatheringDurationMinutes;
  StudioGatheringAudienceDefinition? lastGatheringAudience;
  StudioGatheringAudienceSelection? lastGatheringAudienceSelection;
  StudioGatheringAudiencePreview? lastGatheringAudienceConfirmation;
  StudioGatheringAudienceStaleException? updateGatheringStaleOnce;
  StudioGatheringAudienceSelection? lastPreviewedAudienceSelection;
  int previewGatheringAudienceCalls = 0;
  StudioGatheringAudiencePreview gatheringAudiencePreview =
      _gatheringAudiencePreview();
  Object? previewGatheringAudienceError;
  String? lastGatheringCancelReason;
  String? lastLiveClassroomId;
  String? lastLiveGatheringId;
  String? lastLiveReasonCode;
  String? lastRecordingClassroomId;
  String? lastRecordingGatheringId;
  String? lastRecordingReasonCode;

  @override
  Future<ClassroomTeacherBoard> publishTeacherBoard({
    required String classroomId,
    required String message,
    String visibility = 'visible',
  }) async {
    publishTeacherBoardCalls += 1;
    lastClassroomId = classroomId;
    lastMessage = message;
    lastVisibility = visibility;
    final error = publishError;
    if (error != null) {
      throw error;
    }
    entryViewPayload = _entryView(teacherBoard: publishedBoard);
    return publishedBoard;
  }

  @override
  Future<ClassroomTeacherBoard> removeTeacherBoard({
    required String classroomId,
  }) async {
    removeTeacherBoardCalls += 1;
    lastRemoveClassroomId = classroomId;
    final error = removeError;
    if (error != null) {
      throw error;
    }
    final completer = removeCompleter;
    if (completer != null) {
      final board = await completer.future;
      entryViewPayload = _entryView(teacherBoard: board);
      return board;
    }
    entryViewPayload = _entryView(teacherBoard: removedBoard);
    return removedBoard;
  }

  @override
  Future<StudioCourseMaterialTeacherProjection> fetchTeacherCourseMaterial({
    required String classroomId,
  }) async {
    fetchTeacherCourseMaterialCalls += 1;
    lastCourseMaterialClassroomId = classroomId;
    return teacherCourseMaterial;
  }

  @override
  Future<ClassroomCourseMaterial> publishCourseMaterial({
    required String classroomId,
    String? materialId,
    required String title,
    String? description,
    String? groupLabel,
    required int displayOrder,
    String visibility = 'visible',
    required String mediaAssetId,
  }) async {
    publishCourseMaterialCalls += 1;
    lastCourseMaterialClassroomId = classroomId;
    lastCourseMaterialId = materialId;
    lastCourseMaterialTitle = title;
    lastCourseMaterialMediaAssetId = mediaAssetId;
    return const ClassroomCourseMaterial(
      state: 'available',
      visibility: 'visible',
      reasonCode: 'course_material_available',
      items: [],
      unreadCount: 0,
    );
  }

  @override
  Future<StudioCourseMaterialTeacherProjection> updateCourseMaterial({
    required String classroomId,
    required String materialId,
    required String title,
    String? description,
    String? groupLabel,
    required int displayOrder,
    String visibility = 'visible',
  }) async {
    updateCourseMaterialCalls += 1;
    lastCourseMaterialClassroomId = classroomId;
    lastCourseMaterialId = materialId;
    lastCourseMaterialTitle = title;
    teacherCourseMaterial = StudioCourseMaterialTeacherProjection(
      state: 'available',
      reasonCode: 'course_material_teacher_available',
      items: [
        StudioCourseMaterialTeacherItem(
          materialId: materialId,
          versionId: 'version-2',
          title: title,
          description: description,
          groupLabel: groupLabel,
          displayOrder: displayOrder,
          visibility: visibility,
          materialStatus: 'active',
          mediaType: 'document',
          effectiveVersion: 2,
          publishedAt: '2026-07-02T12:00:00Z',
        ),
      ],
    );
    return teacherCourseMaterial;
  }

  @override
  Future<StudioCourseMaterialTeacherProjection> hideCourseMaterial({
    required String classroomId,
    required String materialId,
  }) async {
    hideCourseMaterialCalls += 1;
    lastCourseMaterialClassroomId = classroomId;
    lastCourseMaterialId = materialId;
    return teacherCourseMaterial;
  }

  @override
  Future<StudioCourseMaterialTeacherProjection> archiveCourseMaterial({
    required String classroomId,
    required String materialId,
  }) async {
    archiveCourseMaterialCalls += 1;
    lastCourseMaterialClassroomId = classroomId;
    lastCourseMaterialId = materialId;
    return teacherCourseMaterial;
  }

  @override
  Future<StudioTeacherReplayPreparation> fetchTeacherReplayPreparation({
    required String classroomId,
    required String gatheringId,
  }) async {
    fetchTeacherReplayPreparationCalls += 1;
    final failure = fetchTeacherReplayPreparationError;
    if (failure != null) {
      throw failure;
    }
    return teacherReplayPreparation ??
        const StudioTeacherReplayPreparation(
          state: 'silent',
          reasonCode: 'classroom.replay.preparation.recording_speaks',
        );
  }

  @override
  Future<StudioReplayTeacherProjection> fetchTeacherReplays({
    required String classroomId,
  }) async {
    fetchTeacherReplayCalls += 1;
    lastReplayClassroomId = classroomId;
    final failure = fetchTeacherReplaysError;
    if (failure != null) {
      throw failure;
    }
    return teacherReplayPublication;
  }

  @override
  Future<BookingCalendarProjection> fetchBookingCalendarProjection({
    required String viewMode,
    required DateTime rangeStartAt,
    required DateTime rangeEndAt,
  }) async {
    fetchBookingCalendarProjectionCalls += 1;
    lastBookingCalendarViewMode = viewMode;
    lastBookingCalendarRangeStartAt = rangeStartAt;
    lastBookingCalendarRangeEndAt = rangeEndAt;
    return bookingCalendarProjection;
  }

  @override
  Future<StudioGatheringAudienceOptions> fetchGatheringAudienceOptions({
    required String classroomId,
  }) async {
    fetchGatheringAudienceOptionsCalls += 1;
    lastGatheringClassroomId = classroomId;
    return gatheringAudienceOptions;
  }

  @override
  Future<StudioReplayTeacherProjection> publishReplay({
    required String classroomId,
    required String replayId,
  }) async {
    publishReplayCalls += 1;
    lastReplayClassroomId = classroomId;
    lastReplayId = replayId;
    final refusal = publishReplayError;
    if (refusal != null) {
      throw refusal;
    }
    teacherReplayPublication = StudioReplayTeacherProjection(
      state: 'published',
      reasonCode: 'classroom.replay.published',
      items: [
        StudioReplayTeacherItem(
          replayId: replayId,
          recordingArtifactId: 'artifact-2',
          title: 'Older gathering',
          description: null,
          displayOrder: 2,
          publicationStatus: 'published',
          mediaType: 'audio',
          publishedAt: '2026-07-02T12:00:00Z',
          canPublish: false,
          canRemove: true,
          awaitingTeacherPublish: false,
        ),
      ],
    );
    return teacherReplayPublication;
  }

  @override
  Future<StudioReplayTeacherProjection> removeReplay({
    required String classroomId,
    required String replayId,
  }) async {
    removeReplayCalls += 1;
    lastReplayClassroomId = classroomId;
    lastReplayId = replayId;
    return teacherReplayPublication;
  }

  @override
  Future<ClassroomConversationProjection> fetchTeacherConversation({
    required String classroomId,
  }) async {
    fetchTeacherConversationCalls += 1;
    lastTeacherConversationClassroomId = classroomId;
    return teacherConversation;
  }

  @override
  Future<ClassroomConversationProjection> postTeacherConversationMessage({
    required String classroomId,
    required String messageBody,
  }) async {
    postTeacherConversationCalls += 1;
    lastTeacherConversationClassroomId = classroomId;
    lastTeacherConversationMessageBody = messageBody;
    final nextMessage = ClassroomConversationMessage(
      messageId: 'message-${teacherConversation.messages.length + 1}',
      threadId: 'thread-1',
      messageSequence: teacherConversation.messages.length + 1,
      authorSubjectId: 'teacher-1',
      authorState: 'active',
      lifecycleStatus: 'accepted',
      visibility: 'visible',
      messageBody: messageBody,
      pinned: false,
      createdAt: '2026-07-02T12:00:00Z',
      updatedAt: '2026-07-02T12:00:00Z',
    );
    teacherConversation = _teacherConversationProjection(
      messages: [...teacherConversation.messages, nextMessage],
      pinnedMessages: teacherConversation.pinnedMessages,
    );
    return teacherConversation;
  }

  @override
  Future<ClassroomConversationProjection> pinTeacherConversationMessage({
    required String classroomId,
    required String messageId,
  }) async {
    pinTeacherConversationCalls += 1;
    lastTeacherConversationClassroomId = classroomId;
    lastTeacherConversationMessageId = messageId;
    final messages = _conversationMessagesWithPinned(
      teacherConversation.messages,
      messageId,
      pinned: true,
    );
    teacherConversation = _teacherConversationProjection(
      messages: messages,
      pinnedMessages: messages
          .where((message) => message.pinned)
          .toList(growable: false),
    );
    return teacherConversation;
  }

  @override
  Future<ClassroomConversationProjection> unpinTeacherConversationMessage({
    required String classroomId,
    required String messageId,
  }) async {
    unpinTeacherConversationCalls += 1;
    lastTeacherConversationClassroomId = classroomId;
    lastTeacherConversationMessageId = messageId;
    final messages = _conversationMessagesWithPinned(
      teacherConversation.messages,
      messageId,
      pinned: false,
    );
    teacherConversation = _teacherConversationProjection(
      messages: messages,
      pinnedMessages: messages
          .where((message) => message.pinned)
          .toList(growable: false),
    );
    return teacherConversation;
  }

  @override
  Future<StudioGatheringAudiencePreview> previewGatheringAudience({
    required String classroomId,
    StudioGatheringAudienceDefinition? audience,
    StudioGatheringAudienceSelection? audienceSelection,
  }) async {
    previewGatheringAudienceCalls += 1;
    lastPreviewedAudienceSelection = audienceSelection;
    final error = previewGatheringAudienceError;
    if (error != null) {
      throw error;
    }
    return gatheringAudiencePreview;
  }

  @override
  Future<StudioClassroomGatheringMutationResult> createGathering({
    required String classroomId,
    required String title,
    String? description,
    required DateTime startsAt,
    required int durationMinutes,
    StudioGatheringAudienceDefinition? audience,
    StudioGatheringAudienceSelection? audienceSelection,
    required StudioGatheringAudiencePreview audienceConfirmation,
  }) async {
    createGatheringCalls += 1;
    lastGatheringClassroomId = classroomId;
    lastGatheringTitle = title;
    lastGatheringDescription = description;
    lastGatheringDurationMinutes = durationMinutes;
    lastGatheringAudience = audience;
    lastGatheringAudienceSelection = audienceSelection;
    lastGatheringAudienceConfirmation = audienceConfirmation;
    return _gatheringResult(
      classroomId: classroomId,
      gatheringId: 'created-gathering',
      title: title,
      description: description,
      startsAt: startsAt,
      durationMinutes: durationMinutes,
    );
  }

  @override
  Future<StudioClassroomGatheringMutationResult> updateGathering({
    required String classroomId,
    required String gatheringId,
    required String title,
    String? description,
    required DateTime startsAt,
    required int durationMinutes,
    StudioGatheringAudienceDefinition? audience,
    StudioGatheringAudienceSelection? audienceSelection,
    required StudioGatheringAudiencePreview audienceConfirmation,
  }) async {
    updateGatheringCalls += 1;
    lastGatheringClassroomId = classroomId;
    lastGatheringId = gatheringId;
    lastGatheringTitle = title;
    lastGatheringDescription = description;
    lastGatheringDurationMinutes = durationMinutes;
    lastGatheringAudience = audience;
    lastGatheringAudienceSelection = audienceSelection;
    lastGatheringAudienceConfirmation = audienceConfirmation;
    final stale = updateGatheringStaleOnce;
    if (stale != null) {
      updateGatheringStaleOnce = null;
      throw stale;
    }
    return _gatheringResult(
      classroomId: classroomId,
      gatheringId: gatheringId,
      title: title,
      description: description,
      startsAt: startsAt,
      durationMinutes: durationMinutes,
    );
  }

  @override
  Future<StudioClassroomGatheringMutationResult> cancelGathering({
    required String classroomId,
    required String gatheringId,
    String? reasonCode,
  }) async {
    cancelGatheringCalls += 1;
    lastGatheringClassroomId = classroomId;
    lastGatheringId = gatheringId;
    lastGatheringCancelReason = reasonCode;
    return _gatheringResult(
      classroomId: classroomId,
      gatheringId: gatheringId,
      title: 'Inställd samling',
      description: null,
      startsAt: DateTime.utc(2026, 7, 2, 17),
      durationMinutes: 60,
      status: 'cancelled',
    );
  }

  @override
  Future<StudioClassroomLiveLifecycleResult> startLive({
    required String classroomId,
    required String gatheringId,
    String? requestId,
    String? reasonCode,
  }) async {
    startLiveCalls += 1;
    lastLiveClassroomId = classroomId;
    lastLiveGatheringId = gatheringId;
    lastLiveReasonCode = reasonCode;
    final error = startLiveError;
    if (error != null) {
      throw error;
    }
    final completer = startLiveCompleter;
    if (completer != null) {
      return completer.future;
    }
    return _liveResult(
      state: 'live',
      gatheringId: gatheringId,
      allowedActions: const ['end_live'],
    );
  }

  @override
  Future<StudioClassroomLiveLifecycleResult> endLive({
    required String classroomId,
    required String gatheringId,
    String? requestId,
    String? reasonCode,
  }) async {
    endLiveCalls += 1;
    lastLiveClassroomId = classroomId;
    lastLiveGatheringId = gatheringId;
    lastLiveReasonCode = reasonCode;
    final error = endLiveError;
    if (error != null) {
      throw error;
    }
    final completer = endLiveCompleter;
    if (completer != null) {
      return completer.future;
    }
    return _liveResult(state: 'ended', gatheringId: gatheringId);
  }

  @override
  Future<StudioClassroomLiveLifecycleResult> abortLive({
    required String classroomId,
    required String gatheringId,
    String? requestId,
    String? reasonCode,
  }) async {
    abortLiveCalls += 1;
    lastLiveClassroomId = classroomId;
    lastLiveGatheringId = gatheringId;
    lastLiveReasonCode = reasonCode;
    return _liveResult(state: 'cancelled', gatheringId: gatheringId);
  }

  @override
  Future<StudioClassroomRecordingControlResult> fetchRecordingControlStatus({
    required String classroomId,
    required String gatheringId,
  }) {
    fetchRecordingStatusCalls += 1;
    lastRecordingClassroomId = classroomId;
    lastRecordingGatheringId = gatheringId;
    if (recordingStatusResponses.isNotEmpty) {
      return recordingStatusResponses.removeAt(0);
    }
    return Future<StudioClassroomRecordingControlResult>.value(recordingResult);
  }

  @override
  Future<StudioClassroomRecordingControlResult> startRecording({
    required String classroomId,
    required String gatheringId,
    String? requestId,
    String? reasonCode,
  }) async {
    startRecordingCalls += 1;
    lastRecordingClassroomId = classroomId;
    lastRecordingGatheringId = gatheringId;
    lastRecordingReasonCode = reasonCode;
    final completer = startRecordingCompleter;
    if (completer != null) {
      recordingResult = await completer.future;
      return recordingResult;
    }
    recordingResult = _recordingResult(
      status: 'starting',
      allowedActions: const ['withdraw_recording'],
    );
    return recordingResult;
  }

  @override
  Future<StudioClassroomRecordingControlResult> stopRecording({
    required String classroomId,
    required String gatheringId,
    String? requestId,
    String? reasonCode,
  }) async {
    stopRecordingCalls += 1;
    lastRecordingClassroomId = classroomId;
    lastRecordingGatheringId = gatheringId;
    lastRecordingReasonCode = reasonCode;
    recordingResult = _recordingResult(
      status: 'stopping',
      allowedActions: const [],
    );
    return recordingResult;
  }

  @override
  Future<StudioClassroomRecordingControlResult> retryRecording({
    required String classroomId,
    required String gatheringId,
    String? requestId,
    String? reasonCode,
  }) async {
    retryRecordingCalls += 1;
    lastRecordingClassroomId = classroomId;
    lastRecordingGatheringId = gatheringId;
    lastRecordingReasonCode = reasonCode;
    recordingResult = _recordingResult(
      status: 'starting',
      allowedActions: const ['withdraw_recording'],
    );
    return recordingResult;
  }

  @override
  Future<StudioClassroomRecordingControlResult> withdrawRecording({
    required String classroomId,
    required String gatheringId,
    String? requestId,
    String? reasonCode,
  }) async {
    withdrawRecordingCalls += 1;
    lastRecordingClassroomId = classroomId;
    lastRecordingGatheringId = gatheringId;
    lastRecordingReasonCode = reasonCode;
    recordingResult = _recordingResult(
      status: 'cancelled',
      allowedActions: const [],
    );
    return recordingResult;
  }
}

Future<void> _acceptAudienceConfirmation(WidgetTester tester) async {
  final confirm = find.byKey(
    const ValueKey<String>('gathering-audience-confirmation-confirm'),
  );
  if (confirm.evaluate().isEmpty) {
    return;
  }
  await tester.tap(confirm);
  await tester.pumpAndSettle();
}

StudioGatheringAudiencePreview _gatheringAudiencePreview({
  int learnerCount = 31,
  int purchaseSourcedLearnerCount = 0,
  String audienceSource = 'teacher_selection',
  List<StudioGatheringAudiencePreviewClassroom>? classrooms,
  String audienceFingerprint =
      'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa',
}) {
  return StudioGatheringAudiencePreview(
    audienceType: 'specific_classrooms',
    audienceSource: audienceSource,
    classrooms:
        classrooms ??
        const [
          StudioGatheringAudiencePreviewClassroom(
            classroomId: 'classroom-1',
            label: 'Healing steg 1',
            learnerCount: 31,
            purchaseSourcedLearnerCount: 0,
          ),
        ],
    learnerCount: learnerCount,
    purchaseSourcedLearnerCount: purchaseSourcedLearnerCount,
    learnerSubjectIds: const ['learner-1'],
    audienceFingerprint: audienceFingerprint,
  );
}

StudioGatheringAudienceOptions _gatheringAudienceOptions({
  List<StudioGatheringAudienceCourseFamilyOption>? courseFamilies,
  List<StudioGatheringAudienceGroupOption>? audienceGroups,
}) {
  return StudioGatheringAudienceOptions(
    courseFamilies:
        courseFamilies ??
        const [
          StudioGatheringAudienceCourseFamilyOption(
            courseFamilyId: 'course-family-healing',
            label: 'Healing',
            classroomCount: 1,
            learnerCount: 31,
          ),
          StudioGatheringAudienceCourseFamilyOption(
            courseFamilyId: 'course-family-meditation',
            label: 'Meditation',
            classroomCount: 1,
            learnerCount: 26,
          ),
        ],
    audienceGroups:
        audienceGroups ??
        const [
          StudioGatheringAudienceGroupOption(
            audienceType: 'intro_learners',
            label: 'Alla Introkurser',
            criteria: <String, Object?>{},
            classroomCount: 5,
            learnerCount: 103,
          ),
          StudioGatheringAudienceGroupOption(
            audienceType: 'progression_stage',
            label: 'Alla Steg 1',
            criteria: <String, Object?>{
              'stage_code': 'step_1',
              'group_position': 1,
            },
            classroomCount: 5,
            learnerCount: 54,
          ),
          StudioGatheringAudienceGroupOption(
            audienceType: 'progression_stage',
            label: 'Alla Steg 4',
            criteria: <String, Object?>{
              'stage_code': 'step_4',
              'group_position': 4,
            },
            classroomCount: 1,
            learnerCount: 4,
          ),
        ],
  );
}

StudioClassroomGatheringMutationResult _gatheringResult({
  required String classroomId,
  required String gatheringId,
  required String title,
  required String? description,
  required DateTime startsAt,
  required int durationMinutes,
  String status = 'scheduled',
}) {
  return StudioClassroomGatheringMutationResult(
    classroom: StudioClassroom(
      classroomId: classroomId,
      courseGroupId: 'course-family-1',
      courseId: null,
      lessonId: null,
      classroomStatus: 'active',
    ),
    gathering: StudioClassroomGathering(
      gatheringId: gatheringId,
      classroomId: classroomId,
      title: title,
      description: description,
      startsAt: startsAt.toUtc(),
      endsAt: startsAt.toUtc().add(Duration(minutes: durationMinutes)),
      durationMinutes: durationMinutes,
      gatheringStatus: status,
    ),
  );
}

BookingCalendarProjection _bookingCalendarProjection({
  List<BookingCalendarBlock>? bookings,
}) {
  return BookingCalendarProjection(
    viewMode: 'week',
    rangeStartAt: DateTime.utc(2026, 6, 29),
    rangeEndAt: DateTime.utc(2026, 7, 6),
    bookings:
        bookings ??
        [
          _bookingCalendarBlock(
            bookingId: 'booking-1',
            classroomId: 'classroom-1',
            teacherId: 'teacher-1',
            ownership: 'current_teacher',
            scheduledStartAt: DateTime.utc(2026, 7, 2, 17),
          ),
          _bookingCalendarBlock(
            bookingId: 'booking-2',
            classroomId: 'classroom-2',
            teacherId: 'teacher-2',
            ownership: 'other_teacher',
            scheduledStartAt: DateTime.utc(2026, 7, 3, 10),
            awarenessLevel: 'global_teacher_awareness',
          ),
        ],
  );
}

BookingCalendarBlock _bookingCalendarBlock({
  required String bookingId,
  String classroomId = 'classroom-1',
  String teacherId = 'teacher-1',
  String ownership = 'current_teacher',
  required DateTime scheduledStartAt,
  int durationMinutes = 60,
  String bookingStatus = 'scheduled',
  String awarenessLevel = 'normal',
  String? recommendationCode,
  List<String> relatedBookingIds = const [],
}) {
  return BookingCalendarBlock(
    bookingId: bookingId,
    classroomId: classroomId,
    teacherId: teacherId,
    ownership: ownership,
    scheduledStartAt: scheduledStartAt,
    scheduledEndAt: scheduledStartAt.add(Duration(minutes: durationMinutes)),
    durationMinutes: durationMinutes,
    bookingStatus: bookingStatus,
    visibilityLevel: ownership == 'current_teacher'
        ? 'current_teacher_full'
        : 'other_teacher_planning',
    advisory: <String, Object?>{
      'awareness_level': awarenessLevel,
      'reason_code': 'booking_calendar.advisory.$awarenessLevel',
      'recommendation_code': recommendationCode,
      'related_booking_ids': relatedBookingIds,
    },
  );
}

StudioClassroomLiveLifecycleResult _liveResult({
  required String state,
  required String gatheringId,
  List<String> allowedActions = const [],
}) {
  return StudioClassroomLiveLifecycleResult(
    liveState: ClassroomLiveState(
      state: state,
      gatheringId: gatheringId,
      allowedActions: allowedActions,
    ),
    allowedActions: allowedActions,
  );
}

StudioClassroomRecordingControlResult _recordingResult({
  String classroomId = 'classroom-1',
  String gatheringId = 'gathering-1',
  required String status,
  required List<String> allowedActions,
}) {
  return StudioClassroomRecordingControlResult(
    classroomId: classroomId,
    gatheringId: gatheringId,
    recordingStatus: status,
    allowedActions: allowedActions,
    reasonCode: null,
  );
}

ClassroomConversationProjection _teacherConversationProjection({
  List<ClassroomConversationMessage> messages = const [
    ClassroomConversationMessage(
      messageId: 'message-1',
      threadId: 'thread-1',
      messageSequence: 1,
      authorSubjectId: 'learner-1',
      authorState: 'active',
      lifecycleStatus: 'accepted',
      visibility: 'visible',
      messageBody: 'A calm learner question.',
      pinned: false,
      createdAt: '2026-07-02T10:00:00Z',
      updatedAt: '2026-07-02T10:00:00Z',
    ),
    ClassroomConversationMessage(
      messageId: 'message-2',
      threadId: 'thread-1',
      messageSequence: 2,
      authorSubjectId: 'teacher-1',
      authorState: 'active',
      lifecycleStatus: 'accepted',
      visibility: 'visible',
      messageBody: 'Pinned reflection',
      pinned: true,
      createdAt: '2026-07-02T10:30:00Z',
      updatedAt: '2026-07-02T10:30:00Z',
    ),
  ],
  List<ClassroomConversationMessage> pinnedMessages = const [
    ClassroomConversationMessage(
      messageId: 'message-2',
      threadId: 'thread-1',
      messageSequence: 2,
      authorSubjectId: 'teacher-1',
      authorState: 'active',
      lifecycleStatus: 'accepted',
      visibility: 'visible',
      messageBody: 'Pinned reflection',
      pinned: true,
      createdAt: '2026-07-02T10:30:00Z',
      updatedAt: '2026-07-02T10:30:00Z',
    ),
  ],
}) {
  return ClassroomConversationProjection(
    summary: ClassroomConversationProjectionSummary(
      state: messages.isEmpty ? 'empty' : 'active',
      visibility: 'visible',
      reasonCode: messages.isEmpty
          ? 'conversation_empty'
          : 'conversation_active',
      conversationId: 'conversation-1',
      rootThreadId: 'thread-1',
      lifecycleStatus: 'active',
      unreadCount: 0,
      latestMessageSequence: messages.isEmpty
          ? null
          : messages
                .map((message) => message.messageSequence)
                .reduce((value, element) => value > element ? value : element),
      pinnedCount: pinnedMessages.length,
    ),
    messages: messages,
    pinnedMessages: pinnedMessages,
  );
}

List<ClassroomConversationMessage> _conversationMessagesWithPinned(
  List<ClassroomConversationMessage> messages,
  String messageId, {
  required bool pinned,
}) {
  return messages
      .map(
        (message) => message.messageId == messageId
            ? ClassroomConversationMessage(
                messageId: message.messageId,
                threadId: message.threadId,
                messageSequence: message.messageSequence,
                authorSubjectId: message.authorSubjectId,
                authorState: message.authorState,
                lifecycleStatus: message.lifecycleStatus,
                visibility: message.visibility,
                messageBody: message.messageBody,
                pinned: pinned,
                createdAt: message.createdAt,
                updatedAt: message.updatedAt,
              )
            : message,
      )
      .toList(growable: false);
}

final class _FakeLiveClassroomRoomBoundary
    implements
        LiveClassroomTransportRoomBoundary,
        LiveClassroomTeacherPublishRoomBoundary<
          livekit.LocalVideoTrack,
          livekit.LocalAudioTrack
        > {
  final StreamController<LiveClassroomTransportRoomEvent> _events =
      StreamController<LiveClassroomTransportRoomEvent>.broadcast();
  var _videoPublicationCount = 0;
  var _audioPublicationCount = 0;

  @override
  Stream<LiveClassroomTransportRoomEvent> get events => _events.stream;

  @override
  Future<void> connect(LiveClassroomTransportConnectRequest request) async {}

  @override
  Future<void> disconnect() async {}

  @override
  Future<void> dispose() async {
    await _events.close();
  }

  @override
  Future<LiveClassroomPublishedTrack> publishProcessedVideoTrack(
    livekit.LocalVideoTrack track,
  ) async {
    _videoPublicationCount += 1;
    return LiveClassroomPublishedTrack(
      publicationId: 'video-publication-$_videoPublicationCount',
    );
  }

  @override
  Future<LiveClassroomPublishedTrack> publishMicrophoneTrack(
    livekit.LocalAudioTrack track,
  ) async {
    _audioPublicationCount += 1;
    return LiveClassroomPublishedTrack(
      publicationId: 'audio-publication-$_audioPublicationCount',
    );
  }

  @override
  Future<void> unpublishVideoTrack(String publicationId) async {}

  @override
  Future<void> unpublishMicrophoneTrack(String publicationId) async {}

  @override
  Future<void> setPublishedMicrophoneMuted(
    String publicationId, {
    required bool muted,
  }) async {}
}

class _TeacherJoinTestAuthoritySource
    implements LiveClassroomTransportAuthoritySource {
  @override
  Future<LiveClassroomTransportCredentials> requestTransportAuthority(
    String classroomId,
  ) async {
    return LiveClassroomTransportCredentials(
      endpoint: 'wss://media.test',
      authorization: 'join-token',
      expiresAt: DateTime.now().toUtc().add(const Duration(hours: 1)),
      role: LiveClassroomTransportAuthorityRole.host,
    );
  }
}

class _CountingTeacherJoinAuthoritySource
    implements LiveClassroomTransportAuthoritySource {
  _CountingTeacherJoinAuthoritySource({
    this.failFirst = 0,
    this.failureReason = 'live_classroom_transport.authority_unavailable',
  });

  final int failFirst;
  final String failureReason;
  int requests = 0;

  @override
  Future<LiveClassroomTransportCredentials> requestTransportAuthority(
    String classroomId,
  ) async {
    requests += 1;
    if (requests <= failFirst) {
      throw LiveClassroomTransportAuthorityException(failureReason);
    }
    return LiveClassroomTransportCredentials(
      endpoint: 'wss://media.test',
      authorization: 'join-token',
      expiresAt: DateTime.now().toUtc().add(const Duration(hours: 1)),
      role: LiveClassroomTransportAuthorityRole.host,
    );
  }
}

class _TeacherJoinTestRuntimeController
    implements LiveClassroomRuntimeController {
  _TeacherJoinTestRuntimeController(this.transportController);

  final LiveClassroomTransportController transportController;

  @override
  Future<void> start() => transportController.connect();

  @override
  Future<void> stop() => transportController.disconnect();
}

class _TeacherJoinTestTimer implements Timer {
  @override
  bool get isActive => false;

  @override
  int get tick => 0;

  @override
  void cancel() {}
}

class _FakeTokenStorage implements TokenStorage {
  const _FakeTokenStorage();

  @override
  Future<void> clear({int? expectedSessionRevision}) async {}

  @override
  Future<String?> readAccessToken() async => null;

  @override
  Future<String?> readRefreshToken() async => null;

  @override
  Future<void> saveTokens({
    required String accessToken,
    required String refreshToken,
    bool Function()? shouldAcceptSession,
    int? expectedSessionRevision,
  }) async {}

  @override
  Future<void> updateAccessToken(String accessToken) async {}
}

void _drainNetworkImageExceptions(WidgetTester tester) {
  Object? exception;
  while ((exception = tester.takeException()) != null) {
    if (exception is NetworkImageLoadException) {
      continue;
    }
    if (exception.toString().startsWith('Multiple exceptions')) {
      continue;
    }
    throw exception!;
  }
}

final class _LbgPresenceAssetsController
    extends TeacherPresenceAssetsController {
  int buildCalls = 0;
  int disposeCalls = 0;
  int activationCalls = 0;

  @override
  TeacherPresenceAssetLibrary build() {
    buildCalls += 1;
    ref.onDispose(() => disposeCalls += 1);
    final now = DateTime.utc(2026, 10, 14);
    final asset = TeacherPresenceAssetProjection(
      presenceAssetId: 'lbg-selected-background',
      assetVersion: 1,
      displayName: 'Testbild',
      libraryStatus: 'available',
      visibility: 'visible',
      sortOrder: 1,
      readyForActivation: true,
      selected: true,
      active: false,
      renderUrl: 'https://cdn.test/background.jpg',
      createdAt: now,
      updatedAt: now,
      removedAt: null,
    );
    return TeacherPresenceAssetLibrary(
      teacherId: 'teacher-1',
      maxAssets: 12,
      assets: [asset],
      selected: TeacherPresenceSelectionProjection(
        presenceAssetId: asset.presenceAssetId,
        selectedAt: now,
        preview: TeacherPresencePreviewProjection(
          previewKind: 'selected',
          presenceAssetId: asset.presenceAssetId,
          assetVersion: 1,
          renderUrl: asset.renderUrl,
        ),
      ),
      active: const TeacherPresenceActivationProjection(
        activationHistoryId: null,
        presenceMode: TeacherPresenceMode.liveCamera,
        presenceAssetId: null,
        assetVersion: null,
        activationVersion: 0,
        activatedAt: null,
        renderUrl: null,
      ),
      history: const [],
      recentlyUsedPresenceAssetIds: const [],
      systemFallback: const TeacherPresenceSystemFallbackProjection(
        fallbackKind: 'system_default_background',
        renderUrl: '/backgrounds/aveli-live-classroom-default.jpg',
      ),
    );
  }

  @override
  Future<TeacherPresenceAssetProjection?> activateMode(
    TeacherPresenceMode mode, {
    String? presenceAssetId,
  }) async {
    activationCalls += 1;
    return null;
  }

  @override
  String resolveRenderUrl(String renderUrl) => renderUrl;
}

class _HeldReloadFilePicker extends FilePicker {
  int calls = 0;
  final result = Completer<FilePickerResult?>();
  @override
  Future<FilePickerResult?> pickFiles({
    String? dialogTitle,
    String? initialDirectory,
    FileType type = FileType.any,
    List<String>? allowedExtensions,
    Function(FilePickerStatus)? onFileLoading,
    bool allowCompression = false,
    int compressionQuality = 0,
    bool allowMultiple = false,
    bool withData = false,
    bool withReadStream = false,
    bool lockParentWindow = false,
    bool readSequential = false,
  }) {
    calls++;
    return result.future;
  }
}
