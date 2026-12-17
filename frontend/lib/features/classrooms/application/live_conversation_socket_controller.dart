import 'package:aveli/features/classrooms/data/classroom_invitation.dart';
import 'dart:async';

import 'package:equatable/equatable.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/auth_repository.dart' show tokenStorageProvider;
import 'package:aveli/core/auth/auth_controller.dart'
    show authControllerProvider;
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/core/runtime/live_classroom_runtime_activation.dart';
import 'package:aveli/features/classrooms/data/live_conversation_delivered_message.dart';
import 'package:aveli/features/classrooms/data/live_conversation_moderated_message.dart';
import 'package:aveli/features/classrooms/data/live_conversation_socket_boundary.dart';

const liveConversationSocketReasonPrefix = 'live_conversation_socket';

String liveConversationSocketConnectFailedReason(Object error) {
  return '$liveConversationSocketReasonPrefix.connect_failed'
      '.${AveliObservability.failureClass(error)}';
}

const int liveConversationSocketCloseLessonEnded = 4001;
const int liveConversationSocketCloseEligibilityLost = 4002;
const int liveConversationSocketCloseSuperseded = 4003;
const int liveConversationSocketCloseTeardown = 4004;
const int liveConversationSocketCloseRefused = 1008;

String? liveConversationSocketClosureReason(int? closeCode) {
  return switch (closeCode) {
    liveConversationSocketCloseLessonEnded =>
      '$liveConversationSocketReasonPrefix.lesson_ended',
    liveConversationSocketCloseEligibilityLost =>
      '$liveConversationSocketReasonPrefix.eligibility_lost',
    liveConversationSocketCloseSuperseded =>
      '$liveConversationSocketReasonPrefix.superseded',
    liveConversationSocketCloseTeardown =>
      '$liveConversationSocketReasonPrefix.teardown',
    liveConversationSocketCloseRefused =>
      '$liveConversationSocketReasonPrefix.refused',
    null => null,
    _ => '$liveConversationSocketReasonPrefix.closed',
  };
}

enum LiveConversationSocketPhase {
  idle,
  connecting,
  connected,

  reconnecting,
  closing,
  closed,
  failed,
  disposed,
}

bool liveConversationSocketMayReconnect(int? closeCode) {
  return switch (closeCode) {
    liveConversationSocketCloseLessonEnded => false,
    liveConversationSocketCloseEligibilityLost => false,
    liveConversationSocketCloseSuperseded => false,
    liveConversationSocketCloseRefused => false,
    _ => true,
  };
}

typedef LiveConversationReconnectBackoff = Duration Function(int attempt);

Duration liveConversationDefaultReconnectBackoff(int attempt) {
  const step = Duration(seconds: 2);
  const ceiling = Duration(seconds: 30);
  final scaled = step * attempt;
  return scaled > ceiling ? ceiling : scaled;
}

const liveConversationDefaultMaxReconnectAttempts = 6;

typedef LiveConversationReconnectDelay = Future<void> Function(Duration);

Future<void> _delayFor(Duration duration) => Future<void>.delayed(duration);

enum LiveConversationIntentSubmission {
  submitted,
  emptyBody,
  socketNotHeld,
  sendFailed,
}

final class LiveConversationSocketState extends Equatable {
  const LiveConversationSocketState({
    required this.classroomId,
    required this.phase,
    required this.discardedInboundFrames,
    required this.deliveredMessages,
    required this.pendingIntents,
    this.reasonCode,
    this.closeCode,
    this.reestablishmentCount = 0,
  });

  factory LiveConversationSocketState.initial(String classroomId) {
    return LiveConversationSocketState(
      classroomId: classroomId,
      phase: LiveConversationSocketPhase.idle,
      discardedInboundFrames: 0,
      deliveredMessages: const <LiveConversationDeliveredMessage>[],
      pendingIntents: const <LiveConversationPendingIntent>[],
    );
  }

  final String classroomId;
  final LiveConversationSocketPhase phase;

  final int discardedInboundFrames;

  final List<LiveConversationDeliveredMessage> deliveredMessages;

  final List<LiveConversationPendingIntent> pendingIntents;
  final String? reasonCode;
  final int? closeCode;

