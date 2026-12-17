import 'package:aveli/shared/media/processing/video_effects_observation.dart';
import 'package:aveli/shared/media/processing/video_processing_pipeline.dart';
import 'dart:async';

import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/bootstrap/app_version_check.dart';
import 'package:aveli/features/classrooms/application/live_classroom_preflight_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_effect_preparation_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_teacher_publish_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_transport_controller.dart';
import 'package:aveli/features/classrooms/data/live_background_runtime_repository.dart';
import 'package:aveli/shared/media/capture/livekit_local_media_capture_driver.dart';
import 'package:aveli/shared/media/processing/livekit_video_processing_mode_controller.dart';
import 'live_background_runtime_repository_test.dart'
    show LiveBackgroundTestRepository, liveBackgroundPreflightTestPayload;

class PreflightVersionFake extends AppVersionCheck {
  int calls = 0;
  int cancels = 0;
  Future<AppVersionStatus> Function() result = () async =>
      AppVersionStatus.current;
  @override
  Future<AppVersionStatus> check() {
    calls++;
    return result();
  }

  @override
  void cancel() {
    cancels++;
  }
}

class PreflightRepositoryFake extends LiveBackgroundTestRepository {
  int preflightCalls = 0;
  CancelToken? token;
  Future<LiveBackgroundPreflightSurface> Function() result = () async =>
      LiveBackgroundPreflightSurface.fromJson(
        liveBackgroundPreflightTestPayload(),
      );
  @override
  Future<LiveBackgroundPreflightSurface> fetchPreflightSurface({
    CancelToken? cancelToken,
  }) {
    preflightCalls++;
    token = cancelToken;
    return result();
  }
}

