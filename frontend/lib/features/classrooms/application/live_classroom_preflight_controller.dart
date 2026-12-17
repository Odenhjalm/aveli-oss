import 'dart:async';

import 'package:aveli/features/classrooms/data/live_background_runtime_repository.dart';

import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/bootstrap/app_version_check.dart';
import 'package:aveli/features/classrooms/application/live_classroom_effect_preparation_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_video_effects_controller.dart';
import 'package:aveli/shared/media/processing/livekit_video_processing_mode_controller.dart';
import 'package:aveli/shared/media/processing/video_effects_observation.dart';
import 'package:aveli/shared/media/processing/video_processing_pipeline.dart';

enum LiveClassroomEffectObservationPhase {
  none,
  cameraOff,
  checking,
  observed,
  stale,
  failed,
  stalled,
}

typedef LiveClassroomObservedFailureRecovery =
    Future<void> Function(
      VirtualBackgroundMode mode,
      LiveBackgroundFailure failure,
      bool Function() isCurrent,
      LiveBackgroundDiagnosticAttempt? attempt,
    );

class LiveClassroomPreflightState {
  const LiveClassroomPreflightState({
    this.surface = const AsyncLoading(),
    this.version = AppVersionStatus.unknown,
    this.observation = LiveClassroomEffectObservationPhase.none,
  });
  final AsyncValue<LiveBackgroundPreflightSurface> surface;
  final AppVersionStatus version;
  final LiveClassroomEffectObservationPhase observation;
  LiveClassroomPreflightState copyWith({
    AsyncValue<LiveBackgroundPreflightSurface>? surface,
    AppVersionStatus? version,
    LiveClassroomEffectObservationPhase? observation,
  }) => LiveClassroomPreflightState(
    surface: surface ?? this.surface,
    version: version ?? this.version,
    observation: observation ?? this.observation,
  );
}

