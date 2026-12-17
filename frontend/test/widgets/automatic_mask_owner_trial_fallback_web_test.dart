@TestOn('browser')
library;

import 'dart:js_interop';
import 'dart:js_interop_unsafe';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/classrooms/application/automatic_mask_owner_trial_binding.dart';
import 'package:aveli/features/classrooms/application/live_classroom_transport_controller.dart';
import 'package:aveli/features/classrooms/data/automatic_mask_owner_trial_repository.dart';
import 'package:aveli/features/classrooms/presentation/live_classroom_reload_guard.dart';
import 'package:aveli/features/classrooms/presentation/live_classroom_video_effects_controls.dart';
import 'package:aveli/shared/media/capture/livekit_local_media_capture_driver.dart';
import 'package:aveli/shared/media/processing/livekit_video_processing_mode_controller.dart';
import 'package:aveli/shared/media/processing/video_processing_mode_controller.dart';

import '../unit/automatic_mask_owner_trial_test.dart'
    show trialClassroom, trialPayload;
import 'live_classroom_video_effects_controls_test.dart'
    show LiveBackgroundProductionTestRig;

@JS('eval')
external JSAny? _eval(JSString code);

int _bridgeCount(String name) => globalContext
    .getProperty<JSObject>('ownerFallbackFixture'.toJS)
    .getProperty<JSNumber>(name.toJS)
    .toDartInt;

final class _OwnerRepository extends Fake
    implements AutomaticMaskOwnerTrialRepository {
  int reads = 0;
  @override
  Future<AutomaticMaskOwnerTrialSurface> fetch(String classroomId) async {
    reads++;
    expect(classroomId, trialClassroom);
    return AutomaticMaskOwnerTrialSurface.fromJson(
      trialPayload(),
      classroomId: classroomId,
    );
  }
}

