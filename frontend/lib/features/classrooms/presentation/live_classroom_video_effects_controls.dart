import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/semantics.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/features/classrooms/application/live_classroom_teacher_publish_controller.dart';
import 'package:aveli/features/classrooms/application/automatic_mask_owner_trial_binding.dart';
import 'package:aveli/features/classrooms/application/live_classroom_preflight_controller.dart';
import 'package:aveli/shared/media/capture/livekit_local_media_capture_driver.dart';
import 'package:aveli/shared/media/capture/local_media_session.dart';
import 'package:aveli/features/classrooms/application/live_classroom_effect_preparation_controller.dart';
import 'package:aveli/features/classrooms/application/live_background_raw_camera_fallback.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/classrooms/data/live_background_runtime_repository.dart';
import 'package:aveli/features/classrooms/application/live_classroom_video_effects_controller.dart';
import 'package:aveli/features/classrooms/application/teacher_presence_assets_controller.dart';
import 'package:aveli/features/classrooms/data/presence_asset_image_source.dart';
import 'package:aveli/features/classrooms/data/teacher_presence_assets_repository.dart';
import 'package:aveli/shared/media/processing/background_image_replacement_processor.dart';
import 'package:aveli/shared/media/processing/livekit_video_processing_mode_controller.dart';
import 'package:aveli/shared/media/processing/local_background_setup.dart';
import 'package:aveli/shared/media/processing/video_processing_capability.dart';
import 'package:aveli/shared/media/processing/video_processing_mode_controller.dart';
import 'package:aveli/shared/media/processing/video_processing_pipeline.dart';
import 'package:aveli/features/classrooms/presentation/live_classroom_reload_guard.dart';
import 'package:aveli/shared/utils/snack.dart';
import 'package:aveli/shared/widgets/app_network_image.dart';

const liveClassroomVideoEffectsControlsKey = ValueKey<String>(
  'live-classroom-video-effects-controls',
);
const liveClassroomVideoEffectsDisableButtonKey = ValueKey<String>(
  'live-classroom-video-effects-disable',
);
const liveClassroomVideoEffectsBlurButtonKey = ValueKey<String>(
  'live-classroom-video-effects-blur',
);
const liveClassroomVideoEffectsImageButtonKey = ValueKey<String>(
  'live-classroom-video-effects-image',
);
const liveClassroomVideoEffectsRetryButtonKey = ValueKey<String>(
  'live-classroom-video-effects-retry',
);
const liveClassroomVideoEffectsPreparationRetryButtonKey = ValueKey<String>(
  'live-classroom-video-effects-preparation-retry',
);
const liveClassroomVideoEffectsFeedbackKey = ValueKey<String>(
  'live-classroom-video-effects-feedback',
);
const liveClassroomLocalBackgroundSetupButtonKey = ValueKey<String>(
  'live-classroom-local-background-setup',
);
const liveClassroomLocalBackgroundSetupStatusKey = ValueKey<String>(
  'live-classroom-local-background-setup-status',
);
const teacherPresenceAssetsPanelKey = ValueKey<String>(
  'teacher-presence-assets-panel',
);
const teacherPresenceAssetUploadButtonKey = ValueKey<String>(
  'teacher-presence-asset-upload',
);
const teacherPresenceAssetRefreshButtonKey = ValueKey<String>(
  'teacher-presence-asset-refresh',
);

enum LiveClassroomVideoEffectsControlsPresentation {
  compactOverlay,
  presenceSelector,
}

class AutomaticMaskOwnerTrialControls extends ConsumerWidget {
  const AutomaticMaskOwnerTrialControls({
    super.key,
    required this.classroomId,
    this.disabled = false,
  });
  final String classroomId;
  final bool disabled;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final provider = automaticMaskOwnerTrialControllerProvider(classroomId);
    final state = ref.watch(provider);
    final surface = state.surface;
    if (!state.visible || surface == null) return const SizedBox.shrink();
    final controller = ref.read(provider.notifier);
    return Column(
      key: const ValueKey('automatic-mask-owner-trial-controls'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(surface.texts['title']!),
        Text(
          surface.texts['description']!,
          style: Theme.of(context).textTheme.bodySmall,
        ),
        TextButton.icon(
          key: const ValueKey('automatic-mask-owner-trial-toggle'),
          onPressed: disabled || state.busy
              ? null
              : () => unawaited(
                  state.selected ? controller.stop() : controller.start(),
                ),
          icon: Icon(state.selected ? Icons.undo : Icons.science_outlined),
          label: Text(
            surface.texts[state.busy
                ? 'preparing'
                : state.selected
                ? 'stop'
                : 'start']!,
          ),
        ),
        if (state.message != null || state.selected)
          Semantics(
            liveRegion: true,
            child: Text(
              state.message ?? surface.texts['active']!,
              key: const ValueKey('automatic-mask-owner-trial-status'),
            ),
          ),
      ],
    );
  }
}

class LiveClassroomVideoEffectsControls extends ConsumerStatefulWidget {
  const LiveClassroomVideoEffectsControls({
    super.key,
    required this.classroomId,
    this.presentation =
        LiveClassroomVideoEffectsControlsPresentation.compactOverlay,
  });

  final String classroomId;
  final LiveClassroomVideoEffectsControlsPresentation presentation;

  @override
  ConsumerState<LiveClassroomVideoEffectsControls> createState() =>
      _LiveClassroomVideoEffectsControlsState();
}