  final int reestablishmentCount;

  bool get isHeld =>
      phase == LiveConversationSocketPhase.connecting ||
      phase == LiveConversationSocketPhase.connected;

  int get lastReceivedSequence => deliveredMessages.isEmpty
      ? 0
      : deliveredMessages
            .map((message) => message.messageSequence)
            .reduce((a, b) => a > b ? a : b);

  int get gapFreeThroughSequence {
    final sequences =
        deliveredMessages.map((message) => message.messageSequence).toList()
          ..sort();
    var through = 0;
    for (final sequence in sequences) {
      if (sequence == through + 1) {
        through = sequence;
        continue;
      }
      if (sequence > through + 1) break;
    }
    return through;
  }

  LiveConversationSocketState copyWith({
    LiveConversationSocketPhase? phase,
    int? discardedInboundFrames,
    List<LiveConversationDeliveredMessage>? deliveredMessages,
    List<LiveConversationPendingIntent>? pendingIntents,
    String? reasonCode,
    int? closeCode,
    int? reestablishmentCount,
    bool clearReasonCode = false,
    bool clearCloseCode = false,
  }) {
    return LiveConversationSocketState(
      classroomId: classroomId,
      phase: phase ?? this.phase,
      discardedInboundFrames:
          discardedInboundFrames ?? this.discardedInboundFrames,
      deliveredMessages: deliveredMessages ?? this.deliveredMessages,
      pendingIntents: pendingIntents ?? this.pendingIntents,
      reasonCode: clearReasonCode ? null : (reasonCode ?? this.reasonCode),
      closeCode: clearCloseCode ? null : (closeCode ?? this.closeCode),
      reestablishmentCount: reestablishmentCount ?? this.reestablishmentCount,
    );
  }

  @override
  List<Object?> get props => [
    classroomId,
    phase,
    discardedInboundFrames,
    deliveredMessages,
    pendingIntents,
    reasonCode,
    closeCode,
    reestablishmentCount,
  ];
}

typedef LiveConversationSocketEndpointResolver =
    Uri Function(int afterMessageSequence);
typedef LiveConversationSocketCredentialReader = Future<String?> Function();

