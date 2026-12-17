import 'dart:async';

import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';
import 'package:flutter/semantics.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/release/learner_release_ui_policy.dart';
import 'package:aveli/core/routing/route_session.dart';
import 'package:aveli/features/invitations/presentation/android_invitation_app_button.dart';
import 'package:aveli/features/payments/presentation/membership_upgrade_offer.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/features/classrooms/application/classroom_entry_view_provider.dart';
import 'package:aveli/features/classrooms/application/classroom_state_delivery_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_join_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_learner_subscribe_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_transport_controller.dart';
import 'package:aveli/features/classrooms/application/live_conversation_socket_controller.dart';
import 'package:aveli/features/classrooms/data/classroom_entry_view_repository.dart';
import 'package:aveli/features/classrooms/data/classroom_lesson_end_state.dart';
import 'package:aveli/features/classrooms/data/live_classroom_join_funnel_repository.dart';
import 'package:aveli/features/classrooms/data/classroom_live_waiting_state.dart';
import 'package:aveli/features/classrooms/data/live_classroom_transport_authority_repository.dart';
import 'package:aveli/features/classrooms/presentation/classroom_conversation_message_window.dart';
import 'package:aveli/features/classrooms/presentation/live_lesson_upgrade_offer.dart';
import 'package:aveli/features/classrooms/presentation/live_classroom_connection_feedback.dart';
import 'package:aveli/features/classrooms/presentation/live_conversation_register.dart';
import 'package:aveli/features/classrooms/presentation/live_classroom_runtime_hosts.dart';
import 'package:aveli/features/classrooms/presentation/live_classroom_video_surfaces.dart';
import 'package:aveli/features/classrooms/presentation/replay_player_surface.dart';
import 'package:aveli/shared/download/authenticated_download_service.dart';
import 'package:aveli/shared/media/runtime/ambient_media_shell_host.dart';
import 'package:aveli/shared/media/runtime/media_arbitration_claim_handle.dart';
import 'package:aveli/shared/media/runtime/media_arbitration_controller.dart';
import 'package:aveli/shared/theme/ui_consts.dart';
import 'package:aveli/shared/utils/backend_assets.dart';
import 'package:aveli/shared/utils/course_cover_assets.dart';
import 'package:aveli/shared/widgets/app_avatar.dart';
import 'package:aveli/shared/widgets/profile_window_sheet.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/shared/widgets/background_layer.dart';
import 'package:aveli/shared/widgets/glass_card.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';
import 'package:aveli/shared/widgets/learner_room_container.dart';

const _classroomWideBreakpoint = 840.0;
const _classroomMaxContentWidth = 1160.0;
const _roomGap = 22.0;
const _roomSectionPadding = 20.0;
const _roomItemGap = 10.0;
const _roomGlassOpacity = 0.14;
const _roomGlassBorderAlpha = 0.16;
const _roomGlassRadius = 20.0;
const _roomSoftFillAlpha = 0.18;
const _roomSoftBorderAlpha = 0.10;

const _classroomShellKey = ValueKey<String>('classroom-shell');
const _classroomHeaderKey = ValueKey<String>('classroom-header');
const _classroomTimelyAreaKey = ValueKey<String>('classroom-timely-area');
const _classroomTimelyPrimaryKey = ValueKey<String>('classroom-timely-primary');
const _classroomLiveTransitionKey = ValueKey<String>(
  'classroom-live-transition',
);
const _classroomLiveClosingKey = ValueKey<String>('classroom-live-closing');
const _classroomLiveTeacherAppearsKey = ValueKey<String>(
  'classroom-live-teacher-appears',
);
const _classroomLiveJoinPresenceKey = ValueKey<String>(
  'classroom-live-join-presence',
);
const _classroomSharedLiveWorkspaceKey = ValueKey<String>(
  'classroom-shared-live-workspace',
);
const _classroomSharedTeacherVideoKey = ValueKey<String>(
  'classroom-shared-teacher-video',
);
const _classroomSharedLivePrimaryColumnKey =
    ValueKey<String>('classroom-shared-live-primary-column');
const _classroomSharedLiveSideRailKey = ValueKey<String>('classroom-shared-live-side-rail');
const _classroomRecordingIndicatorKey = ValueKey<String>(
  'classroom-live-recording-indicator',
);
const _classroomLearnerAudioPromptKey = ValueKey<String>(
  'classroom-learner-audio-playback-prompt',
);
const _classroomTeacherBoardKey = ValueKey<String>('classroom-teacher-board');
const _classroomTeacherBoardIdentityKey = ValueKey<String>(
  'classroom-teacher-board-identity',
);
const _classroomTeacherBoardAvatarKey = ValueKey<String>(
  'classroom-teacher-board-avatar',
);
const _classroomConversationKey = ValueKey<String>('classroom-conversation');
const _conversationTimelineKey = ValueKey<String>('conversation-timeline');
const _classroomCourseMaterialKey = ValueKey<String>(
  'classroom-course-material',
);
const _courseMaterialTeacherSectionKey = ValueKey<String>(
  'course-material-teacher-section',
);
const _courseMaterialLessonSectionKey = ValueKey<String>(
  'course-material-lesson-section',
);
const _classroomReplayKey = ValueKey<String>('classroom-replay');
const _classroomAuthorizedCoursesKey = ValueKey<String>(
  'classroom-authorized-courses',
);
const _classroomWideColumnsKey = ValueKey<String>('classroom-wide-columns');
const _classroomMobileSectionsKey = ValueKey<String>(
  'classroom-mobile-sections',
);

enum _IntentRouteReading { thisClassroom, otherClassroom, inconclusive }

class ClassroomPage extends ConsumerStatefulWidget {
  const ClassroomPage({super.key, required this.classroomId, this.invited = false});

  final String classroomId;
  final bool invited;

  @override
  ConsumerState<ClassroomPage> createState() => _ClassroomPageState();
}

class _ClassroomPageState extends ConsumerState<ClassroomPage>
    with WidgetsBindingObserver {
  GoRouter? _router;
  ClassroomStateDeliveryController? _controller;
  String? _lastAcceptedSignature;
  String? _pendingSignature;

  bool _joinIntentStanding = true;

  String? _intentEndReason;

  bool _surfaceHidden = false;
  bool _navigatedAway = false;

  Timer? _joinRetryTimer;
  int _joinAttempts = 0;
  int _joinAttemptWindow = 0;
  String? _joinGatheringId;
  String? _promptedUpgradeGatheringId;
  String? _lastJoinLiveState;
  bool _hasResetOnLive = false;
  bool _joinRetryStopped = false;
  String? _joinFailureReason;
  bool _joinRefreshInFlight = false;
  bool _joinInFlight = false;

  bool _yieldedToOtherSurface = false;
  Timer? _displacedRecoveryTimer;

  bool _displacementRecoveryArmed = true;

  LiveClassroomJoinFunnelSink? _funnelSink;

  (String, String?)? _lastReportedJoinGate;

  ClassroomStateDeliveryController get _deliveryController {
    final existing = _controller;
    if (existing != null) return existing;
    final created = ref.read(
      classroomStateDeliveryControllerProvider(widget.classroomId).notifier,
    );
    _controller = created;
    return created;
  }

  @override
  void initState() {
    super.initState();
    try {
      _funnelSink = ref.read(liveClassroomJoinFunnelSinkProvider);
    } catch (_) {
    }
    WidgetsBinding.instance.addObserver(this);
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      final lifecycle = WidgetsBinding.instance.lifecycleState;
      if (_isHiddenLifecycle(lifecycle)) {
        _surfaceHidden = true;
        _endJoinIntent('surface_hidden');
      }
      _synchronizeDeliveryGates();
      _applyRouteReadingToIntent();
      _evaluateJoinIntent();
    });
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    final nextRouter = GoRouter.maybeOf(context);
    if (!identical(_router, nextRouter)) {
      _router?.routeInformationProvider.removeListener(_handleRouteChange);
      _router = nextRouter;
      _router?.routeInformationProvider.addListener(_handleRouteChange);
    }
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      _synchronizeDeliveryGates();
      _applyRouteReadingToIntent();
      _evaluateJoinIntent();
    });
  }

  static bool _isHiddenLifecycle(AppLifecycleState? state) {
    return state == AppLifecycleState.hidden ||
        state == AppLifecycleState.paused ||
        state == AppLifecycleState.detached;
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    _deliveryController.setForeground(!_isHiddenLifecycle(state));
    if (_isHiddenLifecycle(state)) {
      _surfaceHidden = true;
      _endJoinIntent('surface_hidden');
    } else {
      if (_surfaceHidden) {
        _surfaceHidden = false;
        _maybeRestandJoinIntent();
      }
    }
    _synchronizeDeliveryGates();
  }

  void _handleRouteChange() {
    _applyRouteReadingToIntent();
    _synchronizeDeliveryGates();
  }

  void _synchronizeDeliveryGates() {
    if (!mounted) return;
    final routeActive =
        _readRouteForIntent() != _IntentRouteReading.otherClassroom;
    final modalVisible = ModalRoute.of(context)?.isCurrent ?? true;
    _deliveryController
      ..setRouteActive(routeActive)
      ..setPageVisible(routeActive && modalVisible)
      ..setForeground(
        !_isHiddenLifecycle(WidgetsBinding.instance.lifecycleState),
      );
  }

  _IntentRouteReading _readRouteForIntent() {
    final router = _router;
    if (router == null) return _IntentRouteReading.inconclusive;
    final Uri uri;
    try {
      uri = router.routeInformationProvider.value.uri;
    } catch (_) {
      return _IntentRouteReading.inconclusive;
    }
    final segments = uri.pathSegments
        .where((segment) => segment.isNotEmpty)
        .toList();
    if (segments.length >= 2 && segments.first == 'classrooms') {
      return segments[1] == widget.classroomId
          ? _IntentRouteReading.thisClassroom
          : _IntentRouteReading.otherClassroom;
    }
    return _IntentRouteReading.inconclusive;
  }

  void _applyRouteReadingToIntent() {
    if (!mounted) return;
    switch (_readRouteForIntent()) {
      case _IntentRouteReading.otherClassroom:
        _navigatedAway = true;
        _endJoinIntent('navigated_away');
      case _IntentRouteReading.thisClassroom:
        if (_navigatedAway) {
          _navigatedAway = false;
          _maybeRestandJoinIntent();
        }
      case _IntentRouteReading.inconclusive:
        break;
    }
  }

  void _endJoinIntent(String kind) {
    _cancelJoinRetry();
    if (!_joinIntentStanding) {
      _intentEndReason ??= kind;
      return;
    }
    _joinIntentStanding = false;
    _intentEndReason = kind;
    _reportJoinNotAttempted(
      'join_intent.left.$kind',
      liveState: _lastJoinLiveState,
    );
  }

  void _maybeRestandJoinIntent() {
    if (_surfaceHidden || _navigatedAway) return;
    if (_joinIntentStanding) return;
    _joinIntentStanding = true;
    _intentEndReason = null;
    _yieldedToOtherSurface = false;
    _displacementRecoveryArmed = true;
    _cancelDisplacedRecovery();
    _evaluateJoinIntent();
  }

  static const _joinAttemptLiveStates = {'opening', 'live', 'ending'};

  static String? _activeJoinGatheringId(ClassroomEntryViewPayload? payload) {
    if (payload == null ||
        !payload.canJoinLive ||
        !_joinAttemptLiveStates.contains(payload.liveState.state.trim())) {
      return null;
    }
    return payload.joinPresence?.gatheringId;
  }

  static const _joinRetryBackoff = [
    Duration(seconds: 5),
    Duration(seconds: 10),
  ];
  static const _maxJoinAttempts = 3;

  static bool _isTransientJoinFailure(String? reason) {
    return const {
      liveClassroomTransportLiveNotReadyReason,
      'live_classroom_transport.authority_unavailable',
      'live_classroom_transport.authority_request_failed',
      'live_classroom_join.transport_not_connected',
      'live_classroom_join.runtime_failed',
    }.contains(reason) ||
        (reason?.startsWith('$liveClassroomTransportConnectFailedReasonPrefix.') ??
            false);
  }

  void _resetJoinAttempts() {
    _cancelJoinRetry();
    _joinAttempts = 0;
    _joinAttemptWindow += 1;
    setState(() {
      _joinRetryStopped = false;
      _joinFailureReason = null;
    });
  }

  void _observeJoinAttemptWindow(ClassroomEntryViewPayload payload) {
    final gatheringId = payload.joinPresence?.gatheringId;
    final liveState = payload.liveState.state.trim();
    if (gatheringId != null && gatheringId != _joinGatheringId) {
      _joinGatheringId = gatheringId;
      _hasResetOnLive = liveState == 'live';
      _resetJoinAttempts();
    } else if (gatheringId != null &&
        gatheringId == _joinGatheringId &&
        liveState == 'live' &&
        !_hasResetOnLive) {
      _hasResetOnLive = true;
      _resetJoinAttempts();
    }
    _lastJoinLiveState = liveState;
  }

  Future<void> _retryJoin({String? retryUpgradeGatheringId}) async {
    if (_joinRefreshInFlight || _joinInFlight) return;
    _cancelJoinRetry();
    setState(() => _joinRefreshInFlight = true);
    ClassroomEntryViewPayload? refreshedPayload;
    try {
      refreshedPayload = await ref.refresh(
        classroomEntryViewProvider(widget.classroomId).future,
      );
    } catch (_) {
    } finally {
      if (mounted) setState(() => _joinRefreshInFlight = false);
    }
    if (!mounted || refreshedPayload == null) return;
    _observeJoinAttemptWindow(refreshedPayload);
    _resetJoinAttempts();
    _evaluateJoinIntent(retryUpgradeGatheringId: retryUpgradeGatheringId);
  }

  void _cancelJoinRetry() {
    _joinRetryTimer?.cancel();
    _joinRetryTimer = null;
  }

  void _evaluateJoinIntent({String? retryUpgradeGatheringId}) {
    if (!mounted) {
      _reportJoinNotAttempted(
        'join_intent.not_mounted',
        liveState: _lastJoinLiveState,
      );
      return;
    }

    final entryView = ref.read(classroomEntryViewProvider(widget.classroomId));
    final payload = entryView.hasError ? null : entryView.valueOrNull;
    final observedLiveState = payload?.liveState.state.trim();
    final observedCanJoinLive = payload?.canJoinLive;
    final observedGatheringId = payload?.joinPresence?.gatheringId;
    if (payload != null && !_joinRefreshInFlight) {
      _observeJoinAttemptWindow(payload);
    }

    if (!_joinIntentStanding) {
      _reportJoinNotAttempted(
        'join_intent.left.${_intentEndReason ?? 'unknown'}',
        liveState: observedLiveState ?? _lastJoinLiveState,
        canJoinLive: observedCanJoinLive,
        gatheringId: observedGatheringId,
      );
      return;
    }
    if (_joinInFlight || _joinRefreshInFlight) {
      _reportJoinNotAttempted(
        'join_intent.join_in_flight',
        liveState: observedLiveState ?? _lastJoinLiveState,
        canJoinLive: observedCanJoinLive,
        gatheringId: observedGatheringId,
      );
      return;
    }
    if (_yieldedToOtherSurface) {
      _reportJoinNotAttempted(
        'join_intent.yielded_to_other_surface',
        liveState: observedLiveState ?? _lastJoinLiveState,
        canJoinLive: observedCanJoinLive,
        gatheringId: observedGatheringId,
      );
      return;
    }
    if (payload == null) {
      _reportJoinNotAttempted(
        'join_intent.payload_null',
        liveState: _lastJoinLiveState,
      );
      return;
    }

    final liveState = payload.liveState.state.trim();
    if (_joinRetryStopped || _joinAttempts >= _maxJoinAttempts) {
      _reportJoinNotAttempted(
        'join_intent.retry_stopped',
        liveState: liveState,
        canJoinLive: payload.canJoinLive,
        gatheringId: observedGatheringId,
      );
      return;
    }
    if (_joinRetryTimer != null) {
      _reportJoinNotAttempted(
        'join_intent.retry_timer_pending',
        liveState: liveState,
        canJoinLive: payload.canJoinLive,
        gatheringId: observedGatheringId,
      );
      return;
    }

    final joinPresence = payload.joinPresence;
    if (!payload.canJoinLive || joinPresence == null) {
      _reportJoinNotAttempted(
        joinPresence == null
            ? 'join_intent.no_join_opportunity.join_presence_null'
            : 'join_intent.no_join_opportunity.can_join_live_false',
        liveState: liveState,
        canJoinLive: payload.canJoinLive,
        gatheringId: joinPresence?.gatheringId,
      );
      return;
    }
    if (!_joinAttemptLiveStates.contains(liveState)) {
      _reportJoinNotAttempted(
        'join_intent.state_not_eligible',
        liveState: liveState,
        canJoinLive: payload.canJoinLive,
        gatheringId: joinPresence.gatheringId,
      );
      return;
    }

    final key = (
      classroomId: widget.classroomId,
      gatheringId: joinPresence.gatheringId,
    );
    final provider = liveClassroomLearnerJoinControllerProvider(key);
    final joinController = ref.read(provider.notifier);
    final joinState = joinController.currentState;
    if (joinState.failureReasonCode ==
            liveClassroomTransportUpgradeRequiredReason &&
        retryUpgradeGatheringId != joinPresence.gatheringId) {
      _cancelJoinRetry();
      return;
    }
    if (joinState.failureReasonCode == liveClassroomTransportDisplacedReason &&
        !_displacementRecoveryArmed) {
      _reportJoinNotAttempted(
        'join_intent.displaced_reason_present',
        liveState: liveState,
        canJoinLive: payload.canJoinLive,
        gatheringId: joinPresence.gatheringId,
      );
      _yieldToOtherSurface();
      return;
    }
    if (!joinState.canJoin) {
      _reportJoinNotAttempted(
        'join_intent.controller_cannot_join',
        liveState: liveState,
        canJoinLive: payload.canJoinLive,
        gatheringId: joinPresence.gatheringId,
      );
      return;
    }

    _joinInFlight = true;
    _joinAttempts += 1;
    final attemptWindow = _joinAttemptWindow;
    _displacementRecoveryArmed = false;
    _lastReportedJoinGate = null;
    unawaited(
      joinController
          .join(liveState: liveState, canJoinLive: payload.canJoinLive)
          .whenComplete(() {
            _joinInFlight = false;
            if (!mounted) return;
            if (attemptWindow != _joinAttemptWindow) {
              _evaluateJoinIntent();
              return;
            }
            final next = joinController.mounted
                ? joinController.currentState
                : null;
            if (next?.isJoined ?? false) {
              _resetJoinAttempts();
              return;
            }
            if (next?.failureReasonCode ==
                liveClassroomTransportUpgradeRequiredReason) {
              _cancelJoinRetry();
              return;
            }
            if (next?.failureReasonCode ==
                liveClassroomTransportDisplacedReason) {
              _yieldToOtherSurface();
              return;
            }
            final reason =
                next?.failureReasonCode ??
                'live_classroom_join.transport_not_connected';
            if (!_isTransientJoinFailure(reason) ||
                _joinAttempts >= _maxJoinAttempts) {
              _cancelJoinRetry();
              setState(() {
                _joinRetryStopped = true;
                _joinFailureReason = reason;
              });
              return;
            }
            _scheduleJoinRetry();
          })
          .catchError((Object _) {
          }),
    );
  }

  static const _displacedRecoveryDelay = Duration(minutes: 2);

  void _yieldToOtherSurface() {
    _yieldedToOtherSurface = true;
    _displacementRecoveryArmed = false;
    _resetJoinAttempts();
    _displacedRecoveryTimer ??= Timer(_displacedRecoveryDelay, () {
      _displacedRecoveryTimer = null;
      _recoverFromDisplacement();
    });
  }

  void _recoverFromDisplacement() {
    if (!mounted || !_yieldedToOtherSurface) return;
    _yieldedToOtherSurface = false;
    _displacementRecoveryArmed = true;
    _evaluateJoinIntent();
  }

  void _cancelDisplacedRecovery() {
    _displacedRecoveryTimer?.cancel();
    _displacedRecoveryTimer = null;
  }

  void _reportJoinNotAttempted(
    String reason, {
    required String? liveState,
    bool? canJoinLive,
    String? gatheringId,
  }) {
    try {
      final sink = _funnelSink;
      if (sink == null) return;
      final normalizedLiveState = (liveState == null || liveState.isEmpty)
          ? null
          : liveState;
      final gate = (reason, normalizedLiveState);
      if (gate == _lastReportedJoinGate) return;
      _lastReportedJoinGate = gate;
      final attemptId = sink.currentAttemptId;
      if (attemptId == null || attemptId.isEmpty) {
        sink.beginAttempt();
      }
      sink.report(
        event: LiveClassroomJoinFunnelEvent.joinBlocked,
        classroomId: widget.classroomId,
        audience: 'learner',
        gatheringId: gatheringId,
        liveState: normalizedLiveState,
        canJoinLive: canJoinLive,
        failureReasonCode: reason,
      );
    } catch (_) {
    }
  }

  @visibleForTesting
  // ignore: unused_element — reached via `tester.state(...) as dynamic`.
  void debugEvaluateJoinIntent() => _evaluateJoinIntent();

  void _scheduleJoinRetry() {
    if (!mounted ||
        !_joinIntentStanding ||
        _yieldedToOtherSurface ||
        _joinRetryStopped ||
        _joinAttempts >= _maxJoinAttempts) {
      return;
    }
    final delay = _joinRetryBackoff[_joinAttempts - 1];
    _cancelJoinRetry();
    _joinRetryTimer = Timer(delay, () {
      _joinRetryTimer = null;
      _evaluateJoinIntent();
    });
  }

  void _acceptCanonicalSignature(String signature) {
    if (_lastAcceptedSignature == signature || _pendingSignature == signature) {
      return;
    }
    final controller = _deliveryController;
    _pendingSignature = signature;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted ||
          !identical(_controller, controller) ||
          _pendingSignature != signature) {
        return;
      }
      _pendingSignature = null;
      _lastAcceptedSignature = signature;
      controller.acceptCanonicalSignature(signature);
    });
  }

  Future<void> _openMembershipCheckout(String? deniedGatheringId) async {
    await context.push(RoutePath.checkoutMembership);
    if (mounted &&
        deniedGatheringId != null &&
        _joinGatheringId == deniedGatheringId) {
      await _retryJoin(retryUpgradeGatheringId: deniedGatheringId);
    }
  }

  Future<void> _showLiveUpgrade(String gatheringId) async {
    if (!mounted ||
        !_joinIntentStanding ||
        _promptedUpgradeGatheringId == gatheringId ||
        ModalRoute.of(context)?.isCurrent != true) {
      return;
    }
    final view = ref.read(classroomEntryViewProvider(widget.classroomId));
    if (view.hasError ||
        _activeJoinGatheringId(view.valueOrNull) != gatheringId) {
      return;
    }
    final join = ref.read(
      liveClassroomLearnerJoinControllerProvider((
        classroomId: widget.classroomId,
        gatheringId: gatheringId,
      )),
    );
    if (join.failureReasonCode != liveClassroomTransportUpgradeRequiredReason) {
      return;
    }

    _promptedUpgradeGatheringId = gatheringId;
    final hideCheckout = ref.read(learnerReleaseUiPolicyProvider).hideCheckout;
    final subscribe = await showDialog<bool>(
      context: context,
      builder: (context) => LiveLessonUpgradeOffer(
        onViewMembership: hideCheckout
            ? null
            : () => Navigator.pop(context, true),
      ),
    );
    if (mounted && subscribe == true) {
      await _openMembershipCheckout(gatheringId);
    }
  }

  @override
  Widget build(BuildContext context) {
    final controller = ref.watch(
      classroomStateDeliveryControllerProvider(widget.classroomId).notifier,
    );
    if (!identical(_controller, controller)) {
      _controller = controller;
      _lastAcceptedSignature = null;
      _pendingSignature = null;
      WidgetsBinding.instance.addPostFrameCallback((_) {
        if (mounted && identical(_controller, controller)) {
          _synchronizeDeliveryGates();
        }
      });
    }
    final view = ref.watch(classroomEntryViewProvider(widget.classroomId));
    final payload = view.hasError ? null : view.valueOrNull;
    final gatheringId = _activeJoinGatheringId(payload);
    String? deniedGatheringId;
    if (gatheringId != null) {
      final upgradeRequired = ref.watch(
        liveClassroomLearnerJoinControllerProvider((
          classroomId: widget.classroomId,
          gatheringId: gatheringId,
        )).select(
          (s) =>
              s.failureReasonCode ==
              liveClassroomTransportUpgradeRequiredReason,
        ),
      );
      if (upgradeRequired) {
        deniedGatheringId = gatheringId;
        WidgetsBinding.instance.addPostFrameCallback(
          (_) => _showLiveUpgrade(gatheringId),
        );
      }
    }
    return AppScaffold(
      title: 'Klassrum',
      actions: widget.invited && kIsWeb
          ? [AndroidInvitationAppButton(location: GoRouterState.of(context).uri.toString())]
          : null,
      logoSize: 0,
      background: const BackgroundLayer.lesson(),
      maxContentWidth: _classroomMaxContentWidth,
      useBasePage: false,
      contentPadding: const EdgeInsets.fromLTRB(14, 8, 14, 18),
      scrollViewKey: _classroomShellKey,
      scrollPhysics: const AlwaysScrollableScrollPhysics(),
      onRefresh: () async {
        ref.invalidate(classroomEntryViewProvider(widget.classroomId));
        await ref.read(
          classroomEntryViewProvider(widget.classroomId).future,
        );
      },
      sliverBody: SliverToBoxAdapter(
        child: LearnerRoomContainerGate(
          child: view.when(
            loading: () => const _ClassroomLoadingShell(),
            error: (error, stackTrace) => widget.invited && error is DioException && error.response?.statusCode == 404
                ? const Center(child: Text('Inbjudan gäller inte längre.'))
                : _ClassroomError(
              onRetry: () =>
                  ref.invalidate(classroomEntryViewProvider(widget.classroomId)),
            ),
            data: (payload) {
              _acceptCanonicalSignature(payload.liveState.deliverySignature);
              WidgetsBinding.instance.addPostFrameCallback(
                (_) => _evaluateJoinIntent(),
              );
              return _ClassroomBody(
                invited: widget.invited,
                payload: payload,
                upgradeRequired: deniedGatheringId != null,
                onSubscribe: () => _openMembershipCheckout(deniedGatheringId),
                joinFailureFeedback: _joinRetryStopped &&
                        payload.joinPresence?.gatheringId == _joinGatheringId &&
                        _joinAttemptLiveStates.contains(payload.liveState.state.trim())
                    ? _LearnerJoinFailureFeedback(
                        reason: _joinFailureReason,
                        onRetry: _joinRefreshInFlight ? null : _retryJoin,
                      )
                    : null,
              );
            },
          ),
        ),
      ),
    );
  }

  @override
  void dispose() {
    _endJoinIntent('surface_closed');
    _cancelDisplacedRecovery();
    _cancelJoinRetry();
    _router?.routeInformationProvider.removeListener(_handleRouteChange);
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }
}

