import 'dart:async';

import 'package:equatable/equatable.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/features/classrooms/application/live_classroom_failure_recovery_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_runtime_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_transport_controller.dart';
import 'package:aveli/features/classrooms/data/live_classroom_join_funnel_repository.dart';
import 'package:aveli/features/classrooms/data/live_classroom_transport_authority_repository.dart';

typedef LiveClassroomJoinKey = ({String classroomId, String gatheringId});

typedef LiveClassroomFailureRecoveryResolver =
    LiveClassroomFailureRecoveryCommands Function();

typedef LiveClassroomJoinDelay = Future<void> Function(Duration duration);

const List<Duration> _liveNotReadyBackoff = [
  Duration(seconds: 1),
  Duration(seconds: 2),
  Duration(seconds: 3),
  Duration(seconds: 5),
  Duration(seconds: 8),
  Duration(seconds: 8),
  Duration(seconds: 8),
  Duration(seconds: 8),
  Duration(seconds: 8),
  Duration(seconds: 8),
];

final liveClassroomTeacherJoinControllerProvider = StateNotifierProvider
    .autoDispose
    .family<
      LiveClassroomJoinController,
      LiveClassroomJoinState,
      LiveClassroomJoinKey
    >((ref, key) {
      final runtimeController = ref.watch(
        liveClassroomTeacherRuntimeControllerProvider(key.classroomId),
      );
      final transportController = ref.watch(
        liveClassroomTransportControllerProvider(key.classroomId).notifier,
      );
      ref.onDispose(() => unawaited(runtimeController.stop()));
      return LiveClassroomJoinController(
        gatheringId: key.gatheringId,
        runtimeController: runtimeController,
        transportController: transportController,
        funnelSink: ref.watch(liveClassroomJoinFunnelSinkProvider),
        audience: 'teacher',
        failureRecoveryResolver: () => ref.read(
          liveClassroomTeacherFailureRecoveryControllerProvider(
            key.classroomId,
          ).notifier,
        ),
      );
    });

final liveClassroomLearnerJoinControllerProvider = StateNotifierProvider
    .autoDispose
    .family<
      LiveClassroomJoinController,
      LiveClassroomJoinState,
      LiveClassroomJoinKey
    >((ref, key) {
      final runtimeController = ref.watch(
        liveClassroomLearnerRuntimeControllerProvider(key.classroomId),
      );
      final transportController = ref.watch(
        liveClassroomTransportControllerProvider(key.classroomId).notifier,
      );
      ref.onDispose(() => unawaited(runtimeController.stop()));
      return LiveClassroomJoinController(
        gatheringId: key.gatheringId,
        runtimeController: runtimeController,
        transportController: transportController,
        funnelSink: ref.watch(liveClassroomJoinFunnelSinkProvider),
        audience: 'learner',
        failureRecoveryResolver: () => ref.read(
          liveClassroomLearnerFailureRecoveryControllerProvider(
            key.classroomId,
          ).notifier,
        ),
      );
    });

enum LiveClassroomJoinPhase { idle, joining, joined, failed }

final class LiveClassroomJoinState extends Equatable {
  const LiveClassroomJoinState({
    required this.gatheringId,
    required this.phase,
    this.failureReasonCode,
  });

  factory LiveClassroomJoinState.initial(String gatheringId) {
    return LiveClassroomJoinState(
      gatheringId: gatheringId,
      phase: LiveClassroomJoinPhase.idle,
    );
  }

  final String gatheringId;
  final LiveClassroomJoinPhase phase;
  final String? failureReasonCode;

  bool get isJoining => phase == LiveClassroomJoinPhase.joining;
  bool get isJoined => phase == LiveClassroomJoinPhase.joined;
  bool get canJoin => phase != LiveClassroomJoinPhase.joining && !isJoined;

  @override
  List<Object?> get props => [gatheringId, phase, failureReasonCode];
}