void main() {
  testWidgets(
    'only fresh committed segmented output is observed; delayed or wrong-generation frames cannot pass',
    (tester) async {
      final rig = _ObservationRig();
      addTearDown(rig.dispose);
      final token = rig.begin();
      rig.start();
      rig.frame();
      expect(
        rig.controller.state.observation,
        isNot(LiveClassroomEffectObservationPhase.observed),
      );
      await rig.commit(token);
      rig.frame(frame: 2, identity: rig.identity(configuration: 99));
      rig.frame(frame: 3, mask: 0);
      expect(
        rig.controller.state.observation,
        LiveClassroomEffectObservationPhase.checking,
      );
      rig.time += const Duration(milliseconds: 1);
      rig.frame(frame: 4);
      expect(
        rig.controller.state.observation,
        LiveClassroomEffectObservationPhase.observed,
      );
      expect(
        rig.repo.events.where(
          (e) => e['event'] == 'succeeded' && e['stage'] == 'output',
        ),
        hasLength(1),
      );
      rig.frame(frame: 5);
      expect(
        rig.repo.events.where(
          (e) => e['event'] == 'succeeded' && e['stage'] == 'output',
        ),
        hasLength(1),
      );
      rig.time += const Duration(seconds: 3);
      await tester.pump(const Duration(seconds: 3));
      expect(
        rig.controller.state.observation,
        LiveClassroomEffectObservationPhase.stalled,
      );
      expect(rig.recoveries, 1);
      final output = rig.repo.events.firstWhere(
        (e) => e['stage'] == 'output' && e['event'] == 'succeeded',
      );
      final failed = rig.repo.events.firstWhere(
        (e) => e['failure'] == 'frame_stalled',
      );
      expect(failed['attempt_id'], output['attempt_id']);
      rig.frame(frame: 6);
      expect(
        rig.controller.state.observation,
        LiveClassroomEffectObservationPhase.stalled,
      );
      rig.dispose();
    },
  );
  testWidgets(
    'deadline includes library and late successful activation is recovered without PASS',
    (tester) async {
      final rig = _ObservationRig();
      addTearDown(rig.dispose);
      final token = rig.begin();
      rig.time = const Duration(seconds: 15);
      await tester.pump(const Duration(seconds: 15));
      expect(
        rig.controller.state.observation,
        LiveClassroomEffectObservationPhase.failed,
      );
      expect(
        rig.recoveries,
        0,
        reason: 'No media effect has completed its activation yet.',
      );
      rig.start();
      expect(await rig.commit(token), isFalse);
      expect(rig.recoveries, 1);
      rig.frame();
      expect(
        rig.controller.state.observation,
        LiveClassroomEffectObservationPhase.failed,
      );
      expect(
        rig.repo.events.any(
          (e) => e['event'] == 'succeeded' && e['stage'] == 'output',
        ),
        isFalse,
      );
      rig.dispose();
    },
  );
  testWidgets(
    'prepared camera-off is not observed and camera-on needs new output',
    (tester) async {
      final rig = _ObservationRig();
      addTearDown(rig.dispose);
      rig.context(camera: false, raw: null);
      final token = rig.begin();
      await rig.controller.completeEffectStart(token, prepared: true);
      expect(
        rig.controller.state.observation,
        LiveClassroomEffectObservationPhase.cameraOff,
      );
      rig.context();
      rig.start();
      rig.context(committed: true);
      rig.frame();
      expect(
        rig.controller.state.observation,
        LiveClassroomEffectObservationPhase.observed,
      );
      rig.dispose();
    },
  );
  testWidgets(
    'hidden interval invalidates only observation and old callbacks stay stale on return',
    (tester) async {
      final rig = _ObservationRig();
      addTearDown(rig.dispose);
      final token = rig.begin();
      rig.start();
      await rig.commit(token);
      rig.frame();
      rig.controller.onVisibilityChanged(false);
      rig.time = const Duration(seconds: 30);
      await tester.pump(const Duration(seconds: 30));
      expect(rig.recoveries, 0);
      expect(
        rig.controller.state.observation,
        LiveClassroomEffectObservationPhase.stale,
      );
      rig.controller.onVisibilityChanged(true);
      rig.frame(frame: 2, at: Duration.zero);
      expect(
        rig.controller.state.observation,
        LiveClassroomEffectObservationPhase.stale,
      );
      rig.frame(frame: 3);
      expect(
        rig.controller.state.observation,
        LiveClassroomEffectObservationPhase.observed,
      );
      rig.dispose();
    },
  );
  testWidgets(
    'new raw track and image configuration reject previous generations',
    (tester) async {
      final rig = _ObservationRig();
      addTearDown(rig.dispose);
      final token = rig.begin();
      rig.start();
      await rig.commit(token);
      rig.frame();
      rig.time += const Duration(milliseconds: 1);
      rig.raw = Object();
      rig.context(committed: true);
      rig.frame(frame: 2);
      expect(
        rig.controller.state.observation,
        isNot(LiveClassroomEffectObservationPhase.observed),
      );
      rig.start();
      rig.frame(frame: 3);
      expect(
        rig.controller.state.observation,
        LiveClassroomEffectObservationPhase.observed,
      );
      rig.configuration = 2;
      rig.asset = Object();
      rig.time += const Duration(milliseconds: 1);
      rig.context(committed: true);
      rig.frame(frame: 4, identity: rig.identity(configuration: 1));
      expect(
        rig.controller.state.observation,
        isNot(LiveClassroomEffectObservationPhase.observed),
      );
      rig.start();
      rig.frame(frame: 5);
      expect(
        rig.controller.state.observation,
        LiveClassroomEffectObservationPhase.observed,
      );
      rig.dispose();
    },
  );
  testWidgets(
    'first error is recorded before fallback; later cleanup cannot replace it',
    (tester) async {
      final rig = _ObservationRig();
      addTearDown(rig.dispose);
      final token = rig.begin();
      rig.start();
      await rig.commit(token);
      rig.failRecovery = true;
      rig.bus.add(
        VideoEffectsObservation(
          identity: rig.identity(),
          kind: VideoEffectsObservationKind.error,
          stage: VideoEffectsObservationStage.segmentation,
          occurredAt: rig.time,
          reasonCode: VideoEffectsObservationReasons.segmentationFailed,
        ),
      );
      await tester.pump();
      final failures = rig.repo.events
          .where((e) => e['event'] == 'failed')
          .toList();
      expect(failures.first['stage'], 'segmentation');
      expect(failures.first['failure'], 'processor_transform');
      expect(failures.last['first_failure'], failures.first['first_failure']);
      expect(
        rig.controller.state.observation,
        LiveClassroomEffectObservationPhase.failed,
      );
      rig.dispose();
    },
  );
  testWidgets(
    'superseding request, disposal and invalidation reject late completion',
    (tester) async {
      final rig = _ObservationRig();
      final old = rig.begin();
      rig.start();
      final fresh = rig.begin();
      expect(await rig.commit(old), isFalse);
      rig.configuration = 2;
      rig.start();
      await rig.commit(fresh);
      rig.frame();
      rig.bus.add(
        VideoEffectsObservation(
          identity: rig.identity(),
          kind: VideoEffectsObservationKind.invalidated,
          stage: VideoEffectsObservationStage.lifecycle,
          occurredAt: rig.time,
          reasonCode: VideoEffectsObservationReasons.configurationChanged,
        ),
      );
      expect(
        rig.controller.state.observation,
        LiveClassroomEffectObservationPhase.stale,
      );
      rig.dispose();
      rig.bus.add(
        VideoEffectsObservation(
          identity: rig.identity(),
          kind: VideoEffectsObservationKind.frame,
          stage: VideoEffectsObservationStage.output,
          occurredAt: rig.time,
          frameSequence: 10,
          maskSequence: 10,
        ),
      );
      expect(rig.recoveries, 0);

      rig.dispose();
    },
  );

  testWidgets(
    'new raw before any committed frame rejects the old input exactly',
    (tester) async {
      final rig = _ObservationRig();
      addTearDown(rig.dispose);
      final token = rig.begin();
      rig.start();
      final old = rig.identity();
      rig.raw = Object();
      rig.context(committed: true);
      await rig.controller.completeEffectStart(token, prepared: false);
      rig.frame(identity: old);
      rig.bus.add(
        VideoEffectsObservation(
          identity: old,
          kind: VideoEffectsObservationKind.error,
          stage: VideoEffectsObservationStage.segmentation,
          occurredAt: rig.time,
          reasonCode: VideoEffectsObservationReasons.segmentationFailed,
        ),
      );
      expect(
        rig.controller.state.observation,
        LiveClassroomEffectObservationPhase.checking,
      );
      expect(rig.recoveries, 0);
      rig.start();
      rig.frame();
      expect(
        rig.controller.state.observation,
        LiveClassroomEffectObservationPhase.observed,
      );
      rig.dispose();
    },
  );
  testWidgets(
    'invalidated identity cannot regain observed from a late frame or duplicate start',
    (tester) async {
      final rig = _ObservationRig();
      addTearDown(rig.dispose);
      final token = rig.begin();
      rig.start();
      await rig.commit(token);
      rig.frame();
      rig.bus.add(
        VideoEffectsObservation(
          identity: rig.identity(),
          kind: VideoEffectsObservationKind.invalidated,
          stage: VideoEffectsObservationStage.lifecycle,
          occurredAt: rig.time,
          reasonCode: VideoEffectsObservationReasons.configurationChanged,
        ),
      );
      rig.start();
      rig.frame(frame: 2);
      expect(
        rig.controller.state.observation,
        LiveClassroomEffectObservationPhase.stale,
      );
      rig.configuration++;
      rig.start();
      rig.frame(frame: 3);
      expect(
        rig.controller.state.observation,
        LiveClassroomEffectObservationPhase.observed,
      );
      rig.dispose();
    },
  );
  testWidgets(
    'duplicate visible notifications cannot extend the explicit deadline',
    (tester) async {
      final rig = _ObservationRig();
      addTearDown(rig.dispose);
      rig.begin();
      rig.time = const Duration(seconds: 10);
      await tester.pump(const Duration(seconds: 10));
      rig.controller.onVisibilityChanged(true);
      rig.controller.onVisibilityChanged(true);
      rig.time = const Duration(seconds: 15);
      await tester.pump(const Duration(seconds: 5));
      expect(
        rig.controller.state.observation,
        LiveClassroomEffectObservationPhase.failed,
      );
      expect(rig.recoveries, 0);
      rig.dispose();
    },
  );
  testWidgets(
    'reload cancellation detaches observation and abort attaches only fresh output',
    (tester) async {
      final rig = _ObservationRig();
      addTearDown(rig.dispose);
      final token = rig.begin();
      rig.start();
      await rig.commit(token);
      rig.frame();
      await tester.runAsync(() => rig.controller.cancelForReload());
      rig.time = const Duration(seconds: 5);
      rig.frame(frame: 2);
      await tester.pump(const Duration(seconds: 5));
      expect(rig.recoveries, 0);
      rig.controller.resumeAfterReloadAbort();
      expect(
        rig.controller.state.observation,
        LiveClassroomEffectObservationPhase.stale,
      );
      rig.frame(frame: 3, at: Duration.zero);
      expect(
        rig.controller.state.observation,
        LiveClassroomEffectObservationPhase.stale,
      );
      rig.frame(frame: 4);
      expect(
        rig.controller.state.observation,
        LiveClassroomEffectObservationPhase.observed,
      );
      rig.dispose();
    },
  );
  testWidgets(
    'publication recovery failure retains its actual stage and first transform failure',
    (tester) async {
      final rig = _ObservationRig();
      addTearDown(rig.dispose);
      final token = rig.begin();
      rig.start();
      await rig.commit(token);
      rig.recoveryFailure = LiveBackgroundFailure.publishSync;
      rig.bus.add(
        VideoEffectsObservation(
          identity: rig.identity(),
          kind: VideoEffectsObservationKind.error,
          stage: VideoEffectsObservationStage.composite,
          occurredAt: rig.time,
          reasonCode: VideoEffectsObservationReasons.compositeFailed,
        ),
      );
      await tester.pump();
      final publication = rig.repo.events.singleWhere(
        (e) => e['failure'] == 'publish_sync',
      );
      expect(publication['stage'], 'publish');
      expect(
        (publication['first_failure'] as Map)['failure'],
        'processor_transform',
      );
      expect(
        rig.repo.events.where((e) => e['failure'] == 'cleanup_failed'),
        isEmpty,
      );
      rig.dispose();
    },
  );

  testWidgets(
    'absolute deadline rejects late completion before timer dispatch',
    (tester) async {
      final rig = _ObservationRig();
      addTearDown(rig.dispose);
      final token = rig.begin();
      rig.start();
      rig.time = const Duration(milliseconds: 15001);
      expect(await rig.commit(token), isFalse);
      expect(
        rig.controller.state.observation,
        LiveClassroomEffectObservationPhase.failed,
      );
      expect(rig.recoveries, 1);
      rig.frame();
      expect(
        rig.controller.state.observation,
        isNot(LiveClassroomEffectObservationPhase.observed),
      );
      rig.dispose();
    },
  );
  testWidgets(
    'absolute deadline rejects first late frame before timer dispatch',
    (tester) async {
      final rig = _ObservationRig();
      addTearDown(rig.dispose);
      final token = rig.begin();
      rig.start();
      await rig.commit(token);
      rig.time = const Duration(milliseconds: 15001);
      rig.frame();
      expect(
        rig.controller.state.observation,
        LiveClassroomEffectObservationPhase.failed,
      );
      expect(
        rig.repo.events.where(
          (e) => e['event'] == 'succeeded' && e['stage'] == 'output',
        ),
        isEmpty,
      );
      rig.dispose();
    },
  );
  testWidgets(
    'init-stage or reason-bearing frames cannot prove output',
    (tester) async {
      final rig = _ObservationRig();
      addTearDown(rig.dispose);
      final token = rig.begin();
      rig.start();
      await rig.commit(token);
      for (final stage in [
        VideoEffectsObservationStage.processorInit,
        VideoEffectsObservationStage.output,
      ]) {
        rig.bus.add(
          VideoEffectsObservation(
            identity: rig.identity(),
            kind: VideoEffectsObservationKind.frame,
            stage: stage,
            occurredAt: rig.time,
            frameSequence: 1,
            maskSequence: 1,
            reasonCode: stage == VideoEffectsObservationStage.output
                ? VideoEffectsObservationReasons.outputFailed
                : null,
          ),
        );
      }
      expect(
        rig.controller.state.observation,
        LiveClassroomEffectObservationPhase.checking,
      );
      rig.frame(frame: 2);
      expect(
        rig.controller.state.observation,
        LiveClassroomEffectObservationPhase.observed,
      );
      rig.dispose();
    },
  );
  testWidgets(
    'early camera replacement error waits for its exact raw owner',
    (tester) async {
      final rig = _ObservationRig();
      addTearDown(rig.dispose);
      final token = rig.begin();
      rig.start();
      await rig.commit(token);
      rig.raw = Object();
      rig.start();
      rig.bus.add(
        VideoEffectsObservation(
          identity: rig.identity(),
          kind: VideoEffectsObservationKind.error,
          stage: VideoEffectsObservationStage.processorInit,
          occurredAt: rig.time,
          reasonCode: VideoEffectsObservationReasons.processorInitFailed,
        ),
      );
      expect(rig.recoveries, 0);
      expect(
        rig.controller.state.observation,
        LiveClassroomEffectObservationPhase.checking,
      );
      rig.context(committed: false);
      await tester.pump();
      expect(
        rig.controller.state.observation,
        LiveClassroomEffectObservationPhase.failed,
      );
      expect(rig.recoveries, 1);
      rig.dispose();
    },
  );

  testWidgets(
    'failed input stays failed until a new camera capture proves output',
    (tester) async {
      final rig = _ObservationRig();
      addTearDown(rig.dispose);
      final token = rig.begin();
      rig.start();
      await rig.commit(token);
      rig.bus.add(
        VideoEffectsObservation(
          identity: rig.identity(),
          kind: VideoEffectsObservationKind.error,
          stage: VideoEffectsObservationStage.segmentation,
          occurredAt: rig.time,
          reasonCode: VideoEffectsObservationReasons.segmentationFailed,
        ),
      );
      await tester.pump();
      rig.frame();
      expect(
        rig.controller.state.observation,
        LiveClassroomEffectObservationPhase.failed,
      );
      rig.context(camera: false, raw: null);
      expect(
        rig.controller.state.observation,
        LiveClassroomEffectObservationPhase.cameraOff,
      );
      rig.raw = Object();
      rig.context(committed: true);
      rig.start();
      rig.frame();
      expect(
        rig.controller.state.observation,
        LiveClassroomEffectObservationPhase.observed,
      );
      expect(rig.recoveries, 1);
      rig.dispose();
    },
  );

  test(
    'version and copy reads instantiate zero media, processing or room owners',
    () async {
      final version = PreflightVersionFake();
      final repo = PreflightRepositoryFake();
      final container = ProviderContainer(
        overrides: [
          authSessionScopeProvider.overrideWithValue(
            const AuthSessionScope.authenticated(
              userId: 'teacher',
              generation: 1,
            ),
          ),
          appVersionCheckProvider.overrideWithValue(() => version),
          liveBackgroundRuntimeRepositoryProvider.overrideWithValue(repo),
        ],
      );
      addTearDown(container.dispose);
      final provider = liveClassroomPreflightControllerProvider('classroom');
      final subscription = container.listen(provider, (_, _) {});
      addTearDown(subscription.close);
      final controller = container.read(provider.notifier);
      await controller.initialize();
      await controller.checkVersion();
      await controller.cancelForReload();
      expect(version.calls, 2);
      expect(repo.preflightCalls, 1);
      expect(container.exists(liveKitLocalMediaSessionProvider), isFalse);
      expect(
        container.exists(liveKitVideoProcessingModeControllerProvider),
        isFalse,
      );
      expect(
        container.exists(liveClassroomTransportSessionProvider('classroom')),
        isFalse,
      );
      expect(
        container.exists(
          liveClassroomTeacherPublishControllerProvider('classroom'),
        ),
        isFalse,
      );
      expect(
        container.exists(liveClassroomEffectPreparationControllerProvider),
        isFalse,
      );
    },
  );
  test(
    'missing extension fails only its copy while version and original controls remain usable',
    () async {
      final version = PreflightVersionFake()
        ..result = (() async => AppVersionStatus.available);
      final repo = PreflightRepositoryFake()
        ..result = (() async => throw const FormatException('old backend'));
      final controller = LiveClassroomPreflightController(
        versionCheck: version,
        repository: repo,
        isCurrent: () => true,
      );
      addTearDown(controller.dispose);
      await controller.initialize();
      expect(controller.state.surface.hasError, isTrue);
      expect(controller.state.surface.hasValue, isFalse);
      expect(controller.state.version, AppVersionStatus.available);
      expect((await repo.fetchSurface()).actions.length, 3);
      repo.result = () async => LiveBackgroundPreflightSurface.fromJson(
        liveBackgroundPreflightTestPayload(),
      );
      await controller.retrySurface();
      expect(controller.state.surface.hasValue, isTrue);
    },
  );
  test(
    'scope change prevents late copy and version from becoming current',
    () async {
      var current = true;
      final v = Completer<AppVersionStatus>();
      final s = Completer<LiveBackgroundPreflightSurface>();
      final version = PreflightVersionFake()..result = (() => v.future);
      final repo = PreflightRepositoryFake()..result = (() => s.future);
      final controller = LiveClassroomPreflightController(
        versionCheck: version,
        repository: repo,
        isCurrent: () => current,
      );
      addTearDown(controller.dispose);
      final pending = controller.initialize();
      current = false;
      v.complete(AppVersionStatus.current);
      s.complete(
        LiveBackgroundPreflightSurface.fromJson(
          liveBackgroundPreflightTestPayload(),
        ),
      );
      await pending;
      expect(controller.state.version, AppVersionStatus.checking);
      expect(controller.state.surface.hasValue, isFalse);
    },
  );
  test(
    'reload cleanup cancels its requests before awaiting its resource owner',
    () async {
      final v = Completer<AppVersionStatus>();
      final s = Completer<LiveBackgroundPreflightSurface>();
      final cleanup = Completer<void>();
      final version = PreflightVersionFake()..result = (() => v.future);
      final repo = PreflightRepositoryFake()..result = (() => s.future);
      final controller = LiveClassroomPreflightController(
        versionCheck: version,
        repository: repo,
        isCurrent: () => true,
        cancelResources: () => cleanup.future,
      );
      addTearDown(controller.dispose);
      final pending = controller.initialize();
      var finished = false;
      final cancel = controller.cancelForReload().then((_) => finished = true);
      expect(repo.token!.isCancelled, isTrue);
      expect(version.cancels, 1);
      expect(finished, isFalse);
      v.complete(AppVersionStatus.current);
      s.complete(
        LiveBackgroundPreflightSurface.fromJson(
          liveBackgroundPreflightTestPayload(),
        ),
      );
      await pending;
      expect(controller.state.surface.hasValue, isFalse);
      expect(controller.state.version, AppVersionStatus.checking);
      cleanup.complete();
      await cancel;
      expect(finished, isTrue);
      controller.resumeAfterReloadAbort();
      version.result = () async => AppVersionStatus.available;
      await controller.checkVersion();
      expect(controller.state.version, AppVersionStatus.available);
    },
  );
  test(
    'return from hidden is bounded and does not poll or duplicate a request',
    () async {
      var now = DateTime.utc(2026, 10, 14);
      final version = PreflightVersionFake();
      final controller = LiveClassroomPreflightController(
        versionCheck: version,
        repository: PreflightRepositoryFake(),
        isCurrent: () => true,
        now: () => now,
      );
      addTearDown(controller.dispose);
      await controller.initialize();
      controller.onVisibilityChanged(false);
      controller.onVisibilityChanged(true);
      await Future<void>.delayed(Duration.zero);
      expect(version.calls, 1);
      now = now.add(const Duration(seconds: 6));
      final held = Completer<AppVersionStatus>();
      version.result = () => held.future;
      controller.onVisibilityChanged(false);
      controller.onVisibilityChanged(true);
      final duplicate = controller.checkVersion();
      expect(version.calls, 2);
      held.complete(AppVersionStatus.current);
      await duplicate;
      expect(controller.state.version, AppVersionStatus.current);
    },
  );
}

