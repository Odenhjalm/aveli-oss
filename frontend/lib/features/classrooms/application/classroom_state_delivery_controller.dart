import 'dart:async';
import 'dart:math' as math;

import 'package:dio/dio.dart';
import 'package:equatable/equatable.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/features/classrooms/data/classroom_entry_view_repository.dart';

typedef ClassroomStateDeliveryFetch =
    Future<ClassroomLiveStateProjection> Function();
typedef ClassroomStateDeliveryReconcile = Future<String> Function();
typedef ClassroomStateDeliveryClock = DateTime Function();

typedef ClassroomStateDeliveryJitter = Duration Function(Duration ceiling);
typedef ClassroomStateDeliverySchedule =
    ClassroomStateDeliveryScheduledTask Function(
      Duration delay,
      void Function() callback,
    );

abstract interface class ClassroomStateDeliveryScheduledTask {
  void cancel();
}

const Duration _minimumGapAfterSlowTick = Duration(seconds: 1);

const Duration classroomEntryViewRecomposeJitterCeiling = Duration(seconds: 2);

Duration randomRecomposeJitter(Duration ceiling) {
  final millis = ceiling.inMilliseconds;
  if (millis <= 0) {
    return Duration.zero;
  }
  return Duration(milliseconds: _jitterRandom.nextInt(millis + 1));
}

Duration _noRecomposeJitter(Duration ceiling) => Duration.zero;

final math.Random _jitterRandom = math.Random();

const Set<String> classroomLiveStatesAwaitingJoin = <String>{
  'opening',
  'live',
  'ending',
};

const Duration _retryCapWhileAwaitingJoin = Duration(seconds: 10);

enum ClassroomStateDeliveryPhase {
  paused,
  polling,
  fresh,
  retrying,
  expired,
  accessDenied,
  disposed,
}

class ClassroomStateDeliveryPolicy extends Equatable {
  ClassroomStateDeliveryPolicy({
    required this.pollInterval,
    required this.retryBaseDelay,
    required this.maxRetryDelay,
    required this.freshnessTimeout,
  }) {
    if (pollInterval <= Duration.zero ||
        retryBaseDelay <= Duration.zero ||
        maxRetryDelay < retryBaseDelay ||
        freshnessTimeout <= Duration.zero) {
      throw ArgumentError('Classroom state delivery durations are invalid');
    }
  }

  final Duration pollInterval;
  final Duration retryBaseDelay;
  final Duration maxRetryDelay;
  final Duration freshnessTimeout;

  @override
  List<Object?> get props => [
    pollInterval,
    retryBaseDelay,
    maxRetryDelay,
    freshnessTimeout,
  ];
}

class ClassroomStateDeliveryState extends Equatable {
  const ClassroomStateDeliveryState({
    required this.phase,
    required this.failureCount,
    required this.requestCount,
    required this.inFlight,
    this.lastSuccessAt,
    this.lastFailureAt,
  });

  const ClassroomStateDeliveryState.initial()
    : this(
        phase: ClassroomStateDeliveryPhase.paused,
        failureCount: 0,
        requestCount: 0,
        inFlight: false,
      );

  final ClassroomStateDeliveryPhase phase;
  final int failureCount;
  final int requestCount;
  final bool inFlight;
  final DateTime? lastSuccessAt;
  final DateTime? lastFailureAt;

  ClassroomStateDeliveryState copyWith({
    ClassroomStateDeliveryPhase? phase,
    int? failureCount,
    int? requestCount,
    bool? inFlight,
    DateTime? lastSuccessAt,
    DateTime? lastFailureAt,
  }) {
    return ClassroomStateDeliveryState(
      phase: phase ?? this.phase,
      failureCount: failureCount ?? this.failureCount,
      requestCount: requestCount ?? this.requestCount,
      inFlight: inFlight ?? this.inFlight,
      lastSuccessAt: lastSuccessAt ?? this.lastSuccessAt,
      lastFailureAt: lastFailureAt ?? this.lastFailureAt,
    );
  }

  @override
  List<Object?> get props => [
    phase,
    failureCount,
    requestCount,
    inFlight,
    lastSuccessAt,
    lastFailureAt,
  ];
}

