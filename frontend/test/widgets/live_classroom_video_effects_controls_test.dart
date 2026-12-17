import 'package:aveli/shared/media/processing/video_effects_observation.dart';
import 'package:dio/dio.dart';
import 'package:flutter/services.dart';
import 'package:aveli/features/classrooms/presentation/live_classroom_reload_guard.dart';
import 'package:aveli/shared/media/capture/livekit_local_media_capture_driver.dart';
import 'package:aveli/shared/media/processing/video_effects_processor.dart';
import 'package:aveli/features/classrooms/application/live_classroom_teacher_publish_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_transport_controller.dart';
import 'package:aveli/features/classrooms/data/live_classroom_transport_authority_repository.dart';
import 'package:aveli/features/classrooms/data/live_classroom_teacher_publish_boundary.dart';
import 'package:aveli/features/classrooms/data/livekit_room_transport_boundary.dart';
import 'dart:async';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/domain/models/user_access.dart';
import 'package:aveli/features/auth/application/user_access_provider.dart';
import 'package:aveli/features/classrooms/application/live_classroom_effect_preparation_controller.dart';
import 'package:aveli/features/classrooms/application/automatic_mask_owner_trial_binding.dart';
import 'package:aveli/features/classrooms/application/automatic_mask_owner_trial_controller.dart';
import 'package:aveli/features/classrooms/data/automatic_mask_owner_trial_repository.dart';
import 'package:aveli/shared/media/processing/video_effects_resource_preparation.dart';

import 'package:flutter/material.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/classrooms/data/live_background_runtime_repository.dart';
import '../unit/live_background_runtime_repository_test.dart'
    show LiveBackgroundTestRepository, liveBackgroundPreflightTestPayload;
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:livekit_client/livekit_client.dart' as livekit;

import 'package:aveli/core/runtime/live_classroom_runtime_activation.dart';
import 'package:aveli/features/classrooms/application/live_classroom_video_effects_controller.dart';
import 'package:aveli/features/classrooms/application/teacher_presence_assets_controller.dart';
import 'package:aveli/features/classrooms/data/teacher_presence_assets_repository.dart';
import 'package:aveli/features/classrooms/presentation/live_classroom_video_effects_controls.dart';
import 'package:aveli/shared/media/capture/local_media_session.dart';
import 'package:aveli/shared/media/processing/background_image_replacement_processor.dart';
import 'package:aveli/shared/media/processing/background_blur_processor.dart';
import 'package:aveli/shared/media/processing/livekit_video_processing_mode_controller.dart';
import 'package:aveli/shared/media/processing/local_background_setup.dart';
import 'package:aveli/shared/media/processing/video_processing_capability.dart';
import 'package:aveli/shared/media/processing/video_processing_mode_controller.dart';
import 'package:aveli/shared/media/processing/video_processing_pipeline.dart';

