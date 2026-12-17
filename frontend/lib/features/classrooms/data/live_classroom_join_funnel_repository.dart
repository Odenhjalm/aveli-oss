import 'package:aveli/features/classrooms/data/classroom_invitation.dart';
import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/auth_repository.dart' show apiClientProvider;
import 'package:aveli/core/observability/aveli_observability.dart';

enum LiveClassroomJoinFunnelEvent {
  joinRequested('join_requested'),

  joinBlocked('join_blocked'),
  tokenIssued('token_issued'),
  tokenDenied('token_denied'),
  transportConnected('transport_connected'),
  runtimeFailed('runtime_failed');

  const LiveClassroomJoinFunnelEvent(this.wireName);

  final String wireName;
}

abstract interface class LiveClassroomJoinFunnelSink {
  String beginAttempt();

  String? get currentAttemptId;

  void report({
    required LiveClassroomJoinFunnelEvent event,
    required String classroomId,
    required String audience,
    String? gatheringId,
    String? liveState,
    bool? canJoinLive,
    String? transportPhase,
    String? failureReasonCode,
    String? failureKind,
    String? failureClass,
    String? httpStatusClass,
    int? durationMs,
  });
}

final class InertLiveClassroomJoinFunnelSink
    implements LiveClassroomJoinFunnelSink {
  const InertLiveClassroomJoinFunnelSink();

  @override
  String beginAttempt() => '';

  @override
  String? get currentAttemptId => null;

  @override
  void report({
    required LiveClassroomJoinFunnelEvent event,
    required String classroomId,
    required String audience,
    String? gatheringId,
    String? liveState,
    bool? canJoinLive,
    String? transportPhase,
    String? failureReasonCode,
    String? failureKind,
    String? failureClass,
    String? httpStatusClass,
    int? durationMs,
  }) {}
}

final class LiveClassroomJoinFunnelRepository
    implements LiveClassroomJoinFunnelSink {
  LiveClassroomJoinFunnelRepository(this._client, {this.invitation});
  final ClassroomInvitation? invitation;

  final ApiClient _client;

  String? _attemptId;

  @override
  String beginAttempt() {
    final id = AveliObservability.newId('join');
    _attemptId = id;
    return id;
  }

  @override
  String? get currentAttemptId => _attemptId;

  @override
  void report({
    required LiveClassroomJoinFunnelEvent event,
    required String classroomId,
    required String audience,
    String? gatheringId,
    String? liveState,
    bool? canJoinLive,
    String? transportPhase,
    String? failureReasonCode,
    String? failureKind,
    String? failureClass,
    String? httpStatusClass,
    int? durationMs,
  }) {
    unawaited(
      _ship(
        event: event,
        classroomId: classroomId,
        audience: audience,
        gatheringId: gatheringId,
        liveState: liveState,
        canJoinLive: canJoinLive,
        transportPhase: transportPhase,
        failureReasonCode: failureReasonCode,
        failureKind: failureKind,
        failureClass: failureClass,
        httpStatusClass: httpStatusClass,
        durationMs: durationMs,
      ).catchError((_) {}),
    );
  }

  Future<void> _ship({
    required LiveClassroomJoinFunnelEvent event,
    required String classroomId,
    required String audience,
    String? gatheringId,
    String? liveState,
    bool? canJoinLive,
    String? transportPhase,
    String? failureReasonCode,
    String? failureKind,
    String? failureClass,
    String? httpStatusClass,
    int? durationMs,
  }) async {
    final normalizedClassroom = classroomId.trim();
    final attemptId = _attemptId;
    if (normalizedClassroom.isEmpty || attemptId == null || attemptId.isEmpty) {
      return;
    }
    try {
      await _client.raw.post<Object?>(
        invitation.endpoint(normalizedClassroom, 'live/join-funnel', 'join-funnel'),
        data: <String, Object?>{
          'funnel_event': event.wireName,
          'audience': audience,
          'attempt_id': attemptId,
          if (gatheringId != null) 'gathering_id': gatheringId,
          if (liveState != null) 'live_state': liveState,
          if (canJoinLive != null) 'can_join_live': canJoinLive,
          if (transportPhase != null) 'transport_phase': transportPhase,
          if (failureReasonCode != null)
            'failure_reason_code': failureReasonCode,
          if (failureKind != null) 'failure_kind': failureKind,
          if (failureClass != null) 'failure_class': failureClass,
          if (httpStatusClass != null) 'http_status_class': httpStatusClass,
          if (durationMs != null) 'duration_ms': durationMs,
        },
      );
    } catch (_) {
    }
  }
}

final liveClassroomJoinFunnelSinkProvider =
    Provider<LiveClassroomJoinFunnelSink>((ref) {
      return LiveClassroomJoinFunnelRepository(ref.watch(apiClientProvider), invitation: ref.watch(classroomInvitationProvider));
    });
