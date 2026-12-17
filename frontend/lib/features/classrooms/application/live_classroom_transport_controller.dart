import 'package:aveli/features/classrooms/data/classroom_invitation.dart';
import 'dart:async';

import 'package:equatable/equatable.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/core/observability/unhandled_error_reporter.dart';
import 'package:aveli/core/runtime/live_classroom_runtime_activation.dart';
import 'package:aveli/api/auth_repository.dart' show apiClientProvider;
import 'package:aveli/features/classrooms/application/classroom_entry_view_provider.dart';
import 'package:aveli/features/classrooms/data/live_classroom_transport_authority_repository.dart';
import 'package:aveli/features/classrooms/data/livekit_room_transport_boundary.dart';

const liveClassroomTransportConnectFailedReasonPrefix =
    'live_classroom_transport.connect_failed';

const liveClassroomTransportDisplacedReason =
    'live_classroom_transport.displaced_by_other_surface';

const liveClassroomTransportLessonEndedReason =
    'live_classroom_transport.lesson_ended';

typedef LiveClassroomLessonStillLive = Future<bool> Function();

String liveClassroomTransportConnectFailedReason(Object error) {
  return '$liveClassroomTransportConnectFailedReasonPrefix'
      '.${AveliObservability.failureClass(error)}';
}

typedef LiveClassroomTransportClock = DateTime Function();
typedef LiveClassroomTransportTimerFactory =
    Timer Function(Duration duration, void Function() callback);
typedef LiveClassroomTransportDelay = Future<void> Function(Duration duration);

final liveClassroomTransportFeatureFlagProvider = Provider<bool>((ref) {
  return ref.watch(liveClassroomRuntimeActivationProvider);
});

final liveClassroomTransportAuthorityRepositoryProvider =
    Provider<LiveClassroomTransportAuthoritySource>((ref) {
      final client = ref.watch(apiClientProvider);
      return LiveClassroomTransportAuthorityRepository(client, invitation: ref.watch(classroomInvitationProvider));
    });

final liveClassroomTransportRoomBoundaryFactoryProvider =
    Provider<LiveClassroomTransportRoomBoundaryFactory>((ref) {
      return () => LiveKitRoomTransportBoundary();
    });

final liveClassroomTransportSessionProvider = Provider.autoDispose
    .family<LiveClassroomTransportSession, String>((ref, classroomId) {
      final authoritySource = ref.watch(
        liveClassroomTransportAuthorityRepositoryProvider,
      );
      final roomBoundaryFactory = ref.watch(
        liveClassroomTransportRoomBoundaryFactoryProvider,
      );
      final enabled = ref.watch(liveClassroomTransportFeatureFlagProvider);
      final controller = LiveClassroomTransportController(
        classroomId: classroomId,
        authoritySource: authoritySource,
        roomBoundary: roomBoundaryFactory(),
        enabled: enabled,
        lessonStillLive: () => ref
            .read(
              classroomStateDeliveryControllerProvider(classroomId).notifier,
            )
            .checkLessonStillLive(),
      );
      ref.onDispose(() {
        unawaited(controller.disposeTransport());
      });
      return LiveClassroomTransportSession(controller: controller);
    });

final liveClassroomTransportControllerProvider = StateNotifierProvider
    .autoDispose
    .family<
      LiveClassroomTransportController,
      LiveClassroomTransportState,
      String
    >((ref, classroomId) {
      return ref
          .watch(liveClassroomTransportSessionProvider(classroomId))
          .controller;
    });

enum LiveClassroomTransportPhase {
  idle,
  disabled,
  requestingAuthority,
  connecting,
  connected,
  reconnecting,
  disconnecting,
  disconnected,
  authorityExpired,
  failed,

  displaced,
  disposed,
}

final class LiveClassroomTransportState extends Equatable {
  const LiveClassroomTransportState({
    required this.classroomId,
    required this.phase,
    required this.reconnectAttempt,
    this.failureReasonCode,
    this.failureHttpStatusClass,
    this.authorityExpiresAt,
    this.authorityRole,
  });