void main() {
  testWidgets(
    'VAM-FALLBACK-WARNING-V2-2026-10-21 collapsed summary warns only after raw fallback',
    (tester) async {
      final rig = LiveBackgroundProductionTestRig();
      await _pumpProductionControls(tester, rig, showSummary: true);
      final warning = find.byKey(
        const ValueKey<String>('live-background-disclosure-raw-camera-warning'),
      );
      expect(warning, findsNothing);
      final container = ProviderScope.containerOf(
        tester.element(find.byType(LiveClassroomVideoEffectsControls)),
      );
      await container
          .read(liveClassroomTransportSessionProvider('classroom-1'))
          .controller
          .connect();
      await container.read(liveKitLocalMediaSessionProvider.notifier).start();
      await tester.pump();
      rig.nextImageError = StateError('temporary image load failure');
      await _tapProductionEffect(
        tester,
        find.byKey(liveClassroomVideoEffectsImageButtonKey),
      );
      expect(
        container.read(liveKitVideoProcessingModeControllerProvider).phase,
        VideoProcessingModePhase.failed,
      );
      expect(warning, findsOneWidget);
      expect(
        tester.widget<Text>(warning).data,
        'Bakgrundseffekten fungerar inte. Kameran fortsätter utan effekt. Ditt rum kan nu synas för deltagarna.',
      );
    },
  );

  testWidgets(
    'VAM-FALLBACK-WARNING-V2-2026-10-21 old backend keeps v1 effect and retry controls',
    (tester) async {
      final rig = LiveBackgroundProductionTestRig();
      rig.runtimeRepository.warningFailure = StateError(
        'optional route absent',
      );
      await _pumpProductionControls(tester, rig);
      for (final key in [
        liveClassroomVideoEffectsBlurButtonKey,
        liveClassroomVideoEffectsImageButtonKey,
      ]) {
        expect(
          tester
              .widget<InkWell>(
                find.descendant(
                  of: find.byKey(key),
                  matching: find.byType(InkWell),
                ),
              )
              .onTap,
          isNotNull,
        );
      }
      final container = ProviderScope.containerOf(
        tester.element(find.byType(LiveClassroomVideoEffectsControls)),
      );
      await container
          .read(liveClassroomTransportSessionProvider('classroom-1'))
          .controller
          .connect();
      await container.read(liveKitLocalMediaSessionProvider.notifier).start();
      await tester.pump();
      rig.nextImageError = StateError('temporary image load failure');
      await _tapProductionEffect(
        tester,
        find.byKey(liveClassroomVideoEffectsImageButtonKey),
      );
      expect(
        container.read(liveKitVideoProcessingModeControllerProvider).phase,
        VideoProcessingModePhase.failed,
      );
      expect(
        find.text('Kameran fortsätter utan bakgrundseffekt.'),
        findsOneWidget,
      );
      expect(
        tester
            .widget<TextButton>(
              find.byKey(liveClassroomVideoEffectsRetryButtonKey),
            )
            .onPressed,
        isNotNull,
      );
      expect(
        find.text(
          'Bakgrundseffekten fungerar inte. Kameran fortsätter utan effekt. Ditt rum kan nu synas för deltagarna.',
        ),
        findsNothing,
      );
    },
  );

  testWidgets('local setup is absent when this platform is unsupported', (
    tester,
  ) async {
    await _pumpProductionControls(tester, LiveBackgroundProductionTestRig());
    expect(
      find.byKey(liveClassroomLocalBackgroundSetupButtonKey),
      findsNothing,
    );
  });

  testWidgets(
    'local setup releases the bound driver before opening and restores image and camera without touching microphone',
    (tester) async {
      final setup = _TestLocalBackgroundSetup()
        ..status = const LocalBackgroundSetupStatus(
          supported: true,
          busy: true,
        );
      final rig = LiveBackgroundProductionTestRig(localSetup: setup);
      await _pumpProductionControls(tester, rig);
      final container = ProviderScope.containerOf(
        tester.element(find.byType(LiveClassroomVideoEffectsControls)),
      );
      final media = container.read(liveKitLocalMediaSessionProvider.notifier);
      final modes = container.read(
        liveKitVideoProcessingModeControllerProvider.notifier,
      );
      await media.start();
      final raw = media.state.cameraTrack!.rawTrack as _ProductionVideoTrack;
      final mic = media.state.microphoneTrack!.rawTrack;
      const asset = BackgroundImageAsset(
        id: 'setup-image',
        imageUrl: 'https://images.test/background.png',
      );
      await modes.enableBackgroundImageReplacement(asset);
      final processed =
          media.state.cameraTrack!.processedTrack as _ProductionVideoTrack;
      setup.onOpen = () async {
        expect(raw.disposed, isTrue);
        expect(processed.disposed, isTrue);
        expect(rig.disposedDrivers, 1);
        expect(media.state.cameraTrack, isNull);
        expect(media.state.cameraEnabled, isFalse);
        expect(rig.capture.microphone.disposed, isFalse);
        setup.status = const LocalBackgroundSetupStatus(
          supported: true,
          prepared: true,
          selected: true,
        );
      };
      await tester.pump();
      await _tapProductionEffect(
        tester,
        find.byKey(liveClassroomLocalBackgroundSetupButtonKey),
      );
      expect(setup.opens, 1);
      expect(media.state.cameraEnabled, isTrue);
      expect(media.state.cameraTrack!.rawTrack, isNot(same(raw)));
      expect(
        media.state.cameraTrack!.processingMode,
        VirtualBackgroundMode.image,
      );
      expect(modes.currentState.requestedBackgroundImageAsset, asset);
      expect(media.state.microphoneTrack!.rawTrack, same(mic));
      expect(rig.capture.microphoneCaptures, 1);
      expect(rig.boundary.videoPublishes, 0);
      expect(
        find.text('Lokal bakgrund är redo på den här datorn.'),
        findsOneWidget,
      );
    },
  );

  testWidgets(
    'local setup disposes a prepared driver and cancellation keeps normal web intent without starting camera',
    (tester) async {
      final setup = _TestLocalBackgroundSetup();
      final rig = LiveBackgroundProductionTestRig(localSetup: setup);
      await _pumpProductionControls(tester, rig);
      final container = ProviderScope.containerOf(
        tester.element(find.byType(LiveClassroomVideoEffectsControls)),
      );
      final media = container.read(liveKitLocalMediaSessionProvider.notifier);
      final modes = container.read(
        liveKitVideoProcessingModeControllerProvider.notifier,
      );
      await modes.enableBackgroundBlur();
      setup.onOpen = () async {
        expect(rig.disposedDrivers, 1);
        expect(media.state.cameraTrack, isNull);
      };
      await tester.pump();
      await _tapProductionEffect(
        tester,
        find.byKey(liveClassroomLocalBackgroundSetupButtonKey),
      );
      expect(setup.opens, 1);
      expect(modes.currentState.phase, VideoProcessingModePhase.prepared);
      expect(modes.currentState.requestedMode, VirtualBackgroundMode.blur);
      expect(rig.capture.cameraCaptures, 0);
      expect(setup.status.selected, isFalse);
    },
  );

  testWidgets('local setup is disabled while a lesson has publications', (
    tester,
  ) async {
    final setup = _TestLocalBackgroundSetup();
    final rig = LiveBackgroundProductionTestRig(localSetup: setup);
    await _pumpProductionControls(tester, rig);
    final container = ProviderScope.containerOf(
      tester.element(find.byType(LiveClassroomVideoEffectsControls)),
    );
    await container
        .read(liveClassroomTransportSessionProvider('classroom-1'))
        .controller
        .connect();
    await container.read(liveKitLocalMediaSessionProvider.notifier).start();
    await container
        .read(
          liveClassroomTeacherPublishControllerProvider('classroom-1').notifier,
        )
        .start();
    await tester.pump();
    final button = tester.widget<TextButton>(
      find.byKey(liveClassroomLocalBackgroundSetupButtonKey),
    );
    expect(button.onPressed, isNull);
    expect(setup.opens, 0);
    expect(rig.capture.camera.disposed, isFalse);
    expect(
      find.text('Förbered den lokala bakgrunden innan du börjar sända.'),
      findsOneWidget,
    );
  });

  testWidgets('local setup owns reload guard and cannot open twice', (
    tester,
  ) async {
    final gate = Completer<void>();
    final setup = _TestLocalBackgroundSetup()..onOpen = () => gate.future;
    final rig = LiveBackgroundProductionTestRig(localSetup: setup);
    await _pumpProductionControls(tester, rig);
    await _tapProductionEffect(
      tester,
      find.byKey(liveClassroomLocalBackgroundSetupButtonKey),
    );
    final button = tester.widget<TextButton>(
      find.byKey(liveClassroomLocalBackgroundSetupButtonKey),
    );
    expect(button.onPressed, isNull);
    expect(setup.opens, 1);
    expect(
      rig.reloadGuard.blockers,
      contains(LiveClassroomReloadBlocker.operation),
    );
    gate.complete();
    await tester.pump();
    await tester.pump();
  });

  testWidgets(
    'cancelled selected-local preparation keeps camera off and a later successful preparation restores intent',
    (tester) async {
      final setup = _TestLocalBackgroundSetup()
        ..status = const LocalBackgroundSetupStatus(
          supported: true,
          prepared: true,
          selected: true,
        );
      final rig = LiveBackgroundProductionTestRig(localSetup: setup);
      await _pumpProductionControls(tester, rig);
      final container = ProviderScope.containerOf(
        tester.element(find.byType(LiveClassroomVideoEffectsControls)),
      );
      final media = container.read(liveKitLocalMediaSessionProvider.notifier);
      final modes = container.read(
        liveKitVideoProcessingModeControllerProvider.notifier,
      );
      await media.start();
      await modes.enableBackgroundBlur();
      setup.onOpen = () async {
        setup.status = const LocalBackgroundSetupStatus(
          supported: true,
          selected: true,
        );
      };
      await tester.pump();
      await _tapProductionEffect(
        tester,
        find.byKey(liveClassroomLocalBackgroundSetupButtonKey),
      );
      expect(media.state.cameraEnabled, isFalse);
      expect(media.state.cameraTrack, isNull);
      expect(rig.capture.cameraCaptures, 1);
      expect(rig.capture.microphone.disposed, isFalse);
      setup.onOpen = () async {
        setup.status = const LocalBackgroundSetupStatus(
          supported: true,
          selected: true,
          prepared: true,
        );
      };
      await _tapProductionEffect(
        tester,
        find.byKey(liveClassroomLocalBackgroundSetupButtonKey),
      );
      expect(media.state.cameraEnabled, isTrue);
      expect(
        media.state.cameraTrack!.processingMode,
        VirtualBackgroundMode.blur,
      );
      expect(rig.capture.cameraCaptures, 2);
    },
  );

  testWidgets(
    'setup failure before pairing restores the ordinary camera with friendly feedback',
    (tester) async {
      final setup = _TestLocalBackgroundSetup()
        ..onOpen = () async {
          throw const LocalBackgroundSetupException('local_setup_timeout');
        };
      final rig = LiveBackgroundProductionTestRig(localSetup: setup);
      await _pumpProductionControls(tester, rig);
      final container = ProviderScope.containerOf(
        tester.element(find.byType(LiveClassroomVideoEffectsControls)),
      );
      final media = container.read(liveKitLocalMediaSessionProvider.notifier);
      await media.start();
      await _tapProductionEffect(
        tester,
        find.byKey(liveClassroomLocalBackgroundSetupButtonKey),
      );
      expect(media.state.cameraEnabled, isTrue);
      expect(
        media.state.cameraTrack!.processingMode,
        VirtualBackgroundMode.none,
      );
      expect(rig.capture.microphone.disposed, isFalse);
      expect(
        find.text('Förberedelsen kunde inte öppnas. Försök igen.'),
        findsOneWidget,
      );
      expect(find.textContaining('local_setup_timeout'), findsNothing);
    },
  );

  testWidgets('late setup close cannot restart camera after leaving the view', (
    tester,
  ) async {
    final gate = Completer<void>();
    final setup = _TestLocalBackgroundSetup()..onOpen = () => gate.future;
    final rig = LiveBackgroundProductionTestRig(localSetup: setup);
    await _pumpProductionControls(tester, rig);
    final container = ProviderScope.containerOf(
      tester.element(find.byType(LiveClassroomVideoEffectsControls)),
    );
    await container.read(liveKitLocalMediaSessionProvider.notifier).start();
    await _tapProductionEffect(
      tester,
      find.byKey(liveClassroomLocalBackgroundSetupButtonKey),
    );
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pump();
    gate.complete();
    await tester.pump();
    await tester.pump();
    expect(rig.capture.cameraCaptures, 1);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'processor release failure keeps camera off and never opens setup',
    (tester) async {
      final setup = _TestLocalBackgroundSetup();
      final rig = LiveBackgroundProductionTestRig(localSetup: setup);
      await _pumpProductionControls(tester, rig);
      final container = ProviderScope.containerOf(
        tester.element(find.byType(LiveClassroomVideoEffectsControls)),
      );
      final media = container.read(liveKitLocalMediaSessionProvider.notifier);
      await media.start();
      await container
          .read(liveKitVideoProcessingModeControllerProvider.notifier)
          .enableBackgroundBlur();
      rig.failDriverDispose = true;
      await tester.pump();
      await _tapProductionEffect(
        tester,
        find.byKey(liveClassroomLocalBackgroundSetupButtonKey),
      );
      expect(setup.opens, 0);
      expect(media.state.cameraEnabled, isFalse);
      expect(media.state.cameraTrack, isNull);
      expect(rig.capture.cameraCaptures, 1);
      rig.failDriverDispose = false;
    },
  );

  testWidgets(
    'reload-required keeps its specific catalog guidance and no futile retry',
    (tester) async {
      final rig = LiveBackgroundProductionTestRig(
        observe: true,
        localSetup: _TestLocalBackgroundSetup(),
      );
      await _pumpProductionControls(tester, rig);
      final container = ProviderScope.containerOf(
        tester.element(find.byType(LiveClassroomVideoEffectsControls)),
      );
      await container.read(liveKitLocalMediaSessionProvider.notifier).start();
      await tester.pump();
      rig.nextImageError = StateError('module_reload_required');
      await _tapProductionEffect(
        tester,
        find.byKey(liveClassroomVideoEffectsImageButtonKey),
      );
      expect(
        find.text(
          'Bakgrundseffekten kunde inte laddas. Ladda om sidan när lektionen är avslutad och försök igen.',
        ),
        findsOneWidget,
      );
      expect(find.byKey(liveClassroomVideoEffectsRetryButtonKey), findsNothing);
      expect(
        tester
            .widget<TextButton>(
              find.byKey(liveClassroomLocalBackgroundSetupButtonKey),
            )
            .onPressed,
        isNull,
      );
      expect(rig.capture.camera.disposed, isFalse);
      expect(rig.capture.microphone.disposed, isFalse);
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pump();
      rig.observationBus?.dispose();
    },
  );

  testWidgets(
    'actual providers need validated output; same attempt records stall and preserves mic',
    (tester) async {
      final rig = LiveBackgroundProductionTestRig(observe: true);
      await _pumpProductionControls(tester, rig);
      final container = ProviderScope.containerOf(
        tester.element(find.byType(LiveClassroomVideoEffectsControls)),
      );
      await container
          .read(liveClassroomTransportSessionProvider('classroom-1'))
          .controller
          .connect();
      final session = container.read(liveKitLocalMediaSessionProvider.notifier);
      await session.start();
      await tester.pump();
      final microphone = session.state.microphoneTrack!.rawTrack;
      await _tapProductionEffect(
        tester,
        find.byKey(liveClassroomVideoEffectsImageButtonKey),
      );
      expect(
        container.read(liveKitVideoProcessingModeControllerProvider).phase,
        VideoProcessingModePhase.imageReplacementEnabled,
      );
      expect(
        find.byKey(
          const ValueKey<String>('live-background-raw-camera-warning'),
        ),
        findsNothing,
      );
      expect(find.text('Kontrollerar bakgrundseffekten…'), findsOneWidget);
      expect(
        find.text('Bakgrundseffekten bearbetar kamerabilden.'),
        findsNothing,
      );
      rig.emitFrame();
      await tester.pump();
      expect(
        find.text('Bakgrundseffekten bearbetar kamerabilden.'),
        findsOneWidget,
      );
      final output = rig.runtimeRepository.events.singleWhere(
        (e) => e['event'] == 'succeeded' && e['stage'] == 'output',
      );
      rig.observationTime += const Duration(seconds: 3);
      await tester.pump(const Duration(seconds: 3));
      for (var i = 0; i < 8; i++) {
        await tester.pump();
      }
      expect(
        find.text(
          'Bakgrundseffekten har slutat bearbeta kamerabilden. Du kan fortsätta utan effekt och försöka igen.',
        ),
        findsOneWidget,
      );
      final failures = rig.runtimeRepository.events.where(
        (e) => e['failure'] == 'frame_stalled',
      );
      expect(failures, isNotEmpty);
      expect(failures.first['attempt_id'], output['attempt_id']);
      expect(session.state.microphoneTrack!.rawTrack, same(microphone));
      expect(rig.capture.microphone.disposed, isFalse);
      expect(rig.capture.camera.disposed, isFalse);
      expect(
        container.read(liveKitVideoProcessingModeControllerProvider).phase,
        VideoProcessingModePhase.failed,
      );
      expect(
        find.text(
          'Bakgrundseffekten fungerar inte. Kameran fortsätter utan effekt. Ditt rum kan nu synas för deltagarna.',
        ),
        findsOneWidget,
      );
      expect(
        find.byKey(liveClassroomVideoEffectsRetryButtonKey),
        findsOneWidget,
      );
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pump();
      rig.observationBus?.dispose();
    },
  );
  testWidgets(
    'late canonical library cannot begin processing after the observation deadline',
    (tester) async {
      final rig = createLiveBackgroundControlsTestRig();
      addTearDown(rig.dispose);
      rig.runtimeRepository.preflightEnabled = true;
      var time = Duration.zero;
      final bus = VideoEffectsObservationBus(now: () => time);
      final assets = _DelayedTeacherPresenceAssetsController();
      await _pumpControls(
        tester,
        rig,
        presenceAssetsController: assets,
        observationBus: bus,
        presentation:
            LiveClassroomVideoEffectsControlsPresentation.compactOverlay,
      );
      await tester.tap(find.byKey(liveClassroomVideoEffectsImageButtonKey));
      await tester.pump();
      time = const Duration(seconds: 15);
      await tester.pump(const Duration(seconds: 15));
      expect(
        find.text(
          'Bakgrundseffekten kunde inte kontrolleras. Du kan fortsätta utan effekt och försöka igen.',
        ),
        findsOneWidget,
      );
      expect(
        find.byKey(liveClassroomVideoEffectsRetryButtonKey),
        findsNothing,
        reason: 'The shared in-flight library operation remains owned.',
      );
      assets.response.complete(_presenceAssetLibrary());
      for (var i = 0; i < 6; i++) {
        await tester.pump();
      }
      expect(assets.activationIds, isEmpty);
      expect(rig.imageDriver.assets, isEmpty);
      expect(rig.publishSyncCalls, 0);
      expect(
        rig.runtimeRepository.events.where((e) => e['failure'] == 'timeout'),
        isNotEmpty,
      );
      expect(
        find.text(
          'Bakgrundseffekten kunde inte kontrolleras. Du kan fortsätta utan effekt och försöka igen.',
        ),
        findsOneWidget,
      );
      await tester.tap(find.byKey(liveClassroomVideoEffectsRetryButtonKey));
      for (var i = 0; i < 8; i++) {
        await tester.pump();
      }
      expect(assets.activationIds, ['presence-asset-1']);
      expect(rig.imageDriver.assets, hasLength(1));
      expect(
        find.text('Bakgrundseffekten bearbetar kamerabilden.'),
        findsNothing,
      );
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pump();
      bus.dispose();
    },
  );

  testWidgets(
    'background picker owns reload lease before returning any file',
    (tester) async {
      final guard = LiveClassroomReloadGuard();
      final rig = createLiveBackgroundControlsTestRig();
      addTearDown(rig.dispose);
      final held = Completer<Object?>();
      var calls = 0;
      const channel = MethodChannel('plugins.flutter.io/file_selector');
      tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(channel, (
        call,
      ) {
        calls++;
        return held.future;
      });
      addTearDown(
        () => tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
          channel,
          null,
        ),
      );
      await _pumpControls(tester, rig, reloadGuard: guard);
      expect(guard.canReload, isTrue);
      await tester.tap(find.byKey(teacherPresenceAssetUploadButtonKey));
      await tester.pump();
      expect(calls, 1);
      expect(guard.canReload, isFalse);
      expect(guard.blockers, contains(LiveClassroomReloadBlocker.operation));
      await tester.pumpWidget(const SizedBox.shrink());
      expect(
        guard.canReload,
        isFalse,
        reason: 'The actual picker outlives the unmounted control.',
      );
      held.complete(null);
      await tester.pump();
      await tester.pump();
      expect(guard.canReload, isTrue);
      guard.dispose();
    },
  );

  testWidgets(
    'image tile separates configured asset from actual effect and publish status',
    (tester) async {
      final rig = LiveBackgroundProductionTestRig(backendActive: true);
      await _pumpProductionControls(tester, rig);
      final container = ProviderScope.containerOf(
        tester.element(find.byType(LiveClassroomVideoEffectsControls)),
      );
      final tile = find.byWidgetPredicate(
        (widget) =>
            widget is Semantics &&
            widget.properties.label == 'Bakgrundsbild: Studio background',
      );
      String? value() => tester.widget<Semantics>(tile).properties.value;
      expect(
        value(),
        'Vald',
        reason: 'Server configuration is not actual camera processing',
      );
      expect(find.byTooltip('Vald'), findsOneWidget);
      expect(
        tester
            .widget<IconButton>(
              find.widgetWithIcon(IconButton, Icons.lock_outline_rounded),
            )
            .onPressed,
        isNull,
        reason: 'Backend deletion authority is retained',
      );
      await container
          .read(liveClassroomTransportSessionProvider('classroom-1'))
          .controller
          .connect();
      await container.read(liveKitLocalMediaSessionProvider.notifier).start();
      await tester.pump();
      await _tapProductionEffect(
        tester,
        find.byKey(liveClassroomVideoEffectsImageButtonKey),
      );
      expect(value(), 'Aktiv');
      container
          .read(liveClassroomEffectRequestProvider('classroom-1').notifier)
          .state = const LiveClassroomEffectRequest(
        mode: VirtualBackgroundMode.image,
        phase: LiveClassroomEffectRequestPhase.failed,
        failure: LiveBackgroundFailure.publishSync,
      );
      await tester.pump();
      expect(value(), 'Vald');
      expect(
        find.text('Bakgrundseffekten kunde inte starta. Försök igen.'),
        findsOneWidget,
      );
      expect(
        tester
            .widget<IconButton>(
              find.widgetWithIcon(IconButton, Icons.lock_outline_rounded),
            )
            .onPressed,
        isNull,
      );
      await tester.pumpWidget(const SizedBox());
      await tester.pump();
    },
  );

  for (final route in ['same image', 'other image', 'blur', 'none']) {
    testWidgets(
      'production providers recover image through $route with camera and microphone running',
      (tester) async {
        final rig = LiveBackgroundProductionTestRig();
        await _pumpProductionControls(tester, rig);
        final container = ProviderScope.containerOf(
          tester.element(find.byType(LiveClassroomVideoEffectsControls)),
        );
        final mode = container.read(
          liveKitVideoProcessingModeControllerProvider.notifier,
        );
        final pipeline = container.read(liveKitVideoProcessingPipelineProvider);
        final session = container.read(
          liveKitLocalMediaSessionProvider.notifier,
        );
        final effects = container.read(
          liveClassroomVideoEffectsControllerProvider('classroom-1'),
        );
        await container
            .read(liveClassroomTransportSessionProvider('classroom-1'))
            .controller
            .connect();
        await session.start();
        await tester.pump();
        final camera = session.state.cameraTrack!.rawTrack;
        final microphone = session.state.microphoneTrack!.rawTrack;
        rig.nextImageError = StateError('temporary image load failure');
        await _tapProductionEffect(
          tester,
          find.byKey(liveClassroomVideoEffectsImageButtonKey),
        );
        expect(mode.currentState.phase, VideoProcessingModePhase.failed);
        expect(
          container
              .read(videoProcessingCapabilityProvider)
              .supportsMode(VirtualBackgroundMode.image),
          isFalse,
        );
        expect(
          container
              .read(videoProcessingCapabilityProvider)
              .canAttemptMode(VirtualBackgroundMode.image),
          isTrue,
        );
        expect(
          find.text('Bakgrundseffekten kunde inte starta. Försök igen.'),
          findsOneWidget,
        );
        final attempts = rig.configurations.length;
        await tester.pump(const Duration(seconds: 2));
        expect(
          rig.configurations.length,
          attempts,
          reason: 'No automatic effect retry',
        );
        if (route == 'blur' || route == 'none') {
          await _tapProductionEffect(
            tester,
            find.byKey(
              route == 'blur'
                  ? liveClassroomVideoEffectsBlurButtonKey
                  : liveClassroomVideoEffectsDisableButtonKey,
            ),
          );
        }
        await _tapProductionEffect(
          tester,
          route == 'other image'
              ? find.byTooltip('Aktivera Second background')
              : find.byKey(liveClassroomVideoEffectsImageButtonKey),
        );
        expect(
          mode.currentState.phase,
          VideoProcessingModePhase.imageReplacementEnabled,
        );
        expect(
          mode.currentState.activeBackgroundImageAsset!.id,
          route == 'other image' ? 'presence-asset-2' : 'presence-asset-1',
        );
        expect(
          container.read(videoProcessingRuntimeInitializationFailureProvider),
          isNull,
        );
        expect(find.text('Bakgrundsbilden är aktiv.'), findsOneWidget);
        expect(
          container
              .read(
                liveClassroomTeacherPublishControllerProvider('classroom-1'),
              )
              .phase,
          LiveClassroomTeacherPublishPhase.published,
        );
        await _tapProductionEffect(
          tester,
          find.byTooltip(
            route == 'other image'
                ? 'Aktivera Studio background'
                : 'Aktivera Second background',
          ),
        );
        expect(
          mode.currentState.activeBackgroundImageAsset!.id,
          route == 'other image' ? 'presence-asset-1' : 'presence-asset-2',
        );
        expect(rig.switchCalls, greaterThanOrEqualTo(1));
        expect(
          container.read(liveKitVideoProcessingModeControllerProvider.notifier),
          same(mode),
        );
        expect(
          container.read(liveKitVideoProcessingPipelineProvider),
          same(pipeline),
        );
        expect(
          container.read(liveKitLocalMediaSessionProvider.notifier),
          same(session),
        );
        expect(
          container.read(
            liveClassroomVideoEffectsControllerProvider('classroom-1'),
          ),
          same(effects),
        );
        expect(session.state.cameraTrack!.rawTrack, same(camera));
        expect(session.state.microphoneTrack!.rawTrack, same(microphone));
        expect(rig.capture.camera.disposed, isFalse);
        expect(rig.capture.microphone.disposed, isFalse);
        expect(rig.capture.cameraCaptures, 1);
        expect(rig.capture.microphoneCaptures, 1);
        expect(rig.boundary.audioPublishes, 1);
        expect(tester.takeException(), isNull);
        await tester.pumpWidget(const SizedBox());
        await tester.pump();
      },
    );
  }
  for (final reason in [
    'flag',
    'unsupported',
    'low_performance',
    'module_reload_required',
  ]) {
    testWidgets(
      'production UI keeps $reason gate closed after failure',
      (tester) async {
        final rig = LiveBackgroundProductionTestRig();
        await _pumpProductionControls(tester, rig);
        final container = ProviderScope.containerOf(
          tester.element(find.byType(LiveClassroomVideoEffectsControls)),
        );
        rig.nextImageError = StateError(
          reason == 'module_reload_required'
              ? 'module_reload_required'
              : 'temporary image load failure',
        );
        await _tapProductionEffect(
          tester,
          find.byKey(liveClassroomVideoEffectsImageButtonKey),
        );
        if (reason != 'module_reload_required') {
          container.read(_productionGateProvider.notifier).state = reason;
          await tester.pump();
        }
        final image = tester.widget<InkWell>(
          find.descendant(
            of: find.byKey(liveClassroomVideoEffectsImageButtonKey),
            matching: find.byType(InkWell),
          ),
        );
        expect(image.onTap, isNull);
        final activate = tester.widget<IconButton>(
          find.widgetWithIcon(IconButton, Icons.play_arrow_rounded).last,
        );
        expect(activate.onPressed, isNull);
        expect(
          find.byKey(liveClassroomVideoEffectsRetryButtonKey),
          findsNothing,
        );
        final attempts = rig.configurations.length;
        await tester.pump(const Duration(seconds: 2));
        expect(rig.configurations.length, attempts);
        await tester.pumpWidget(const SizedBox());
        await tester.pump();
      },
    );
  }

  testWidgets(
    'preparation shares canonical resource across prep and live without activation',
    (tester) async {
      final rig = createLiveBackgroundControlsTestRig();
      addTearDown(rig.dispose);
      final port = LiveBackgroundPreparationTestPort();
      final presentation = ValueNotifier(
        LiveClassroomVideoEffectsControlsPresentation.presenceSelector,
      );
      addTearDown(presentation.dispose);
      await _pumpControls(
        tester,
        rig,
        access: liveBackgroundTeacherTestAccess,
        preparationEffectsEnabled: true,
        preparationFactory: () => port,
        presentationChoice: presentation,
        showSummary: true,
        size: const Size(900, 1200),
      );
      expect(port.requests, hasLength(1));
      expect(
        port.requests.single.imageUrl,
        'https://api.test/api/teacher-presence/assets/presence-asset-1/render',
      );
      expect(find.text('Förbereder bakgrund…'), findsNWidgets(2));
      expect(rig.presenceAssetsController.activationModes, isEmpty);
      expect(rig.publishSyncCalls, 0);
      expect(rig.imageDriver.initializeCalls, 0);
      presentation.value =
          LiveClassroomVideoEffectsControlsPresentation.compactOverlay;
      await tester.pump();
      expect(port.requests, hasLength(1));
      port.responses.single.complete(liveBackgroundPreparedTestResources);
      await tester.pump();
      await tester.pump();
      expect(find.text('Bakgrunden är förberedd.'), findsNWidgets(2));
      expect(find.text('Bakgrundseffekten är aktiv.'), findsNothing);
      expect(
        rig.modeController.currentState.phase,
        VideoProcessingModePhase.none,
      );
      expect(rig.presenceAssetsController.activationModes, isEmpty);
      expect(rig.publishSyncCalls, 0);
    },
  );

  testWidgets(
    'failed preparation retries only explicitly and keeps effect selection available',
    (tester) async {
      final rig = createLiveBackgroundControlsTestRig();
      addTearDown(rig.dispose);
      final port = LiveBackgroundPreparationTestPort();
      await _pumpControls(
        tester,
        rig,
        access: liveBackgroundTeacherTestAccess,
        preparationEffectsEnabled: true,
        preparationFactory: () => port,
        presentation:
            LiveClassroomVideoEffectsControlsPresentation.compactOverlay,
        size: const Size(390, 1200),
        textScaler: const TextScaler.linear(1.6),
      );
      port.responses.single.complete(
        const VideoEffectsPreparationResult(
          phase: VideoEffectsPreparationPhase.failed,
          reasonCode: 'video_effects_preparation.image_load_failed',
        ),
      );
      await tester.pump();
      await tester.pump();
      expect(
        find.text(
          'Bakgrunden kunde inte förberedas. Du kan försöka aktivera den igen.',
        ),
        findsOneWidget,
      );
      final retry = find.byKey(
        liveClassroomVideoEffectsPreparationRetryButtonKey,
      );
      expect(tester.getSize(retry).height, greaterThanOrEqualTo(48));
      await tester.pump(const Duration(seconds: 2));
      expect(port.requests, hasLength(1));
      await tester.tap(retry);
      await tester.pump();
      expect(port.requests, hasLength(2));
      expect(port.requests[1], port.requests[0]);
      port.responses[1].complete(liveBackgroundPreparedTestResources);
      await tester.pump();
      await tester.pump();
      expect(find.text('Bakgrunden är förberedd.'), findsOneWidget);
      expect(rig.imageDriver.initializeCalls, 0);
      expect(rig.presenceAssetsController.activationModes, isEmpty);
      expect(rig.publishSyncCalls, 0);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'module preparation failure gives reload guidance and no futile retry',
    (tester) async {
      final rig = createLiveBackgroundControlsTestRig();
      addTearDown(rig.dispose);
      final port = LiveBackgroundPreparationTestPort();
      await _pumpControls(
        tester,
        rig,
        access: liveBackgroundTeacherTestAccess,
        preparationEffectsEnabled: true,
        preparationFactory: () => port,
        presentation:
            LiveClassroomVideoEffectsControlsPresentation.compactOverlay,
      );
      port.responses.single.complete(
        const VideoEffectsPreparationResult(
          phase: VideoEffectsPreparationPhase.failed,
          reasonCode: 'module_reload_required',
        ),
      );
      await tester.pump();
      await tester.pump();
      expect(
        find.text(
          'Bakgrundseffekten kunde inte laddas. Ladda om sidan när lektionen är avslutad och försök igen.',
        ),
        findsOneWidget,
      );
      expect(
        find.byKey(liveClassroomVideoEffectsPreparationRetryButtonKey),
        findsNothing,
      );
      await tester.pump(const Duration(seconds: 2));
      expect(port.requests, hasLength(1));
    },
  );

  testWidgets(
    'preparation completion cannot replace an explicitly selected effect status',
    (tester) async {
      final rig = createLiveBackgroundControlsTestRig();
      addTearDown(rig.dispose);
      final port = LiveBackgroundPreparationTestPort();
      await _pumpControls(
        tester,
        rig,
        access: liveBackgroundTeacherTestAccess,
        preparationEffectsEnabled: true,
        preparationFactory: () => port,
        presentation:
            LiveClassroomVideoEffectsControlsPresentation.compactOverlay,
      );
      await tester.tap(find.byKey(liveClassroomVideoEffectsImageButtonKey));
      await tester.pumpAndSettle();
      expect(
        rig.modeController.currentState.phase,
        VideoProcessingModePhase.prepared,
      );
      port.responses.single.complete(liveBackgroundPreparedTestResources);
      await tester.pump();
      await tester.pump();
      expect(
        find.text(
          'Bakgrundseffekten är vald. Slå på kameran för att använda den.',
        ),
        findsOneWidget,
      );
      expect(find.text('Bakgrunden är förberedd.'), findsNothing);
    },
  );

  for (final gate in [
    'home',
    'learner',
    'effects-off',
    'publish-off',
    'unsupported',
  ]) {
    testWidgets('$gate never constructs a preparation port', (
      tester,
    ) async {
      final rig = LiveBackgroundControlsTestRig(
        capability: _capability(
          blurSupported: true,
          imageSupported: gate != 'unsupported',
        ),
      );
      addTearDown(rig.dispose);
      var factoryCalls = 0;
      await _pumpControls(
        tester,
        rig,
        access: gate == 'learner'
            ? _learnerAccess
            : liveBackgroundTeacherTestAccess,
        preparationEffectsEnabled: gate != 'effects-off',
        publisherEnabled: gate != 'publish-off',
        showControls: gate != 'home',
        preparationFactory: () {
          factoryCalls++;
          return LiveBackgroundPreparationTestPort();
        },
        presentation:
            LiveClassroomVideoEffectsControlsPresentation.compactOverlay,
      );
      await tester.pump();
      expect(factoryCalls, 0);
      expect(rig.presenceAssetsController.activationModes, isEmpty);
      expect(rig.publishSyncCalls, 0);
    });
  }

  for (final logout in [false, true]) {
    testWidgets(
      '${logout ? "logout" : "navigation"} disposes preparation and ignores late readiness',
      (tester) async {
        final rig = createLiveBackgroundControlsTestRig();
        addTearDown(rig.dispose);
        final port = LiveBackgroundPreparationTestPort();
        await _pumpControls(
          tester,
          rig,
          access: liveBackgroundTeacherTestAccess,
          preparationEffectsEnabled: true,
          preparationFactory: () => port,
          presentation:
              LiveClassroomVideoEffectsControlsPresentation.compactOverlay,
        );
        if (logout) {
          final container = ProviderScope.containerOf(
            tester.element(find.byType(LiveClassroomVideoEffectsControls)),
          );
          container.read(_preparationTestSessionProvider.notifier).state =
              const AuthSessionScope.anonymous();
          await tester.pump();
          await tester.pump();
        } else {
          await tester.pumpWidget(const SizedBox());
          await tester.pump();
        }
        expect(port.disposeCalls, 1);
        port.responses.single.complete(liveBackgroundPreparedTestResources);
        await tester.pump();
        await tester.pump();
        expect(
          rig.runtimeRepository.events.where(
            (event) =>
                event['stage'] == 'preparation' && event['event'] == 'prepared',
          ),
          isEmpty,
        );
        expect(rig.imageDriver.initializeCalls, 0);
        expect(rig.publishSyncCalls, 0);
        expect(tester.takeException(), isNull);
      },
    );
  }

  testWidgets('T02 direct live waits for the canonical library', (
    tester,
  ) async {
    final rig = LiveBackgroundControlsTestRig(
      capability: _capability(blurSupported: true, imageSupported: true),
    );
    addTearDown(rig.dispose);
    final assets = _DelayedTeacherPresenceAssetsController();
    await _pumpControls(
      tester,
      rig,
      presenceAssetsController: assets,
      presentation:
          LiveClassroomVideoEffectsControlsPresentation.compactOverlay,
    );
    await tester.tap(find.byKey(liveClassroomVideoEffectsImageButtonKey));
    await tester.pump();
    expect(rig.imageDriver.assets, isEmpty);
    expect(assets.activationIds, isEmpty);
    assets.response.complete(_presenceAssetLibrary());
    await tester.pumpAndSettle();
    expect(assets.activationIds, ['presence-asset-1']);
    expect(rig.imageDriver.assets.single.id, 'presence-asset-1');
  });

  testWidgets('T04 library failure never activates the default image', (
    tester,
  ) async {
    final rig = LiveBackgroundControlsTestRig(
      capability: _capability(blurSupported: true, imageSupported: true),
    );
    addTearDown(rig.dispose);
    final assets = _DelayedTeacherPresenceAssetsController();
    await _pumpControls(
      tester,
      rig,
      presenceAssetsController: assets,
      presentation:
          LiveClassroomVideoEffectsControlsPresentation.compactOverlay,
    );
    await tester.tap(find.byKey(liveClassroomVideoEffectsImageButtonKey));
    assets.response.completeError(StateError('private-library-error'));
    await tester.pumpAndSettle();
    expect(rig.imageDriver.assets, isEmpty);
    expect(assets.activationIds, isEmpty);
    expect(find.textContaining('private-library-error'), findsNothing);
  });

  for (final empty in [true, false]) {
    testWidgets(
      'T04 resolved ${empty ? "empty" : "not-ready"} library uses canonical fallback',
      (tester) async {
        final rig = LiveBackgroundControlsTestRig(
          capability: _capability(blurSupported: true, imageSupported: true),
        );
        addTearDown(rig.dispose);
        final assets = _DelayedTeacherPresenceAssetsController();
        await _pumpControls(
          tester,
          rig,
          presenceAssetsController: assets,
          presentation:
              LiveClassroomVideoEffectsControlsPresentation.compactOverlay,
        );
        await tester.tap(find.byKey(liveClassroomVideoEffectsImageButtonKey));
        assets.response.complete(
          _presenceAssetLibrary(ready: false, empty: empty),
        );
        await tester.pumpAndSettle();
        expect(rig.imageDriver.assets.single, _defaultAsset);
        expect(assets.activationIds, isEmpty);
      },
    );
  }

  testWidgets('T05 leaving the view cancels a pending image choice', (
    tester,
  ) async {
    final rig = LiveBackgroundControlsTestRig(
      capability: _capability(blurSupported: true, imageSupported: true),
    );
    addTearDown(rig.dispose);
    final assets = _DelayedTeacherPresenceAssetsController();
    await _pumpControls(
      tester,
      rig,
      presenceAssetsController: assets,
      presentation:
          LiveClassroomVideoEffectsControlsPresentation.compactOverlay,
    );
    await tester.tap(find.byKey(liveClassroomVideoEffectsImageButtonKey));
    await tester.pumpWidget(const SizedBox());
    assets.response.complete(_presenceAssetLibrary());
    await tester.pump();
    expect(rig.imageDriver.assets, isEmpty);
    expect(assets.activationIds, isEmpty);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'active effects are labeled secondary controls with large targets',
    (tester) async {
      final rig = LiveBackgroundControlsTestRig(
        capability: _capability(blurSupported: true, imageSupported: true),
      );
      addTearDown(rig.dispose);

      await _pumpControls(
        tester,
        rig,
        presentation:
            LiveClassroomVideoEffectsControlsPresentation.compactOverlay,
      );

      expect(find.text('Ingen effekt'), findsOneWidget);
      expect(find.text('Bakgrundsoskärpa'), findsOneWidget);
      expect(find.text('Bakgrundsbild'), findsOneWidget);
      expect(find.byIcon(Icons.check_circle_rounded), findsOneWidget);
      for (final key in [
        liveClassroomVideoEffectsDisableButtonKey,
        liveClassroomVideoEffectsBlurButtonKey,
        liveClassroomVideoEffectsImageButtonKey,
      ]) {
        expect(
          tester.getSize(find.byKey(key)).height,
          greaterThanOrEqualTo(48),
        );
      }
      expect(find.text('Ingen bakgrundseffekt är aktiv.'), findsOneWidget);
    },
  );

  testWidgets(
    'active effects explain unsupported options without raw details',
    (tester) async {
      final rig = LiveBackgroundControlsTestRig(
        capability: _capability(blurSupported: false, imageSupported: false),
      );
      addTearDown(rig.dispose);

      await _pumpControls(
        tester,
        rig,
        presentation:
            LiveClassroomVideoEffectsControlsPresentation.compactOverlay,
      );

      expect(
        find.text('Bakgrundseffekter är inte tillgängliga här.'),
        findsOneWidget,
      );
      expect(find.textContaining('web_bridge_missing'), findsNothing);
      expect(find.textContaining('provider'), findsNothing);

      await tester.tap(
        find.byKey(liveClassroomVideoEffectsBlurButtonKey),
        warnIfMissed: false,
      );
      await tester.tap(
        find.byKey(liveClassroomVideoEffectsImageButtonKey),
        warnIfMissed: false,
      );
      expect(rig.blurDriver.initializeCalls, 0);
      expect(rig.imageDriver.initializeCalls, 0);
    },
  );

  testWidgets(
    'real retry clears runtime failure through the capability provider',
    (tester) async {
      final rig = LiveBackgroundControlsTestRig(
        capability: _capability(blurSupported: true, imageSupported: true),
      );
      addTearDown(rig.dispose);
      rig.imageDriver.initializeError = StateError('private-image-error');
      await _pumpControls(
        tester,
        rig,
        coupledCapability: true,
        presentation:
            LiveClassroomVideoEffectsControlsPresentation.compactOverlay,
      );
      await tester.tap(find.byKey(liveClassroomVideoEffectsImageButtonKey));
      await tester.pumpAndSettle();
      final container = ProviderScope.containerOf(
        tester.element(find.byType(LiveClassroomVideoEffectsControls)),
      );
      expect(
        container
            .read(videoProcessingCapabilityProvider)
            .supportsMode(VirtualBackgroundMode.image),
        isFalse,
      );
      expect(
        find.text('Bakgrundseffekten kunde inte starta. Försök igen.'),
        findsOneWidget,
      );
      expect(find.textContaining('private-image-error'), findsNothing);
      expect(
        find.byKey(liveClassroomVideoEffectsRetryButtonKey),
        findsOneWidget,
      );
      rig.imageDriver.initializeError = null;
      await tester.tap(find.byKey(liveClassroomVideoEffectsRetryButtonKey));
      await tester.pumpAndSettle();
      expect(rig.imageDriver.assets.map((asset) => asset.id), [
        'presence-asset-1',
        'presence-asset-1',
      ]);
      expect(
        container
            .read(videoProcessingCapabilityProvider)
            .supportsMode(VirtualBackgroundMode.image),
        isTrue,
      );
      expect(rig.modeController.state.phase, VideoProcessingModePhase.prepared);
      expect(rig.modeController.state.activeMode, VirtualBackgroundMode.none);
      expect(
        find.text(
          'Bakgrundseffekten är vald. Slå på kameran för att använda den.',
        ),
        findsOneWidget,
      );
      expect(find.text('Bakgrundseffekten fungerar igen.'), findsNothing);
      expect(
        rig.runtimeRepository.events
            .where((event) => event['stage'] == 'effect')
            .map((event) => event['event']),
        ['started', 'failed', 'retry', 'started', 'prepared'],
      );
    },
  );

  testWidgets('runtime retry cannot bypass a feature flag switched off', (
    tester,
  ) async {
    final rig = LiveBackgroundControlsTestRig(
      capability: _capability(blurSupported: true, imageSupported: true),
    );
    addTearDown(rig.dispose);
    rig.imageDriver.initializeError = StateError('private-image-error');
    await _pumpControls(
      tester,
      rig,
      coupledCapability: true,
      presentation:
          LiveClassroomVideoEffectsControlsPresentation.compactOverlay,
    );
    await tester.tap(find.byKey(liveClassroomVideoEffectsImageButtonKey));
    await tester.pumpAndSettle();
    final container = ProviderScope.containerOf(
      tester.element(find.byType(LiveClassroomVideoEffectsControls)),
    );
    container.read(_testEffectsFlagProvider.notifier).state = false;
    expect(
      container
          .read(videoProcessingCapabilityProvider)
          .supportsMode(VirtualBackgroundMode.image),
      isFalse,
    );
    await tester.pumpAndSettle();
    expect(find.byKey(liveClassroomVideoEffectsRetryButtonKey), findsNothing);
    await expectLater(
      rig.effectsController.retryBackgroundImageReplacement(),
      throwsA(isA<LiveBackgroundEffectFailure>()),
    );
    expect(rig.imageDriver.initializeCalls, 1);
  });

  testWidgets(
    'publish failure retry is hidden when capability flag turns off',
    (tester) async {
      final rig = createLiveBackgroundControlsTestRig();
      addTearDown(rig.dispose);
      rig.publishFailure = StateError('publish-private-error');
      await _pumpControls(
        tester,
        rig,
        coupledCapability: true,
        presentation:
            LiveClassroomVideoEffectsControlsPresentation.compactOverlay,
      );
      await tester.tap(find.byKey(liveClassroomVideoEffectsImageButtonKey));
      await tester.pumpAndSettle();
      expect(
        find.byKey(liveClassroomVideoEffectsRetryButtonKey),
        findsOneWidget,
      );
      final container = ProviderScope.containerOf(
        tester.element(find.byType(LiveClassroomVideoEffectsControls)),
      );
      container.read(_testEffectsFlagProvider.notifier).state = false;
      await tester.pumpAndSettle();
      expect(find.byKey(liveClassroomVideoEffectsRetryButtonKey), findsNothing);
      expect(rig.imageDriver.initializeCalls, 1);
    },
  );

  testWidgets(
    'persistent module failure renders delivered reload guidance without retry',
    (tester) async {
      final rig = createLiveBackgroundControlsTestRig();
      addTearDown(rig.dispose);
      rig.imageDriver.initializeError = StateError('module_reload_required');
      await _pumpControls(
        tester,
        rig,
        coupledCapability: true,
        presentation:
            LiveClassroomVideoEffectsControlsPresentation.compactOverlay,
      );
      await tester.tap(find.byKey(liveClassroomVideoEffectsImageButtonKey));
      await tester.pumpAndSettle();
      expect(
        find.text(
          'Bakgrundseffekten kunde inte laddas. Ladda om sidan när lektionen är avslutad och försök igen.',
        ),
        findsOneWidget,
      );
      expect(find.byKey(liveClassroomVideoEffectsRetryButtonKey), findsNothing);
      expect(rig.imageDriver.initializeCalls, 1);
      expect(
        rig.runtimeRepository.events
            .where((e) => e['stage'] == 'effect')
            .last['failure'],
        'module_reload_required',
      );
    },
  );

  testWidgets('choosing none after failure is not recovery', (
    tester,
  ) async {
    final rig = LiveBackgroundControlsTestRig(
      capability: _capability(blurSupported: true, imageSupported: true),
    );
    addTearDown(rig.dispose);
    rig.blurDriver.initializeError = StateError('private-effect-error');
    await _pumpControls(
      tester,
      rig,
      presentation:
          LiveClassroomVideoEffectsControlsPresentation.compactOverlay,
    );
    await tester.tap(find.byKey(liveClassroomVideoEffectsBlurButtonKey));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(liveClassroomVideoEffectsDisableButtonKey));
    await tester.pumpAndSettle();
    expect(rig.modeController.state.phase, VideoProcessingModePhase.none);
    expect(find.text('Ingen bakgrundseffekt är aktiv.'), findsOneWidget);
    expect(find.text('Bakgrundseffekten fungerar igen.'), findsNothing);
    expect(find.byKey(liveClassroomVideoEffectsRetryButtonKey), findsNothing);
  });

  testWidgets(
    'cold catalog failure has a working icon retry without local copy',
    (tester) async {
      final rig = LiveBackgroundControlsTestRig(
        capability: _capability(blurSupported: true, imageSupported: true),
      );
      addTearDown(rig.dispose);
      rig.runtimeRepository.failure = StateError('private-surface-error');
      await _pumpControls(
        tester,
        rig,
        presentation:
            LiveClassroomVideoEffectsControlsPresentation.compactOverlay,
      );
      await tester.pumpAndSettle();
      final retry = find.byKey(
        const ValueKey<String>('live-background-surface-retry'),
      );
      expect(retry, findsOneWidget);
      expect(tester.getSize(retry).height, greaterThanOrEqualTo(48));
      expect(find.textContaining('private-surface-error'), findsNothing);
      expect(find.byKey(liveClassroomVideoEffectsImageButtonKey), findsNothing);
      rig.runtimeRepository.failure = null;
      await tester.tap(retry);
      await tester.pumpAndSettle();
      expect(
        find.byKey(liveClassroomVideoEffectsImageButtonKey),
        findsOneWidget,
      );
    },
  );

  testWidgets(
    'library retry resolves current choice before image activation',
    (tester) async {
      final rig = LiveBackgroundControlsTestRig(
        capability: _capability(blurSupported: true, imageSupported: true),
      );
      addTearDown(rig.dispose);
      final assets = _RetryablePresenceAssetsController();
      await _pumpControls(
        tester,
        rig,
        presenceAssetsController: assets,
        presentation:
            LiveClassroomVideoEffectsControlsPresentation.compactOverlay,
      );
      await tester.tap(find.byKey(liveClassroomVideoEffectsImageButtonKey));
      await tester.pumpAndSettle();
      expect(rig.imageDriver.assets, isEmpty);
      expect(
        find.text('Bakgrundsbilderna kunde inte hämtas. Försök igen.'),
        findsOneWidget,
      );
      await tester.tap(find.byKey(liveClassroomVideoEffectsRetryButtonKey));
      await tester.pumpAndSettle();
      expect(assets.refreshCalls, 1);
      expect(rig.imageDriver.assets.single.id, 'presence-asset-1');
      expect(
        rig.runtimeRepository.events
            .where((event) => event['stage'] == 'library')
            .map((event) => event['event']),
        ['started', 'failed', 'retry', 'started', 'succeeded'],
      );
    },
  );

  testWidgets('uses canonical Swedish language for presence controls', (
    tester,
  ) async {
    final rig = LiveBackgroundControlsTestRig(
      capability: _capability(blurSupported: true, imageSupported: true),
    );
    addTearDown(rig.dispose);

    await _pumpControls(tester, rig);

    for (final label in [
      'Kamera',
      'Bakgrundsoskärpa',
      'Bakgrundsbild',
      'Bakgrundsbilder',
      'Ladda upp',
    ]) {
      expect(find.text(label), findsOneWidget);
    }
    for (final prohibited in [
      'Live Camera',
      'Blur',
      'Background',
      'Background assets',
      'Upload',
    ]) {
      expect(find.text(prohibited), findsNothing);
    }
  });

  testWidgets('presence controls reflow at 200 percent text scaling', (
    tester,
  ) async {
    final rig = LiveBackgroundControlsTestRig(
      capability: _capability(blurSupported: true, imageSupported: true),
    );
    addTearDown(rig.dispose);

    await _pumpControls(
      tester,
      rig,
      size: const Size(390, 1200),
      textScaler: const TextScaler.linear(2),
    );

    for (final key in [
      liveClassroomVideoEffectsDisableButtonKey,
      liveClassroomVideoEffectsBlurButtonKey,
      liveClassroomVideoEffectsImageButtonKey,
      teacherPresenceAssetRefreshButtonKey,
      teacherPresenceAssetUploadButtonKey,
    ]) {
      expect(tester.getSize(find.byKey(key)).height, greaterThanOrEqualTo(48));
    }
    final selectedMode = tester
        .widgetList<Semantics>(
          find.descendant(
            of: find.byKey(liveClassroomVideoEffectsDisableButtonKey),
            matching: find.byType(Semantics),
          ),
        )
        .singleWhere((widget) => widget.properties.selected != null);
    expect(selectedMode.properties.label, 'Kamera');
    expect(selectedMode.properties.selected, isTrue);
    expect(tester.takeException(), isNull);
  });

  testWidgets('replaces raw asset-library errors with calm recovery copy', (
    tester,
  ) async {
    final rig = LiveBackgroundControlsTestRig(
      capability: _capability(blurSupported: true, imageSupported: true),
    );
    addTearDown(rig.dispose);

    await _pumpControls(
      tester,
      rig,
      presenceAssetsController: _FailingTeacherPresenceAssetsController(),
    );
    await tester.pumpAndSettle();

    expect(
      find.text('Bakgrundsbilderna kunde inte hämtas. Försök igen.'),
      findsOneWidget,
    );
    expect(find.textContaining('provider-token-raw-error'), findsNothing);
  });

  testWidgets('keeps unsupported presence effect modes inert', (tester) async {
    final rig = LiveBackgroundControlsTestRig(
      capability: _capability(blurSupported: false, imageSupported: false),
    );
    addTearDown(rig.dispose);

    await _pumpControls(tester, rig);

    await tester.tap(
      find.byKey(liveClassroomVideoEffectsBlurButtonKey),
      warnIfMissed: false,
    );
    await tester.tap(
      find.byKey(liveClassroomVideoEffectsImageButtonKey),
      warnIfMissed: false,
    );
    await tester.pumpAndSettle();

    expect(rig.blurDriver.initializeCalls, 0);
    expect(rig.imageDriver.initializeCalls, 0);
    expect(rig.modeController.state.activeMode, VirtualBackgroundMode.none);
    expect(rig.publishSyncCalls, 0);
  });

  testWidgets('supported presence effect modes reach activation', (
    tester,
  ) async {
    final rig = LiveBackgroundControlsTestRig(
      capability: _capability(blurSupported: true, imageSupported: true),
    );
    addTearDown(rig.dispose);

    await _pumpControls(tester, rig);

    await tester.tap(find.byKey(liveClassroomVideoEffectsBlurButtonKey));
    await tester.pumpAndSettle();

    expect(rig.blurDriver.initializeCalls, 1);
    expect(rig.modeController.state.phase, VideoProcessingModePhase.prepared);
    expect(rig.publishSyncCalls, 1);
    expect(rig.presenceAssetsController.activationModes, [
      TeacherPresenceMode.blur,
    ]);

    await tester.tap(find.byKey(liveClassroomVideoEffectsImageButtonKey));
    await tester.pumpAndSettle();

    expect(rig.imageDriver.initializeCalls, 1);
    expect(
      rig.imageDriver.assets.single.imageUrl,
      'https://api.test/api/teacher-presence/assets/presence-asset-1/render',
    );
    expect(rig.modeController.state.phase, VideoProcessingModePhase.prepared);
    expect(rig.publishSyncCalls, 2);
    expect(rig.presenceAssetsController.activationModes, [
      TeacherPresenceMode.blur,
      TeacherPresenceMode.background,
    ]);
  });

  testWidgets(
    'manual refresh replaces processing asset with ready selectable projection',
    (tester) async {
      final rig = LiveBackgroundControlsTestRig(
        capability: _capability(blurSupported: true, imageSupported: true),
      );
      addTearDown(rig.dispose);
      final presenceAssetsController =
          _RefreshingTeacherPresenceAssetsController(
            initialLibrary: _presenceAssetLibrary(ready: false),
            refreshedLibrary: _presenceAssetLibrary(ready: true),
          );

      await _pumpControls(
        tester,
        rig,
        presenceAssetsController: presenceAssetsController,
      );

      expect(find.text('Görs klar'), findsOneWidget);
      var selectButton = tester.widget<IconButton>(
        find.widgetWithIcon(IconButton, Icons.check_rounded),
      );
      expect(selectButton.onPressed, isNull);

      await tester.tap(find.byKey(teacherPresenceAssetRefreshButtonKey));
      await tester.pumpAndSettle();

      expect(presenceAssetsController.refreshCalls, 1);
      expect(find.text('Klar'), findsOneWidget);
      selectButton = tester.widget<IconButton>(
        find.widgetWithIcon(IconButton, Icons.check_rounded),
      );
      expect(selectButton.onPressed, isNotNull);
    },
  );
}

Override unavailableOwnerTrialOverride() =>
    automaticMaskOwnerTrialControllerProvider.overrideWith((ref, classroomId) {
      final controller = AutomaticMaskOwnerTrialController(
        classroomId: classroomId,
        fetch: () async =>
            AutomaticMaskOwnerTrialSurface(selection: null, texts: const {}),
        ensureWarning: () async => throw StateError('Ingen ägarbehörighet'),
        ensureDiagnosticsV2: () async =>
            throw StateError('Ingen ägarbehörighet'),
        prepare: (_) async => throw StateError('Ingen ägarbehörighet'),
        cancelPreparation: () {},
        revoke: () {},
        applySelection: (_, _) async =>
            throw StateError('Ingen ägarbehörighet'),
        expireEffect: () async => throw StateError('Ingen ägarbehörighet'),
        store: AutomaticMaskTrialSelectionStore(),
        isCurrent: () => true,
      );
      unawaited(controller.initialize());
      return controller;
    });

Future<void> _pumpControls(
  WidgetTester tester,
  LiveBackgroundControlsTestRig rig, {
  TeacherPresenceAssetsController? presenceAssetsController,
  LiveClassroomVideoEffectsControlsPresentation presentation =
      LiveClassroomVideoEffectsControlsPresentation.presenceSelector,
  Size? size,
  TextScaler? textScaler,
  bool coupledCapability = false,
  UserAccessState access = UserAccessState.unauthenticated,
  bool preparationEffectsEnabled = false,
  bool publisherEnabled = true,
  bool showControls = true,
  bool showSummary = false,
  ValueNotifier<LiveClassroomVideoEffectsControlsPresentation>?
  presentationChoice,
  VideoEffectsResourcePreparation Function()? preparationFactory,
  LiveClassroomReloadGuard? reloadGuard,
  VideoEffectsObservationBus? observationBus,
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
        unavailableOwnerTrialOverride(),
        if (observationBus != null)
          liveKitVideoEffectsObservationBusProvider.overrideWithValue(
            observationBus,
          ),
        authSessionScopeProvider.overrideWith(
          (ref) => ref.watch(_preparationTestSessionProvider),
        ),
        userAccessProvider.overrideWithValue(access),
        videoProcessingRuntimeEffectsFeatureFlagProvider.overrideWithValue(
          preparationEffectsEnabled,
        ),
        if (preparationFactory != null)
          videoEffectsResourcePreparationFactoryProvider.overrideWithValue(
            preparationFactory,
          ),
        liveBackgroundRuntimeRepositoryProvider.overrideWithValue(
          rig.runtimeRepository,
        ),
        liveClassroomRuntimeActivationProvider.overrideWithValue(
          publisherEnabled,
        ),
        if (!coupledCapability)
          videoProcessingCapabilityProvider.overrideWithValue(rig.capability)
        else
          videoProcessingRuntimeEnvironmentProvider.overrideWith((ref) {
            final failure = ref.watch(
              videoProcessingRuntimeInitializationFailureProvider,
            );
            return VideoProcessingRuntimeEnvironment(
              platform: VideoProcessingPlatform.flutterWeb,
              runtimeEffectsEnabled: ref.watch(_testEffectsFlagProvider),
              verifiedSupportedModes: const [
                VirtualBackgroundMode.none,
                VirtualBackgroundMode.blur,
                VirtualBackgroundMode.image,
              ],
              runtimeInitializationSucceeded: failure == null,
              runtimeFailureMode: failure?.mode,
              runtimeFailureReasonCode: failure?.reasonCode,
            );
          }),
        liveKitVideoProcessingModeControllerProvider.overrideWith(
          (ref) => rig.modeController,
        ),
        liveClassroomVideoEffectsControllerProvider(
          'classroom-1',
        ).overrideWithValue(rig.effectsController),
        teacherPresenceAssetsControllerProvider.overrideWith(
          () => presenceAssetsController ?? rig.presenceAssetsController,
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
            body: !showControls
                ? const SizedBox()
                : Column(
                    children: [
                      if (showSummary)
                        const LiveClassroomVideoEffectsSummary(
                          classroomId: 'classroom-1',
                        ),
                      if (presentationChoice != null)
                        ValueListenableBuilder<
                          LiveClassroomVideoEffectsControlsPresentation
                        >(
                          valueListenable: presentationChoice,
                          builder: (context, choice, _) =>
                              LiveClassroomVideoEffectsControls(
                                classroomId: 'classroom-1',
                                presentation: choice,
                              ),
                        )
                      else
                        LiveClassroomVideoEffectsControls(
                          classroomId: 'classroom-1',
                          presentation: presentation,
                        ),
                    ],
                  ),
          ),
        ),
      ),
    ),
  );
  await tester.pump();
  if (coupledCapability) {
    final container = ProviderScope.containerOf(
      tester.element(find.byType(LiveClassroomVideoEffectsControls)),
    );
    rig.capabilityReader = () =>
        container.read(videoProcessingCapabilityProvider);
    rig.runtimeFailureReporter = (mode, reason) {
      container
          .read(videoProcessingRuntimeInitializationFailureProvider.notifier)
          .state = reason == null
          ? null
          : VideoProcessingRuntimeInitializationFailure(
              mode: mode,
              reasonCode: reason,
            );
    };
  }
}