class LiveClassroomPreflightController
    extends StateNotifier<LiveClassroomPreflightState> {
  LiveClassroomPreflightController({
    required AppVersionCheck versionCheck,
    required LiveBackgroundRuntimeRepository repository,
    required bool Function() isCurrent,
    Future<void> Function()? cancelResources,
    void Function()? resumeResources,
    DateTime Function()? now,
    VideoEffectsObservationBus? observationBus,
    LiveClassroomObservedFailureRecovery? recoverObservedFailure,
  }) : _versionCheck = versionCheck,
       _repository = repository,
       _isCurrent = isCurrent,
       _cancelResources = cancelResources,
       _resumeResources = resumeResources,
       _now = now ?? DateTime.now,
       _observationBus = observationBus,
       _recoverObservedFailure = recoverObservedFailure,
       super(const LiveClassroomPreflightState()) {
    _attachObservation();
  }

  final AppVersionCheck _versionCheck;
  final LiveBackgroundRuntimeRepository _repository;
  final bool Function() _isCurrent;
  final Future<void> Function()? _cancelResources;
  final void Function()? _resumeResources;
  final DateTime Function() _now;
  final VideoEffectsObservationBus? _observationBus;
  final LiveClassroomObservedFailureRecovery? _recoverObservedFailure;
  CancelToken? _surfaceRequest;
  Future<void>? _versionPending;
  DateTime? _lastVersionCheck;
  bool _initialized = false;
  bool _closed = false;
  bool _suspended = false;
  bool _wasHidden = false;
  int _generation = 0;
  bool get _current => !_closed && mounted && _isCurrent();

  static const observationStartDeadline = Duration(seconds: 15);
  static const observationFreshness = Duration(seconds: 3);
  StreamSubscription<VideoEffectsObservation>? _observationSubscription;
  Timer? _observationTimer;
  Duration? _startDeadlineAt;
  String _startStage = 'effect';
  VideoEffectsObservationIdentity? _identity;
  VideoEffectsObservationIdentity? _committedIdentity;
  Duration _frameCutoff = Duration.zero;
  Duration _eventCutoff = Duration.zero;
  Duration? _lastFrameAt;
  int? _lastFrameSequence;
  int? _contextInputGeneration;
  int? _failedInputGeneration;
  VideoEffectsObservationIdentity? _invalidatedIdentity;
  VideoEffectsObservation? _pendingContextError;
  int? _minimumConfigurationGeneration;
  Object? _rawTrackIdentity;
  Object? _configurationIdentity;
  bool _cameraEnabled = false;
  bool _effectCommitted = false;
  bool _mediaFailed = false;
  bool _visible = true;
  bool _contextKnown = false;
  bool _startPending = false;
  bool _attemptFailed = false;
  bool _outputReported = false;
  int _observationEpoch = 0;
  Object? _effectToken;
  VirtualBackgroundMode _requestedMode = VirtualBackgroundMode.none;
  VirtualBackgroundMode _attemptMode = VirtualBackgroundMode.none;
  LiveBackgroundDiagnosticAttempt? _effectAttempt;
  LiveBackgroundFailure? _pendingFailure;
  String _pendingFailureStage = 'output';
  Duration get _elapsed =>
      _observationBus?.elapsed ?? videoEffectsObservationNow();
  VirtualBackgroundMode get _observedMode =>
      _startPending ? _attemptMode : _requestedMode;

  void _attachObservation() {
    final bus = _observationBus;
    if (bus == null || _observationSubscription != null) return;
    _identity = bus.latest?.identity;
    _frameCutoff = bus.elapsed;
    _eventCutoff = _frameCutoff;
    _observationSubscription = bus.events.listen(_observe);
  }

  void _setObservation(LiveClassroomEffectObservationPhase phase) {
    if (_current && state.observation != phase) {
      state = state.copyWith(observation: phase);
    }
  }

  void updateMediaContext({
    required bool cameraEnabled,
    required Object? rawTrackIdentity,
    required VirtualBackgroundMode requestedMode,
    required Object? configurationIdentity,
    required bool modeFailed,
    bool effectCommitted = false,
  }) {
    if (!_current || _suspended) return;
    final rawChanged =
        _contextKnown && !identical(_rawTrackIdentity, rawTrackIdentity);
    final selectionChanged =
        _contextKnown &&
        (_requestedMode != requestedMode ||
            _configurationIdentity != configurationIdentity);
    final commitChanged = _effectCommitted != effectCommitted;
    final cameraChanged = _cameraEnabled != cameraEnabled;
    if (_contextKnown &&
        !rawChanged &&
        !selectionChanged &&
        !commitChanged &&
        !cameraChanged &&
        _mediaFailed == modeFailed) {
      return;
    }
    if (rawChanged && _rawTrackIdentity != null) {
      _observationEpoch++;
    }
    if (selectionChanged) {
      _minimumConfigurationGeneration =
          _committedIdentity?.configurationGeneration;
      if (!_startPending) _observationEpoch++;
    }
    _contextKnown = true;
    _cameraEnabled = cameraEnabled;
    _rawTrackIdentity = rawTrackIdentity;
    _contextInputGeneration = rawTrackIdentity == null
        ? null
        : videoEffectsObservationInputGeneration(rawTrackIdentity);
    _requestedMode = requestedMode;
    _configurationIdentity = configurationIdentity;
    _effectCommitted = effectCommitted;
    _mediaFailed = modeFailed;
    if (rawChanged || selectionChanged || commitChanged || cameraChanged) {
      if (!_startPending && (rawChanged || selectionChanged || cameraChanged)) {
        _startDeadlineAt = null;
      }
      _frameCutoff = _elapsed;
      if (rawChanged || selectionChanged || cameraChanged) {
        _eventCutoff = _frameCutoff;
      }
      _lastFrameAt = null;
      _lastFrameSequence = null;
      if (effectCommitted) _committedIdentity = _identity;
    }
    _resetFailureForNewInput();
    final pendingError = _pendingContextError;
    if (pendingError != null &&
        pendingError.identity == _identity &&
        pendingError.identity.inputGeneration == _contextInputGeneration &&
        pendingError.identity.mode == _observedMode) {
      _pendingContextError = null;
      _failObservation(
        _failureFor(pendingError),
        _diagnosticStage(pendingError.stage),
      );
    }
    if (!_startPending &&
        _observedMode != VirtualBackgroundMode.none &&
        (!cameraEnabled || rawTrackIdentity == null)) {
      _observationTimer?.cancel();
      _observationTimer = null;
      _startDeadlineAt = null;
      _effectAttempt?.finish('superseded');
      _effectAttempt = null;
      _setObservation(LiveClassroomEffectObservationPhase.cameraOff);
      return;
    }
    if (modeFailed || _attemptFailed) {
      if (state.observation != LiveClassroomEffectObservationPhase.stalled) {
        _setObservation(LiveClassroomEffectObservationPhase.failed);
      }
      return;
    }
    if (_observedMode == VirtualBackgroundMode.none) {
      if (!_startPending) {
        _effectAttempt?.finish('superseded');
        _effectAttempt = null;
      }
      _observationTimer?.cancel();
      _observationTimer = null;
      _setObservation(LiveClassroomEffectObservationPhase.none);
    } else if (!cameraEnabled || rawTrackIdentity == null) {
      if (!_startPending) {
        _observationTimer?.cancel();
        _observationTimer = null;
        _effectAttempt?.finish('superseded');
        _effectAttempt = null;
      }
      _setObservation(LiveClassroomEffectObservationPhase.cameraOff);
    } else if (!_visible) {
      _setObservation(LiveClassroomEffectObservationPhase.stale);
    } else {
      _setObservation(LiveClassroomEffectObservationPhase.checking);
      if (!_startPending && _observationTimer == null) _armStartDeadline();
    }
  }

  Object beginEffectAttempt(
    VirtualBackgroundMode mode,
    LiveBackgroundDiagnosticAttempt attempt, {
    String stage = 'effect',
  }) {
    _effectAttempt?.finish('superseded');
    _observationTimer?.cancel();
    _observationEpoch++;
    final token = _effectToken = Object();
    _effectAttempt = attempt;
    _attemptMode = mode;
    _startStage = stage;
    _startDeadlineAt = mode == VirtualBackgroundMode.none
        ? null
        : _elapsed + observationStartDeadline;
    _startPending = true;
    _attemptFailed = false;
    _outputReported = false;
    _pendingFailure = null;
    _pendingContextError = null;
    _lastFrameAt = null;
    _lastFrameSequence = null;
    _frameCutoff = _elapsed;
    _eventCutoff = _frameCutoff;
    _setObservation(
      mode == VirtualBackgroundMode.none
          ? LiveClassroomEffectObservationPhase.none
          : LiveClassroomEffectObservationPhase.checking,
    );
    if (mode != VirtualBackgroundMode.none) _armStartDeadline();
    return token;
  }

  Future<bool> completeEffectStart(
    Object token, {
    required bool prepared,
  }) async {
    if (!_current || _suspended || !identical(token, _effectToken)) {
      return false;
    }
    _expireStartIfDue();
    _startPending = false;
    if (!_visible) return false;
    if (_attemptFailed) {
      await _recoverFailure(
        _pendingFailure ?? LiveBackgroundFailure.timeout,
        _pendingFailureStage,
      );
      return false;
    }
    if (_attemptMode == VirtualBackgroundMode.none || prepared) {
      _observationTimer?.cancel();
      _observationTimer = null;
      _startDeadlineAt = null;
      _setObservation(
        prepared
            ? LiveClassroomEffectObservationPhase.cameraOff
            : LiveClassroomEffectObservationPhase.none,
      );
      _effectAttempt?.finish(
        prepared ? 'prepared' : 'succeeded',
        stage: 'effect',
      );
      _effectAttempt = null;
      return true;
    }
    _frameCutoff = _elapsed;
    _lastFrameAt = null;
    _setObservation(LiveClassroomEffectObservationPhase.checking);
    return true;
  }

  LiveBackgroundFailure? failureForEffectAttempt(Object token) {
    if (!identical(token, _effectToken)) return null;
    _expireStartIfDue();
    return _attemptFailed ? _pendingFailure : null;
  }

  void progressEffectAttempt(Object token, {required String stage}) {
    if (identical(token, _effectToken) && _startPending && !_attemptFailed) {
      _startStage = stage;
    }
  }

  void failEffectStart(
    Object token,
    LiveBackgroundFailure failure, {
    String stage = 'effect',
  }) {
    if (!_current || !identical(token, _effectToken)) return;
    _startPending = false;
    _attemptFailed = true;
    _failedInputGeneration = _contextInputGeneration;
    _pendingFailure = failure;
    _observationTimer?.cancel();
    _observationTimer = null;
    _setObservation(LiveClassroomEffectObservationPhase.failed);
    _effectAttempt?.finish('failed', stage: stage, failure: failure);
    _effectAttempt = null;
  }

  void cancelEffectAttempt(Object token, {String event = 'superseded'}) {
    if (!identical(token, _effectToken)) return;
    _effectAttempt?.finish(event);
    _effectAttempt = null;
    _effectToken = null;
    _startPending = false;
    _observationTimer?.cancel();
    _observationTimer = null;
    _observationEpoch++;
    _setObservation(LiveClassroomEffectObservationPhase.stale);
  }

  static int _compareIdentity(
    VideoEffectsObservationIdentity a,
    VideoEffectsObservationIdentity b,
  ) {
    final input = a.inputGeneration.compareTo(b.inputGeneration);
    if (input != 0) return input;
    final processor = a.processorGeneration.compareTo(b.processorGeneration);
    return processor != 0
        ? processor
        : a.configurationGeneration.compareTo(b.configurationGeneration);
  }

  void _observe(VideoEffectsObservation event) {
    if (!_current || _suspended || !_visible) return;
    final identity = _identity;
    if (event.kind == VideoEffectsObservationKind.starting) {
      if (identity != null && _compareIdentity(event.identity, identity) < 0) {
        return;
      }
      if (event.occurredAt < _frameCutoff ||
          event.identity.mode != _observedMode ||
          event.identity == _invalidatedIdentity) {
        return;
      }
      _startStage = _diagnosticStage(event.stage);
      final changed = _identity != event.identity;
      _identity = event.identity;
      if (changed) {
        _pendingContextError = null;
        _invalidatedIdentity = null;
      }
      _resetFailureForNewInput();
      if (!_startPending && changed && _repository.supportsDiagnosticsV2) {
        _effectAttempt?.finish('superseded');
        _effectAttempt = _repository.beginAttempt(
          mode: event.identity.mode.name,
          stage: 'effect',
          isCurrent: () => _current,
        );
        _outputReported = false;
      }
      _lastFrameAt = null;
      _lastFrameSequence = null;
      if (!_attemptFailed && !_mediaFailed) {
        _setObservation(LiveClassroomEffectObservationPhase.checking);
        if (!_startPending) _armStartDeadline();
      }
      return;
    }
    if (identity == null ||
        event.identity != identity ||
        event.identity.mode != _observedMode ||
        event.identity == _invalidatedIdentity) {
      return;
    }
    if (_minimumConfigurationGeneration != null &&
        identity.configurationGeneration <= _minimumConfigurationGeneration!) {
      return;
    }
    if (event.occurredAt > _elapsed || event.occurredAt < _eventCutoff) return;
    if (identity.inputGeneration != _contextInputGeneration) {
      if (event.kind == VideoEffectsObservationKind.error ||
          event.kind == VideoEffectsObservationKind.ended) {
        _pendingContextError ??= event;
      }
      return;
    }
    if (event.kind == VideoEffectsObservationKind.frame) {
      if (_expireStartIfDue()) return;
      if (event.occurredAt < _frameCutoff ||
          event.stage != VideoEffectsObservationStage.output ||
          event.reasonCode != null) {
        return;
      }
      if (_attemptFailed ||
          _mediaFailed ||
          _startPending ||
          !_effectCommitted ||
          !_cameraEnabled ||
          _rawTrackIdentity == null ||
          event.frameSequence == null ||
          event.frameSequence! <= 0 ||
          event.maskSequence == null ||
          event.maskSequence! <= 0 ||
          (_lastFrameSequence != null &&
              event.frameSequence! <= _lastFrameSequence!) ||
          _elapsed - event.occurredAt >= observationFreshness) {
        return;
      }
      _startDeadlineAt = null;
      _lastFrameAt = event.occurredAt;
      _lastFrameSequence = event.frameSequence;
      _committedIdentity = identity;
      _setObservation(LiveClassroomEffectObservationPhase.observed);
      if (!_outputReported && _effectAttempt != null) {
        _effectAttempt!.record(
          'succeeded',
          stage: 'output',
          mode: identity.mode.name,
        );
        _outputReported = true;
      }
      _observationTimer?.cancel();
      _observationTimer = Timer(
        observationFreshness - (_elapsed - event.occurredAt),
        _checkLiveness,
      );
      return;
    }
    if (event.kind == VideoEffectsObservationKind.error ||
        event.kind == VideoEffectsObservationKind.ended) {
      final failure = _failureFor(event);
      _failObservation(failure, _diagnosticStage(event.stage));
    } else if (event.kind == VideoEffectsObservationKind.invalidated) {
      _invalidatedIdentity = event.identity;
      _startDeadlineAt = null;
      _pendingContextError = null;
      _observationTimer?.cancel();
      _observationTimer = null;
      _frameCutoff = _elapsed;
      _lastFrameAt = null;
      if (!_attemptFailed) {
        _setObservation(LiveClassroomEffectObservationPhase.stale);
      }
    }
  }

  void _resetFailureForNewInput() {
    if (_attemptFailed &&
        !_startPending &&
        !_mediaFailed &&
        _cameraEnabled &&
        _contextInputGeneration != null &&
        _identity?.inputGeneration == _contextInputGeneration &&
        _failedInputGeneration != _contextInputGeneration) {
      _attemptFailed = false;
      _pendingFailure = null;
      _startDeadlineAt = null;
      _outputReported = false;
    }
  }

  bool _expireStartIfDue() {
    final deadline = _startDeadlineAt;
    if (deadline == null ||
        !_current ||
        _suspended ||
        !_visible ||
        _attemptFailed ||
        _elapsed < deadline) {
      return _attemptFailed;
    }
    _failObservation(LiveBackgroundFailure.timeout, _startStage);
    return true;
  }

  void _armStartDeadline() {
    _observationTimer?.cancel();
    _startDeadlineAt ??= _elapsed + observationStartDeadline;
    if (_expireStartIfDue()) return;
    _observationTimer = Timer(_startDeadlineAt! - _elapsed, () {
      _observationTimer = null;
      if (!_current || _suspended || !_visible || _attemptFailed) return;
      if (!_expireStartIfDue()) _armStartDeadline();
    });
  }

  void _checkLiveness() {
    _observationTimer = null;
    if (!_current || _suspended || !_visible || _lastFrameAt == null) return;
    final age = _elapsed - _lastFrameAt!;
    if (age < observationFreshness) {
      _observationTimer = Timer(observationFreshness - age, _checkLiveness);
      return;
    }
    _failObservation(
      LiveBackgroundFailure.frameStalled,
      'output',
      stalled: true,
    );
  }

  void _failObservation(
    LiveBackgroundFailure failure,
    String stage, {
    bool stalled = false,
  }) {
    if (!_current || _attemptFailed) return;
    _attemptFailed = true;
    _failedInputGeneration = _contextInputGeneration;
    _pendingFailure = failure;
    _pendingFailureStage = stage;
    _observationTimer?.cancel();
    _observationTimer = null;
    _setObservation(
      stalled
          ? LiveClassroomEffectObservationPhase.stalled
          : LiveClassroomEffectObservationPhase.failed,
    );
    if (_repository.supportsDiagnosticsV2) {
      _effectAttempt ??= _repository.beginAttempt(
        mode: _observedMode.name,
        stage: 'effect',
        isCurrent: () => _current,
      );
    }
    _effectAttempt?.record(
      'failed',
      stage: stage,
      mode: _observedMode.name,
      failure: failure,
    );
    if (!_startPending) unawaited(_recoverFailure(failure, stage));
  }

  Future<void> _recoverFailure(
    LiveBackgroundFailure failure,
    String stage,
  ) async {
    final epoch = _observationEpoch;
    final mode = _observedMode;
    final attempt = _effectAttempt;
    bool current() =>
        _current &&
        !_suspended &&
        _visible &&
        epoch == _observationEpoch &&
        _requestedMode == mode &&
        _cameraEnabled &&
        _rawTrackIdentity != null;
    try {
      if (current()) {
        await _recoverObservedFailure?.call(mode, failure, current, attempt);
      }
    } catch (error) {
      final recoveryFailure = classifyLiveBackgroundFailure(error);
      attempt?.record(
        'failed',
        stage: recoveryFailure == LiveBackgroundFailure.publishSync
            ? 'publish'
            : recoveryFailure == LiveBackgroundFailure.cleanupFailed
            ? 'cleanup'
            : 'fallback',
        failure: recoveryFailure,
      );
    } finally {
      attempt?.finish(
        'failed',
        stage: stage,
        mode: mode.name,
        failure: failure,
      );
      if (identical(_effectAttempt, attempt)) _effectAttempt = null;
    }
  }

  static String _diagnosticStage(VideoEffectsObservationStage stage) =>
      switch (stage) {
        VideoEffectsObservationStage.module => 'module',
        VideoEffectsObservationStage.assets => 'image',
        VideoEffectsObservationStage.source => 'processor',
        VideoEffectsObservationStage.processorInit => 'processor',
        VideoEffectsObservationStage.segmentation => 'segmentation',
        VideoEffectsObservationStage.composite => 'composition',
        VideoEffectsObservationStage.output => 'output',
        VideoEffectsObservationStage.lifecycle => 'output',
      };
  static LiveBackgroundFailure _failureFor(VideoEffectsObservation event) =>
      switch (event.reasonCode) {
        VideoEffectsObservationReasons.moduleReloadRequired =>
          LiveBackgroundFailure.moduleReloadRequired,
        VideoEffectsObservationReasons.imageLoadFailed =>
          LiveBackgroundFailure.imageLoad,
        VideoEffectsObservationReasons.startTimeout =>
          LiveBackgroundFailure.timeout,
        VideoEffectsObservationReasons.stalled =>
          LiveBackgroundFailure.frameStalled,
        VideoEffectsObservationReasons.sourceEnded ||
        VideoEffectsObservationReasons.outputEnded =>
          LiveBackgroundFailure.trackEnded,
        VideoEffectsObservationReasons.segmentationFailed ||
        VideoEffectsObservationReasons.compositeFailed ||
        VideoEffectsObservationReasons.outputFailed =>
          LiveBackgroundFailure.processorTransform,
        _ => LiveBackgroundFailure.processorInit,
      };

  Future<void> initialize() async {
    if (_initialized || !_current) return;
    _initialized = true;
    await Future.wait([retrySurface(), checkVersion()]);
  }

  Future<void> retrySurface() async {
    if (!_current || _suspended) return;
    _surfaceRequest?.cancel();
    final token = _surfaceRequest = CancelToken();
    final generation = _generation;
    final previous = state.surface;
    state = state.copyWith(
      surface: const AsyncLoading<LiveBackgroundPreflightSurface>()
          .copyWithPrevious(previous),
    );
    bool current() =>
        _current &&
        !_suspended &&
        generation == _generation &&
        identical(_surfaceRequest, token);
    try {
      final surface = await _repository.fetchPreflightSurface(
        cancelToken: token,
      );
      if (current()) state = state.copyWith(surface: AsyncData(surface));
    } catch (error, stack) {
      if (current()) {
        state = state.copyWith(
          surface: AsyncError<LiveBackgroundPreflightSurface>(
            error,
            stack,
          ).copyWithPrevious(previous),
        );
      }
    } finally {
      if (identical(_surfaceRequest, token)) _surfaceRequest = null;
    }
  }

  Future<void> checkVersion() {
    if (!_current || _suspended) return Future<void>.value();
    final pending = _versionPending;
    if (pending != null) return pending;
    final generation = _generation;
    _lastVersionCheck = _now();
    state = state.copyWith(version: AppVersionStatus.checking);
    late final Future<void> operation;
    operation = _versionCheck
        .check()
        .then((version) {
          if (_current && !_suspended && generation == _generation) {
            state = state.copyWith(version: version);
          }
        })
        .whenComplete(() {
          if (identical(_versionPending, operation)) _versionPending = null;
        });
    _versionPending = operation;
    return operation;
  }

  void onVisibilityChanged(bool visible) {
    if (!_current || _suspended || visible == _visible) return;
    _visible = visible;
    if (!visible) {
      _wasHidden = true;
      _startDeadlineAt = null;
      _pendingContextError = null;
      _observationEpoch++;
      _observationTimer?.cancel();
      _observationTimer = null;
      _lastFrameAt = null;
      _frameCutoff = _elapsed;
      _eventCutoff = _frameCutoff;
      _effectAttempt?.finish('deferred', stage: 'output');
      _effectAttempt = null;
      if (_observedMode != VirtualBackgroundMode.none) {
        _setObservation(LiveClassroomEffectObservationPhase.stale);
      }
      return;
    }
    _frameCutoff = _elapsed;
    _eventCutoff = _frameCutoff;
    if (_observedMode != VirtualBackgroundMode.none &&
        _cameraEnabled &&
        _rawTrackIdentity != null &&
        !_attemptFailed) {
      if (_repository.supportsDiagnosticsV2 && _effectAttempt == null) {
        _effectAttempt = _repository.beginAttempt(
          mode: _observedMode.name,
          stage: 'output',
          isCurrent: () => _current,
        );
        _outputReported = false;
      }
      _setObservation(LiveClassroomEffectObservationPhase.stale);
      _armStartDeadline();
    }
    if (!_wasHidden) return;
    _wasHidden = false;
    final last = _lastVersionCheck;
    if (last == null || _now().difference(last) >= AppVersionCheck.deadline) {
      unawaited(checkVersion());
    }
  }

  Future<void> cancelForReload() async {
    if (!_current) return;
    _suspended = true;
    _startDeadlineAt = null;
    if (_observedMode != VirtualBackgroundMode.none) {
      _setObservation(LiveClassroomEffectObservationPhase.stale);
    }
    final subscription = _observationSubscription;
    _observationSubscription = null;
    _pendingContextError = null;
    _observationEpoch++;
    _observationTimer?.cancel();
    _observationTimer = null;
    _effectAttempt?.finish('superseded');
    _effectAttempt = null;
    _lastFrameAt = null;
    _frameCutoff = _elapsed;
    _generation++;
    _surfaceRequest?.cancel();
    _surfaceRequest = null;
    _versionCheck.cancel();
    _versionPending = null;
    await subscription?.cancel();
    await _cancelResources?.call();
  }

  void resumeAfterReloadAbort() {
    if (_current) {
      _suspended = false;
      _attachObservation();
      _resumeResources?.call();
      _frameCutoff = _elapsed;
      if (_observedMode != VirtualBackgroundMode.none &&
          _cameraEnabled &&
          _rawTrackIdentity != null &&
          !_attemptFailed) {
        _setObservation(LiveClassroomEffectObservationPhase.stale);
        _armStartDeadline();
      }
    }
  }

  @override
  void dispose() {
    _effectAttempt?.finish('view_left');
    _observationTimer?.cancel();
    unawaited(_observationSubscription?.cancel());
    _closed = true;
    _observationEpoch++;
    _generation++;
    _surfaceRequest?.cancel();
    _versionCheck.cancel();
    super.dispose();
  }
}