  factory LiveClassroomTransportState.initial(String classroomId) {
    return LiveClassroomTransportState(
      classroomId: classroomId,
      phase: LiveClassroomTransportPhase.idle,
      reconnectAttempt: 0,
    );
  }

  static const Object _unset = Object();

  final String classroomId;
  final LiveClassroomTransportPhase phase;
  final String? failureReasonCode;

  final String? failureHttpStatusClass;
  final DateTime? authorityExpiresAt;
  final LiveClassroomTransportAuthorityRole? authorityRole;
  final int reconnectAttempt;

  bool get isConnected => phase == LiveClassroomTransportPhase.connected;

  bool get isProviderReconnecting =>
      phase == LiveClassroomTransportPhase.reconnecting &&
      authorityRole != null &&
      authorityExpiresAt != null;

  bool get isDisplaced => phase == LiveClassroomTransportPhase.displaced;

  bool get hasHostAuthority {
    return authorityRole == LiveClassroomTransportAuthorityRole.host;
  }

  bool get hasParticipantAuthority {
    return authorityRole == LiveClassroomTransportAuthorityRole.participant;
  }

  bool get hasActiveLifecycle {
    return switch (phase) {
      LiveClassroomTransportPhase.requestingAuthority ||
      LiveClassroomTransportPhase.connecting ||
      LiveClassroomTransportPhase.connected ||
      LiveClassroomTransportPhase.reconnecting ||
      LiveClassroomTransportPhase.disconnecting => true,
      _ => false,
    };
  }

  LiveClassroomTransportState copyWith({
    LiveClassroomTransportPhase? phase,
    Object? failureReasonCode = _unset,
    Object? failureHttpStatusClass = _unset,
    Object? authorityExpiresAt = _unset,
    Object? authorityRole = _unset,
    int? reconnectAttempt,
  }) {
    return LiveClassroomTransportState(
      classroomId: classroomId,
      phase: phase ?? this.phase,
      failureReasonCode: failureReasonCode == _unset
          ? this.failureReasonCode
          : failureReasonCode as String?,
      failureHttpStatusClass: failureReasonCode == _unset
          ? (failureHttpStatusClass == _unset
                ? this.failureHttpStatusClass
                : failureHttpStatusClass as String?)
          : (failureHttpStatusClass == _unset
                ? null
                : failureHttpStatusClass as String?),
      authorityExpiresAt: authorityExpiresAt == _unset
          ? this.authorityExpiresAt
          : authorityExpiresAt as DateTime?,
      authorityRole: authorityRole == _unset
          ? this.authorityRole
          : authorityRole as LiveClassroomTransportAuthorityRole?,
      reconnectAttempt: reconnectAttempt ?? this.reconnectAttempt,
    );
  }

  @override
  List<Object?> get props => [
    classroomId,
    phase,
    failureReasonCode,
    failureHttpStatusClass,
    authorityExpiresAt,
    authorityRole,
    reconnectAttempt,
  ];
}

final class LiveClassroomTransportReconnectPolicy extends Equatable {
  const LiveClassroomTransportReconnectPolicy({
    required this.maxAttempts,
    required this.delay,
  });

  static const conservative = LiveClassroomTransportReconnectPolicy(
    maxAttempts: 3,
    delay: Duration(seconds: 2),
  );

  final int maxAttempts;
  final Duration delay;

  @override
  List<Object?> get props => [maxAttempts, delay];
}

final class LiveClassroomTransportSession {
  const LiveClassroomTransportSession({required this.controller});

  final LiveClassroomTransportController controller;

  LiveClassroomTransportRoomBoundary get roomBoundary {
    return controller.roomBoundary;
  }
}