final _testEffectsFlagProvider = StateProvider<bool>((ref) => true);
final _preparationTestSessionProvider = StateProvider<AuthSessionScope>(
  (ref) =>
      const AuthSessionScope.authenticated(userId: 'teacher-1', generation: 1),
);

const liveBackgroundTeacherTestAccess = UserAccessState(
  profile: null,
  effectiveProfile: null,
  entryState: EntryState(
    canEnterApp: true,
    onboardingState: EntryOnboardingState.completed,
    onboardingCompleted: true,
    membershipActive: false,
    needsOnboarding: false,
    needsPayment: false,
    role: 'teacher',
  ),
);
const _learnerAccess = UserAccessState(
  profile: null,
  effectiveProfile: null,
  entryState: EntryState(
    canEnterApp: true,
    onboardingState: EntryOnboardingState.completed,
    onboardingCompleted: true,
    membershipActive: false,
    needsOnboarding: false,
    needsPayment: false,
    role: 'learner',
  ),
);

const liveBackgroundPreparedTestResources = VideoEffectsPreparationResult(
  phase: VideoEffectsPreparationPhase.ready,
  reasonCode: 'video_effects_preparation.ready',
  moduleReady: true,
  imageDecoded: true,
);

class LiveBackgroundPreparationTestPort
    implements VideoEffectsResourcePreparation {
  final requests = <({String key, String imageUrl})>[];
  final responses = <Completer<VideoEffectsPreparationResult>>[];
  int cancelCalls = 0;
  int disposeCalls = 0;
  @override
  Future<VideoEffectsPreparationResult> prepare({
    required String key,
    required String imageUrl,
  }) {
    requests.add((key: key, imageUrl: imageUrl));
    final response = Completer<VideoEffectsPreparationResult>();
    responses.add(response);
    return response.future;
  }

  @override
  void cancel() {
    cancelCalls++;
  }

  @override
  void dispose() {
    disposeCalls++;
  }
}