class _ObservationRepository extends PreflightRepositoryFake {
  @override
  bool get supportsDiagnosticsV2 => true;
  @override
  Future<void> sendDiagnosticV2(Map<String, Object?> event) async =>
      events.add(Map.of(event));
}

class _ObservationRig {
  _ObservationRig() {
    bus = VideoEffectsObservationBus(now: () => time);
    controller = LiveClassroomPreflightController(
      versionCheck: PreflightVersionFake(),
      repository: repo,
      isCurrent: () => true,
      observationBus: bus,
      recoverObservedFailure: (mode, failure, current, attempt) async {
        if (!current()) return;
        recoveries++;
        if (recoveryFailure != null) {
          throw LiveBackgroundEffectFailure(recoveryFailure!);
        }
        if (failRecovery) {
          throw const LiveBackgroundEffectFailure(
            LiveBackgroundFailure.cleanupFailed,
          );
        }
        attempt?.record('succeeded', stage: 'fallback', mode: 'none');
      },
    );
    context();
  }
  Duration time = Duration.zero;
  int configuration = 1;
  int recoveries = 0;
  bool failRecovery = false;
  LiveBackgroundFailure? recoveryFailure;
  Object raw = Object();
  Object asset = Object();
  final repo = _ObservationRepository();
  late final VideoEffectsObservationBus bus;
  late final LiveClassroomPreflightController controller;
  VideoEffectsObservationIdentity identity({int? configuration}) =>
      VideoEffectsObservationIdentity(
        inputGeneration: videoEffectsObservationInputGeneration(raw),
        processorGeneration: 1,
        configurationGeneration: configuration ?? this.configuration,
        mode: VirtualBackgroundMode.image,
      );
  void context({
    bool camera = true,
    Object? raw = const _UseRigRaw(),
    bool committed = false,
  }) => controller.updateMediaContext(
    cameraEnabled: camera,
    rawTrackIdentity: raw is _UseRigRaw ? this.raw : raw,
    requestedMode: VirtualBackgroundMode.image,
    configurationIdentity: asset,
    modeFailed: false,
    effectCommitted: committed,
  );
  Object begin() => controller.beginEffectAttempt(
    VirtualBackgroundMode.image,
    repo.beginAttempt(mode: 'image', stage: 'effect'),
  );
  void start() => bus.add(
    VideoEffectsObservation(
      identity: identity(),
      kind: VideoEffectsObservationKind.starting,
      stage: VideoEffectsObservationStage.module,
      occurredAt: time,
    ),
  );
  Future<bool> commit(Object token) {
    context(committed: true);
    return controller.completeEffectStart(token, prepared: false);
  }

  void frame({
    int frame = 1,
    int mask = 1,
    VideoEffectsObservationIdentity? identity,
    Duration? at,
  }) => bus.add(
    VideoEffectsObservation(
      identity: identity ?? this.identity(),
      kind: VideoEffectsObservationKind.frame,
      stage: VideoEffectsObservationStage.output,
      occurredAt: at ?? time,
      frameSequence: frame,
      maskSequence: mask,
    ),
  );
  bool _disposed = false;
  void dispose() {
    if (_disposed) return;
    _disposed = true;
    controller.dispose();
    bus.dispose();
    repo.dispose();
  }
}

class _UseRigRaw {
  const _UseRigRaw();
}
