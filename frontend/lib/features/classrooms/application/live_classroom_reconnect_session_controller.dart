import 'dart:async';

import 'package:equatable/equatable.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/features/classrooms/application/live_classroom_failure_recovery_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_learner_subscribe_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_teacher_publish_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_transport_controller.dart';

typedef LiveClassroomReconnectRestore = Future<void> Function();
typedef LiveClassroomReconnectFailureRecovery =
    Future<void> Function(String reasonCode);

enum LiveClassroomReconnectRole { teacher, learner }

enum LiveClassroomReconnectPhase {
  idle,
  monitoring,
  reconnecting,
  restoring,
  restored,
  failed,

  displaced,
  disposed,
}

final class LiveClassroomReconnectSessionState extends Equatable {
  const LiveClassroomReconnectSessionState({
    required this.role,
    required this.phase,
    required this.reconnectAttempt,
    this.failureReasonCode,
  });

  const LiveClassroomReconnectSessionState.initial({required this.role})
    : phase = LiveClassroomReconnectPhase.idle,
      reconnectAttempt = 0,
      failureReasonCode = null;

  static const Object _unset = Object();

  final LiveClassroomReconnectRole role;
  final LiveClassroomReconnectPhase phase;
  final int reconnectAttempt;
  final String? failureReasonCode;

  LiveClassroomReconnectSessionState copyWith({
    LiveClassroomReconnectPhase? phase,
    int? reconnectAttempt,
    Object? failureReasonCode = _unset,
  }) {
    return LiveClassroomReconnectSessionState(
      role: role,
      phase: phase ?? this.phase,
      reconnectAttempt: reconnectAttempt ?? this.reconnectAttempt,
      failureReasonCode: failureReasonCode == _unset
          ? this.failureReasonCode
          : failureReasonCode as String?,
    );
  }

  @override
  List<Object?> get props => [role, phase, reconnectAttempt, failureReasonCode];
}

abstract interface class LiveClassroomReconnectSessionObserver {
  void record({
    required LiveClassroomReconnectRole role,
    required LiveClassroomReconnectPhase phase,
    required int reconnectAttempt,
    String? reasonCode,
    Object? error,
  });
}

final class AveliLiveClassroomReconnectSessionObserver
    implements LiveClassroomReconnectSessionObserver {
  const AveliLiveClassroomReconnectSessionObserver();

  @override
  void record({
    required LiveClassroomReconnectRole role,
    required LiveClassroomReconnectPhase phase,
    required int reconnectAttempt,
    String? reasonCode,
    Object? error,
  }) {
    AveliObservability.emit(
      eventName: 'live_classroom_reconnect_session_continuity',
      category: ObservabilityCategory.media,
      phase: phase.name,
      owner: 'live_classroom_reconnect_session',
      outcome: phase == LiveClassroomReconnectPhase.failed ? 'failed' : 'mark',
      severity: phase == LiveClassroomReconnectPhase.failed
          ? ObservabilitySeverity.error
          : ObservabilitySeverity.info,
      data: <String, Object?>{
        'role': role.name,
        'reconnect_attempt': reconnectAttempt,
        if (reasonCode != null) 'reason_code': reasonCode,
        if (error != null)
          'failure_class': AveliObservability.failureClass(error),
      },
    );
  }
}

final liveClassroomTeacherReconnectSessionControllerProvider =
    StateNotifierProvider.autoDispose.family<
      LiveClassroomReconnectSessionController,
      LiveClassroomReconnectSessionState,
      String
    >((ref, classroomId) {
      final publishController = ref.watch(
        liveClassroomTeacherPublishControllerProvider(classroomId).notifier,
      );
      final failureRecoveryController = ref.watch(
        liveClassroomTeacherFailureRecoveryControllerProvider(
          classroomId,
        ).notifier,
      );
      final controller = LiveClassroomReconnectSessionController(
        role: LiveClassroomReconnectRole.teacher,
        restoreSession: publishController.restoreAfterTransportReconnect,
        settleSession: publishController.settleAfterProviderReconnect,
        failureRecovery: (reasonCode) async {
          await failureRecoveryController.recover(
            LiveClassroomFailureKind.transportInterruption,
            reasonCode: reasonCode,
          );
        },
      );
      ref.listen<LiveClassroomTransportState>(
        liveClassroomTransportControllerProvider(classroomId),
        (previous, next) {
          unawaited(
            controller.observeTransportState(previous: previous, next: next),
          );
        },
      );
      return controller;
    });