abstract interface class ClassroomStateDeliveryObserver {
  void record({
    required String classroomId,
    required ClassroomStateDeliveryPhase phase,
    required int requestCount,
    required int failureCount,
    String? reasonCode,
    Object? error,
  });
}

class AveliClassroomStateDeliveryObserver
    implements ClassroomStateDeliveryObserver {
  const AveliClassroomStateDeliveryObserver();

  @override
  void record({
    required String classroomId,
    required ClassroomStateDeliveryPhase phase,
    required int requestCount,
    required int failureCount,
    String? reasonCode,
    Object? error,
  }) {
    AveliObservability.emit(
      eventName: 'classroom_state_delivery',
      category: ObservabilityCategory.api,
      phase: phase.name,
      owner: 'lc01_classroom_state_delivery',
      outcome:
          phase == ClassroomStateDeliveryPhase.retrying ||
              phase == ClassroomStateDeliveryPhase.expired ||
              phase == ClassroomStateDeliveryPhase.accessDenied
          ? 'failed'
          : 'mark',
      severity:
          phase == ClassroomStateDeliveryPhase.expired ||
              phase == ClassroomStateDeliveryPhase.accessDenied
          ? ObservabilitySeverity.error
          : ObservabilitySeverity.info,
      data: <String, Object?>{
        'classroom_id': classroomId,
        'request_count': requestCount,
        'failure_count': failureCount,
        if (reasonCode != null) 'reason_code': reasonCode,
        if (error != null)
          'failure_class': AveliObservability.failureClass(error),
      },
    );
  }
}