final class LiveConversationSocketController
    extends StateNotifier<LiveConversationSocketState> {
  LiveConversationSocketController({
    required this.classroomId,
    required LiveConversationSocketBoundary boundary,
    required LiveConversationSocketEndpointResolver resolveEndpoint,
    required LiveConversationSocketCredentialReader readCredential,
    this.authoringSubjectId,
    LiveConversationReconnectBackoff backoff =
        liveConversationDefaultReconnectBackoff,
    int maxReconnectAttempts = liveConversationDefaultMaxReconnectAttempts,
    LiveConversationReconnectDelay delay = _delayFor,
  }) : _boundary = boundary,
       _resolveEndpoint = resolveEndpoint,
       _readCredential = readCredential,
       _backoff = backoff,
       _maxReconnectAttempts = maxReconnectAttempts,
       _delay = delay,
       super(LiveConversationSocketState.initial(classroomId));

  final String classroomId;

  final String? authoringSubjectId;

  final LiveConversationSocketBoundary _boundary;
  final LiveConversationSocketEndpointResolver _resolveEndpoint;
  final LiveConversationSocketCredentialReader _readCredential;
  final LiveConversationReconnectBackoff _backoff;
  final int _maxReconnectAttempts;
  final LiveConversationReconnectDelay _delay;

  LiveConversationSocketLink? _link;
  StreamSubscription<Object?>? _inbound;
  bool _disposed = false;
  int _submittedIntents = 0;

  int _generation = 0;
  bool _reconnecting = false;

  Future<void> open() async {
    if (_disposed || state.isHeld || _reconnecting) return;
    _generation += 1;
    await _establish();
  }

  Future<bool> _establish() async {
    if (_disposed) return false;
    final generation = _generation;

    state = state.copyWith(
      phase: LiveConversationSocketPhase.connecting,
      clearReasonCode: true,
      clearCloseCode: true,
    );

    final credential = await _readCredential();
    if (_disposed || generation != _generation) return false;
    if (credential == null || credential.isEmpty) {
      state = state.copyWith(
        phase: LiveConversationSocketPhase.failed,
        reasonCode: '$liveConversationSocketReasonPrefix.no_credential',
      );
      return false;
    }

    final LiveConversationSocketLink link;
    try {
      link = await _boundary.connect(
        endpoint: _resolveEndpoint(state.gapFreeThroughSequence),
        authorization: credential,
      );
    } catch (error) {
      if (_disposed || generation != _generation) return false;
      state = state.copyWith(
        phase: LiveConversationSocketPhase.failed,
        reasonCode: liveConversationSocketConnectFailedReason(error),
      );
      return false;
    }

    if (_disposed || generation != _generation) {
      unawaited(link.close());
      return false;
    }

    _link = link;
    _inbound = link.inbound.listen(
      _receiveInboundFrame,
      onError: (Object error) => _handleClosure(
        reasonCode: liveConversationSocketConnectFailedReason(error),
      ),
      onDone: () => _handleClosure(),
      cancelOnError: false,
    );
    state = state.copyWith(phase: LiveConversationSocketPhase.connected);
    return true;
  }

  Future<void> _reestablishAfterDrop() async {
    if (_disposed || _reconnecting) return;
    _reconnecting = true;
    final generation = _generation;
    try {
      for (var attempt = 1; attempt <= _maxReconnectAttempts; attempt += 1) {
        if (_disposed || generation != _generation) return;
        state = state.copyWith(
          phase: LiveConversationSocketPhase.reconnecting,
          reasonCode: '$liveConversationSocketReasonPrefix.reconnecting',
        );
        await _delay(_backoff(attempt));
        if (_disposed || generation != _generation) return;
        if (await _establish()) {
          state = state.copyWith(
            reestablishmentCount: state.reestablishmentCount + 1,
          );
          return;
        }
      }
      if (_disposed || generation != _generation) return;
      state = state.copyWith(
        phase: LiveConversationSocketPhase.failed,
        reasonCode: '$liveConversationSocketReasonPrefix.reconnect_exhausted',
      );
    } finally {
      if (generation == _generation) _reconnecting = false;
    }
  }

  Future<LiveConversationIntentSubmission> submitMessageIntent(
    String messageBody,
  ) async {
    if (_disposed) return LiveConversationIntentSubmission.socketNotHeld;
    final body = messageBody.trim();
    if (body.isEmpty) return LiveConversationIntentSubmission.emptyBody;

    final link = _link;
    if (link == null || state.phase != LiveConversationSocketPhase.connected) {
      return LiveConversationIntentSubmission.socketNotHeld;
    }

    try {
      link.send(encodeLiveConversationMessageIntent(body));
    } catch (error) {
      return LiveConversationIntentSubmission.sendFailed;
    }

    _submittedIntents += 1;
    state = state.copyWith(
      pendingIntents: List<LiveConversationPendingIntent>.unmodifiable([
        ...state.pendingIntents,
        LiveConversationPendingIntent(
          localId: 'intent-$_submittedIntents',
          messageBody: body,
        ),
      ]),
    );
    return LiveConversationIntentSubmission.submitted;
  }

  void mergeProjectedMessage(LiveConversationDeliveredMessage message) {
    if (_disposed) return;
    state = state.copyWith(
      deliveredMessages: mergeLiveConversationDeliveredMessage(
        state.deliveredMessages,
        message,
      ),
    );
  }

  Future<void> close() async {
    _generation += 1;
    final wasReconnecting = _reconnecting;
    _reconnecting = false;
    if (_link == null) {
      final wasOnItsWay =
          wasReconnecting ||
          state.phase == LiveConversationSocketPhase.connecting ||
          state.phase == LiveConversationSocketPhase.reconnecting;
      if (wasOnItsWay && !_disposed) {
        state = state.copyWith(
          phase: LiveConversationSocketPhase.closed,
          reasonCode: '$liveConversationSocketReasonPrefix.closed_by_client',
        );
      }
      return;
    }
    state = state.copyWith(phase: LiveConversationSocketPhase.closing);
    await _teardown();
    if (_disposed) return;
    state = state.copyWith(
      phase: LiveConversationSocketPhase.closed,
      reasonCode: '$liveConversationSocketReasonPrefix.closed_by_client',
    );
  }

  Future<void> disposeSocket() async {
    if (_disposed) return;
    _disposed = true;
    _generation += 1;
    _reconnecting = false;
    await _teardown();
    state = state.copyWith(phase: LiveConversationSocketPhase.disposed);
  }

  void _receiveInboundFrame(Object? frame) {
    if (_disposed) return;
    final delivered = parseLiveConversationDeliveryFrame(frame);
    if (delivered == null) {
      final moderated = parseLiveConversationModerationFrame(frame);
      if (moderated != null) {
        _applyModeration(moderated);
        return;
      }
      state = state.copyWith(
        discardedInboundFrames: state.discardedInboundFrames + 1,
      );
      return;
    }
    state = state.copyWith(
      deliveredMessages: mergeLiveConversationDeliveredMessage(
        state.deliveredMessages,
        delivered,
      ),
      pendingIntents: reconcileLiveConversationPendingIntents(
        state.pendingIntents,
        delivered,
        alreadyDelivered: state.deliveredMessages,
        authoringSubjectId: authoringSubjectId,
      ),
    );
  }

  void _applyModeration(LiveConversationModeratedMessage moderated) {
    state = state.copyWith(
      deliveredMessages: applyLiveConversationModeratedMessage(
        state.deliveredMessages,
        moderated,
      ),
    );
  }

  void _handleClosure({String? reasonCode}) {
    if (_disposed) return;
    if (state.phase == LiveConversationSocketPhase.closing ||
        state.phase == LiveConversationSocketPhase.closed) {
      return;
    }
    final closeCode = _link?.closeCode;
    final link = _link;
    _link = null;
    unawaited(_inbound?.cancel());
    _inbound = null;
    unawaited(link?.close());
    state = state.copyWith(
      phase: LiveConversationSocketPhase.closed,
      reasonCode:
          reasonCode ??
          liveConversationSocketClosureReason(closeCode) ??
          '$liveConversationSocketReasonPrefix.closed',
      closeCode: closeCode,
    );
    if (liveConversationSocketMayReconnect(closeCode)) {
      unawaited(_reestablishAfterDrop());
    }
  }

  Future<void> _teardown() async {
    final subscription = _inbound;
    final link = _link;
    _inbound = null;
    _link = null;
    await subscription?.cancel();
    await link?.close();
  }

  @override
  void dispose() {
    _disposed = true;
    unawaited(_inbound?.cancel());
    unawaited(_link?.close());
    _inbound = null;
    _link = null;
    super.dispose();
  }
}