class _ClassroomBody extends ConsumerWidget {
  const _ClassroomBody({
    required this.payload,
    required this.upgradeRequired,
    required this.onSubscribe,
    this.joinFailureFeedback,
    this.invited = false,
  });

  final bool invited;
  final bool upgradeRequired;
  final VoidCallback onSubscribe;

  final ClassroomEntryViewPayload payload;
  final Widget? joinFailureFeedback;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final standing = _learnerRoomStanding(ref, payload);
    final canSubscribe =
        !ref.watch(learnerReleaseUiPolicyProvider).hideCheckout &&
        (upgradeRequired ||
            ref.watch(
              routeSessionSnapshotProvider.select(
                (session) =>
                    session.entryState?.canUpgradeFreeMembership == true,
              ),
            ));
    return LayoutBuilder(
      builder: (context, constraints) {
        final wide =
            constraints.maxWidth >= _classroomWideBreakpoint &&
            !_classroomUsesLargeText(context);
        return FocusTraversalGroup(
          policy: ReadingOrderTraversalPolicy(),
          child: _ClassroomScrollFrame(
            children: [
              _ClassroomHeader(
                payload: payload,
                upgradeRequired: upgradeRequired,
                onSubscribe: canSubscribe ? onSubscribe : null,
              ),
              const SizedBox(height: _roomGap),
              if (joinFailureFeedback != null) ...[
                joinFailureFeedback!,
                const SizedBox(height: _roomGap),
              ],
              if (payload.timelyArea.isVisible &&
                  standing != _LearnerRoomStanding.admitted) ...[
                _TimelyArea(timelyArea: payload.timelyArea),
                const SizedBox(height: _roomGap),
              ],
              if (invited)
                if (standing == _LearnerRoomStanding.admitted)
                  _LearnerSharedLiveClassroomWorkspace(payload: payload, lessonOnly: true)
                else
                  _LearnerLiveTransitionSection(payload: payload)
              else if (wide)
                _DesktopRoomSections(payload: payload)
              else
                _MobileRoomSections(payload: payload),
            ],
          ),
        );
      },
    );
  }
}

class _LearnerJoinFailureFeedback extends StatelessWidget {
  const _LearnerJoinFailureFeedback({required this.reason, required this.onRetry});

  final String? reason;
  final VoidCallback? onRetry;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      liveRegion: true,
      child: _RoomSection(
        key: const ValueKey<String>('classroom-join-failure'),
        title: reason == liveClassroomTransportLiveNotReadyReason
            ? 'Lektionen har inte börjat än'
            : 'Det gick inte att gå in',
        subtitle: reason == 'live_classroom_transport.authority_denied'
            ? 'Du kan inte gå in i den här livelektionen.'
            : 'Du kan försöka igen när du vill.',
        child: Align(
          alignment: Alignment.centerLeft,
          child: TextButton.icon(
            key: const ValueKey<String>('classroom-join-retry'),
            onPressed: onRetry,
            icon: const Icon(Icons.refresh_rounded),
            label: const Text('Försök igen'),
          ),
        ),
      ),
    );
  }
}

class _ClassroomScrollFrame extends StatelessWidget {
  const _ClassroomScrollFrame({required this.children});

  final List<Widget> children;

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final wide =
            constraints.maxWidth >= _classroomWideBreakpoint &&
            !_classroomUsesLargeText(context);
        return Padding(
          padding: EdgeInsets.fromLTRB(
            wide ? 26 : 10,
            wide ? 20 : 12,
            wide ? 26 : 10,
            42 + MediaQuery.viewPaddingOf(context).bottom,
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: children,
          ),
        );
      },
    );
  }
}

class _ClassroomHeader extends StatelessWidget {
  const _ClassroomHeader({
    required this.payload,
    required this.upgradeRequired,
    this.onSubscribe,
  });

  final ClassroomEntryViewPayload payload;
  final bool upgradeRequired;
  final VoidCallback? onSubscribe;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return GlassCard(
      key: _classroomHeaderKey,
      padding: const EdgeInsets.all(_roomSectionPadding),
      opacity: _roomGlassOpacity,
      borderRadius: BorderRadius.circular(_roomGlassRadius),
      borderColor: Colors.white.withValues(alpha: _roomGlassBorderAlpha),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            payload.classroomIdentity.courseFamilyName,
            style: theme.textTheme.headlineSmall?.copyWith(
              fontWeight: FontWeight.w800,
              height: 1.08,
            ),
          ),
          if (upgradeRequired) ...[
            const SizedBox(height: 8),
            const Text(LiveLessonUpgradeOffer.title),
          ],
          if (onSubscribe != null) ...[
            const SizedBox(height: 8),
            OutlinedButton(
              onPressed: onSubscribe,
              child: const Text(LiveLessonUpgradeOffer.subscribeLabel),
            ),
          ],
        ],
      ),
    );
  }
}

class _TimelyArea extends StatelessWidget {
  const _TimelyArea({required this.timelyArea});

  final ClassroomTimelyArea timelyArea;

  @override
  Widget build(BuildContext context) {
    final event = timelyArea.event!;
    return _RoomSection(
      key: _classroomTimelyAreaKey,
      title: 'Det som händer nu',
      child: _TimelyPrimaryCard(event: event),
    );
  }
}

class _LearnerLiveTransitionSection extends ConsumerStatefulWidget {
  const _LearnerLiveTransitionSection({required this.payload});

  final ClassroomEntryViewPayload payload;

  @override
  ConsumerState<_LearnerLiveTransitionSection> createState() =>
      _LearnerLiveTransitionSectionState();
}