class _LiveClassroomVideoEffectsControlsState
    extends ConsumerState<LiveClassroomVideoEffectsControls>
    with
        WidgetsBindingObserver,
        LiveClassroomReloadGuardOwner<LiveClassroomVideoEffectsControls> {
  LiveClassroomPreflightController? _preflight;
  Object? _preflightToken;
  bool _preflightSyncScheduled = false;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) =>
      _preflight?.onVisibilityChanged(state == AppLifecycleState.resumed);

  void _syncPreflightContext() {
    if (!mounted || _preflight == null) return;
    final container = ProviderScope.containerOf(context, listen: false);
    if (!container.exists(liveKitLocalMediaSessionProvider) ||
        !container.exists(liveKitVideoProcessingModeControllerProvider)) {
      return;
    }
    final media = ref.read(liveKitLocalMediaSessionProvider);
    final mode = ref.read(liveKitVideoProcessingModeControllerProvider);
    _preflight!.updateMediaContext(
      cameraEnabled: media.cameraEnabled,
      rawTrackIdentity: media.cameraTrack?.rawTrack,
      requestedMode: mode.requestedMode,
      configurationIdentity: mode.requestedBackgroundImageAsset,
      modeFailed: mode.phase == VideoProcessingModePhase.failed,
      effectCommitted:
          (mode.phase == VideoProcessingModePhase.blurEnabled ||
              mode.phase == VideoProcessingModePhase.imageReplacementEnabled) &&
          media.cameraTrack?.processingMode == mode.requestedMode,
    );
  }

  void _schedulePreflightSync() {
    if (_preflightSyncScheduled) return;
    _preflightSyncScheduled = true;
    scheduleMicrotask(() {
      _preflightSyncScheduled = false;
      if (mounted) {
        _syncPreflightContext();
        unawaited(_preflight?.initialize());
      }
    });
  }

  @override
  Set<LiveClassroomReloadBlocker> get reloadBlockers => {
    if (_busyAction != null) LiveClassroomReloadBlocker.operation,
  };
  String? _busyAction;
  String? _localSetupMessage;
  ({VideoProcessingModeState mode, bool resumeCamera})? _localSetupResume;
  double _assetUploadProgress = 0.0;
  String? _assetStatus;
  String? _assetError;
  LiveBackgroundDiagnosticAttempt? _effectAttempt;
  Object _operation = Object();

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    final token = _preflightToken;
    if (token != null) {
      _preflight?.cancelEffectAttempt(token, event: 'view_left');
    }
    _operation = Object();
    _effectAttempt?.finish('view_left');
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final surfaceState = ref.watch(liveBackgroundSurfaceProvider);
    final surface = surfaceState.valueOrNull;
    if (surface == null) {
      return _LiveBackgroundSurfaceRecovery(
        loading: surfaceState.isLoading,
        onRetry: () =>
            ref.read(liveBackgroundSurfaceProvider.notifier).reload(),
      );
    }
    final enabled = ref.watch(liveClassroomTeacherPublishFeatureFlagProvider);
    if (!enabled) {
      if (widget.presentation ==
          LiveClassroomVideoEffectsControlsPresentation.presenceSelector) {
        return _PresenceModeSelector(
          surface: surface,
          activeMode: VirtualBackgroundMode.unsupported,
          busyAction: null,
          busy: false,
          blurSupported: false,
          imageSupported: false,
          onDisableProcessing: null,
          onEnableBlur: null,
          onEnableImage: null,
        );
      }
      return const SizedBox.shrink(key: liveClassroomVideoEffectsControlsKey);
    }

    final fallbackWarning = ref
        .watch(liveBackgroundFallbackWarningSurfaceProvider)
        .valueOrNull;

    final preflightProvider = liveClassroomPreflightControllerProvider(
      widget.classroomId,
    );
    final preflightState = ref.watch(preflightProvider);
    _preflight = ref.watch(preflightProvider.notifier);
    ref.listen(
      liveKitLocalMediaSessionProvider,
      (_, _) => _schedulePreflightSync(),
    );
    ref.listen(
      liveKitVideoProcessingModeControllerProvider,
      (_, _) => _schedulePreflightSync(),
    );
    _schedulePreflightSync();

    final preparation = ref.watch(
      liveClassroomEffectPreparationControllerProvider,
    );
    final assets = ref.watch(teacherPresenceAssetsControllerProvider);
    ref.watch(liveBackgroundLibraryDiagnosticsProvider);
    final modeState = ref.watch(liveKitVideoProcessingModeControllerProvider);
    final mediaState = ref.watch(liveKitLocalMediaSessionProvider);
    final rawCameraFallback = isRawCameraFallback(modeState, mediaState);
    final request = ref.watch(
      liveClassroomEffectRequestProvider(widget.classroomId),
    );
    final prepared =
        modeState.phase == VideoProcessingModePhase.prepared ||
        (modeState.requestedMode != VirtualBackgroundMode.none &&
            preflightState.surface.hasValue &&
            preflightState.observation !=
                LiveClassroomEffectObservationPhase.observed);
    final activeMode = prepared
        ? modeState.requestedMode
        : modeState.activeMode;
    final capability = ref.watch(videoProcessingCapabilityProvider);
    final blurSupported = capability.canAttemptMode(VirtualBackgroundMode.blur);
    final imageSupported = capability.canAttemptMode(
      VirtualBackgroundMode.image,
    );
    final automaticTrial = ref.watch(
      automaticMaskOwnerTrialControllerProvider(widget.classroomId),
    );
    final busy = _busyAction != null || request.busy || automaticTrial.busy;
    final localSetup = ref.watch(localBackgroundSetupProvider).status;
    final publicationBusy =
        localSetup.supported &&
        _localSetupPublicationBusy(
          ref.watch(
            liveClassroomTeacherPublishControllerProvider(widget.classroomId),
          ),
        );
    final reloadRequired =
        request.failure == LiveBackgroundFailure.moduleReloadRequired ||
        modeState.failureReasonCode?.contains('module_reload_required') ==
            true ||
        preparation.reasonCode == 'module_reload_required';
    final stateFeedback = surfaceState.hasError
        ? surface.text('status.surface_failed')
        : _effectStatus(
            surface,
            modeState,
            request,
            capability,
            preparation: preparation,
            preflight: preflightState,
          );
    final effects = ref.watch(
      liveClassroomVideoEffectsControllerProvider(widget.classroomId),
    );
    final retryMode = request.mode != VirtualBackgroundMode.none
        ? request.mode
        : modeState.requestedMode;
    final canRetry =
        !busy &&
        retryMode != VirtualBackgroundMode.none &&
        (request.phase == LiveClassroomEffectRequestPhase.failed ||
            modeState.phase == VideoProcessingModePhase.failed) &&
        request.failure != LiveBackgroundFailure.moduleReloadRequired &&
        modeState.failureReasonCode?.contains('module_reload_required') !=
            true &&
        (capability.supportsMode(retryMode) ||
            (capability.capabilityFor(retryMode).supportLevel ==
                    VideoProcessingSupportLevel.failedRuntimeInitialization &&
                effects.canRetry));
    final showPreparation = _showsPreparationStatus(modeState, request);
    final feedback = Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _EffectFeedback(
          message: stateFeedback,
          failure:
              request.phase == LiveClassroomEffectRequestPhase.failed ||
              modeState.phase == VideoProcessingModePhase.failed ||
              surfaceState.hasError ||
              preflightState.observation ==
                  LiveClassroomEffectObservationPhase.failed ||
              preflightState.observation ==
                  LiveClassroomEffectObservationPhase.stalled ||
              (showPreparation &&
                  preparation.phase ==
                      LiveClassroomEffectPreparationPhase.failed),
        ),
        if (rawCameraFallback)
          Semantics(
            liveRegion: true,
            child: Text(
              fallbackWarning?.rawCameraRoomVisible ??
                  surface.text('status.camera_fallback'),
              key: const ValueKey<String>('live-background-raw-camera-warning'),
              style: Theme.of(context).textTheme.bodySmall?.copyWith(
                color: Theme.of(context).colorScheme.error,
              ),
            ),
          ),
        if (canRetry)
          TextButton.icon(
            key: liveClassroomVideoEffectsRetryButtonKey,
            onPressed: () => _requestEffect(
              retryMode,
              presenceAssetId: request.presenceAssetId,
              retry: true,
            ),
            style: TextButton.styleFrom(minimumSize: const Size(48, 48)),
            icon: const Icon(Icons.refresh),
            label: Text(surface.action('retry_effect')),
          ),
        if (showPreparation && preparation.canRetry)
          TextButton.icon(
            key: liveClassroomVideoEffectsPreparationRetryButtonKey,
            onPressed: () => withReloadOperation(
              () => ref
                  .read(
                    liveClassroomEffectPreparationControllerProvider.notifier,
                  )
                  .retry(),
            ),
            style: TextButton.styleFrom(minimumSize: const Size(48, 48)),
            icon: const Icon(Icons.refresh),
            label: Text(surface.action('retry_effect')),
          ),
        if (surfaceState.hasError)
          TextButton.icon(
            onPressed: () =>
                ref.read(liveBackgroundSurfaceProvider.notifier).reload(),
            style: TextButton.styleFrom(minimumSize: const Size(48, 48)),
            icon: const Icon(Icons.refresh),
            label: Text(surface.action('retry_surface')),
          ),
        if (kIsWeb)
          AutomaticMaskOwnerTrialControls(
            classroomId: widget.classroomId,
            disabled:
                _busyAction != null || request.busy || localSetup.selected,
          ),
        if (localSetup.supported) ...[
          TextButton.icon(
            key: liveClassroomLocalBackgroundSetupButtonKey,
            onPressed:
                busy ||
                    publicationBusy ||
                    reloadRequired ||
                    automaticTrial.selected
                ? null
                : () => withReloadOperation(_prepareLocalBackground),
            style: TextButton.styleFrom(minimumSize: const Size(48, 48)),
            icon: const Icon(Icons.computer_outlined),
            label: Text(
              _busyAction == 'local-setup'
                  ? 'Förbereder lokal bakgrund…'
                  : 'Förbered lokal bakgrund på Mac',
            ),
          ),
          Text(
            publicationBusy
                ? 'Förbered den lokala bakgrunden innan du börjar sända.'
                : reloadRequired
                ? 'Ladda om sidan när lektionen är avslutad innan du förbereder bakgrunden.'
                : _localSetupMessage ??
                      (localSetup.selected && localSetup.prepared
                          ? 'Lokal bakgrund är redo på den här datorn.'
                          : localSetup.selected
                          ? 'Förbered den lokala bakgrunden igen innan du slår på kameran.'
                          : 'Koppla den här datorn för att använda lokal bakgrund.'),
            key: liveClassroomLocalBackgroundSetupStatusKey,
            style: Theme.of(context).textTheme.bodySmall,
          ),
        ],
      ],
    );
    if (widget.presentation ==
        LiveClassroomVideoEffectsControlsPresentation.presenceSelector) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          _PresenceModeSelector(
            surface: surface,
            activeMode: activeMode,
            prepared: prepared,
            busyAction: _busyAction,
            busy: busy,
            blurSupported: blurSupported,
            imageSupported: imageSupported,
            onDisableProcessing: busy
                ? null
                : () => _requestEffect(VirtualBackgroundMode.none),
            onEnableBlur: busy || !blurSupported
                ? null
                : () => _requestEffect(VirtualBackgroundMode.blur),
            onEnableImage: busy || !imageSupported
                ? null
                : () => _requestEffect(VirtualBackgroundMode.image),
          ),
          const SizedBox(height: 8),
          feedback,
          const SizedBox(height: 10),
          _PresenceBackgroundAssetPanel(
            surface: surface,
            activeBackgroundAssetId:
                request.phase == LiveClassroomEffectRequestPhase.idle &&
                    !prepared
                ? modeState.activeBackgroundImageAsset?.id
                : null,
            library: assets,
            busyAction: _busyAction,
            uploadProgress: _assetUploadProgress,
            status: _assetStatus,
            error: _assetError,
            resolveRenderUrl: _resolvePresenceRenderUrl,
            onUpload: busy ? null : () => _run('asset-upload', _uploadAsset),
            onRefresh: busy
                ? null
                : () => _run('asset-refresh', _refreshAssets),
            onSelect: busy
                ? null
                : (asset) => _run(
                    'asset-select-${asset.presenceAssetId}',
                    () => _selectAsset(asset),
                  ),
            onActivate: busy || !imageSupported
                ? null
                : (asset) => _requestEffect(
                    VirtualBackgroundMode.image,
                    presenceAssetId: asset.presenceAssetId,
                  ),
            onDelete: busy
                ? null
                : (asset) => _run(
                    'asset-delete-${asset.presenceAssetId}',
                    () => _deleteAsset(asset),
                  ),
          ),
        ],
      );
    }

    return DecoratedBox(
      key: liveClassroomVideoEffectsControlsKey,
      decoration: BoxDecoration(
        color: Colors.black.withValues(alpha: 0.72),
        borderRadius: BorderRadius.circular(999),
        border: Border.all(color: Colors.white.withValues(alpha: 0.16)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(6),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Wrap(
              spacing: 6,
              runSpacing: 6,
              children: [
                _EffectButton(
                  surface: surface,
                  prepared: prepared,
                  key: liveClassroomVideoEffectsDisableButtonKey,
                  tooltip: surface.text('tooltip.none'),
                  label: surface.text('action.none'),
                  icon: Icons.hide_image_outlined,
                  active: activeMode == VirtualBackgroundMode.none,
                  busy: busy && _busyAction == 'none',
                  onPressed: busy
                      ? null
                      : () => _requestEffect(VirtualBackgroundMode.none),
                ),
                _EffectButton(
                  surface: surface,
                  prepared: prepared,
                  key: liveClassroomVideoEffectsBlurButtonKey,
                  tooltip: surface.text('tooltip.blur'),
                  unavailableMessage: blurSupported
                      ? null
                      : surface.text('status.blur_unavailable'),
                  label: surface.text('action.blur'),
                  icon: Icons.blur_on_rounded,
                  active: activeMode == VirtualBackgroundMode.blur,
                  busy: busy && _busyAction == 'blur',
                  onPressed: busy || !blurSupported
                      ? null
                      : () => _requestEffect(VirtualBackgroundMode.blur),
                ),
                _EffectButton(
                  surface: surface,
                  prepared: prepared,
                  key: liveClassroomVideoEffectsImageButtonKey,
                  tooltip: surface.text('tooltip.image'),
                  unavailableMessage: imageSupported
                      ? null
                      : surface.text('status.image_unavailable'),
                  label: surface.text('action.image'),
                  icon: Icons.wallpaper_outlined,
                  active: activeMode == VirtualBackgroundMode.image,
                  busy: busy && _busyAction == 'image',
                  onPressed: busy || !imageSupported
                      ? null
                      : () => _requestEffect(VirtualBackgroundMode.image),
                ),
              ],
            ),
            const SizedBox(height: 6),
            feedback,
          ],
        ),
      ),
    );
  }

  bool _currentOperation(
    Object operation,
    String? sessionKey,
    String classroomId,
  ) =>
      mounted &&
      identical(operation, _operation) &&
      widget.classroomId == classroomId &&
      ref.read(authSessionScopeProvider).cacheKey == sessionKey;

  bool _localSetupPublicationBusy(LiveClassroomTeacherPublishState state) =>
      state.hasAnyPublication ||
      switch (state.phase) {
        LiveClassroomTeacherPublishPhase.publishing ||
        LiveClassroomTeacherPublishPhase.republishing ||
        LiveClassroomTeacherPublishPhase.unpublishing => true,
        _ => false,
      };

  Future<void> _prepareLocalBackground() async {
    final classroomId = widget.classroomId;
    final request = ref.read(liveClassroomEffectRequestProvider(classroomId));
    final setup = ref.read(localBackgroundSetupProvider);
    final before = setup.status;
    final modes = ref.read(
      liveKitVideoProcessingModeControllerProvider.notifier,
    );
    final preparation = ref.read(
      liveClassroomEffectPreparationControllerProvider,
    );
    if (_busyAction != null ||
        request.busy ||
        !before.supported ||
        request.failure == LiveBackgroundFailure.moduleReloadRequired ||
        modes.currentState.failureReasonCode?.contains(
              'module_reload_required',
            ) ==
            true ||
        preparation.reasonCode == 'module_reload_required' ||
        _localSetupPublicationBusy(
          ref.read(liveClassroomTeacherPublishControllerProvider(classroomId)),
        )) {
      return;
    }
    final sessionKey = ref.read(authSessionScopeProvider).cacheKey;
    final operation = _operation = Object();
    bool current() => _currentOperation(operation, sessionKey, classroomId);
    final media = ref.read(liveKitLocalMediaSessionProvider.notifier);
    final resume = _localSetupResume ??= (
      mode: modes.currentState,
      resumeCamera: ref.read(liveKitLocalMediaSessionProvider).hasCameraTrack,
    );
    setState(() {
      _busyAction = 'local-setup';
      _localSetupMessage = null;
    });
    var released = false;
    Object? setupError;
    try {
      if (ref.read(liveKitLocalMediaSessionProvider).hasCameraTrack) {
        await media.setCameraEnabled(false);
      }
      if (!current()) return;
      if (ref.read(liveKitLocalMediaSessionProvider).phase ==
              LocalMediaSessionPhase.failed ||
          _localSetupPublicationBusy(
            ref.read(
              liveClassroomTeacherPublishControllerProvider(classroomId),
            ),
          )) {
        throw const LocalBackgroundSetupException('local_setup_busy');
      }
      released = await modes.releaseProcessorForSetup();
      if (!current()) return;
      if (!released) {
        throw const LocalBackgroundSetupException('local_setup_busy');
      }
      try {
        await setup.open();
      } catch (error) {
        setupError = error;
      }
      if (!current()) return;
      final after = setup.status;
      if ((before.selected || after.selected) &&
          !(after.selected && after.prepared)) {
        await media.setCameraEnabled(false);
        if (current()) {
          _localSetupMessage =
              'Kameran är pausad. Förbered den lokala bakgrunden igen för att fortsätta.';
        }
        return;
      }
      switch (resume.mode.requestedMode) {
        case VirtualBackgroundMode.blur:
          await modes.enableBackgroundBlur();
        case VirtualBackgroundMode.image:
          final asset = resume.mode.requestedBackgroundImageAsset;
          if (asset == null) {
            throw const LocalBackgroundSetupException('local_setup_failed');
          }
          await modes.enableBackgroundImageReplacement(asset);
        case VirtualBackgroundMode.none:
        case VirtualBackgroundMode.unsupported:
          break;
      }
      if (!current()) return;
      requireLiveBackgroundOutcome(
        modes.currentState,
        resume.mode.requestedMode,
      );
      if (resume.resumeCamera) {
        await media.setCameraEnabled(true);
        if (!current()) return;
        if (ref.read(liveKitLocalMediaSessionProvider).phase ==
            LocalMediaSessionPhase.failed) {
          throw const LocalBackgroundSetupException('local_setup_failed');
        }
        requireLiveBackgroundOutcome(
          modes.currentState,
          resume.mode.requestedMode,
        );
      }
      _localSetupResume = null;
      _localSetupMessage = setupError != null
          ? _localSetupErrorMessage(setupError)
          : after.selected && after.prepared
          ? 'Lokal bakgrund är redo på den här datorn.'
          : 'Förberedelsen avbröts. Din vanliga bakgrund är kvar.';
    } catch (error) {
      if (current()) {
        await media.setCameraEnabled(false);
        if (current()) {
          _localSetupMessage = released
              ? 'Kameran är pausad. Försök förbereda bakgrunden igen.'
              : _localSetupErrorMessage(error);
        }
      }
    } finally {
      if (mounted && identical(operation, _operation)) {
        if (!current()) {
          _localSetupResume = null;
          _localSetupMessage = null;
        }
        setState(() => _busyAction = null);
      }
    }
  }

  String _localSetupErrorMessage(Object error) {
    final reason = error is LocalBackgroundSetupException
        ? error.reasonCode
        : null;
    return switch (reason) {
      'local_setup_busy' =>
        'Bakgrunden används fortfarande. Vänta en stund och försök igen.',
      'local_setup_unsupported' =>
        'Lokal bakgrund är inte tillgänglig i den här webbläsaren.',
      'local_setup_trial_active' =>
        'Öppna vanliga Aveli för att förbereda lokal bakgrund.',
      _ => 'Förberedelsen kunde inte öppnas. Försök igen.',
    };
  }

  Future<void> _requestEffect(
    VirtualBackgroundMode mode, {
    String? presenceAssetId,
    bool retry = false,
  }) => withReloadOperation(
    () => _requestEffectOwned(
      mode,
      presenceAssetId: presenceAssetId,
      retry: retry,
    ),
  );

  Future<void> _requestEffectOwned(
    VirtualBackgroundMode mode, {
    String? presenceAssetId,
    bool retry = false,
  }) async {
    final provider = liveClassroomEffectRequestProvider(widget.classroomId);
    if (_busyAction != null || ref.read(provider).busy) return;
    _localSetupResume = null;
    _localSetupMessage = null;
    final classroomId = widget.classroomId;
    final sessionKey = ref.read(authSessionScopeProvider).cacheKey;
    final operation = _operation = Object();
    final scopeContainer = ProviderScope.containerOf(context, listen: false);
    final attempt = ref
        .read(liveBackgroundRuntimeRepositoryProvider)
        .beginAttempt(
          mode: mode.name,
          stage: 'effect',
          retry: retry,
          isCurrent: () =>
              mounted &&
              scopeContainer.read(authSessionScopeProvider).cacheKey ==
                  sessionKey,
        );
    _effectAttempt = attempt;
    final preflight = ref.read(
      liveClassroomPreflightControllerProvider(classroomId).notifier,
    );
    _syncPreflightContext();
    final preflightToken = attempt.usesV2
        ? preflight.beginEffectAttempt(
            mode,
            attempt,
            stage: mode == VirtualBackgroundMode.image ? 'library' : 'effect',
          )
        : null;
    _preflightToken = preflightToken;
    setState(() => _busyAction = mode.name);
    ref.read(provider.notifier).state = LiveClassroomEffectRequest(
      mode: mode,
      presenceAssetId: presenceAssetId,
      phase: mode == VirtualBackgroundMode.image
          ? LiveClassroomEffectRequestPhase.libraryLoading
          : LiveClassroomEffectRequestPhase.activating,
    );
    try {
      final effects = ref.read(
        liveClassroomVideoEffectsControllerProvider(classroomId),
      );
      await effects.withDiagnosticAttempt(attempt, () async {
        switch (mode) {
          case VirtualBackgroundMode.none:
            await _disableProcessing();
          case VirtualBackgroundMode.blur:
            await _enableBlur(retry: retry);
          case VirtualBackgroundMode.image:
            await _enableImage(retry: retry, presenceAssetId: presenceAssetId);
          case VirtualBackgroundMode.unsupported:
            throw const LiveBackgroundEffectFailure(
              LiveBackgroundFailure.unavailable,
            );
        }
      });
      if (!_currentOperation(operation, sessionKey, classroomId)) {
        if (preflightToken != null) {
          preflight.cancelEffectAttempt(preflightToken);
        }
        attempt.finish('superseded');
        return;
      }
      final state = ref.read(liveKitVideoProcessingModeControllerProvider);
      requireLiveBackgroundOutcome(state, mode);
      if (preflightToken != null) {
        _syncPreflightContext();
        await preflight.completeEffectStart(
          preflightToken,
          prepared: state.phase == VideoProcessingModePhase.prepared,
        );
        if (!_currentOperation(operation, sessionKey, classroomId)) {
          preflight.cancelEffectAttempt(preflightToken);
          attempt.finish('superseded');
          return;
        }
        final failure = preflight.failureForEffectAttempt(preflightToken);
        if (failure != null) throw LiveBackgroundEffectFailure(failure);
      }
      ref.read(provider.notifier).state = LiveClassroomEffectRequest(
        mode: mode,
        presenceAssetId: presenceAssetId,
      );
      if (preflightToken == null) {
        attempt.finish(
          state.phase == VideoProcessingModePhase.prepared
              ? 'prepared'
              : 'succeeded',
        );
      }
    } on TeacherPresenceAssetRequestSuperseded {
      if (preflightToken != null) preflight.cancelEffectAttempt(preflightToken);
      attempt.finish('superseded');
      if (_currentOperation(operation, sessionKey, classroomId)) {
        ref.read(provider.notifier).state = const LiveClassroomEffectRequest();
      }
    } catch (error) {
      final failure = classifyLiveBackgroundFailure(error);
      if (preflightToken != null) {
        preflight.failEffectStart(
          preflightToken,
          failure,
          stage:
              ref.read(provider).phase ==
                  LiveClassroomEffectRequestPhase.libraryLoading
              ? 'library'
              : 'effect',
        );
      } else {
        attempt.finish('failed', failure: failure);
      }
      if (_currentOperation(operation, sessionKey, classroomId)) {
        final libraryFailure =
            ref.read(provider).phase ==
            LiveClassroomEffectRequestPhase.libraryLoading;
        ref.read(provider.notifier).state = LiveClassroomEffectRequest(
          mode: mode,
          presenceAssetId: presenceAssetId,
          phase: LiveClassroomEffectRequestPhase.failed,
          failure: failure,
          libraryFailure: libraryFailure,
        );
      }
    } finally {
      if (identical(_preflightToken, preflightToken)) _preflightToken = null;
      if (identical(_effectAttempt, attempt)) _effectAttempt = null;
      if (mounted && identical(operation, _operation)) {
        setState(() => _busyAction = null);
      }
    }
  }

  Future<void> _run(String action, Future<void> Function() operation) =>
      withReloadOperation(() => _runOwned(action, operation));

  Future<void> _runOwned(
    String action,
    Future<void> Function() operation,
  ) async {
    if (_busyAction != null) return;
    setState(() => _busyAction = action);
    try {
      await operation();
    } on TeacherPresenceAssetRequestSuperseded {
    } catch (_) {
      if (mounted) {
        final message = ref
            .read(liveBackgroundSurfaceProvider)
            .valueOrNull
            ?.text('status.library_failed');
        if (message != null) setState(() => _assetError = message);
      }
    } finally {
      if (mounted) setState(() => _busyAction = null);
    }
  }

  Future<void> _disableProcessing() {
    return _activateModeThenRun(
      mode: TeacherPresenceMode.liveCamera,
      operation: () => ref
          .read(liveClassroomVideoEffectsControllerProvider(widget.classroomId))
          .disableProcessing(),
    );
  }

  Future<void> _enableBlur({bool retry = false}) {
    return _activateModeThenRun(
      mode: TeacherPresenceMode.blur,
      operation: () {
        final effects = ref.read(
          liveClassroomVideoEffectsControllerProvider(widget.classroomId),
        );
        return retry
            ? effects.retryBackgroundBlur()
            : effects.enableBackgroundBlur();
      },
    );
  }

  bool _isCurrentAssetRequest(
    TeacherPresenceAssetsController controller,
    Object request,
    String classroomId,
  ) {
    return mounted &&
        widget.classroomId == classroomId &&
        identical(
          ref.read(teacherPresenceAssetsControllerProvider.notifier),
          controller,
        ) &&
        controller.isCurrentRequest(request);
  }

  void _requireCurrentEffectObservation(Object? token) {
    if (token == null) return;
    if (!mounted || !identical(token, _preflightToken)) {
      throw const TeacherPresenceAssetRequestSuperseded();
    }
    final failure = _preflight?.failureForEffectAttempt(token);
    if (failure != null) throw LiveBackgroundEffectFailure(failure);
  }

  Future<void> _enableImage({
    bool retry = false,
    String? presenceAssetId,
  }) async {
    final observationToken = _preflightToken;
    final classroomId = widget.classroomId;
    final controller = ref.read(
      teacherPresenceAssetsControllerProvider.notifier,
    );
    var request = controller.requestIdentity;
    final TeacherPresenceAssetLibrary library;
    try {
      if (retry && ref.read(teacherPresenceAssetsControllerProvider).hasError) {
        final refresh = controller.refresh();
        request = controller.requestIdentity;
        await refresh;
      }
      library = await ref.read(teacherPresenceAssetsControllerProvider.future);
    } catch (_) {
      if (!_isCurrentAssetRequest(controller, request, classroomId)) {
        throw const TeacherPresenceAssetRequestSuperseded();
      }
      rethrow;
    }
    if (!_isCurrentAssetRequest(controller, request, classroomId)) {
      throw const TeacherPresenceAssetRequestSuperseded();
    }
    _requireCurrentEffectObservation(observationToken);
    if (observationToken != null) {
      _preflight?.progressEffectAttempt(observationToken, stage: 'image');
    }
    final asset = presenceAssetId == null
        ? library.backgroundCandidate
        : library.assetById(presenceAssetId);
    if (presenceAssetId != null && (asset == null || !asset.canActivate)) {
      throw const LiveBackgroundEffectFailure(
        LiveBackgroundFailure.unavailable,
      );
    }
    final effectRequest = ref.read(
      liveClassroomEffectRequestProvider(classroomId),
    );
    ref
        .read(liveClassroomEffectRequestProvider(classroomId).notifier)
        .state = LiveClassroomEffectRequest(
      mode: VirtualBackgroundMode.image,
      presenceAssetId: effectRequest.presenceAssetId,
      phase: LiveClassroomEffectRequestPhase.activating,
    );
    if (asset == null) {
      final effects = ref.read(
        liveClassroomVideoEffectsControllerProvider(classroomId),
      );
      await (retry
          ? effects.retryBackgroundImageReplacement()
          : effects.enableBackgroundImageReplacement());
      return;
    }
    await _activatePresenceBackground(asset, retry: retry);
  }

  Future<void> _activateModeThenRun({
    required TeacherPresenceMode mode,
    required Future<void> Function() operation,
  }) async {
    final observationToken = _preflightToken;
    final classroomId = widget.classroomId;
    final controller = ref.read(
      teacherPresenceAssetsControllerProvider.notifier,
    );
    final activation = controller.activateMode(mode);
    final request = controller.requestIdentity;
    await activation;
    if (!_isCurrentAssetRequest(controller, request, classroomId)) {
      throw const TeacherPresenceAssetRequestSuperseded();
    }
    _requireCurrentEffectObservation(observationToken);
    await operation();
  }

  Future<void> _activatePresenceBackground(
    TeacherPresenceAssetProjection asset, {
    bool retry = false,
  }) async {
    final observationToken = _preflightToken;
    final classroomId = widget.classroomId;
    final controller = ref.read(
      teacherPresenceAssetsControllerProvider.notifier,
    );
    final activation = controller.activateMode(
      TeacherPresenceMode.background,
      presenceAssetId: asset.presenceAssetId,
    );
    final request = controller.requestIdentity;
    final activated = await activation;
    if (!_isCurrentAssetRequest(controller, request, classroomId)) {
      throw const TeacherPresenceAssetRequestSuperseded();
    }
    _requireCurrentEffectObservation(observationToken);
    final effectiveAsset = activated ?? asset;
    final renderUrl = effectiveAsset.renderUrl;
    if (renderUrl == null || renderUrl.trim().isEmpty) {
      throw StateError('Närvarobilden är inte klar.');
    }
    final background = BackgroundImageAsset(
      id: effectiveAsset.presenceAssetId,
      imageUrl: controller.resolveRenderUrl(renderUrl),
      description: effectiveAsset.displayName ?? 'Lärarens bakgrundsbild',
    );
    final effects = ref.read(
      liveClassroomVideoEffectsControllerProvider(classroomId),
    );
    await (retry
        ? effects.retryBackgroundImageReplacement(background)
        : effects.enableBackgroundImageReplacement(background));
  }

  Future<void> _uploadAsset() async {
    final picked = await pickPresenceAssetImageFile();
    if (!mounted) return;
    if (picked == null) {
      setState(() {
        _assetStatus = 'Ingen bild vald.';
        _assetError = null;
      });
      return;
    }
    setState(() {
      _assetUploadProgress = 0.0;
      _assetStatus = 'Laddar upp bakgrundsbild…';
      _assetError = null;
    });
    try {
      final result = await ref
          .read(teacherPresenceAssetsControllerProvider.notifier)
          .uploadImage(
            file: picked,
            onProgress: (sent, total) {
              if (!mounted) return;
              final fraction = total <= 0 ? 0.0 : sent / total;
              setState(() {
                _assetUploadProgress = fraction.clamp(0.0, 1.0);
              });
            },
          );
      if (!mounted) return;
      final status = switch (result.status) {
        TeacherPresenceAssetUploadReadinessStatus.ready => 'Klar att använda.',
        TeacherPresenceAssetUploadReadinessStatus.processing =>
          'Uppladdad. Görs klar…',
        TeacherPresenceAssetUploadReadinessStatus.terminalFailure =>
          'Bakgrundsbilden kunde inte göras klar.',
      };
      setState(() {
        _assetUploadProgress = 1.0;
        _assetStatus = status;
        _assetError =
            result.status ==
                TeacherPresenceAssetUploadReadinessStatus.terminalFailure
            ? status
            : null;
      });
    } on TeacherPresenceAssetRequestSuperseded {
      rethrow;
    } catch (_) {
      if (!mounted) return;
      const message = 'Bakgrundsbilden kunde inte laddas upp. Försök igen.';
      setState(() {
        _assetError = message;
        _assetStatus = message;
      });
      showSnack(context, message);
    }
  }

  Future<void> _refreshAssets() async {
    await ref.read(teacherPresenceAssetsControllerProvider.notifier).refresh();
    if (!mounted) return;
    setState(() {
      _assetStatus = null;
      _assetError = null;
      _assetUploadProgress = 0.0;
    });
  }

  Future<void> _selectAsset(TeacherPresenceAssetProjection asset) async {
    final provider = liveClassroomEffectRequestProvider(widget.classroomId);
    final sessionKey = ref.read(authSessionScopeProvider).cacheKey;
    await ref
        .read(teacherPresenceAssetsControllerProvider.notifier)
        .selectAsset(asset.presenceAssetId);
    if (mounted && ref.read(authSessionScopeProvider).cacheKey == sessionKey) {
      ref.read(provider.notifier).state = const LiveClassroomEffectRequest();
    }
  }

  Future<void> _deleteAsset(TeacherPresenceAssetProjection asset) async {
    await ref
        .read(teacherPresenceAssetsControllerProvider.notifier)
        .removeAsset(asset.presenceAssetId);
  }

  String _resolvePresenceRenderUrl(String renderUrl) {
    return ref
        .read(teacherPresenceAssetsControllerProvider.notifier)
        .resolveRenderUrl(renderUrl);
  }
}