LiveBackgroundControlsTestRig createLiveBackgroundControlsTestRig() =>
    LiveBackgroundControlsTestRig(
      capability: _capability(blurSupported: true, imageSupported: true),
    );

final class LiveBackgroundControlsTestRig {
  LiveBackgroundControlsTestRig({required this.capability})
    : pipeline = VideoProcessingPipeline.none<livekit.LocalVideoTrack>(),
      localMediaSession =
          LocalMediaSession<livekit.LocalVideoTrack, livekit.LocalAudioTrack>(
            permissionGate: _GrantedPermissionGate(),
            driver: _UnusedLiveKitCaptureDriver(),
            videoProcessingPipeline:
                VideoProcessingPipeline.none<livekit.LocalVideoTrack>(),
          ),
      blurDriver = LiveBackgroundTestBlurDriver(),
      imageDriver = LiveBackgroundTestImageDriver() {
    presenceAssetsController = LiveBackgroundTestPresenceAssetsController(
      initialLibrary: _presenceAssetLibrary(),
    );
    modeController = LiveBackgroundTestModeController(
      localMediaSession: localMediaSession,
      videoProcessingPipeline: pipeline,
      capability: capability,
      capabilityReader: () => capabilityReader?.call() ?? capability,
      runtimeFailureReporter: (mode, reason) =>
          runtimeFailureReporter?.call(mode, reason),
      backgroundBlurProcessorFactory: () {
        return BackgroundBlurProcessor<livekit.LocalVideoTrack>(
          configuration: teacherPresenceBackgroundBlurConfiguration,
          driver: blurDriver,
        );
      },
      backgroundImageReplacementProcessorFactory: (asset) {
        return BackgroundImageReplacementProcessor<livekit.LocalVideoTrack>(
          driver: imageDriver,
          configuration: BackgroundImageReplacementConfiguration(
            maxFramesPerSecond: teacherPresenceMaxFramesPerSecond,
            asset: asset,
          ),
        );
      },
    );
    effectsController =
        LiveClassroomVideoEffectsController<
          livekit.LocalVideoTrack,
          livekit.LocalAudioTrack
        >(
          modeController: modeController,
          activeModeReader: () => modeController.state.activeMode,
          activeBackgroundImageAssetReader: () {
            return modeController.state.activeBackgroundImageAsset;
          },
          syncPublishedMedia: () async {
            publishSyncCalls += 1;
            if (publishFailure != null) throw publishFailure!;
          },
          defaultBackgroundImageAsset: _defaultAsset,
        );
  }