class LiveClassroomJoinController
    extends StateNotifier<LiveClassroomJoinState> {
  LiveClassroomJoinController({
    required String gatheringId,
    required LiveClassroomRuntimeController runtimeController,
    required LiveClassroomTransportController transportController,
    LiveClassroomFailureRecoveryResolver? failureRecoveryResolver,
    LiveClassroomJoinFunnelSink funnelSink =
        const InertLiveClassroomJoinFunnelSink(),
    String audience = 'teacher',
    LiveClassroomJoinDelay? delay,
  }) : _runtimeController = runtimeController,
       _transportController = transportController,
       _failureRecoveryResolver = failureRecoveryResolver,
       _funnelSink = funnelSink,
       _audience = audience,
       _delay = delay ?? Future<void>.delayed,
       super(LiveClassroomJoinState.initial(gatheringId)) {
    _releaseTransportListener = _transportController.addListener(
      _onTransportChanged,
      fireImmediately: false,
    );
  }

  final LiveClassroomRuntimeController _runtimeController;
  final LiveClassroomTransportController _transportController;
  final LiveClassroomFailureRecoveryResolver? _failureRecoveryResolver;
  final LiveClassroomJoinFunnelSink _funnelSink;
  final String _audience;
  final LiveClassroomJoinDelay _delay;
  RemoveListener? _releaseTransportListener;

  LiveClassroomJoinState get currentState => state;

  String? _attemptLiveState;
  bool? _attemptCanJoinLive;

  void _onTransportChanged(LiveClassroomTransportState transportState) {
    if (!mounted) return;
    if (!state.isJoined) return;
    if (transportState.hasActiveLifecycle) return;
    state = LiveClassroomJoinState(
      gatheringId: state.gatheringId,
      phase: LiveClassroomJoinPhase.idle,
      failureReasonCode: transportState.failureReasonCode,
    );
  }

  @override
  void dispose() {
    _releaseTransportListener?.call();
    _releaseTransportListener = null;
    super.dispose();
  }

  void reportBlockedAttempt({
    required String reasonCode,
    String? liveState,
    bool? canJoinLive,
  }) {
    _attemptLiveState = liveState;
    _attemptCanJoinLive = canJoinLive;
    _beginFunnelAttempt();
    _reportFunnel(
      LiveClassroomJoinFunnelEvent.joinBlocked,
      failureReasonCode: reasonCode,
    );
  }

  Future<void> join({String? liveState, bool? canJoinLive}) async {
    if (!state.canJoin) return;
    _attemptLiveState = liveState;
    _attemptCanJoinLive = canJoinLive;
    state = LiveClassroomJoinState(
      gatheringId: state.gatheringId,
      phase: LiveClassroomJoinPhase.joining,
    );
    final stopwatch = Stopwatch()..start();
    _beginFunnelAttempt();
    _reportFunnel(LiveClassroomJoinFunnelEvent.joinRequested);
    try {
      var attempt = 0;
      while (true) {
        await _runtimeController.start();
        final transportState = _transportController.state;
        if (transportState.isConnected) break;

        final failed = transportState.failureReasonCode;
        if (failed != liveClassroomTransportLiveNotReadyReason ||
            attempt >= _liveNotReadyBackoff.length) {
          break;
        }
        await _requestTransientRecovery(reasonCode: failed!);
        await _delay(_liveNotReadyBackoff[attempt]);
        attempt += 1;
        if (!mounted) return;
      }

      final transportState = _transportController.state;
      if (!transportState.isConnected) {
        final reasonCode =
            transportState.failureReasonCode ??
            'live_classroom_join.transport_not_connected';
        state = LiveClassroomJoinState(
          gatheringId: state.gatheringId,
          phase: LiveClassroomJoinPhase.failed,
          failureReasonCode: reasonCode,
        );
        _reportFunnel(
          _terminalEventForReason(reasonCode),
          failureReasonCode: reasonCode,
          httpStatusClass:
              transportState.failureHttpStatusClass ??
              _httpStatusClassForReason(reasonCode),
          durationMs: stopwatch.elapsedMilliseconds,
        );
        return;
      }
      state = LiveClassroomJoinState(
        gatheringId: state.gatheringId,
        phase: LiveClassroomJoinPhase.joined,
      );
      _reportFunnel(
        LiveClassroomJoinFunnelEvent.transportConnected,
        durationMs: stopwatch.elapsedMilliseconds,
      );
    } catch (error, stackTrace) {
      state = LiveClassroomJoinState(
        gatheringId: state.gatheringId,
        phase: LiveClassroomJoinPhase.failed,
        failureReasonCode: 'live_classroom_join.runtime_failed',
      );
      _reportFunnel(
        LiveClassroomJoinFunnelEvent.runtimeFailed,
        failureReasonCode: 'live_classroom_join.runtime_failed',
        failureKind: LiveClassroomFailureKind.runtimeException.name,
        failureClass: error.runtimeType.toString(),
        durationMs: stopwatch.elapsedMilliseconds,
      );
      await _requestFailureRecovery(error: error, stackTrace: stackTrace);
    }
  }

  static LiveClassroomJoinFunnelEvent _terminalEventForReason(
    String reasonCode,
  ) {
    const authorityFailures = {
      liveClassroomTransportUpgradeRequiredReason,
      'live_classroom_transport.authority_denied',
      'live_classroom_transport.classroom_not_found',
      'live_classroom_transport.authority_unavailable',
      'live_classroom_transport.authority_request_failed',
      'live_classroom_transport.authority_expired',
      'live_classroom_transport.invalid_authority',
      liveClassroomTransportLiveEndedReason,
      liveClassroomTransportLiveClosingReason,
    };
    return authorityFailures.contains(reasonCode)
        ? LiveClassroomJoinFunnelEvent.tokenDenied
        : LiveClassroomJoinFunnelEvent.runtimeFailed;
  }

  static String? _httpStatusClassForReason(String reasonCode) {
    return switch (reasonCode) {
      liveClassroomTransportUpgradeRequiredReason => '4xx',
      'live_classroom_transport.authority_denied' => '4xx',
      'live_classroom_transport.classroom_not_found' => '4xx',
      'live_classroom_transport.authority_unavailable' => '5xx',
      liveClassroomTransportLiveEndedReason => '4xx',
      liveClassroomTransportLiveClosingReason => '4xx',
      _ => null,
    };
  }

  void _beginFunnelAttempt() {
    try {
      _funnelSink.beginAttempt();
    } catch (_) {
    }
  }

  void _reportFunnel(
    LiveClassroomJoinFunnelEvent event, {
    String? failureReasonCode,
    String? failureKind,
    String? failureClass,
    String? httpStatusClass,
    int? durationMs,
  }) {
    try {
      final transportState = _transportController.state;
      _funnelSink.report(
        event: event,
        classroomId: transportState.classroomId,
        audience: _audience,
        gatheringId: state.gatheringId,
        liveState: _attemptLiveState,
        canJoinLive: _attemptCanJoinLive,
        transportPhase: transportState.phase.name,
        failureReasonCode: failureReasonCode,
        failureKind: failureKind,
        failureClass: failureClass,
        httpStatusClass: httpStatusClass,
        durationMs: durationMs,
      );
    } catch (_) {
    }
  }

  Future<void> _requestTransientRecovery({required String reasonCode}) async {
    final resolve = _failureRecoveryResolver;
    if (resolve == null) return;
    try {
      await resolve().recover(
        LiveClassroomFailureKind.providerTransientError,
        reasonCode: reasonCode,
      );
    } catch (_) {
    }
  }

  Future<void> _requestFailureRecovery({
    required Object error,
    required StackTrace stackTrace,
  }) async {
    final resolve = _failureRecoveryResolver;
    if (resolve == null) return;
    try {
      await resolve().recover(
        LiveClassroomFailureKind.runtimeException,
        reasonCode: 'live_classroom_join.runtime_failed',
        error: error,
        stackTrace: stackTrace,
      );
    } catch (_) {
    }
  }
}