class _PresenceModeSelector extends StatelessWidget {
  const _PresenceModeSelector({
    required this.surface,
    required this.activeMode,
    this.prepared = false,
    required this.busyAction,
    required this.busy,
    required this.blurSupported,
    required this.imageSupported,
    required this.onDisableProcessing,
    required this.onEnableBlur,
    required this.onEnableImage,
  });

  final LiveBackgroundSurface surface;
  final VirtualBackgroundMode activeMode;
  final bool prepared;
  final String? busyAction;
  final bool busy;
  final bool blurSupported;
  final bool imageSupported;
  final VoidCallback? onDisableProcessing;
  final VoidCallback? onEnableBlur;
  final VoidCallback? onEnableImage;

  @override
  Widget build(BuildContext context) {
    return DecoratedBox(
      key: liveClassroomVideoEffectsControlsKey,
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.05),
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: Colors.white.withValues(alpha: 0.12)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(10),
        child: LayoutBuilder(
          builder: (context, constraints) {
            final largeText = _usesLargeText(context);
            final wide = constraints.maxWidth >= 520 && !largeText;
            final buttons = [
              _PresenceModeButton(
                surface: surface,
                key: liveClassroomVideoEffectsDisableButtonKey,
                tooltip: surface.text('tooltip.none'),
                icon: Icons.videocam_outlined,
                label: surface.text('action.camera'),
                helper: activeMode == VirtualBackgroundMode.none
                    ? surface.text('helper.none')
                    : surface.text('helper.none'),
                active: activeMode == VirtualBackgroundMode.none,
                busy: busy && busyAction == 'none',
                onPressed: onDisableProcessing,
              ),
              _PresenceModeButton(
                surface: surface,
                key: liveClassroomVideoEffectsBlurButtonKey,
                tooltip: surface.text('tooltip.blur'),
                icon: Icons.blur_on_rounded,
                label: surface.text('action.blur'),
                helper: !blurSupported
                    ? surface.text('state.unavailable')
                    : activeMode == VirtualBackgroundMode.blur
                    ? surface.text(prepared ? 'state.selected' : 'state.active')
                    : surface.text('tooltip.blur'),
                unavailableMessage: blurSupported
                    ? null
                    : surface.text('status.blur_unavailable'),
                active: activeMode == VirtualBackgroundMode.blur,
                busy: busy && busyAction == 'blur',
                onPressed: onEnableBlur,
              ),
              _PresenceModeButton(
                surface: surface,
                key: liveClassroomVideoEffectsImageButtonKey,
                tooltip: surface.text('tooltip.image'),
                icon: Icons.wallpaper_outlined,
                label: surface.text('action.image'),
                helper: !imageSupported
                    ? surface.text('state.unavailable')
                    : activeMode == VirtualBackgroundMode.image
                    ? surface.text(prepared ? 'state.selected' : 'state.active')
                    : surface.text('helper.image'),
                unavailableMessage: imageSupported
                    ? null
                    : surface.text('status.image_unavailable'),
                active: activeMode == VirtualBackgroundMode.image,
                busy: busy && busyAction == 'image',
                onPressed: onEnableImage,
              ),
            ];
            if (wide) {
              return Row(
                children: [
                  for (var index = 0; index < buttons.length; index++) ...[
                    if (index > 0) const SizedBox(width: 8),
                    Expanded(child: buttons[index]),
                  ],
                ],
              );
            }
            return Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                for (var index = 0; index < buttons.length; index++) ...[
                  if (index > 0) const SizedBox(height: 8),
                  buttons[index],
                ],
              ],
            );
          },
        ),
      ),
    );
  }
}