class _LearnerLiveTransitionSectionState
    extends ConsumerState<_LearnerLiveTransitionSection> {
  late String _snapshotKey;

  @override
  void initState() {
    super.initState();
    _snapshotKey = _learnerLiveTransitionSnapshotKey(widget.payload);
    _observe(widget.payload);
  }

  @override
  void didUpdateWidget(covariant _LearnerLiveTransitionSection oldWidget) {
    super.didUpdateWidget(oldWidget);
    final snapshotKey = _learnerLiveTransitionSnapshotKey(widget.payload);
    if (snapshotKey != _snapshotKey) {
      _snapshotKey = snapshotKey;
      _observe(widget.payload);
    }
  }

  void _observe(ClassroomEntryViewPayload payload) {
    final state = payload.liveState.state;
    AveliObservability.emit(
      eventName: _learnerLiveTransitionEventName(state),
      category: ObservabilityCategory.media,
      phase: 'live_classroom_transition',
      owner: 'learner_live_transition',
      outcome: 'success',
      data: <String, Object?>{
        'live_state': state,
        'waiting_room_state': payload.waitingRoom.state,
        'waiting_room_reason_code': payload.waitingRoom.reasonCode,
      },
    );
  }

  @override
  Widget build(BuildContext context) {
    final presentation = _LearnerLiveTransitionPresentation.from(
      liveState: widget.payload.liveState,
      lessonEndState: widget.payload.lessonEndState,
      liveWaitingState: widget.payload.liveWaitingState,
      livePreliveWindow: widget.payload.livePreliveWindow,
    );
    final standing = _learnerRoomStanding(ref, widget.payload);
    final gatheringId = _ClassroomPageState._activeJoinGatheringId(
      widget.payload,
    );
    final upgradeRequired =
        gatheringId != null &&
        ref
                .watch(
                  liveClassroomLearnerJoinControllerProvider((
                    classroomId: widget.payload.classroomId,
                    gatheringId: gatheringId,
                  )),
                )
                .failureReasonCode ==
            liveClassroomTransportUpgradeRequiredReason;
    if (upgradeRequired) return const SizedBox.shrink();
    final joinPresenceVisible =
        widget.payload.canJoinLive &&
        standing != _LearnerRoomStanding.admitted;
    if (presentation == null && !joinPresenceVisible) {
      return const SizedBox.shrink();
    }
    return _RoomSection(
      key: _classroomLiveTransitionKey,
      title: 'Liveklassrum',
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          LiveClassroomConnectionFeedback(
            classroomId: widget.payload.classroomId,
            audience: LiveClassroomConnectionFeedbackAudience.learner,
            padding: const EdgeInsets.only(bottom: 12),
          ),
          if (presentation != null)
            _LearnerLiveTransitionCard(presentation: presentation),
          if (widget.payload.gatheringCountdown.isActive) ...[
            if (presentation != null) const SizedBox(height: 12),
            _LearnerGatheringCountdown(
              countdown: widget.payload.gatheringCountdown,
            ),
          ],
          if (joinPresenceVisible) ...[
            if (presentation != null ||
                widget.payload.gatheringCountdown.isActive)
              const SizedBox(height: 12),
            _LearnerLiveJoinPresenceIndicator(payload: widget.payload),
          ],
        ],
      ),
    );
  }
}

class _LearnerGatheringCountdown extends StatefulWidget {
  const _LearnerGatheringCountdown({required this.countdown});

  final ClassroomGatheringCountdown countdown;

  @override
  State<_LearnerGatheringCountdown> createState() =>
      _LearnerGatheringCountdownState();
}

class _LearnerGatheringCountdownState
    extends State<_LearnerGatheringCountdown> {
  Timer? _ticker;
  late DateTime _anchorNow;
  int _elapsedTicks = 0;

  @override
  void initState() {
    super.initState();
    _anchor();
  }

  @override
  void didUpdateWidget(covariant _LearnerGatheringCountdown oldWidget) {
    super.didUpdateWidget(oldWidget);
    _anchor();
  }

  @override
  void dispose() {
    _ticker?.cancel();
    super.dispose();
  }

  Duration? get _remaining {
    final target = widget.countdown.targetAt;
    if (target == null) return null;
    return target.difference(_anchorNow) - Duration(seconds: _elapsedTicks);
  }

  bool get _targetPassed {
    final remaining = _remaining;
    return remaining == null || remaining <= Duration.zero;
  }

  void _anchor() {
    _anchorNow = DateTime.now().toUtc();
    _elapsedTicks = 0;
    _syncTicker();
  }

  void _syncTicker() {
    final shouldTick =
        widget.countdown.mode == 'until_starts' && !_targetPassed;
    if (shouldTick && _ticker == null) {
      _ticker = Timer.periodic(const Duration(seconds: 1), (_) {
        if (!mounted) return;
        setState(() => _elapsedTicks += 1);
        if (_targetPassed) {
          _ticker?.cancel();
          _ticker = null;
        }
      });
    } else if (!shouldTick) {
      _ticker?.cancel();
      _ticker = null;
    }
  }

  String _formatRemaining(Duration remaining) {
    if (remaining.inDays >= 1) {
      final days = remaining.inDays;
      final hours = remaining.inHours - days * 24;
      return hours > 0 ? '$days d $hours tim' : '$days d';
    }
    if (remaining.inHours >= 1) {
      final hours = remaining.inHours;
      final minutes = remaining.inMinutes - hours * 60;
      return minutes > 0 ? '$hours tim $minutes min' : '$hours tim';
    }
    final minutes = remaining.inMinutes;
    final seconds = remaining.inSeconds - minutes * 60;
    return '${_twoDigits(minutes)}:${_twoDigits(seconds)}';
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final countdown = widget.countdown;
    final dueText = countdown.text.textOrNull(
      ClassroomGatheringCountdownTextIds.due,
    );
    final label = countdown.text.textOrNull(
      ClassroomGatheringCountdownTextIds.label,
    );

    final remaining = _remaining;
    final String? line;
    if (countdown.mode == 'due' || _targetPassed) {
      line = dueText;
    } else if (label != null && remaining != null) {
      line = '$label ${_formatRemaining(remaining)}';
    } else {
      line = null;
    }
    if (line == null) return const SizedBox.shrink();

    return Semantics(
      container: true,
      role: SemanticsRole.status,
      label: line,
      child: DecoratedBox(
        key: const ValueKey<String>('classroom-gathering-countdown'),
        decoration: BoxDecoration(
          color: Colors.white.withValues(alpha: 0.06),
          borderRadius: BorderRadius.circular(14),
          border: Border.all(
            color: theme.colorScheme.onSurface.withValues(alpha: 0.08),
          ),
        ),
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
          child: Row(
            children: [
              Icon(
                Icons.schedule_rounded,
                size: 18,
                color: theme.colorScheme.secondary.withValues(alpha: 0.78),
              ),
              const SizedBox(width: 9),
              Expanded(
                child: Text(
                  line,
                  style: theme.textTheme.bodyMedium?.copyWith(
                    fontWeight: FontWeight.w700,
                    height: 1.3,
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _LearnerLiveTransitionCard extends StatelessWidget {
  const _LearnerLiveTransitionCard({required this.presentation});

  final _LearnerLiveTransitionPresentation presentation;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final accent = _learnerLiveTransitionAccent(theme, presentation.phase);
    return Semantics(
      container: true,
      role: SemanticsRole.status,
      label:
          '${presentation.eyebrow}. ${presentation.title}. ${presentation.message}',
      child: ExcludeSemantics(
        child: LayoutBuilder(
          builder: (context, constraints) {
            final inline =
                constraints.maxWidth >= 620 &&
                !_classroomUsesLargeText(context);
            final marker = _LearnerLiveTransitionMarker(
              presentation: presentation,
              accent: accent,
            );
            final copy = _LearnerLiveTransitionCopy(
              presentation: presentation,
              accent: accent,
            );
            return DecoratedBox(
              decoration: BoxDecoration(
                color: accent.withValues(alpha: 0.03),
                borderRadius: BorderRadius.circular(16),
                border: Border.all(color: accent.withValues(alpha: 0.09)),
              ),
              child: Padding(
                padding: const EdgeInsets.fromLTRB(16, 14, 16, 15),
                child: inline
                    ? Row(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          marker,
                          const SizedBox(width: 14),
                          Expanded(child: copy),
                        ],
                      )
                    : Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [marker, const SizedBox(height: 12), copy],
                      ),
              ),
            );
          },
        ),
      ),
    );
  }
}

class _LearnerLiveJoinPresenceIndicator extends StatelessWidget {
  const _LearnerLiveJoinPresenceIndicator({required this.payload});

  final ClassroomEntryViewPayload payload;

  @override
  Widget build(BuildContext context) {
    final joinPresence = payload.joinPresence;
    if (joinPresence == null) return const SizedBox.shrink();
    return Semantics(
      container: true,
      label: 'Liveklassrum kan öppnas',
      child: Align(
        key: _classroomLiveJoinPresenceKey,
        alignment: Alignment.centerLeft,
        child: DecoratedBox(
          key: ValueKey<String>(
            'classroom-join-presence-${joinPresence.joinPresenceId}',
          ),
          decoration: const BoxDecoration(
            color: kBrandAzure,
            shape: BoxShape.circle,
          ),
          child: const SizedBox.square(dimension: 14),
        ),
      ),
    );
  }
}

class _LearnerLiveTransitionMarker extends StatelessWidget {
  const _LearnerLiveTransitionMarker({
    required this.presentation,
    required this.accent,
  });

  final _LearnerLiveTransitionPresentation presentation;
  final Color accent;

  @override
  Widget build(BuildContext context) {
    return DecoratedBox(
      key:
          presentation.phase == _LearnerLiveTransitionPhase.ending ||
              presentation.phase == _LearnerLiveTransitionPhase.returned
          ? _classroomLiveClosingKey
          : presentation.teacherAppears
          ? _classroomLiveTeacherAppearsKey
          : null,
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.12),
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: accent.withValues(alpha: 0.10)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(10),
        child: Icon(presentation.icon, color: accent, size: 28),
      ),
    );
  }
}

class _LearnerLiveTransitionCopy extends StatelessWidget {
  const _LearnerLiveTransitionCopy({
    required this.presentation,
    required this.accent,
  });

  final _LearnerLiveTransitionPresentation presentation;
  final Color accent;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final steps = _learnerLiveTransitionSteps(presentation.phase);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        DecoratedBox(
          decoration: BoxDecoration(
            color: Colors.white.withValues(alpha: 0.12),
            borderRadius: BorderRadius.circular(999),
            border: Border.all(color: accent.withValues(alpha: 0.08)),
          ),
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
            child: Text(
              presentation.eyebrow,
              style: theme.textTheme.labelSmall?.copyWith(
                color: accent,
                fontWeight: FontWeight.w900,
                letterSpacing: 0,
              ),
            ),
          ),
        ),
        const SizedBox(height: 9),
        Text(
          presentation.title,
          style: theme.textTheme.titleLarge?.copyWith(
            fontWeight: FontWeight.w900,
            height: 1.08,
          ),
        ),
        const SizedBox(height: 7),
        Text(
          presentation.message,
          style: theme.textTheme.bodyMedium?.copyWith(
            color: theme.colorScheme.onSurface.withValues(alpha: 0.76),
            height: 1.4,
          ),
        ),
        if (steps.isNotEmpty) ...[
          const SizedBox(height: 10),
          _LearnerLiveTransitionSteps(steps: steps, accent: accent),
        ],
      ],
    );
  }
}

class _LearnerLiveTransitionSteps extends StatelessWidget {
  const _LearnerLiveTransitionSteps({
    required this.steps,
    required this.accent,
  });

  final List<({String label, bool active})> steps;
  final Color accent;

  @override
  Widget build(BuildContext context) {
    return Wrap(
      spacing: 8,
      runSpacing: 8,
      children: [
        for (final step in steps)
          _LearnerLiveTransitionStepPill(
            label: step.label,
            active: step.active,
            accent: accent,
          ),
      ],
    );
  }
}

class _LearnerLiveTransitionStepPill extends StatelessWidget {
  const _LearnerLiveTransitionStepPill({
    required this.label,
    required this.active,
    required this.accent,
  });

  final String label;
  final bool active;
  final Color accent;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final color = active
        ? accent
        : theme.colorScheme.onSurface.withValues(alpha: 0.72);
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: active ? 0.15 : 0.08),
        borderRadius: BorderRadius.circular(999),
        border: Border.all(color: color.withValues(alpha: 0.09)),
      ),
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 5),
        child: Text(
          label,
          style: theme.textTheme.labelSmall?.copyWith(
            color: color,
            fontWeight: FontWeight.w800,
            letterSpacing: 0,
          ),
        ),
      ),
    );
  }
}

class _LearnerSharedLiveClassroomWorkspace extends StatefulWidget {
  const _LearnerSharedLiveClassroomWorkspace({required this.payload, this.lessonOnly = false});
  final bool lessonOnly;

  final ClassroomEntryViewPayload payload;

  @override
  State<_LearnerSharedLiveClassroomWorkspace> createState() =>
      _LearnerSharedLiveClassroomWorkspaceState();
}

class _LearnerSharedLiveClassroomWorkspaceState
    extends State<_LearnerSharedLiveClassroomWorkspace> {
  late String _snapshotKey;

  @override
  void initState() {
    super.initState();
    _snapshotKey = _sharedLiveClassroomSnapshotKey(widget.payload);
    _observe('learner_live_joined');
    _observe('learner_live_shared_classroom_active');
  }

  @override
  void didUpdateWidget(
    covariant _LearnerSharedLiveClassroomWorkspace oldWidget,
  ) {
    super.didUpdateWidget(oldWidget);
    final nextKey = _sharedLiveClassroomSnapshotKey(widget.payload);
    if (nextKey != _snapshotKey) {
      _snapshotKey = nextKey;
      _observe('learner_live_participant_presence_changed');
    }
  }

  void _observe(String eventName) {
    final participants = widget.payload.waitingRoom.participants;
    AveliObservability.emit(
      eventName: eventName,
      category: ObservabilityCategory.media,
      phase: 'live_classroom_shared_workspace',
      owner: 'learner_shared_live_classroom',
      outcome: 'success',
      data: <String, Object?>{
        'audience': 'learner',
        'live_state': widget.payload.liveState.state,
        'gathering_state': widget.payload.nextGathering.state,
        'teacher_board_state': widget.payload.teacherBoard.state,
        'conversation_state': widget.payload.conversation.state,
        'course_material_state': widget.payload.courseMaterial.state,
        'recording_state': widget.payload.recording.state,
        'expected_count': participants.expectedCount,
      },
    );
  }

  @override
  Widget build(BuildContext context) {
    return Semantics(
      container: true,
      explicitChildNodes: true,
      liveRegion: true,
      label: 'Du är i liveklassrummet.',
      child: _RoomSection(
        key: _classroomSharedLiveWorkspaceKey,
        title: 'Liveklassrummet',
        child: LayoutBuilder(
          builder: (context, constraints) {
            final wide =
                constraints.maxWidth >= 720 &&
                !_classroomUsesLargeText(context);
            final stage = _LearnerSharedTeacherVideo(payload: widget.payload);
            final board = _SharedLiveSubsection(
              title: 'Lärartavla just nu',
              icon: Icons.auto_stories_outlined,
              child: _TeacherBoardCard(board: widget.payload.teacherBoard),
            );
            final material = _SharedLiveSubsection(
              title: 'Material under lektionen',
              icon: Icons.library_books_outlined,
              child: _CourseMaterialLibrary(
                material: widget.payload.courseMaterial,
              ),
            );
            final conversation = _SharedLiveSubsection(
              title: 'Samtal i rummet',
              icon: Icons.forum_outlined,
              child: _LiveConversationSlot(
                classroomId: widget.payload.classroomId,
                entrySummary: widget.payload.conversation,
                authoring: widget.payload.liveConversationAuthoring,
                moderation: widget.payload.liveConversationModeration,
                gatheringId: widget.payload.liveState.gatheringId,
              ),
            );
            final side = _LearnerSharedPresenceRail(
              payload: widget.payload,
              board: board,
              material: material,
            );
            final primaryColumn = Column(
              key: _classroomSharedLivePrimaryColumnKey,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [stage, const SizedBox(height: 14), conversation],
            );

            if (widget.lessonOnly) return primaryColumn;
            return wide
                ? Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Expanded(flex: 7, child: primaryColumn),
                      const SizedBox(width: 16),
                      Expanded(flex: 3, child: side),
                    ],
                  )
                : Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [primaryColumn, const SizedBox(height: 16), side],
                  );
          },
        ),
      ),
    );
  }
}

class _LiveConversationSlot extends ConsumerWidget {
  const _LiveConversationSlot({
    required this.classroomId,
    required this.entrySummary,
    required this.authoring,
    required this.moderation,
    required this.gatheringId,
  });

  final String classroomId;
  final ClassroomConversationSummary entrySummary;
  final ClassroomLiveConversationAuthoring authoring;

  final ClassroomLiveConversationModeration moderation;
  final String? gatheringId;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final registerEnabled = ref.watch(
      liveConversationRegisterFeatureFlagProvider,
    );
    if (!registerEnabled) {
      return _ConversationExperience(
        classroomId: classroomId,
        entrySummary: entrySummary,
      );
    }
    return LiveConversationRegister(
      classroomId: classroomId,
      authoring: authoring,
      moderation: moderation,
      gatheringId: gatheringId,
    );
  }
}