  VideoProcessingCapability Function()? capabilityReader;
  VideoProcessingRuntimeFailureReporter? runtimeFailureReporter;
  final runtimeRepository = LiveBackgroundControlsRuntimeTestRepository();
  final VideoProcessingCapability capability;
  final VideoProcessingPipeline<
    livekit.LocalVideoTrack,
    livekit.LocalVideoTrack
  >
  pipeline;
  final LocalMediaSession<livekit.LocalVideoTrack, livekit.LocalAudioTrack>
  localMediaSession;
  final LiveBackgroundTestBlurDriver blurDriver;
  final LiveBackgroundTestImageDriver imageDriver;
  late final LiveBackgroundTestPresenceAssetsController
  presenceAssetsController;
  late final LiveBackgroundTestModeController modeController;
  late final LiveClassroomVideoEffectsController<
    livekit.LocalVideoTrack,
    livekit.LocalAudioTrack
  >
  effectsController;
  int publishSyncCalls = 0;
  Object? publishFailure;

  Future<void> dispose() async {
    await modeController.disposeController();
    await localMediaSession.disposeSession();
  }
}

final class LiveBackgroundTestModeController
    extends
        VideoProcessingModeController<
          livekit.LocalVideoTrack,
          livekit.LocalAudioTrack
        > {
  LiveBackgroundTestModeController({
    required super.localMediaSession,
    required super.videoProcessingPipeline,
    required super.capability,
    super.capabilityReader,
    super.runtimeFailureReporter,
    required super.backgroundBlurProcessorFactory,
    required super.backgroundImageReplacementProcessorFactory,
  });

  @override
  // ignore: must_call_super
  void dispose() {}

  void emitState(VideoProcessingModeState next) {
    state = next;
  }
}

