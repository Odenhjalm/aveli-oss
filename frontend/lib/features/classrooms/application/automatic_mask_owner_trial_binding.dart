import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_video_effects_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_transport_controller.dart';
import 'package:aveli/features/classrooms/data/live_background_runtime_repository.dart';
import 'package:aveli/shared/media/capture/livekit_local_media_capture_driver.dart';
import 'package:aveli/shared/media/processing/livekit_video_effects_driver.dart';
import 'package:aveli/shared/media/processing/livekit_video_processing_mode_controller.dart';
import 'package:aveli/shared/media/processing/video_processing_mode_controller.dart';
import 'package:aveli/shared/media/processing/video_processing_pipeline.dart';
import 'package:aveli/features/classrooms/data/automatic_mask_owner_trial_repository.dart';
import 'automatic_mask_owner_trial_controller.dart';

final automaticMaskTrialSelectionStoreProvider =
    Provider.autoDispose<AutomaticMaskTrialSelectionStore>((ref) {
      ref.watch(authSessionScopeProvider.select((scope) => scope.cacheKey));
      final store = AutomaticMaskTrialSelectionStore();
      ref.onDispose(() {
        if (store.current != null) {
          store.current = null;
          revokeAutomaticMaskTrial();
        }
      });
      return store;
    });

final automaticMaskOwnerTrialControllerProvider = StateNotifierProvider
    .autoDispose
    .family<
      AutomaticMaskOwnerTrialController,
      AutomaticMaskOwnerTrialState,
      String
    >((ref, classroomId) {
      final scope = ref.watch(
        authSessionScopeProvider.select((value) => value.cacheKey),
      );
      final repository = ref.watch(automaticMaskOwnerTrialRepositoryProvider);
      final store = ref.watch(automaticMaskTrialSelectionStoreProvider);
      final effects = ref.watch(
        liveClassroomVideoEffectsControllerProvider(classroomId),
      );
      final modeOwner = ref.watch(
        liveKitVideoProcessingModeControllerProvider.notifier,
      );
      var closed = false;
      bool isCurrent() =>
          !closed && ref.read(authSessionScopeProvider).cacheKey == scope;
      final controller = AutomaticMaskOwnerTrialController(
        classroomId: classroomId,
        fetch: () => repository.fetch(classroomId),
        ensureWarning: () async {
          await ref.read(liveBackgroundFallbackWarningSurfaceProvider.future);
          if (!isCurrent()) throw StateError('owner_trial_superseded');
        },
        ensureDiagnosticsV2: () async {
          final runtime = ref.read(liveBackgroundRuntimeRepositoryProvider);
          await runtime.fetchPreflightSurface();
          if (!isCurrent() || !runtime.supportsDiagnosticsV2) {
            throw StateError('owner_trial_diagnostics_v2_unavailable');
          }
        },
        prepare: prepareAutomaticMaskTrial,
        cancelPreparation: cancelAutomaticMaskPreparation,
        revoke: revokeAutomaticMaskTrial,
        store: store,
        isCurrent: isCurrent,
        applySelection: (selection, selectionIsCurrent) async {
          if (!isCurrent()) throw StateError('owner_trial_superseded');
          final mode = effects.currentState.requestedMode;
          final asset = effects.currentState.requestedBackgroundImageAsset;
          await rebindAutomaticMaskTrial(
            selection: selection,
            store: store,
            isCurrent: () => isCurrent() && selectionIsCurrent(),
            release: () async {
              await effects.disableProcessing();
              if (!modeOwner.hasRestoredNone || modeOwner.hasPendingCleanup) {
                throw StateError('owner_trial_previous_processor_not_released');
              }
            },
            restore: () async {
              if (mode == VirtualBackgroundMode.blur) {
                await effects.enableBackgroundBlur();
              } else if (mode == VirtualBackgroundMode.image) {
                await effects.enableBackgroundImageReplacement(asset);
              }
            },
          );
        },
        expireEffect: () async {
          if (effects.currentState.phase == VideoProcessingModePhase.failed) {
            return; // Preserve the observed raw-camera room warning.
          }
          final mode = effects.currentState.activeMode;
          if (mode == VirtualBackgroundMode.none) {
            await effects.disableProcessing();
            return;
          }
          await effects.recoverObservedFailure(
            mode: mode,
            failure: LiveBackgroundFailure.processorTransform,
            isCurrent: isCurrent,
          );
        },
      );
      ref.listen(liveKitVideoProcessingModeControllerProvider, (_, next) {
        if (next.phase == VideoProcessingModePhase.failed &&
            store.current?.classroomId == classroomId) {
          scheduleMicrotask(() => unawaited(controller.expire(failed: true)));
        }
        if (next.phase == VideoProcessingModePhase.none) {
          controller.observeProcessingStopped();
        }
      });
      void observeMediaContext() {
        final media = ref.read(liveKitLocalMediaSessionProvider);
        final phase = ref
            .read(liveClassroomTransportControllerProvider(classroomId))
            .phase;
        controller.observeMediaContext(
          rawTrackIdentity: media.cameraTrack?.rawTrack,
          cameraEnabled: media.cameraEnabled,
          transportInterrupted: switch (phase) {
            LiveClassroomTransportPhase.reconnecting ||
            LiveClassroomTransportPhase.disconnecting ||
            LiveClassroomTransportPhase.disconnected ||
            LiveClassroomTransportPhase.authorityExpired ||
            LiveClassroomTransportPhase.failed ||
            LiveClassroomTransportPhase.displaced ||
            LiveClassroomTransportPhase.disposed => true,
            _ => false,
          },
        );
      }

      observeMediaContext();
      ref.listen(liveKitLocalMediaSessionProvider, (_, _) {
        observeMediaContext();
      });
      ref.listen(liveClassroomTransportControllerProvider(classroomId), (_, _) {
        observeMediaContext();
      });
      ref.onDispose(() {
        closed = true;
      });
      if (kIsWeb) unawaited(controller.initialize());
      return controller;
    });