class _LearnerSharedTeacherVideo extends StatelessWidget {
  const _LearnerSharedTeacherVideo({required this.payload});

  final ClassroomEntryViewPayload payload;

  @override
  Widget build(BuildContext context) {
    final materialCount = payload.courseMaterial.items.length;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Semantics(
          label: 'Lärarens bild i liveklassrummet',
          child: AspectRatio(
            key: _classroomSharedTeacherVideoKey,
            aspectRatio: _classroomUsesLargeText(context) ? 1.25 : 16 / 9,
            child: LearnerTeacherVideoLensStage(
              lensActive: _isSharedLiveClassroomActive(payload.liveState.state),
              videoSurface: LearnerLiveClassroomRuntimeHost(
                classroomId: payload.classroomId,
                child: LearnerTeacherVideoSurface(
                  classroomId: payload.classroomId,
                ),
              ),
              feedbackBand: LiveClassroomConnectionFeedback(
                classroomId: payload.classroomId,
                audience: LiveClassroomConnectionFeedbackAudience.learner,
                padding: const EdgeInsets.all(12),
              ),
              roomOverlays: [
                Positioned(
                  left: 12,
                  top: 12,
                  child: _SharedLiveVideoPill(
                    icon: Icons.check_circle_outline_rounded,
                    label: 'Du är i klassrummet',
                    emphasis: true,
                  ),
                ),
                Positioned(
                  left: 12,
                  bottom: 12,
                  right: 12,
                  child: Wrap(
                    spacing: 8,
                    runSpacing: 8,
                    children: [
                      _SharedLiveVideoPill(
                        icon: Icons.library_books_outlined,
                        label: materialCount == 1
                            ? '1 material nära'
                            : '$materialCount material nära',
                      ),
                      _SharedLiveVideoPill(
                        icon: Icons.auto_stories_outlined,
                        label: _sharedTeacherBoardShortLabel(
                          payload.teacherBoard,
                        ),
                      ),
                      _SharedLiveVideoPill(
                        key: _classroomRecordingIndicatorKey,
                        icon: _learnerRecordingIcon(payload.recording.state),
                        label: _learnerRecordingLabel(payload.recording.state),
                        emphasis: true,
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),
        ),
        _LearnerAudioPlaybackPrompt(classroomId: payload.classroomId),
        LiveClassroomConnectionFeedback(
          classroomId: payload.classroomId,
          audience: LiveClassroomConnectionFeedbackAudience.learner,
          padding: const EdgeInsets.fromLTRB(12, 12, 12, 0),
        ),
      ],
    );
  }
}

class _LearnerAudioPlaybackPrompt extends ConsumerWidget {
  const _LearnerAudioPlaybackPrompt({required this.classroomId});

  final String classroomId;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    if (!ref.watch(liveClassroomLearnerSubscribeFeatureFlagProvider)) {
      return const SizedBox.shrink();
    }
    final state = ref.watch(
      liveClassroomLearnerSubscribeControllerProvider(classroomId),
    );
    if (!state.audioPlaybackPromptVisible) return const SizedBox.shrink();

    final theme = Theme.of(context);
    final accent = theme.colorScheme.tertiary;
    return Padding(
      padding: const EdgeInsets.fromLTRB(12, 12, 12, 0),
      child: DecoratedBox(
        key: _classroomLearnerAudioPromptKey,
        decoration: BoxDecoration(
          color: accent.withValues(alpha: 0.07),
          borderRadius: BorderRadius.circular(14),
          border: Border.all(color: accent.withValues(alpha: 0.28)),
        ),
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 13, vertical: 11),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.center,
            children: [
              Icon(Icons.volume_off_outlined, color: accent, size: 19),
              const SizedBox(width: 10),
              Expanded(
                child: Text(
                  'Webbläsaren väntar på dig innan den spelar ljud.',
                  style: theme.textTheme.bodySmall?.copyWith(
                    color: theme.colorScheme.onSurface.withValues(alpha: 0.82),
                    height: 1.35,
                  ),
                ),
              ),
              const SizedBox(width: 10),
              FilledButton(
                onPressed: () => unawaited(
                  ref
                      .read(
                        liveClassroomLearnerSubscribeControllerProvider(
                          classroomId,
                        ).notifier,
                      )
                      .startAudioPlayback(),
                ),
                child: const Text('Slå på ljudet'),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _LearnerSharedPresenceRail extends StatelessWidget {
  const _LearnerSharedPresenceRail({
    required this.payload,
    required this.board,
    required this.material,
  });

  final ClassroomEntryViewPayload payload;
  final Widget board;
  final Widget material;

  @override
  Widget build(BuildContext context) {
    return Column(
      key: _classroomSharedLiveSideRailKey,
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        _LearnerSharedGatheringCard(gathering: payload.nextGathering),
        const SizedBox(height: 12),
        board,
        const SizedBox(height: 12),
        material,
      ],
    );
  }
}

class _LearnerSharedGatheringCard extends StatelessWidget {
  const _LearnerSharedGatheringCard({required this.gathering});

  final ClassroomNextGathering gathering;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final window = _formatGatheringWindow(gathering);
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.10),
        borderRadius: BorderRadius.circular(16),
        border: Border.all(
          color: theme.colorScheme.onSurface.withValues(alpha: 0.08),
        ),
      ),
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            _SharedLiveSubheading(
              icon: Icons.event_available_outlined,
              title: 'Samling',
            ),
            const SizedBox(height: 9),
            Text(
              window ?? 'Livelektionen pågår nu.',
              style: theme.textTheme.bodyMedium?.copyWith(
                color: theme.colorScheme.onSurface.withValues(alpha: 0.78),
                fontWeight: FontWeight.w700,
                height: 1.35,
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _SharedLiveSubsection extends StatelessWidget {
  const _SharedLiveSubsection({
    required this.title,
    required this.icon,
    required this.child,
  });

  final String title;
  final IconData icon;
  final Widget child;

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _SharedLiveSubheading(icon: icon, title: title),
        const SizedBox(height: 12),
        child,
      ],
    );
  }
}

class _SharedLiveSubheading extends StatelessWidget {
  const _SharedLiveSubheading({required this.icon, required this.title});

  final IconData icon;
  final String title;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Row(
      crossAxisAlignment: CrossAxisAlignment.center,
      children: [
        Icon(
          icon,
          size: 18,
          color: theme.colorScheme.primary.withValues(alpha: 0.78),
        ),
        const SizedBox(width: 8),
        Expanded(
          child: Text(
            title,
            maxLines: _classroomUsesLargeText(context) ? null : 1,
            overflow: _classroomUsesLargeText(context)
                ? TextOverflow.visible
                : TextOverflow.ellipsis,
            style: theme.textTheme.labelLarge?.copyWith(
              fontWeight: FontWeight.w800,
              letterSpacing: 0,
            ),
          ),
        ),
      ],
    );
  }
}

class _SharedLiveVideoPill extends StatelessWidget {
  const _SharedLiveVideoPill({
    super.key,
    required this.icon,
    required this.label,
    this.emphasis = false,
  });

  final IconData icon;
  final String label;
  final bool emphasis;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final foregroundAlpha = emphasis ? 1.0 : 0.76;
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: emphasis ? 0.15 : 0.08),
        borderRadius: BorderRadius.circular(999),
        border: Border.all(
          color: Colors.white.withValues(alpha: emphasis ? 0.12 : 0.06),
        ),
      ),
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 190),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(icon, color: Colors.white, size: 15),
              const SizedBox(width: 6),
              Flexible(
                child: Text(
                  label,
                  maxLines: _classroomUsesLargeText(context) ? 2 : 1,
                  overflow: TextOverflow.ellipsis,
                  softWrap: _classroomUsesLargeText(context),
                  style: theme.textTheme.labelSmall?.copyWith(
                    color: Colors.white.withValues(alpha: foregroundAlpha),
                    fontWeight: emphasis ? FontWeight.w900 : FontWeight.w700,
                    letterSpacing: 0,
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _DesktopRoomSections extends ConsumerWidget {
  const _DesktopRoomSections({required this.payload});

  final ClassroomEntryViewPayload payload;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final standing = _learnerRoomStanding(ref, payload);
    final sharedLiveActive = standing == _LearnerRoomStanding.admitted;
    return Row(
      key: _classroomWideColumnsKey,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Expanded(
          flex: 8,
          child: Column(
            children: [
              if (standing == _LearnerRoomStanding.outside) ...[
                _LearnerLiveTransitionSection(payload: payload),
                const SizedBox(height: _roomGap),
              ],
              if (sharedLiveActive)
                _LearnerSharedLiveClassroomWorkspace(payload: payload)
              else ...[
                _TeacherBoardSection(board: payload.teacherBoard),
                const SizedBox(height: _roomGap),
                _ConversationSection(
                  classroomId: payload.classroomId,
                  summary: payload.conversation,
                ),
                const SizedBox(height: _roomGap),
                _CourseMaterialSection(material: payload.courseMaterial),
              ],
            ],
          ),
        ),
        const SizedBox(width: _roomGap),
        Expanded(
          flex: 4,
          child: Column(
            children: [
              _AuthorizedCoursesSection(courses: payload.authorizedCourses),
              const SizedBox(height: _roomGap),
              _ReplaySection(
          classroomId: payload.classroomId,
          replay: payload.replay,
        ),
            ],
          ),
        ),
      ],
    );
  }
}

class _MobileRoomSections extends ConsumerWidget {
  const _MobileRoomSections({required this.payload});

  final ClassroomEntryViewPayload payload;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final standing = _learnerRoomStanding(ref, payload);
    final sharedLiveActive = standing == _LearnerRoomStanding.admitted;
    return Column(
      key: _classroomMobileSectionsKey,
      children: [
        if (standing == _LearnerRoomStanding.outside) ...[
          _LearnerLiveTransitionSection(payload: payload),
          const SizedBox(height: _roomGap),
        ],
        if (sharedLiveActive) ...[
          _LearnerSharedLiveClassroomWorkspace(payload: payload),
          const SizedBox(height: _roomGap),
        ] else ...[
          _TeacherBoardSection(board: payload.teacherBoard),
          const SizedBox(height: _roomGap),
        ],
        _AuthorizedCoursesSection(courses: payload.authorizedCourses),
        const SizedBox(height: _roomGap),
        if (!sharedLiveActive) ...[
          _ConversationSection(
            classroomId: payload.classroomId,
            summary: payload.conversation,
          ),
          const SizedBox(height: _roomGap),
          _CourseMaterialSection(material: payload.courseMaterial),
          const SizedBox(height: _roomGap),
        ],
        _ReplaySection(
          classroomId: payload.classroomId,
          replay: payload.replay,
        ),
      ],
    );
  }
}

class _TeacherBoardSection extends StatelessWidget {
  const _TeacherBoardSection({required this.board});

  final ClassroomTeacherBoard board;

  @override
  Widget build(BuildContext context) {
    return _RoomSection(
      title: 'Lärartavla',
      child: _TeacherBoardCard(board: board),
    );
  }
}

class _TeacherBoardCard extends StatelessWidget {
  const _TeacherBoardCard({required this.board});

  final ClassroomTeacherBoard board;

  @override
  Widget build(BuildContext context) {
    final message = board.message?.trim();
    final visible = board.visibility.trim() == 'visible';
    final published = board.state.trim() == 'published';
    if (!visible || !published || message == null || message.isEmpty) {
      return const _TeacherBoardEmptyState();
    }

    final theme = Theme.of(context);
    final accent = theme.colorScheme.primary;
    final publishedLabel = _formatClassroomDateTime(board.publishedAt);

    return LayoutBuilder(
      builder: (context, constraints) {
        final spacious = constraints.maxWidth >= 560;
        final header = _TeacherBoardHeader(
          teacher: board.teacher,
          publishedLabel: publishedLabel,
          accent: accent,
        );
        final body = _TeacherBoardMessage(message: message);
        final content = spacious
            ? Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Expanded(flex: 4, child: header),
                  const SizedBox(width: 18),
                  Expanded(flex: 7, child: body),
                ],
              )
            : Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [header, const SizedBox(height: 14), body],
              );

        return Padding(
          key: _classroomTeacherBoardKey,
          padding: const EdgeInsets.symmetric(vertical: 2),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [content],
          ),
        );
      },
    );
  }
}

class _TeacherBoardIdentityHeader extends ConsumerWidget {
  const _TeacherBoardIdentityHeader({required this.teacher});

  final ClassroomTeacherBoardTeacher teacher;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final theme = Theme.of(context);
    final avatarUrl = _resolveClassroomAvatarUrl(ref, teacher.avatar?.url);
    return Semantics(
      key: _classroomTeacherBoardIdentityKey,
      container: true,
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.center,
        children: [
          ProfileWindowTrigger(
            userId: teacher.id,
            semanticLabel: teacher.displayName,
            child: AppAvatar(
              key: _classroomTeacherBoardAvatarKey,
              url: avatarUrl,
              size: 38,
            ),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Text(
              teacher.displayName,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: theme.textTheme.titleSmall?.copyWith(
                fontWeight: FontWeight.w900,
                height: 1.15,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _TeacherBoardHeader extends StatelessWidget {
  const _TeacherBoardHeader({
    required this.teacher,
    required this.publishedLabel,
    required this.accent,
  });

  final ClassroomTeacherBoardTeacher? teacher;
  final String? publishedLabel;
  final Color accent;

  @override
  Widget build(BuildContext context) {
    final teacher = this.teacher;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (teacher != null) _TeacherBoardIdentityHeader(teacher: teacher),
        if (publishedLabel != null) ...[
          if (teacher != null) const SizedBox(height: 12),
          _TeacherBoardTiming(label: publishedLabel!, accent: accent),
        ],
      ],
    );
  }
}

class _TeacherBoardTiming extends StatelessWidget {
  const _TeacherBoardTiming({required this.label, required this.accent});

  final String label;
  final Color accent;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.14),
        borderRadius: BorderRadius.circular(999),
        border: Border.all(color: accent.withValues(alpha: 0.10)),
      ),
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(Icons.update_rounded, size: 15, color: accent),
            const SizedBox(width: 6),
            Flexible(
              child: Text(
                'Uppdaterad $label',
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: theme.textTheme.labelSmall?.copyWith(
                  color: theme.colorScheme.onSurface.withValues(alpha: 0.78),
                  fontWeight: FontWeight.w800,
                  letterSpacing: 0,
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _TeacherBoardMessage extends StatelessWidget {
  const _TeacherBoardMessage({required this.message});

  final String message;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Text(
      message,
      style: theme.textTheme.bodyLarge?.copyWith(height: 1.48),
    );
  }
}

class _TeacherBoardEmptyState extends StatelessWidget {
  const _TeacherBoardEmptyState();

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final muted = theme.colorScheme.onSurface.withValues(alpha: 0.66);
    return Padding(
      key: _classroomTeacherBoardKey,
      padding: const EdgeInsets.symmetric(vertical: 2),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(Icons.self_improvement_rounded, color: muted, size: 26),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'Lärartavlan är stilla just nu.',
                  style: theme.textTheme.titleSmall?.copyWith(
                    fontWeight: FontWeight.w800,
                    height: 1.18,
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _AuthorizedCoursesSection extends StatelessWidget {
  const _AuthorizedCoursesSection({required this.courses});

  final List<ClassroomAuthorizedCourse> courses;

  @override
  Widget build(BuildContext context) {
    return _RoomSection(
      key: _classroomAuthorizedCoursesKey,
      title: 'Kurser',
      child: _AuthorizedCoursesList(courses: courses),
    );
  }
}

class _ConversationSection extends StatelessWidget {
  const _ConversationSection({
    required this.classroomId,
    required this.summary,
  });

  final String classroomId;
  final ClassroomConversationSummary summary;

  @override
  Widget build(BuildContext context) {
    return _RoomSection(
      title: 'Grupp Chatt',
      child: _ConversationExperience(
        classroomId: classroomId,
        entrySummary: summary,
      ),
    );
  }
}

class _CourseMaterialSection extends StatelessWidget {
  const _CourseMaterialSection({required this.material});

  final ClassroomCourseMaterial material;

  @override
  Widget build(BuildContext context) {
    return _RoomSection(
      title: 'Kursmaterial',
      child: _CourseMaterialLibrary(material: material),
    );
  }
}

class _ReplaySection extends StatelessWidget {
  const _ReplaySection({
    required this.classroomId,
    required this.replay,
  });

  final String classroomId;

  final ClassroomReplay replay;

  @override
  Widget build(BuildContext context) {
    return _RoomSection(
      title: 'Repriser',
      child: _ReplayMemory(classroomId: classroomId, replay: replay),
    );
  }
}

class _RoomSection extends StatelessWidget {
  const _RoomSection({
    super.key,
    required this.title,
    this.subtitle,
    required this.child,
  });

  final String title;
  final String? subtitle;
  final Widget child;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Semantics(
      container: true,
      child: GlassCard(
        padding: const EdgeInsets.all(_roomSectionPadding),
        opacity: _roomGlassOpacity,
        borderRadius: BorderRadius.circular(_roomGlassRadius),
        borderColor: Colors.white.withValues(alpha: _roomGlassBorderAlpha),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Semantics(
              header: true,
              child: Text(
                title,
                style: theme.textTheme.titleMedium?.copyWith(
                  fontWeight: FontWeight.w800,
                  height: 1.15,
                ),
              ),
            ),
            if (subtitle != null) ...[
              const SizedBox(height: 5),
              Text(
                subtitle!,
                style: theme.textTheme.bodySmall?.copyWith(
                  height: 1.35,
                  color: theme.colorScheme.onSurface.withValues(alpha: 0.70),
                ),
              ),
            ],
            const SizedBox(height: 14),
            child,
          ],
        ),
      ),
    );
  }
}

class _AuthorizedCoursesList extends StatelessWidget {
  const _AuthorizedCoursesList({required this.courses});

  final List<ClassroomAuthorizedCourse> courses;

  @override
  Widget build(BuildContext context) {
    if (courses.isEmpty) {
      return const _AuthorizedCoursesEmptyState();
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        for (final indexed in courses.indexed) ...[
          _AuthorizedCourseCard(course: indexed.$2),
          if (indexed.$1 < courses.length - 1)
            const SizedBox(height: _roomItemGap),
        ],
      ],
    );
  }
}

class _AuthorizedCourseCard extends ConsumerWidget {
  const _AuthorizedCourseCard({required this.course});

  final ClassroomAuthorizedCourse course;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final assets = ref.watch(backendAssetResolverProvider);
    final cover = _AuthorizedCourseCover(course: course, assets: assets);
    final copy = _AuthorizedCourseText(course: course);
    final action = _AuthorizedCourseAction(course: course);
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 2),
      child: LayoutBuilder(
        builder: (context, constraints) {
          switch (_authorizedCourseLayout(
            context,
            label: course.entry.cta.label,
            available: constraints.maxWidth,
          )) {
            case _AuthorizedCourseLayout.inline:
              return Row(
                crossAxisAlignment: CrossAxisAlignment.center,
                children: [
                  cover,
                  const SizedBox(width: _authorizedCourseGap),
                  Expanded(child: copy),
                  const SizedBox(width: _authorizedCourseGap),
                  action,
                ],
              );
            case _AuthorizedCourseLayout.besideProgression:
              return Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  cover,
                  const SizedBox(width: _authorizedCourseGap),
                  Expanded(
                    child: _AuthorizedCourseText(
                      course: course,
                      trailing: action,
                    ),
                  ),
                ],
              );
            case _AuthorizedCourseLayout.stacked:
              return Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      cover,
                      const SizedBox(width: _authorizedCourseGap),
                      Expanded(child: copy),
                    ],
                  ),
                  const SizedBox(height: 12),
                  Align(alignment: Alignment.centerLeft, child: action),
                ],
              );
          }
        },
      ),
    );
  }
}