final liveConversationRegisterFeatureFlagProvider = Provider<bool>((ref) {
  return ref.watch(liveClassroomRuntimeActivationProvider);
});

final liveConversationSocketBoundaryProvider =
    Provider<LiveConversationSocketBoundary>((ref) {
      return const WebSocketChannelConversationSocketBoundary();
    });

final liveConversationSocketControllerProvider = StateNotifierProvider
    .autoDispose
    .family<
      LiveConversationSocketController,
      LiveConversationSocketState,
      String
    >((ref, classroomId) {
      final boundary = ref.watch(liveConversationSocketBoundaryProvider);
      final config = ref.watch(appConfigProvider);
      final tokens = ref.watch(tokenStorageProvider);
      final lesson = ref.watch(classroomInvitationProvider.select((scope) => scope.lessonFor(classroomId)));
      final controller = LiveConversationSocketController(
        classroomId: classroomId,
        boundary: boundary,
        resolveEndpoint: (afterMessageSequence) =>
            liveConversationSocketEndpoint(
              apiBaseUrl: Uri.parse(config.apiBaseUrl),
              classroomId: classroomId,
              invitedLessonId: lesson,
              afterMessageSequence: afterMessageSequence,
            ),
        readCredential: tokens.readAccessToken,
        authoringSubjectId: lesson == null
            ? ref.read(authControllerProvider).sessionScope.userId
            : ref.watch(authControllerProvider.select((auth) => auth.sessionUserId)),
      );
      ref.onDispose(() {
        unawaited(controller.disposeSocket());
      });
      return controller;
    });