const _defaultAsset = BackgroundImageAsset(
  id: 'aveli-default',
  imageUrl: '/backgrounds/aveli-live-classroom-default.jpg',
);

TeacherPresenceAssetLibrary _presenceAssetLibrary({
  bool ready = true,
  bool empty = false,
  bool active = false,
}) {
  final now = DateTime.utc(2026, 7, 7, 12);
  final asset = TeacherPresenceAssetProjection(
    presenceAssetId: 'presence-asset-1',
    assetVersion: 1,
    displayName: 'Studio background',
    libraryStatus: ready ? 'available' : 'pending_media',
    visibility: 'visible',
    sortOrder: 1,
    readyForActivation: ready,
    selected: ready,
    active: active,
    renderUrl: ready
        ? '/api/teacher-presence/assets/presence-asset-1/render'
        : null,
    createdAt: now,
    updatedAt: now,
    removedAt: null,
  );
  return TeacherPresenceAssetLibrary(
    teacherId: 'teacher-1',
    maxAssets: 12,
    assets: [if (!empty) asset],
    selected: TeacherPresenceSelectionProjection(
      presenceAssetId: asset.presenceAssetId,
      selectedAt: now,
      preview: TeacherPresencePreviewProjection(
        previewKind: 'selected',
        presenceAssetId: asset.presenceAssetId,
        assetVersion: asset.assetVersion,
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

final class LiveBackgroundTestPresenceAssetsController
    extends TeacherPresenceAssetsController {
  LiveBackgroundTestPresenceAssetsController({required this.initialLibrary});

  final TeacherPresenceAssetLibrary initialLibrary;
  final List<TeacherPresenceMode> activationModes = [];

  @override
  TeacherPresenceAssetLibrary build() {
    return initialLibrary;
  }

  @override
  Future<TeacherPresenceAssetProjection?> activateMode(
    TeacherPresenceMode mode, {
    String? presenceAssetId,
  }) async {
    activationModes.add(mode);
    if (mode == TeacherPresenceMode.background && presenceAssetId != null) {
      return initialLibrary.assetById(presenceAssetId);
    }
    return null;
  }

  @override
  String resolveRenderUrl(String renderUrl) {
    if (renderUrl.startsWith('/api/')) {
      return 'https://api.test$renderUrl';
    }
    return renderUrl;
  }
}

final class _RefreshingTeacherPresenceAssetsController
    extends TeacherPresenceAssetsController {
  _RefreshingTeacherPresenceAssetsController({
    required this.initialLibrary,
    required this.refreshedLibrary,
  });

  final TeacherPresenceAssetLibrary initialLibrary;
  final TeacherPresenceAssetLibrary refreshedLibrary;
  int refreshCalls = 0;

  @override
  TeacherPresenceAssetLibrary build() {
    return initialLibrary;
  }

  @override
  Future<void> refresh() async {
    refreshCalls += 1;
    state = AsyncData<TeacherPresenceAssetLibrary>(refreshedLibrary);
  }

  @override
  String resolveRenderUrl(String renderUrl) {
    if (renderUrl.startsWith('/api/')) {
      return 'https://api.test$renderUrl';
    }
    return renderUrl;
  }
}

final class _FailingTeacherPresenceAssetsController
    extends TeacherPresenceAssetsController {
  @override
  TeacherPresenceAssetLibrary build() {
    throw StateError('provider-token-raw-error');
  }
}

VideoProcessingCapability _capability({
  required bool blurSupported,
  required bool imageSupported,
}) {
  return const VideoProcessingCapabilityDetector().detect(
    VideoProcessingRuntimeEnvironment(
      platform: VideoProcessingPlatform.flutterWeb,
      runtimeEffectsEnabled: true,
      verifiedSupportedModes: [
        VirtualBackgroundMode.none,
        if (blurSupported) VirtualBackgroundMode.blur,
        if (imageSupported) VirtualBackgroundMode.image,
      ],
      unavailableModeReasonCodes: {
        if (!blurSupported)
          VirtualBackgroundMode.blur:
              'video_processing_capability.web_bridge_missing',
        if (!imageSupported)
          VirtualBackgroundMode.image:
              'video_processing_capability.web_bridge_missing',
      },
    ),
  );
}

final class _GrantedPermissionGate implements LocalMediaPermissionGate {
  @override
  Future<LocalMediaPermissionDecision> request({
    required bool camera,
    required bool microphone,
  }) async {
    return const LocalMediaPermissionDecision.granted();
  }
}

final class _UnusedLiveKitCaptureDriver
    implements
        LocalMediaCaptureDriver<
          livekit.LocalVideoTrack,
          livekit.LocalAudioTrack
        > {
  @override
  Future<List<LocalMediaDevice>> enumerateDevices() async {
    return const <LocalMediaDevice>[];
  }

  @override
  Future<livekit.LocalVideoTrack> createCameraTrack({
    required String deviceId,
  }) {
    throw StateError('Camera capture is not part of this widget test.');
  }

  @override
  Future<livekit.LocalAudioTrack> createMicrophoneTrack({
    required String deviceId,
  }) {
    throw StateError('Microphone capture is not part of this widget test.');
  }

  @override
  Future<void> disposeCameraTrack(livekit.LocalVideoTrack track) async {}

  @override
  Future<void> disposeMicrophoneTrack(livekit.LocalAudioTrack track) async {}

  @override
  Future<void> muteMicrophoneTrack(livekit.LocalAudioTrack track) async {}

  @override
  Future<void> unmuteMicrophoneTrack(livekit.LocalAudioTrack track) async {}
}

final class LiveBackgroundTestBlurDriver
    implements BackgroundBlurTrackDriver<livekit.LocalVideoTrack> {
  int initializeCalls = 0;
  Object? initializeError;

  @override
  bool get isSupported => true;

  @override
  Future<void> initialize(BackgroundBlurConfiguration configuration) async {
    initializeCalls += 1;
    final error = initializeError;
    if (error != null) throw error;
  }

  @override
  Future<livekit.LocalVideoTrack> processTrack(
    livekit.LocalVideoTrack rawTrack,
  ) {
    throw StateError('Camera processing is not part of this widget test.');
  }

  @override
  Future<void> disposeProcessedTrack(livekit.LocalVideoTrack track) async {}

  @override
  Future<void> dispose() async {}
}

final class LiveBackgroundTestImageDriver
    implements BackgroundImageReplacementTrackDriver<livekit.LocalVideoTrack> {
  final assets = <BackgroundImageAsset>[];
  Object? initializeError;

  int get initializeCalls => assets.length;

  @override
  bool get isSupported => true;

  @override
  Future<void> initialize(
    BackgroundImageReplacementConfiguration configuration,
  ) async {
    assets.add(configuration.asset);
    final error = initializeError;
    if (error != null) throw error;
  }

  @override
  Future<livekit.LocalVideoTrack> processTrack(
    livekit.LocalVideoTrack rawTrack,
  ) {
    throw StateError('Camera processing is not part of this widget test.');
  }

  @override
  Future<void> disposeProcessedTrack(livekit.LocalVideoTrack track) async {}

  @override
  Future<void> dispose() async {}
}

final class _DelayedTeacherPresenceAssetsController
    extends TeacherPresenceAssetsController {
  final response = Completer<TeacherPresenceAssetLibrary>();
  final activationIds = <String>[];

  @override
  Future<TeacherPresenceAssetLibrary> build() => response.future;

  @override
  Future<TeacherPresenceAssetProjection?> activateMode(
    TeacherPresenceMode mode, {
    String? presenceAssetId,
  }) async {
    if (presenceAssetId != null) activationIds.add(presenceAssetId);
    return (await response.future).assetById(presenceAssetId ?? '');
  }

  @override
  String resolveRenderUrl(String renderUrl) => 'https://api.test$renderUrl';
}

final class _RetryablePresenceAssetsController
    extends TeacherPresenceAssetsController {
  int refreshCalls = 0;
  @override
  TeacherPresenceAssetLibrary build() =>
      throw StateError('private-library-error');
  @override
  Future<void> refresh() async {
    refreshCalls += 1;
    state = const AsyncLoading();
    await Future<void>.delayed(Duration.zero);
    state = AsyncData(_presenceAssetLibrary());
  }

  @override
  Future<TeacherPresenceAssetProjection?> activateMode(
    TeacherPresenceMode mode, {
    String? presenceAssetId,
  }) async => state.requireValue.assetById(presenceAssetId ?? '');
  @override
  String resolveRenderUrl(String renderUrl) => 'https://api.test$renderUrl';
}

final _productionGateProvider = StateProvider<String>((ref) => 'supported');

final class LiveBackgroundProductionTestRig {
  LiveBackgroundProductionTestRig({
    this.backendActive = false,
    this.localSetup,
    this.useRealOwnerTrial = false,
    bool observe = false,
  }) {
    if (observe) {
      runtimeRepository.preflightEnabled = true;
      observationBus = VideoEffectsObservationBus(now: () => observationTime);
    }
  }
  Duration observationTime = Duration.zero;
  VideoEffectsObservationBus? observationBus;
  VideoEffectsObservationIdentity? observationIdentity;
  void emitStart(livekit.LocalVideoTrack raw, VirtualBackgroundMode mode) {
    if (observationBus == null) return;
    final identity = observationIdentity = VideoEffectsObservationIdentity(
      inputGeneration: videoEffectsObservationInputGeneration(raw),
      processorGeneration: nextVideoEffectsObservationGeneration(),
      configurationGeneration: nextVideoEffectsObservationGeneration(),
      mode: mode,
    );
    observationBus!.add(
      VideoEffectsObservation(
        identity: identity,
        kind: VideoEffectsObservationKind.starting,
        stage: VideoEffectsObservationStage.module,
        occurredAt: observationTime,
      ),
    );
  }

  void emitFrame() {
    observationBus!.add(
      VideoEffectsObservation(
        identity: observationIdentity!,
        kind: VideoEffectsObservationKind.frame,
        stage: VideoEffectsObservationStage.output,
        occurredAt: observationTime,
        frameSequence: 1,
        maskSequence: 1,
      ),
    );
  }

  void emitSegmentationFailure() {
    observationBus!.add(
      VideoEffectsObservation(
        identity: observationIdentity!,
        kind: VideoEffectsObservationKind.error,
        stage: VideoEffectsObservationStage.segmentation,
        reasonCode: VideoEffectsObservationReasons.segmentationFailed,
        occurredAt: observationTime,
      ),
    );
  }

  final bool backendActive;
  final bool useRealOwnerTrial;
  final LocalBackgroundSetup? localSetup;
  final reloadGuard = LiveClassroomReloadGuard();
  final capture = _ProductionCapture();
  final boundary = _ProductionRoom();
  final runtimeRepository = LiveBackgroundControlsRuntimeTestRepository();
  final configurations = <VideoEffectsConfiguration>[];
  Object? nextImageError;
  int switchCalls = 0;
  int disposedDrivers = 0;
  bool failDriverDispose = false;
  late final assets = LiveBackgroundTestPresenceAssetsController(
    initialLibrary: _productionLibrary(backendActive: backendActive),
  );
  List<Override> get overrides => [
    if (!useRealOwnerTrial) unavailableOwnerTrialOverride(),
    if (localSetup != null)
      localBackgroundSetupProvider.overrideWithValue(localSetup!),
    if (observationBus != null)
      liveKitVideoEffectsObservationBusProvider.overrideWithValue(
        observationBus!,
      ),
    authSessionScopeProvider.overrideWithValue(
      const AuthSessionScope.authenticated(userId: 'teacher-1', generation: 1),
    ),
    liveClassroomTeacherPublishFeatureFlagProvider.overrideWithValue(true),
    liveBackgroundRuntimeRepositoryProvider.overrideWithValue(
      runtimeRepository,
    ),
    teacherPresenceAssetsControllerProvider.overrideWith(() => assets),
    userAccessProvider.overrideWithValue(UserAccessState.unauthenticated),
    localMediaPermissionGateProvider.overrideWithValue(
      _GrantedPermissionGate(),
    ),
    liveKitLocalMediaCaptureDriverProvider.overrideWithValue(capture),
    liveKitVideoEffectsTrackDriverFactoryProvider.overrideWithValue(
      () => _ProductionEffectsDriver(this),
    ),
    liveClassroomTransportAuthorityRepositoryProvider.overrideWithValue(
      _ProductionAuthority(),
    ),
    liveClassroomTransportRoomBoundaryFactoryProvider.overrideWithValue(
      () => boundary,
    ),
    liveClassroomTransportFeatureFlagProvider.overrideWithValue(true),
    videoProcessingRuntimeEffectsFeatureFlagProvider.overrideWith(
      (ref) => ref.watch(_productionGateProvider) != 'flag',
    ),
    videoProcessingRuntimeEnvironmentProvider.overrideWith((ref) {
      final failure = ref.watch(
        videoProcessingRuntimeInitializationFailureProvider,
      );
      final gate = ref.watch(_productionGateProvider);
      return VideoProcessingRuntimeEnvironment(
        platform: VideoProcessingPlatform.flutterWeb,
        runtimeEffectsEnabled: ref.watch(
          videoProcessingRuntimeEffectsFeatureFlagProvider,
        ),
        lowPerformanceDevice: gate == 'low_performance',
        verifiedSupportedModes: [
          VirtualBackgroundMode.none,
          if (gate != 'unsupported') ...[
            VirtualBackgroundMode.blur,
            VirtualBackgroundMode.image,
          ],
        ],
        runtimeInitializationSucceeded: failure == null,
        runtimeFailureMode: failure?.mode,
        runtimeFailureReasonCode: failure?.reasonCode,
      );
    }),
  ];
}

TeacherPresenceAssetLibrary _productionLibrary({bool backendActive = false}) {
  final original = _presenceAssetLibrary(active: backendActive);
  final now = DateTime.utc(2026, 10, 14);
  return TeacherPresenceAssetLibrary(
    teacherId: original.teacherId,
    maxAssets: original.maxAssets,
    assets: [
      ...original.assets,
      TeacherPresenceAssetProjection(
        presenceAssetId: 'presence-asset-2',
        assetVersion: 2,
        displayName: 'Second background',
        libraryStatus: 'available',
        visibility: 'visible',
        sortOrder: 2,
        readyForActivation: true,
        selected: false,
        active: false,
        renderUrl: '/api/teacher-presence/assets/presence-asset-2/render',
        createdAt: now,
        updatedAt: now,
        removedAt: null,
      ),
    ],
    selected: original.selected,
    active: original.active,
    history: original.history,
    recentlyUsedPresenceAssetIds: original.recentlyUsedPresenceAssetIds,
    systemFallback: original.systemFallback,
  );
}

Future<void> _pumpProductionControls(
  WidgetTester tester,
  LiveBackgroundProductionTestRig rig, {
  bool showSummary = false,
}) async {
  tester.view.physicalSize = const Size(1000, 1400);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  addTearDown(rig.reloadGuard.dispose);
  await tester.pumpWidget(
    ProviderScope(
      overrides: rig.overrides,
      child: LiveClassroomReloadScope(
        guard: rig.reloadGuard,
        child: MaterialApp(
          home: Scaffold(
            body: SingleChildScrollView(
              child: Column(
                children: [
                  const LiveClassroomVideoEffectsControls(
                    classroomId: 'classroom-1',
                    presentation: LiveClassroomVideoEffectsControlsPresentation
                        .presenceSelector,
                  ),
                  if (showSummary)
                    const LiveClassroomVideoEffectsSummary(
                      classroomId: 'classroom-1',
                    ),
                ],
              ),
            ),
          ),
        ),
      ),
    ),
  );
  for (var i = 0; i < 4; i++) {
    await tester.pump(const Duration(milliseconds: 1));
  }
}

Future<void> _tapProductionEffect(WidgetTester tester, Finder finder) async {
  await Scrollable.ensureVisible(tester.element(finder), alignment: 0.5);
  await tester.pump();
  expect(finder.hitTestable(), findsOneWidget);
  await tester.tap(finder);
  for (var i = 0; i < 8; i++) {
    await tester.pump(const Duration(milliseconds: 1));
  }
}

class _ProductionVideoTrack extends Fake implements livekit.LocalVideoTrack {
  bool disposed = false;
}

class _ProductionAudioTrack extends Fake implements livekit.LocalAudioTrack {
  bool disposed = false;
}

class _ProductionCapture
    implements
        LocalMediaCaptureDriver<
          livekit.LocalVideoTrack,
          livekit.LocalAudioTrack
        > {
  var camera = _ProductionVideoTrack();
  final microphone = _ProductionAudioTrack();
  int cameraCaptures = 0;
  int microphoneCaptures = 0;
  @override
  Future<List<LocalMediaDevice>> enumerateDevices() async => const [
    LocalMediaDevice(
      id: 'camera',
      label: 'Camera',
      kind: LocalMediaDeviceKind.camera,
    ),
    LocalMediaDevice(
      id: 'mic',
      label: 'Microphone',
      kind: LocalMediaDeviceKind.microphone,
    ),
  ];
  @override
  Future<livekit.LocalVideoTrack> createCameraTrack({
    required String deviceId,
  }) async {
    cameraCaptures++;
    if (camera.disposed) camera = _ProductionVideoTrack();
    return camera;
  }

  @override
  Future<livekit.LocalAudioTrack> createMicrophoneTrack({
    required String deviceId,
  }) async {
    microphoneCaptures++;
    return microphone;
  }

  @override
  Future<void> disposeCameraTrack(livekit.LocalVideoTrack track) async {
    (track as _ProductionVideoTrack).disposed = true;
  }

  @override
  Future<void> disposeMicrophoneTrack(livekit.LocalAudioTrack track) async {
    (track as _ProductionAudioTrack).disposed = true;
  }

  @override
  Future<void> muteMicrophoneTrack(livekit.LocalAudioTrack track) async {}
  @override
  Future<void> unmuteMicrophoneTrack(livekit.LocalAudioTrack track) async {}
}

class _ProductionEffectsDriver
    implements VideoEffectsTrackDriver<livekit.LocalVideoTrack> {
  _ProductionEffectsDriver(this.rig);
  final LiveBackgroundProductionTestRig rig;
  @override
  bool get isSupported => true;
  void configure(VideoEffectsConfiguration configuration) {
    rig.configurations.add(configuration);
    if (configuration.mode == VirtualBackgroundMode.image &&
        rig.nextImageError != null) {
      final error = rig.nextImageError!;
      rig.nextImageError = null;
      throw error;
    }
  }

  @override
  Future<void> initialize(VideoEffectsConfiguration configuration) async =>
      configure(configuration);
  @override
  Future<void> switchTo(VideoEffectsConfiguration configuration) async {
    rig.switchCalls++;
    configure(configuration);
  }

  @override
  Future<livekit.LocalVideoTrack> processTrack(
    livekit.LocalVideoTrack rawTrack,
  ) async {
    rig.emitStart(rawTrack, rig.configurations.last.mode);
    return _ProductionVideoTrack();
  }

  @override
  Future<void> disposeProcessedTrack(livekit.LocalVideoTrack track) async {
    (track as _ProductionVideoTrack).disposed = true;
  }

  @override
  Future<void> dispose() async {
    if (rig.failDriverDispose) throw StateError('fixture release failed');
    rig.disposedDrivers++;
  }
}

class _TestLocalBackgroundSetup implements LocalBackgroundSetup {
  @override
  LocalBackgroundSetupStatus status = const LocalBackgroundSetupStatus(
    supported: true,
  );
  int opens = 0;
  Future<void> Function()? onOpen;
  @override
  Future<void> open() async {
    opens++;
    await onOpen?.call();
  }
}

class _ProductionAuthority implements LiveClassroomTransportAuthoritySource {
  @override
  Future<LiveClassroomTransportCredentials> requestTransportAuthority(
    String classroomId,
  ) async => LiveClassroomTransportCredentials(
    endpoint: 'wss://media.test',
    authorization: 'fixture',
    expiresAt: DateTime.now().toUtc().add(const Duration(hours: 1)),
    role: LiveClassroomTransportAuthorityRole.host,
  );
}

class _ProductionRoom
    implements
        LiveClassroomTransportRoomBoundary,
        LiveClassroomTeacherPublishRoomBoundary<
          livekit.LocalVideoTrack,
          livekit.LocalAudioTrack
        > {
  final _events = StreamController<LiveClassroomTransportRoomEvent>.broadcast();
  int videoPublishes = 0;
  int audioPublishes = 0;
  final publishedVideoTracks = <livekit.LocalVideoTrack>[];
  final unpublishedVideoIds = <String>[];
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
    publishedVideoTracks.add(track);
    return LiveClassroomPublishedTrack(
      publicationId: 'video-${++videoPublishes}',
    );
  }

  @override
  Future<LiveClassroomPublishedTrack> publishMicrophoneTrack(
    livekit.LocalAudioTrack track,
  ) async =>
      LiveClassroomPublishedTrack(publicationId: 'audio-${++audioPublishes}');
  @override
  Future<void> unpublishVideoTrack(String publicationId) async {
    unpublishedVideoIds.add(publicationId);
  }

  @override
  Future<void> unpublishMicrophoneTrack(String publicationId) async {}
  @override
  Future<void> setPublishedMicrophoneMuted(
    String publicationId, {
    required bool muted,
  }) async {}
}

class LiveBackgroundControlsRuntimeTestRepository
    extends LiveBackgroundTestRepository {
  bool preflightEnabled = false;
  @override
  bool get supportsDiagnosticsV2 => preflightEnabled;
  @override
  Future<LiveBackgroundPreflightSurface> fetchPreflightSurface({
    CancelToken? cancelToken,
  }) async {
    if (!preflightEnabled) throw StateError('old backend');
    return LiveBackgroundPreflightSurface.fromJson(
      liveBackgroundPreflightTestPayload(),
    );
  }

  @override
  Future<void> sendDiagnosticV2(Map<String, Object?> event) async =>
      events.add(Map.of(event));
}