final liveClassroomLearnerReconnectSessionControllerProvider =
    StateNotifierProvider.autoDispose.family<
      LiveClassroomReconnectSessionController,
      LiveClassroomReconnectSessionState,
      String
    >((ref, classroomId) {
      final subscribeController = ref.watch(
        liveClassroomLearnerSubscribeControllerProvider(classroomId).notifier,
      );
      final failureRecoveryController = ref.watch(
        liveClassroomLearnerFailureRecoveryControllerProvider(
          classroomId,
        ).notifier,
      );
      final controller = LiveClassroomReconnectSessionController(
        role: LiveClassroomReconnectRole.learner,
        restoreSession: subscribeController.restoreAfterTransportReconnect,
        failureRecovery: (reasonCode) async {
          await failureRecoveryController.recover(
            LiveClassroomFailureKind.transportInterruption,
            reasonCode: reasonCode,
          );
        },
      );
      ref.listen<LiveClassroomTransportState>(
        liveClassroomTransportControllerProvider(classroomId),
        (previous, next) {
          unawaited(
            controller.observeTransportState(previous: previous, next: next),
          );
        },
      );
      return controller;
    });

class LiveClassroomReconnectSessionController
    extends StateNotifier<LiveClassroomReconnectSessionState> {
  LiveClassroomReconnectSessionController({
    required LiveClassroomReconnectRole role,
    required LiveClassroomReconnectRestore restoreSession,
    required LiveClassroomReconnectFailureRecovery failureRecovery,
    LiveClassroomReconnectRestore? settleSession,
    LiveClassroomReconnectSessionObserver observer =
        const AveliLiveClassroomReconnectSessionObserver(),
  }) : _restoreSession = restoreSession,
       _settleSession = settleSession,
       _failureRecovery = failureRecovery,
       _observer = observer,
       super(LiveClassroomReconnectSessionState.initial(role: role));

  final LiveClassroomReconnectRestore _restoreSession;

  final LiveClassroomReconnectRestore? _settleSession;
  final LiveClassroomReconnectFailureRecovery _failureRecovery;
  final LiveClassroomReconnectSessionObserver _observer;

  bool _restoreInFlight = false;

  int _begun = 0;

  int? _cameBackAs;
  late LiveClassroomTransportState _transport;
  bool _closed = false;
  int _lastRestoredAttempt = 0;

  Future<void> observeTransportState({
    required LiveClassroomTransportState? previous,
    required LiveClassroomTransportState next,
  }) async {
    if (_closed) return;
    _transport = next;
    if (next.reconnectAttempt == 0) _lastRestoredAttempt = 0;
    switch (next.phase) {
      case LiveClassroomTransportPhase.reconnecting:
        _setReconnectState(
          phase: LiveClassroomReconnectPhase.reconnecting,
          reconnectAttempt: next.reconnectAttempt,
        );
      case LiveClassroomTransportPhase.connected:
        if (_restoreInFlight) {
          if (previous?.phase != LiveClassroomTransportPhase.connected &&
              next.reconnectAttempt > 0) {
            _cameBackAs = next.reconnectAttempt;
            _setReconnectState(
              phase: LiveClassroomReconnectPhase.restoring,
              reconnectAttempt: next.reconnectAttempt,
            );
          }
          return;
        }
        if (next.reconnectAttempt > 0 &&
            next.reconnectAttempt != _lastRestoredAttempt) {
          await _restoreAfterReconnect(next.reconnectAttempt);
          return;
        }
        if (previous?.phase == LiveClassroomTransportPhase.reconnecting) {
          await _settleAfterProviderReconnect(next.reconnectAttempt);
          return;
        }
        if (previous?.phase != LiveClassroomTransportPhase.connected) {
          _setReconnectState(
            phase: LiveClassroomReconnectPhase.monitoring,
            reconnectAttempt: next.reconnectAttempt,
          );
        }
      case LiveClassroomTransportPhase.failed:
        if (previous?.phase == LiveClassroomTransportPhase.reconnecting ||
            next.failureReasonCode ==
                'live_classroom_transport.reconnect_exhausted') {
          await _handleReconnectFailure(
            next.failureReasonCode ??
                'live_classroom_reconnect.transport_failed',
            next.reconnectAttempt,
          );
        }
      case LiveClassroomTransportPhase.displaced:
        _setReconnectState(
          phase: LiveClassroomReconnectPhase.displaced,
          reconnectAttempt: next.reconnectAttempt,
          reasonCode: next.failureReasonCode,
        );
      case LiveClassroomTransportPhase.idle:
      case LiveClassroomTransportPhase.disabled:
      case LiveClassroomTransportPhase.requestingAuthority:
      case LiveClassroomTransportPhase.connecting:
      case LiveClassroomTransportPhase.disconnecting:
      case LiveClassroomTransportPhase.disconnected:
      case LiveClassroomTransportPhase.authorityExpired:
      case LiveClassroomTransportPhase.disposed:
        break;
    }
  }

  Future<void> disposeController() async {
    if (_closed) return;
    _closed = true;
    _setState(
      state.copyWith(
        phase: LiveClassroomReconnectPhase.disposed,
        failureReasonCode: null,
      ),
    );
  }

  @override
  void dispose() {
    unawaited(disposeController());
    super.dispose();
  }

  Future<void> _settleAfterProviderReconnect(int reconnectAttempt) async {
    final settle = _settleSession;
    if (settle == null) {
      _setReconnectState(
        phase: LiveClassroomReconnectPhase.restored,
        reconnectAttempt: reconnectAttempt,
      );
      return;
    }
    final begun = _beginRestoring(reconnectAttempt);
    try {
      await settle();
    } catch (_) {
    }
    _finishRestoring(begun, reconnectAttempt);
  }

  int _beginRestoring(int reconnectAttempt) {
    _setReconnectState(
      phase: LiveClassroomReconnectPhase.restoring,
      reconnectAttempt: reconnectAttempt,
    );
    return ++_begun;
  }

  void _finishRestoring(int begun, int reconnectAttempt) {
    if (_closed ||
        begun != _begun ||
        state.phase != LiveClassroomReconnectPhase.restoring) {
      return;
    }
    _setReconnectState(
      phase: _transport.isConnected
          ? LiveClassroomReconnectPhase.restored
          : LiveClassroomReconnectPhase.monitoring,
      reconnectAttempt: reconnectAttempt,
    );
  }

  Future<void> _restoreAfterReconnect(int reconnectAttempt) async {
    if (_restoreInFlight || _closed) return;
    _restoreInFlight = true;
    final begun = _beginRestoring(reconnectAttempt);
    var attempt = reconnectAttempt;
    try {
      while (true) {
        _cameBackAs = null;
        try {
          if (attempt == _lastRestoredAttempt) {
            await _settleSession?.call();
          } else {
            await _restoreSession();
            if (attempt <= _transport.reconnectAttempt) {
              _lastRestoredAttempt = attempt;
            }
          }
        } catch (_) {
          if (_cameBackAs == null) rethrow;
        }
        final again = _cameBackAs;
        if (again == null) break;
        attempt = again;
      }
      _finishRestoring(begun, attempt);
    } catch (error) {
      await _handleReconnectFailure(
        'live_classroom_reconnect.restore_failed',
        attempt,
        error: error,
      );
    } finally {
      _restoreInFlight = false;
    }
  }

  Future<void> _handleReconnectFailure(
    String reasonCode,
    int reconnectAttempt, {
    Object? error,
  }) async {
    _setReconnectState(
      phase: LiveClassroomReconnectPhase.failed,
      reconnectAttempt: reconnectAttempt,
      reasonCode: reasonCode,
      error: error,
    );
    await _failureRecovery(reasonCode);
  }

  void _setReconnectState({
    required LiveClassroomReconnectPhase phase,
    required int reconnectAttempt,
    String? reasonCode,
    Object? error,
  }) {
    _observer.record(
      role: state.role,
      phase: phase,
      reconnectAttempt: reconnectAttempt,
      reasonCode: reasonCode,
      error: error,
    );
    _setState(
      state.copyWith(
        phase: phase,
        reconnectAttempt: reconnectAttempt,
        failureReasonCode: reasonCode,
      ),
    );
  }

  void _setState(LiveClassroomReconnectSessionState nextState) {
    if (!mounted) return;
    state = nextState;
  }
}