class ClassroomStateDeliveryController
    extends StateNotifier<ClassroomStateDeliveryState> {
  ClassroomStateDeliveryController({
    required this.classroomId,
    required ClassroomStateDeliveryFetch fetchLiveState,
    required ClassroomStateDeliveryReconcile reconcileEntryView,
    required ClassroomStateDeliveryPolicy policy,
    ClassroomStateDeliveryClock clock = _utcNow,
    ClassroomStateDeliverySchedule schedule = _scheduleTimer,
    ClassroomStateDeliveryJitter recomposeJitter = _noRecomposeJitter,
    ClassroomStateDeliveryObserver observer =
        const AveliClassroomStateDeliveryObserver(),
  }) : _fetchLiveState = fetchLiveState,
       _reconcileEntryView = reconcileEntryView,
       _policy = policy,
       _clock = clock,
       _schedule = schedule,
       _recomposeJitter = recomposeJitter,
       _observer = observer,
       super(const ClassroomStateDeliveryState.initial());

  final String classroomId;
  final ClassroomStateDeliveryFetch _fetchLiveState;
  final ClassroomStateDeliveryReconcile _reconcileEntryView;
  final ClassroomStateDeliveryPolicy _policy;
  final ClassroomStateDeliveryClock _clock;
  final ClassroomStateDeliverySchedule _schedule;
  final ClassroomStateDeliveryJitter _recomposeJitter;
  final ClassroomStateDeliveryObserver _observer;

  ClassroomStateDeliveryScheduledTask? _scheduledTask;
  Future<void>? _inFlight;
  Future<void>? _canonicalRecoveryInFlight;
  String? _canonicalSignature;
  String? _lastObservedLiveState;
  DateTime? _eligibilityStartedAt;
  bool _routeActive = false;
  bool _foreground = false;
  bool _pageVisible = false;
  bool _authenticated = false;
  bool _networkEligible = false;
  bool _accessDenied = false;
  bool _canonicalRecoveryPending = false;
  int _canonicalRecoveryEpoch = 0;
  bool _closed = false;

  bool get _canSchedule =>
      !_closed &&
      _routeActive &&
      _foreground &&
      _pageVisible &&
      _authenticated &&
      _networkEligible &&
      (_canonicalSignature != null || _canonicalRecoveryPending) &&
      !_accessDenied;

  bool get isEligible => _canSchedule && !_canonicalRecoveryPending;

  void acceptCanonicalSignature(String signature) {
    if (_closed || signature.isEmpty) return;
    final wasEligible = isEligible;
    _canonicalSignature = signature;
    _accessDenied = false;
    _reevaluate(immediate: !wasEligible);
  }

  void setRouteActive(bool active) => _setEligibility(
    read: () => _routeActive,
    write: (value) => _routeActive = value,
    value: active,
  );

  void setForeground(bool foreground) => _setEligibility(
    read: () => _foreground,
    write: (value) => _foreground = value,
    value: foreground,
  );

  void setPageVisible(bool visible) => _setEligibility(
    read: () => _pageVisible,
    write: (value) => _pageVisible = value,
    value: visible,
  );

  void setAuthenticated(bool authenticated, {bool recovered = false}) {
    if (_closed) return;
    final changed = _authenticated != authenticated;
    _authenticated = authenticated;
    if (recovered && authenticated && _accessDenied) {
      _accessDenied = false;
      _canonicalRecoveryPending = true;
      _canonicalRecoveryEpoch += 1;
      _reevaluate(immediate: false);
      unawaited(_startCanonicalRecovery());
      return;
    }
    if (changed || recovered) _reevaluate(immediate: authenticated);
  }

  void setNetworkEligible(bool eligible) => _setEligibility(
    read: () => _networkEligible,
    write: (value) => _networkEligible = value,
    value: eligible,
  );

  Future<void> reconcileAfterTransportReconnect() {
    return _requestImmediateCheck();
  }

  Future<void> checkNow() => _requestImmediateCheck();

  Future<bool> checkLessonStillLive() async {
    await _requestImmediateCheck();
    final observed = _lastObservedLiveState;
    if (observed == null || observed.isEmpty) {
      return true;
    }
    return observed == 'live' || observed == 'ending';
  }

  void pause() {
    _routeActive = false;
    _reevaluate(immediate: false);
  }

  void _setEligibility({
    required bool Function() read,
    required void Function(bool) write,
    required bool value,
  }) {
    if (_closed || read() == value) return;
    write(value);
    _reevaluate(immediate: value);
  }

  void _reevaluate({required bool immediate}) {
    if (!_canSchedule) {
      _scheduledTask?.cancel();
      _scheduledTask = null;
      _eligibilityStartedAt = null;
      if (!_closed && _inFlight == null && _canonicalRecoveryInFlight == null) {
        _setState(
          state.copyWith(
            phase: _accessDenied
                ? ClassroomStateDeliveryPhase.accessDenied
                : ClassroomStateDeliveryPhase.paused,
            inFlight: false,
          ),
        );
      }
      return;
    }
    _eligibilityStartedAt ??= _clock();
    if (immediate) {
      unawaited(_requestImmediateCheck());
    } else if (_inFlight == null &&
        _canonicalRecoveryInFlight == null &&
        _scheduledTask == null) {
      _scheduleNext(
        _canonicalRecoveryPending
            ? _retryDelay(state.failureCount)
            : _policy.pollInterval,
      );
    }
  }

  Future<void> _requestImmediateCheck() {
    if (!_canSchedule) return Future<void>.value();
    final running = _inFlight ?? _canonicalRecoveryInFlight;
    if (running != null) return running;
    _scheduledTask?.cancel();
    _scheduledTask = null;
    if (_canonicalRecoveryPending) return _startCanonicalRecovery();
    final operation = _performCheck();
    _inFlight = operation;
    return operation;
  }

  bool _isCurrentRecovery(int epoch) =>
      !_closed && epoch == _canonicalRecoveryEpoch;

  Future<void> _startCanonicalRecovery() {
    final running = _canonicalRecoveryInFlight;
    if (running != null) return running;
    if (!_canSchedule) return Future<void>.value();
    _scheduledTask?.cancel();
    _scheduledTask = null;
    final operation = _recoverCanonicalEntryView(_canonicalRecoveryEpoch);
    _canonicalRecoveryInFlight = operation;
    return operation;
  }

  static bool _isAccessDenial(Object error) {
    if (error is ClassroomStateDeliveryAccessDenied) return true;
    if (error is! DioException) return false;
    final statusCode = error.response?.statusCode;
    if (statusCode == 401 &&
        error.requestOptions.extra[kApiAuthRecoveryRetryableExtraKey] == true) {
      return false;
    }
    return const {401, 403, 404}.contains(statusCode);
  }

  void _recordCanonicalReadFailure(Object error) {
    _accessDenied = _isAccessDenial(error);
    _canonicalRecoveryPending = !_accessDenied;
    final now = _clock();
    final expired =
        now.difference(state.lastSuccessAt ?? _eligibilityStartedAt ?? now) >=
        _policy.freshnessTimeout;
    final phase = _accessDenied
        ? ClassroomStateDeliveryPhase.accessDenied
        : expired
        ? ClassroomStateDeliveryPhase.expired
        : ClassroomStateDeliveryPhase.retrying;
    _setState(
      state.copyWith(
        phase: phase,
        failureCount: state.failureCount + 1,
        inFlight: false,
        lastFailureAt: now,
      ),
    );
    _record(
      phase,
      reasonCode: _accessDenied
          ? 'classroom_state_delivery.recovery_reread_denied'
          : 'classroom_state_delivery.canonical_read_failed',
      error: error,
    );
  }

  Future<void> _recoverCanonicalEntryView(int epoch) async {
    try {
      final signature = await _reconcileEntryView();
      if (!_isCurrentRecovery(epoch)) return;
      _canonicalSignature = signature;
      _accessDenied = false;
      _canonicalRecoveryPending = false;
    } catch (error) {
      if (!_isCurrentRecovery(epoch)) return;
      _recordCanonicalReadFailure(error);
    } finally {
      _canonicalRecoveryInFlight = null;
      if (!_closed && _inFlight == null) {
        _reevaluate(immediate: !_canonicalRecoveryPending);
      }
    }
  }

  Future<void> _waitRecomposeJitter() async {
    final ceiling = classroomEntryViewRecomposeJitterCeiling;
    var wait = _recomposeJitter(ceiling);
    if (wait < Duration.zero) {
      wait = Duration.zero;
    } else if (wait > ceiling) {
      wait = ceiling;
    }
    if (wait == Duration.zero) {
      return;
    }
    final completer = Completer<void>();
    final task = _schedule(wait, completer.complete);
    try {
      await completer.future;
    } finally {
      task.cancel();
    }
  }

  Future<void> _performCheck() async {
    final recoveryEpoch = _canonicalRecoveryEpoch;
    final tickStartedAt = _clock();
    Duration? nextDelay;
    var canonicalReadStarted = false;
    final requestCount = state.requestCount + 1;
    _setState(
      state.copyWith(
        phase: ClassroomStateDeliveryPhase.polling,
        requestCount: requestCount,
        inFlight: true,
      ),
    );
    _record(ClassroomStateDeliveryPhase.polling);
    try {
      final projection = await _fetchLiveState();
      if (!_isCurrentRecovery(recoveryEpoch)) return;
      _lastObservedLiveState = projection.state.trim();
      if (projection.deliverySignature != _canonicalSignature) {
        await _waitRecomposeJitter();
        if (!_isCurrentRecovery(recoveryEpoch)) return;
        canonicalReadStarted = true;
        final canonicalSignature = await _reconcileEntryView();
        if (!_isCurrentRecovery(recoveryEpoch)) return;
        _canonicalSignature = canonicalSignature;
      }
      final now = _clock();
      _setState(
        state.copyWith(
          phase: ClassroomStateDeliveryPhase.fresh,
          failureCount: 0,
          inFlight: false,
          lastSuccessAt: now,
        ),
      );
      _record(ClassroomStateDeliveryPhase.fresh);
      nextDelay = _cadenceDelayFrom(tickStartedAt);
    } on ClassroomStateDeliveryAccessDenied catch (error) {
      if (!_isCurrentRecovery(recoveryEpoch)) return;
      if (canonicalReadStarted) {
        _recordCanonicalReadFailure(error);
        return;
      }
      _accessDenied = true;
      try {
        final signature = await _reconcileEntryView();
        if (!_isCurrentRecovery(recoveryEpoch)) return;
        _canonicalSignature = signature;
        _accessDenied = false;
      } catch (canonicalError) {
        if (!_isCurrentRecovery(recoveryEpoch)) return;
        _recordCanonicalReadFailure(canonicalError);
        return;
      }
      if (!_isCurrentRecovery(recoveryEpoch)) return;
      final failures = state.failureCount + 1;
      _setState(
        state.copyWith(
          phase: ClassroomStateDeliveryPhase.retrying,
          failureCount: failures,
          inFlight: false,
          lastFailureAt: _clock(),
          lastSuccessAt: _clock(),
        ),
      );
      _record(
        ClassroomStateDeliveryPhase.retrying,
        reasonCode:
            'classroom_state_delivery.detector_denied_canonical_restored',
        error: error,
      );
      final retryDelay = _retryDelay(failures);
      nextDelay = retryDelay < _policy.pollInterval
          ? _policy.pollInterval
          : retryDelay;
    } catch (error) {
      if (!_isCurrentRecovery(recoveryEpoch)) return;
      if (canonicalReadStarted || _isAccessDenial(error)) {
        _recordCanonicalReadFailure(error);
        return;
      }
      final now = _clock();
      final failures = state.failureCount + 1;
      final freshnessAnchor =
          state.lastSuccessAt ?? _eligibilityStartedAt ?? now;
      final expired =
          now.difference(freshnessAnchor) >= _policy.freshnessTimeout;
      final phase = expired
          ? ClassroomStateDeliveryPhase.expired
          : ClassroomStateDeliveryPhase.retrying;
      _setState(
        state.copyWith(
          phase: phase,
          failureCount: failures,
          inFlight: false,
          lastFailureAt: now,
        ),
      );
      _record(
        phase,
        reasonCode: expired
            ? 'classroom_state_delivery.freshness_expired'
            : 'classroom_state_delivery.read_failed',
        error: error,
      );
      nextDelay = _retryDelay(failures);
    } finally {
      _inFlight = null;
      if (!_closed) {
        if (!_canSchedule) {
          _reevaluate(immediate: false);
        } else if (_canonicalRecoveryInFlight == null) {
          _scheduleNext(
            _canonicalRecoveryPending
                ? _retryDelay(state.failureCount)
                : nextDelay ?? _policy.pollInterval,
          );
        }
      }
    }
  }

  Duration _cadenceDelayFrom(DateTime tickStartedAt) {
    final remaining = _policy.pollInterval - _clock().difference(tickStartedAt);
    return remaining < _minimumGapAfterSlowTick
        ? _minimumGapAfterSlowTick
        : remaining;
  }

  Duration get _retryCap {
    final observed = _lastObservedLiveState;
    if (observed == null ||
        !classroomLiveStatesAwaitingJoin.contains(observed)) {
      return _policy.maxRetryDelay;
    }
    return _retryCapWhileAwaitingJoin < _policy.maxRetryDelay
        ? _retryCapWhileAwaitingJoin
        : _policy.maxRetryDelay;
  }

  Duration _retryDelay(int failures) {
    var delayMs = _policy.retryBaseDelay.inMilliseconds;
    final capMs = _retryCap.inMilliseconds;
    for (var index = 1; index < failures && delayMs < capMs; index += 1) {
      delayMs = (delayMs * 2).clamp(1, capMs);
    }
    return Duration(milliseconds: delayMs.clamp(1, capMs));
  }

  void _scheduleNext(Duration delay) {
    if (!_canSchedule || _closed) return;
    _scheduledTask?.cancel();
    _scheduledTask = _schedule(delay, () {
      _scheduledTask = null;
      unawaited(_requestImmediateCheck());
    });
  }

  void _record(
    ClassroomStateDeliveryPhase phase, {
    String? reasonCode,
    Object? error,
  }) {
    _observer.record(
      classroomId: classroomId,
      phase: phase,
      requestCount: state.requestCount,
      failureCount: state.failureCount,
      reasonCode: reasonCode,
      error: error,
    );
  }

  void _setState(ClassroomStateDeliveryState nextState) {
    if (!_closed && mounted) state = nextState;
  }

  @override
  void dispose() {
    if (_closed) return;
    _closed = true;
    _scheduledTask?.cancel();
    _scheduledTask = null;
    if (mounted) {
      state = state.copyWith(
        phase: ClassroomStateDeliveryPhase.disposed,
        inFlight: false,
      );
    }
    super.dispose();
  }
}

DateTime _utcNow() => DateTime.now().toUtc();

ClassroomStateDeliveryScheduledTask _scheduleTimer(
  Duration delay,
  void Function() callback,
) {
  return _TimerScheduledTask(Timer(delay, callback));
}

class _TimerScheduledTask implements ClassroomStateDeliveryScheduledTask {
  _TimerScheduledTask(this._timer);

  final Timer _timer;

  @override
  void cancel() => _timer.cancel();
}