class LiveClassroomTransportController
    extends StateNotifier<LiveClassroomTransportState> {
  LiveClassroomTransportController({
    required String classroomId,
    required LiveClassroomTransportAuthoritySource authoritySource,
    required LiveClassroomTransportRoomBoundary roomBoundary,
    required bool enabled,
    LiveClassroomTransportClock? clock,
    LiveClassroomTransportTimerFactory? timerFactory,
    LiveClassroomTransportDelay? delay,
    LiveClassroomTransportReconnectPolicy reconnectPolicy =
        LiveClassroomTransportReconnectPolicy.conservative,
    Duration authorityRenewalLeadTime = const Duration(minutes: 2),
    LiveClassroomLessonStillLive? lessonStillLive,
  }) : _authoritySource = authoritySource,
       _roomBoundary = roomBoundary,
       _enabled = enabled,
       _clock = clock ?? DateTime.now,
       _timerFactory = timerFactory ?? Timer.new,
       _delay = delay ?? Future<void>.delayed,
       _reconnectPolicy = reconnectPolicy,
       _authorityRenewalLeadTime = authorityRenewalLeadTime,
       _lessonStillLive = lessonStillLive,
       super(LiveClassroomTransportState.initial(classroomId));

  final LiveClassroomTransportAuthoritySource _authoritySource;
  final LiveClassroomTransportRoomBoundary _roomBoundary;
  final bool _enabled;
  final LiveClassroomTransportClock _clock;
  final LiveClassroomTransportTimerFactory _timerFactory;
  final LiveClassroomTransportDelay _delay;
  final LiveClassroomTransportReconnectPolicy _reconnectPolicy;
  final Duration _authorityRenewalLeadTime;

  final LiveClassroomLessonStillLive? _lessonStillLive;

  StreamSubscription<LiveClassroomTransportRoomEvent>? _roomEvents;
  Timer? _authorityRenewalTimer;
  Timer? _authorityExpiryTimer;
  bool _closed = false;
  bool _intentionalDisconnect = false;
  bool _reconnectInFlight = false;
  int _authorityRenewalAttempt = 0;
  bool _authorityRenewalInFlight = false;
  int _operationEpoch = 0;

  bool _ladderInFlight = false;
  Future<void>? _ladder;

  LiveClassroomTransportRoomBoundary get roomBoundary => _roomBoundary;

  Future<void> connect({bool retryConnectFailure = false}) {
    if (!_enabled) {
      _setDisabled();
      return Future<void>.value();
    }
    if (state.hasActiveLifecycle) {
      return Future<void>.value();
    }
    if (_ladderInFlight) {
      return (_ladder ?? Future<void>.value()).then<void>(
        (_) => connect(retryConnectFailure: retryConnectFailure),
      );
    }
    if (!retryConnectFailure) {
      return _connectWithFreshAuthority(reconnectAttempt: 0).then<void>((_) {});
    }
    return _ownLadder(_establishWithRetries);
  }

  Future<void> disconnect() async {
    _operationEpoch += 1;
    _cancelAuthorityTimers();
    if (!state.hasActiveLifecycle) {
      _setState(
        state.copyWith(
          phase: LiveClassroomTransportPhase.disconnected,
          failureReasonCode: null,
          authorityExpiresAt: null,
          authorityRole: null,
          reconnectAttempt: 0,
        ),
      );
      return;
    }
    _setState(
      state.copyWith(
        phase: LiveClassroomTransportPhase.disconnecting,
        failureReasonCode: null,
        authorityExpiresAt: null,
        authorityRole: null,
      ),
    );
    _intentionalDisconnect = true;
    try {
      await _roomBoundary.disconnect();
      _setState(
        state.copyWith(
          phase: LiveClassroomTransportPhase.disconnected,
          failureReasonCode: null,
          authorityExpiresAt: null,
          authorityRole: null,
          reconnectAttempt: 0,
        ),
      );
    } catch (_) {
      _setFailure('live_classroom_transport.disconnect_failed');
    } finally {
      _intentionalDisconnect = false;
    }
  }

  Future<void> reconnect() {
    if (!_enabled) {
      _setDisabled();
      return Future<void>.value();
    }
    return _ownLadder(() => _climb(fromAttempt: state.reconnectAttempt + 1));
  }

  Future<void> _ownLadder(Future<void> Function() ladder) {
    if (_ladderInFlight) return _ladder ?? Future<void>.value();
    _ladderInFlight = true;
    final operation = Future<void>.sync(ladder).whenComplete(() {
      _ladderInFlight = false;
      _ladder = null;
    });
    _ladder = operation;
    return operation;
  }

  Future<void> disposeTransport() async {
    if (_closed) return;
    _closed = true;
    _operationEpoch += 1;
    _cancelAuthorityTimers();
    _setState(
      state.copyWith(
        phase: LiveClassroomTransportPhase.disposed,
        failureReasonCode: null,
        authorityExpiresAt: null,
        authorityRole: null,
      ),
    );
    await _roomEvents?.cancel();
    _intentionalDisconnect = true;
    try {
      await _roomBoundary.disconnect();
    } catch (_) {
    } finally {
      _intentionalDisconnect = false;
    }
    await _roomBoundary.dispose();
  }

  @override
  void dispose() {
    unawaited(disposeTransport());
    super.dispose();
  }

  Future<bool> _connectWithFreshAuthority({
    required int reconnectAttempt,
  }) async {
    final epoch = ++_operationEpoch;
    _cancelAuthorityTimers();
    _attachRoomEvents();
    _setState(
      state.copyWith(
        phase: LiveClassroomTransportPhase.requestingAuthority,
        failureReasonCode: null,
        authorityExpiresAt: null,
        authorityRole: null,
        reconnectAttempt: reconnectAttempt,
      ),
    );
    try {
      final credentials = await _authoritySource.requestTransportAuthority(
        state.classroomId,
      );
      if (!_isCurrent(epoch)) return false;
      if (credentials.isExpired(_clock())) {
        _setFailure(
          'live_classroom_transport.authority_expired',
          httpStatusClass: '2xx',
        );
        return false;
      }
      _setState(
        state.copyWith(
          phase: reconnectAttempt > 0
              ? LiveClassroomTransportPhase.reconnecting
              : LiveClassroomTransportPhase.connecting,
          failureReasonCode: null,
          authorityExpiresAt: credentials.expiresAt,
          authorityRole: credentials.role,
          reconnectAttempt: reconnectAttempt,
        ),
      );
      await _roomBoundary.connect(
        LiveClassroomTransportConnectRequest(
          endpoint: credentials.endpoint,
          authorization: credentials.authorization,
        ),
      );
      if (!_isCurrent(epoch)) return false;
      _scheduleAuthorityLifecycle(credentials);
      _setState(
        state.copyWith(
          phase: LiveClassroomTransportPhase.connected,
          failureReasonCode: null,
          authorityExpiresAt: credentials.expiresAt,
          authorityRole: credentials.role,
          reconnectAttempt: reconnectAttempt,
        ),
      );
      return false;
    } on LiveClassroomTransportAuthorityException catch (error) {
      if (_isCurrent(epoch)) {
        _setFailure(error.reasonCode, httpStatusClass: error.httpStatusClass);
      }
      return false;
    } catch (error, stackTrace) {
      if (!_isCurrent(epoch)) return false;
      _setFailure(
        liveClassroomTransportConnectFailedReason(error),
        error: error,
        stackTrace: stackTrace,
      );
      return true;
    }
  }

  Future<void> _establishWithRetries() async {
    var retries = 0;
    while (true) {
      final connectFailed = await _connectWithFreshAuthority(
        reconnectAttempt: 0,
      );
      if (!connectFailed || _closed) return;
      if (retries >= _reconnectPolicy.maxAttempts) return;
      retries += 1;
      final epoch = _operationEpoch;
      _setState(
        state.copyWith(
          phase: LiveClassroomTransportPhase.connecting,
          failureReasonCode: null,
          authorityExpiresAt: null,
          authorityRole: null,
        ),
      );
      await _leaveRoom();
      if (_reconnectPolicy.delay > Duration.zero) {
        await _delay(_reconnectPolicy.delay);
      }
      if (!_isCurrent(epoch)) return;
    }
  }

  Future<void> _climb({required int fromAttempt}) async {
    var attempt = fromAttempt;
    while (true) {
      if (_closed) return;
      if (attempt > _reconnectPolicy.maxAttempts) {
        _setFailure('live_classroom_transport.reconnect_exhausted');
        return;
      }
      _reconnectInFlight = true;
      _cancelAuthorityTimers();
      _setState(
        state.copyWith(
          phase: LiveClassroomTransportPhase.reconnecting,
          failureReasonCode: null,
          authorityExpiresAt: null,
          authorityRole: null,
          reconnectAttempt: attempt,
        ),
      );
      final epoch = _operationEpoch;
      await _leaveRoom();
      if (_reconnectPolicy.delay > Duration.zero) {
        await _delay(_reconnectPolicy.delay);
      }
      _reconnectInFlight = false;
      if (!_isCurrent(epoch)) return;
      final connectFailed = await _connectWithFreshAuthority(
        reconnectAttempt: attempt,
      );
      if (!connectFailed || _closed) return;
      final failedEpoch = _operationEpoch;
      if (!await _lessonIsStillRunning()) {
        if (_isCurrent(failedEpoch)) _setEnded();
        return;
      }
      if (!_isCurrent(failedEpoch)) return;
      attempt += 1;
    }
  }

  Future<void> _leaveRoom() async {
    _intentionalDisconnect = true;
    try {
      await _roomBoundary.disconnect();
    } catch (_) {
    } finally {
      _intentionalDisconnect = false;
    }
  }

  void _attachRoomEvents() {
    _roomEvents ??= _roomBoundary.events.listen((event) {
      unawaited(_handleRoomEvent(event));
    }, onError: _handleRoomEventStreamError);
  }

  void _handleRoomEventStreamError(Object error, StackTrace stackTrace) {
    reportUnhandledError(
      source: 'live_classroom_transport.room_event_stream',
      error: error,
      stackTrace: stackTrace,
    );
    if (_closed) return;
    unawaited(
      _handleRoomEvent(
        LiveClassroomTransportRoomEvent.disconnected,
      ).catchError((_) {}),
    );
  }

  Future<void> _handleRoomEvent(LiveClassroomTransportRoomEvent event) async {
    if (_closed) return;
    switch (event) {
      case LiveClassroomTransportRoomEvent.reconnecting:
        if (!_intentionalDisconnect) {
          _setState(
            state.copyWith(
              phase: LiveClassroomTransportPhase.reconnecting,
              failureReasonCode: null,
            ),
          );
        }
      case LiveClassroomTransportRoomEvent.reconnected:
        _setState(
          state.copyWith(
            phase: LiveClassroomTransportPhase.connected,
            failureReasonCode: null,
          ),
        );
        _resumeAuthorityRenewal();
      case LiveClassroomTransportRoomEvent.disconnected:
        if (_intentionalDisconnect || _reconnectInFlight) return;
        await _ownLadder(() async {
          if (!await _lessonIsStillRunning()) {
            _setEnded();
            return;
          }
          await _climb(fromAttempt: state.reconnectAttempt + 1);
        });
      case LiveClassroomTransportRoomEvent.displaced:
        _setDisplaced();
    }
  }

  Future<bool> _lessonIsStillRunning() async {
    final check = _lessonStillLive;
    if (check == null) {
      return true;
    }
    try {
      return await check();
    } catch (_) {
      return true;
    }
  }

  void _setEnded() {
    _operationEpoch += 1;
    _cancelAuthorityTimers();
    _setState(
      state.copyWith(
        phase: LiveClassroomTransportPhase.disconnected,
        failureReasonCode: liveClassroomTransportLessonEndedReason,
        authorityExpiresAt: null,
        authorityRole: null,
        reconnectAttempt: 0,
      ),
    );
  }

  void _setDisplaced() {
    _operationEpoch += 1;
    _cancelAuthorityTimers();
    _setState(
      state.copyWith(
        phase: LiveClassroomTransportPhase.displaced,
        failureReasonCode: liveClassroomTransportDisplacedReason,
        authorityExpiresAt: null,
        authorityRole: null,
        reconnectAttempt: 0,
      ),
    );
  }

  void _scheduleAuthorityExpiry(LiveClassroomTransportCredentials credentials) {
    _cancelAuthorityExpiry();
    final duration = credentials.expiresAt.difference(_clock().toUtc());
    _authorityExpiryTimer = _timerFactory(
      duration.isNegative ? Duration.zero : duration,
      () => unawaited(_handleAuthorityExpired()),
    );
  }

  void _scheduleAuthorityLifecycle(
    LiveClassroomTransportCredentials credentials,
  ) {
    _authorityRenewalAttempt = 0;
    _scheduleAuthorityRenewal(credentials);
    _scheduleAuthorityExpiry(credentials);
  }

  void _scheduleAuthorityRenewal(
    LiveClassroomTransportCredentials credentials,
  ) {
    _cancelAuthorityRenewal();
    _authorityRenewalTimer = _timerFactory(
      _authorityRenewalDelay(credentials.expiresAt),
      () => unawaited(_renewAuthorityBeforeExpiry()),
    );
  }

  Duration _authorityRenewalDelay(DateTime expiresAt) {
    final remaining = expiresAt.toUtc().difference(_clock().toUtc());
    if (remaining.inMicroseconds <= 0) return Duration.zero;
    final leadTime = _authorityRenewalLeadTime.isNegative
        ? Duration.zero
        : _authorityRenewalLeadTime;
    final delay = remaining - leadTime;
    if (delay.inMicroseconds > 0) return delay;
    return Duration(microseconds: remaining.inMicroseconds ~/ 2);
  }

  void _resumeAuthorityRenewal() {
    _authorityRenewalAttempt = 0;
    if (state.authorityExpiresAt == null ||
        (_authorityRenewalTimer?.isActive ?? false)) {
      return;
    }
    unawaited(_renewAuthorityBeforeExpiry());
  }

  Future<void> _renewAuthorityBeforeExpiry() async {
    if (_closed ||
        _authorityRenewalInFlight ||
        !(state.isConnected || state.isProviderReconnecting)) {
      return;
    }
    final currentExpiresAt = state.authorityExpiresAt;
    final currentRole = state.authorityRole;
    if (currentExpiresAt == null || currentRole == null) {
      await _handleAuthorityExpired();
      return;
    }
    final epoch = _operationEpoch;
    bool isRenewing() =>
        _isCurrent(epoch) && state.authorityExpiresAt == currentExpiresAt;
    _cancelAuthorityRenewal();
    _authorityRenewalInFlight = true;
    try {
      final credentials = await _authoritySource.requestTransportAuthority(
        state.classroomId,
      );
      if (!isRenewing()) return;
      if (_renewedAuthorityInvalid(
        credentials: credentials,
        currentExpiresAt: currentExpiresAt,
        currentRole: currentRole,
      )) {
        _handleAuthorityRenewalFailure(
          'live_classroom_transport.authority_renewal_invalid',
          currentExpiresAt,
        );
        return;
      }
      _scheduleAuthorityLifecycle(credentials);
      _setState(
        state.copyWith(
          failureReasonCode: null,
          authorityExpiresAt: credentials.expiresAt,
          authorityRole: credentials.role,
        ),
      );
    } on LiveClassroomTransportAuthorityException catch (error) {
      if (isRenewing()) {
        _handleAuthorityRenewalFailure(error.reasonCode, currentExpiresAt);
      }
    } catch (_) {
      if (isRenewing()) {
        _handleAuthorityRenewalFailure(
          'live_classroom_transport.authority_renewal_failed',
          currentExpiresAt,
        );
      }
    } finally {
      _authorityRenewalInFlight = false;
    }
  }

  bool _renewedAuthorityInvalid({
    required LiveClassroomTransportCredentials credentials,
    required DateTime currentExpiresAt,
    required LiveClassroomTransportAuthorityRole currentRole,
  }) {
    final now = _clock().toUtc();
    return credentials.isExpired(now) ||
        !credentials.expiresAt.toUtc().isAfter(currentExpiresAt.toUtc()) ||
        credentials.role != currentRole;
  }

  void _handleAuthorityRenewalFailure(
    String reasonCode,
    DateTime currentExpiresAt,
  ) {
    if (_closed) return;
    final now = _clock().toUtc();
    if (!currentExpiresAt.toUtc().isAfter(now)) {
      unawaited(_handleAuthorityExpired());
      return;
    }
    _authorityRenewalAttempt += 1;
    _setState(state.copyWith(failureReasonCode: reasonCode));
    if (_authorityRenewalAttempt > _reconnectPolicy.maxAttempts) {
      return;
    }
    final retryDelay = _authorityRenewalRetryDelay(currentExpiresAt);
    if (retryDelay == null) return;
    _authorityRenewalTimer = _timerFactory(
      retryDelay,
      () => unawaited(_renewAuthorityBeforeExpiry()),
    );
  }

  Duration? _authorityRenewalRetryDelay(DateTime expiresAt) {
    final remaining = expiresAt.toUtc().difference(_clock().toUtc());
    if (remaining.inMicroseconds <= 0) return null;
    final retryDelay = _reconnectPolicy.delay;
    if (retryDelay.inMicroseconds <= 0) return Duration.zero;
    if (retryDelay < remaining) return retryDelay;
    final fallbackDelay = Duration(microseconds: remaining.inMicroseconds ~/ 2);
    return fallbackDelay.inMicroseconds > 0 ? fallbackDelay : Duration.zero;
  }

  Future<void> _handleAuthorityExpired() async {
    if (_closed) return;
    _operationEpoch += 1;
    _cancelAuthorityTimers();
    _setState(
      state.copyWith(
        phase: LiveClassroomTransportPhase.authorityExpired,
        failureReasonCode: 'live_classroom_transport.authority_expired',
        authorityExpiresAt: null,
        authorityRole: null,
      ),
    );
    _intentionalDisconnect = true;
    try {
      await _roomBoundary.disconnect();
    } catch (_) {
    } finally {
      _intentionalDisconnect = false;
    }
  }

  void _cancelAuthorityTimers() {
    _cancelAuthorityRenewal();
    _cancelAuthorityExpiry();
  }

  void _cancelAuthorityRenewal() {
    _authorityRenewalTimer?.cancel();
    _authorityRenewalTimer = null;
  }

  void _cancelAuthorityExpiry() {
    _authorityExpiryTimer?.cancel();
    _authorityExpiryTimer = null;
  }

  bool _isCurrent(int epoch) => !_closed && epoch == _operationEpoch;

  void _setFailure(
    String reasonCode, {
    String? httpStatusClass,
    Object? error,
    StackTrace? stackTrace,
  }) {
    _cancelAuthorityTimers();
    if (error != null) {
      reportUnhandledError(
        source: 'live_classroom_transport.connect',
        error: error,
        stackTrace: stackTrace ?? StackTrace.current,
      );
    }
    _setState(
      state.copyWith(
        phase: LiveClassroomTransportPhase.failed,
        failureReasonCode: reasonCode,
        failureHttpStatusClass: httpStatusClass,
        authorityExpiresAt: null,
        authorityRole: null,
      ),
    );
  }

  void _setDisabled() {
    _cancelAuthorityTimers();
    _setState(
      state.copyWith(
        phase: LiveClassroomTransportPhase.disabled,
        failureReasonCode: 'live_classroom_transport.feature_disabled',
        authorityExpiresAt: null,
        authorityRole: null,
      ),
    );
  }

  void _setState(LiveClassroomTransportState nextState) {
    if (_closed && nextState.phase != LiveClassroomTransportPhase.disposed) {
      return;
    }
    if (!mounted) return;
    state = nextState;
  }
}