final liveClassroomPreflightControllerProvider = StateNotifierProvider
    .autoDispose
    .family<
      LiveClassroomPreflightController,
      LiveClassroomPreflightState,
      String
    >((ref, classroomId) {
      final scope = ref.watch(authSessionScopeProvider);
      var closed = false;
      bool current() =>
          !closed &&
          scope.isAuthenticated &&
          ref.read(authSessionScopeProvider).cacheKey == scope.cacheKey;
      final controller = LiveClassroomPreflightController(
        versionCheck: ref.watch(appVersionCheckProvider)(),
        repository: ref.watch(liveBackgroundRuntimeRepositoryProvider),
        isCurrent: current,
        observationBus: ref.watch(liveKitVideoEffectsObservationBusProvider),
        recoverObservedFailure: (mode, failure, valid, attempt) async {
          final effects = liveClassroomVideoEffectsControllerProvider(
            classroomId,
          );
          if (current() && valid() && ref.exists(effects)) {
            await ref
                .read(effects)
                .recoverObservedFailure(
                  mode: mode,
                  failure: failure,
                  isCurrent: valid,
                  attempt: attempt,
                );
          }
        },
        cancelResources: () async {
          if (current() &&
              ref.exists(liveClassroomEffectPreparationControllerProvider)) {
            await ref
                .read(liveClassroomEffectPreparationControllerProvider.notifier)
                .cancelForReload();
          }
        },
        resumeResources: () {
          if (current() &&
              ref.exists(liveClassroomEffectPreparationControllerProvider)) {
            ref
                .read(liveClassroomEffectPreparationControllerProvider.notifier)
                .resumeAfterReloadAbort();
          }
        },
      );
      ref.onDispose(() => closed = true);
      return controller;
    });