enum _AuthorizedCourseLayout { inline, besideProgression, stacked }

const _authorizedCourseCoverWidth = 86.0;
const _authorizedCourseGap = 12.0;

const _authorizedCourseMinCopyWidth = 132.0;

const _authorizedCourseMinProgressionWidth = 72.0;

_AuthorizedCourseLayout _authorizedCourseLayout(
  BuildContext context, {
  required String label,
  required double available,
}) {
  if (_classroomUsesLargeText(context)) {
    return _AuthorizedCourseLayout.stacked;
  }
  if (!available.isFinite) {
    return _AuthorizedCourseLayout.inline;
  }
  final actionWidth = _authorizedCourseActionWidth(context, label);
  if (_authorizedCourseCoverWidth +
          _authorizedCourseGap +
          _authorizedCourseMinCopyWidth +
          _authorizedCourseGap +
          actionWidth <=
      available) {
    return _AuthorizedCourseLayout.inline;
  }
  final copyWidth =
      available - _authorizedCourseCoverWidth - _authorizedCourseGap;
  if (_authorizedCourseMinProgressionWidth +
          _authorizedCourseGap +
          actionWidth <=
      copyWidth) {
    return _AuthorizedCourseLayout.besideProgression;
  }
  return _AuthorizedCourseLayout.stacked;
}

double _authorizedCourseActionWidth(BuildContext context, String label) {
  final theme = Theme.of(context);
  final style =
      (theme.filledButtonTheme.style?.textStyle?.resolve(<WidgetState>{}) ??
              theme.textTheme.labelLarge ??
              const TextStyle())
          .copyWith(fontWeight: FontWeight.w800);
  final painter = TextPainter(
    text: TextSpan(text: label, style: style),
    textDirection: Directionality.of(context),
    textScaler: MediaQuery.textScalerOf(context),
    maxLines: 1,
  )..layout();
  return painter.width + 32;
}

class _AuthorizedCourseCover extends StatelessWidget {
  const _AuthorizedCourseCover({required this.course, required this.assets});

  final ClassroomAuthorizedCourse course;
  final BackendAssetResolver assets;

  @override
  Widget build(BuildContext context) {
    final cover = course.entry.cover;
    final imageProvider = CourseCoverAssets.resolve(
      assets: assets,
      slug: course.slug,
      coverUrl: cover?.url,
    );
    final fallback = _AuthorizedCourseCoverFallback(
      key: ValueKey<String>('authorized-course-cover-fallback-${course.slug}'),
    );
    return SizedBox(
      key: ValueKey<String>('authorized-course-cover-${course.slug}'),
      width: _authorizedCourseCoverWidth,
      height: 60,
      child: ClipRRect(
        borderRadius: BorderRadius.circular(10),
        child: imageProvider == null
            ? fallback
            : Stack(
                fit: StackFit.expand,
                children: [
                  fallback,
                  Image(
                    key: ValueKey<String>(
                      'authorized-course-cover-image-${course.slug}',
                    ),
                    image: imageProvider,
                    fit: BoxFit.cover,
                    semanticLabel: cover?.alt,
                    gaplessPlayback: true,
                    errorBuilder: (_, _, _) => const SizedBox.shrink(),
                  ),
                ],
              ),
      ),
    );
  }
}

class _AuthorizedCourseCoverFallback extends StatelessWidget {
  const _AuthorizedCourseCoverFallback({super.key});

  @override
  Widget build(BuildContext context) {
    return DecoratedBox(
      decoration: BoxDecoration(
        gradient: LinearGradient(
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
          colors: [
            Colors.white.withValues(alpha: 0.24),
            Colors.white.withValues(alpha: 0.08),
          ],
        ),
      ),
    );
  }
}

class _AuthorizedCourseText extends StatelessWidget {
  const _AuthorizedCourseText({required this.course, this.trailing});

  final ClassroomAuthorizedCourse course;

  final Widget? trailing;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final progression = Text(
      course.progressionLabel,
      maxLines: 1,
      overflow: TextOverflow.ellipsis,
      style: theme.textTheme.bodySmall?.copyWith(
        color: theme.colorScheme.onSurface.withValues(alpha: 0.68),
        fontWeight: FontWeight.w700,
        height: 1.25,
      ),
    );
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          course.title,
          maxLines: 2,
          overflow: TextOverflow.ellipsis,
          style: theme.textTheme.titleSmall?.copyWith(
            fontWeight: FontWeight.w900,
            height: 1.16,
          ),
        ),
        const SizedBox(height: 5),
        if (trailing == null)
          progression
        else
          Row(
            crossAxisAlignment: CrossAxisAlignment.center,
            children: [
              Expanded(child: progression),
              const SizedBox(width: _authorizedCourseGap),
              trailing!,
            ],
          ),
      ],
    );
  }
}

class _AuthorizedCourseAction extends StatelessWidget {
  const _AuthorizedCourseAction({required this.course});

  final ClassroomAuthorizedCourse course;

  @override
  Widget build(BuildContext context) {
    final cta = course.entry.cta;
    return GradientButton(
      key: ValueKey<String>('authorized-course-open-${course.slug}'),
      onPressed: cta.enabled ? () => context.push(cta.action.route) : null,
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 11),
      borderRadius: BorderRadius.circular(13),
      child: Text(
        cta.label,
        style: const TextStyle(fontWeight: FontWeight.w800),
      ),
    );
  }
}

class _AuthorizedCoursesEmptyState extends StatelessWidget {
  const _AuthorizedCoursesEmptyState();

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final muted = theme.colorScheme.onSurface.withValues(alpha: 0.66);
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 2),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(Icons.menu_book_outlined, color: muted, size: 25),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  'Inga kurser är öppna här ännu.',
                  style: theme.textTheme.titleSmall?.copyWith(
                    fontWeight: FontWeight.w800,
                    height: 1.18,
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

enum _LearnerLiveTransitionPhase { waiting, live, ending, returned }

class _LearnerLiveTransitionPresentation {
  const _LearnerLiveTransitionPresentation({
    required this.phase,
    required this.icon,
    required this.eyebrow,
    required this.title,
    required this.message,
    required this.teacherAppears,
  });

  static _LearnerLiveTransitionPresentation? from({
    required ClassroomLiveState liveState,
    required ClassroomLessonEndState lessonEndState,
    required ClassroomLiveWaitingState liveWaitingState,
    required ClassroomLivePreliveWindow livePreliveWindow,
  }) {
    switch (liveState.state.trim()) {
      case 'live':
        final waitingEyebrow = liveWaitingState.text.textOrNull(
          ClassroomLiveWaitingStateTextIds.eyebrow,
        );
        final waitingTitle = liveWaitingState.text.textOrNull(
          ClassroomLiveWaitingStateTextIds.title,
        );
        final waitingBody = liveWaitingState.text.textOrNull(
          ClassroomLiveWaitingStateTextIds.body,
        );
        if (!liveWaitingState.hasStatement ||
            waitingEyebrow == null ||
            waitingTitle == null ||
            waitingBody == null) {
          return null;
        }
        return _LearnerLiveTransitionPresentation(
          phase: _LearnerLiveTransitionPhase.live,
          icon: Icons.hourglass_top_rounded,
          eyebrow: waitingEyebrow,
          title: waitingTitle,
          message: waitingBody,
          teacherAppears: false,
        );
      case 'ending':
        if (liveState.reasonCode == 'live_overtime_closure_pending') {
          return const _LearnerLiveTransitionPresentation(
            phase: _LearnerLiveTransitionPhase.ending,
            icon: Icons.nights_stay_outlined,
            eyebrow: 'Avslutas',
            title: 'Lektionen har dragit över',
            message:
                'Du kan inte längre gå in i den här livelektionen. Klassrummets samtal och kursmaterial finns kvar.',
            teacherAppears: false,
          );
        }
        return const _LearnerLiveTransitionPresentation(
          phase: _LearnerLiveTransitionPhase.ending,
          icon: Icons.hourglass_bottom_rounded,
          eyebrow: 'Avslutas',
          title: 'Lektionen avslutas',
          message:
              'Vänta kvar – när läraren är klar finns klassrummet kvar för dig.',
          teacherAppears: false,
        );
      case 'ended':
        final eyebrow = lessonEndState.text.textOrNull(
          ClassroomLessonEndStateTextIds.eyebrow,
        );
        final title = lessonEndState.text.textOrNull(
          ClassroomLessonEndStateTextIds.title,
        );
        final message = lessonEndState.text.textOrNull(
          ClassroomLessonEndStateTextIds.body,
        );
        if (!lessonEndState.hasStatement ||
            eyebrow == null ||
            title == null ||
            message == null) {
          return null;
        }
        return _LearnerLiveTransitionPresentation(
          phase: _LearnerLiveTransitionPhase.returned,
          icon: Icons.check_circle_outline_rounded,
          eyebrow: eyebrow,
          title: title,
          message: message,
          teacherAppears: false,
        );
      case 'opening':
      case 'preparing':
      case 'scheduled':
      default:
        final preliveEyebrow = livePreliveWindow.text.textOrNull(
          ClassroomLivePreliveWindowTextIds.eyebrow,
        );
        final preliveTitle = livePreliveWindow.text.textOrNull(
          ClassroomLivePreliveWindowTextIds.title,
        );
        final preliveBody = livePreliveWindow.text.textOrNull(
          ClassroomLivePreliveWindowTextIds.body,
        );
        if (!livePreliveWindow.hasStatement ||
            preliveEyebrow == null ||
            preliveTitle == null ||
            preliveBody == null) {
          return null;
        }
        return _LearnerLiveTransitionPresentation(
          phase: _LearnerLiveTransitionPhase.waiting,
          icon: Icons.hourglass_empty_rounded,
          eyebrow: preliveEyebrow,
          title: preliveTitle,
          message: preliveBody,
          teacherAppears: false,
        );
    }
  }

  final _LearnerLiveTransitionPhase phase;
  final IconData icon;
  final String eyebrow;
  final String title;
  final String message;
  final bool teacherAppears;
}

bool _showLearnerLiveTransition(String state) {
  return const {
    'scheduled',
    'preparing',
    'opening',
    'live',
    'ending',
    'ended',
  }.contains(state.trim());
}

bool _isSharedLiveClassroomActive(String state) => state.trim() == 'live';

enum _LearnerRoomStanding {
  away,

  outside,

  admitted,
}

_LearnerRoomStanding _learnerRoomStanding(
  WidgetRef ref,
  ClassroomEntryViewPayload payload,
) {
  if (_isSharedLiveClassroomActive(payload.liveState.state) &&
      _learnerHasJoined(ref, payload)) {
    return _LearnerRoomStanding.admitted;
  }
  if (_showLearnerLiveTransition(payload.liveState.state)) {
    return _LearnerRoomStanding.outside;
  }
  return _LearnerRoomStanding.away;
}

bool _learnerHasJoined(WidgetRef ref, ClassroomEntryViewPayload payload) {
  final joinPresence = payload.joinPresence;
  if (!payload.canJoinLive || joinPresence == null) return false;
  return ref
      .watch(
        liveClassroomLearnerJoinControllerProvider((
          classroomId: payload.classroomId,
          gatheringId: joinPresence.gatheringId,
        )),
      )
      .isJoined;
}

String _sharedLiveClassroomSnapshotKey(ClassroomEntryViewPayload payload) {
  final participants = payload.waitingRoom.participants;
  return [
    payload.liveState.state,
    payload.nextGathering.state,
    payload.teacherBoard.state,
    payload.conversation.state,
    payload.courseMaterial.state,
    payload.recording.state,
    participants.state,
    participants.expectedCount,
  ].join('|');
}

String _sharedTeacherBoardShortLabel(ClassroomTeacherBoard board) {
  final visible = board.visibility.trim() == 'visible';
  final published = board.state.trim() == 'published';
  final message = board.message?.trim();
  if (visible && published && message != null && message.isNotEmpty) {
    return 'Vägledning framme';
  }
  return 'Vägledning stilla';
}

String? _resolveClassroomAvatarUrl(WidgetRef ref, String? pathOrUrl) {
  final raw = pathOrUrl?.trim();
  if (raw == null || raw.isEmpty) {
    return null;
  }
  final uri = Uri.tryParse(raw);
  if (uri != null && uri.hasScheme) {
    return raw;
  }
  return Uri.parse(
    ref.read(appConfigProvider).apiBaseUrl,
  ).resolve(raw).toString();
}

IconData _learnerRecordingIcon(String state) {
  switch (state.trim()) {
    case 'recording':
      return Icons.fiber_manual_record_rounded;
    case 'starting':
    case 'stopping':
    case 'finalizing':
      return Icons.hourglass_top_rounded;
    case 'completed':
      return Icons.stop_circle_outlined;
    case 'failed':
    case 'support_required':
    case 'unavailable':
      return Icons.info_outline_rounded;
    case 'available':
    case 'cancelled':
    default:
      return Icons.radio_button_unchecked_rounded;
  }
}

String _learnerRecordingLabel(String state) {
  switch (state.trim()) {
    case 'recording':
      return 'Lektionen spelas in';
    case 'starting':
      return 'Inspelning startar';
    case 'stopping':
      return 'Inspelning avslutas';
    case 'finalizing':
      return 'Inspelning färdigställs';
    case 'completed':
      return 'Inspelning är klar';
    case 'failed':
    case 'support_required':
    case 'unavailable':
      return 'Inspelning inte tillgänglig';
    case 'available':
    case 'cancelled':
    default:
      return 'Ingen inspelning';
  }
}

String _learnerLiveTransitionSnapshotKey(ClassroomEntryViewPayload payload) {
  return [
    payload.liveState.state,
    payload.waitingRoom.state,
    payload.waitingRoom.reasonCode,
  ].join('|');
}

String _learnerLiveTransitionEventName(String state) {
  switch (state.trim()) {
    case 'live':
      return 'learner_live_teacher_appears';
    case 'ending':
      return 'learner_lesson_ending_rendered';
    case 'ended':
      return 'learner_returned_to_classroom';
    case 'scheduled':
    case 'preparing':
    case 'opening':
    default:
      return 'learner_live_waiting_rendered';
  }
}

Color _learnerLiveTransitionAccent(
  ThemeData theme,
  _LearnerLiveTransitionPhase phase,
) {
  return switch (phase) {
    _LearnerLiveTransitionPhase.live => theme.colorScheme.primary,
    _LearnerLiveTransitionPhase.ending => theme.colorScheme.tertiary,
    _LearnerLiveTransitionPhase.returned => theme.colorScheme.outline,
    _LearnerLiveTransitionPhase.waiting => theme.colorScheme.secondary,
  };
}

List<({String label, bool active})> _learnerLiveTransitionSteps(
  _LearnerLiveTransitionPhase phase,
) {
  return switch (phase) {
    _LearnerLiveTransitionPhase.ending => const [
      (label: 'Live pågick', active: true),
      (label: 'Lektionen avslutas', active: true),
      (label: 'Klassrummet återgår', active: false),
    ],
    _LearnerLiveTransitionPhase.returned => const [
      (label: 'Lektionen pågick', active: true),
      (label: 'Lektionen avslutades', active: true),
      (label: 'Klassrummet finns kvar', active: true),
    ],
    _LearnerLiveTransitionPhase.waiting ||
    _LearnerLiveTransitionPhase.live => const [],
  };
}

enum _TimelyTone { live, opening, ending, scheduled }

class _TimelyPrimaryCard extends StatelessWidget {
  const _TimelyPrimaryCard({required this.event});

  final ClassroomTimelyEvent event;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final tone = _timelyTone(event);
    final accent = _timelyAccent(theme, tone);
    return LayoutBuilder(
      builder: (context, constraints) {
        final inline = constraints.maxWidth >= 620;
        final icon = _TimelyIcon(icon: _timelyIcon(event), color: accent);
        final text = _TimelyText(event: event, accent: accent);
        final children = inline
            ? <Widget>[icon, const SizedBox(width: 16), Expanded(child: text)]
            : <Widget>[icon, const SizedBox(height: 14), text];
        return DecoratedBox(
          key: _classroomTimelyPrimaryKey,
          decoration: BoxDecoration(
            color: accent.withValues(alpha: 0.055),
            borderRadius: BorderRadius.circular(16),
            border: Border.all(color: accent.withValues(alpha: 0.14)),
          ),
          child: Padding(
            padding: const EdgeInsets.fromLTRB(17, 16, 17, 17),
            child: inline
                ? Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: children,
                  )
                : Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: children,
                  ),
          ),
        );
      },
    );
  }
}