class _PresenceModeButton extends StatelessWidget {
  const _PresenceModeButton({
    super.key,
    required this.surface,
    required this.tooltip,
    required this.icon,
    required this.label,
    required this.helper,
    this.unavailableMessage,
    required this.active,
    required this.busy,
    required this.onPressed,
  });

  final LiveBackgroundSurface surface;
  final String tooltip;
  final IconData icon;
  final String label;
  final String helper;
  final String? unavailableMessage;
  final bool active;
  final bool busy;
  final VoidCallback? onPressed;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final largeText = _usesLargeText(context);
    final activeColor = theme.colorScheme.primary;
    final borderColor = active
        ? activeColor.withValues(alpha: 0.78)
        : Colors.white.withValues(alpha: 0.12);
    final foregroundColor = active
        ? theme.colorScheme.onPrimaryContainer
        : theme.colorScheme.onSurface.withValues(alpha: 0.84);
    return Semantics(
      button: true,
      selected: active,
      enabled: onPressed != null && !busy,
      label: label,
      value: busy ? surface.text('state.busy') : helper,
      child: Tooltip(
        message: unavailableMessage ?? tooltip,
        child: Material(
          color: active
              ? activeColor.withValues(alpha: 0.20)
              : Colors.black.withValues(alpha: 0.12),
          borderRadius: BorderRadius.circular(12),
          child: InkWell(
            onTap: busy ? null : onPressed,
            focusColor: activeColor.withValues(alpha: 0.24),
            borderRadius: BorderRadius.circular(12),
            child: ConstrainedBox(
              constraints: const BoxConstraints(minHeight: 48),
              child: DecoratedBox(
                decoration: BoxDecoration(
                  borderRadius: BorderRadius.circular(12),
                  border: Border.all(color: borderColor),
                ),
                child: Padding(
                  padding: const EdgeInsets.symmetric(
                    horizontal: 12,
                    vertical: 10,
                  ),
                  child: Row(
                    children: [
                      if (busy)
                        SizedBox(
                          width: 20,
                          height: 20,
                          child: CircularProgressIndicator(
                            strokeWidth: 2,
                            color: foregroundColor,
                          ),
                        )
                      else
                        Icon(icon, size: 20, color: foregroundColor),
                      const SizedBox(width: 10),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Text(
                              label,
                              maxLines: largeText ? null : 1,
                              overflow: largeText
                                  ? TextOverflow.visible
                                  : TextOverflow.ellipsis,
                              style: theme.textTheme.labelLarge?.copyWith(
                                color: foregroundColor,
                                fontWeight: FontWeight.w800,
                              ),
                            ),
                            const SizedBox(height: 2),
                            Text(
                              helper,
                              maxLines: largeText ? null : 1,
                              overflow: largeText
                                  ? TextOverflow.visible
                                  : TextOverflow.ellipsis,
                              style: theme.textTheme.labelSmall?.copyWith(
                                color: foregroundColor.withValues(alpha: 0.82),
                              ),
                            ),
                          ],
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class _PresenceBackgroundAssetPanel extends StatelessWidget {
  const _PresenceBackgroundAssetPanel({
    required this.surface,
    required this.activeBackgroundAssetId,
    required this.library,
    required this.busyAction,
    required this.uploadProgress,
    required this.status,
    required this.error,
    required this.resolveRenderUrl,
    required this.onUpload,
    required this.onRefresh,
    required this.onSelect,
    required this.onActivate,
    required this.onDelete,
  });

  final LiveBackgroundSurface surface;
  final String? activeBackgroundAssetId;
  final AsyncValue<TeacherPresenceAssetLibrary> library;
  final String? busyAction;
  final double uploadProgress;
  final String? status;
  final String? error;
  final String Function(String renderUrl) resolveRenderUrl;
  final VoidCallback? onUpload;
  final VoidCallback? onRefresh;
  final void Function(TeacherPresenceAssetProjection asset)? onSelect;
  final void Function(TeacherPresenceAssetProjection asset)? onActivate;
  final void Function(TeacherPresenceAssetProjection asset)? onDelete;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final largeText = _usesLargeText(context);
    final refreshAction = IconButton(
      key: teacherPresenceAssetRefreshButtonKey,
      tooltip: surface.action('refresh_library'),
      constraints: const BoxConstraints(minWidth: 48, minHeight: 48),
      onPressed: onRefresh,
      icon: const Icon(Icons.refresh_rounded),
    );
    final uploadAction = OutlinedButton.icon(
      key: teacherPresenceAssetUploadButtonKey,
      style: OutlinedButton.styleFrom(minimumSize: const Size(0, 48)),
      onPressed: onUpload,
      icon: busyAction == 'asset-upload'
          ? const SizedBox(
              width: 16,
              height: 16,
              child: CircularProgressIndicator(strokeWidth: 2),
            )
          : const Icon(Icons.upload_file_rounded, size: 18),
      label: const Text('Ladda upp'),
    );
    return DecoratedBox(
      key: teacherPresenceAssetsPanelKey,
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.05),
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: Colors.white.withValues(alpha: 0.12)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(10),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            if (largeText)
              Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Text(
                    surface.text('title'),
                    style: theme.textTheme.titleSmall?.copyWith(
                      color: theme.colorScheme.onSurface,
                      fontWeight: FontWeight.w800,
                    ),
                  ),
                  const SizedBox(height: 8),
                  Wrap(
                    spacing: 8,
                    runSpacing: 8,
                    children: [refreshAction, uploadAction],
                  ),
                ],
              )
            else
              Row(
                children: [
                  Expanded(
                    child: Text(
                      surface.text('title'),
                      style: theme.textTheme.titleSmall?.copyWith(
                        color: theme.colorScheme.onSurface,
                        fontWeight: FontWeight.w800,
                      ),
                    ),
                  ),
                  refreshAction,
                  const SizedBox(width: 4),
                  uploadAction,
                ],
              ),
            if (status != null || error != null) ...[
              const SizedBox(height: 8),
              Semantics(
                role: SemanticsRole.status,
                label: error ?? status!,
                child: ExcludeSemantics(
                  child: Text(
                    error ?? status!,
                    style: theme.textTheme.bodySmall?.copyWith(
                      color: error == null
                          ? theme.colorScheme.onSurface.withValues(alpha: 0.82)
                          : theme.colorScheme.error,
                    ),
                  ),
                ),
              ),
            ],
            if (busyAction == 'asset-upload' && uploadProgress > 0) ...[
              const SizedBox(height: 8),
              LinearProgressIndicator(value: uploadProgress),
            ],
            const SizedBox(height: 10),
            library.when(
              data: (value) {
                if (value.assets.isEmpty) {
                  return _PresenceAssetEmptyState(
                    fallbackUrl: value.systemFallback.renderUrl,
                    resolveRenderUrl: resolveRenderUrl,
                  );
                }
                return LayoutBuilder(
                  builder: (context, constraints) {
                    final columns = largeText || constraints.maxWidth < 360
                        ? 1
                        : constraints.maxWidth >= 620
                        ? 3
                        : 2;
                    return GridView.builder(
                      shrinkWrap: true,
                      physics: const NeverScrollableScrollPhysics(),
                      itemCount: value.assets.length,
                      gridDelegate: SliverGridDelegateWithFixedCrossAxisCount(
                        crossAxisCount: columns,
                        crossAxisSpacing: 8,
                        mainAxisSpacing: 8,
                        mainAxisExtent: largeText ? 276 : 196,
                      ),
                      itemBuilder: (context, index) {
                        final asset = value.assets[index];
                        return _PresenceAssetTile(
                          surface: surface,
                          asset: asset,
                          active:
                              activeBackgroundAssetId == asset.presenceAssetId,
                          busyAction: busyAction,
                          resolveRenderUrl: resolveRenderUrl,
                          onSelect: onSelect == null || !asset.canActivate
                              ? null
                              : () => onSelect!(asset),
                          onActivate: onActivate == null || !asset.canActivate
                              ? null
                              : () => onActivate!(asset),
                          onDelete: onDelete == null || asset.active
                              ? null
                              : () => onDelete!(asset),
                        );
                      },
                    );
                  },
                );
              },
              loading: () => Semantics(
                role: SemanticsRole.status,
                label: surface.text('status.library_loading'),
                child: const ExcludeSemantics(
                  child: SizedBox(
                    height: 72,
                    child: Center(
                      child: CircularProgressIndicator(strokeWidth: 2),
                    ),
                  ),
                ),
              ),
              error: (_, _) => Semantics(
                role: SemanticsRole.status,
                label: surface.text('status.library_failed'),
                child: ExcludeSemantics(
                  child: Text(
                    surface.text('status.library_failed'),
                    style: theme.textTheme.bodySmall?.copyWith(
                      color: theme.colorScheme.error,
                    ),
                  ),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _PresenceAssetEmptyState extends StatelessWidget {
  const _PresenceAssetEmptyState({
    required this.fallbackUrl,
    required this.resolveRenderUrl,
  });

  final String fallbackUrl;
  final String Function(String renderUrl) resolveRenderUrl;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Row(
      children: [
        ClipRRect(
          borderRadius: BorderRadius.circular(8),
          child: SizedBox(
            width: 76,
            height: 54,
            child: AppNetworkImage(
              url: resolveRenderUrl(fallbackUrl),
              fit: BoxFit.cover,
              error: _PresenceImagePlaceholder(
                icon: Icons.wallpaper_outlined,
                color: theme.colorScheme.onSurface.withValues(alpha: 0.54),
              ),
            ),
          ),
        ),
        const SizedBox(width: 10),
        Expanded(
          child: Text(
            'Standardbakgrund',
            maxLines: _usesLargeText(context) ? null : 1,
            overflow: _usesLargeText(context)
                ? TextOverflow.visible
                : TextOverflow.ellipsis,
            style: theme.textTheme.bodyMedium?.copyWith(
              color: theme.colorScheme.onSurface.withValues(alpha: 0.84),
              fontWeight: FontWeight.w700,
            ),
          ),
        ),
      ],
    );
  }
}

class _PresenceAssetTile extends StatelessWidget {
  const _PresenceAssetTile({
    required this.surface,
    required this.asset,
    required this.active,
    required this.busyAction,
    required this.resolveRenderUrl,
    required this.onSelect,
    required this.onActivate,
    required this.onDelete,
  });

  final LiveBackgroundSurface surface;
  final TeacherPresenceAssetProjection asset;
  final bool active;
  final String? busyAction;
  final String Function(String renderUrl) resolveRenderUrl;
  final VoidCallback? onSelect;
  final VoidCallback? onActivate;
  final VoidCallback? onDelete;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final largeText = _usesLargeText(context);
    final selected = asset.selected || asset.active;
    final displayName = asset.displayName ?? 'Bakgrundsbild';
    final renderUrl = asset.renderUrl;
    final borderColor = active
        ? theme.colorScheme.primary
        : selected
        ? theme.colorScheme.secondary
        : Colors.white.withValues(alpha: 0.12);
    final busy = busyAction?.endsWith(asset.presenceAssetId) == true;
    return Semantics(
      container: true,
      explicitChildNodes: true,
      label: 'Bakgrundsbild: $displayName',
      selected: selected || active,
      value: active
          ? surface.text('state.active')
          : selected
          ? surface.text('state.selected')
          : asset.canActivate
          ? 'Klar att använda'
          : 'Görs klar',
      child: DecoratedBox(
        key: ValueKey<String>(
          'teacher-presence-asset-${asset.presenceAssetId}',
        ),
        decoration: BoxDecoration(
          color: active
              ? theme.colorScheme.primary.withValues(alpha: 0.16)
              : Colors.black.withValues(alpha: 0.12),
          borderRadius: BorderRadius.circular(10),
          border: Border.all(color: borderColor, width: active ? 1.5 : 1),
        ),
        child: Padding(
          padding: const EdgeInsets.all(8),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Expanded(
                child: ClipRRect(
                  borderRadius: BorderRadius.circular(8),
                  child: renderUrl == null || renderUrl.trim().isEmpty
                      ? _PresenceImagePlaceholder(
                          icon: Icons.hourglass_top_rounded,
                          color: theme.colorScheme.onSurface.withValues(
                            alpha: 0.54,
                          ),
                        )
                      : AppNetworkImage(
                          url: resolveRenderUrl(renderUrl),
                          fit: BoxFit.cover,
                          error: _PresenceImagePlaceholder(
                            icon: Icons.broken_image_outlined,
                            color: theme.colorScheme.error,
                          ),
                        ),
                ),
              ),
              const SizedBox(height: 8),
              Row(
                children: [
                  Expanded(
                    child: Text(
                      displayName,
                      maxLines: largeText ? 2 : 1,
                      overflow: TextOverflow.ellipsis,
                      style: theme.textTheme.labelMedium?.copyWith(
                        color: theme.colorScheme.onSurface,
                        fontWeight: FontWeight.w800,
                      ),
                    ),
                  ),
                  if (active)
                    Icon(
                      Icons.radio_button_checked_rounded,
                      size: 16,
                      color: theme.colorScheme.primary,
                    )
                  else if (selected)
                    Icon(
                      Icons.check_circle_outline_rounded,
                      size: 16,
                      color: theme.colorScheme.secondary,
                    ),
                ],
              ),
              const SizedBox(height: 4),
              Row(
                children: [
                  Icon(
                    asset.canActivate
                        ? Icons.check_circle_rounded
                        : Icons.hourglass_top_rounded,
                    size: 13,
                    color: asset.canActivate
                        ? theme.colorScheme.tertiary
                        : theme.colorScheme.onSurface.withValues(alpha: 0.58),
                  ),
                  const SizedBox(width: 4),
                  Expanded(
                    child: Text(
                      asset.canActivate ? 'Klar' : 'Görs klar',
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: theme.textTheme.labelSmall?.copyWith(
                        color: asset.canActivate
                            ? theme.colorScheme.tertiary
                            : theme.colorScheme.onSurface.withValues(
                                alpha: 0.62,
                              ),
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 4),
              Row(
                children: [
                  _PresenceAssetIconAction(
                    tooltip: 'Välj $displayName',
                    icon: Icons.check_rounded,
                    busy: busyAction == 'asset-select-${asset.presenceAssetId}',
                    onPressed: onSelect,
                  ),
                  _PresenceAssetIconAction(
                    tooltip: 'Aktivera $displayName',
                    icon: Icons.play_arrow_rounded,
                    busy:
                        busyAction == 'asset-activate-${asset.presenceAssetId}',
                    onPressed: onActivate,
                  ),
                  const Spacer(),
                  _PresenceAssetIconAction(
                    tooltip: asset.active
                        ? surface.text('state.selected')
                        : 'Ta bort $displayName',
                    icon: asset.active
                        ? Icons.lock_outline_rounded
                        : Icons.delete_outline_rounded,
                    busy: busyAction == 'asset-delete-${asset.presenceAssetId}',
                    onPressed: onDelete,
                  ),
                  if (busy)
                    const Padding(
                      padding: EdgeInsets.only(left: 4),
                      child: SizedBox(
                        width: 14,
                        height: 14,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      ),
                    ),
                ],
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _PresenceAssetIconAction extends StatelessWidget {
  const _PresenceAssetIconAction({
    required this.tooltip,
    required this.icon,
    required this.busy,
    required this.onPressed,
  });

  final String tooltip;
  final IconData icon;
  final bool busy;
  final VoidCallback? onPressed;

  @override
  Widget build(BuildContext context) {
    return IconButton(
      tooltip: tooltip,
      constraints: const BoxConstraints(minWidth: 48, minHeight: 48),
      iconSize: 18,
      onPressed: busy ? null : onPressed,
      icon: busy
          ? const SizedBox(
              width: 14,
              height: 14,
              child: CircularProgressIndicator(strokeWidth: 2),
            )
          : Icon(icon),
    );
  }
}

class _PresenceImagePlaceholder extends StatelessWidget {
  const _PresenceImagePlaceholder({required this.icon, required this.color});

  final IconData icon;
  final Color color;

  @override
  Widget build(BuildContext context) {
    return ColoredBox(
      color: Colors.black.withValues(alpha: 0.16),
      child: Center(child: Icon(icon, size: 24, color: color)),
    );
  }
}

class _EffectButton extends StatelessWidget {
  const _EffectButton({
    super.key,
    required this.surface,
    required this.tooltip,
    this.unavailableMessage,
    required this.label,
    required this.icon,
    required this.active,
    this.prepared = false,
    required this.busy,
    required this.onPressed,
  });

  final LiveBackgroundSurface surface;
  final String tooltip;
  final String? unavailableMessage;
  final String label;
  final IconData icon;
  final bool active;
  final bool prepared;
  final bool busy;
  final VoidCallback? onPressed;

  @override
  Widget build(BuildContext context) {
    final color = active ? Colors.white : Colors.white.withValues(alpha: 0.9);
    return Semantics(
      button: true,
      selected: active,
      enabled: onPressed != null,
      value: busy
          ? surface.text('state.busy')
          : active
          ? surface.text(prepared ? 'state.selected' : 'state.active')
          : surface.text('state.inactive'),
      child: Tooltip(
        message: unavailableMessage ?? tooltip,
        child: OutlinedButton.icon(
          onPressed: onPressed,
          style:
              OutlinedButton.styleFrom(
                foregroundColor: color,
                disabledForegroundColor: Colors.white.withValues(alpha: 0.62),
                backgroundColor: Colors.white.withValues(
                  alpha: active ? 0.14 : 0.04,
                ),
                minimumSize: const Size(0, 48),
                padding: const EdgeInsets.symmetric(
                  horizontal: 12,
                  vertical: 9,
                ),
              ).copyWith(
                overlayColor: WidgetStateProperty.resolveWith((states) {
                  if (states.contains(WidgetState.focused)) {
                    return Colors.white.withValues(alpha: 0.22);
                  }
                  return null;
                }),
                side: WidgetStateProperty.resolveWith((states) {
                  final focused = states.contains(WidgetState.focused);
                  return BorderSide(
                    color: Colors.white.withValues(
                      alpha: focused ? 0.9 : (active ? 0.3 : 0.2),
                    ),
                    width: focused ? 2 : 1,
                  );
                }),
              ),
          icon: busy
              ? const SizedBox(
                  width: 17,
                  height: 17,
                  child: CircularProgressIndicator(strokeWidth: 2),
                )
              : Icon(active ? Icons.check_circle_rounded : icon, size: 19),
          label: Text(
            busy ? surface.text('state.changing') : label,
            style: const TextStyle(fontWeight: FontWeight.w800),
          ),
        ),
      ),
    );
  }
}

class _EffectFeedback extends StatelessWidget {
  const _EffectFeedback({required this.message, required this.failure});

  final String message;
  final bool failure;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Semantics(
      role: SemanticsRole.status,
      label: message,
      child: ExcludeSemantics(
        child: Text(
          message,
          key: liveClassroomVideoEffectsFeedbackKey,
          style: theme.textTheme.labelSmall?.copyWith(
            color: failure
                ? theme.colorScheme.error
                : theme.colorScheme.onSurface.withValues(alpha: 0.84),
            height: 1.35,
          ),
        ),
      ),
    );
  }
}

bool _usesLargeText(BuildContext context) {
  return MediaQuery.textScalerOf(context).scale(14) >= 22.4;
}

String _effectStatus(
  LiveBackgroundSurface surface,
  VideoProcessingModeState state,
  LiveClassroomEffectRequest request,
  VideoProcessingCapability capability, {
  LiveClassroomEffectPreparationState? preparation,
  LiveClassroomPreflightState? preflight,
}) {
  if (request.failure == LiveBackgroundFailure.moduleReloadRequired ||
      state.failureReasonCode?.contains('module_reload_required') == true) {
    return surface.text('status.reload_required');
  }
  final observationFailed =
      preflight?.observation == LiveClassroomEffectObservationPhase.failed ||
      preflight?.observation == LiveClassroomEffectObservationPhase.stalled;
  if (!observationFailed &&
      request.phase == LiveClassroomEffectRequestPhase.libraryLoading) {
    return surface.text('status.library_loading');
  }
  if (!observationFailed &&
      request.phase == LiveClassroomEffectRequestPhase.activating) {
    return surface.text('status.processor_loading');
  }
  final observationSurface = preflight?.surface.valueOrNull;
  if (observationSurface != null &&
      state.phase != VideoProcessingModePhase.unsupported &&
      (state.requestedMode != VirtualBackgroundMode.none ||
          preflight!.observation ==
              LiveClassroomEffectObservationPhase.failed ||
          preflight.observation ==
              LiveClassroomEffectObservationPhase.stalled)) {
    final suffix =
        preflight!.observation == LiveClassroomEffectObservationPhase.cameraOff
        ? 'camera_off'
        : preflight.observation.name;
    return observationSurface.text('observation.$suffix');
  }
  if (request.phase == LiveClassroomEffectRequestPhase.failed) {
    return surface.text(
      request.libraryFailure ? 'status.library_failed' : 'status.failed',
    );
  }
  if (_showsPreparationStatus(state, request) && preparation != null) {
    final textId = switch (preparation.phase) {
      LiveClassroomEffectPreparationPhase.idle => null,
      LiveClassroomEffectPreparationPhase.preparing => 'status.preparing',
      LiveClassroomEffectPreparationPhase.ready => 'status.ready',
      LiveClassroomEffectPreparationPhase.failed =>
        preparation.reasonCode?.contains('module_reload_required') == true
            ? 'status.reload_required'
            : 'status.preparation_failed',
    };
    if (textId != null) return surface.text(textId);
  }
  return surface.text(switch (state.phase) {
    VideoProcessingModePhase.failed => 'status.failed',
    VideoProcessingModePhase.unsupported => 'status.unsupported',
    VideoProcessingModePhase.prepared => 'status.prepared',
    VideoProcessingModePhase.enablingBlur ||
    VideoProcessingModePhase.enablingImageReplacement =>
      'status.processor_loading',
    VideoProcessingModePhase.blurEnabled => 'status.blur_active',
    VideoProcessingModePhase.imageReplacementEnabled => 'status.image_active',
    _ =>
      !capability.supportsMode(VirtualBackgroundMode.blur) &&
              !capability.supportsMode(VirtualBackgroundMode.image)
          ? 'status.unsupported'
          : 'status.none',
  });
}

bool _showsPreparationStatus(
  VideoProcessingModeState state,
  LiveClassroomEffectRequest request,
) =>
    state.phase == VideoProcessingModePhase.none &&
    request.phase == LiveClassroomEffectRequestPhase.idle;

class _LiveBackgroundSurfaceRecovery extends StatelessWidget {
  const _LiveBackgroundSurfaceRecovery({
    required this.loading,
    required this.onRetry,
  });
  final bool loading;
  final VoidCallback onRetry;
  @override
  Widget build(BuildContext context) => Row(
    mainAxisSize: MainAxisSize.min,
    children: [
      if (loading)
        const SizedBox(
          width: 24,
          height: 24,
          child: CircularProgressIndicator(strokeWidth: 2),
        )
      else ...[
        const Icon(Icons.cloud_off_outlined),
        IconButton(
          key: const ValueKey<String>('live-background-surface-retry'),
          constraints: const BoxConstraints(minWidth: 48, minHeight: 48),
          onPressed: onRetry,
          icon: const Icon(Icons.refresh),
        ),
      ],
    ],
  );
}

class LiveClassroomVideoEffectsSummary extends ConsumerWidget {
  const LiveClassroomVideoEffectsSummary({
    super.key,
    required this.classroomId,
  });
  final String classroomId;
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final surfaceState = ref.watch(liveBackgroundSurfaceProvider);
    final surface = surfaceState.valueOrNull;
    if (surface == null) {
      return _LiveBackgroundSurfaceRecovery(
        loading: surfaceState.isLoading,
        onRetry: () =>
            ref.read(liveBackgroundSurfaceProvider.notifier).reload(),
      );
    }
    final preparation =
        ref.watch(liveClassroomTeacherPublishFeatureFlagProvider)
        ? ref.watch(liveClassroomEffectPreparationControllerProvider)
        : null;
    final mode = ref.watch(liveKitVideoProcessingModeControllerProvider);
    final media = ref.watch(liveKitLocalMediaSessionProvider);
    final rawCameraFallback = isRawCameraFallback(mode, media);
    final fallbackWarning = ref
        .watch(liveBackgroundFallbackWarningSurfaceProvider)
        .valueOrNull;
    final request = ref.watch(liveClassroomEffectRequestProvider(classroomId));
    final capability = ref.watch(videoProcessingCapabilityProvider);
    final preflight = ref.watch(
      liveClassroomPreflightControllerProvider(classroomId),
    );
    final status = surfaceState.hasError
        ? surface.text('status.surface_failed')
        : _effectStatus(
            surface,
            mode,
            request,
            capability,
            preparation: preparation,
            preflight: preflight,
          );
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(surface.text('title')),
        Semantics(
          liveRegion: true,
          child: Text(
            status,
            key: const ValueKey<String>('live-background-disclosure-status'),
            style: Theme.of(context).textTheme.bodySmall,
          ),
        ),
        if (rawCameraFallback)
          Semantics(
            liveRegion: true,
            child: Text(
              fallbackWarning?.rawCameraRoomVisible ??
                  surface.text('status.camera_fallback'),
              key: const ValueKey<String>(
                'live-background-disclosure-raw-camera-warning',
              ),
              style: Theme.of(context).textTheme.bodySmall?.copyWith(
                color: Theme.of(context).colorScheme.error,
              ),
            ),
          ),
      ],
    );
  }
}