void main() {
  testWidgets(
    'An active owner candidate resumes raw publishing with a Swedish warning and no automatic restart',
    (tester) async {
      _eval(
        '''
        (() => {
          const saved = globalThis.AveliLiveKitBackgroundBlur;
          const originalFetch = globalThis.fetch;
          const originalOpen = XMLHttpRequest.prototype.open;
          const originalCapture = navigator.mediaDevices?.getUserMedia;
          const f = globalThis.ownerFallbackFixture = {
            prepared: 0, revoked: 0, cancelled: 0, external: 0, captures: 0
          };
          const local = value => {
            const url = new URL(typeof value === 'string' ? value : value.url, location.href);
            if (url.origin !== location.origin && !['data:', 'blob:'].includes(url.protocol)) {
              f.external++; throw Error('external_access_forbidden');
            }
          };
          globalThis.fetch = (url, ...args) => { local(url); return originalFetch.call(globalThis, url, ...args); };
          XMLHttpRequest.prototype.open = function(method, url, ...args) {
            local(url); return originalOpen.call(this, method, url, ...args);
          };
          if (navigator.mediaDevices) navigator.mediaDevices.getUserMedia = () => {
            f.captures++; throw Error('physical_capture_forbidden');
          };
          globalThis.AveliLiveKitBackgroundBlur = {
            prepareAutomaticMaskTrial: async grant => { f.prepared++; f.grant = grant; },
            revokeAutomaticMaskTrial: () => { f.revoked++; },
            cancelAutomaticMaskPreparation: () => { f.cancelled++; }
          };
          f.restore = () => {
            globalThis.AveliLiveKitBackgroundBlur = saved;
            globalThis.fetch = originalFetch;
            XMLHttpRequest.prototype.open = originalOpen;
            if (navigator.mediaDevices) navigator.mediaDevices.getUserMedia = originalCapture;
          };
        })();
      '''
            .toJS,
      );
      addTearDown(() => _eval('ownerFallbackFixture.restore()'.toJS));
      tester.view.physicalSize = const Size(1100, 1600);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);

      final rig = LiveBackgroundProductionTestRig(
        observe: true,
        useRealOwnerTrial: true,
      );
      final repository = _OwnerRepository();
      addTearDown(rig.reloadGuard.dispose);
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            ...rig.overrides,
            automaticMaskOwnerTrialRepositoryProvider.overrideWithValue(
              repository,
            ),
          ],
          child: LiveClassroomReloadScope(
            guard: rig.reloadGuard,
            child: const MaterialApp(
              home: Scaffold(
                body: SingleChildScrollView(
                  child: LiveClassroomVideoEffectsControls(
                    classroomId: trialClassroom,
                    presentation: LiveClassroomVideoEffectsControlsPresentation
                        .compactOverlay,
                  ),
                ),
              ),
            ),
          ),
        ),
      );
      Future<void> settle() async {
        await tester.runAsync(() => Future<void>.delayed(Duration.zero));
        for (var i = 0; i < 12; i++) {
          await tester.pump(const Duration(milliseconds: 1));
        }
      }

      await settle();
      final container = ProviderScope.containerOf(
        tester.element(find.byType(LiveClassroomVideoEffectsControls)),
      );
      final owner = automaticMaskOwnerTrialControllerProvider(trialClassroom);
      expect(container.read(owner).visible, isTrue);
      await container
          .read(liveClassroomTransportSessionProvider(trialClassroom))
          .controller
          .connect();
      final session = container.read(liveKitLocalMediaSessionProvider.notifier);
      await session.start();
      await settle();
      final raw = session.state.cameraTrack!.rawTrack;
      final microphone = session.state.microphoneTrack!.rawTrack;
      await tester.tap(find.byKey(liveClassroomVideoEffectsBlurButtonKey));
      await settle();
      rig.emitFrame();
      await settle();
      expect(
        container.read(liveKitVideoProcessingModeControllerProvider).phase,
        VideoProcessingModePhase.blurEnabled,
      );

      await tester.tap(
        find.byKey(const ValueKey('automatic-mask-owner-trial-toggle')),
      );
      await settle();
      rig.emitFrame();
      await settle();
      final selectedOwner = container.read(owner);
      expect(
        selectedOwner.selected,
        isTrue,
        reason:
            'Owner choice after model preparation, '
            'selected=${selectedOwner.selected}, busy=${selectedOwner.busy}, '
            'prepared=${_bridgeCount('prepared')}, '
            'revoked=${_bridgeCount('revoked')}, '
            'cancelled=${_bridgeCount('cancelled')}, '
            'message=${selectedOwner.message ?? 'ingen'}.',
      );
      expect(_bridgeCount('prepared'), 1);
      expect(repository.reads, greaterThanOrEqualTo(2));
      expect(
        rig.configurations.last.automaticMaskTrial?.classroomId,
        trialClassroom,
      );
      expect(rig.configurations.last.maxFramesPerSecond, 30);
      expect(
        container.read(automaticMaskTrialSelectionStoreProvider).current,
        isNotNull,
      );
      final candidate = session.state.cameraTrack!.processedTrack;
      expect(candidate, isNot(same(raw)));
      expect(rig.boundary.publishedVideoTracks.last, same(candidate));
      final audioPublishes = rig.boundary.audioPublishes;
      final configuredBeforeFailure = rig.configurations.length;
      final disposedBeforeFailure = rig.disposedDrivers;

      rig.emitSegmentationFailure();
      await settle();
      expect(
        container.read(liveKitVideoProcessingModeControllerProvider).phase,
        VideoProcessingModePhase.failed,
      );
      expect(session.state.cameraEnabled, isTrue);
      expect(session.state.cameraTrack!.rawTrack, same(raw));
      expect(session.state.cameraTrack!.processedTrack, same(raw));
      expect(rig.boundary.publishedVideoTracks.last, same(raw));
      expect(session.state.microphoneTrack!.rawTrack, same(microphone));
      expect(rig.boundary.audioPublishes, audioPublishes);
      expect(rig.capture.camera.disposed, isFalse);
      expect(rig.capture.microphone.disposed, isFalse);
      expect((candidate as dynamic).disposed, isTrue);
      expect(rig.disposedDrivers, disposedBeforeFailure + 1);
      expect(container.read(owner).selected, isFalse);
      expect(
        container.read(automaticMaskTrialSelectionStoreProvider).current,
        isNull,
      );
      expect(_bridgeCount('revoked'), 1);
      expect(
        find.text(
          'Bakgrundseffekten fungerar inte. Kameran fortsätter utan effekt. Ditt rum kan nu synas för deltagarna.',
        ),
        findsOneWidget,
      );
      expect(
        find.text(
          'Ägarprovet kunde inte starta. Vanlig kamera är tillgänglig.',
        ),
        findsOneWidget,
      );
      expect(
        rig.runtimeRepository.events.where(
          (event) => event['failure'] == 'processor_transform',
        ),
        isNotEmpty,
      );

      rig.emitSegmentationFailure();
      rig.observationTime += const Duration(seconds: 31);
      await tester.pump(const Duration(seconds: 31));
      await settle();
      expect(_bridgeCount('prepared'), 1);
      expect(_bridgeCount('revoked'), 1);
      expect(rig.configurations, hasLength(configuredBeforeFailure));
      expect(rig.disposedDrivers, disposedBeforeFailure + 1);
      expect(rig.boundary.publishedVideoTracks.last, same(raw));
      expect(container.read(owner).selected, isFalse);
      expect(_bridgeCount('external'), 0);
      expect(_bridgeCount('captures'), 0);

      await tester.pumpWidget(const SizedBox.shrink());
      await settle();
      expect(_bridgeCount('revoked'), 1);
      expect(_bridgeCount('prepared'), 1);
      expect(tester.takeException(), isNull);
      rig.observationBus?.dispose();
    },
  );
}