class _TimelyIcon extends StatelessWidget {
  const _TimelyIcon({required this.icon, required this.color});

  final IconData icon;
  final Color color;

  @override
  Widget build(BuildContext context) {
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: _roomSoftFillAlpha),
        borderRadius: BorderRadius.circular(16),
        border: Border.all(
          color: color.withValues(alpha: _roomSoftBorderAlpha),
        ),
      ),
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Icon(icon, color: color, size: 28),
      ),
    );
  }
}

class _TimelyText extends StatelessWidget {
  const _TimelyText({required this.event, required this.accent});

  final ClassroomTimelyEvent event;
  final Color accent;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          event.title,
          style: theme.textTheme.titleLarge?.copyWith(
            fontWeight: FontWeight.w900,
            height: 1.08,
          ),
        ),
        if (event.subtitle != null) ...[
          const SizedBox(height: 12),
          _TimelyDetail(detail: event.subtitle!, color: accent),
        ],
      ],
    );
  }
}

class _TimelyDetail extends StatelessWidget {
  const _TimelyDetail({required this.detail, required this.color});

  final String detail;
  final Color color;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.14),
        borderRadius: BorderRadius.circular(12),
      ),
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 11, vertical: 9),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(Icons.schedule_rounded, color: color, size: 16),
            const SizedBox(width: 7),
            Flexible(
              child: Text(
                detail,
                style: theme.textTheme.bodySmall?.copyWith(
                  fontWeight: FontWeight.w700,
                  height: 1.25,
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

Color _timelyAccent(ThemeData theme, _TimelyTone tone) {
  return switch (tone) {
    _TimelyTone.live => theme.colorScheme.primary,
    _TimelyTone.opening => theme.colorScheme.primary,
    _TimelyTone.ending => theme.colorScheme.tertiary,
    _TimelyTone.scheduled => theme.colorScheme.secondary,
  };
}

_TimelyTone _timelyTone(ClassroomTimelyEvent event) {
  if (event.eventKind == 'next_gathering') return _TimelyTone.scheduled;
  return switch (event.state) {
    'opening' => _TimelyTone.opening,
    'ending' => _TimelyTone.ending,
    _ => _TimelyTone.live,
  };
}

IconData _timelyIcon(ClassroomTimelyEvent event) {
  if (event.eventKind == 'next_gathering') {
    return Icons.event_available_outlined;
  }
  return switch (event.state) {
    'opening' => Icons.door_front_door_outlined,
    'ending' => Icons.hourglass_bottom_rounded,
    _ => Icons.radio_button_checked_rounded,
  };
}

String? _formatGatheringWindow(ClassroomNextGathering gathering) {
  final start = _parseLocalDateTime(gathering.startsAt);
  if (start == null) return null;
  final end = _parseLocalDateTime(gathering.endsAt);
  final date = '${start.day} ${_monthName(start.month)} ${start.year}';
  final startClock = _clock(start);
  if (end == null) {
    return '$date kl. $startClock';
  }
  final endClock = _clock(end);
  if (_sameDate(start, end)) {
    return '$date kl. $startClock-$endClock';
  }
  return '$date kl. $startClock';
}

String? _formatClassroomDateTime(String? value) {
  final dateTime = _parseLocalDateTime(value);
  if (dateTime == null) return null;
  return '${dateTime.day} ${_monthName(dateTime.month)} '
      '${dateTime.year} kl. ${_clock(dateTime)}';
}

DateTime? _parseLocalDateTime(String? value) {
  final trimmed = value?.trim();
  if (trimmed == null || trimmed.isEmpty) return null;
  return DateTime.tryParse(trimmed)?.toLocal();
}

bool _sameDate(DateTime left, DateTime right) {
  return left.year == right.year &&
      left.month == right.month &&
      left.day == right.day;
}

String _clock(DateTime value) {
  return '${_twoDigits(value.hour)}:${_twoDigits(value.minute)}';
}

String _twoDigits(int value) => value.toString().padLeft(2, '0');

String _monthName(int month) {
  return switch (month) {
    1 => 'januari',
    2 => 'februari',
    3 => 'mars',
    4 => 'april',
    5 => 'maj',
    6 => 'juni',
    7 => 'juli',
    8 => 'augusti',
    9 => 'september',
    10 => 'oktober',
    11 => 'november',
    _ => 'december',
  };
}

class _ConversationExperience extends ConsumerStatefulWidget {
  const _ConversationExperience({
    required this.classroomId,
    required this.entrySummary,
  });

  final String classroomId;
  final ClassroomConversationSummary entrySummary;

  @override
  ConsumerState<_ConversationExperience> createState() =>
      _ConversationExperienceState();
}

class _ConversationExperienceState
    extends ConsumerState<_ConversationExperience> {
  final TextEditingController _controller = TextEditingController();
  ClassroomConversationProjection? _projectionOverride;
  bool _posting = false;
  bool _markingRead = false;
  String? _actionError;

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  Future<void> _postMessage() async {
    final body = _controller.text.trim();
    if (body.isEmpty || _posting) return;
    setState(() {
      _posting = true;
      _actionError = null;
    });
    final messenger = ScaffoldMessenger.of(context);
    try {
      final projection = await ref
          .read(classroomEntryViewRepositoryProvider)
          .postConversationMessage(widget.classroomId, messageBody: body);
      if (!mounted) return;
      _controller.clear();
      setState(() {
        _projectionOverride = projection;
        _posting = false;
      });
      ref.invalidate(classroomConversationProvider(widget.classroomId));
      messenger.showSnackBar(
        const SnackBar(content: Text('Reflektion delad.')),
      );
    } catch (error) {
      if (!mounted) return;
      final upgrade = _isMembershipUpgradeRefusal(error);
      setState(() {
        _posting = false;
        _actionError = upgrade ? null : 'Reflektionen kunde inte delas just nu.';
      });
      if (upgrade) {
        await _showMembershipUpgrade(context,
          'Ett betalt medlemskap låter dig skriva i klassrummets permanenta samtal. '
          'Du kan fortfarande läsa samtalet och skriva i livechatten i den lektion du deltar i.');
      }
    }
  }

  Future<void> _markRead() async {
    if (_markingRead) return;
    setState(() {
      _markingRead = true;
      _actionError = null;
    });
    try {
      final projection = await ref
          .read(classroomEntryViewRepositoryProvider)
          .markConversationRead(widget.classroomId);
      if (!mounted) return;
      setState(() {
        _projectionOverride = projection;
        _markingRead = false;
      });
      ref.invalidate(classroomConversationProvider(widget.classroomId));
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _markingRead = false;
        _actionError = 'Samtalets lässtatus kunde inte uppdateras just nu.';
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final conversationAsync = ref.watch(
      classroomConversationProvider(widget.classroomId),
    );
    final projection = _projectionOverride ?? conversationAsync.valueOrNull;
    if (projection == null) {
      return conversationAsync.when(
        data: (projection) => _ConversationSurface(
          projection: projection,
          controller: _controller,
          posting: _posting,
          markingRead: _markingRead,
          actionError: _actionError,
          onPost: _postMessage,
          onMarkRead: _markRead,
        ),
        loading: () => _ConversationLoadingState(summary: widget.entrySummary),
        error: (error, stackTrace) => _ConversationLoadError(
          onRetry: () {
            setState(() {
              _projectionOverride = null;
              _actionError = null;
            });
            ref.invalidate(classroomConversationProvider(widget.classroomId));
          },
        ),
      );
    }

    return _ConversationSurface(
      projection: projection,
      controller: _controller,
      posting: _posting,
      markingRead: _markingRead,
      actionError: _actionError,
      onPost: _postMessage,
      onMarkRead: _markRead,
    );
  }
}

class _ConversationSurface extends StatelessWidget {
  const _ConversationSurface({
    required this.projection,
    required this.controller,
    required this.posting,
    required this.markingRead,
    required this.actionError,
    required this.onPost,
    required this.onMarkRead,
  });

  final ClassroomConversationProjection projection;
  final TextEditingController controller;
  final bool posting;
  final bool markingRead;
  final String? actionError;
  final VoidCallback onPost;
  final VoidCallback onMarkRead;

  @override
  Widget build(BuildContext context) {
    final messages = projection.messages;
    return Column(
      key: _classroomConversationKey,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _ConversationReadStatePanel(
          summary: projection.summary,
          markingRead: markingRead,
          onMarkRead: onMarkRead,
        ),
        const SizedBox(height: 16),
        ClassroomConversationMessageWindow(
          key: const ValueKey<String>('conversation-message-window'),
          child: messages.isEmpty
              ? const _ConversationEmptyState()
              : _ConversationTimeline(messages: messages),
        ),
        const SizedBox(height: 18),
        _ConversationComposer(
          controller: controller,
          posting: posting,
          actionError: actionError,
          onPost: onPost,
        ),
      ],
    );
  }
}

class _ConversationLoadingState extends StatelessWidget {
  const _ConversationLoadingState({required this.summary});

  final ClassroomConversationSummary summary;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      container: true,
      liveRegion: true,
      label: 'Samtalet hämtas',
      child: Row(
        key: _classroomConversationKey,
        children: [
          const SizedBox(
            width: 18,
            height: 18,
            child: CircularProgressIndicator(strokeWidth: 2),
          ),
          const SizedBox(width: 11),
          Expanded(
            child: Text(
              summary.state == 'empty'
                  ? 'Samtalet hämtas lugnt.'
                  : _conversationUnreadLabel(summary.unreadCount),
            ),
          ),
        ],
      ),
    );
  }
}

class _ConversationLoadError extends StatelessWidget {
  const _ConversationLoadError({required this.onRetry});

  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      container: true,
      liveRegion: true,
      label: 'Samtalet kunde inte visas just nu',
      child: Column(
        key: _classroomConversationKey,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Text('Samtalet kunde inte visas just nu.'),
          const SizedBox(height: 4),
          const Text('Klassrummet finns kvar. Försök igen när du vill.'),
          const SizedBox(height: 8),
          TextButton.icon(
            key: const ValueKey<String>('conversation-retry-button'),
            onPressed: onRetry,
            icon: const Icon(Icons.refresh_rounded),
            label: const Text('Försök igen'),
          ),
        ],
      ),
    );
  }
}

class _ConversationReadStatePanel extends StatelessWidget {
  const _ConversationReadStatePanel({
    required this.summary,
    required this.markingRead,
    required this.onMarkRead,
  });

  final ClassroomConversationProjectionSummary summary;
  final bool markingRead;
  final VoidCallback onMarkRead;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final unread = summary.unreadCount;
    if (unread <= 0) {
      return const _ConversationMetaLabels(
        labels: ['Samtalet är läst', 'Reflekterande rum'],
      );
    }
    return LayoutBuilder(
      builder: (context, constraints) {
        final compact = constraints.maxWidth < 360;
        final status = Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(
              Icons.mark_chat_unread_outlined,
              color: theme.colorScheme.tertiary,
              size: 21,
            ),
            const SizedBox(width: 10),
            Expanded(
              child: Text(
                _conversationUnreadLabel(unread),
                style: theme.textTheme.bodyMedium?.copyWith(
                  fontWeight: FontWeight.w800,
                ),
              ),
            ),
          ],
        );
        final action = TextButton(
          key: const ValueKey<String>('conversation-mark-read'),
          onPressed: markingRead ? null : onMarkRead,
          child: Text(markingRead ? 'Uppdaterar...' : 'Markera läst'),
        );
        if (compact) {
          return Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              status,
              const SizedBox(height: 8),
              Align(alignment: Alignment.centerLeft, child: action),
            ],
          );
        }
        return Row(
          children: [
            Expanded(child: status),
            const SizedBox(width: 10),
            action,
          ],
        );
      },
    );
  }
}

class _ConversationTimeline extends StatelessWidget {
  const _ConversationTimeline({required this.messages});

  final List<ClassroomConversationMessage> messages;

  @override
  Widget build(BuildContext context) {
    return ClassroomConversationMessageList(
      key: _conversationTimelineKey,
      spacing: _roomItemGap,
      children: [
        for (final message in messages)
          _ConversationMessageCard(message: message),
      ],
    );
  }
}

class _ConversationMessageCard extends StatelessWidget {
  const _ConversationMessageCard({required this.message});

  final ClassroomConversationMessage message;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final body = _conversationMessageBody(message);
    final created = _formatClassroomDateTime(message.createdAt);
    final visibilityLabel = _conversationVisibilityLabel(message);
    final displayName = message.authorDisplayName;
    final metaLabels = <String>[
      if (displayName == null) _conversationAuthorLabel(message),
      if (visibilityLabel != null) visibilityLabel,
      if (created != null) created,
    ];
    final bodyText = Text(
      body,
      style: theme.textTheme.bodyMedium?.copyWith(
        height: 1.42,
        color: message.messageBody == null
            ? theme.colorScheme.onSurface.withValues(alpha: 0.66)
            : null,
        fontStyle: message.messageBody == null ? FontStyle.italic : null,
      ),
    );
    if (displayName == null) {
      return Padding(
        key: ValueKey<String>('conversation-message-${message.messageId}'),
        padding: const EdgeInsets.symmetric(vertical: 2),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            _ConversationMetaLabels(labels: metaLabels),
            const SizedBox(height: 10),
            bodyText,
          ],
        ),
      );
    }
    return Padding(
      key: ValueKey<String>('conversation-message-${message.messageId}'),
      padding: const EdgeInsets.symmetric(vertical: 2),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          ProfileWindowTrigger.maybe(
            userId: message.authorState == 'active'
                ? message.authorSubjectId
                : null,
            semanticLabel: displayName,
            child: AppAvatar(
              key: ValueKey<String>(
                'conversation-message-avatar-${message.messageId}',
              ),
              url: message.authorAvatarUrl,
              size: 30,
            ),
          ),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  displayName,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: theme.textTheme.labelMedium?.copyWith(
                    fontWeight: FontWeight.w800,
                    color: theme.colorScheme.onSurface.withValues(alpha: 0.78),
                  ),
                ),
                if (metaLabels.isNotEmpty) ...[
                  const SizedBox(height: 3),
                  _ConversationMetaLabels(labels: metaLabels),
                ],
                const SizedBox(height: 7),
                bodyText,
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _ConversationEmptyState extends StatelessWidget {
  const _ConversationEmptyState();

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Icon(Icons.forum_outlined, color: theme.colorScheme.tertiary),
        const SizedBox(width: 11),
        const Expanded(
          child: Text(
            'Samtalet är stilla just nu. När någon delar en reflektion '
            'visas den här.',
          ),
        ),
      ],
    );
  }
}

class _ConversationComposer extends StatelessWidget {
  const _ConversationComposer({
    required this.controller,
    required this.posting,
    required this.actionError,
    required this.onPost,
  });

  final TextEditingController controller;
  final bool posting;
  final String? actionError;
  final VoidCallback onPost;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Column(
      key: const ValueKey<String>('conversation-composer'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Semantics(
          label: 'Dela en reflektion',
          textField: true,
          child: TextField(
            key: const ValueKey<String>('conversation-message-input'),
            controller: controller,
            minLines: 2,
            maxLines: 5,
            maxLength: 4000,
            textInputAction: TextInputAction.newline,
            decoration: InputDecoration(
              hintText: 'Skriv något du vill bära in i samtalet...',
              counterText: '',
              border: const OutlineInputBorder(),
              filled: true,
              fillColor: Colors.white.withValues(alpha: 0.92),
            ),
          ),
        ),
        if (actionError != null) ...[
          const SizedBox(height: 6),
          Text(
            actionError!,
            style: theme.textTheme.bodySmall?.copyWith(
              color: theme.colorScheme.error,
            ),
          ),
        ],
        const SizedBox(height: 9),
        Align(
          alignment: Alignment.centerRight,
          child: TextButton.icon(
            key: const ValueKey<String>('conversation-post-button'),
            onPressed: posting ? null : onPost,
            icon: posting
                ? const SizedBox(
                    width: 16,
                    height: 16,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  )
                : const Icon(Icons.send_outlined, size: 18),
            label: Text(posting ? 'Delar...' : 'Dela reflektion'),
          ),
        ),
      ],
    );
  }
}

class _ConversationMetaLabels extends StatelessWidget {
  const _ConversationMetaLabels({required this.labels});

  final List<String> labels;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      container: true,
      label: labels.join(', '),
      child: Wrap(
        spacing: 9,
        runSpacing: 5,
        children: [
          for (final label in labels) _ConversationMetaLabel(label: label),
        ],
      ),
    );
  }
}

class _ConversationMetaLabel extends StatelessWidget {
  const _ConversationMetaLabel({required this.label});

  final String label;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Text(
      label,
      maxLines: 1,
      overflow: TextOverflow.ellipsis,
      style: theme.textTheme.labelSmall?.copyWith(
        color: theme.colorScheme.onSurface.withValues(alpha: 0.68),
        fontWeight: FontWeight.w800,
        letterSpacing: 0,
      ),
    );
  }
}

String _conversationUnreadLabel(int count) {
  if (count <= 0) return 'Inga nya reflektioner';
  if (count == 1) return '1 ny reflektion';
  return '$count nya reflektioner';
}

String _conversationAuthorLabel(ClassroomConversationMessage message) {
  if (message.visibility == 'teacher_only') return 'Lärarvy';
  if (message.authorState == 'tombstoned' || message.authorSubjectId == null) {
    return 'Tidigare deltagare';
  }
  return 'Deltagare';
}

String _conversationMessageBody(ClassroomConversationMessage message) {
  final body = message.messageBody?.trim();
  if (body != null && body.isNotEmpty) return body;
  if (message.visibility == 'deleted') {
    return 'En reflektion har tagits bort.';
  }
  return 'En reflektion visas inte längre.';
}

String? _conversationVisibilityLabel(ClassroomConversationMessage message) {
  if (message.visibility == 'teacher_only') return 'Visas i lärarvyn';
  if (message.visibility == 'redacted') return 'Visas inte längre';
  if (message.visibility == 'deleted') return 'Borttagen';
  return null;
}

class _CourseMaterialLibrary extends ConsumerWidget {
  const _CourseMaterialLibrary({required this.material});

  final ClassroomCourseMaterial material;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final teacherItems = material.items;
    const lessonItems = <ClassroomCourseMaterialItem>[];
    return Column(
      key: _classroomCourseMaterialKey,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _CourseMaterialSubsection(
          key: _courseMaterialTeacherSectionKey,
          title: 'Material från din lärare',
          child: teacherItems.isEmpty
              ? const _CourseMaterialTeacherEmptyState()
              : _CourseMaterialGroupedList(
                  items: teacherItems,
                  showUnread: true,
                  onDownload: (item) => _downloadEndpoint(
                    context,
                    ref,
                    endpoint: item.downloadEndpoint,
                    suggestedName: _courseMaterialSuggestedName(item),
                  ),
                ),
        ),
        if (lessonItems.isNotEmpty) ...[
          const SizedBox(height: 20),
          _CourseMaterialSubsection(
            key: _courseMaterialLessonSectionKey,
            title: 'Material från dina upplåsta lektioner',
            child: _CourseMaterialGroupedList(
              items: lessonItems,
              showUnread: false,
              onDownload: (item) => _downloadEndpoint(
                context,
                ref,
                endpoint: item.downloadEndpoint,
                suggestedName: _courseMaterialSuggestedName(item),
              ),
            ),
          ),
        ],
      ],
    );
  }
}

class _CourseMaterialSubsection extends StatelessWidget {
  const _CourseMaterialSubsection({
    super.key,
    required this.title,
    required this.child,
  });

  final String title;
  final Widget child;

  @override
  Widget build(BuildContext context) {
    return Semantics(container: true, label: title, child: child);
  }
}

class _CourseMaterialGroupedList extends StatelessWidget {
  const _CourseMaterialGroupedList({
    required this.items,
    required this.showUnread,
    required this.onDownload,
  });

  final List<ClassroomCourseMaterialItem> items;
  final bool showUnread;
  final ValueChanged<ClassroomCourseMaterialItem> onDownload;

  @override
  Widget build(BuildContext context) {
    final groups = _courseMaterialGroups(items);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        for (final group in groups) ...[
          if (group.label != null) ...[
            Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: _RoomPill(label: group.label!),
            ),
          ],
          for (final item in group.items)
            Padding(
              padding: const EdgeInsets.only(bottom: _roomItemGap),
              child: _CourseMaterialItemRow(
                item: item,
                showUnread: showUnread,
                onDownload: () => onDownload(item),
              ),
            ),
        ],
      ],
    );
  }
}

class _CourseMaterialItemRow extends StatelessWidget {
  const _CourseMaterialItemRow({
    required this.item,
    required this.showUnread,
    required this.onDownload,
  });

  final ClassroomCourseMaterialItem item;
  final bool showUnread;
  final VoidCallback onDownload;

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final inline = constraints.maxWidth >= 540;
        final content = _CourseMaterialItemContent(
          item: item,
          showUnread: showUnread,
        );
        final action = _CourseMaterialDownloadButton(
          materialId: item.materialId,
          onDownload: onDownload,
        );

        if (inline) {
          return Row(
            crossAxisAlignment: CrossAxisAlignment.center,
            children: [
              Expanded(child: content),
              const SizedBox(width: 14),
              action,
            ],
          );
        }

        return Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            content,
            const SizedBox(height: 10),
            Align(alignment: Alignment.centerLeft, child: action),
          ],
        );
      },
    );
  }
}

class _CourseMaterialItemContent extends StatelessWidget {
  const _CourseMaterialItemContent({
    required this.item,
    required this.showUnread,
  });

  final ClassroomCourseMaterialItem item;
  final bool showUnread;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final accent = theme.colorScheme.secondary;
    final description = item.description?.trim();
    final publishedLabel = _formatClassroomDateTime(item.publishedAt);
    final unread = showUnread && item.unread;

    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _CourseMaterialIcon(mediaType: item.mediaType, accent: accent),
        const SizedBox(width: 12),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Expanded(
                    child: Text(
                      item.title,
                      style: theme.textTheme.titleSmall?.copyWith(
                        fontWeight: FontWeight.w900,
                        height: 1.18,
                      ),
                    ),
                  ),
                  if (unread) ...[
                    const SizedBox(width: 8),
                    _CourseMaterialUnreadDot(materialId: item.materialId),
                  ],
                ],
              ),
              if (description != null && description.isNotEmpty) ...[
                const SizedBox(height: 5),
                Text(
                  description,
                  style: theme.textTheme.bodySmall?.copyWith(
                    height: 1.35,
                    color: theme.colorScheme.onSurface.withValues(alpha: 0.72),
                  ),
                ),
              ],
              const SizedBox(height: 9),
              Wrap(
                spacing: 7,
                runSpacing: 7,
                children: [
                  _RoomPill(label: _courseMaterialMediaLabel(item.mediaType)),
                  _RoomPill(label: 'Version ${item.effectiveVersion}'),
                  if (publishedLabel != null)
                    _RoomPill(label: 'Uppdaterad $publishedLabel'),
                  if (unread) const _RoomPill(label: 'Nytt'),
                ],
              ),
            ],
          ),
        ),
      ],
    );
  }
}

class _CourseMaterialIcon extends StatelessWidget {
  const _CourseMaterialIcon({required this.mediaType, required this.accent});

  final String mediaType;
  final Color accent;

  @override
  Widget build(BuildContext context) {
    return DecoratedBox(
      decoration: BoxDecoration(
        color: accent.withValues(alpha: 0.08),
        borderRadius: BorderRadius.circular(13),
        border: Border.all(color: accent.withValues(alpha: 0.10)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(10),
        child: Icon(_courseMaterialIcon(mediaType), color: accent, size: 22),
      ),
    );
  }
}

class _CourseMaterialUnreadDot extends StatelessWidget {
  const _CourseMaterialUnreadDot({required this.materialId});

  final String materialId;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Semantics(
      label: 'Nytt kursmaterial',
      child: DecoratedBox(
        key: ValueKey<String>('course-material-unread-$materialId'),
        decoration: BoxDecoration(
          color: theme.colorScheme.primary,
          shape: BoxShape.circle,
        ),
        child: const SizedBox(width: 9, height: 9),
      ),
    );
  }
}

class _CourseMaterialDownloadButton extends StatelessWidget {
  const _CourseMaterialDownloadButton({
    required this.materialId,
    required this.onDownload,
  });

  final String materialId;
  final VoidCallback onDownload;

  @override
  Widget build(BuildContext context) {
    return TextButton.icon(
      key: ValueKey<String>('course-material-download-$materialId'),
      onPressed: onDownload,
      icon: const Icon(Icons.download_rounded, size: 18),
      label: const Text('Ladda ner'),
    );
  }
}

class _CourseMaterialTeacherEmptyState extends StatelessWidget {
  const _CourseMaterialTeacherEmptyState();

  @override
  Widget build(BuildContext context) {
    return const _CourseMaterialEmptyText(
      title: 'Inget material från läraren ännu.',
    );
  }
}

class _CourseMaterialEmptyText extends StatelessWidget {
  const _CourseMaterialEmptyText({required this.title});

  final String title;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final muted = theme.colorScheme.onSurface.withValues(alpha: 0.66);
    return Padding(
      padding: const EdgeInsets.only(bottom: 2),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(Icons.library_books_outlined, color: muted, size: 22),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  title,
                  style: theme.textTheme.bodyMedium?.copyWith(
                    fontWeight: FontWeight.w800,
                    height: 1.25,
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _CourseMaterialGroup {
  const _CourseMaterialGroup({required this.label, required this.items});

  final String? label;
  final List<ClassroomCourseMaterialItem> items;
}

List<_CourseMaterialGroup> _courseMaterialGroups(
  List<ClassroomCourseMaterialItem> items,
) {
  final groups = <_CourseMaterialGroup>[];
  for (final item in items) {
    final label = item.groupLabel?.trim();
    final normalizedLabel = label == null || label.isEmpty ? null : label;
    if (groups.isEmpty || groups.last.label != normalizedLabel) {
      groups.add(
        _CourseMaterialGroup(
          label: normalizedLabel,
          items: <ClassroomCourseMaterialItem>[item],
        ),
      );
    } else {
      groups.last.items.add(item);
    }
  }
  return groups;
}

IconData _courseMaterialIcon(String mediaType) {
  return switch (mediaType.trim().toLowerCase()) {
    'audio' => Icons.graphic_eq_rounded,
    'image' => Icons.image_outlined,
    'video' => Icons.play_circle_outline_rounded,
    'document' => Icons.description_outlined,
    _ => Icons.insert_drive_file_outlined,
  };
}

String _courseMaterialMediaLabel(String mediaType) {
  return switch (mediaType.trim().toLowerCase()) {
    'audio' => 'Ljud',
    'image' => 'Bild',
    'video' => 'Video',
    'document' => 'Dokument',
    _ => 'Material',
  };
}

String _courseMaterialSuggestedName(ClassroomCourseMaterialItem item) {
  final title = item.title.trim();
  if (title.isNotEmpty) return title;
  return 'course-material-${item.materialId}';
}

class _ReplayMemory extends ConsumerStatefulWidget {
  const _ReplayMemory({required this.classroomId, required this.replay});

  final String classroomId;
  final ClassroomReplay replay;

  @override
  ConsumerState<_ReplayMemory> createState() => _ReplayMemoryState();
}

class _ReplayMemoryState extends ConsumerState<_ReplayMemory> {
  late String _snapshotKey;
  String? _openingReplayId;

  Future<void> _open(ClassroomReplayItem item) async {
    if (_openingReplayId != null) return;
    final classroomId = widget.classroomId;
    setState(() => _openingReplayId = item.replayId);
    try {
      await _openReplay(
        context,
        ref,
        classroomId: classroomId,
        item: item,
        isCurrent: () =>
            mounted &&
            widget.classroomId == classroomId &&
            (ModalRoute.of(context)?.isCurrent ?? true),
      );
    } finally {
      if (mounted) setState(() => _openingReplayId = null);
    }
  }

  @override
  void initState() {
    super.initState();
    _snapshotKey = _learnerReplayTransitionSnapshotKey(widget.replay);
    _observe(widget.replay);
  }

  @override
  void didUpdateWidget(covariant _ReplayMemory oldWidget) {
    super.didUpdateWidget(oldWidget);
    final nextKey = _learnerReplayTransitionSnapshotKey(widget.replay);
    if (nextKey != _snapshotKey) {
      _snapshotKey = nextKey;
      _observe(widget.replay);
    }
  }

  void _observe(ClassroomReplay replay) {
    final eventName = _learnerReplayTransitionEventName(replay.state);
    for (final name in <String>[
      'learner_replay_transition_started',
      eventName,
    ]) {
      AveliObservability.emit(
        eventName: name,
        category: ObservabilityCategory.media,
        phase: 'live_classroom_replay_transition',
        owner: 'learner_replay_transition',
        outcome: 'success',
        data: <String, Object?>{
          'audience': 'learner',
          'replay_state': replay.state,
          'replay_visibility': replay.visibility,
          'reason_code': replay.reasonCode,
          'item_count': replay.items.length,
          'pending_count': replay.pendingCount,
          'provider_visible': false,
          'storage_visible': false,
          'recording_artifact_visible': false,
          'media_promotion_visible': false,
          'replay_publication_mutation': false,
        },
      );
    }
  }

  @override
  Widget build(BuildContext context) {
    final replay = widget.replay;
    if (replay.state == 'published' && replay.items.isNotEmpty) {
      return Column(
        key: _classroomReplayKey,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          for (final item in replay.items)
            Padding(
              padding: const EdgeInsets.only(bottom: 9),
              child: _ReplayItemRow(
                item: item,
                opening: _openingReplayId == item.replayId,
                onOpen: _openingReplayId == null ? () => _open(item) : null,
              ),
            ),
          if (replay.pendingCount > 0)
            Padding(
              padding: const EdgeInsets.only(top: 5),
              child: _ReplayStateCard(
                icon: Icons.hourglass_top_rounded,
                title: 'Återblicken förbereds',
                body:
                    'Klassrummet minns fler delar av lektionen och visar dem '
                    'här när de är redo.',
              ),
            ),
        ],
      );
    }

    final presentation = _ReplayStatePresentation.from(replay);
    return _ReplayStateCard(
      key: _classroomReplayKey,
      icon: presentation.icon,
      title: presentation.title,
      body: presentation.body,
    );
  }
}

class _ReplayItemRow extends StatelessWidget {
  const _ReplayItemRow({
    required this.item,
    required this.onOpen,
    required this.opening,
  });

  final ClassroomReplayItem item;
  final VoidCallback? onOpen;
  final bool opening;

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final inline = constraints.maxWidth >= 520;
        final content = _ReplayItemContent(item: item);
        final action = _ReplayOpenButton(
          replayId: item.replayId,
          onOpen: onOpen,
          opening: opening,
        );

        if (inline) {
          return Row(
            crossAxisAlignment: CrossAxisAlignment.center,
            children: [
              Expanded(child: content),
              const SizedBox(width: 14),
              action,
            ],
          );
        }

        return Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            content,
            const SizedBox(height: 10),
            Align(alignment: Alignment.centerLeft, child: action),
          ],
        );
      },
    );
  }
}

class _ReplayItemContent extends StatelessWidget {
  const _ReplayItemContent({required this.item});

  final ClassroomReplayItem item;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final accent = theme.colorScheme.tertiary;
    final description = item.description?.trim();
    final publishedLabel = _formatClassroomDateTime(item.publishedAt);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            _ReplayIcon(mediaType: item.mediaType, accent: accent),
            const SizedBox(width: 12),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    item.title,
                    style: theme.textTheme.titleSmall?.copyWith(
                      fontWeight: FontWeight.w900,
                      height: 1.18,
                    ),
                  ),
                  if (description != null && description.isNotEmpty) ...[
                    const SizedBox(height: 5),
                    Text(
                      description,
                      style: theme.textTheme.bodySmall?.copyWith(
                        height: 1.35,
                        color: theme.colorScheme.onSurface.withValues(
                          alpha: 0.72,
                        ),
                      ),
                    ),
                  ],
                  if (publishedLabel != null) ...[
                    const SizedBox(height: 9),
                    _RoomPill(label: 'Inspelad $publishedLabel'),
                  ],
                ],
              ),
            ),
          ],
        ),
      ],
    );
  }
}

class _ReplayIcon extends StatelessWidget {
  const _ReplayIcon({required this.mediaType, required this.accent});

  final String mediaType;
  final Color accent;

  @override
  Widget build(BuildContext context) {
    return ExcludeSemantics(
      child: Container(
        padding: const EdgeInsets.all(10),
        decoration: BoxDecoration(
          color: accent.withValues(alpha: 0.08),
          borderRadius: BorderRadius.circular(13),
          border: Border.all(color: accent.withValues(alpha: 0.10)),
        ),
        child: Icon(_replayIcon(mediaType), color: accent, size: 22),
      ),
    );
  }
}

class _ReplayOpenButton extends StatelessWidget {
  const _ReplayOpenButton({
    required this.replayId,
    required this.onOpen,
    required this.opening,
  });

  final String replayId;
  final VoidCallback? onOpen;
  final bool opening;

  @override
  Widget build(BuildContext context) {
    return TextButton.icon(
      key: ValueKey<String>('replay-open-$replayId'),
      onPressed: onOpen,
      icon: const Icon(Icons.play_circle_outline_rounded, size: 18),
      label: Text(opening ? 'Öppnar…' : 'Öppna'),
    );
  }
}

class _ReplayStateCard extends StatelessWidget {
  const _ReplayStateCard({
    super.key,
    required this.icon,
    required this.title,
    required this.body,
  });

  final IconData icon;
  final String title;
  final String body;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final muted = theme.colorScheme.onSurface.withValues(alpha: 0.66);
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 2),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(icon, color: muted, size: 26),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  title,
                  style: theme.textTheme.titleSmall?.copyWith(
                    fontWeight: FontWeight.w800,
                    height: 1.18,
                  ),
                ),
                const SizedBox(height: 5),
                Text(
                  body,
                  style: theme.textTheme.bodySmall?.copyWith(
                    height: 1.42,
                    color: muted,
                  ),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _ReplayStatePresentation {
  const _ReplayStatePresentation({
    required this.icon,
    required this.title,
    required this.body,
  });

  factory _ReplayStatePresentation.from(ClassroomReplay replay) {
    switch (replay.state.trim()) {
      case 'pending':
        return _ReplayStatePresentation(
          icon: Icons.hourglass_top_rounded,
          title: 'Återblicken förbereds',
          body:
              'Klassrummet minns lektionen. Återblicken visas här när den är redo.',
        );
      case 'processing':
        return const _ReplayStatePresentation(
          icon: Icons.hourglass_empty_rounded,
          title: 'Återblicken förbereds',
          body: 'Klassrummets minne görs klart och visas här när det är redo.',
        );
      case 'hidden':
        return const _ReplayStatePresentation(
          icon: Icons.visibility_off_outlined,
          title: 'Återblicken visas inte just nu',
          body: 'Klassrummet visar återblicken här när den blir synlig igen.',
        );
      case 'archived':
        return const _ReplayStatePresentation(
          icon: Icons.inventory_2_outlined,
          title: 'Återblicken finns inte i klassrummet',
          body: 'Den här återblicken finns inte i den aktiva klassrumsvyn.',
        );
      case 'removed':
        return const _ReplayStatePresentation(
          icon: Icons.block_outlined,
          title: 'Återblicken är inte längre tillgänglig',
          body: 'Klassrummet har ingen återblick att visa för den lektionen.',
        );
      case 'published':
        return const _ReplayStatePresentation(
          icon: Icons.play_circle_outline_rounded,
          title: 'Återblicken finns här',
          body: 'Klassrummet visar återblicken här när den är synlig.',
        );
      case 'unavailable':
      default:
        return const _ReplayStatePresentation(
          icon: Icons.history_rounded,
          title: 'Återblicken är inte tillgänglig ännu',
          body:
              'När klassrummet har en återblick från lektionen visas den här.',
        );
    }
  }

  final IconData icon;
  final String title;
  final String body;
}

String _learnerReplayTransitionSnapshotKey(ClassroomReplay replay) {
  return [
    replay.state,
    replay.visibility,
    replay.reasonCode,
    replay.items.length,
    replay.pendingCount,
  ].join('|');
}

String _learnerReplayTransitionEventName(String state) {
  return switch (state.trim()) {
    'published' => 'learner_replay_available',
    'pending' || 'processing' => 'learner_replay_pending',
    _ => 'learner_replay_unavailable',
  };
}

IconData _replayIcon(String mediaType) {
  return switch (mediaType.trim().toLowerCase()) {
    'audio' => Icons.graphic_eq_rounded,
    'image' => Icons.image_outlined,
    'video' => Icons.videocam_outlined,
    'document' => Icons.description_outlined,
    _ => Icons.history_rounded,
  };
}

class _ClassroomError extends StatelessWidget {
  const _ClassroomError({required this.onRetry});

  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    return _ClassroomScrollFrame(
      children: [
        const _StaticRoomHeader(
          title: 'Klassrummet kunde inte laddas.',
          body: 'Rummet finns kvar. Försök igen eller återvänd hem.',
        ),
        const SizedBox(height: _roomGap),
        _RoomSection(
          title: 'Tillfälligt avbrott',
          subtitle: 'Du kan försöka igen när du vill.',
          child: Align(
            alignment: Alignment.centerLeft,
            child: TextButton.icon(
              onPressed: onRetry,
              icon: const Icon(Icons.refresh_rounded),
              label: const Text('Försök igen'),
            ),
          ),
        ),
      ],
    );
  }
}

class _ClassroomLoadingShell extends StatelessWidget {
  const _ClassroomLoadingShell();

  @override
  Widget build(BuildContext context) {
    return const _ClassroomScrollFrame(
      children: [
        _StaticRoomHeader(
          title: 'Klassrummet öppnas.',
          body: 'Vi hämtar kursfamiljens rum och visar det lugnt här.',
        ),
        SizedBox(height: _roomGap),
        _RoomSection(
          title: 'Rummet förbereds',
          subtitle: 'Innehållet visas när klassrummet är klart.',
          child: _LoadingRow(),
        ),
      ],
    );
  }
}

class _StaticRoomHeader extends StatelessWidget {
  const _StaticRoomHeader({required this.title, required this.body});

  final String title;
  final String body;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return GlassCard(
      key: _classroomHeaderKey,
      padding: const EdgeInsets.all(_roomSectionPadding),
      opacity: _roomGlassOpacity,
      borderRadius: BorderRadius.circular(_roomGlassRadius),
      borderColor: Colors.white.withValues(alpha: _roomGlassBorderAlpha),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            title,
            style: theme.textTheme.headlineSmall?.copyWith(
              fontWeight: FontWeight.w800,
              height: 1.08,
            ),
          ),
          const SizedBox(height: 8),
          Text(body, style: theme.textTheme.bodyMedium?.copyWith(height: 1.45)),
        ],
      ),
    );
  }
}

class _LoadingRow extends StatelessWidget {
  const _LoadingRow();

  @override
  Widget build(BuildContext context) {
    return const Row(
      children: [
        SizedBox(
          width: 20,
          height: 20,
          child: CircularProgressIndicator(strokeWidth: 2),
        ),
        SizedBox(width: 12),
        Expanded(child: Text('Laddar klassrummet...')),
      ],
    );
  }
}

class _RoomPill extends StatelessWidget {
  const _RoomPill({required this.label});

  final String label;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: _roomSoftFillAlpha),
        borderRadius: BorderRadius.circular(999),
        border: Border.all(
          color: theme.colorScheme.outline.withValues(
            alpha: _roomSoftBorderAlpha,
          ),
        ),
      ),
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
        child: Text(
          label,
          style: theme.textTheme.labelSmall?.copyWith(
            fontWeight: FontWeight.w800,
            letterSpacing: 0,
          ),
        ),
      ),
    );
  }
}

bool _classroomUsesLargeText(BuildContext context) {
  return MediaQuery.textScalerOf(context).scale(14) >= 22.4;
}

Future<void> _openReplay(
  BuildContext context,
  WidgetRef ref, {
  required String classroomId,
  required ClassroomReplayItem item,
  required bool Function() isCurrent,
}) async {
  final messenger = ScaffoldMessenger.of(context);
  final navigator = Navigator.of(context);
  try {
    if (!context.mounted || !isCurrent()) return;
    final repository = ref.read(classroomEntryViewRepositoryProvider);
    final projection = await repository.fetchReplayProjection(classroomId);
    if (!isCurrent()) return;
    final fresh = projection.items
        .where((candidate) => candidate.replayId == item.replayId)
        .toList();
    final token = fresh.isEmpty ? null : fresh.first.playbackToken;
    if (fresh.isEmpty || token == null || token.isEmpty) {
      messenger.showSnackBar(
        SnackBar(content: Text(_replayOpenFailureMessage(_replayProofMissing))),
      );
      return;
    }
    final playbackUri = repository.replayPlaybackUri(
      endpoint: fresh.first.playbackEndpoint,
      token: token,
    );
    final route = MaterialPageRoute<void>(
      builder: (_) =>
          _ReplayPlayerPage(title: fresh.first.title, playbackUri: playbackUri),
    );
    final popped = navigator.push<void>(route);
    messenger.showSnackBar(
      const SnackBar(content: Text('Återblicken öppnades.')),
    );
    await popped;
    await route.completed;
  } catch (error) {
    if (!isCurrent() || !messenger.mounted) return;
    messenger.showSnackBar(
      SnackBar(content: Text(_replayOpenFailureMessage(error))),
    );
  }
}

const Object _replayProofMissing = _ReplayProofMissing();

class _ReplayProofMissing {
  const _ReplayProofMissing();
}

class _ReplayPlayerPage extends StatefulWidget {
  const _ReplayPlayerPage({required this.title, required this.playbackUri});

  final String title;
  final Uri playbackUri;

  @override
  State<_ReplayPlayerPage> createState() => _ReplayPlayerPageState();
}

class _ReplayPlayerPageState extends State<_ReplayPlayerPage> {
  bool _exiting = false;
  late final _ambientClaim = MediaArbitrationClaimHandle(
    id: 'classroom-replay-page:${identityHashCode(this)}',
    domain: MediaPlaybackDomain.inlineMedia,
    owner: 'classroom_replay_page',
  );

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _ambientClaim.bind(context);
    _ambientClaim.setActive(
      !_exiting && (ModalRoute.of(context)?.isCurrent ?? true),
    );
  }

  @override
  void dispose() {
    _ambientClaim.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return PopScope<void>(
      onPopInvokedWithResult: (didPop, _) {
        if (!didPop) return;
        _ambientClaim.release();
        setState(() => _exiting = true);
      },
      child: ProviderScope(
        overrides: [
          ambientMediaShellRenderBuilderProvider.overrideWithValue(null),
        ],
        child: AppScaffold(
          title: widget.title,
          logoSize: 0,
          useBasePage: false,
          body: Center(
            child: !_exiting && (ModalRoute.of(context)?.isCurrent ?? true)
                ? replayPlayerSurfaceBuilder(widget.playbackUri, widget.title)
                : const SizedBox.shrink(),
          ),
        ),
      ),
    );
  }
}

typedef ReplayPlayerSurfaceBuilder = Widget Function(Uri playbackUri, String title);

ReplayPlayerSurfaceBuilder replayPlayerSurfaceBuilder = _productionReplayPlayerSurface;

Widget _productionReplayPlayerSurface(Uri playbackUri, String title) {
  return ReplayPlayerSurface(playbackUri: playbackUri, title: title);
}

@visibleForTesting
void overrideReplayPlayerSurfaceForTesting(ReplayPlayerSurfaceBuilder? builder) {
  replayPlayerSurfaceBuilder = builder ?? _productionReplayPlayerSurface;
}


String _replayOpenFailureMessage(Object error) {
  switch (_replayOpenFailureCode(error)) {
    case 'replay_proof_missing':
      return 'Återblicken kunde inte öppnas just nu – försök igen om en '
          'stund.';
    case 'replay_session_expired':
      return 'Du behöver logga in igen för att se återblicken.';
    case 'replay_not_available':
      return 'Återblicken är inte tillgänglig för dig just nu.';
    case 'replay_network_unreachable':
      return 'Återblicken kunde inte hämtas – kontrollera uppkopplingen och '
          'försök igen.';
    default:
      return 'Återblicken kunde inte öppnas.';
  }
}

String _replayOpenFailureCode(Object error) {
  if (error is _ReplayProofMissing) {
    return 'replay_proof_missing';
  }
  if (error is DioException) {
    final status = error.response?.statusCode;
    if (status == 401) return 'replay_session_expired';
    if (status == 403 || status == 404) return 'replay_not_available';
    if (error.response == null) return 'replay_network_unreachable';
    return 'replay_open_failed';
  }
  return 'replay_open_failed';
}

@visibleForTesting
String replayOpenFailureMessageForTesting(Object error) =>
    _replayOpenFailureMessage(error);

void _downloadEndpoint(
  BuildContext context,
  WidgetRef ref, {
  required String endpoint,
  String? suggestedName,
}) {
  unawaited(() async {
    final messenger = ScaffoldMessenger.of(context);
    try {
      await ref
          .read(authenticatedDownloadServiceProvider)
          .startDownload(endpoint, suggestedName: suggestedName);
      messenger.showSnackBar(
        const SnackBar(content: Text('Nedladdningen har startat.')),
      );
    } catch (error) {
      if (_isMembershipUpgradeRefusal(error) && context.mounted) {
        await _showMembershipUpgrade(context,
          'Ett betalt medlemskap låter dig ladda ned lärarens kursmaterial.');
        return;
      }
      messenger.showSnackBar(
        const SnackBar(content: Text('Kunde inte starta nedladdningen.')),
      );
    }
  }());
}

bool _isMembershipUpgradeRefusal(Object error) {
  if (error is! DioException || error.response?.statusCode != 403) return false;
  final data = error.response?.data;
  return data is Map && data['detail'] == 'membership_upgrade_required';
}

Future<void> _showMembershipUpgrade(BuildContext context, String benefit) async {
  await showDialog<void>(context: context, builder: (dialogContext) => Dialog(
    child: SingleChildScrollView(child: ConstrainedBox(
      constraints: const BoxConstraints(maxWidth: 480),
      child: MembershipUpgradeOffer(
        benefit: benefit,
        onViewMembership: () {
          Navigator.of(dialogContext).pop();
          unawaited(context.push(RoutePath.checkoutMembership));
        },
      ),
    )),
  ));
}
