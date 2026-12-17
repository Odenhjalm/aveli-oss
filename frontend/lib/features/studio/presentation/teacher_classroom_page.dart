import 'dart:async';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter/semantics.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:file_picker/file_picker.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_transport_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_teacher_publish_controller.dart';
import 'package:aveli/features/classrooms/presentation/live_classroom_reload_guard.dart';
import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/features/classrooms/application/classroom_entry_view_provider.dart';
import 'package:aveli/features/classrooms/application/classroom_state_delivery_controller.dart';
import 'package:aveli/features/classrooms/application/live_classroom_join_controller.dart';
import 'package:aveli/features/classrooms/application/live_conversation_socket_controller.dart';
import 'package:aveli/features/classrooms/data/classroom_entry_view_repository.dart';
import 'package:aveli/features/classrooms/data/live_classroom_transport_authority_repository.dart';
import 'package:aveli/features/classrooms/presentation/classroom_conversation_message_window.dart';
import 'package:aveli/features/classrooms/presentation/live_lesson_closure_window.dart';
import 'package:aveli/features/classrooms/presentation/live_classroom_connection_feedback.dart';
import 'package:aveli/features/classrooms/presentation/live_classroom_permission_recovery_panel.dart';
import 'package:aveli/features/classrooms/presentation/live_classroom_runtime_hosts.dart';
import 'package:aveli/features/classrooms/presentation/live_classroom_teacher_controls.dart';
import 'package:aveli/features/classrooms/presentation/live_classroom_video_effects_controls.dart';
import 'package:aveli/features/classrooms/presentation/live_classroom_video_surfaces.dart';
import 'package:aveli/features/classrooms/presentation/live_conversation_register.dart';
import 'package:aveli/features/studio/application/studio_providers.dart';
import 'package:aveli/features/studio/data/studio_models.dart';
import 'package:aveli/features/studio/data/studio_repository.dart';
import 'package:aveli/features/studio/presentation/teacher_live_device_preparation.dart';
import 'package:aveli/shared/theme/ui_consts.dart';
import 'package:aveli/shared/widgets/app_avatar.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/shared/widgets/background_layer.dart';
import 'package:aveli/shared/widgets/glass_card.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';
import 'package:aveli/shared/widgets/top_nav_action_buttons.dart';

const _reloadKnownLiveStates = {
  'scheduled',
  'preparing',
  'opening',
  'live',
  'ending',
  'ended',
  'cancelled',
  'unavailable',
};
const _teacherClassroomMaxWidth = 980.0;
const _teacherClassroomWideBreakpoint = 760.0;
const _teacherClassroomPanelBreakpoint = 720.0;
const _teacherClassroomSectionGap = 22.0;
const _teacherClassroomPrimaryGap = 26.0;
const _teacherClassroomShellKey = ValueKey<String>('teacher-classroom-shell');
const _teacherLiveSceneKey = ValueKey<String>('teacher-live-scene');
const _teacherTeachingPrimaryKey = ValueKey<String>(
  'teacher-teaching-hierarchy-primary',
);
const _teacherTeachingSecondaryKey = ValueKey<String>(
  'teacher-teaching-hierarchy-secondary',
);
const _teacherTeachingTertiaryKey = ValueKey<String>(
  'teacher-teaching-hierarchy-tertiary',
);
const _teacherPreparationMissingSummaryKey = ValueKey<String>(
  'teacher-preparation-missing-summary',
);
const _teacherWaitingRoomParticipantsKey = ValueKey<String>(
  'teacher-waiting-room-participants',
);
const _teacherWaitingRoomObserverKey = ValueKey<String>(
  'teacher-waiting-room-observer',
);
const _nextGatheringControlsKey = ValueKey<String>('next-gathering-controls');
const _nextGatheringTitleFieldKey = ValueKey<String>(
  'next-gathering-title-field',
);
const _nextGatheringDescriptionFieldKey = ValueKey<String>(
  'next-gathering-description-field',
);
const _nextGatheringStartFieldKey = ValueKey<String>(
  'next-gathering-start-field',
);
const _nextGatheringDurationFieldKey = ValueKey<String>(
  'next-gathering-duration-field',
);
const _nextGatheringCalendarButtonKey = ValueKey<String>(
  'next-gathering-calendar-button',
);
const _nextGatheringAudienceSectionKey = ValueKey<String>(
  'next-gathering-audience-section',
);
const _nextGatheringAudienceSummaryKey = ValueKey<String>(
  'next-gathering-audience-summary',
);
const _bookingCalendarModalKey = ValueKey<String>('booking-calendar-modal');
const _bookingCalendarConfirmKey = ValueKey<String>('booking-calendar-confirm');
const _bookingCalendarCancelKey = ValueKey<String>('booking-calendar-cancel');
const _audienceConfirmationDialogKey = ValueKey<String>(
  'gathering-audience-confirmation-dialog',
);
const _audienceConfirmationConfirmKey = ValueKey<String>(
  'gathering-audience-confirmation-confirm',
);
const _audienceConfirmationCancelKey = ValueKey<String>(
  'gathering-audience-confirmation-cancel',
);
const _audienceConfirmationDriftKey = ValueKey<String>(
  'gathering-audience-confirmation-drift',
);
const _bookingCalendarAdvisoryDialogKey = ValueKey<String>(
  'booking-calendar-advisory-dialog',
);
const _bookingCalendarAdvisoryContinueKey = ValueKey<String>(
  'booking-calendar-advisory-continue',
);
const _bookingCalendarAdvisoryCancelKey = ValueKey<String>(
  'booking-calendar-advisory-cancel',
);
const _bookingCalendarTimeFieldKey = ValueKey<String>(
  'booking-calendar-time-field',
);
const _bookingCalendarProjectionKey = ValueKey<String>(
  'booking-calendar-projection',
);
const _liveLifecycleControlsKey = ValueKey<String>('live-lifecycle-controls');
const _liveLifecyclePrimaryActionKey = ValueKey<String>(
  'live-lifecycle-primary-action',
);
const _liveClassroomTransitionOverlayKey = ValueKey<String>(
  'live-classroom-transition-overlay',
);
const _liveClassroomTransitionRecoveryKey = ValueKey<String>(
  'live-classroom-transition-recovery',
);
const _liveClassroomClosingOverlayKey = ValueKey<String>(
  'live-classroom-closing-overlay',
);
const _liveClassroomClosingRecoveryKey = ValueKey<String>(
  'live-classroom-closing-recovery',
);
const _teacherLiveJoinReadinessKey = ValueKey<String>(
  'teacher-live-join-readiness',
);
const _teacherLiveJoinReadinessActionKey = ValueKey<String>(
  'teacher-live-join-readiness-action',
);
const _teacherLiveJoinReloadActionKey = ValueKey<String>(
  'teacher-live-join-reload-action',
);
const _teacherSharedLiveWorkspaceKey = ValueKey<String>(
  'teacher-shared-live-workspace',
);
const _teacherSharedLiveTeacherVideoKey = ValueKey<String>(
  'teacher-shared-live-teacher-video',
);
const _teacherRecordingLiveEdgeKey = ValueKey<String>(
  'teacher-recording-live-edge',
);
const _teacherRecordingEndingEdgeKey = ValueKey<String>(
  'teacher-recording-ending-edge',
);
const _teacherSharedLivePrimaryColumnKey = ValueKey<String>(
  'teacher-shared-live-primary-column',
);
const _teacherSharedLiveSideRailKey = ValueKey<String>(
  'teacher-shared-live-side-rail',
);
const _teacherSharedLiveParticipantsKey = ValueKey<String>(
  'teacher-shared-live-participants',
);
const _teacherSharedLiveGatheringKey = ValueKey<String>(
  'teacher-shared-live-gathering',
);
const _teacherRoomOccupancyKey = ValueKey<String>(
  'teacher-shared-live-room-occupancy',
);
const _teacherSharedLiveEffectsDisclosureKey = ValueKey<String>(
  'teacher-shared-live-effects-disclosure',
);
const _teacherSharedLiveBoardDisclosureKey = ValueKey<String>(
  'teacher-shared-live-board-disclosure',
);
const _teacherSharedLiveMaterialDisclosureKey = ValueKey<String>(
  'teacher-shared-live-material-disclosure',
);
const _teacherSharedLiveConversationDisclosureKey = ValueKey<String>(
  'teacher-shared-live-conversation-disclosure',
);
const _teacherSharedLiveConversationRegisterKey = ValueKey<String>(
  'teacher-shared-live-conversation-register',
);
const _recordingControlsKey = ValueKey<String>('recording-controls');
const _recordingStatusFeedbackKey = ValueKey<String>(
  'recording-status-feedback',
);
const _courseMaterialControlsKey = ValueKey<String>('course-material-controls');
const _courseMaterialTitleFieldKey = ValueKey<String>(
  'course-material-title-field',
);
const _courseMaterialDescriptionFieldKey = ValueKey<String>(
  'course-material-description-field',
);
const _courseMaterialGroupFieldKey = ValueKey<String>(
  'course-material-group-field',
);
const _courseMaterialOrderFieldKey = ValueKey<String>(
  'course-material-order-field',
);
const _replayPublicationControlsKey = ValueKey<String>(
  'replay-publication-controls',
);
const _teacherReplayTransitionKey = ValueKey<String>(
  'teacher-replay-transition',
);
const _teacherReplayPreparationKey = ValueKey<String>(
  'teacher-replay-preparation',
);
const _teacherConversationControlsKey = ValueKey<String>(
  'teacher-conversation-controls',
);
const _teacherConversationPinnedKey = ValueKey<String>(
  'teacher-conversation-current-pinned',
);
const _teacherConversationTimelineKey = ValueKey<String>(
  'teacher-conversation-timeline',
);
const _teacherConversationComposerFieldKey = ValueKey<String>(
  'teacher-conversation-composer-field',
);
const _teacherNotificationControlsKey = ValueKey<String>(
  'teacher-notification-controls',
);
const _teacherNotificationMessageFieldKey = ValueKey<String>(
  'teacher-notification-message-field',
);
const _teacherBoardControlsKey = ValueKey<String>('teacher-board-controls');
const _teacherBoardCurrentKey = ValueKey<String>(
  'teacher-board-current-publication',
);
const _teacherBoardDraftKey = ValueKey<String>('teacher-board-draft-editor');
const _teacherBoardDraftFieldKey = ValueKey<String>(
  'teacher-board-draft-field',
);
const _teacherBoardRemoveButtonKey = ValueKey<String>(
  'teacher-board-remove-current-action',
);

class TeacherClassroomPage extends ConsumerStatefulWidget {
  const TeacherClassroomPage({super.key, required this.classroomId});

  final String classroomId;

  @override
  ConsumerState<TeacherClassroomPage> createState() =>
      _TeacherClassroomPageState();
}

class _TeacherClassroomPageState extends ConsumerState<TeacherClassroomPage>
    with WidgetsBindingObserver {
  final _reloadGuard = LiveClassroomReloadGuard();
  ClassroomEntryViewPayload? _reloadPayload;
  String? _reloadSessionKey;
  bool _foreground = true;

  Set<LiveClassroomReloadBlocker> _reloadBlockers() {
    if (!mounted ||
        !_foreground ||
        !(ModalRoute.of(context)?.isCurrent ?? false)) {
      return {LiveClassroomReloadBlocker.unknown};
    }
    final scope = ref.read(authSessionScopeProvider);
    final currentView = ref.read(
      classroomEntryViewProvider(widget.classroomId),
    );
    final payload = currentView.asData?.value;
    if (currentView.isLoading ||
        currentView.hasError ||
        !identical(payload, _reloadPayload)) {
      return {LiveClassroomReloadBlocker.unknown};
    }
    if (!scope.isAuthenticated ||
        scope.cacheKey != _reloadSessionKey ||
        payload == null ||
        payload.classroomId != widget.classroomId) {
      return {LiveClassroomReloadBlocker.unknown};
    }
    final result = <LiveClassroomReloadBlocker>{
      if (!_reloadKnownLiveStates.contains(payload.liveState.state.trim()))
        LiveClassroomReloadBlocker.unknown,
    };
    if (_teacherLiveLessonHasStarted(payload.liveState.state)) {
      result.add(LiveClassroomReloadBlocker.live);
    }
    final container = ProviderScope.containerOf(context, listen: false);
    final transport = liveClassroomTransportSessionProvider(widget.classroomId);
    if (container.exists(transport)) {
      final release = container.read(transport).controller.addListener((state) {
        if (state.hasActiveLifecycle) {
          result.add(LiveClassroomReloadBlocker.live);
        }
      });
      release();
    }
    final transportState = liveClassroomTransportControllerProvider(
      widget.classroomId,
    );
    if (container.exists(transportState) &&
        container.read(transportState).hasActiveLifecycle) {
      result.add(LiveClassroomReloadBlocker.live);
    }
    final publisher = liveClassroomTeacherPublishControllerProvider(
      widget.classroomId,
    );
    if (container.exists(publisher)) {
      final published = container.read(publisher);
      if (published.hasAnyPublication ||
          {
            LiveClassroomTeacherPublishPhase.publishing,
            LiveClassroomTeacherPublishPhase.republishing,
            LiveClassroomTeacherPublishPhase.unpublishing,
          }.contains(published.phase)) {
        result.add(LiveClassroomReloadBlocker.live);
      }
    }
    final gatheringId = payload.liveState.gatheringId;
    if (gatheringId != null) {
      final join = liveClassroomTeacherJoinControllerProvider((
        classroomId: widget.classroomId,
        gatheringId: gatheringId,
      ));
      if (container.exists(join)) {
        final phase = container.read(join).phase;
        if (phase == LiveClassroomJoinPhase.joining ||
            phase == LiveClassroomJoinPhase.joined) {
          result.add(LiveClassroomReloadBlocker.live);
        }
      }
    }
    return result;
  }

  ClassroomStateDeliveryController? _deliveryController;
  String? _lastAcceptedSignature;
  String? _pendingSignature;

  @override
  void initState() {
    super.initState();
    _reloadGuard.register(this, _reloadBlockers);
    WidgetsBinding.instance.addObserver(this);
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) _synchronizeDeliveryGates();
    });
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted) _synchronizeDeliveryGates();
    });
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    _foreground = state == AppLifecycleState.resumed;
    _reloadGuard.touch();
    _deliveryController?.setForeground(_foreground);
  }

  void _synchronizeDeliveryGates() {
    final route = ModalRoute.of(context);
    final routeActive = route?.isActive ?? true;
    final pageVisible = route?.isCurrent ?? true;
    _deliveryController
      ?..setRouteActive(routeActive)
      ..setPageVisible(pageVisible)
      ..setForeground(
        WidgetsBinding.instance.lifecycleState == AppLifecycleState.resumed,
      );
  }

  void _acceptCanonicalSignature(String signature) {
    if (_lastAcceptedSignature == signature || _pendingSignature == signature) {
      return;
    }
    _pendingSignature = signature;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted || _pendingSignature != signature) return;
      _pendingSignature = null;
      _lastAcceptedSignature = signature;
      _deliveryController?.acceptCanonicalSignature(signature);
    });
  }

  @override
  Widget build(BuildContext context) {
    _deliveryController = ref.watch(
      classroomStateDeliveryControllerProvider(widget.classroomId).notifier,
    );
    final view = ref.watch(classroomEntryViewProvider(widget.classroomId));
    final sessionKey = ref.watch(authSessionScopeProvider).cacheKey;
    if (_reloadSessionKey != sessionKey ||
        !identical(_reloadPayload, view.valueOrNull)) {
      _reloadSessionKey = sessionKey;
      _reloadPayload = view.valueOrNull;
      _reloadGuard.touch();
    }
    return LiveClassroomReloadScope(
      guard: _reloadGuard,
      child: AppScaffold(
        title: 'Lärarklassrum',
        maxContentWidth: _teacherClassroomMaxWidth,
        background: const BackgroundLayer.lesson(),
        logoSize: 0,
        showHomeAction: false,
        onBack: () => context.goNamed(AppRoute.studio),
        actions: const [TopNavActionButtons()],
        contentPadding: EdgeInsets.zero,
        body: SafeArea(
          child: view.when(
            loading: () => const _TeacherClassroomLoading(),
            error: (error, stackTrace) => _TeacherClassroomError(
              onRetry: () => ref.invalidate(
                classroomEntryViewProvider(widget.classroomId),
              ),
            ),
            data: (payload) {
              _acceptCanonicalSignature(payload.liveState.deliverySignature);
              return _TeacherClassroomBody(payload: payload);
            },
          ),
        ),
      ),
    );
  }

  @override
  void dispose() {
    _reloadGuard.dispose();
    _deliveryController?.pause();
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }
}

class _TeacherClassroomBody extends ConsumerWidget {
  const _TeacherClassroomBody({required this.payload});

  final ClassroomEntryViewPayload payload;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final wide =
            constraints.maxWidth >= _teacherClassroomWideBreakpoint &&
            !_teacherClassroomUsesLargeText(context);
        final horizontalPadding = wide ? 30.0 : 16.0;
        final teachingContext = _isTeacherTeachingHierarchyContext(
          payload.liveState.state,
        );
        return FocusTraversalGroup(
          policy: ReadingOrderTraversalPolicy(),
          child: SingleChildScrollView(
            key: _teacherClassroomShellKey,
            keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
            padding: EdgeInsets.fromLTRB(
              horizontalPadding,
              wide ? 32 : 22,
              horizontalPadding,
              56,
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: teachingContext
                  ? [
                      _TeacherLiveSceneSection(payload: payload),
                      const SizedBox(height: _teacherClassroomPrimaryGap),
                      KeyedSubtree(
                        key: _teacherTeachingTertiaryKey,
                        child: _TeacherClassroomManagementSurfaces(
                          payload: payload,
                        ),
                      ),
                    ]
                  : [
                      _TeacherBoardControls(payload: payload),
                      const SizedBox(height: _teacherClassroomPrimaryGap),
                      _NextGatheringControls(payload: payload),
                      const SizedBox(height: _teacherClassroomPrimaryGap),
                      _TeacherLiveSceneSection(payload: payload),
                      const SizedBox(height: _teacherClassroomPrimaryGap),
                      _CourseMaterialControls(payload: payload),
                      const SizedBox(height: _teacherClassroomSectionGap),
                      _ReplayPublicationControls(payload: payload),
                      const SizedBox(height: _teacherClassroomSectionGap),
                      _TeacherConversationControls(payload: payload),
                      const SizedBox(height: _teacherClassroomSectionGap),
                      _TeacherNotificationControls(payload: payload),
                    ],
            ),
          ),
        );
      },
    );
  }
}

class _TeacherClassroomManagementSurfaces extends StatelessWidget {
  const _TeacherClassroomManagementSurfaces({required this.payload});

  final ClassroomEntryViewPayload payload;

  @override
  Widget build(BuildContext context) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _TeacherBoardControls(payload: payload),
        const SizedBox(height: _teacherClassroomPrimaryGap),
        _NextGatheringControls(payload: payload),
        const SizedBox(height: _teacherClassroomPrimaryGap),
        _CourseMaterialControls(payload: payload),
        const SizedBox(height: _teacherClassroomSectionGap),
        _ReplayPublicationControls(payload: payload),
        const SizedBox(height: _teacherClassroomSectionGap),
        _TeacherConversationControls(payload: payload),
        const SizedBox(height: _teacherClassroomSectionGap),
        _TeacherNotificationControls(payload: payload),
      ],
    );
  }
}

class _TeacherLiveSceneSection extends ConsumerWidget {
  const _TeacherLiveSceneSection({required this.payload});

  final ClassroomEntryViewPayload payload;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final liveActive = _isTeacherSharedLiveActive(payload.liveState.state);
    final joined =
        _teacherLiveLessonHasStarted(payload.liveState.state) &&
        _teacherHasJoined(ref, payload);
    final recordingDestination = _teacherRecordingEdgeDestination(
      liveState: payload.liveState.state,
      joined: joined,
    );
    final recordingControls = _RecordingControls(
      key: _teacherRecordingControlsSlotKey,
      payload: payload,
    );
    Widget? recordingEdgeFor(_TeacherRecordingEdgeDestination destination) {
      return recordingDestination == destination ? recordingControls : null;
    }

    final closureWindowMount = LiveLessonClosureWindowMount(
      liveState: payload.liveState.state,
      gatheringId: payload.liveState.gatheringId,
    );
    final teachingContext = _isTeacherTeachingHierarchyContext(
      payload.liveState.state,
    );
    if (teachingContext) {
      final statusOwnsPrimary =
          !joined && _teacherTeachingStatusOwnsPrimary(payload.liveState.state);
      final contextualStatus = Column(
        key: statusOwnsPrimary
            ? _teacherTeachingPrimaryKey
            : _teacherTeachingSecondaryKey,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (_teacherLiveConnectionApplies(payload) && !joined) ...[
            _TeacherLiveJoinReadinessWorkspace(payload: payload),
            const SizedBox(height: _teacherClassroomSectionGap),
          ],
          if (recordingDestination ==
              _TeacherRecordingEdgeDestination.preview) ...[
            TeacherLiveDevicePreparationWorkspace(
              classroomId: payload.classroomId,
              backendReadinessLabel: _teacherLiveHeaderStatus(
                payload.liveState.state,
              ),
              backendReadinessHelp: _teacherLiveStatusHelp(
                payload.liveState.state,
              ),
              recordingEdge: recordingEdgeFor(
                _TeacherRecordingEdgeDestination.preview,
              ),
            ),
            const SizedBox(height: _teacherClassroomSectionGap),
          ],
          if (liveActive && !joined) ...[
            _WaitingRoomParticipantPanel(
              participants: payload.waitingRoom.participants,
            ),
            const SizedBox(height: _teacherClassroomSectionGap),
          ],
          if (!joined) _LiveLifecycleControls(payload: payload),
        ],
      );
      return Column(
        key: _teacherLiveSceneKey,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          closureWindowMount,
          if (joined) ...[
            KeyedSubtree(
              key: _teacherTeachingPrimaryKey,
              child: _TeacherSharedLiveClassroomWorkspace(
                payload: payload,
                recordingEdge: recordingEdgeFor(
                  _TeacherRecordingEdgeDestination.liveSurface,
                ),
              ),
            ),
            const SizedBox(height: _teacherClassroomSectionGap),
          ],
          contextualStatus,
          if (recordingDestination ==
              _TeacherRecordingEdgeDestination.endingScene) ...[
            const SizedBox(height: _teacherClassroomSectionGap),
            KeyedSubtree(
              key: _teacherRecordingEndingEdgeKey,
              child: recordingControls,
            ),
          ],
          _TeacherWaitingRoomObserver(
            key: _teacherWaitingRoomObserverKey,
            payload: payload,
          ),
        ],
      );
    }
    return Column(
      key: _teacherLiveSceneKey,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        closureWindowMount,
        _PreparationMissingSummaryPanel(payload: payload),
        const SizedBox(height: _teacherClassroomSectionGap),
        _WaitingRoomParticipantPanel(
          participants: payload.waitingRoom.participants,
        ),
        const SizedBox(height: _teacherClassroomSectionGap),
        if (!liveActive) ...[
          TeacherLiveDevicePreparationWorkspace(
            classroomId: payload.classroomId,
            backendReadinessLabel: _teacherLiveHeaderStatus(
              payload.liveState.state,
            ),
            backendReadinessHelp: _teacherLiveStatusHelp(
              payload.liveState.state,
            ),
            recordingEdge: recordingEdgeFor(
              _TeacherRecordingEdgeDestination.preview,
            ),
          ),
          const SizedBox(height: _teacherClassroomSectionGap),
        ],
        _LiveLifecycleControls(payload: payload),
        if (joined) ...[
          const SizedBox(height: _teacherClassroomSectionGap),
          _TeacherSharedLiveClassroomWorkspace(
            payload: payload,
            recordingEdge: recordingEdgeFor(
              _TeacherRecordingEdgeDestination.liveSurface,
            ),
          ),
        ],
        _TeacherWaitingRoomObserver(
          key: _teacherWaitingRoomObserverKey,
          payload: payload,
        ),
      ],
    );
  }
}

class _PreparationMissingSummaryPanel extends StatelessWidget {
  const _PreparationMissingSummaryPanel({required this.payload});

  final ClassroomEntryViewPayload payload;

  @override
  Widget build(BuildContext context) {
    final rows = [
      _LivePreparationProgressRowData(
        icon: Icons.event_available_outlined,
        label: 'Samling',
        value: _livePreparationGatheringTitle(payload.nextGathering),
        detail: _livePreparationGatheringDetail(payload.nextGathering),
      ),
      _LivePreparationProgressRowData(
        icon: Icons.auto_stories_outlined,
        label: 'Vägledning',
        value: _livePreparationTeacherBoardTitle(payload.teacherBoard),
        detail: _livePreparationTeacherBoardDetail(payload.teacherBoard),
      ),
      _LivePreparationProgressRowData(
        icon: Icons.library_books_outlined,
        label: 'Förberett material',
        value: _livePreparationCourseMaterialTitle(payload.courseMaterial),
        detail: _livePreparationCourseMaterialDetail(payload.courseMaterial),
      ),
    ];
    return Column(
      key: _teacherPreparationMissingSummaryKey,
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const _TeacherBoardSectionLabel(
          icon: Icons.checklist_rtl_outlined,
          label: 'Förberedelsechecklista',
        ),
        const SizedBox(height: 10),
        for (final row in rows) ...[
          _LivePreparationProgressRow(row: row),
          if (row != rows.last) const SizedBox(height: 10),
        ],
      ],
    );
  }
}

class _LivePreparationProgressRow extends StatelessWidget {
  const _LivePreparationProgressRow({required this.row});

  final _LivePreparationProgressRowData row;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final muted = theme.colorScheme.onSurface.withValues(alpha: 0.68);
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        SizedBox(
          width: 24,
          child: Icon(row.icon, size: 18, color: theme.colorScheme.primary),
        ),
        const SizedBox(width: 10),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                row.label,
                style: theme.textTheme.labelMedium?.copyWith(
                  letterSpacing: 0,
                  color: muted,
                  fontWeight: FontWeight.w700,
                ),
              ),
              const SizedBox(height: 3),
              Text(
                row.value,
                maxLines: _teacherClassroomUsesLargeText(context) ? null : 2,
                overflow: _teacherClassroomUsesLargeText(context)
                    ? TextOverflow.visible
                    : TextOverflow.ellipsis,
                style: theme.textTheme.bodyMedium?.copyWith(
                  height: 1.35,
                  fontWeight: FontWeight.w800,
                ),
              ),
              const SizedBox(height: 3),
              Text(
                row.detail,
                maxLines: _teacherClassroomUsesLargeText(context) ? null : 2,
                overflow: _teacherClassroomUsesLargeText(context)
                    ? TextOverflow.visible
                    : TextOverflow.ellipsis,
                style: theme.textTheme.bodySmall?.copyWith(
                  height: 1.4,
                  color: muted,
                ),
              ),
            ],
          ),
        ),
      ],
    );
  }
}

class _LivePreparationProgressRowData {
  const _LivePreparationProgressRowData({
    required this.icon,
    required this.label,
    required this.value,
    required this.detail,
  });

  final IconData icon;
  final String label;
  final String value;
  final String detail;
}

class _TeacherWaitingRoomObserver extends StatefulWidget {
  const _TeacherWaitingRoomObserver({super.key, required this.payload});

  final ClassroomEntryViewPayload payload;

  @override
  State<_TeacherWaitingRoomObserver> createState() =>
      _TeacherWaitingRoomObserverState();
}

class _TeacherWaitingRoomObserverState
    extends State<_TeacherWaitingRoomObserver> {
  late String _readinessSnapshotKey;
  late String _participantSnapshotKey;
  bool _unavailableObserved = false;

  @override
  void initState() {
    super.initState();
    final waitingRoom = widget.payload.waitingRoom;
    _readinessSnapshotKey = _waitingRoomReadinessSnapshotKey(waitingRoom);
    _participantSnapshotKey = _waitingRoomParticipantSnapshotKey(waitingRoom);
    _observe('teacher_waiting_room_entered', waitingRoom: waitingRoom);
    _observeUnavailableIfNeeded(waitingRoom);
  }

  @override
  void didUpdateWidget(covariant _TeacherWaitingRoomObserver oldWidget) {
    super.didUpdateWidget(oldWidget);
    final waitingRoom = widget.payload.waitingRoom;
    final readinessKey = _waitingRoomReadinessSnapshotKey(waitingRoom);
    final participantKey = _waitingRoomParticipantSnapshotKey(waitingRoom);
    if (readinessKey != _readinessSnapshotKey) {
      _readinessSnapshotKey = readinessKey;
      _observe(
        'teacher_waiting_room_readiness_changed',
        waitingRoom: waitingRoom,
      );
    }
    if (participantKey != _participantSnapshotKey) {
      _participantSnapshotKey = participantKey;
      _observe(
        'teacher_waiting_room_participant_readiness_updated',
        waitingRoom: waitingRoom,
      );
    }
    _observeUnavailableIfNeeded(waitingRoom);
  }

  void _observeUnavailableIfNeeded(ClassroomWaitingRoom waitingRoom) {
    if (waitingRoom.state != 'unavailable' || _unavailableObserved) {
      return;
    }
    _unavailableObserved = true;
    _observe(
      'teacher_waiting_room_unavailable',
      waitingRoom: waitingRoom,
      outcome: 'blocked',
      severity: ObservabilitySeverity.warning,
    );
  }

  void _observe(
    String eventName, {
    required ClassroomWaitingRoom waitingRoom,
    String outcome = 'success',
    String severity = ObservabilitySeverity.info,
  }) {
    final participants = waitingRoom.participants;
    AveliObservability.emit(
      eventName: eventName,
      category: ObservabilityCategory.media,
      phase: 'live_classroom_waiting_room',
      owner: 'teacher_waiting_room',
      outcome: outcome,
      severity: severity,
      data: <String, Object?>{
        'state': waitingRoom.state,
        'reason_code': waitingRoom.reasonCode,
        'teacher_state': waitingRoom.teacher.state,
        'gathering_state': waitingRoom.gathering.state,
        'live_state': waitingRoom.live.state,
        'participants_state': participants.state,
        'expected_count': participants.expectedCount,
        'joined_count': participants.joinedCount,
        'ready_count': participants.readyCount,
        'waiting_count': participants.waitingCount,
        'pending_count': participants.pendingCount,
      },
    );
  }

  @override
  Widget build(BuildContext context) {
    return const SizedBox.shrink();
  }
}

class _WaitingRoomParticipantPanel extends StatelessWidget {
  const _WaitingRoomParticipantPanel({required this.participants});

  final ClassroomWaitingRoomParticipantReadiness participants;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final muted = theme.colorScheme.onSurface.withValues(alpha: 0.68);
    return DecoratedBox(
      key: _teacherWaitingRoomParticipantsKey,
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.08),
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: Colors.white.withValues(alpha: 0.12)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const _TeacherBoardSectionLabel(
              icon: Icons.people_outline,
              label: 'Deltagare',
            ),
            const SizedBox(height: 14),
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Icon(
                  _waitingRoomStateIcon(participants.state),
                  size: 20,
                  color: theme.colorScheme.primary,
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        participants.label,
                        maxLines: _teacherClassroomUsesLargeText(context)
                            ? null
                            : 2,
                        overflow: _teacherClassroomUsesLargeText(context)
                            ? TextOverflow.visible
                            : TextOverflow.ellipsis,
                        style: theme.textTheme.bodyLarge?.copyWith(
                          height: 1.35,
                          fontWeight: FontWeight.w800,
                        ),
                      ),
                      if ((participants.detail ?? '').trim().isNotEmpty) ...[
                        const SizedBox(height: 4),
                        Text(
                          participants.detail!.trim(),
                          maxLines: _teacherClassroomUsesLargeText(context)
                              ? null
                              : 3,
                          overflow: _teacherClassroomUsesLargeText(context)
                              ? TextOverflow.visible
                              : TextOverflow.ellipsis,
                          style: theme.textTheme.bodySmall?.copyWith(
                            height: 1.4,
                            color: muted,
                          ),
                        ),
                      ],
                    ],
                  ),
                ),
              ],
            ),
            const SizedBox(height: 16),
            Wrap(
              spacing: 10,
              runSpacing: 10,
              children: [
                _WaitingRoomMetricTile(
                  label: 'Förväntade',
                  value: participants.expectedCount,
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

class _WaitingRoomMetricTile extends StatelessWidget {
  const _WaitingRoomMetricTile({required this.label, required this.value});

  final String label;
  final int value;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final muted = theme.colorScheme.onSurface.withValues(alpha: 0.68);
    return SizedBox(
      width: _teacherClassroomUsesLargeText(context) ? 128 : 96,
      child: DecoratedBox(
        decoration: BoxDecoration(
          color: Colors.white.withValues(alpha: 0.06),
          borderRadius: BorderRadius.circular(16),
          border: Border.all(color: Colors.white.withValues(alpha: 0.1)),
        ),
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 12),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                '$value',
                style: theme.textTheme.titleLarge?.copyWith(
                  fontWeight: FontWeight.w900,
                  height: 1,
                ),
              ),
              const SizedBox(height: 5),
              Text(
                label,
                maxLines: _teacherClassroomUsesLargeText(context) ? 2 : 1,
                overflow: TextOverflow.ellipsis,
                style: theme.textTheme.labelMedium?.copyWith(
                  color: muted,
                  fontWeight: FontWeight.w700,
                  letterSpacing: 0,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _NextGatheringControls extends ConsumerStatefulWidget {
  const _NextGatheringControls({required this.payload});

  final ClassroomEntryViewPayload payload;

  @override
  ConsumerState<_NextGatheringControls> createState() =>
      _NextGatheringControlsState();
}

class _NextGatheringControlsState extends ConsumerState<_NextGatheringControls>
    with LiveClassroomReloadGuardOwner<_NextGatheringControls> {
  late final TextEditingController _titleController;
  late final TextEditingController _descriptionController;
  late final TextEditingController _startController;
  late final TextEditingController _durationController;
  late String _seed;
  bool _saving = false;
  bool _cancelling = false;
  bool _allRegisteredAccounts = false;
  final Set<String> _selectedCourseFamilyIds = <String>{};
  final Map<String, String> _selectedCourseFamilyLabels = <String, String>{};
  final Map<String, StudioGatheringAudienceGroupOption>
  _selectedAudienceGroups = <String, StudioGatheringAudienceGroupOption>{};
  _BookingCalendarAdvisoryPresentation? _bookingCalendarDraftAdvisory;
  late String _reloadAcceptedDraft;

  String get _reloadDraftSignature {
    final families = _selectedCourseFamilyIds.toList()..sort();
    final groups = _selectedAudienceGroups.keys.toList()..sort();
    final advisory = _bookingCalendarDraftAdvisory;
    final values = <String>[
      _titleController.text,
      _descriptionController.text,
      _startController.text,
      _durationController.text,
      advisory?.level ?? '',
      advisory?.reasonCode ?? '',
      advisory?.recommendationCode ?? '',
      '${advisory?.requiresConfirmation}',
      if (_allRegisteredAccounts) 'all_registered_accounts',
      for (final id in families) 'family:$id',
      for (final key in groups) 'group:$key',
    ];
    return values.map((value) => '${value.length}:$value').join();
  }

  @override
  Set<LiveClassroomReloadBlocker> get reloadBlockers => {
    if (_reloadDraftSignature != _reloadAcceptedDraft)
      LiveClassroomReloadBlocker.draft,
    if (_saving || _cancelling) LiveClassroomReloadBlocker.operation,
  };

  @override
  void initState() {
    super.initState();
    _seed = _gatheringSeed(widget.payload.nextGathering);
    _allRegisteredAccounts = widget.payload.nextGathering.allRegisteredAccounts;
    _titleController = TextEditingController(
      text: _gatheringTitleSeed(widget.payload.nextGathering),
    );
    watchReloadTextController(_titleController);
    _descriptionController = TextEditingController(
      text: widget.payload.nextGathering.description?.trim() ?? '',
    );
    watchReloadTextController(_descriptionController);
    _startController = TextEditingController(
      text: _formatGatheringInput(widget.payload.nextGathering.startsAt),
    );
    watchReloadTextController(_startController);
    _durationController = TextEditingController(
      text: _gatheringDurationSeed(widget.payload.nextGathering),
    );
    watchReloadTextController(_durationController);
    _reloadAcceptedDraft = _reloadDraftSignature;
  }

  @override
  void didUpdateWidget(covariant _NextGatheringControls oldWidget) {
    super.didUpdateWidget(oldWidget);
    final nextSeed = _gatheringSeed(widget.payload.nextGathering);
    if (nextSeed == _seed ||
        _isDirty(oldWidget.payload.nextGathering) ||
        _reloadDraftSignature != _reloadAcceptedDraft) {
      return;
    }
    _seed = nextSeed;
    _titleController.text = _gatheringTitleSeed(widget.payload.nextGathering);
    _descriptionController.text =
        widget.payload.nextGathering.description?.trim() ?? '';
    _startController.text = _formatGatheringInput(
      widget.payload.nextGathering.startsAt,
    );
    _durationController.text = _gatheringDurationSeed(
      widget.payload.nextGathering,
    );
    _bookingCalendarDraftAdvisory = null;
    _selectedCourseFamilyIds.clear();
    _selectedCourseFamilyLabels.clear();
    _selectedAudienceGroups.clear();
    _allRegisteredAccounts = widget.payload.nextGathering.allRegisteredAccounts;
    _reloadAcceptedDraft = _reloadDraftSignature;
  }

  @override
  void dispose() {
    _titleController.dispose();
    _descriptionController.dispose();
    _startController.dispose();
    _durationController.dispose();
    super.dispose();
  }

  bool _isDirty(ClassroomNextGathering gathering) {
    return _titleController.text.trim() != _gatheringTitleSeed(gathering) ||
        _descriptionController.text.trim() !=
            (gathering.description?.trim() ?? '') ||
        _startController.text.trim() !=
            _formatGatheringInput(gathering.startsAt) ||
        _durationController.text.trim() != _gatheringDurationSeed(gathering);
  }

  String? get _editableGatheringId {
    final gathering = widget.payload.nextGathering;
    if (gathering.state != 'scheduled') {
      return null;
    }
    final id = gathering.gatheringId?.trim();
    return id == null || id.isEmpty ? null : id;
  }

  void _syncSavedGathering(StudioClassroomGathering gathering) {
    _seed = [
      gathering.gatheringStatus,
      _allRegisteredAccounts,
      gathering.gatheringId,
      gathering.title,
      gathering.description,
      gathering.startsAt.toUtc().toIso8601String(),
      gathering.endsAt.toUtc().toIso8601String(),
    ].join('|');
    _titleController.text = gathering.title?.trim() ?? '';
    _descriptionController.text = gathering.description?.trim() ?? '';
    _startController.text = _formatGatheringInput(
      gathering.startsAt.toIso8601String(),
    );
    _durationController.text = gathering.durationMinutes.toString();
    _bookingCalendarDraftAdvisory = null;
    _reloadAcceptedDraft = _reloadDraftSignature;
  }

  void _toggleCourseFamilyAudience(
    StudioGatheringAudienceCourseFamilyOption option,
    bool selected,
  ) {
    setState(() {
      if (selected) {
        _selectedCourseFamilyIds.add(option.courseFamilyId);
        _selectedCourseFamilyLabels[option.courseFamilyId] = option.label;
      } else {
        _selectedCourseFamilyIds.remove(option.courseFamilyId);
        _selectedCourseFamilyLabels.remove(option.courseFamilyId);
      }
    });
  }

  void _toggleAudienceGroup(
    StudioGatheringAudienceGroupOption option,
    bool selected,
  ) {
    setState(() {
      if (selected) {
        _selectedAudienceGroups[option.stableKey] = option;
      } else {
        _selectedAudienceGroups.remove(option.stableKey);
      }
    });
  }

  StudioGatheringAudienceSelection? _audienceSelectionForSave() {
    if (_allRegisteredAccounts) {
      return const StudioGatheringAudienceSelection(allRegisteredAccounts: true);
    }
    if (_selectedCourseFamilyIds.isEmpty && _selectedAudienceGroups.isEmpty) {
      return null;
    }
    final familyIds = _selectedCourseFamilyIds.toList()..sort();
    final groupKeys = _selectedAudienceGroups.keys.toList()..sort();
    return StudioGatheringAudienceSelection(
      courseFamilyIds: familyIds,
      audienceGroups: [
        for (final key in groupKeys) _selectedAudienceGroups[key]!,
      ],
    );
  }

  String _audienceSummary() {
    if (_allRegisteredAccounts) return 'Alla registrerade konton';
    final labels = <String>[
      ..._selectedCourseFamilyIds.map(
        (id) => _selectedCourseFamilyLabels[id] ?? id,
      ),
      ..._selectedAudienceGroups.values.map((option) => option.label),
    ]..sort((a, b) => a.toLowerCase().compareTo(b.toLowerCase()));
    if (labels.isEmpty) {
      return 'Nuvarande klassrum';
    }
    return labels.join(', ');
  }

  Future<void> _requestSave() => withReloadOperation(_requestSaveGuarded);

  Future<void> _requestSaveGuarded() async {
    if (_saving || _cancelling) {
      return;
    }
    final advisory = _bookingCalendarDraftAdvisory;
    if (advisory != null && advisory.requiresConfirmation) {
      final confirmed = await showDialog<bool>(
        context: context,
        builder: (context) {
          return _BookingCalendarAdvisoryDialog(advisory: advisory);
        },
      );
      if (!mounted || confirmed != true) {
        return;
      }
    }
    await _save();
  }

  Future<void> _save() async {
    if (_saving || _cancelling) {
      return;
    }
    final title = _titleController.text.trim();
    final startsAt = _parseGatheringInput(_startController.text);
    final duration = int.tryParse(_durationController.text.trim());
    if (title.isEmpty || startsAt == null || duration == null || duration < 1) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Fyll i titel, starttid och längd för samlingen.'),
        ),
      );
      return;
    }

    final repo = ref.read(studioRepositoryProvider);
    final confirmed = await _confirmAudience(repo);
    if (confirmed == null) {
      return;
    }
    if (!mounted) {
      return;
    }

    setState(() => _saving = true);
    try {
      final gatheringId = _editableGatheringId;
      Future<StudioClassroomGatheringMutationResult> send(
        StudioGatheringAudiencePreview audience,
      ) {
        if (gatheringId == null) {
          return repo.createGathering(
            classroomId: widget.payload.classroomId,
            title: title,
            description: _descriptionController.text,
            startsAt: startsAt,
            durationMinutes: duration,
            audienceSelection: _audienceSelectionForSave(),
            audienceConfirmation: audience,
          );
        }
        return repo.updateGathering(
          classroomId: widget.payload.classroomId,
          gatheringId: gatheringId,
          title: title,
          description: _descriptionController.text,
          startsAt: startsAt,
          durationMinutes: duration,
          audienceSelection: _audienceSelectionForSave(),
          audienceConfirmation: audience,
        );
      }

      late final StudioClassroomGatheringMutationResult result;
      try {
        result = await send(confirmed);
      } on StudioGatheringAudienceStaleException catch (stale) {
        final reconfirmed = await _confirmRestatedAudience(stale);
        if (reconfirmed == null) {
          return;
        }
        result = await send(reconfirmed);
      }
      if (!mounted) {
        return;
      }
      _syncSavedGathering(result.gathering);
      ref.invalidate(classroomEntryViewProvider(widget.payload.classroomId));
      final messenger = ScaffoldMessenger.of(context)..clearSnackBars();
      messenger.showSnackBar(
        SnackBar(
          content: Text(
            gatheringId == null
                ? 'Samlingen skapades.'
                : 'Samlingen uppdaterades.',
          ),
        ),
      );
    } catch (error) {
      if (!mounted) {
        return;
      }
      final messenger = ScaffoldMessenger.of(context)..clearSnackBars();
      messenger.showSnackBar(
        SnackBar(content: Text(_gatheringSaveFailureMessage(error))),
      );
    } finally {
      if (mounted) {
        setState(() => _saving = false);
      }
    }
  }

  Future<StudioGatheringAudiencePreview?> _confirmAudience(
    StudioRepository repo,
  ) async {
    late final StudioGatheringAudiencePreview preview;
    try {
      preview = await repo.previewGatheringAudience(
        classroomId: widget.payload.classroomId,
        audienceSelection: _audienceSelectionForSave(),
      );
    } catch (_) {
      if (mounted) {
        final messenger = ScaffoldMessenger.of(context)..clearSnackBars();
        messenger.showSnackBar(
          const SnackBar(
            content: Text('Målgruppen kunde inte visas, så inget sparades.'),
          ),
        );
      }
      return null;
    }
    if (!mounted) {
      return null;
    }
    final accepted = await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      builder: (context) => _AudienceConfirmationDialog(
        preview: preview,
        isUpdate: _editableGatheringId != null,
      ),
    );
    if (!mounted || accepted != true) {
      return null;
    }
    return preview;
  }

  Future<StudioGatheringAudiencePreview?> _confirmRestatedAudience(
    StudioGatheringAudienceStaleException stale,
  ) async {
    if (!mounted) {
      return null;
    }
    if (_saving) {
      setState(() => _saving = false);
    }
    final accepted = await showDialog<bool>(
      context: context,
      barrierDismissible: false,
      builder: (context) => _AudienceConfirmationDialog(
        preview: stale.audience,
        difference: stale.difference,
        isUpdate: _editableGatheringId != null,
      ),
    );
    if (!mounted || accepted != true) {
      return null;
    }
    setState(() => _saving = true);
    return stale.audience;
  }

  Future<void> _cancelGathering() =>
      withReloadOperation(_cancelGatheringGuarded);

  Future<void> _cancelGatheringGuarded() async {
    final gatheringId = _editableGatheringId;
    if (gatheringId == null || _saving || _cancelling) {
      return;
    }
    setState(() => _cancelling = true);
    try {
      final result = await ref
          .read(studioRepositoryProvider)
          .cancelGathering(
            classroomId: widget.payload.classroomId,
            gatheringId: gatheringId,
            reasonCode: 'teacher_cancelled',
          );
      if (!mounted) {
        return;
      }
      _syncSavedGathering(result.gathering);
      ref.invalidate(classroomEntryViewProvider(widget.payload.classroomId));
      final messenger = ScaffoldMessenger.of(context)..clearSnackBars();
      messenger.showSnackBar(
        const SnackBar(content: Text('Samlingen ställdes in.')),
      );
    } catch (_) {
      if (!mounted) {
        return;
      }
      final messenger = ScaffoldMessenger.of(context)..clearSnackBars();
      messenger.showSnackBar(
        const SnackBar(content: Text('Samlingen kunde inte ställas in.')),
      );
    } finally {
      if (mounted) {
        setState(() => _cancelling = false);
      }
    }
  }

  void _resetDraft() {
    final gathering = widget.payload.nextGathering;
    _titleController.text = _gatheringTitleSeed(gathering);
    _descriptionController.text = gathering.description?.trim() ?? '';
    _startController.text = _formatGatheringInput(gathering.startsAt);
    _durationController.text = _gatheringDurationSeed(gathering);
    _bookingCalendarDraftAdvisory = null;
    _selectedCourseFamilyIds.clear();
    _selectedCourseFamilyLabels.clear();
    _selectedAudienceGroups.clear();
    _allRegisteredAccounts = gathering.allRegisteredAccounts;
    _reloadAcceptedDraft = _reloadDraftSignature;
    setState(() {});
  }

  Future<void> _openBookingCalendar() =>
      withReloadOperation(_openBookingCalendarGuarded);

  Future<void> _openBookingCalendarGuarded() async {
    if (_saving || _cancelling) {
      return;
    }
    final initialStart =
        _parseGatheringInput(_startController.text) ??
        _defaultBookingCalendarStart();
    final parsedDuration = int.tryParse(_durationController.text.trim());
    final initialDuration = parsedDuration == null || parsedDuration < 1
        ? 60
        : parsedDuration;
    final selection = await showDialog<_BookingCalendarSelection>(
      context: context,
      builder: (context) {
        return _BookingCalendarModal(
          initialStartsAt: initialStart,
          initialDurationMinutes: initialDuration,
        );
      },
    );
    if (!mounted || selection == null) {
      return;
    }
    _startController.text = _formatGatheringDateTime(selection.startsAt);
    _durationController.text = selection.durationMinutes.toString();
    _bookingCalendarDraftAdvisory = selection.advisory;
    setState(() {});
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final gathering = widget.payload.nextGathering;
    final hasScheduledGathering = _editableGatheringId != null;
    final statusText = _gatheringTeacherStatus(gathering);
    final audienceOptions = ref.watch(
      gatheringAudienceOptionsProvider(widget.payload.classroomId),
    );
    return GlassCard(
      key: _nextGatheringControlsKey,
      padding: const EdgeInsets.all(22),
      opacity: 0.12,
      borderColor: Colors.white.withValues(alpha: 0.12),
      child: LayoutBuilder(
        builder: (context, constraints) {
          final wide = constraints.maxWidth >= _teacherClassroomPanelBreakpoint;
          final fields = _NextGatheringFormFields(
            titleController: _titleController,
            descriptionController: _descriptionController,
            startController: _startController,
            durationController: _durationController,
            enabled: !_saving && !_cancelling,
            onOpenCalendar: _openBookingCalendar,
            audienceSelector: audienceOptions.when(
              data: (options) => _TargetAudienceSelector(
                options: options,
                allRegisteredAccounts: _allRegisteredAccounts,
                onRegisteredChanged: (selected) => setState(() {
                  _allRegisteredAccounts = selected;
                  _selectedCourseFamilyIds.clear();
                  _selectedCourseFamilyLabels.clear();
                  _selectedAudienceGroups.clear();
                }),
                enabled: !_saving && !_cancelling,
                selectedCourseFamilyIds: _selectedCourseFamilyIds,
                selectedAudienceGroupKeys: _selectedAudienceGroups.keys.toSet(),
                summary: _audienceSummary(),
                onCourseFamilyChanged: _toggleCourseFamilyAudience,
                onAudienceGroupChanged: _toggleAudienceGroup,
              ),
              loading: () => _TargetAudienceStatus(
                summary: _audienceSummary(),
                message: 'Hämtar målgrupper...',
              ),
              error: (_, _) => _TargetAudienceStatus(
                summary: _audienceSummary(),
                message: 'Målgrupper kunde inte hämtas.',
              ),
            ),
          );
          final current = _NextGatheringCurrentState(
            gathering: gathering,
            statusText: statusText,
          );
          return Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  Icon(
                    Icons.event_available_outlined,
                    color: theme.colorScheme.primary,
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Text(
                      'Nästa samling',
                      style: theme.textTheme.titleLarge?.copyWith(
                        fontWeight: FontWeight.w800,
                      ),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 8),
              Text(
                'Planera den nästa gemensamma stunden eleverna ser i klassrummet.',
                style: theme.textTheme.bodyMedium?.copyWith(height: 1.5),
              ),
              const SizedBox(height: 18),
              if (wide)
                Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Expanded(child: current),
                    const SizedBox(width: 18),
                    Expanded(child: fields),
                  ],
                )
              else
                Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [current, const SizedBox(height: 16), fields],
                ),
              const SizedBox(height: 14),
              Wrap(
                spacing: 10,
                runSpacing: 10,
                alignment: WrapAlignment.end,
                children: [
                  TextButton(
                    onPressed: _saving || _cancelling ? null : _resetDraft,
                    child: const Text('Återställ'),
                  ),
                  if (hasScheduledGathering)
                    TextButton(
                      onPressed: _saving || _cancelling
                          ? null
                          : _cancelGathering,
                      child: _cancelling
                          ? const SizedBox(
                              width: 18,
                              height: 18,
                              child: CircularProgressIndicator(strokeWidth: 2),
                            )
                          : const Text('Ställ in'),
                    ),
                  GradientButton.tonal(
                    onPressed: _saving || _cancelling ? null : _requestSave,
                    child: _saving
                        ? const SizedBox(
                            width: 18,
                            height: 18,
                            child: CircularProgressIndicator(strokeWidth: 2),
                          )
                        : Text(
                            hasScheduledGathering
                                ? 'Spara samling'
                                : 'Skapa samling',
                          ),
                  ),
                ],
              ),
            ],
          );
        },
      ),
    );
  }
}

class _NextGatheringCurrentState extends StatelessWidget {
  const _NextGatheringCurrentState({
    required this.gathering,
    required this.statusText,
  });

  final ClassroomNextGathering gathering;
  final String statusText;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final title = _gatheringTitleSeed(gathering);
    final window = _formatGatheringWindow(gathering);
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.08),
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: Colors.white.withValues(alpha: 0.12)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            _TeacherBoardSectionLabel(
              icon: Icons.visibility_outlined,
              label: 'Eleverna ser',
            ),
            const SizedBox(height: 14),
            Text(
              title.isEmpty ? 'Ingen samling är planerad ännu.' : title,
              style: theme.textTheme.bodyLarge?.copyWith(
                height: 1.55,
                fontWeight: FontWeight.w700,
              ),
            ),
            if ((gathering.description?.trim() ?? '').isNotEmpty) ...[
              const SizedBox(height: 8),
              Text(
                gathering.description!.trim(),
                style: theme.textTheme.bodyMedium?.copyWith(height: 1.45),
              ),
            ],
            const SizedBox(height: 12),
            Text(
              window == null ? statusText : '$statusText · $window',
              style: theme.textTheme.bodySmall?.copyWith(
                height: 1.45,
                color: theme.colorScheme.onSurface.withValues(alpha: 0.72),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _NextGatheringFormFields extends StatelessWidget {
  const _NextGatheringFormFields({
    required this.titleController,
    required this.descriptionController,
    required this.startController,
    required this.durationController,
    required this.enabled,
    required this.onOpenCalendar,
    required this.audienceSelector,
  });

  final TextEditingController titleController;
  final TextEditingController descriptionController;
  final TextEditingController startController;
  final TextEditingController durationController;
  final bool enabled;
  final VoidCallback onOpenCalendar;
  final Widget audienceSelector;

  @override
  Widget build(BuildContext context) {
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.06),
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: Colors.white.withValues(alpha: 0.12)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const _TeacherBoardSectionLabel(
              icon: Icons.edit_calendar_outlined,
              label: 'Planering',
            ),
            const SizedBox(height: 14),
            _TeacherClassroomTextField(
              key: _nextGatheringTitleFieldKey,
              controller: titleController,
              enabled: enabled,
              label: 'Titel',
              hintText: 'Ex. Kvällens samling',
            ),
            const SizedBox(height: 12),
            _TeacherClassroomTextField(
              key: _nextGatheringDescriptionFieldKey,
              controller: descriptionController,
              enabled: enabled,
              label: 'Beskrivning',
              hintText: 'Kort vägledning inför samlingen.',
              minLines: 3,
              maxLines: 5,
              maxLength: 1200,
            ),
            const SizedBox(height: 12),
            _BookingCalendarDraftSummary(
              startController: startController,
              durationController: durationController,
              enabled: enabled,
              onOpenCalendar: onOpenCalendar,
            ),
            const SizedBox(height: 12),
            audienceSelector,
          ],
        ),
      ),
    );
  }
}

class _TargetAudienceStatus extends StatelessWidget {
  const _TargetAudienceStatus({required this.summary, required this.message});

  final String summary;
  final String message;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return DecoratedBox(
      key: _nextGatheringAudienceSectionKey,
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.08),
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: Colors.white.withValues(alpha: 0.12)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const _TeacherBoardSectionLabel(
              icon: Icons.groups_2_outlined,
              label: 'Målgrupp',
            ),
            const SizedBox(height: 8),
            Text(
              summary,
              key: _nextGatheringAudienceSummaryKey,
              style: theme.textTheme.bodyMedium?.copyWith(
                fontWeight: FontWeight.w700,
              ),
            ),
            const SizedBox(height: 6),
            Text(
              message,
              style: theme.textTheme.bodySmall?.copyWith(
                color: theme.colorScheme.onSurface.withValues(alpha: 0.68),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

Widget? _audienceCoverageText({
  required int classroomCount,
  required int learnerCount,
}) {
  if (classroomCount <= 0 && learnerCount <= 0) {
    return null;
  }
  final classrooms = classroomCount == 1
      ? '1 klassrum'
      : '$classroomCount klassrum';
  final learners = learnerCount == 1 ? '1 elev' : '$learnerCount elever';
  return Text(
    '$classrooms · $learners',
    key: ValueKey<String>(
      'gathering-audience-coverage-$classroomCount-$learnerCount',
    ),
  );
}

class _TargetAudienceSelector extends StatelessWidget {
  const _TargetAudienceSelector({
    required this.options,
    required this.allRegisteredAccounts,
    required this.onRegisteredChanged,
    required this.enabled,
    required this.selectedCourseFamilyIds,
    required this.selectedAudienceGroupKeys,
    required this.summary,
    required this.onCourseFamilyChanged,
    required this.onAudienceGroupChanged,
  });

  final StudioGatheringAudienceOptions options;
  final bool enabled;
  final bool allRegisteredAccounts;
  final ValueChanged<bool> onRegisteredChanged;
  final Set<String> selectedCourseFamilyIds;
  final Set<String> selectedAudienceGroupKeys;
  final String summary;
  final void Function(
    StudioGatheringAudienceCourseFamilyOption option,
    bool selected,
  )
  onCourseFamilyChanged;
  final void Function(StudioGatheringAudienceGroupOption option, bool selected)
  onAudienceGroupChanged;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return DecoratedBox(
      key: _nextGatheringAudienceSectionKey,
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.08),
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: Colors.white.withValues(alpha: 0.12)),
      ),
      child: Theme(
        data: theme.copyWith(dividerColor: Colors.transparent),
        child: ExpansionTile(
          initiallyExpanded: false,
          tilePadding: const EdgeInsets.symmetric(horizontal: 14),
          childrenPadding: const EdgeInsets.fromLTRB(6, 0, 6, 12),
          leading: Icon(
            Icons.groups_2_outlined,
            color: theme.colorScheme.primary,
          ),
          title: const Text('Målgrupp'),
          subtitle: Text(
            summary,
            key: _nextGatheringAudienceSummaryKey,
            maxLines: 2,
            overflow: TextOverflow.ellipsis,
          ),
          children: [
            if (options.supportsAllRegisteredAccounts)
              CheckboxListTile(
                value: allRegisteredAccounts,
                title: const Text('Alla registrerade konton'),
                subtitle: const Text('Även personer utan aktivt medlemskap eller kurs hos dig.'),
                onChanged: enabled ? (value) => onRegisteredChanged(value == true) : null,
                controlAffinity: ListTileControlAffinity.leading,
              ),
            if (!allRegisteredAccounts && options.courseFamilies.isNotEmpty) ...[
              _AudienceOptionGroupLabel(text: 'Kursfamiljer'),
              for (final option in options.courseFamilies)
                CheckboxListTile(
                  key: ValueKey<String>(
                    'gathering-audience-course-family-${option.courseFamilyId}',
                  ),
                  value: selectedCourseFamilyIds.contains(
                    option.courseFamilyId,
                  ),
                  onChanged: enabled
                      ? (value) => onCourseFamilyChanged(option, value ?? false)
                      : null,
                  title: Text(option.label),
                  subtitle: _audienceCoverageText(
                    classroomCount: option.classroomCount,
                    learnerCount: option.learnerCount,
                  ),
                  controlAffinity: ListTileControlAffinity.leading,
                  dense: true,
                  contentPadding: const EdgeInsets.symmetric(horizontal: 8),
                ),
            ],
            if (!allRegisteredAccounts && options.audienceGroups.isNotEmpty) ...[
              _AudienceOptionGroupLabel(text: 'Grupper'),
              for (final option in options.audienceGroups)
                CheckboxListTile(
                  key: ValueKey<String>(
                    'gathering-audience-group-${option.stableKey}',
                  ),
                  value: selectedAudienceGroupKeys.contains(option.stableKey),
                  onChanged: enabled
                      ? (value) =>
                            onAudienceGroupChanged(option, value ?? false)
                      : null,
                  title: Text(option.label),
                  subtitle: _audienceCoverageText(
                    classroomCount: option.classroomCount,
                    learnerCount: option.learnerCount,
                  ),
                  controlAffinity: ListTileControlAffinity.leading,
                  dense: true,
                  contentPadding: const EdgeInsets.symmetric(horizontal: 8),
                ),
            ],
          ],
        ),
      ),
    );
  }
}

class _AudienceOptionGroupLabel extends StatelessWidget {
  const _AudienceOptionGroupLabel({required this.text});

  final String text;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Align(
      alignment: AlignmentDirectional.centerStart,
      child: Padding(
        padding: const EdgeInsets.fromLTRB(16, 10, 16, 4),
        child: Text(
          text,
          style: theme.textTheme.labelLarge?.copyWith(
            color: theme.colorScheme.onSurface.withValues(alpha: 0.72),
            fontWeight: FontWeight.w800,
          ),
        ),
      ),
    );
  }
}

class _BookingCalendarDraftSummary extends StatelessWidget {
  const _BookingCalendarDraftSummary({
    required this.startController,
    required this.durationController,
    required this.enabled,
    required this.onOpenCalendar,
  });

  final TextEditingController startController;
  final TextEditingController durationController;
  final bool enabled;
  final VoidCallback onOpenCalendar;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final start = startController.text.trim();
    final duration = durationController.text.trim();
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.08),
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: Colors.white.withValues(alpha: 0.12)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            LayoutBuilder(
              builder: (context, constraints) {
                final values = Wrap(
                  spacing: 10,
                  runSpacing: 10,
                  children: [
                    _BookingCalendarDraftValue(
                      key: _nextGatheringStartFieldKey,
                      icon: Icons.schedule_outlined,
                      label: 'Start',
                      value: start.isEmpty ? 'Ingen tid vald' : start,
                    ),
                    _BookingCalendarDraftValue(
                      key: _nextGatheringDurationFieldKey,
                      icon: Icons.timelapse_outlined,
                      label: 'Längd',
                      value: duration.isEmpty ? 'Inte vald' : '$duration min',
                    ),
                  ],
                );
                final button = FilledButton.icon(
                  key: _nextGatheringCalendarButtonKey,
                  onPressed: enabled ? onOpenCalendar : null,
                  icon: const Icon(Icons.calendar_month_outlined),
                  label: const Text('Välj i kalender'),
                );
                if (constraints.maxWidth < 520) {
                  return Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [values, const SizedBox(height: 12), button],
                  );
                }
                return Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Expanded(child: values),
                    const SizedBox(width: 12),
                    button,
                  ],
                );
              },
            ),
            const SizedBox(height: 10),
            Text(
              'Kalendern uppdaterar start och längd i den befintliga samlingsplaneringen.',
              style: theme.textTheme.bodySmall?.copyWith(
                height: 1.45,
                color: theme.colorScheme.onSurface.withValues(alpha: 0.68),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _BookingCalendarDraftValue extends StatelessWidget {
  const _BookingCalendarDraftValue({
    super.key,
    required this.icon,
    required this.label,
    required this.value,
  });

  final IconData icon;
  final String label;
  final String value;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Semantics(
      label: '$label: $value',
      child: ConstrainedBox(
        constraints: const BoxConstraints(minWidth: 140),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(icon, size: 18, color: theme.colorScheme.primary),
            const SizedBox(width: 8),
            Flexible(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                mainAxisSize: MainAxisSize.min,
                children: [
                  Text(
                    label,
                    style: theme.textTheme.labelSmall?.copyWith(
                      color: theme.colorScheme.onSurface.withValues(
                        alpha: 0.66,
                      ),
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                  const SizedBox(height: 2),
                  Text(
                    value,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: theme.textTheme.bodyMedium?.copyWith(
                      fontWeight: FontWeight.w800,
                    ),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

enum _BookingCalendarViewMode { day, week, month }

class _BookingCalendarSelection {
  const _BookingCalendarSelection({
    required this.startsAt,
    required this.durationMinutes,
    this.advisory,
  });

  final DateTime startsAt;
  final int durationMinutes;
  final _BookingCalendarAdvisoryPresentation? advisory;
}

class _BookingCalendarWindow {
  const _BookingCalendarWindow({required this.start, required this.end});

  final DateTime start;
  final DateTime end;
}

class _BookingCalendarAdvisoryPresentation {
  const _BookingCalendarAdvisoryPresentation({
    required this.level,
    required this.label,
    required this.dialogTitle,
    required this.dialogBody,
    required this.continueLabel,
    required this.requiresConfirmation,
    required this.icon,
    this.reasonCode,
    this.recommendationCode,
  });

  final String level;
  final String label;
  final String dialogTitle;
  final String dialogBody;
  final String continueLabel;
  final bool requiresConfirmation;
  final IconData icon;
  final String? reasonCode;
  final String? recommendationCode;
}

class _BookingCalendarModal extends ConsumerStatefulWidget {
  const _BookingCalendarModal({
    required this.initialStartsAt,
    required this.initialDurationMinutes,
  });

  final DateTime initialStartsAt;
  final int initialDurationMinutes;

  @override
  ConsumerState<_BookingCalendarModal> createState() =>
      _BookingCalendarModalState();
}

class _BookingCalendarModalState extends ConsumerState<_BookingCalendarModal> {
  late DateTime _selectedDate;
  late TimeOfDay _selectedTime;
  late int _selectedDurationMinutes;
  _BookingCalendarViewMode _viewMode = _BookingCalendarViewMode.week;
  late Future<BookingCalendarProjection> _projectionFuture;
  BookingCalendarProjection? _loadedProjection;

  @override
  void initState() {
    super.initState();
    final initial = widget.initialStartsAt.toLocal();
    _selectedDate = DateTime(initial.year, initial.month, initial.day);
    _selectedTime = TimeOfDay(hour: initial.hour, minute: initial.minute);
    _selectedDurationMinutes = widget.initialDurationMinutes < 1
        ? 60
        : widget.initialDurationMinutes;
    _projectionFuture = _fetchProjection();
  }

  Future<BookingCalendarProjection> _fetchProjection() {
    final window = _bookingCalendarWindow(_selectedDate, _viewMode);
    return ref
        .read(studioRepositoryProvider)
        .fetchBookingCalendarProjection(
          viewMode: _bookingCalendarViewModeValue(_viewMode),
          rangeStartAt: window.start,
          rangeEndAt: window.end,
        )
        .then((projection) {
          _loadedProjection = projection;
          return projection;
        });
  }

  void _reloadProjection() {
    _loadedProjection = null;
    _projectionFuture = _fetchProjection();
  }

  void _selectDate(DateTime value) {
    setState(() {
      _selectedDate = DateTime(value.year, value.month, value.day);
      _reloadProjection();
    });
  }

  void _setViewMode(Set<_BookingCalendarViewMode> values) {
    final next = values.isEmpty ? _viewMode : values.first;
    if (next == _viewMode) {
      return;
    }
    setState(() {
      _viewMode = next;
      _reloadProjection();
    });
  }

  void _shiftWindow(int direction) {
    final next = switch (_viewMode) {
      _BookingCalendarViewMode.day => _selectedDate.add(
        Duration(days: direction),
      ),
      _BookingCalendarViewMode.week => _selectedDate.add(
        Duration(days: 7 * direction),
      ),
      _BookingCalendarViewMode.month => DateTime(
        _selectedDate.year,
        _selectedDate.month + direction,
        _selectedDate.day,
      ),
    };
    _selectDate(next);
  }

  DateTime get _selectedStart => DateTime(
    _selectedDate.year,
    _selectedDate.month,
    _selectedDate.day,
    _selectedTime.hour,
    _selectedTime.minute,
  );

  List<int> get _timeOptions {
    final values = <int>[
      for (var minutes = 6 * 60; minutes <= 22 * 60; minutes += 15) minutes,
    ];
    final selected = _selectedTime.hour * 60 + _selectedTime.minute;
    if (!values.contains(selected)) {
      values.add(selected);
      values.sort();
    }
    return values;
  }

  List<int> get _durationOptions {
    final values = <int>[30, 45, 60, 75, 90, 120];
    if (!values.contains(_selectedDurationMinutes)) {
      values.add(_selectedDurationMinutes);
      values.sort();
    }
    return values;
  }

  _BookingCalendarAdvisoryPresentation? _selectedBackendAdvisory() {
    final projection = _loadedProjection;
    if (projection == null) {
      return null;
    }
    for (final block in projection.bookings) {
      if (!_bookingCalendarBlockMatchesSelection(
        block,
        startsAt: _selectedStart,
        durationMinutes: _selectedDurationMinutes,
      )) {
        continue;
      }
      return _bookingCalendarAdvisoryPresentation(block.advisory);
    }
    return null;
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final size = MediaQuery.sizeOf(context);
    return Semantics(
      namesRoute: true,
      label: 'Bokningskalender',
      child: Dialog(
        key: _bookingCalendarModalKey,
        insetPadding: const EdgeInsets.symmetric(horizontal: 16, vertical: 20),
        child: ConstrainedBox(
          constraints: BoxConstraints(
            maxWidth: 760,
            maxHeight: size.height * 0.92,
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Padding(
                padding: const EdgeInsets.fromLTRB(22, 20, 14, 10),
                child: Row(
                  children: [
                    Icon(
                      Icons.calendar_month_outlined,
                      color: theme.colorScheme.primary,
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: Text(
                        'Bokningskalender',
                        style: theme.textTheme.titleLarge?.copyWith(
                          fontWeight: FontWeight.w800,
                        ),
                      ),
                    ),
                    IconButton(
                      tooltip: 'Stäng',
                      onPressed: () => Navigator.of(context).pop(),
                      icon: const Icon(Icons.close),
                    ),
                  ],
                ),
              ),
              Flexible(
                child: SingleChildScrollView(
                  padding: const EdgeInsets.fromLTRB(22, 0, 22, 18),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      Text(
                        'Välj datum, starttid och längd. Samlingen sparas först när du använder den vanliga sparknappen.',
                        style: theme.textTheme.bodyMedium?.copyWith(
                          height: 1.5,
                        ),
                      ),
                      const SizedBox(height: 18),
                      Wrap(
                        spacing: 10,
                        runSpacing: 10,
                        alignment: WrapAlignment.spaceBetween,
                        crossAxisAlignment: WrapCrossAlignment.center,
                        children: [
                          SegmentedButton<_BookingCalendarViewMode>(
                            segments: const [
                              ButtonSegment(
                                value: _BookingCalendarViewMode.day,
                                label: Text('Dag'),
                                icon: Icon(Icons.today_outlined),
                              ),
                              ButtonSegment(
                                value: _BookingCalendarViewMode.week,
                                label: Text('Vecka'),
                                icon: Icon(Icons.view_week_outlined),
                              ),
                              ButtonSegment(
                                value: _BookingCalendarViewMode.month,
                                label: Text('Månad'),
                                icon: Icon(Icons.calendar_view_month_outlined),
                              ),
                            ],
                            selected: {_viewMode},
                            onSelectionChanged: _setViewMode,
                          ),
                          Row(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              IconButton.outlined(
                                tooltip: 'Föregående period',
                                onPressed: () => _shiftWindow(-1),
                                icon: const Icon(Icons.chevron_left),
                              ),
                              const SizedBox(width: 8),
                              Text(
                                _formatBookingCalendarDateLabel(_selectedDate),
                                style: theme.textTheme.labelLarge?.copyWith(
                                  fontWeight: FontWeight.w800,
                                ),
                              ),
                              const SizedBox(width: 8),
                              IconButton.outlined(
                                tooltip: 'Nästa period',
                                onPressed: () => _shiftWindow(1),
                                icon: const Icon(Icons.chevron_right),
                              ),
                            ],
                          ),
                        ],
                      ),
                      const SizedBox(height: 16),
                      LayoutBuilder(
                        builder: (context, constraints) {
                          final wide = constraints.maxWidth >= 640;
                          final datePicker = _BookingCalendarDatePicker(
                            selectedDate: _selectedDate,
                            onDateChanged: _selectDate,
                          );
                          final selectors = _BookingCalendarSelectionFields(
                            selectedTime: _selectedTime,
                            selectedDurationMinutes: _selectedDurationMinutes,
                            timeOptions: _timeOptions,
                            durationOptions: _durationOptions,
                            onTimeChanged: (value) {
                              if (value == null) {
                                return;
                              }
                              setState(() {
                                _selectedTime = TimeOfDay(
                                  hour: value ~/ 60,
                                  minute: value % 60,
                                );
                              });
                            },
                            onDurationChanged: (value) {
                              setState(() {
                                _selectedDurationMinutes = value;
                              });
                            },
                          );
                          if (!wide) {
                            return Column(
                              crossAxisAlignment: CrossAxisAlignment.stretch,
                              children: [
                                datePicker,
                                const SizedBox(height: 14),
                                selectors,
                              ],
                            );
                          }
                          return Row(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Expanded(child: datePicker),
                              const SizedBox(width: 16),
                              Expanded(child: selectors),
                            ],
                          );
                        },
                      ),
                      const SizedBox(height: 18),
                      FutureBuilder<BookingCalendarProjection>(
                        future: _projectionFuture,
                        builder: (context, snapshot) {
                          if (snapshot.connectionState !=
                              ConnectionState.done) {
                            return const _BookingCalendarProjectionLoading();
                          }
                          if (snapshot.hasError || snapshot.data == null) {
                            return _BookingCalendarProjectionError(
                              onRetry: () {
                                setState(_reloadProjection);
                              },
                            );
                          }
                          return _BookingCalendarProjectionPanel(
                            projection: snapshot.data!,
                          );
                        },
                      ),
                    ],
                  ),
                ),
              ),
              const Divider(height: 1),
              Padding(
                padding: const EdgeInsets.fromLTRB(18, 12, 18, 16),
                child: Wrap(
                  spacing: 10,
                  runSpacing: 10,
                  alignment: WrapAlignment.end,
                  children: [
                    TextButton(
                      key: _bookingCalendarCancelKey,
                      onPressed: () => Navigator.of(context).pop(),
                      child: const Text('Avbryt'),
                    ),
                    FilledButton.icon(
                      key: _bookingCalendarConfirmKey,
                      onPressed: () {
                        Navigator.of(context).pop(
                          _BookingCalendarSelection(
                            startsAt: _selectedStart,
                            durationMinutes: _selectedDurationMinutes,
                            advisory: _selectedBackendAdvisory(),
                          ),
                        );
                      },
                      icon: const Icon(Icons.check_outlined),
                      label: const Text('Använd tid'),
                    ),
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _BookingCalendarDatePicker extends StatelessWidget {
  const _BookingCalendarDatePicker({
    required this.selectedDate,
    required this.onDateChanged,
  });

  final DateTime selectedDate;
  final ValueChanged<DateTime> onDateChanged;

  @override
  Widget build(BuildContext context) {
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.black.withValues(alpha: 0.04),
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: Colors.white.withValues(alpha: 0.12)),
      ),
      child: CalendarDatePicker(
        initialDate: selectedDate,
        firstDate: DateTime(2020),
        lastDate: DateTime(2035, 12, 31),
        onDateChanged: onDateChanged,
      ),
    );
  }
}

class _BookingCalendarSelectionFields extends StatelessWidget {
  const _BookingCalendarSelectionFields({
    required this.selectedTime,
    required this.selectedDurationMinutes,
    required this.timeOptions,
    required this.durationOptions,
    required this.onTimeChanged,
    required this.onDurationChanged,
  });

  final TimeOfDay selectedTime;
  final int selectedDurationMinutes;
  final List<int> timeOptions;
  final List<int> durationOptions;
  final ValueChanged<int?> onTimeChanged;
  final ValueChanged<int> onDurationChanged;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final selectedMinutes = selectedTime.hour * 60 + selectedTime.minute;
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.06),
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: Colors.white.withValues(alpha: 0.12)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              'Vald samlingstid',
              style: theme.textTheme.titleMedium?.copyWith(
                fontWeight: FontWeight.w800,
              ),
            ),
            const SizedBox(height: 14),
            DropdownButtonFormField<int>(
              key: _bookingCalendarTimeFieldKey,
              initialValue: selectedMinutes,
              decoration: const InputDecoration(
                labelText: 'Starttid',
                border: OutlineInputBorder(),
              ),
              items: [
                for (final minutes in timeOptions)
                  DropdownMenuItem<int>(
                    value: minutes,
                    child: Text(_formatBookingCalendarClockMinutes(minutes)),
                  ),
              ],
              onChanged: onTimeChanged,
            ),
            const SizedBox(height: 16),
            Text(
              'Längd',
              style: theme.textTheme.labelLarge?.copyWith(
                fontWeight: FontWeight.w800,
              ),
            ),
            const SizedBox(height: 10),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                for (final duration in durationOptions)
                  ChoiceChip(
                    label: Text('$duration min'),
                    selected: duration == selectedDurationMinutes,
                    onSelected: (_) => onDurationChanged(duration),
                  ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

class _BookingCalendarProjectionLoading extends StatelessWidget {
  const _BookingCalendarProjectionLoading();

  @override
  Widget build(BuildContext context) {
    return const Center(
      child: Padding(
        padding: EdgeInsets.all(18),
        child: CircularProgressIndicator(),
      ),
    );
  }
}

class _BookingCalendarProjectionError extends StatelessWidget {
  const _BookingCalendarProjectionError({required this.onRetry});

  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return DecoratedBox(
      decoration: BoxDecoration(
        color: theme.colorScheme.errorContainer.withValues(alpha: 0.26),
        borderRadius: BorderRadius.circular(18),
        border: Border.all(
          color: theme.colorScheme.error.withValues(alpha: 0.24),
        ),
      ),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Row(
          children: [
            Icon(Icons.error_outline, color: theme.colorScheme.error),
            const SizedBox(width: 10),
            const Expanded(child: Text('Kalendern kunde inte hämtas just nu.')),
            TextButton(onPressed: onRetry, child: const Text('Försök igen')),
          ],
        ),
      ),
    );
  }
}

class _BookingCalendarProjectionPanel extends StatelessWidget {
  const _BookingCalendarProjectionPanel({required this.projection});

  final BookingCalendarProjection projection;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return DecoratedBox(
      key: _bookingCalendarProjectionKey,
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.06),
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: Colors.white.withValues(alpha: 0.12)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              _formatBookingCalendarWindowLabel(projection),
              style: theme.textTheme.titleMedium?.copyWith(
                fontWeight: FontWeight.w800,
              ),
            ),
            const SizedBox(height: 12),
            if (projection.bookings.isEmpty)
              Text(
                'Inga bokningar i den valda perioden.',
                style: theme.textTheme.bodyMedium?.copyWith(height: 1.45),
              )
            else
              ListView.separated(
                shrinkWrap: true,
                physics: const NeverScrollableScrollPhysics(),
                itemCount: projection.bookings.length,
                separatorBuilder: (context, index) => const SizedBox(height: 8),
                itemBuilder: (context, index) {
                  return _BookingCalendarBlockTile(
                    block: projection.bookings[index],
                  );
                },
              ),
          ],
        ),
      ),
    );
  }
}

class _BookingCalendarBlockTile extends StatelessWidget {
  const _BookingCalendarBlockTile({required this.block});

  final BookingCalendarBlock block;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isOwnBooking = block.ownership == 'current_teacher';
    final color = isOwnBooking
        ? theme.colorScheme.primary
        : theme.colorScheme.secondary;
    final advisory = _bookingCalendarAdvisoryPresentation(block.advisory);
    return DecoratedBox(
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.10),
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: color.withValues(alpha: 0.20)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Row(
          children: [
            Icon(Icons.event_note_outlined, color: color),
            const SizedBox(width: 10),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    _formatBookingCalendarBlockWindow(block),
                    style: theme.textTheme.bodyMedium?.copyWith(
                      fontWeight: FontWeight.w800,
                    ),
                  ),
                  const SizedBox(height: 3),
                  Text(
                    isOwnBooking ? 'Egen bokning' : 'Annan lärare',
                    style: theme.textTheme.bodySmall?.copyWith(
                      color: theme.colorScheme.onSurface.withValues(
                        alpha: 0.70,
                      ),
                    ),
                  ),
                  if (advisory != null) ...[
                    const SizedBox(height: 8),
                    _BookingCalendarAdvisoryBadge(advisory: advisory),
                  ],
                ],
              ),
            ),
            Text(
              '${block.durationMinutes} min',
              style: theme.textTheme.labelLarge?.copyWith(
                fontWeight: FontWeight.w800,
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _BookingCalendarAdvisoryBadge extends StatelessWidget {
  const _BookingCalendarAdvisoryBadge({required this.advisory});

  final _BookingCalendarAdvisoryPresentation advisory;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final color = _bookingCalendarAdvisoryColor(theme, advisory);
    return Semantics(
      label: advisory.label,
      child: DecoratedBox(
        decoration: BoxDecoration(
          color: color.withValues(alpha: 0.10),
          borderRadius: BorderRadius.circular(999),
          border: Border.all(color: color.withValues(alpha: 0.18)),
        ),
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 5),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(advisory.icon, size: 15, color: color),
              const SizedBox(width: 6),
              Text(
                advisory.label,
                style: theme.textTheme.labelSmall?.copyWith(
                  color: theme.colorScheme.onSurface.withValues(alpha: 0.78),
                  fontWeight: FontWeight.w800,
                  letterSpacing: 0,
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _AudienceConfirmationDialog extends StatelessWidget {
  const _AudienceConfirmationDialog({
    required this.preview,
    required this.isUpdate,
    this.difference,
  });

  final StudioGatheringAudiencePreview preview;

  final bool isUpdate;

  final StudioGatheringAudienceDifference? difference;

  String? get _driftLine {
    final moved = difference;
    if (moved == null) {
      return null;
    }
    final parts = <String>[];
    if (moved.addedLearnerCount > 0) {
      parts.add('${moved.addedLearnerCount} har tillkommit');
    }
    if (moved.removedLearnerCount > 0) {
      parts.add('${moved.removedLearnerCount} har fallit bort');
    }
    if (parts.isEmpty) {
      return 'Målgruppen ändrades medan du läste den. Inget sparades.';
    }
    final classrooms = <String>[
      ...moved.addedClassroomLabels,
      ...moved.removedClassroomLabels,
    ];
    final where = classrooms.isEmpty ? '' : ' (${classrooms.join(', ')})';
    return 'Målgruppen ändrades medan du läste den: ${parts.join(' och ')}'
        '$where. Inget sparades.';
  }

  String get _headline {
    if (preview.isRegisteredInvitation) {
      return '${preview.learnerCount} registrerade konton bjuds in till livelektionen.';
    }
    if (preview.learnerCount == 0) {
      return 'Ingen elev får den här samlingen.';
    }
    if (preview.learnerCount == 1) {
      return '1 elev får den här samlingen.';
    }
    return '${preview.learnerCount} elever får den här samlingen.';
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final classrooms = preview.classrooms;
    final drift = _driftLine;
    return Semantics(
      namesRoute: true,
      label: 'Bekräfta målgrupp',
      child: AlertDialog(
        key: _audienceConfirmationDialogKey,
        title: Text(
          drift == null ? 'Så här blir målgruppen' : 'Målgruppen har ändrats',
        ),
        content: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              if (drift != null) ...[
                Text(
                  drift,
                  key: _audienceConfirmationDriftKey,
                  style: theme.textTheme.bodyMedium?.copyWith(
                    fontWeight: FontWeight.w600,
                  ),
                ),
                const SizedBox(height: 12),
              ],
              Text(_headline, style: theme.textTheme.titleMedium),
              if (preview.isCurrentClassroomFallback) ...[
                const SizedBox(height: 8),
                Text(
                  'Du har inte valt någon målgrupp, så samlingen går bara till '
                  'det här klassrummet.',
                  style: theme.textTheme.bodyMedium,
                ),
              ],
              if (preview.purchaseSourcedLearnerCount > 0) ...[
                const SizedBox(height: 8),
                Text(
                  '${preview.purchaseSourcedLearnerCount} av dem har betalat '
                  'för sin kurs.',
                  style: theme.textTheme.bodyMedium?.copyWith(
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ],
              if (classrooms.isNotEmpty) ...[
                const SizedBox(height: 16),
                Text('Från dessa klassrum:', style: theme.textTheme.labelLarge),
                const SizedBox(height: 4),
                for (final classroom in classrooms)
                  Padding(
                    key: ValueKey<String>(
                      'gathering-audience-confirmation-classroom-'
                      '${classroom.classroomId}',
                    ),
                    padding: const EdgeInsets.symmetric(vertical: 2),
                    child: Text(
                      '${classroom.label.isEmpty ? 'Klassrum' : classroom.label}'
                      ' — ${classroom.learnerCount} elever',
                      style: theme.textTheme.bodyMedium,
                    ),
                  ),
              ],
            ],
          ),
        ),
        actions: [
          TextButton(
            key: _audienceConfirmationCancelKey,
            onPressed: () => Navigator.of(context).pop(false),
            child: const Text('Tillbaka'),
          ),
          FilledButton(
            key: _audienceConfirmationConfirmKey,
            onPressed: () => Navigator.of(context).pop(true),
            child: Text(
              isUpdate ? 'Ja, uppdatera samlingen' : 'Ja, skapa samlingen',
            ),
          ),
        ],
      ),
    );
  }
}

class _BookingCalendarAdvisoryDialog extends StatelessWidget {
  const _BookingCalendarAdvisoryDialog({required this.advisory});

  final _BookingCalendarAdvisoryPresentation advisory;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final color = _bookingCalendarAdvisoryColor(theme, advisory);
    return Semantics(
      namesRoute: true,
      label: advisory.dialogTitle,
      child: AlertDialog(
        key: _bookingCalendarAdvisoryDialogKey,
        icon: Icon(advisory.icon, color: color),
        title: Text(advisory.dialogTitle),
        content: Text(advisory.dialogBody),
        actions: [
          TextButton(
            key: _bookingCalendarAdvisoryCancelKey,
            onPressed: () => Navigator.of(context).pop(false),
            child: const Text('Avbryt'),
          ),
          FilledButton(
            key: _bookingCalendarAdvisoryContinueKey,
            onPressed: () => Navigator.of(context).pop(true),
            child: Text(advisory.continueLabel),
          ),
        ],
      ),
    );
  }
}

class _TeacherClassroomTextField extends StatelessWidget {
  const _TeacherClassroomTextField({
    super.key,
    required this.controller,
    required this.enabled,
    required this.label,
    required this.hintText,
    this.minLines = 1,
    this.maxLines = 1,
    this.maxLength,
    this.keyboardType,
  });

  final TextEditingController controller;
  final bool enabled;
  final String label;
  final String hintText;
  final int minLines;
  final int maxLines;
  final int? maxLength;
  final TextInputType? keyboardType;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return TextField(
      controller: controller,
      enabled: enabled,
      minLines: minLines,
      maxLines: maxLines,
      maxLength: maxLength,
      keyboardType: keyboardType,
      decoration: InputDecoration(
        labelText: label,
        hintText: hintText,
        filled: true,
        fillColor: Colors.white.withValues(alpha: 0.08),
        border: OutlineInputBorder(
          borderRadius: BorderRadius.circular(18),
          borderSide: BorderSide(color: Colors.white.withValues(alpha: 0.12)),
        ),
        enabledBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(18),
          borderSide: BorderSide(color: Colors.white.withValues(alpha: 0.12)),
        ),
        focusedBorder: OutlineInputBorder(
          borderRadius: BorderRadius.circular(18),
          borderSide: BorderSide(color: theme.colorScheme.primary),
        ),
      ),
    );
  }
}

class _LiveLifecycleControls extends ConsumerStatefulWidget {
  const _LiveLifecycleControls({
    required this.payload,
    this.activeTeaching = false,
  });

  final ClassroomEntryViewPayload payload;
  final bool activeTeaching;

  @override
  ConsumerState<_LiveLifecycleControls> createState() =>
      _LiveLifecycleControlsState();
}

class _LiveLifecycleControlsState extends ConsumerState<_LiveLifecycleControls>
    with LiveClassroomReloadGuardOwner<_LiveLifecycleControls> {
  StudioClassroomLiveLifecycleResult? _latestResult;
  String? _runningAction;
  String? _transitionFailure;
  String? _closingFailure;

  @override
  Set<LiveClassroomReloadBlocker> get reloadBlockers => {
    if (_runningAction != null) LiveClassroomReloadBlocker.operation,
    if (!_reloadKnownLiveStates.contains(_liveState.state.trim()))
      LiveClassroomReloadBlocker.unknown,
    if (_teacherLiveLessonHasStarted(_liveState.state))
      LiveClassroomReloadBlocker.live,
  };

  ClassroomLiveState get _liveState =>
      _latestResult?.liveState ?? widget.payload.liveState;

  List<String> get _allowedActions =>
      _latestResult?.allowedActions ?? widget.payload.liveState.allowedActions;

  String? get _gatheringId {
    final id = _liveState.gatheringId?.trim();
    return id == null || id.isEmpty ? null : id;
  }

  @override
  void didUpdateWidget(covariant _LiveLifecycleControls oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.payload.liveState != widget.payload.liveState) {
      _latestResult = null;
      _transitionFailure = null;
      _closingFailure = null;
    }
  }

  Future<void> _submit(String action) =>
      withReloadOperation(() => _submitGuarded(action));

  Future<void> _submitGuarded(String action) async {
    final gatheringId = _gatheringId;
    if (_runningAction != null || gatheringId == null) {
      return;
    }
    setState(() {
      _runningAction = action;
      if (action == 'start_live') {
        _transitionFailure = null;
      } else if (action == 'end_live') {
        _closingFailure = null;
      }
    });
    if (action == 'start_live') {
      _observeLiveTransition('live_classroom_transition_requested');
    } else if (action == 'end_live') {
      _observeClassroomClosing('lesson_ending_requested');
    }
    try {
      final repo = ref.read(studioRepositoryProvider);
      final requestId =
          'teacher_${action}_${DateTime.now().toUtc().microsecondsSinceEpoch}';
      final result = switch (action) {
        'start_live' => await repo.startLive(
          classroomId: widget.payload.classroomId,
          gatheringId: gatheringId,
          requestId: requestId,
          reasonCode: 'teacher_live_start',
        ),
        'end_live' => await repo.endLive(
          classroomId: widget.payload.classroomId,
          gatheringId: gatheringId,
          requestId: requestId,
          reasonCode: 'teacher_live_end',
        ),
        'abort_live' => await repo.abortLive(
          classroomId: widget.payload.classroomId,
          gatheringId: gatheringId,
          requestId: requestId,
          reasonCode: 'teacher_live_abort',
        ),
        _ => throw StateError('Unsupported live action'),
      };
      if (!mounted) {
        return;
      }
      setState(() => _latestResult = result);
      if (action == 'start_live') {
        _observeLiveTransition(
          'live_classroom_transition_accepted',
          liveState: result.liveState,
        );
        _observeLiveTransition(
          'live_classroom_projection_updated',
          liveState: result.liveState,
        );
        if (_isLiveClassroomTeachingState(result.liveState.state)) {
          _observeLiveTransition(
            'live_classroom_transition_completed',
            liveState: result.liveState,
          );
        }
      } else if (action == 'end_live') {
        _observeClassroomClosing(
          'lesson_ending_accepted',
          liveState: result.liveState,
        );
        _observeClassroomClosing(
          'lesson_ending_projection_updated',
          liveState: result.liveState,
        );
        _observeClassroomClosing(
          'recording_processing_continued',
          liveState: result.liveState,
          outcome: _recordingStatusIsProcessing(widget.payload.recording.state)
              ? 'pending'
              : 'success',
        );
        if (result.liveState.state == 'ended') {
          _observeClassroomClosing('lesson_ended', liveState: result.liveState);
        }
      }
      ref.invalidate(classroomEntryViewProvider(widget.payload.classroomId));
      final messenger = ScaffoldMessenger.of(context)..clearSnackBars();
      messenger.showSnackBar(
        SnackBar(content: Text(_liveActionSuccess(action))),
      );
    } catch (error) {
      if (!mounted) {
        return;
      }
      if (action == 'start_live') {
        setState(() => _transitionFailure = 'Klassrummet kunde inte börja.');
        _observeLiveTransition(
          'live_classroom_transition_failed',
          outcome: 'failure',
          severity: ObservabilitySeverity.warning,
          error: error,
        );
      } else if (action == 'end_live') {
        setState(() => _closingFailure = 'Klassrummet kunde inte avslutas.');
        _observeClassroomClosing(
          'lesson_ending_failed',
          outcome: 'failure',
          severity: ObservabilitySeverity.warning,
          error: error,
        );
      }
      final messenger = ScaffoldMessenger.of(context)..clearSnackBars();
      messenger.showSnackBar(
        SnackBar(content: Text(_liveActionFailure(action))),
      );
    } finally {
      if (mounted) {
        setState(() => _runningAction = null);
      }
    }
  }

  void _observeLiveTransition(
    String eventName, {
    ClassroomLiveState? liveState,
    String outcome = 'success',
    String severity = ObservabilitySeverity.info,
    Object? error,
  }) {
    final state = liveState ?? _liveState;
    AveliObservability.emit(
      eventName: eventName,
      category: ObservabilityCategory.media,
      phase: 'live_classroom_transition',
      owner: 'teacher_live_transition',
      outcome: outcome,
      severity: severity,
      data: <String, Object?>{
        'teacher_intent': 'go_live',
        'live_state': state.state,
        'waiting_room_state': widget.payload.waitingRoom.state,
        'waiting_room_reason_code': widget.payload.waitingRoom.reasonCode,
        'allowed_action_count': state.allowedActions.length,
        if (error != null)
          'failure_class': AveliObservability.failureClass(error),
      },
    );
  }

  void _observeClassroomClosing(
    String eventName, {
    ClassroomLiveState? liveState,
    String outcome = 'success',
    String severity = ObservabilitySeverity.info,
    Object? error,
  }) {
    final state = liveState ?? _liveState;
    AveliObservability.emit(
      eventName: eventName,
      category: ObservabilityCategory.media,
      phase: 'live_classroom_closing',
      owner: 'teacher_classroom_closing',
      outcome: outcome,
      severity: severity,
      data: <String, Object?>{
        'teacher_intent': 'end_lesson',
        'live_state': state.state,
        'waiting_room_state': widget.payload.waitingRoom.state,
        'recording_state': widget.payload.recording.state,
        'recording_processing_continues': _recordingStatusIsProcessing(
          widget.payload.recording.state,
        ),
        'provider_visible': false,
        'transport_visible': false,
        'replay_mutation': false,
        'recording_artifact_mutation': false,
        if (error != null)
          'failure_class': AveliObservability.failureClass(error),
      },
    );
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final liveState = _liveState;
    final actions = _allowedActions;
    final showTransitionOverlay =
        _runningAction == 'start_live' || _transitionFailure != null;
    final showClosingOverlay =
        _runningAction == 'end_live' || _closingFailure != null;
    if (widget.activeTeaching) {
      return _buildActiveTeachingControl(
        context: context,
        liveState: liveState,
        actions: actions,
        showClosingOverlay: showClosingOverlay,
      );
    }
    return Stack(
      children: [
        ExcludeFocus(
          excluding: showTransitionOverlay || showClosingOverlay,
          child: ExcludeSemantics(
            excluding: showTransitionOverlay || showClosingOverlay,
            child: GlassCard(
              key: _liveLifecycleControlsKey,
              padding: const EdgeInsets.all(22),
              opacity: 0.12,
              borderColor: Colors.white.withValues(alpha: 0.12),
              child: LayoutBuilder(
                builder: (context, constraints) {
                  final wide =
                      constraints.maxWidth >=
                          _teacherClassroomPanelBreakpoint &&
                      !_teacherClassroomUsesLargeText(context);
                  final status = _LiveStatusPanel(liveState: liveState);
                  final controls = _LiveActionPanel(
                    allowedActions: actions,
                    runningAction: _runningAction,
                    canSubmit: _gatheringId != null,
                    onSubmit: _submit,
                  );
                  return Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          Icon(
                            Icons.waves_outlined,
                            color: theme.colorScheme.primary,
                          ),
                          const SizedBox(width: 10),
                          Expanded(
                            child: Text(
                              _liveLifecycleControlsTitle(liveState.state),
                              style: theme.textTheme.titleLarge?.copyWith(
                                fontWeight: FontWeight.w800,
                              ),
                            ),
                          ),
                        ],
                      ),
                      const SizedBox(height: 8),
                      Text(
                        _liveLifecycleControlsHelp(liveState.state),
                        style: theme.textTheme.bodyMedium?.copyWith(
                          height: 1.5,
                        ),
                      ),
                      const SizedBox(height: 18),
                      if (wide)
                        Row(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Expanded(child: status),
                            const SizedBox(width: 18),
                            Expanded(child: controls),
                          ],
                        )
                      else
                        Column(
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          children: [
                            status,
                            const SizedBox(height: 16),
                            controls,
                          ],
                        ),
                    ],
                  );
                },
              ),
            ),
          ),
        ),
        if (showTransitionOverlay)
          Positioned.fill(
            child: _LiveClassroomTransitionOverlay(
              running: _runningAction == 'start_live',
              failureMessage: _transitionFailure,
              liveState: liveState.state,
              canRetry:
                  _runningAction == null &&
                  _transitionFailure != null &&
                  actions.contains('start_live') &&
                  _gatheringId != null,
              onRetry: () => _submit('start_live'),
            ),
          ),
        if (showClosingOverlay)
          Positioned.fill(
            child: _LiveClassroomClosingOverlay(
              running: _runningAction == 'end_live',
              failureMessage: _closingFailure,
              liveState: liveState.state,
              canRetry:
                  _runningAction == null &&
                  _closingFailure != null &&
                  actions.contains('end_live') &&
                  _gatheringId != null,
              onRetry: () => _submit('end_live'),
            ),
          ),
      ],
    );
  }

  Widget _buildActiveTeachingControl({
    required BuildContext context,
    required ClassroomLiveState liveState,
    required List<String> actions,
    required bool showClosingOverlay,
  }) {
    if (showClosingOverlay) {
      return KeyedSubtree(
        key: _liveLifecycleControlsKey,
        child: _LiveClassroomClosingOverlay(
          running: _runningAction == 'end_live',
          failureMessage: _closingFailure,
          liveState: liveState.state,
          canRetry:
              _runningAction == null &&
              _closingFailure != null &&
              actions.contains('end_live') &&
              _gatheringId != null,
          onRetry: () => _submit('end_live'),
        ),
      );
    }
    if (!actions.contains('end_live')) {
      return KeyedSubtree(
        key: _liveLifecycleControlsKey,
        child: Text(
          _liveLifecycleControlsTitle(liveState.state),
          textAlign: TextAlign.end,
          style: Theme.of(
            context,
          ).textTheme.labelLarge?.copyWith(fontWeight: FontWeight.w800),
        ),
      );
    }
    final canEnd = _runningAction == null && _gatheringId != null;
    return KeyedSubtree(
      key: _liveLifecycleControlsKey,
      child: Align(
        alignment: Alignment.centerRight,
        child: Tooltip(
          message: canEnd
              ? 'Avsluta lektionen när undervisningen är färdig'
              : 'Lektionen kan inte avslutas här just nu',
          child: OutlinedButton.icon(
            key: _liveLifecyclePrimaryActionKey,
            onPressed: canEnd ? () => _submit('end_live') : null,
            style: OutlinedButton.styleFrom(
              minimumSize: const Size(0, 48),
              padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 10),
              foregroundColor: Theme.of(context).colorScheme.error,
              side: BorderSide(
                color: Theme.of(
                  context,
                ).colorScheme.error.withValues(alpha: 0.42),
              ),
            ),
            icon: const Icon(Icons.stop_circle_outlined),
            label: const Text('Avsluta lektion'),
          ),
        ),
      ),
    );
  }
}

class _TeacherLiveJoinReadinessWorkspace extends ConsumerStatefulWidget {
  const _TeacherLiveJoinReadinessWorkspace({required this.payload});

  final ClassroomEntryViewPayload payload;

  @override
  ConsumerState<_TeacherLiveJoinReadinessWorkspace> createState() =>
      _TeacherLiveJoinReadinessWorkspaceState();
}

class _TeacherLiveJoinReadinessWorkspaceState
    extends ConsumerState<_TeacherLiveJoinReadinessWorkspace>
    with LiveClassroomReloadGuardOwner<_TeacherLiveJoinReadinessWorkspace> {
  @override
  Set<LiveClassroomReloadBlocker> get reloadBlockers => {
    if (_teacherLiveLessonHasStarted(widget.payload.liveState.state))
      LiveClassroomReloadBlocker.live,
  };
  String? _drivenGatheringId;

  bool _reloadRequested = false;

  LiveClassroomJoinKey get _joinKey {
    return (
      classroomId: widget.payload.classroomId,
      gatheringId: widget.payload.liveState.gatheringId!,
    );
  }

  bool get _tokenEligible => _isTeacherTokenEligibleLiveState(
    widget.payload.liveState.state,
    widget.payload.liveState.reasonCode,
  );

  @override
  void initState() {
    super.initState();
    _scheduleConnect();
  }

  @override
  void didUpdateWidget(covariant _TeacherLiveJoinReadinessWorkspace oldWidget) {
    super.didUpdateWidget(oldWidget);
    _scheduleConnect();
  }

  void _scheduleConnect() {
    if (!_teacherLiveLessonHasStarted(widget.payload.liveState.state)) return;
    if (!_tokenEligible) return;
    final gatheringId = widget.payload.liveState.gatheringId;
    if (gatheringId == null || _drivenGatheringId == gatheringId) return;
    _drivenGatheringId = gatheringId;
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      unawaited(_connect(userInitiated: false));
    });
  }

  Future<void> _connect({required bool userInitiated}) async {
    final provider = liveClassroomTeacherJoinControllerProvider(_joinKey);
    final current = ref.read(provider);
    if (userInitiated
        ? !current.canJoin
        : current.phase != LiveClassroomJoinPhase.idle) {
      return;
    }
    if (!_tokenEligible) {
      ref
          .read(provider.notifier)
          .reportBlockedAttempt(
            reasonCode:
                'live_classroom_join.live_state_not_eligible:'
                '${widget.payload.liveState.state}',
          );
      _observe('teacher_live_join_blocked');
      return;
    }
    _observe('teacher_live_join_requested');
    await ref.read(provider.notifier).join();
    if (!mounted) return;
    final next = ref.read(provider);
    if (next.isJoined) {
      _observe('teacher_live_transport_connected', joinState: next);
      _observe('teacher_live_joined', joinState: next);
    } else if (next.phase == LiveClassroomJoinPhase.failed) {
      _observe(
        'teacher_live_transport_unavailable',
        joinState: next,
        outcome: 'failure',
        severity: ObservabilitySeverity.warning,
      );
    }
  }

  void _observe(
    String eventName, {
    LiveClassroomJoinState? joinState,
    String outcome = 'success',
    String severity = ObservabilitySeverity.info,
  }) {
    AveliObservability.emit(
      eventName: eventName,
      category: ObservabilityCategory.media,
      phase: 'live_classroom_join',
      owner: 'teacher_live_join',
      outcome: outcome,
      severity: severity,
      data: <String, Object?>{
        'audience': 'teacher',
        'live_state': widget.payload.liveState.state,
        'waiting_room_state': widget.payload.waitingRoom.state,
        'gathering_id': widget.payload.liveState.gatheringId,
        'join_state': joinState?.phase.name ?? 'joining',
        'join_reason_code': joinState?.failureReasonCode,
      },
    );
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final joinState = ref.watch(
      liveClassroomTeacherJoinControllerProvider(_joinKey),
    );
    final presentation = _TeacherLiveJoinReadinessPresentation.from(
      joinState: joinState,
      liveStateClosing: _isTeacherLiveClosingPastGrace(
        widget.payload.liveState.state,
        widget.payload.liveState.reasonCode,
      ),
      lessonHasStarted: _teacherLiveLessonHasStarted(
        widget.payload.liveState.state,
      ),
    );
    if (presentation.state == _TeacherLiveJoinReadinessState.notStarted) {
      return const SizedBox.shrink();
    }
    final accent = _teacherLiveJoinReadinessAccent(theme, presentation.state);
    final showRetry = presentation.retryable && joinState.canJoin;
    final reload = showRetry
        ? ref.watch(liveClassroomTeacherReloadProvider)
        : null;
    return Semantics(
      container: true,
      explicitChildNodes: true,
      role: SemanticsRole.status,
      label: '${presentation.title}. ${presentation.body}',
      child: GlassCard(
        key: _teacherLiveJoinReadinessKey,
        padding: const EdgeInsets.all(22),
        opacity: 0.12,
        borderColor: Colors.white.withValues(alpha: 0.12),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                if (joinState.isJoining)
                  const SizedBox.square(
                    dimension: 18,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  )
                else
                  Icon(presentation.icon, color: accent),
                const SizedBox(width: 10),
                Expanded(
                  child: Text(
                    presentation.title,
                    style: theme.textTheme.titleLarge?.copyWith(
                      fontWeight: FontWeight.w800,
                    ),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 8),
            Text(
              presentation.body,
              style: theme.textTheme.bodyMedium?.copyWith(height: 1.5),
            ),
            if (showRetry) ...[
              const SizedBox(height: 16),
              Wrap(
                spacing: 12,
                runSpacing: 12,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  GradientButton.tonal(
                    key: _teacherLiveJoinReadinessActionKey,
                    autofocus: true,
                    onPressed: () => unawaited(_connect(userInitiated: true)),
                    child: const Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Icon(Icons.refresh, size: 18),
                        SizedBox(width: 8),
                        Flexible(
                          child: Text(
                            'Försök igen',
                            textAlign: TextAlign.center,
                          ),
                        ),
                      ],
                    ),
                  ),
                  if (reload != null)
                    OutlinedButton(
                      key: _teacherLiveJoinReloadActionKey,
                      style: OutlinedButton.styleFrom(
                        minimumSize: const Size(48, 48),
                      ),
                      onPressed: _reloadRequested
                          ? null
                          : () {
                              setState(() => _reloadRequested = true);
                              reload();
                            },
                      child: const Text(liveClassroomTeacherReloadLabel),
                    ),
                ],
              ),
            ],
          ],
        ),
      ),
    );
  }
}

class _TeacherSharedLiveClassroomWorkspace extends ConsumerStatefulWidget {
  const _TeacherSharedLiveClassroomWorkspace({
    required this.payload,
    this.recordingEdge,
  });

  final ClassroomEntryViewPayload payload;
  final Widget? recordingEdge;

  @override
  ConsumerState<_TeacherSharedLiveClassroomWorkspace> createState() =>
      _TeacherSharedLiveClassroomWorkspaceState();
}

const _teacherLiveRefreshInterval = Duration(seconds: 15);

class _TeacherSharedLiveClassroomWorkspaceState
    extends ConsumerState<_TeacherSharedLiveClassroomWorkspace> {
  late String _snapshotKey;
  Timer? _refreshTimer;

  @override
  void initState() {
    super.initState();
    _snapshotKey = _teacherSharedLiveSnapshotKey(widget.payload);
    _observe('teacher_live_joined');
    _observe('teacher_live_shared_classroom_active');
    _refreshTimer = Timer.periodic(_teacherLiveRefreshInterval, (_) {
      if (!mounted) {
        return;
      }
      ref.invalidate(classroomEntryViewProvider(widget.payload.classroomId));
    });
  }

  @override
  void dispose() {
    _refreshTimer?.cancel();
    _refreshTimer = null;
    super.dispose();
  }

  @override
  void didUpdateWidget(
    covariant _TeacherSharedLiveClassroomWorkspace oldWidget,
  ) {
    super.didUpdateWidget(oldWidget);
    final nextKey = _teacherSharedLiveSnapshotKey(widget.payload);
    if (nextKey != _snapshotKey) {
      _snapshotKey = nextKey;
      _observe('teacher_live_participant_presence_changed');
    }
  }

  void _observe(String eventName) {
    final participants = widget.payload.waitingRoom.participants;
    AveliObservability.emit(
      eventName: eventName,
      category: ObservabilityCategory.media,
      phase: 'live_classroom_shared_workspace',
      owner: 'teacher_shared_live_classroom',
      outcome: 'success',
      data: <String, Object?>{
        'audience': 'teacher',
        'live_state': widget.payload.liveState.state,
        'gathering_state': widget.payload.nextGathering.state,
        'teacher_board_state': widget.payload.teacherBoard.state,
        'conversation_state': widget.payload.conversation.state,
        'course_material_state': widget.payload.courseMaterial.state,
        'expected_count': participants.expectedCount,
        'joined_count': participants.joinedCount,
        'ready_count': participants.readyCount,
        'waiting_count': participants.waitingCount,
        'pending_count': participants.pendingCount,
      },
    );
  }

  @override
  Widget build(BuildContext context) {
    final registerEnabled = ref.watch(
      liveConversationRegisterFeatureFlagProvider,
    );
    final conversationSurface = _TeacherSharedLiveConversationSurface(
      key: _teacherSharedLiveConversationSlotKey,
      payload: widget.payload,
    );
    return Semantics(
      container: true,
      explicitChildNodes: true,
      liveRegion: true,
      label: 'Du är i liveklassrummet.',
      child: GlassCard(
        key: _teacherSharedLiveWorkspaceKey,
        padding: EdgeInsets.zero,
        opacity: 0.14,
        borderColor: Colors.white.withValues(alpha: 0.14),
        child: LayoutBuilder(
          builder: (context, constraints) {
            final wide =
                constraints.maxWidth >= _teacherClassroomPanelBreakpoint &&
                !_teacherClassroomUsesLargeText(context);
            final teacherVideo = _TeacherSharedLiveTeacherVideo(
              payload: widget.payload,
            );
            final liveRecordingEdge = widget.recordingEdge == null
                ? null
                : KeyedSubtree(
                    key: _teacherRecordingLiveEdgeKey,
                    child: widget.recordingEdge!,
                  );
            final connectionSurfaces = <Widget>[
              LiveClassroomConnectionFeedback(
                classroomId: widget.payload.classroomId,
                audience: LiveClassroomConnectionFeedbackAudience.teacher,
                padding: const EdgeInsets.fromLTRB(12, 12, 12, 0),
              ),
              Padding(
                padding: const EdgeInsets.fromLTRB(12, 12, 12, 0),
                child: LiveClassroomPermissionRecoveryPanel(
                  classroomId: widget.payload.classroomId,
                ),
              ),
            ];
            final side = _TeacherSharedLiveSideRail(
              payload: widget.payload,
              recordingEdge: wide ? liveRecordingEdge : null,
            );
            final primaryComposition = wide
                ? Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Expanded(
                        flex: 7,
                        child: Column(
                          key: _teacherSharedLivePrimaryColumnKey,
                          crossAxisAlignment: CrossAxisAlignment.stretch,
                          children: [
                            teacherVideo,
                            if (registerEnabled) conversationSurface,
                            ...connectionSurfaces,
                          ],
                        ),
                      ),
                      Expanded(
                        flex: 3,
                        child: Padding(
                          padding: const EdgeInsets.all(18),
                          child: side,
                        ),
                      ),
                    ],
                  )
                : Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      Column(
                        key: _teacherSharedLivePrimaryColumnKey,
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          teacherVideo,
                          if (liveRecordingEdge != null) liveRecordingEdge,
                          if (registerEnabled) conversationSurface,
                          ...connectionSurfaces,
                        ],
                      ),
                      Padding(padding: const EdgeInsets.all(16), child: side),
                    ],
                  );
            final contextualSurfaces = Column(
              children: [
                _TeacherSharedLiveDisclosure(
                  key: _teacherSharedLiveEffectsDisclosureKey,
                  icon: Icons.auto_fix_high_outlined,
                  label: '',
                  title: LiveClassroomVideoEffectsSummary(
                    classroomId: widget.payload.classroomId,
                  ),
                  child: Align(
                    alignment: Alignment.centerRight,
                    child: LiveClassroomVideoEffectsControls(
                      classroomId: widget.payload.classroomId,
                      presentation:
                          LiveClassroomVideoEffectsControlsPresentation
                              .presenceSelector,
                    ),
                  ),
                ),
                _TeacherSharedLiveDisclosure(
                  key: _teacherSharedLiveBoardDisclosureKey,
                  icon: Icons.auto_stories_outlined,
                  label: 'Lärartavla i live',
                  child: _TeacherSharedLiveBoardReference(
                    board: widget.payload.teacherBoard,
                  ),
                ),
                _TeacherSharedLiveDisclosure(
                  key: _teacherSharedLiveMaterialDisclosureKey,
                  icon: Icons.library_books_outlined,
                  label: 'Material under lektionen',
                  child: _TeacherSharedLiveMaterialReference(
                    material: widget.payload.courseMaterial,
                  ),
                ),
                if (!registerEnabled) conversationSurface,
              ],
            );
            return Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                primaryComposition,
                Padding(
                  padding: const EdgeInsets.fromLTRB(18, 10, 18, 12),
                  child: _LiveLifecycleControls(
                    payload: widget.payload,
                    activeTeaching: true,
                  ),
                ),
                Divider(height: 1, color: Colors.white.withValues(alpha: 0.1)),
                contextualSurfaces,
              ],
            );
          },
        ),
      ),
    );
  }
}

class _TeacherSharedLiveConversationSurface extends ConsumerWidget {
  const _TeacherSharedLiveConversationSurface({
    super.key,
    required this.payload,
  });

  final ClassroomEntryViewPayload payload;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final registerEnabled = ref.watch(
      liveConversationRegisterFeatureFlagProvider,
    );
    if (!registerEnabled) {
      return _TeacherSharedLiveDisclosure(
        key: _teacherSharedLiveConversationDisclosureKey,
        icon: Icons.forum_outlined,
        label: 'Samtal i rummet',
        child: _TeacherSharedLiveConversationReference(
          classroomId: payload.classroomId,
        ),
      );
    }
    return Padding(
      key: _teacherSharedLiveConversationRegisterKey,
      padding: const EdgeInsets.fromLTRB(18, 8, 18, 18),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const _TeacherBoardSectionLabel(
            icon: Icons.forum_outlined,
            label: 'Samtal i rummet',
          ),
          const SizedBox(height: 12),
          LiveConversationRegister(
            classroomId: payload.classroomId,
            authoring: payload.liveConversationAuthoring,
            moderation: payload.liveConversationModeration,
            gatheringId: payload.liveState.gatheringId,
          ),
        ],
      ),
    );
  }
}

class _TeacherSharedLiveDisclosure extends StatelessWidget {
  const _TeacherSharedLiveDisclosure({
    super.key,
    required this.icon,
    required this.label,
    required this.child,
    this.title,
  });

  final IconData icon;
  final String label;
  final Widget? title;
  final Widget child;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Theme(
      data: theme.copyWith(dividerColor: Colors.transparent),
      child: ExpansionTile(
        initiallyExpanded: false,
        maintainState: true,
        tilePadding: const EdgeInsets.symmetric(horizontal: 18, vertical: 2),
        childrenPadding: const EdgeInsets.fromLTRB(18, 0, 18, 18),
        leading: Icon(icon, color: theme.colorScheme.primary, size: 20),
        title:
            title ??
            Text(
              label,
              style: theme.textTheme.labelLarge?.copyWith(
                fontWeight: FontWeight.w800,
              ),
            ),
        children: [child],
      ),
    );
  }
}

class _TeacherSharedLiveTeacherVideo extends StatelessWidget {
  const _TeacherSharedLiveTeacherVideo({required this.payload});

  final ClassroomEntryViewPayload payload;

  @override
  Widget build(BuildContext context) {
    return AspectRatio(
      key: _teacherSharedLiveTeacherVideoKey,
      aspectRatio: _teacherClassroomUsesLargeText(context) ? 1.25 : 16 / 9,
      child: Stack(
        fit: StackFit.expand,
        children: [
          TeacherLiveClassroomRuntimeHost(
            classroomId: payload.classroomId,
            child: TeacherVideoSurface(classroomId: payload.classroomId),
          ),
          Positioned(
            left: 12,
            top: 12,
            child: _TeacherSharedVideoPill(
              icon: Icons.check_circle_outline_rounded,
              label: 'Du är i klassrummet',
            ),
          ),
          Positioned(
            left: 12,
            right: 12,
            bottom: 12,
            child: Align(
              alignment: Alignment.bottomCenter,
              child: TeacherLiveControls(classroomId: payload.classroomId),
            ),
          ),
        ],
      ),
    );
  }
}

class _TeacherSharedLiveSideRail extends StatelessWidget {
  const _TeacherSharedLiveSideRail({required this.payload, this.recordingEdge});

  final ClassroomEntryViewPayload payload;
  final Widget? recordingEdge;

  @override
  Widget build(BuildContext context) {
    return Column(
      key: _teacherSharedLiveSideRailKey,
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        _TeacherSharedLiveParticipantPanel(
          participants: payload.waitingRoom.participants,
          roomOccupancy: payload.roomOccupancy,
        ),
        const SizedBox(height: 12),
        _TeacherSharedLiveGatheringCard(gathering: payload.nextGathering),
        if (recordingEdge != null) ...[
          const SizedBox(height: 12),
          recordingEdge!,
        ],
      ],
    );
  }
}

class _TeacherSharedLiveParticipantPanel extends StatelessWidget {
  const _TeacherSharedLiveParticipantPanel({
    required this.participants,
    this.roomOccupancy,
  });

  final ClassroomWaitingRoomParticipantReadiness participants;

  final ClassroomRoomOccupancy? roomOccupancy;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return _TeacherSharedLivePanel(
      key: _teacherSharedLiveParticipantsKey,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const _TeacherBoardSectionLabel(
            icon: Icons.people_outline,
            label: 'Närvaro',
          ),
          const SizedBox(height: 12),
          Text(
            participants.label,
            style: theme.textTheme.bodyMedium?.copyWith(
              height: 1.4,
              fontWeight: FontWeight.w800,
            ),
          ),
          if (roomOccupancy != null) ...[
            const SizedBox(height: 8),
            Row(
              key: _teacherRoomOccupancyKey,
              children: [
                Icon(
                  roomOccupancy!.isCounted
                      ? Icons.groups_2_outlined
                      : Icons.help_outline_rounded,
                  size: 18,
                  color: theme.colorScheme.onSurface.withValues(
                    alpha: roomOccupancy!.isCounted ? 0.78 : 0.55,
                  ),
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: Text(
                    roomOccupancy!.label,
                    style: theme.textTheme.bodyMedium?.copyWith(
                      height: 1.4,
                      fontWeight: roomOccupancy!.isCounted
                          ? FontWeight.w800
                          : FontWeight.w600,
                      color: theme.colorScheme.onSurface.withValues(
                        alpha: roomOccupancy!.isCounted ? 1.0 : 0.62,
                      ),
                    ),
                  ),
                ),
              ],
            ),
          ],
        ],
      ),
    );
  }
}

class _TeacherSharedLiveGatheringCard extends StatelessWidget {
  const _TeacherSharedLiveGatheringCard({required this.gathering});

  final ClassroomNextGathering gathering;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return _TeacherSharedLivePanel(
      key: _teacherSharedLiveGatheringKey,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const _TeacherBoardSectionLabel(
            icon: Icons.event_available_outlined,
            label: 'Samling',
          ),
          const SizedBox(height: 12),
          Text(
            _livePreparationGatheringTitle(gathering),
            style: theme.textTheme.bodyMedium?.copyWith(
              height: 1.4,
              fontWeight: FontWeight.w800,
            ),
          ),
          const SizedBox(height: 4),
          Text(
            _livePreparationGatheringDetail(gathering),
            style: theme.textTheme.bodySmall?.copyWith(height: 1.35),
          ),
        ],
      ),
    );
  }
}

class _TeacherSharedLiveBoardReference extends StatelessWidget {
  const _TeacherSharedLiveBoardReference({required this.board});

  final ClassroomTeacherBoard board;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final message = _currentPublishedMessage(board);
    return _TeacherSharedLivePanel(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const _TeacherBoardSectionLabel(
            icon: Icons.auto_stories_outlined,
            label: 'Lärartavla i live',
          ),
          const SizedBox(height: 12),
          Text(
            _livePreparationTeacherBoardTitle(board),
            style: theme.textTheme.bodyLarge?.copyWith(
              height: 1.35,
              fontWeight: FontWeight.w800,
            ),
          ),
          const SizedBox(height: 8),
          Text(
            message,
            style: theme.textTheme.bodyMedium?.copyWith(height: 1.45),
          ),
        ],
      ),
    );
  }
}

class _TeacherSharedLiveMaterialReference extends StatelessWidget {
  const _TeacherSharedLiveMaterialReference({required this.material});

  final ClassroomCourseMaterial material;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final items = _lessonPreparationOrderedMaterials(material);
    return _TeacherSharedLivePanel(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const _TeacherBoardSectionLabel(
            icon: Icons.library_books_outlined,
            label: 'Material under lektionen',
          ),
          const SizedBox(height: 12),
          if (items.isEmpty)
            Text(
              'Inget kursmaterial är framlagt just nu.',
              style: theme.textTheme.bodyMedium?.copyWith(height: 1.5),
            )
          else
            Column(
              children: [
                for (var index = 0; index < items.length; index++) ...[
                  _TeacherSharedLiveMaterialRow(
                    item: items[index],
                    position: index + 1,
                  ),
                  if (index != items.length - 1) const SizedBox(height: 10),
                ],
              ],
            ),
        ],
      ),
    );
  }
}

class _TeacherSharedLiveMaterialRow extends StatelessWidget {
  const _TeacherSharedLiveMaterialRow({
    required this.item,
    required this.position,
  });

  final ClassroomCourseMaterialItem item;
  final int position;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final muted = theme.colorScheme.onSurface.withValues(alpha: 0.68);
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.06),
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: Colors.white.withValues(alpha: 0.1)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Container(
              width: 32,
              height: 32,
              alignment: Alignment.center,
              decoration: BoxDecoration(
                color: theme.colorScheme.primary.withValues(alpha: 0.14),
                borderRadius: BorderRadius.circular(16),
              ),
              child: Text(
                '$position',
                style: theme.textTheme.labelLarge?.copyWith(
                  fontWeight: FontWeight.w900,
                ),
              ),
            ),
            const SizedBox(width: 12),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    item.title,
                    style: theme.textTheme.bodyLarge?.copyWith(
                      height: 1.35,
                      fontWeight: FontWeight.w800,
                    ),
                  ),
                  if ((item.description ?? '').trim().isNotEmpty) ...[
                    const SizedBox(height: 4),
                    Text(
                      item.description!.trim(),
                      maxLines: _teacherClassroomUsesLargeText(context)
                          ? null
                          : 2,
                      overflow: _teacherClassroomUsesLargeText(context)
                          ? TextOverflow.visible
                          : TextOverflow.ellipsis,
                      style: theme.textTheme.bodySmall?.copyWith(
                        height: 1.4,
                        color: muted,
                      ),
                    ),
                  ],
                  const SizedBox(height: 8),
                  Wrap(
                    spacing: 8,
                    runSpacing: 8,
                    children: [
                      _TeacherClassroomBadge(
                        icon: _courseMaterialIcon(item.mediaType),
                        label: _lessonMaterialMediaTypeLabel(item.mediaType),
                      ),
                      if ((item.groupLabel ?? '').trim().isNotEmpty)
                        _TeacherClassroomBadge(
                          icon: Icons.layers_outlined,
                          label: item.groupLabel!.trim(),
                        ),
                    ],
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _TeacherSharedLiveConversationReference extends ConsumerStatefulWidget {
  const _TeacherSharedLiveConversationReference({required this.classroomId});

  final String classroomId;

  @override
  ConsumerState<_TeacherSharedLiveConversationReference> createState() =>
      _TeacherSharedLiveConversationReferenceState();
}

class _TeacherSharedLiveConversationReferenceState
    extends ConsumerState<_TeacherSharedLiveConversationReference> {
  late Future<ClassroomConversationProjection> _future;

  @override
  void initState() {
    super.initState();
    _future = _load();
  }

  @override
  void didUpdateWidget(
    covariant _TeacherSharedLiveConversationReference oldWidget,
  ) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.classroomId != widget.classroomId) {
      _future = _load();
    }
  }

  Future<ClassroomConversationProjection> _load() {
    return ref
        .read(studioRepositoryProvider)
        .fetchTeacherConversation(classroomId: widget.classroomId);
  }

  void _retry() {
    setState(() => _future = _load());
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return _TeacherSharedLivePanel(
      child: FutureBuilder<ClassroomConversationProjection>(
        future: _future,
        builder: (context, snapshot) {
          if (snapshot.connectionState == ConnectionState.waiting &&
              !snapshot.hasData) {
            return const Row(
              children: [
                SizedBox.square(
                  dimension: 18,
                  child: CircularProgressIndicator(strokeWidth: 2),
                ),
                SizedBox(width: 10),
                Expanded(child: Text('Samtalet hämtas.')),
              ],
            );
          }
          if (snapshot.hasError) {
            return Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const _TeacherBoardSectionLabel(
                  icon: Icons.forum_outlined,
                  label: 'Samtal i rummet',
                ),
                const SizedBox(height: 12),
                Text(
                  'Samtalet kunde inte visas just nu.',
                  style: theme.textTheme.bodyMedium?.copyWith(height: 1.5),
                ),
                const SizedBox(height: 8),
                TextButton.icon(
                  onPressed: _retry,
                  icon: const Icon(Icons.refresh_rounded),
                  label: const Text('Försök igen'),
                ),
              ],
            );
          }
          final projection = snapshot.data ?? _emptyTeacherConversation();
          final messages = projection.messages;
          final pinned = projection.pinnedMessages;
          return Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const _TeacherBoardSectionLabel(
                icon: Icons.forum_outlined,
                label: 'Samtal i rummet',
              ),
              const SizedBox(height: 12),
              ClassroomConversationMessageWindow(
                key: const ValueKey<String>(
                  'teacher-reference-conversation-message-window',
                ),
                minimumMessageHeight: 120,
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    if (pinned.isNotEmpty) ...[
                      const _TeacherBoardSectionLabel(
                        icon: Icons.push_pin_outlined,
                        label: 'Fäst',
                      ),
                      const SizedBox(height: 10),
                      ClassroomConversationMessageList(
                        minimumMessageHeight: 120,
                        children: [
                          for (final message in pinned)
                            _TeacherSharedLiveConversationMessage(
                              message: message,
                            ),
                        ],
                      ),
                      const SizedBox(height: 10),
                    ],
                    if (messages.isEmpty)
                      Text(
                        'Samtalet är stilla just nu.',
                        style: theme.textTheme.bodyMedium?.copyWith(
                          height: 1.5,
                        ),
                      )
                    else
                      ClassroomConversationMessageList(
                        minimumMessageHeight: 120,
                        children: [
                          for (final message in messages)
                            _TeacherSharedLiveConversationMessage(
                              message: message,
                            ),
                        ],
                      ),
                  ],
                ),
              ),
            ],
          );
        },
      ),
    );
  }
}

class _TeacherSharedLiveConversationMessage extends StatelessWidget {
  const _TeacherSharedLiveConversationMessage({required this.message});

  final ClassroomConversationMessage message;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final muted = theme.colorScheme.onSurface.withValues(alpha: 0.68);
    final created = _formatTeacherClassroomDateTime(message.createdAt);
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.06),
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: Colors.white.withValues(alpha: 0.1)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            if (message.authorDisplayName != null) ...[
              Row(
                crossAxisAlignment: CrossAxisAlignment.center,
                children: [
                  ExcludeSemantics(
                    child: AppAvatar(
                      key: ValueKey<String>(
                        'teacher-shared-conversation-avatar-${message.messageId}',
                      ),
                      url: message.authorAvatarUrl,
                      size: 30,
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Text(
                      message.authorDisplayName!,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: theme.textTheme.labelMedium?.copyWith(
                        fontWeight: FontWeight.w800,
                      ),
                    ),
                  ),
                ],
              ),
              if (message.pinned || created != null) ...[
                const SizedBox(height: 8),
                Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  children: [
                    if (message.pinned)
                      const _TeacherClassroomBadge(
                        icon: Icons.push_pin_outlined,
                        label: 'Fäst',
                      ),
                    if (created != null)
                      _TeacherClassroomBadge(
                        icon: Icons.schedule_outlined,
                        label: created,
                      ),
                  ],
                ),
              ],
            ] else
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [
                  _TeacherClassroomBadge(
                    icon: _teacherConversationAuthorIcon(message),
                    label: _teacherConversationAuthorLabel(message),
                  ),
                  if (message.pinned)
                    const _TeacherClassroomBadge(
                      icon: Icons.push_pin_outlined,
                      label: 'Fäst',
                    ),
                  if (created != null)
                    _TeacherClassroomBadge(
                      icon: Icons.schedule_outlined,
                      label: created,
                    ),
                ],
              ),
            const SizedBox(height: 9),
            Text(
              _teacherConversationBody(message),
              style: theme.textTheme.bodyMedium?.copyWith(
                height: 1.45,
                color: message.messageBody == null ? muted : null,
                fontStyle: message.messageBody == null
                    ? FontStyle.italic
                    : null,
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _TeacherSharedLivePanel extends StatelessWidget {
  const _TeacherSharedLivePanel({super.key, required this.child});

  final Widget child;

  @override
  Widget build(BuildContext context) {
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.08),
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: Colors.white.withValues(alpha: 0.12)),
      ),
      child: Padding(padding: const EdgeInsets.all(18), child: child),
    );
  }
}

class _TeacherSharedVideoPill extends StatelessWidget {
  const _TeacherSharedVideoPill({required this.icon, required this.label});

  final IconData icon;
  final String label;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.16),
        borderRadius: BorderRadius.circular(999),
        border: Border.all(color: Colors.white.withValues(alpha: 0.14)),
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
                  maxLines: _teacherClassroomUsesLargeText(context) ? 2 : 1,
                  overflow: TextOverflow.ellipsis,
                  softWrap: _teacherClassroomUsesLargeText(context),
                  style: theme.textTheme.labelSmall?.copyWith(
                    color: Colors.white,
                    fontWeight: FontWeight.w900,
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

class _LiveClassroomTransitionOverlay extends StatelessWidget {
  const _LiveClassroomTransitionOverlay({
    required this.running,
    required this.failureMessage,
    required this.liveState,
    required this.canRetry,
    required this.onRetry,
  });

  final bool running;
  final String? failureMessage;
  final String liveState;
  final bool canRetry;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final failed = failureMessage != null;
    final opening = liveState == 'opening';
    final accent = failed ? theme.colorScheme.error : theme.colorScheme.primary;
    final title = failed
        ? failureMessage!
        : opening
        ? 'Klassrummet öppnar'
        : 'Klassrummet börjar';
    final body = failed
        ? 'Försök igen när klassrummets beredskap är återställd.'
        : 'Vi tar klassrummet från förberedelse till undervisning.';

    return Semantics(
      container: true,
      explicitChildNodes: true,
      role: SemanticsRole.status,
      label: '$title. $body',
      child: DecoratedBox(
        key: _liveClassroomTransitionOverlayKey,
        decoration: BoxDecoration(
          color: theme.colorScheme.surface.withValues(alpha: 0.94),
          borderRadius: BorderRadius.circular(24),
          border: Border.all(color: accent.withValues(alpha: 0.28)),
          boxShadow: [
            BoxShadow(
              color: accent.withValues(alpha: failed ? 0.08 : 0.14),
              blurRadius: 28,
              offset: const Offset(0, 18),
            ),
          ],
        ),
        child: Padding(
          padding: const EdgeInsets.all(22),
          child: LayoutBuilder(
            builder: (context, constraints) {
              final compact =
                  constraints.maxWidth < _teacherClassroomPanelBreakpoint ||
                  _teacherClassroomUsesLargeText(context);
              final progress = _LiveClassroomTransitionProgress(
                failed: failed,
                running: running || opening,
                accent: accent,
              );
              final copy = Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                mainAxisSize: MainAxisSize.min,
                children: [
                  Icon(
                    failed
                        ? Icons.error_outline
                        : Icons.play_circle_outline_rounded,
                    color: accent,
                    size: 34,
                  ),
                  const SizedBox(height: 14),
                  Text(
                    title,
                    style: theme.textTheme.titleLarge?.copyWith(
                      fontWeight: FontWeight.w900,
                      height: 1.1,
                      color: failed ? accent : null,
                    ),
                  ),
                  const SizedBox(height: 8),
                  Text(
                    body,
                    style: theme.textTheme.bodyMedium?.copyWith(height: 1.45),
                  ),
                  if (failed) ...[
                    const SizedBox(height: 18),
                    GradientButton.tonal(
                      key: _liveClassroomTransitionRecoveryKey,
                      autofocus: canRetry,
                      onPressed: canRetry ? onRetry : null,
                      child: const Text('Försök igen'),
                    ),
                  ],
                ],
              );
              if (compact) {
                return Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Flexible(child: SingleChildScrollView(child: copy)),
                    const SizedBox(height: 20),
                    progress,
                  ],
                );
              }
              return Row(
                crossAxisAlignment: CrossAxisAlignment.center,
                children: [
                  Expanded(child: SingleChildScrollView(child: copy)),
                  const SizedBox(width: 24),
                  Expanded(child: progress),
                ],
              );
            },
          ),
        ),
      ),
    );
  }
}

class _LiveClassroomTransitionProgress extends StatelessWidget {
  const _LiveClassroomTransitionProgress({
    required this.failed,
    required this.running,
    required this.accent,
  });

  final bool failed;
  final bool running;
  final Color accent;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.08),
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: accent.withValues(alpha: 0.18)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          mainAxisSize: MainAxisSize.min,
          children: [
            if (running) ...[
              LinearProgressIndicator(
                value: MediaQuery.disableAnimationsOf(context) ? 0.5 : null,
                minHeight: 5,
                backgroundColor: Colors.white.withValues(alpha: 0.18),
                color: accent,
              ),
              const SizedBox(height: 16),
            ],
            _LiveClassroomTransitionStep(
              label: 'Du har valt att starta',
              active: true,
              failed: false,
              accent: accent,
            ),
            const SizedBox(height: 10),
            _LiveClassroomTransitionStep(
              label: 'Klassrummet öppnas',
              active: !failed,
              failed: failed,
              accent: accent,
            ),
            const SizedBox(height: 10),
            _LiveClassroomTransitionStep(
              label: 'Eleverna ser när livelektionen börjar',
              active: !failed,
              failed: false,
              accent: accent,
            ),
            const SizedBox(height: 12),
            Text(
              'Du kan börja undervisa när klassrummet är öppet.',
              style: theme.textTheme.bodySmall?.copyWith(
                height: 1.35,
                color: theme.colorScheme.onSurface.withValues(alpha: 0.68),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _LiveClassroomClosingOverlay extends StatelessWidget {
  const _LiveClassroomClosingOverlay({
    required this.running,
    required this.failureMessage,
    required this.liveState,
    required this.canRetry,
    required this.onRetry,
  });

  final bool running;
  final String? failureMessage;
  final String liveState;
  final bool canRetry;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final failed = failureMessage != null;
    final ending = liveState == 'ending';
    final accent = failed
        ? theme.colorScheme.error
        : theme.colorScheme.tertiary;
    final title = failed
        ? failureMessage!
        : ending
        ? 'Klassrummet avslutar lektionen'
        : 'Klassrummet rundar av';
    final body = failed
        ? 'Försök igen när klassrummet är redo att avsluta lektionen.'
        : 'Eleverna stannar i klassrummet medan liveytan stängs.';

    return Semantics(
      container: true,
      explicitChildNodes: true,
      role: SemanticsRole.status,
      label: '$title. $body',
      child: DecoratedBox(
        key: _liveClassroomClosingOverlayKey,
        decoration: BoxDecoration(
          color: theme.colorScheme.surface.withValues(alpha: 0.94),
          borderRadius: BorderRadius.circular(24),
          border: Border.all(color: accent.withValues(alpha: 0.28)),
          boxShadow: [
            BoxShadow(
              color: accent.withValues(alpha: failed ? 0.08 : 0.14),
              blurRadius: 28,
              offset: const Offset(0, 18),
            ),
          ],
        ),
        child: Padding(
          padding: const EdgeInsets.all(22),
          child: LayoutBuilder(
            builder: (context, constraints) {
              final compact =
                  constraints.maxWidth < _teacherClassroomPanelBreakpoint ||
                  _teacherClassroomUsesLargeText(context);
              final progress = _LiveClassroomClosingProgress(
                failed: failed,
                running: running || ending,
                accent: accent,
              );
              final copy = Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                mainAxisSize: MainAxisSize.min,
                children: [
                  Icon(
                    failed ? Icons.error_outline : Icons.nights_stay_outlined,
                    color: accent,
                    size: 34,
                  ),
                  const SizedBox(height: 14),
                  Text(
                    title,
                    style: theme.textTheme.titleLarge?.copyWith(
                      fontWeight: FontWeight.w900,
                      height: 1.1,
                      color: failed ? accent : null,
                    ),
                  ),
                  const SizedBox(height: 8),
                  Text(
                    body,
                    style: theme.textTheme.bodyMedium?.copyWith(height: 1.45),
                  ),
                  if (failed) ...[
                    const SizedBox(height: 18),
                    GradientButton.tonal(
                      key: _liveClassroomClosingRecoveryKey,
                      autofocus: canRetry,
                      onPressed: canRetry ? onRetry : null,
                      child: const Text('Försök igen'),
                    ),
                  ],
                ],
              );
              if (compact) {
                return Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Flexible(child: SingleChildScrollView(child: copy)),
                    const SizedBox(height: 20),
                    progress,
                  ],
                );
              }
              return Row(
                crossAxisAlignment: CrossAxisAlignment.center,
                children: [
                  Expanded(child: SingleChildScrollView(child: copy)),
                  const SizedBox(width: 24),
                  Expanded(child: progress),
                ],
              );
            },
          ),
        ),
      ),
    );
  }
}

class _LiveClassroomClosingProgress extends StatelessWidget {
  const _LiveClassroomClosingProgress({
    required this.failed,
    required this.running,
    required this.accent,
  });

  final bool failed;
  final bool running;
  final Color accent;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.08),
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: accent.withValues(alpha: 0.18)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          mainAxisSize: MainAxisSize.min,
          children: [
            if (running) ...[
              LinearProgressIndicator(
                value: MediaQuery.disableAnimationsOf(context) ? 0.5 : null,
                minHeight: 5,
                backgroundColor: Colors.white.withValues(alpha: 0.18),
                color: accent,
              ),
              const SizedBox(height: 16),
            ],
            _LiveClassroomTransitionStep(
              label: 'Avslutet är mottaget',
              active: true,
              failed: false,
              accent: accent,
            ),
            const SizedBox(height: 10),
            _LiveClassroomTransitionStep(
              label: 'Eleverna återgår till klassrummet',
              active: !failed,
              failed: failed,
              accent: accent,
            ),
            const SizedBox(height: 10),
            _LiveClassroomTransitionStep(
              label: 'Inspelningen görs klar separat',
              active: !failed,
              failed: false,
              accent: accent,
            ),
            const SizedBox(height: 12),
            Text(
              'Efterarbetet visas först när klassrummet har egen bekräftelse.',
              style: theme.textTheme.bodySmall?.copyWith(
                height: 1.35,
                color: theme.colorScheme.onSurface.withValues(alpha: 0.68),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _LiveClassroomTransitionStep extends StatelessWidget {
  const _LiveClassroomTransitionStep({
    required this.label,
    required this.active,
    required this.failed,
    required this.accent,
  });

  final String label;
  final bool active;
  final bool failed;
  final Color accent;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final color = failed
        ? theme.colorScheme.error
        : active
        ? accent
        : theme.colorScheme.onSurface.withValues(alpha: 0.44);
    return Row(
      children: [
        Icon(
          failed
              ? Icons.error_outline
              : active
              ? Icons.check_circle_outline
              : Icons.radio_button_unchecked,
          color: color,
          size: 19,
        ),
        const SizedBox(width: 9),
        Expanded(
          child: Text(
            label,
            style: theme.textTheme.bodyMedium?.copyWith(
              height: 1.25,
              fontWeight: active ? FontWeight.w800 : FontWeight.w600,
              color: color,
            ),
          ),
        ),
      ],
    );
  }
}

class _LiveStatusPanel extends StatelessWidget {
  const _LiveStatusPanel({required this.liveState});

  final ClassroomLiveState liveState;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final status = _teacherLiveStatus(liveState.state);
    final help = _teacherLiveStatusHelp(liveState.state);
    return Semantics(
      container: true,
      role: SemanticsRole.status,
      label: '$status. $help',
      child: ExcludeSemantics(
        child: DecoratedBox(
          decoration: BoxDecoration(
            color: Colors.white.withValues(alpha: 0.08),
            borderRadius: BorderRadius.circular(20),
            border: Border.all(color: Colors.white.withValues(alpha: 0.12)),
          ),
          child: Padding(
            padding: const EdgeInsets.all(18),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const _TeacherBoardSectionLabel(
                  icon: Icons.visibility_outlined,
                  label: 'Nuvarande läge',
                ),
                const SizedBox(height: 14),
                Text(
                  status,
                  style: theme.textTheme.bodyLarge?.copyWith(
                    height: 1.55,
                    fontWeight: FontWeight.w700,
                  ),
                ),
                const SizedBox(height: 12),
                Text(
                  help,
                  style: theme.textTheme.bodySmall?.copyWith(
                    height: 1.45,
                    color: theme.colorScheme.onSurface.withValues(alpha: 0.72),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _LiveActionPanel extends StatelessWidget {
  const _LiveActionPanel({
    required this.allowedActions,
    required this.runningAction,
    required this.canSubmit,
    required this.onSubmit,
  });

  final List<String> allowedActions;
  final String? runningAction;
  final bool canSubmit;
  final ValueChanged<String> onSubmit;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final actions = allowedActions.where(_isKnownLiveAction).toList();
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.06),
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: Colors.white.withValues(alpha: 0.12)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const _TeacherBoardSectionLabel(
              icon: Icons.touch_app_outlined,
              label: 'Möjliga steg',
            ),
            const SizedBox(height: 14),
            if (actions.isEmpty)
              Text(
                'Inga live-steg är öppna just nu.',
                style: theme.textTheme.bodyMedium?.copyWith(height: 1.5),
              )
            else
              Wrap(
                spacing: 10,
                runSpacing: 10,
                children: [
                  for (final action in actions)
                    GradientButton.tonal(
                      onPressed: runningAction != null || !canSubmit
                          ? null
                          : () => onSubmit(action),
                      child: runningAction == action
                          ? const SizedBox(
                              width: 18,
                              height: 18,
                              child: CircularProgressIndicator(strokeWidth: 2),
                            )
                          : Text(_liveActionLabel(action)),
                    ),
                ],
              ),
          ],
        ),
      ),
    );
  }
}

class _RecordingControls extends ConsumerStatefulWidget {
  const _RecordingControls({super.key, required this.payload});

  final ClassroomEntryViewPayload payload;

  @override
  ConsumerState<_RecordingControls> createState() => _RecordingControlsState();
}

const _recordingStatusRefreshInterval = Duration(seconds: 3);

const _replayPreparationRefreshInterval = Duration(seconds: 60);

typedef _RecordingContext = ({
  String classroomId,
  String? gatheringId,
  String deliverySignature,
});

typedef _RecordingOperationToken = ({
  int contextGeneration,
  int operationId,
  _RecordingContext context,
});

class _RecordingControlsState extends ConsumerState<_RecordingControls>
    with LiveClassroomReloadGuardOwner<_RecordingControls> {
  StudioClassroomRecordingControlResult? _latestResult;
  late _RecordingContext _recordingContext;
  int _contextGeneration = 0;
  int _operationSequence = 0;
  int? _latestOperationId;
  int? _pollOperationId;
  int? _actionOperationId;
  bool _statusLoading = false;
  String? _runningAction;
  String? _observedStatus;
  Timer? _statusPollTimer;

  @override
  Set<LiveClassroomReloadBlocker> get reloadBlockers {
    final status = _latestResult?.recordingStatus.trim();
    final moving = _recordingStatusBackendCanStillMove[status];
    return {
      if (_runningAction != null || _actionOperationId != null)
        LiveClassroomReloadBlocker.operation,
      if (moving == true) LiveClassroomReloadBlocker.recording,
      if (_gatheringId != null && moving == null)
        LiveClassroomReloadBlocker.unknown,
    };
  }

  String? get _gatheringId => _recordingContext.gatheringId;

  _RecordingContext _contextFor(ClassroomEntryViewPayload payload) {
    final id = payload.liveState.gatheringId?.trim();
    return (
      classroomId: payload.classroomId,
      gatheringId: id == null || id.isEmpty ? null : id,
      deliverySignature: payload.liveState.deliverySignature,
    );
  }

  @override
  void initState() {
    super.initState();
    _recordingContext = _contextFor(widget.payload);
    _refreshStatus();
  }

  @override
  void didUpdateWidget(covariant _RecordingControls oldWidget) {
    super.didUpdateWidget(oldWidget);
    final nextContext = _contextFor(widget.payload);
    if (nextContext == _recordingContext) {
      return;
    }

    _contextGeneration += 1;
    _latestOperationId = null;
    _pollOperationId = null;
    _actionOperationId = null;
    _stopStatusPolling();
    _latestResult = null;
    _runningAction = null;
    _observedStatus = null;
    _statusLoading = false;
    _recordingContext = nextContext;
    _refreshStatus();
  }

  @override
  void dispose() {
    _contextGeneration += 1;
    _latestOperationId = null;
    _stopStatusPolling();
    super.dispose();
  }

  _RecordingOperationToken _beginOperation() {
    final operationId = ++_operationSequence;
    _latestOperationId = operationId;
    return (
      contextGeneration: _contextGeneration,
      operationId: operationId,
      context: _recordingContext,
    );
  }

  bool _owns(_RecordingOperationToken token) {
    return mounted &&
        token.contextGeneration == _contextGeneration &&
        token.operationId == _latestOperationId &&
        token.context == _recordingContext;
  }

  bool _resultMatchesContext(
    StudioClassroomRecordingControlResult result,
    _RecordingContext context,
  ) {
    return result.classroomId == context.classroomId &&
        result.gatheringId == context.gatheringId;
  }

  void _adoptStatus(
    StudioClassroomRecordingControlResult result, {
    bool forceObservation = false,
  }) {
    setState(() => _latestResult = result);
    _observeRecordingStatus(result, force: forceObservation);
    _syncStatusPolling(result.recordingStatus);
  }

  void _syncStatusPolling(String status) {
    if (!_recordingStatusKeepsChanging(status)) {
      _stopStatusPolling();
      return;
    }
    _statusPollTimer ??= Timer.periodic(_recordingStatusRefreshInterval, (_) {
      if (!mounted) {
        return;
      }
      unawaited(_pollStatus());
    });
  }

  void _stopStatusPolling() {
    _statusPollTimer?.cancel();
    _statusPollTimer = null;
  }

  Future<void> _pollStatus() async {
    final gatheringId = _gatheringId;
    if (gatheringId == null ||
        _runningAction != null ||
        _pollOperationId != null) {
      return;
    }
    final token = _beginOperation();
    _pollOperationId = token.operationId;
    try {
      final result = await ref
          .read(studioRepositoryProvider)
          .fetchRecordingControlStatus(
            classroomId: token.context.classroomId,
            gatheringId: gatheringId,
          );
      if (!mounted ||
          !_owns(token) ||
          !_resultMatchesContext(result, token.context)) {
        return;
      }
      _adoptStatus(result);
    } catch (_) {
      return;
    } finally {
      if (_pollOperationId == token.operationId) {
        _pollOperationId = null;
      }
    }
  }

  void _refreshStatus() {
    final gatheringId = _gatheringId;
    if (gatheringId == null) {
      _statusLoading = false;
      _stopStatusPolling();
      _observeRecordingStatus(_localNoGathering());
      return;
    }
    final token = _beginOperation();
    _statusLoading = true;
    unawaited(_loadStatus(token, gatheringId));
  }

  Future<void> _loadStatus(
    _RecordingOperationToken token,
    String gatheringId,
  ) async {
    try {
      final result = await ref
          .read(studioRepositoryProvider)
          .fetchRecordingControlStatus(
            classroomId: token.context.classroomId,
            gatheringId: gatheringId,
          );
      if (!mounted ||
          !_owns(token) ||
          !_resultMatchesContext(result, token.context)) {
        return;
      }
      _statusLoading = false;
      _adoptStatus(result);
    } catch (_) {
      if (!mounted || !_owns(token)) {
        return;
      }
      setState(() => _statusLoading = false);
      _observeRecordingEvent(
        eventName: 'teacher_live_recording_unavailable',
        outcome: 'failure',
        status: 'unavailable',
      );
    }
  }

  Future<void> _submit(String action) =>
      withReloadOperation(() => _submitGuarded(action));

  Future<void> _submitGuarded(String action) async {
    final gatheringId = _gatheringId;
    if (_runningAction != null || gatheringId == null) {
      return;
    }
    _observeRecordingEvent(
      eventName: 'teacher_live_recording_update_requested',
      outcome: 'started',
      action: action,
      status: _latestResult?.recordingStatus,
    );
    final token = _beginOperation();
    _actionOperationId = token.operationId;
    setState(() => _runningAction = action);
    try {
      final repo = ref.read(studioRepositoryProvider);
      final requestId =
          'teacher_${action}_${DateTime.now().toUtc().microsecondsSinceEpoch}';
      final result = switch (action) {
        'start_recording' => await repo.startRecording(
          classroomId: token.context.classroomId,
          gatheringId: gatheringId,
          requestId: requestId,
          reasonCode: 'teacher_recording_start',
        ),
        'stop_recording' => await repo.stopRecording(
          classroomId: token.context.classroomId,
          gatheringId: gatheringId,
          requestId: requestId,
          reasonCode: 'teacher_recording_stop',
        ),
        'retry_recording' => await repo.retryRecording(
          classroomId: token.context.classroomId,
          gatheringId: gatheringId,
          requestId: requestId,
          reasonCode: 'teacher_recording_retry',
        ),
        'withdraw_recording' => await repo.withdrawRecording(
          classroomId: token.context.classroomId,
          gatheringId: gatheringId,
          requestId: requestId,
          reasonCode: 'teacher_recording_withdraw',
        ),
        _ => throw StateError('Unsupported recording action'),
      };
      if (!mounted ||
          !_owns(token) ||
          !_resultMatchesContext(result, token.context)) {
        return;
      }
      _adoptStatus(result, forceObservation: true);
      final messenger = ScaffoldMessenger.of(context)..clearSnackBars();
      messenger.showSnackBar(
        SnackBar(content: Text(_recordingActionSuccess(action, result))),
      );
    } catch (_) {
      if (!mounted || !_owns(token)) {
        return;
      }
      _observeRecordingEvent(
        eventName: 'teacher_live_recording_failed',
        outcome: 'failure',
        action: action,
        status: _latestResult?.recordingStatus,
      );
      final messenger = ScaffoldMessenger.of(context)..clearSnackBars();
      messenger.showSnackBar(
        const SnackBar(content: Text('Inspelning kunde inte uppdateras.')),
      );
    } finally {
      if (_actionOperationId == token.operationId) {
        _actionOperationId = null;
        if (_owns(token)) {
          setState(() => _runningAction = null);
        }
      }
    }
  }

  StudioClassroomRecordingControlResult _localNoGathering() {
    return StudioClassroomRecordingControlResult(
      classroomId: widget.payload.classroomId,
      gatheringId: _gatheringId ?? 'unavailable-gathering',
      recordingStatus: 'no_live_gathering',
      allowedActions: const [],
      reasonCode: 'recording_requires_active_live',
    );
  }

  void _observeRecordingStatus(
    StudioClassroomRecordingControlResult result, {
    bool force = false,
  }) {
    if (!force && _observedStatus == result.recordingStatus) {
      return;
    }
    _observedStatus = result.recordingStatus;
    _observeRecordingEvent(
      eventName: _recordingStatusEventName(result.recordingStatus),
      outcome: _recordingStatusOutcome(result.recordingStatus),
      status: result.recordingStatus,
    );
  }

  void _observeRecordingEvent({
    required String eventName,
    required String outcome,
    String? action,
    String? status,
  }) {
    AveliObservability.emit(
      eventName: eventName,
      category: ObservabilityCategory.media,
      phase: 'live_recording_experience',
      owner: 'teacher_live_recording_experience',
      outcome: outcome,
      data: <String, Object?>{
        'classroom_id': widget.payload.classroomId,
        'gathering_present': _gatheringId != null,
        'live_state': widget.payload.liveState.state,
        'recording_status': status,
        'recording_action': action,
        'provider_visible': false,
        'recording_artifact_visible': false,
        'replay_visible': false,
      },
    );
  }

  @override
  Widget build(BuildContext context) {
    final latest = _latestResult;
    return _RecordingEdgeControl(
      key: _recordingControlsKey,
      result: latest ?? _localNoGathering(),
      statusLoading: _statusLoading,
      runningAction: _runningAction,
      canSubmit: !_statusLoading && _gatheringId != null,
      onSubmit: _submit,
    );
  }
}

class _RecordingEdgeControl extends StatelessWidget {
  const _RecordingEdgeControl({
    super.key,
    required this.result,
    required this.statusLoading,
    required this.runningAction,
    required this.canSubmit,
    required this.onSubmit,
  });

  final StudioClassroomRecordingControlResult result;
  final bool statusLoading;
  final String? runningAction;
  final bool canSubmit;
  final ValueChanged<String> onSubmit;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final actions = result.allowedActions
        .where(_isKnownRecordingAction)
        .toList(growable: false);
    return Semantics(
      container: true,
      label: 'Inspelning',
      child: DecoratedBox(
        decoration: BoxDecoration(
          color: Colors.white.withValues(alpha: 0.08),
          borderRadius: BorderRadius.circular(16),
          border: Border.all(color: Colors.white.withValues(alpha: 0.14)),
        ),
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
          child: statusLoading
              ? const _RecordingStatusLoading()
              : Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    LayoutBuilder(
                      builder: (context, constraints) {
                        final status = Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Icon(
                              Icons.radio_button_checked_outlined,
                              size: 18,
                              color: theme.colorScheme.primary,
                            ),
                            const SizedBox(width: 8),
                            Flexible(
                              child: Text(
                                _recordingStatusLabel(result.recordingStatus),
                                style: theme.textTheme.titleSmall?.copyWith(
                                  fontWeight: FontWeight.w800,
                                ),
                              ),
                            ),
                          ],
                        );
                        final feedback = _RecordingStatusFeedback(
                          status: result.recordingStatus,
                        );
                        if (constraints.maxWidth < 440) {
                          return Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              status,
                              const SizedBox(height: 8),
                              feedback,
                            ],
                          );
                        }
                        return Row(
                          children: [
                            Expanded(child: status),
                            const SizedBox(width: 12),
                            feedback,
                          ],
                        );
                      },
                    ),
                    const SizedBox(height: 8),
                    Text(
                      _recordingStatusHelp(result.recordingStatus),
                      style: theme.textTheme.bodySmall?.copyWith(
                        height: 1.4,
                        color: theme.colorScheme.onSurface.withValues(
                          alpha: 0.72,
                        ),
                      ),
                    ),
                    if (actions.isNotEmpty) ...[
                      const SizedBox(height: 10),
                      Wrap(
                        spacing: 8,
                        runSpacing: 8,
                        children: [
                          for (final action in actions)
                            _RecordingActionButton(
                              action: action,
                              runningAction: runningAction,
                              canSubmit: canSubmit,
                              onSubmit: onSubmit,
                            ),
                        ],
                      ),
                    ],
                  ],
                ),
        ),
      ),
    );
  }
}

class _RecordingStatusLoading extends StatelessWidget {
  const _RecordingStatusLoading();

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Semantics(
      container: true,
      liveRegion: true,
      label: 'Hämtar inspelningsläge',
      excludeSemantics: true,
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          const SizedBox(
            width: 18,
            height: 18,
            child: CircularProgressIndicator(strokeWidth: 2),
          ),
          const SizedBox(width: 10),
          Flexible(
            child: Text(
              'Hämtar inspelningsläge',
              style: theme.textTheme.bodyMedium?.copyWith(
                fontWeight: FontWeight.w700,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _RecordingStatusFeedback extends StatelessWidget {
  const _RecordingStatusFeedback({required this.status});

  final String status;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final processing = _recordingStatusIsProcessing(status);
    final color = _recordingStatusColor(theme, status);
    return DecoratedBox(
      key: _recordingStatusFeedbackKey,
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.10),
        borderRadius: BorderRadius.circular(999),
        border: Border.all(color: color.withValues(alpha: 0.24)),
      ),
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            if (processing)
              SizedBox(
                width: 14,
                height: 14,
                child: CircularProgressIndicator(strokeWidth: 2, color: color),
              )
            else
              Icon(_recordingFeedbackIcon(status), color: color, size: 16),
            const SizedBox(width: 8),
            Flexible(
              child: Text(
                _recordingFeedbackLabel(status),
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: theme.textTheme.labelMedium?.copyWith(
                  color: color,
                  fontWeight: FontWeight.w900,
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

class _RecordingActionButton extends StatelessWidget {
  const _RecordingActionButton({
    required this.action,
    required this.runningAction,
    required this.canSubmit,
    required this.onSubmit,
  });

  final String action;
  final String? runningAction;
  final bool canSubmit;
  final ValueChanged<String> onSubmit;

  @override
  Widget build(BuildContext context) {
    final enabled = runningAction == null && canSubmit;
    final running = runningAction == action;
    final label = _recordingActionLabel(action);
    void submit() => onSubmit(action);

    return Semantics(
      key: ValueKey<String>('recording-action-$action'),
      container: true,
      button: true,
      enabled: enabled,
      label: label,
      onTap: enabled ? submit : null,
      excludeSemantics: true,
      child: ConstrainedBox(
        constraints: const BoxConstraints(minWidth: 48, minHeight: 48),
        child: GradientButton.tonal(
          onPressed: enabled ? submit : null,
          child: running
              ? const SizedBox(
                  width: 18,
                  height: 18,
                  child: CircularProgressIndicator(strokeWidth: 2),
                )
              : Text(label),
        ),
      ),
    );
  }
}

class _CourseMaterialControls extends ConsumerStatefulWidget {
  const _CourseMaterialControls({required this.payload});

  final ClassroomEntryViewPayload payload;

  @override
  ConsumerState<_CourseMaterialControls> createState() =>
      _CourseMaterialControlsState();
}

class _CourseMaterialControlsState
    extends ConsumerState<_CourseMaterialControls>
    with LiveClassroomReloadGuardOwner<_CourseMaterialControls> {
  late final TextEditingController _titleController;
  late final TextEditingController _descriptionController;
  late final TextEditingController _groupController;
  late final TextEditingController _orderController;
  Future<StudioCourseMaterialTeacherProjection>? _projectionFuture;
  StudioCourseMaterialTeacherProjection? _projection;
  String? _editingMaterialId;
  String? _selectedMediaAssetId;
  String? _selectedMaterialName;
  String? _selectedMediaType;
  bool _uploading = false;
  bool _saving = false;
  String? _workingMaterialId;
  late String _reloadAcceptedDraft;

  String get _reloadDraftSignature => <String>[
    _editingMaterialId ?? '',
    _selectedMediaAssetId ?? '',
    _selectedMaterialName ?? '',
    _selectedMediaType ?? '',
    _titleController.text,
    _descriptionController.text,
    _groupController.text,
    _orderController.text,
  ].map((value) => '${value.length}:$value').join();

  @override
  Set<LiveClassroomReloadBlocker> get reloadBlockers => {
    if (_reloadDraftSignature != _reloadAcceptedDraft)
      LiveClassroomReloadBlocker.draft,
    if (_uploading || _saving || _workingMaterialId != null)
      LiveClassroomReloadBlocker.operation,
  };

  @override
  void initState() {
    super.initState();
    _titleController = TextEditingController();
    watchReloadTextController(_titleController);
    _descriptionController = TextEditingController();
    watchReloadTextController(_descriptionController);
    _groupController = TextEditingController();
    watchReloadTextController(_groupController);
    _orderController = TextEditingController(text: '0');
    watchReloadTextController(_orderController);
    _reloadAcceptedDraft = _reloadDraftSignature;
    _loadProjection();
  }

  @override
  void dispose() {
    _titleController.dispose();
    _descriptionController.dispose();
    _groupController.dispose();
    _orderController.dispose();
    super.dispose();
  }

  void _loadProjection() {
    _projectionFuture = ref
        .read(studioRepositoryProvider)
        .fetchTeacherCourseMaterial(classroomId: widget.payload.classroomId);
  }

  Future<void> _refreshProjection() async {
    final future = ref
        .read(studioRepositoryProvider)
        .fetchTeacherCourseMaterial(classroomId: widget.payload.classroomId);
    setState(() => _projectionFuture = future);
    final projection = await future;
    if (!mounted) {
      return;
    }
    setState(() => _projection = projection);
  }

  void _editItem(StudioCourseMaterialTeacherItem item) {
    setState(() {
      _editingMaterialId = item.materialId;
      _selectedMediaAssetId = null;
      _selectedMaterialName = null;
      _selectedMediaType = null;
      _titleController.text = item.title;
      _descriptionController.text = item.description ?? '';
      _groupController.text = item.groupLabel ?? '';
      _orderController.text = item.displayOrder.toString();
      _reloadAcceptedDraft = _reloadDraftSignature;
    });
  }

  void _clearDraft() {
    setState(() {
      _editingMaterialId = null;
      _selectedMediaAssetId = null;
      _selectedMaterialName = null;
      _selectedMediaType = null;
      _titleController.clear();
      _descriptionController.clear();
      _groupController.clear();
      _orderController.text = '0';
      _reloadAcceptedDraft = _reloadDraftSignature;
    });
  }

  Future<void> _chooseMaterial() => withReloadOperation(_chooseMaterialGuarded);

  Future<void> _chooseMaterialGuarded() async {
    if (_uploading || _saving) {
      return;
    }
    final picked = await FilePicker.platform.pickFiles(withData: true);
    final file = picked?.files.single;
    final bytes = file?.bytes;
    if (file == null || bytes == null || bytes.isEmpty) {
      return;
    }
    final mediaType = _courseMaterialMediaTypeForName(file.name);
    final contentType = _courseMaterialContentTypeForName(file.name);
    if (mediaType == null || contentType == null) {
      if (!mounted) {
        return;
      }
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Materialet stöds inte ännu.')),
      );
      return;
    }
    setState(() => _uploading = true);
    try {
      final mediaAssetId = await ref
          .read(studioRepositoryProvider)
          .uploadClassroomCourseMaterial(
            classroomId: widget.payload.classroomId,
            data: bytes,
            filename: file.name,
            contentType: contentType,
            mediaType: mediaType,
          );
      if (!mounted) {
        return;
      }
      setState(() {
        _selectedMediaAssetId = mediaAssetId;
        _selectedMaterialName = file.name;
        _selectedMediaType = mediaType;
        if (_titleController.text.trim().isEmpty) {
          _titleController.text = _titleFromMaterialName(file.name);
        }
      });
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Materialet är redo att publiceras.')),
      );
    } catch (_) {
      if (!mounted) {
        return;
      }
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Materialet kunde inte göras redo.')),
      );
    } finally {
      if (mounted) {
        setState(() => _uploading = false);
      }
    }
  }

  Future<void> _saveMaterial() => withReloadOperation(_saveMaterialGuarded);

  Future<void> _saveMaterialGuarded() async {
    if (_saving || _uploading) {
      return;
    }
    final title = _titleController.text.trim();
    final order = int.tryParse(_orderController.text.trim());
    if (title.isEmpty || order == null || order < 0) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Fyll i titel och ordning.')),
      );
      return;
    }
    final editingMaterialId = _editingMaterialId;
    final mediaAssetId = _selectedMediaAssetId;
    if (editingMaterialId == null && mediaAssetId == null) {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Välj material innan du publicerar.')),
      );
      return;
    }

    setState(() => _saving = true);
    try {
      final repo = ref.read(studioRepositoryProvider);
      if (editingMaterialId == null) {
        await repo.publishCourseMaterial(
          classroomId: widget.payload.classroomId,
          title: title,
          description: _descriptionController.text,
          groupLabel: _groupController.text,
          displayOrder: order,
          mediaAssetId: mediaAssetId!,
        );
      } else if (mediaAssetId != null) {
        await repo.publishCourseMaterial(
          classroomId: widget.payload.classroomId,
          materialId: editingMaterialId,
          title: title,
          description: _descriptionController.text,
          groupLabel: _groupController.text,
          displayOrder: order,
          mediaAssetId: mediaAssetId,
        );
      } else {
        await repo.updateCourseMaterial(
          classroomId: widget.payload.classroomId,
          materialId: editingMaterialId,
          title: title,
          description: _descriptionController.text,
          groupLabel: _groupController.text,
          displayOrder: order,
        );
      }
      if (!mounted) {
        return;
      }
      _clearDraft();
      ref.invalidate(classroomEntryViewProvider(widget.payload.classroomId));
      await _refreshProjection();
      if (!mounted) {
        return;
      }
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Biblioteket uppdaterades.')),
      );
    } catch (_) {
      if (!mounted) {
        return;
      }
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Biblioteket kunde inte uppdateras.')),
      );
    } finally {
      if (mounted) {
        setState(() => _saving = false);
      }
    }
  }

  Future<void> _hideMaterial(String materialId) async {
    await _runMaterialAction(
      materialId: materialId,
      action: () => ref
          .read(studioRepositoryProvider)
          .hideCourseMaterial(
            classroomId: widget.payload.classroomId,
            materialId: materialId,
          ),
      successMessage: 'Materialet doldes.',
    );
  }

  Future<void> _archiveMaterial(String materialId) async {
    await _runMaterialAction(
      materialId: materialId,
      action: () => ref
          .read(studioRepositoryProvider)
          .archiveCourseMaterial(
            classroomId: widget.payload.classroomId,
            materialId: materialId,
          ),
      successMessage: 'Materialet arkiverades.',
    );
  }

  Future<void> _runMaterialAction({
    required String materialId,
    required Future<StudioCourseMaterialTeacherProjection> Function() action,
    required String successMessage,
  }) => withReloadOperation(
    () => _runMaterialActionGuarded(
      materialId: materialId,
      action: action,
      successMessage: successMessage,
    ),
  );

  Future<void> _runMaterialActionGuarded({
    required String materialId,
    required Future<StudioCourseMaterialTeacherProjection> Function() action,
    required String successMessage,
  }) async {
    if (_workingMaterialId != null || _saving || _uploading) {
      return;
    }
    setState(() => _workingMaterialId = materialId);
    try {
      final projection = await action();
      if (!mounted) {
        return;
      }
      setState(() => _projection = projection);
      _loadProjection();
      ref.invalidate(classroomEntryViewProvider(widget.payload.classroomId));
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text(successMessage)));
    } catch (_) {
      if (!mounted) {
        return;
      }
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Materialet kunde inte uppdateras.')),
      );
    } finally {
      if (mounted) {
        setState(() => _workingMaterialId = null);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return GlassCard(
      key: _courseMaterialControlsKey,
      padding: const EdgeInsets.all(22),
      opacity: 0.12,
      borderColor: Colors.white.withValues(alpha: 0.12),
      child: LayoutBuilder(
        builder: (context, constraints) {
          final wide = constraints.maxWidth >= _teacherClassroomPanelBreakpoint;
          return FutureBuilder<StudioCourseMaterialTeacherProjection>(
            future: _projectionFuture,
            builder: (context, snapshot) {
              final projection =
                  _projection ??
                  snapshot.data ??
                  const StudioCourseMaterialTeacherProjection(
                    state: 'empty',
                    reasonCode: 'course_material_teacher_empty',
                    items: [],
                  );
              final loading =
                  snapshot.connectionState == ConnectionState.waiting &&
                  _projection == null;
              final library = _CourseMaterialLibraryPanel(
                projection: projection,
                loading: loading,
                workingMaterialId: _workingMaterialId,
                onEdit: _editItem,
                onHide: _hideMaterial,
                onArchive: _archiveMaterial,
              );
              final editor = _CourseMaterialEditorPanel(
                titleController: _titleController,
                descriptionController: _descriptionController,
                groupController: _groupController,
                orderController: _orderController,
                editingMaterialId: _editingMaterialId,
                selectedMaterialName: _selectedMaterialName,
                selectedMediaType: _selectedMediaType,
                busy: _saving || _uploading,
                uploading: _uploading,
                onChooseMaterial: _chooseMaterial,
                onCancel: _clearDraft,
                onSave: _saveMaterial,
              );
              return Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Icon(
                        Icons.library_books_outlined,
                        color: theme.colorScheme.primary,
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        child: Text(
                          'Kursmaterial',
                          style: theme.textTheme.titleLarge?.copyWith(
                            fontWeight: FontWeight.w800,
                          ),
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 8),
                  Text(
                    'Bygg det materialbibliotek eleverna kan öppna från klassrummet.',
                    style: theme.textTheme.bodyMedium?.copyWith(height: 1.5),
                  ),
                  const SizedBox(height: 18),
                  if (wide)
                    Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Expanded(child: library),
                        const SizedBox(width: 18),
                        Expanded(child: editor),
                      ],
                    )
                  else
                    Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [library, const SizedBox(height: 16), editor],
                    ),
                ],
              );
            },
          );
        },
      ),
    );
  }
}

class _CourseMaterialLibraryPanel extends StatelessWidget {
  const _CourseMaterialLibraryPanel({
    required this.projection,
    required this.loading,
    required this.workingMaterialId,
    required this.onEdit,
    required this.onHide,
    required this.onArchive,
  });

  final StudioCourseMaterialTeacherProjection projection;
  final bool loading;
  final String? workingMaterialId;
  final ValueChanged<StudioCourseMaterialTeacherItem> onEdit;
  final ValueChanged<String> onHide;
  final ValueChanged<String> onArchive;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final items = projection.items;
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.08),
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: Colors.white.withValues(alpha: 0.12)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const _TeacherBoardSectionLabel(
              icon: Icons.visibility_outlined,
              label: 'Biblioteket nu',
            ),
            const SizedBox(height: 14),
            if (loading)
              const SizedBox(
                width: 20,
                height: 20,
                child: CircularProgressIndicator(strokeWidth: 2),
              )
            else if (items.isEmpty)
              Text(
                'Inget kursmaterial är publicerat ännu.',
                style: theme.textTheme.bodyMedium?.copyWith(height: 1.5),
              )
            else
              Column(
                children: [
                  for (final item in items) ...[
                    _CourseMaterialTeacherRow(
                      item: item,
                      working: workingMaterialId == item.materialId,
                      onEdit: () => onEdit(item),
                      onHide: item.visibility == 'hidden'
                          ? null
                          : () => onHide(item.materialId),
                      onArchive: item.materialStatus == 'archived'
                          ? null
                          : () => onArchive(item.materialId),
                    ),
                    if (item != items.last) const SizedBox(height: 10),
                  ],
                ],
              ),
          ],
        ),
      ),
    );
  }
}

class _CourseMaterialTeacherRow extends StatelessWidget {
  const _CourseMaterialTeacherRow({
    required this.item,
    required this.working,
    required this.onEdit,
    required this.onHide,
    required this.onArchive,
  });

  final StudioCourseMaterialTeacherItem item;
  final bool working;
  final VoidCallback onEdit;
  final VoidCallback? onHide;
  final VoidCallback? onArchive;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final muted = theme.colorScheme.onSurface.withValues(alpha: 0.68);
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.06),
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: Colors.white.withValues(alpha: 0.1)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Icon(
                  _courseMaterialIcon(item.mediaType),
                  size: 20,
                  color: theme.colorScheme.primary,
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: Text(
                    item.title,
                    style: theme.textTheme.bodyLarge?.copyWith(
                      height: 1.35,
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                ),
              ],
            ),
            if ((item.description ?? '').trim().isNotEmpty) ...[
              const SizedBox(height: 8),
              Text(
                item.description!.trim(),
                style: theme.textTheme.bodySmall?.copyWith(
                  height: 1.45,
                  color: muted,
                ),
              ),
            ],
            const SizedBox(height: 10),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                _TeacherClassroomBadge(
                  icon: Icons.layers_outlined,
                  label: item.groupLabel?.trim().isNotEmpty == true
                      ? item.groupLabel!.trim()
                      : 'Utan grupp',
                ),
                _TeacherClassroomBadge(
                  icon: item.visibility == 'visible'
                      ? Icons.visibility_outlined
                      : Icons.visibility_off_outlined,
                  label: item.visibility == 'visible' ? 'Synligt' : 'Dolt',
                ),
                if (item.materialStatus == 'archived')
                  const _TeacherClassroomBadge(
                    icon: Icons.archive_outlined,
                    label: 'Arkiverat',
                  ),
              ],
            ),
            const SizedBox(height: 10),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                TextButton(
                  onPressed: working ? null : onEdit,
                  child: const Text('Redigera'),
                ),
                TextButton(
                  onPressed: working ? null : onHide,
                  child: const Text('Dölj'),
                ),
                TextButton(
                  onPressed: working ? null : onArchive,
                  child: working
                      ? const SizedBox(
                          width: 18,
                          height: 18,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : const Text('Arkivera'),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

class _CourseMaterialEditorPanel extends StatelessWidget {
  const _CourseMaterialEditorPanel({
    required this.titleController,
    required this.descriptionController,
    required this.groupController,
    required this.orderController,
    required this.editingMaterialId,
    required this.selectedMaterialName,
    required this.selectedMediaType,
    required this.busy,
    required this.uploading,
    required this.onChooseMaterial,
    required this.onCancel,
    required this.onSave,
  });

  final TextEditingController titleController;
  final TextEditingController descriptionController;
  final TextEditingController groupController;
  final TextEditingController orderController;
  final String? editingMaterialId;
  final String? selectedMaterialName;
  final String? selectedMediaType;
  final bool busy;
  final bool uploading;
  final VoidCallback onChooseMaterial;
  final VoidCallback onCancel;
  final VoidCallback onSave;

  @override
  Widget build(BuildContext context) {
    final hasMaterial = selectedMaterialName?.trim().isNotEmpty == true;
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.06),
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: Colors.white.withValues(alpha: 0.12)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            _TeacherBoardSectionLabel(
              icon: Icons.add_circle_outline,
              label: editingMaterialId == null
                  ? 'Nytt material'
                  : 'Uppdatera material',
            ),
            const SizedBox(height: 14),
            _TeacherClassroomTextField(
              key: _courseMaterialTitleFieldKey,
              controller: titleController,
              enabled: !busy,
              label: 'Titel',
              hintText: 'Ex. Övningshäfte',
            ),
            const SizedBox(height: 12),
            _TeacherClassroomTextField(
              key: _courseMaterialDescriptionFieldKey,
              controller: descriptionController,
              enabled: !busy,
              label: 'Beskrivning',
              hintText: 'Kort vägledning till materialet.',
              minLines: 3,
              maxLines: 5,
              maxLength: 1200,
            ),
            const SizedBox(height: 12),
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Expanded(
                  flex: 3,
                  child: _TeacherClassroomTextField(
                    key: _courseMaterialGroupFieldKey,
                    controller: groupController,
                    enabled: !busy,
                    label: 'Grupp',
                    hintText: 'Ex. Vecka 1',
                  ),
                ),
                const SizedBox(width: 12),
                Expanded(
                  flex: 2,
                  child: _TeacherClassroomTextField(
                    key: _courseMaterialOrderFieldKey,
                    controller: orderController,
                    enabled: !busy,
                    label: 'Ordning',
                    hintText: '0',
                    keyboardType: TextInputType.number,
                  ),
                ),
              ],
            ),
            const SizedBox(height: 14),
            TextButton.icon(
              onPressed: busy ? null : onChooseMaterial,
              icon: uploading
                  ? const SizedBox(
                      width: 18,
                      height: 18,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    )
                  : const Icon(Icons.upload_file_outlined),
              label: Text(hasMaterial ? 'Byt material' : 'Välj material'),
            ),
            if (hasMaterial) ...[
              const SizedBox(height: 8),
              _TeacherBoardSectionLabel(
                icon: _courseMaterialIcon(selectedMediaType ?? ''),
                label: selectedMaterialName!.trim(),
              ),
            ],
            const SizedBox(height: 14),
            Wrap(
              spacing: 10,
              runSpacing: 10,
              alignment: WrapAlignment.end,
              children: [
                TextButton(
                  onPressed: busy ? null : onCancel,
                  child: const Text('Rensa'),
                ),
                GradientButton.tonal(
                  onPressed: busy ? null : onSave,
                  child: busy
                      ? const SizedBox(
                          width: 18,
                          height: 18,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : Text(
                          editingMaterialId == null
                              ? 'Publicera material'
                              : 'Spara',
                        ),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

class _TeacherReplayPreparationNotice extends StatelessWidget {
  const _TeacherReplayPreparationNotice({required this.preparation});

  final StudioTeacherReplayPreparation preparation;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final failed = preparation.state.trim() == 'preparation_failed';
    final accent = failed ? theme.colorScheme.error : theme.colorScheme.primary;
    return DecoratedBox(
      key: _teacherReplayPreparationKey,
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.08),
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: accent.withValues(alpha: 0.28)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(
              failed ? Icons.error_outline : Icons.hourglass_empty_outlined,
              color: accent,
              size: 20,
            ),
            const SizedBox(width: 12),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    preparation.label ?? '',
                    style: theme.textTheme.titleMedium?.copyWith(
                      fontWeight: FontWeight.w800,
                    ),
                  ),
                  const SizedBox(height: 6),
                  Text(
                    preparation.detail ?? '',
                    style: theme.textTheme.bodyMedium?.copyWith(height: 1.45),
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _TeacherReplayTransitionError extends StatelessWidget {
  const _TeacherReplayTransitionError({required this.onRetry});

  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.08),
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: Colors.white.withValues(alpha: 0.12)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              'Återblicken kunde inte hämtas just nu.',
              style: theme.textTheme.titleMedium?.copyWith(
                fontWeight: FontWeight.w800,
              ),
            ),
            const SizedBox(height: 8),
            Text(
              'Klassrummet finns kvar. Försök igen när du vill se om återblicken är redo.',
              style: theme.textTheme.bodyMedium?.copyWith(height: 1.45),
            ),
            const SizedBox(height: 12),
            TextButton.icon(
              onPressed: onRetry,
              icon: const Icon(Icons.refresh_rounded),
              label: const Text('Försök igen'),
            ),
          ],
        ),
      ),
    );
  }
}

class _ReplayPublicationControls extends ConsumerStatefulWidget {
  const _ReplayPublicationControls({required this.payload});

  final ClassroomEntryViewPayload payload;

  @override
  ConsumerState<_ReplayPublicationControls> createState() =>
      _ReplayPublicationControlsState();
}

class _ReplayPublicationControlsState
    extends ConsumerState<_ReplayPublicationControls>
    with LiveClassroomReloadGuardOwner<_ReplayPublicationControls> {
  Future<StudioReplayTeacherProjection>? _projectionFuture;
  StudioReplayTeacherProjection? _projection;
  StudioReplayTeacherProjection? _lastDeliveredProjection;
  StudioReplayTeacherItem? _selectedItem;
  String? _workingReplayId;
  bool _publishing = false;

  @override
  Set<LiveClassroomReloadBlocker> get reloadBlockers => {
    if (_selectedItem != null) LiveClassroomReloadBlocker.draft,
    if (_publishing || _workingReplayId != null)
      LiveClassroomReloadBlocker.operation,
  };
  String? _observedProjectionKey;
  bool _observedFailure = false;
  StudioTeacherReplayPreparation? _preparation;
  Timer? _preparationTimer;
  bool _preparationWasMoving = false;

  @override
  void initState() {
    super.initState();
    _loadProjection();
    _loadPreparation();
  }

  @override
  void dispose() {
    _preparationTimer?.cancel();
    super.dispose();
  }

  Future<void> _loadPreparation() async {
    final gatheringId = widget.payload.liveState.gatheringId;
    if (gatheringId == null || gatheringId.trim().isEmpty) {
      return;
    }
    StudioTeacherReplayPreparation? next;
    try {
      next = await ref
          .read(studioRepositoryProvider)
          .fetchTeacherReplayPreparation(
            classroomId: widget.payload.classroomId,
            gatheringId: gatheringId,
          );
    } catch (_) {
      return;
    }
    if (!mounted) {
      return;
    }
    final reachedTheReplay =
        next.reasonCode.trim() == 'classroom.replay.preparation.replay_exists';
    setState(() {
      _preparation = next;
    });
    if (next.backendCanStillMove) {
      _preparationWasMoving = true;
      _preparationTimer ??= Timer.periodic(
        _replayPreparationRefreshInterval,
        (_) => _loadPreparation(),
      );
      return;
    }
    _preparationTimer?.cancel();
    _preparationTimer = null;
    if (reachedTheReplay && _preparationWasMoving) {
      _preparationWasMoving = false;
      setState(_loadProjection);
    }
  }

  void _loadProjection() {
    _observeReplayTransition(
      'teacher_replay_transition_started',
      state: 'loading',
      reasonCode: null,
      itemCount: 0,
      outcome: 'started',
    );
    final future = ref
        .read(studioRepositoryProvider)
        .fetchTeacherReplays(classroomId: widget.payload.classroomId)
        .then((projection) {
          _lastDeliveredProjection = projection;
          return projection;
        });
    future.then(
      _observeProjection,
      onError: (Object error, StackTrace _) {
        if (!mounted || _observedFailure) {
          return;
        }
        _observedFailure = true;
        _observeReplayTransition(
          'teacher_replay_unavailable',
          state: 'unavailable',
          reasonCode: 'classroom.replay.unavailable',
          itemCount: 0,
          outcome: 'failure',
          severity: ObservabilitySeverity.warning,
          error: error,
        );
      },
    );
    _projectionFuture = future;
  }

  void _retryProjection() {
    setState(() {
      _observedFailure = false;
      _loadProjection();
    });
  }

  void _observeProjection(StudioReplayTeacherProjection projection) {
    if (!mounted) {
      return;
    }
    final snapshotKey = [
      projection.state,
      projection.reasonCode,
      projection.items.length,
    ].join('|');
    if (snapshotKey == _observedProjectionKey) {
      return;
    }
    _observedProjectionKey = snapshotKey;
    _observeReplayTransition(
      _teacherReplayTransitionEventName(projection.state),
      state: projection.state,
      reasonCode: projection.reasonCode,
      itemCount: projection.items.length,
    );
  }

  void _observeReplayTransition(
    String eventName, {
    required String state,
    required String? reasonCode,
    required int itemCount,
    String outcome = 'success',
    String severity = ObservabilitySeverity.info,
    Object? error,
  }) {
    AveliObservability.emit(
      eventName: eventName,
      category: ObservabilityCategory.media,
      phase: 'live_classroom_replay_transition',
      owner: 'teacher_replay_transition',
      outcome: outcome,
      severity: severity,
      data: <String, Object?>{
        'audience': 'teacher',
        'classroom_id': widget.payload.classroomId,
        'live_state': widget.payload.liveState.state,
        'recording_state': widget.payload.recording.state,
        'replay_state': state,
        'reason_code': reasonCode,
        'item_count': itemCount,
        'provider_visible': false,
        'transport_visible': false,
        'storage_visible': false,
        'recording_artifact_visible': false,
        'worker_visible': false,
        'media_promotion_visible': false,
        'replay_publication_mutation': false,
        if (error != null)
          'failure_class': AveliObservability.failureClass(error),
      },
    );
  }

  void _preparePublish(StudioReplayTeacherItem item) {
    setState(() => _selectedItem = item);
  }

  void _clearDraft() {
    setState(() => _selectedItem = null);
  }

  Future<void> _publishReplay() => withReloadOperation(_publishReplayGuarded);

  Future<void> _publishReplayGuarded() async {
    final selected = _selectedItem;
    if (selected == null || _publishing) {
      return;
    }
    final replayId = selected.replayId;
    if (replayId == null || !selected.canPublish) {
      return;
    }
    setState(() => _publishing = true);
    try {
      final projection = await ref
          .read(studioRepositoryProvider)
          .publishReplay(
            classroomId: widget.payload.classroomId,
            replayId: replayId,
          );
      if (!mounted) {
        return;
      }
      setState(() {
        _projection = projection;
        _selectedItem = null;
      });
      _loadProjection();
      ref.invalidate(classroomEntryViewProvider(widget.payload.classroomId));
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Återblicken publicerades.')),
      );
    } catch (error) {
      if (!mounted) {
        return;
      }
      final alreadyPublished =
          _errorDetailCode(error) == 'replay_publication_not_hidden';
      setState(() {
        if (alreadyPublished) {
          _selectedItem = null;
        }
        _projection = null;
      });
      _loadProjection();
      if (alreadyPublished) {
        ref.invalidate(classroomEntryViewProvider(widget.payload.classroomId));
      }
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(_replayPublishFailureMessage(error))),
      );
    } finally {
      if (mounted) {
        setState(() => _publishing = false);
      }
    }
  }

  Future<void> _removeReplay(StudioReplayTeacherItem item) =>
      withReloadOperation(() => _removeReplayGuarded(item));

  Future<void> _removeReplayGuarded(StudioReplayTeacherItem item) async {
    final replayId = item.replayId;
    if (replayId == null) {
      return;
    }
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('Ta bort reprisen för alla elever?'),
        content: Text(item.title),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(dialogContext).pop(false),
            child: const Text('Avbryt'),
          ),
          TextButton(
            onPressed: () => Navigator.of(dialogContext).pop(true),
            child: const Text('Ta bort'),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) {
      return;
    }
    await _runReplayAction(
      replayId: replayId,
      action: () => ref
          .read(studioRepositoryProvider)
          .removeReplay(
            classroomId: widget.payload.classroomId,
            replayId: replayId,
          ),
      successMessage: 'Reprisen togs bort.',
    );
  }

  Future<void> _runReplayAction({
    required String replayId,
    required Future<StudioReplayTeacherProjection> Function() action,
    required String successMessage,
  }) => withReloadOperation(
    () => _runReplayActionGuarded(
      replayId: replayId,
      action: action,
      successMessage: successMessage,
    ),
  );

  Future<void> _runReplayActionGuarded({
    required String replayId,
    required Future<StudioReplayTeacherProjection> Function() action,
    required String successMessage,
  }) async {
    if (_workingReplayId != null || _publishing) {
      return;
    }
    setState(() => _workingReplayId = replayId);
    try {
      final projection = await action();
      if (!mounted) {
        return;
      }
      setState(() => _projection = projection);
      _loadProjection();
      ref.invalidate(classroomEntryViewProvider(widget.payload.classroomId));
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text(successMessage)));
    } catch (_) {
      if (!mounted) {
        return;
      }
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Återblicken kunde inte uppdateras.')),
      );
    } finally {
      if (mounted) {
        setState(() => _workingReplayId = null);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return GlassCard(
      key: _replayPublicationControlsKey,
      padding: const EdgeInsets.all(22),
      opacity: 0.12,
      borderColor: Colors.white.withValues(alpha: 0.12),
      child: LayoutBuilder(
        builder: (context, constraints) {
          final wide = constraints.maxWidth >= _teacherClassroomPanelBreakpoint;
          return FutureBuilder<StudioReplayTeacherProjection>(
            future: _projectionFuture,
            builder: (context, snapshot) {
              final projection =
                  _projection ??
                  snapshot.data ??
                  _lastDeliveredProjection ??
                  const StudioReplayTeacherProjection(
                    state: 'unavailable',
                    reasonCode: 'classroom.replay.unavailable',
                    items: [],
                  );
              final loading =
                  snapshot.connectionState == ConnectionState.waiting &&
                  _projection == null;
              final failed = snapshot.hasError;
              final delivered =
                  _projection ?? snapshot.data ?? _lastDeliveredProjection;
              final Widget listPanel = _ReplayPublicationListPanel(
                projection: projection,
                loading: loading,
                workingReplayId: _workingReplayId,
                selectedItem: _selectedItem,
                onPublishIntent: _preparePublish,
                onRemove: _removeReplay,
              );
              final preparation = _preparation;
              final Widget? preparationNotice =
                  preparation == null || preparation.isSilent
                  ? null
                  : _TeacherReplayPreparationNotice(preparation: preparation);
              final Widget list = KeyedSubtree(
                key: _teacherReplayTransitionKey,
                child: !failed
                    ? listPanel
                    : delivered == null
                    ? _TeacherReplayTransitionError(onRetry: _retryProjection)
                    : Column(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          _TeacherReplayTransitionError(
                            onRetry: _retryProjection,
                          ),
                          const SizedBox(height: 16),
                          listPanel,
                        ],
                      ),
              );
              final editor = _ReplayPublicationEditorPanel(
                selectedItem: _selectedItem,
                busy: _publishing,
                onCancel: _clearDraft,
                onPublish: _publishReplay,
              );
              return Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Icon(
                        Icons.replay_circle_filled_outlined,
                        color: theme.colorScheme.primary,
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        child: Text(
                          'Återblickar',
                          style: theme.textTheme.titleLarge?.copyWith(
                            fontWeight: FontWeight.w800,
                          ),
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 8),
                  Text(
                    'Välj vilka tidigare samlingar eleverna kan återvända till.',
                    style: theme.textTheme.bodyMedium?.copyWith(height: 1.5),
                  ),
                  if (preparationNotice != null) ...[
                    const SizedBox(height: 16),
                    preparationNotice,
                  ],
                  const SizedBox(height: 18),
                  if (wide)
                    Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Expanded(child: list),
                        const SizedBox(width: 18),
                        Expanded(child: editor),
                      ],
                    )
                  else
                    Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [list, const SizedBox(height: 16), editor],
                    ),
                ],
              );
            },
          );
        },
      ),
    );
  }
}

class _ReplayPublicationListPanel extends StatelessWidget {
  const _ReplayPublicationListPanel({
    required this.projection,
    required this.loading,
    required this.workingReplayId,
    required this.selectedItem,
    required this.onPublishIntent,
    required this.onRemove,
  });

  final StudioReplayTeacherProjection projection;
  final bool loading;
  final String? workingReplayId;
  final StudioReplayTeacherItem? selectedItem;
  final ValueChanged<StudioReplayTeacherItem> onPublishIntent;
  final ValueChanged<StudioReplayTeacherItem> onRemove;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final items = projection.items;
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.08),
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: Colors.white.withValues(alpha: 0.12)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const _TeacherBoardSectionLabel(
              icon: Icons.visibility_outlined,
              label: 'Det eleverna ser',
            ),
            const SizedBox(height: 14),
            if (loading)
              Row(
                children: [
                  const SizedBox(
                    width: 20,
                    height: 20,
                    child: CircularProgressIndicator(strokeWidth: 2),
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Text(
                      'Återblicken kontrolleras',
                      style: theme.textTheme.bodyMedium?.copyWith(height: 1.5),
                    ),
                  ),
                ],
              )
            else if (items.isEmpty)
              Text(
                'Här visas de repriser eleverna ser. En inspelning publiceras '
                'av sig själv när den är klar – just nu finns ingen.',
                style: theme.textTheme.bodyMedium?.copyWith(height: 1.5),
              )
            else
              Column(
                children: [
                  for (final item in items) ...[
                    _ReplayPublicationRow(
                      item: item,
                      selected:
                          selectedItem?.recordingArtifactId ==
                          item.recordingArtifactId,
                      working:
                          item.replayId != null &&
                          workingReplayId == item.replayId,
                      onPublishIntent: item.replayId != null && item.canPublish
                          ? () => onPublishIntent(item)
                          : null,
                      onRemove: item.replayId != null && item.canRemove
                          ? () => onRemove(item)
                          : null,
                    ),
                    if (item != items.last) const SizedBox(height: 10),
                  ],
                ],
              ),
          ],
        ),
      ),
    );
  }
}

class _ReplayPublicationRow extends StatelessWidget {
  const _ReplayPublicationRow({
    required this.item,
    required this.selected,
    required this.working,
    required this.onPublishIntent,
    required this.onRemove,
  });

  final StudioReplayTeacherItem item;
  final bool selected;
  final bool working;
  final VoidCallback? onPublishIntent;
  final VoidCallback? onRemove;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final muted = theme.colorScheme.onSurface.withValues(alpha: 0.68);
    final publishedAt = _formatTeacherClassroomDateTime(item.publishedAt);
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: selected ? 0.1 : 0.06),
        borderRadius: BorderRadius.circular(16),
        border: Border.all(
          color: selected
              ? theme.colorScheme.primary.withValues(alpha: 0.36)
              : Colors.white.withValues(alpha: 0.1),
        ),
      ),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Icon(
                  _replayMediaIcon(item.mediaType),
                  size: 20,
                  color: theme.colorScheme.primary,
                ),
                const SizedBox(width: 10),
                Expanded(
                  child: Text(
                    item.title,
                    style: theme.textTheme.bodyLarge?.copyWith(
                      height: 1.35,
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                ),
              ],
            ),
            if ((item.description ?? '').trim().isNotEmpty) ...[
              const SizedBox(height: 8),
              Text(
                item.description!.trim(),
                style: theme.textTheme.bodySmall?.copyWith(
                  height: 1.45,
                  color: muted,
                ),
              ),
            ],
            const SizedBox(height: 10),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                _TeacherClassroomBadge(
                  icon: _replayStatusIcon(item.publicationStatus),
                  label: _replayStatusLabel(item.publicationStatus),
                ),
                _TeacherClassroomBadge(
                  icon: _replayMediaIcon(item.mediaType),
                  label: _replayMediaLabel(item.mediaType),
                ),
                if (publishedAt != null)
                  _TeacherClassroomBadge(
                    icon: Icons.schedule_outlined,
                    label: publishedAt,
                  ),
              ],
            ),
            const SizedBox(height: 10),
            Text(
              _replayStatusHelp(item.publicationStatus),
              style: theme.textTheme.bodySmall?.copyWith(
                height: 1.45,
                color: muted,
              ),
            ),
            const SizedBox(height: 10),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                if (item.awaitingTeacherPublish)
                  TextButton(
                    onPressed: working ? null : onPublishIntent,
                    child: const Text('Publicera'),
                  ),
                TextButton(
                  onPressed: working ? null : onRemove,
                  child: working
                      ? const SizedBox(
                          width: 18,
                          height: 18,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : const Text('Ta bort'),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

class _ReplayPublicationEditorPanel extends StatelessWidget {
  const _ReplayPublicationEditorPanel({
    required this.selectedItem,
    required this.busy,
    required this.onCancel,
    required this.onPublish,
  });

  final StudioReplayTeacherItem? selectedItem;
  final bool busy;
  final VoidCallback onCancel;
  final VoidCallback onPublish;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final hasSelection = selectedItem != null;
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.06),
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: Colors.white.withValues(alpha: 0.12)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const _TeacherBoardSectionLabel(
              icon: Icons.edit_note_outlined,
              label: 'Publicering',
            ),
            const SizedBox(height: 14),
            if (!hasSelection)
              Text(
                'Korta inspelningar publiceras inte av sig själva. Välj en om '
                'du vill att eleverna ska se den ändå.',
                style: theme.textTheme.bodyMedium?.copyWith(height: 1.5),
              )
            else ...[
              Text(
                selectedItem!.title,
                style: theme.textTheme.bodyLarge?.copyWith(
                  height: 1.35,
                  fontWeight: FontWeight.w700,
                ),
              ),
              const SizedBox(height: 8),
              Text(
                'Återblicken blir synlig för eleverna i klassrummet.',
                style: theme.textTheme.bodyMedium?.copyWith(height: 1.5),
              ),
              const SizedBox(height: 14),
              Wrap(
                spacing: 10,
                runSpacing: 10,
                alignment: WrapAlignment.end,
                children: [
                  TextButton(
                    onPressed: busy ? null : onCancel,
                    child: const Text('Avbryt'),
                  ),
                  GradientButton.tonal(
                    onPressed: busy ? null : onPublish,
                    child: busy
                        ? const SizedBox(
                            width: 18,
                            height: 18,
                            child: CircularProgressIndicator(strokeWidth: 2),
                          )
                        : const Text('Publicera'),
                  ),
                ],
              ),
            ],
          ],
        ),
      ),
    );
  }
}

class _TeacherConversationControls extends ConsumerStatefulWidget {
  const _TeacherConversationControls({required this.payload});

  final ClassroomEntryViewPayload payload;

  @override
  ConsumerState<_TeacherConversationControls> createState() =>
      _TeacherConversationControlsState();
}

class _TeacherConversationControlsState
    extends ConsumerState<_TeacherConversationControls>
    with LiveClassroomReloadGuardOwner<_TeacherConversationControls> {
  late final TextEditingController _controller;
  Future<ClassroomConversationProjection>? _projectionFuture;
  ClassroomConversationProjection? _projection;
  bool _posting = false;
  String? _workingMessageId;

  @override
  Set<LiveClassroomReloadBlocker> get reloadBlockers => {
    if (_controller.text.isNotEmpty) LiveClassroomReloadBlocker.draft,
    if (_posting || _workingMessageId != null)
      LiveClassroomReloadBlocker.operation,
  };

  @override
  void initState() {
    super.initState();
    _controller = TextEditingController();
    watchReloadTextController(_controller);
    _loadProjection();
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  void _loadProjection() {
    _projectionFuture = ref
        .read(studioRepositoryProvider)
        .fetchTeacherConversation(classroomId: widget.payload.classroomId);
  }

  Future<void> _postMessage() => withReloadOperation(_postMessageGuarded);

  Future<void> _postMessageGuarded() async {
    final body = _controller.text.trim();
    if (body.isEmpty || _posting || _workingMessageId != null) {
      return;
    }
    setState(() => _posting = true);
    try {
      final projection = await ref
          .read(studioRepositoryProvider)
          .postTeacherConversationMessage(
            classroomId: widget.payload.classroomId,
            messageBody: body,
          );
      if (!mounted) {
        return;
      }
      _controller.clear();
      setState(() => _projection = projection);
      _loadProjection();
      ref.invalidate(classroomEntryViewProvider(widget.payload.classroomId));
      final messenger = ScaffoldMessenger.of(context)..removeCurrentSnackBar();
      messenger.showSnackBar(
        const SnackBar(content: Text('Reflektionen delades.')),
      );
    } catch (_) {
      if (!mounted) {
        return;
      }
      final messenger = ScaffoldMessenger.of(context)..removeCurrentSnackBar();
      messenger.showSnackBar(
        const SnackBar(content: Text('Reflektionen kunde inte delas.')),
      );
    } finally {
      if (mounted) {
        setState(() => _posting = false);
      }
    }
  }

  Future<void> _pinMessage(ClassroomConversationMessage message) {
    return _runMessageAction(
      messageId: message.messageId,
      action: () => ref
          .read(studioRepositoryProvider)
          .pinTeacherConversationMessage(
            classroomId: widget.payload.classroomId,
            messageId: message.messageId,
          ),
      successMessage: 'Reflektionen fästes.',
    );
  }

  Future<void> _unpinMessage(ClassroomConversationMessage message) {
    return _runMessageAction(
      messageId: message.messageId,
      action: () => ref
          .read(studioRepositoryProvider)
          .unpinTeacherConversationMessage(
            classroomId: widget.payload.classroomId,
            messageId: message.messageId,
          ),
      successMessage: 'Fästningen togs bort.',
    );
  }

  Future<void> _runMessageAction({
    required String messageId,
    required Future<ClassroomConversationProjection> Function() action,
    required String successMessage,
  }) => withReloadOperation(
    () => _runMessageActionGuarded(
      messageId: messageId,
      action: action,
      successMessage: successMessage,
    ),
  );

  Future<void> _runMessageActionGuarded({
    required String messageId,
    required Future<ClassroomConversationProjection> Function() action,
    required String successMessage,
  }) async {
    if (_workingMessageId != null || _posting) {
      return;
    }
    setState(() => _workingMessageId = messageId);
    try {
      final projection = await action();
      if (!mounted) {
        return;
      }
      setState(() => _projection = projection);
      _loadProjection();
      ref.invalidate(classroomEntryViewProvider(widget.payload.classroomId));
      final messenger = ScaffoldMessenger.of(context)..removeCurrentSnackBar();
      messenger.showSnackBar(SnackBar(content: Text(successMessage)));
    } catch (_) {
      if (!mounted) {
        return;
      }
      final messenger = ScaffoldMessenger.of(context)..removeCurrentSnackBar();
      messenger.showSnackBar(
        const SnackBar(content: Text('Samtalet kunde inte uppdateras.')),
      );
    } finally {
      if (mounted) {
        setState(() => _workingMessageId = null);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return GlassCard(
      key: _teacherConversationControlsKey,
      padding: const EdgeInsets.all(22),
      opacity: 0.12,
      borderColor: Colors.white.withValues(alpha: 0.12),
      child: LayoutBuilder(
        builder: (context, constraints) {
          final wide = constraints.maxWidth >= _teacherClassroomPanelBreakpoint;
          return FutureBuilder<ClassroomConversationProjection>(
            future: _projectionFuture,
            builder: (context, snapshot) {
              final projection =
                  _projection ?? snapshot.data ?? _emptyTeacherConversation();
              final loading =
                  snapshot.connectionState == ConnectionState.waiting &&
                  _projection == null;
              final currentAndTimeline = _TeacherConversationTimelinePanel(
                projection: projection,
                loading: loading,
                workingMessageId: _workingMessageId,
                onPin: _pinMessage,
                onUnpin: _unpinMessage,
              );
              final composer = _TeacherConversationComposerPanel(
                controller: _controller,
                posting: _posting,
                onPost: _postMessage,
              );
              return Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Icon(
                        Icons.forum_outlined,
                        color: theme.colorScheme.primary,
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        child: Text(
                          'Samtal',
                          style: theme.textTheme.titleLarge?.copyWith(
                            fontWeight: FontWeight.w800,
                          ),
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 8),
                  Text(
                    'Led klassrummets reflektion och fäst det som ska vara lätt att återvända till.',
                    style: theme.textTheme.bodyMedium?.copyWith(height: 1.5),
                  ),
                  const SizedBox(height: 18),
                  if (wide)
                    Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Expanded(child: currentAndTimeline),
                        const SizedBox(width: 18),
                        Expanded(child: composer),
                      ],
                    )
                  else
                    Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        currentAndTimeline,
                        const SizedBox(height: 16),
                        composer,
                      ],
                    ),
                ],
              );
            },
          );
        },
      ),
    );
  }
}

class _TeacherConversationTimelinePanel extends StatelessWidget {
  const _TeacherConversationTimelinePanel({
    required this.projection,
    required this.loading,
    required this.workingMessageId,
    required this.onPin,
    required this.onUnpin,
  });

  final ClassroomConversationProjection projection;
  final bool loading;
  final String? workingMessageId;
  final ValueChanged<ClassroomConversationMessage> onPin;
  final ValueChanged<ClassroomConversationMessage> onUnpin;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final messages = projection.messages;
    final pinned = projection.pinnedMessages;
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.08),
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: Colors.white.withValues(alpha: 0.12)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: ClassroomConversationMessageWindow(
          key: const ValueKey<String>('teacher-conversation-message-window'),
          minimumMessageHeight: 176,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              const _TeacherBoardSectionLabel(
                icon: Icons.push_pin_outlined,
                label: 'Fäst just nu',
              ),
              const SizedBox(height: 14),
              if (loading)
                const SizedBox(
                  width: 20,
                  height: 20,
                  child: CircularProgressIndicator(strokeWidth: 2),
                )
              else
                ClassroomConversationMessageList(
                  key: _teacherConversationPinnedKey,
                  minimumMessageHeight: 176,
                  children: [
                    for (final message in pinned)
                      _TeacherConversationMessageRow(
                        message: message,
                        compact: true,
                        working: workingMessageId == message.messageId,
                        onPin: () => onPin(message),
                        onUnpin: () => onUnpin(message),
                      ),
                  ],
                ),
              const SizedBox(height: 18),
              const _TeacherBoardSectionLabel(
                icon: Icons.auto_stories_outlined,
                label: 'Reflektioner',
              ),
              const SizedBox(height: 14),
              if (!loading && messages.isEmpty)
                Text(
                  'Samtalet är stilla. När du eller eleverna delar en reflektion visas den här.',
                  style: theme.textTheme.bodyMedium?.copyWith(height: 1.5),
                )
              else if (!loading)
                ClassroomConversationMessageList(
                  key: _teacherConversationTimelineKey,
                  minimumMessageHeight: 176,
                  children: [
                    for (final message in messages)
                      _TeacherConversationMessageRow(
                        message: message,
                        working: workingMessageId == message.messageId,
                        onPin: () => onPin(message),
                        onUnpin: () => onUnpin(message),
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

class _TeacherConversationMessageRow extends StatelessWidget {
  const _TeacherConversationMessageRow({
    required this.message,
    required this.working,
    required this.onPin,
    required this.onUnpin,
    this.compact = false,
  });

  final ClassroomConversationMessage message;
  final bool working;
  final VoidCallback onPin;
  final VoidCallback onUnpin;
  final bool compact;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final muted = theme.colorScheme.onSurface.withValues(alpha: 0.68);
    final created = _formatTeacherClassroomDateTime(message.createdAt);
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: compact ? 0.08 : 0.06),
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: Colors.white.withValues(alpha: 0.1)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            if (message.authorDisplayName != null) ...[
              Row(
                crossAxisAlignment: CrossAxisAlignment.center,
                children: [
                  ExcludeSemantics(
                    child: AppAvatar(
                      key: ValueKey<String>(
                        'teacher-conversation-avatar-${message.messageId}',
                      ),
                      url: message.authorAvatarUrl,
                      size: 30,
                    ),
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Text(
                      message.authorDisplayName!,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: theme.textTheme.labelMedium?.copyWith(
                        fontWeight: FontWeight.w800,
                      ),
                    ),
                  ),
                ],
              ),
              if (message.pinned || (created != null && !compact)) ...[
                const SizedBox(height: 8),
                Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  children: [
                    if (message.pinned)
                      const _TeacherClassroomBadge(
                        icon: Icons.push_pin_outlined,
                        label: 'Fäst',
                      ),
                    if (created != null && !compact)
                      _TeacherClassroomBadge(
                        icon: Icons.schedule_outlined,
                        label: created,
                      ),
                  ],
                ),
              ],
            ] else
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [
                  _TeacherClassroomBadge(
                    icon: _teacherConversationAuthorIcon(message),
                    label: _teacherConversationAuthorLabel(message),
                  ),
                  if (message.pinned)
                    const _TeacherClassroomBadge(
                      icon: Icons.push_pin_outlined,
                      label: 'Fäst',
                    ),
                  if (created != null && !compact)
                    _TeacherClassroomBadge(
                      icon: Icons.schedule_outlined,
                      label: created,
                    ),
                ],
              ),
            const SizedBox(height: 10),
            Text(
              _teacherConversationBody(message),
              style: theme.textTheme.bodyMedium?.copyWith(
                height: 1.45,
                color: message.messageBody == null ? muted : null,
                fontStyle: message.messageBody == null
                    ? FontStyle.italic
                    : null,
              ),
            ),
            const SizedBox(height: 10),
            Align(
              alignment: Alignment.centerLeft,
              child: TextButton.icon(
                onPressed: working
                    ? null
                    : message.pinned
                    ? onUnpin
                    : onPin,
                icon: working
                    ? const SizedBox(
                        width: 18,
                        height: 18,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      )
                    : Icon(
                        message.pinned
                            ? Icons.push_pin_outlined
                            : Icons.push_pin_outlined,
                        size: 18,
                      ),
                label: Text(message.pinned ? 'Ta bort fästning' : 'Fäst'),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _TeacherConversationComposerPanel extends StatelessWidget {
  const _TeacherConversationComposerPanel({
    required this.controller,
    required this.posting,
    required this.onPost,
  });

  final TextEditingController controller;
  final bool posting;
  final VoidCallback onPost;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.06),
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: Colors.white.withValues(alpha: 0.12)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const _TeacherBoardSectionLabel(
              icon: Icons.edit_note_outlined,
              label: 'Dela med samtalet',
            ),
            const SizedBox(height: 14),
            Text(
              'Skriv långsamt och tydligt. Samtalet ska stödja reflektion, inte skapa brus.',
              style: theme.textTheme.bodyMedium?.copyWith(height: 1.5),
            ),
            const SizedBox(height: 14),
            TextField(
              key: _teacherConversationComposerFieldKey,
              controller: controller,
              minLines: 5,
              maxLines: 8,
              maxLength: 4000,
              enabled: !posting,
              textInputAction: TextInputAction.newline,
              decoration: InputDecoration(
                hintText: 'Skriv en reflektion eller fråga till klassrummet.',
                filled: true,
                fillColor: Colors.white.withValues(alpha: 0.08),
                border: OutlineInputBorder(
                  borderRadius: BorderRadius.circular(18),
                  borderSide: BorderSide(
                    color: Colors.white.withValues(alpha: 0.12),
                  ),
                ),
                enabledBorder: OutlineInputBorder(
                  borderRadius: BorderRadius.circular(18),
                  borderSide: BorderSide(
                    color: Colors.white.withValues(alpha: 0.12),
                  ),
                ),
                focusedBorder: OutlineInputBorder(
                  borderRadius: BorderRadius.circular(18),
                  borderSide: BorderSide(color: theme.colorScheme.primary),
                ),
              ),
            ),
            const SizedBox(height: 12),
            Align(
              alignment: Alignment.centerRight,
              child: GradientButton.tonal(
                onPressed: posting ? null : onPost,
                child: posting
                    ? const SizedBox(
                        width: 18,
                        height: 18,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      )
                    : const Text('Dela reflektion'),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _TeacherNotificationControls extends ConsumerStatefulWidget {
  const _TeacherNotificationControls({required this.payload});

  final ClassroomEntryViewPayload payload;

  @override
  ConsumerState<_TeacherNotificationControls> createState() =>
      _TeacherNotificationControlsState();
}

class _TeacherNotificationControlsState
    extends ConsumerState<_TeacherNotificationControls>
    with LiveClassroomReloadGuardOwner<_TeacherNotificationControls> {
  late final TextEditingController _messageController;
  Future<StudioClassroomNotificationIntentResult>? _projectionFuture;
  StudioClassroomNotificationIntentProjection? _projection;
  String _selectedIntent = 'manual_message';
  bool _submitting = false;
  String? _workingIntentId;
  String _reloadAcceptedIntent = 'manual_message';

  @override
  Set<LiveClassroomReloadBlocker> get reloadBlockers => {
    if (_messageController.text.isNotEmpty ||
        _selectedIntent != _reloadAcceptedIntent)
      LiveClassroomReloadBlocker.draft,
    if (_submitting || _workingIntentId != null)
      LiveClassroomReloadBlocker.operation,
  };

  @override
  void initState() {
    super.initState();
    _messageController = TextEditingController();
    watchReloadTextController(_messageController);
    _loadProjection();
  }

  @override
  void dispose() {
    _messageController.dispose();
    super.dispose();
  }

  void _loadProjection() {
    _projectionFuture = ref
        .read(studioRepositoryProvider)
        .fetchTeacherNotificationIntents(
          classroomId: widget.payload.classroomId,
        );
  }

  Future<void> _submitIntent() => withReloadOperation(_submitIntentGuarded);

  Future<void> _submitIntentGuarded() async {
    final message = _messageController.text.trim();
    if (_submitting || _workingIntentId != null) {
      return;
    }
    if ((_selectedIntent == 'manual_message' ||
            _selectedIntent == 'important_announcement') &&
        message.isEmpty) {
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(const SnackBar(content: Text('Skriv meddelandet först.')));
      return;
    }

    setState(() => _submitting = true);
    try {
      final result = await ref
          .read(studioRepositoryProvider)
          .submitTeacherNotificationIntent(
            classroomId: widget.payload.classroomId,
            intentType: _selectedIntent,
            message: message,
          );
      if (!mounted) {
        return;
      }
      setState(() => _projection = result.notifications);
      _loadProjection();
      if (result.intent?.status == 'queued') {
        _messageController.clear();
        _reloadAcceptedIntent = _selectedIntent;
      }
      final messenger = ScaffoldMessenger.of(context)..removeCurrentSnackBar();
      messenger.showSnackBar(
        SnackBar(
          content: Text(
            result.intent?.status == 'unavailable'
                ? 'Notisen kunde inte skickas just nu. Försök igen.'
                : 'Notisen har tagits emot.',
          ),
        ),
      );
    } catch (_) {
      if (!mounted) {
        return;
      }
      final messenger = ScaffoldMessenger.of(context)..removeCurrentSnackBar();
      messenger.showSnackBar(
        const SnackBar(
          content: Text('Notisen kunde inte skickas. Försök igen.'),
        ),
      );
    } finally {
      if (mounted) {
        setState(() => _submitting = false);
      }
    }
  }

  Future<void> _cancelIntent(StudioClassroomNotificationIntentItem item) =>
      withReloadOperation(() => _cancelIntentGuarded(item));

  Future<void> _cancelIntentGuarded(
    StudioClassroomNotificationIntentItem item,
  ) async {
    if (_workingIntentId != null || _submitting) {
      return;
    }
    setState(() => _workingIntentId = item.intentId);
    try {
      final result = await ref
          .read(studioRepositoryProvider)
          .cancelTeacherNotificationIntent(
            classroomId: widget.payload.classroomId,
            intentId: item.intentId,
          );
      if (!mounted) {
        return;
      }
      setState(() => _projection = result.notifications);
      _loadProjection();
      final messenger = ScaffoldMessenger.of(context)..removeCurrentSnackBar();
      messenger.showSnackBar(const SnackBar(content: Text('Notisen avbröts.')));
    } catch (_) {
      if (!mounted) {
        return;
      }
      final messenger = ScaffoldMessenger.of(context)..removeCurrentSnackBar();
      messenger.showSnackBar(
        const SnackBar(content: Text('Notisen kunde inte avbrytas.')),
      );
    } finally {
      if (mounted) {
        setState(() => _workingIntentId = null);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return GlassCard(
      key: _teacherNotificationControlsKey,
      padding: const EdgeInsets.all(22),
      opacity: 0.12,
      borderColor: Colors.white.withValues(alpha: 0.12),
      child: FutureBuilder<StudioClassroomNotificationIntentResult>(
        future: _projectionFuture,
        builder: (context, snapshot) {
          final projection =
              _projection ??
              snapshot.data?.notifications ??
              _emptyTeacherNotificationProjection();
          final loading =
              snapshot.connectionState == ConnectionState.waiting &&
              _projection == null;
          final allowed = projection.allowedIntents.isEmpty
              ? const <String>['manual_message']
              : projection.allowedIntents;
          if (!allowed.contains(_selectedIntent)) {
            _selectedIntent = allowed.first;
          }
          return LayoutBuilder(
            builder: (context, constraints) {
              final wide =
                  constraints.maxWidth >= _teacherClassroomPanelBreakpoint;
              final composer = _TeacherNotificationComposerPanel(
                allowedIntents: allowed,
                selectedIntent: _selectedIntent,
                controller: _messageController,
                submitting: _submitting,
                onIntentChanged: (value) {
                  if (value == null || value.trim().isEmpty) {
                    return;
                  }
                  setState(() => _selectedIntent = value);
                },
                onSubmit: _submitIntent,
              );
              final history = _TeacherNotificationStatusPanel(
                projection: projection,
                loading: loading,
                workingIntentId: _workingIntentId,
                onCancel: _cancelIntent,
              );
              return Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    children: [
                      Icon(
                        Icons.notifications_active_outlined,
                        color: theme.colorScheme.primary,
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        child: Text(
                          'Klassrumsnotiser',
                          style: theme.textTheme.titleLarge?.copyWith(
                            fontWeight: FontWeight.w800,
                          ),
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 8),
                  Text(
                    'Skriv det eleverna behöver veta. Aveli skickar notisen till rätt mottagare.',
                    style: theme.textTheme.bodyMedium?.copyWith(height: 1.5),
                  ),
                  const SizedBox(height: 18),
                  if (wide)
                    Row(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Expanded(child: composer),
                        const SizedBox(width: 18),
                        Expanded(child: history),
                      ],
                    )
                  else
                    Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [composer, const SizedBox(height: 16), history],
                    ),
                ],
              );
            },
          );
        },
      ),
    );
  }
}

class _TeacherNotificationComposerPanel extends StatelessWidget {
  const _TeacherNotificationComposerPanel({
    required this.allowedIntents,
    required this.selectedIntent,
    required this.controller,
    required this.submitting,
    required this.onIntentChanged,
    required this.onSubmit,
  });

  final List<String> allowedIntents;
  final String selectedIntent;
  final TextEditingController controller;
  final bool submitting;
  final ValueChanged<String?> onIntentChanged;
  final VoidCallback onSubmit;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.06),
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: Colors.white.withValues(alpha: 0.12)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const _TeacherBoardSectionLabel(
              icon: Icons.edit_notifications_outlined,
              label: 'Ny notis',
            ),
            const SizedBox(height: 14),
            DropdownButtonFormField<String>(
              initialValue: selectedIntent,
              isExpanded: true,
              items: [
                for (final intent in allowedIntents)
                  DropdownMenuItem<String>(
                    value: intent,
                    child: Text(
                      _teacherNotificationIntentLabel(intent),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                    ),
                  ),
              ],
              onChanged: submitting ? null : onIntentChanged,
              decoration: InputDecoration(
                labelText: 'Vad vill du uppmärksamma?',
                filled: true,
                fillColor: Colors.white.withValues(alpha: 0.08),
                border: OutlineInputBorder(
                  borderRadius: BorderRadius.circular(18),
                  borderSide: BorderSide(
                    color: Colors.white.withValues(alpha: 0.12),
                  ),
                ),
              ),
            ),
            const SizedBox(height: 14),
            TextField(
              key: _teacherNotificationMessageFieldKey,
              controller: controller,
              minLines: 4,
              maxLines: 6,
              maxLength: 500,
              enabled: !submitting,
              textInputAction: TextInputAction.newline,
              decoration: InputDecoration(
                hintText: 'Skriv det korta meddelande eleverna ska få.',
                filled: true,
                fillColor: Colors.white.withValues(alpha: 0.08),
                border: OutlineInputBorder(
                  borderRadius: BorderRadius.circular(18),
                  borderSide: BorderSide(
                    color: Colors.white.withValues(alpha: 0.12),
                  ),
                ),
                enabledBorder: OutlineInputBorder(
                  borderRadius: BorderRadius.circular(18),
                  borderSide: BorderSide(
                    color: Colors.white.withValues(alpha: 0.12),
                  ),
                ),
                focusedBorder: OutlineInputBorder(
                  borderRadius: BorderRadius.circular(18),
                  borderSide: BorderSide(color: theme.colorScheme.primary),
                ),
              ),
            ),
            const SizedBox(height: 12),
            Align(
              alignment: Alignment.centerRight,
              child: GradientButton.tonal(
                onPressed: submitting ? null : onSubmit,
                child: submitting
                    ? const SizedBox(
                        width: 18,
                        height: 18,
                        child: CircularProgressIndicator(strokeWidth: 2),
                      )
                    : const Text('Skicka notis'),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _TeacherNotificationStatusPanel extends StatelessWidget {
  const _TeacherNotificationStatusPanel({
    required this.projection,
    required this.loading,
    required this.workingIntentId,
    required this.onCancel,
  });

  final StudioClassroomNotificationIntentProjection projection;
  final bool loading;
  final String? workingIntentId;
  final ValueChanged<StudioClassroomNotificationIntentItem> onCancel;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.08),
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: Colors.white.withValues(alpha: 0.12)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const _TeacherBoardSectionLabel(
              icon: Icons.fact_check_outlined,
              label: 'Senaste notiser',
            ),
            const SizedBox(height: 14),
            if (loading)
              const SizedBox(
                width: 20,
                height: 20,
                child: CircularProgressIndicator(strokeWidth: 2),
              )
            else if (projection.items.isEmpty)
              Text(
                'Inga notiser har skickats från det här klassrummet ännu.',
                style: theme.textTheme.bodyMedium?.copyWith(height: 1.5),
              )
            else
              Column(
                children: [
                  for (final item in projection.items.take(6)) ...[
                    _TeacherNotificationStatusRow(
                      item: item,
                      working: workingIntentId == item.intentId,
                      onCancel: () => onCancel(item),
                    ),
                    if (item != projection.items.take(6).last)
                      const SizedBox(height: 10),
                  ],
                ],
              ),
          ],
        ),
      ),
    );
  }
}

class _TeacherNotificationStatusRow extends StatelessWidget {
  const _TeacherNotificationStatusRow({
    required this.item,
    required this.working,
    required this.onCancel,
  });

  final StudioClassroomNotificationIntentItem item;
  final bool working;
  final VoidCallback onCancel;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final muted = theme.colorScheme.onSurface.withValues(alpha: 0.68);
    final created = _formatTeacherClassroomDateTime(item.createdAt);
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.06),
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: Colors.white.withValues(alpha: 0.1)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: [
                _TeacherClassroomBadge(
                  icon: _teacherNotificationStatusIcon(item.status),
                  label: _teacherNotificationStatusLabel(item.status),
                ),
                if (created != null)
                  _TeacherClassroomBadge(
                    icon: Icons.schedule_outlined,
                    label: created,
                  ),
              ],
            ),
            const SizedBox(height: 10),
            Text(
              item.title,
              style: theme.textTheme.titleSmall?.copyWith(
                fontWeight: FontWeight.w800,
              ),
            ),
            if (item.message?.trim().isNotEmpty == true) ...[
              const SizedBox(height: 6),
              Text(
                item.message!.trim(),
                style: theme.textTheme.bodyMedium?.copyWith(height: 1.45),
              ),
            ] else if (item.reasonCode?.trim().isNotEmpty == true) ...[
              const SizedBox(height: 6),
              Text(
                'Notisen kunde inte skickas just nu.',
                style: theme.textTheme.bodyMedium?.copyWith(
                  height: 1.45,
                  color: muted,
                  fontStyle: FontStyle.italic,
                ),
              ),
            ],
            if (_isTeacherNotificationCancellable(item.status)) ...[
              const SizedBox(height: 10),
              Align(
                alignment: Alignment.centerLeft,
                child: TextButton.icon(
                  onPressed: working ? null : onCancel,
                  icon: working
                      ? const SizedBox(
                          width: 18,
                          height: 18,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : const Icon(Icons.cancel_outlined, size: 18),
                  label: const Text('Avbryt'),
                ),
              ),
            ],
          ],
        ),
      ),
    );
  }
}

class _TeacherBoardControls extends ConsumerStatefulWidget {
  const _TeacherBoardControls({required this.payload});

  final ClassroomEntryViewPayload payload;

  @override
  ConsumerState<_TeacherBoardControls> createState() =>
      _TeacherBoardControlsState();
}

class _TeacherBoardControlsState extends ConsumerState<_TeacherBoardControls>
    with LiveClassroomReloadGuardOwner<_TeacherBoardControls> {
  late final TextEditingController _controller;
  late String _boardSeed;
  late String _reloadAcceptedBoard;
  String _draftText = '';
  bool _draftChanged = false;
  bool _publishing = false;
  bool _removing = false;

  @override
  Set<LiveClassroomReloadBlocker> get reloadBlockers => {
    if (_controller.text != _reloadAcceptedBoard)
      LiveClassroomReloadBlocker.draft,
    if (_publishing || _removing) LiveClassroomReloadBlocker.operation,
  };

  @override
  void initState() {
    super.initState();
    _boardSeed = _teacherBoardSeed(widget.payload.teacherBoard);
    _draftText = _currentPublishedMessage(widget.payload.teacherBoard);
    _reloadAcceptedBoard = _draftText;
    _controller = TextEditingController(text: _draftText);
    watchReloadTextController(_controller);
    _controller.addListener(_handleDraftChanged);
  }

  @override
  void didUpdateWidget(covariant _TeacherBoardControls oldWidget) {
    super.didUpdateWidget(oldWidget);
    final nextSeed = _teacherBoardSeed(widget.payload.teacherBoard);
    if (nextSeed == _boardSeed) {
      return;
    }
    _boardSeed = nextSeed;
    if (!_draftChanged) {
      final nextText = _currentPublishedMessage(widget.payload.teacherBoard);
      _controller.text = nextText;
      _draftText = nextText;
      _reloadAcceptedBoard = nextText;
    }
  }

  @override
  void dispose() {
    _controller
      ..removeListener(_handleDraftChanged)
      ..dispose();
    super.dispose();
  }

  void _handleDraftChanged() {
    final nextText = _controller.text;
    final changed =
        nextText != _currentPublishedMessage(widget.payload.teacherBoard);
    if (nextText == _draftText && changed == _draftChanged) {
      return;
    }
    setState(() {
      _draftText = nextText;
      _draftChanged = changed;
    });
  }

  Future<void> _publish() => withReloadOperation(_publishGuarded);

  Future<void> _publishGuarded() async {
    final message = _controller.text.trim();
    if (message.isEmpty || _publishing) {
      return;
    }
    setState(() => _publishing = true);
    try {
      final published = await ref
          .read(studioRepositoryProvider)
          .publishTeacherBoard(
            classroomId: widget.payload.classroomId,
            message: message,
          );
      if (!mounted) {
        return;
      }
      final publishedMessage = _currentPublishedMessage(published);
      _controller.text = publishedMessage.isEmpty ? message : publishedMessage;
      _draftText = _controller.text;
      _draftChanged = false;
      _reloadAcceptedBoard = _controller.text;
      ref.invalidate(classroomEntryViewProvider(widget.payload.classroomId));
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Lärartavlan publicerades.')),
      );
    } catch (_) {
      if (!mounted) {
        return;
      }
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Lärartavlan kunde inte publiceras.')),
      );
    } finally {
      if (mounted) {
        setState(() => _publishing = false);
      }
    }
  }

  Future<void> _confirmRemove() => withReloadOperation(_confirmRemoveGuarded);

  Future<void> _confirmRemoveGuarded() async {
    if (_removing ||
        _publishing ||
        _currentPublishedMessage(widget.payload.teacherBoard).isEmpty) {
      return;
    }
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (context) {
        return AlertDialog(
          title: const Text('Ta bort aktuell vägledning?'),
          content: const Text(
            'Eleverna kommer inte längre möta den här lärartavlan när de öppnar klassrummet.',
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.of(context).pop(false),
              child: const Text('Behåll'),
            ),
            FilledButton(
              onPressed: () => Navigator.of(context).pop(true),
              child: const Text('Ta bort'),
            ),
          ],
        );
      },
    );
    if (confirmed == true) {
      await _remove();
    }
  }

  Future<void> _remove() => withReloadOperation(_removeGuarded);

  Future<void> _removeGuarded() async {
    if (_removing || _publishing) {
      return;
    }
    setState(() => _removing = true);
    try {
      final removed = await ref
          .read(studioRepositoryProvider)
          .removeTeacherBoard(classroomId: widget.payload.classroomId);
      if (!mounted) {
        return;
      }
      final removedMessage = _currentPublishedMessage(removed);
      _controller.text = removedMessage;
      _draftText = removedMessage;
      _draftChanged = false;
      _reloadAcceptedBoard = _controller.text;
      ref.invalidate(classroomEntryViewProvider(widget.payload.classroomId));
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(const SnackBar(content: Text('Lärartavlan togs bort.')));
    } catch (_) {
      if (!mounted) {
        return;
      }
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Lärartavlan kunde inte tas bort.')),
      );
    } finally {
      if (mounted) {
        setState(() => _removing = false);
      }
    }
  }

  void _cancelDraft() {
    final current = _currentPublishedMessage(widget.payload.teacherBoard);
    _controller.text = current;
    setState(() {
      _draftText = current;
      _draftChanged = false;
      _reloadAcceptedBoard = current;
    });
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final hasPublication = _currentPublishedMessage(
      widget.payload.teacherBoard,
    ).isNotEmpty;
    final canPublish =
        _draftText.trim().isNotEmpty &&
        _draftChanged &&
        !_publishing &&
        !_removing;
    final canRemove = hasPublication && !_publishing && !_removing;
    return GlassCard(
      key: _teacherBoardControlsKey,
      padding: const EdgeInsets.all(22),
      opacity: 0.12,
      borderColor: Colors.white.withValues(alpha: 0.12),
      child: LayoutBuilder(
        builder: (context, constraints) {
          final wide = constraints.maxWidth >= _teacherClassroomPanelBreakpoint;
          final current = _TeacherBoardCurrentPublication(
            board: widget.payload.teacherBoard,
            removing: _removing,
            onRemove: canRemove ? _confirmRemove : null,
          );
          final draft = _TeacherBoardDraftEditor(
            controller: _controller,
            publishing: _publishing || _removing,
            draftChanged: _draftChanged,
            canPublish: canPublish,
            onCancel: _draftChanged && !_publishing && !_removing
                ? _cancelDraft
                : null,
            onPublish: canPublish ? _publish : null,
          );
          final sections = wide
              ? Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Expanded(child: current),
                    const SizedBox(width: 18),
                    Expanded(child: draft),
                  ],
                )
              : Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [current, const SizedBox(height: 16), draft],
                );

          return Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  Icon(
                    Icons.auto_stories_outlined,
                    color: theme.colorScheme.primary,
                  ),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Text(
                      'Lärartavla',
                      style: theme.textTheme.titleLarge?.copyWith(
                        fontWeight: FontWeight.w800,
                      ),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 8),
              Text(
                'Skriv den vägledning eleverna möter när de öppnar klassrummet.',
                style: theme.textTheme.bodyMedium?.copyWith(height: 1.5),
              ),
              const SizedBox(height: 18),
              sections,
            ],
          );
        },
      ),
    );
  }
}

class _TeacherBoardCurrentPublication extends StatelessWidget {
  const _TeacherBoardCurrentPublication({
    required this.board,
    required this.removing,
    required this.onRemove,
  });

  final ClassroomTeacherBoard board;
  final bool removing;
  final VoidCallback? onRemove;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final message = _currentPublishedMessage(board);
    final publishedAt = _formatTeacherClassroomDateTime(board.publishedAt);
    final hasPublication = message.isNotEmpty;
    return DecoratedBox(
      key: _teacherBoardCurrentKey,
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.08),
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: Colors.white.withValues(alpha: 0.12)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            _TeacherBoardSectionLabel(
              icon: Icons.visibility_outlined,
              label: 'Nu publicerat',
            ),
            const SizedBox(height: 14),
            Text(
              hasPublication ? message : 'Ingen vägledning är publicerad ännu.',
              style: theme.textTheme.bodyLarge?.copyWith(
                height: 1.55,
                fontWeight: hasPublication ? FontWeight.w600 : FontWeight.w500,
              ),
            ),
            if (hasPublication) ...[
              const SizedBox(height: 12),
              Text(
                publishedAt == null
                    ? 'Eleverna ser detta just nu.'
                    : 'Publicerad $publishedAt',
                style: theme.textTheme.bodySmall?.copyWith(
                  height: 1.45,
                  color: theme.colorScheme.onSurface.withValues(alpha: 0.72),
                ),
              ),
              const SizedBox(height: 14),
              Align(
                alignment: Alignment.centerRight,
                child: TextButton.icon(
                  key: _teacherBoardRemoveButtonKey,
                  onPressed: onRemove,
                  icon: removing
                      ? SizedBox(
                          width: 17,
                          height: 17,
                          child: CircularProgressIndicator(
                            strokeWidth: 2,
                            color: theme.colorScheme.error,
                          ),
                        )
                      : const Icon(Icons.delete_outline),
                  label: Text(removing ? 'Tar bort' : 'Ta bort'),
                  style: TextButton.styleFrom(
                    foregroundColor: theme.colorScheme.error,
                  ),
                ),
              ),
            ],
          ],
        ),
      ),
    );
  }
}

class _TeacherBoardDraftEditor extends StatelessWidget {
  const _TeacherBoardDraftEditor({
    required this.controller,
    required this.publishing,
    required this.draftChanged,
    required this.canPublish,
    required this.onCancel,
    required this.onPublish,
  });

  final TextEditingController controller;
  final bool publishing;
  final bool draftChanged;
  final bool canPublish;
  final VoidCallback? onCancel;
  final VoidCallback? onPublish;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return DecoratedBox(
      key: _teacherBoardDraftKey,
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.06),
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: Colors.white.withValues(alpha: 0.12)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(18),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            _TeacherBoardSectionLabel(
              icon: Icons.edit_note_outlined,
              label: draftChanged ? 'Utkast med ändringar' : 'Utkast',
            ),
            const SizedBox(height: 14),
            TextField(
              key: _teacherBoardDraftFieldKey,
              controller: controller,
              minLines: 5,
              maxLines: 8,
              maxLength: 2000,
              enabled: !publishing,
              textInputAction: TextInputAction.newline,
              decoration: InputDecoration(
                hintText:
                    'Skriv den vägledning eleverna ska möta när de öppnar klassrummet.',
                filled: true,
                fillColor: Colors.white.withValues(alpha: 0.08),
                border: OutlineInputBorder(
                  borderRadius: BorderRadius.circular(18),
                  borderSide: BorderSide(
                    color: Colors.white.withValues(alpha: 0.12),
                  ),
                ),
                enabledBorder: OutlineInputBorder(
                  borderRadius: BorderRadius.circular(18),
                  borderSide: BorderSide(
                    color: Colors.white.withValues(alpha: 0.12),
                  ),
                ),
                focusedBorder: OutlineInputBorder(
                  borderRadius: BorderRadius.circular(18),
                  borderSide: BorderSide(color: theme.colorScheme.primary),
                ),
              ),
            ),
            const SizedBox(height: 12),
            Wrap(
              spacing: 10,
              runSpacing: 10,
              alignment: WrapAlignment.end,
              children: [
                TextButton(onPressed: onCancel, child: const Text('Avbryt')),
                GradientButton.tonal(
                  onPressed: onPublish,
                  child: publishing
                      ? const SizedBox(
                          width: 18,
                          height: 18,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        )
                      : const Text('Publicera'),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

class _TeacherBoardSectionLabel extends StatelessWidget {
  const _TeacherBoardSectionLabel({required this.icon, required this.label});

  final IconData icon;
  final String label;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        Icon(icon, size: 17, color: theme.colorScheme.primary),
        const SizedBox(width: 8),
        Flexible(
          child: Text(
            label,
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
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

class _TeacherClassroomLoading extends StatelessWidget {
  const _TeacherClassroomLoading();

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Center(
      child: GlassCard(
        padding: const EdgeInsets.all(24),
        opacity: 0.16,
        borderColor: Colors.white.withValues(alpha: 0.14),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const CircularProgressIndicator(),
            const SizedBox(height: 16),
            Text(
              'Lärarklassrummet öppnas.',
              style: theme.textTheme.titleMedium?.copyWith(
                fontWeight: FontWeight.w700,
              ),
            ),
          ],
        ),
      ),
    );
  }
}

String _teacherBoardSeed(ClassroomTeacherBoard board) {
  return [
    board.state,
    board.visibility,
    board.message,
    board.effectiveVersion,
    board.publishedAt,
  ].join('|');
}

String _currentPublishedMessage(ClassroomTeacherBoard board) {
  if (board.state != 'published' || board.visibility != 'visible') {
    return '';
  }
  return board.message?.trim() ?? '';
}

String _teacherBoardHeaderStatus(ClassroomTeacherBoard board) {
  final message = _currentPublishedMessage(board);
  if (message.isNotEmpty) {
    return 'Vägledning publicerad';
  }
  return 'Vägledning saknas';
}

String _livePreparationGatheringTitle(ClassroomNextGathering gathering) {
  final title = gathering.title?.trim();
  if (title != null && title.isNotEmpty) {
    return title;
  }
  return _gatheringTeacherStatus(gathering);
}

String _livePreparationGatheringDetail(ClassroomNextGathering gathering) {
  final window = _formatGatheringWindow(gathering);
  if (window != null) {
    return window;
  }
  return _gatheringTeacherStatus(gathering);
}

String _livePreparationTeacherBoardTitle(ClassroomTeacherBoard board) {
  final message = _currentPublishedMessage(board);
  if (message.isNotEmpty) {
    return message;
  }
  return 'Ingen vägledning publicerad';
}

String _livePreparationTeacherBoardDetail(ClassroomTeacherBoard board) {
  final publishedAt = _formatTeacherClassroomDateTime(board.publishedAt);
  if (publishedAt != null && publishedAt.isNotEmpty) {
    return 'Vägledningen är publicerad';
  }
  return _teacherBoardHeaderStatus(board);
}

String _livePreparationCourseMaterialTitle(ClassroomCourseMaterial material) {
  final count = material.items.length;
  if (count == 0) {
    return 'Inget kursmaterial publicerat';
  }
  if (count == 1) {
    return '1 material publicerat';
  }
  return '$count material publicerade';
}

String _livePreparationCourseMaterialDetail(ClassroomCourseMaterial material) {
  final items = material.items;
  if (items.isEmpty) {
    return 'Eleverna ser inget material ännu.';
  }
  final groups = items
      .map((item) => item.groupLabel?.trim())
      .whereType<String>()
      .where((group) => group.isNotEmpty)
      .toSet()
      .length;
  if (groups == 0) {
    return 'Materialet är synligt i klassrummet.';
  }
  if (groups == 1) {
    return '1 materialgrupp är synlig i klassrummet.';
  }
  return '$groups materialgrupper är synliga i klassrummet.';
}

List<ClassroomCourseMaterialItem> _lessonPreparationOrderedMaterials(
  ClassroomCourseMaterial material,
) {
  final items = [...material.items];
  items.sort((left, right) {
    final order = left.displayOrder.compareTo(right.displayOrder);
    if (order != 0) {
      return order;
    }
    return left.title.toLowerCase().compareTo(right.title.toLowerCase());
  });
  return List.unmodifiable(items);
}

String _lessonMaterialMediaTypeLabel(String mediaType) {
  return switch (mediaType.trim().toLowerCase()) {
    'audio' => 'Ljud',
    'document' => 'Dokument',
    'image' => 'Bild',
    'link' => 'Länk',
    'video' => 'Video',
    _ => 'Material',
  };
}

enum _TeacherLiveJoinReadinessState {
  preparing,
  joining,
  ready,
  denied,
  unavailable,

  notStarted,
}

class _TeacherLiveJoinReadinessPresentation {
  const _TeacherLiveJoinReadinessPresentation({
    required this.state,
    required this.icon,
    required this.title,
    required this.body,
    this.retryable = false,
  });

  factory _TeacherLiveJoinReadinessPresentation.from({
    required LiveClassroomJoinState joinState,
    bool liveStateClosing = false,
    bool lessonHasStarted = true,
  }) {
    if (!lessonHasStarted) {
      return const _TeacherLiveJoinReadinessPresentation(
        state: _TeacherLiveJoinReadinessState.notStarted,
        icon: Icons.play_circle_outline,
        title: '',
        body: '',
      );
    }
    if (liveStateClosing && !joinState.isJoining && !joinState.isJoined) {
      return const _TeacherLiveJoinReadinessPresentation(
        state: _TeacherLiveJoinReadinessState.unavailable,
        icon: Icons.timer_off_outlined,
        title: 'Lektionen håller på att stängas',
        body: 'Den drog över så långt att den stängs automatiskt.',
      );
    }
    if (joinState.isJoining) {
      return const _TeacherLiveJoinReadinessPresentation(
        state: _TeacherLiveJoinReadinessState.joining,
        icon: Icons.hourglass_top_rounded,
        title: 'Du tas in i klassrummet',
        body: 'Klassrummet öppnas för dig. Vänta en kort stund.',
      );
    }
    if (joinState.isJoined) {
      return const _TeacherLiveJoinReadinessPresentation(
        state: _TeacherLiveJoinReadinessState.ready,
        icon: Icons.check_circle_outline,
        title: 'Du är i klassrummet',
        body: 'Du är i klassrummet och kan fortsätta undervisa.',
      );
    }
    if (joinState.phase == LiveClassroomJoinPhase.failed) {
      if (joinState.failureReasonCode ==
          liveClassroomTransportLiveEndedReason) {
        return const _TeacherLiveJoinReadinessPresentation(
          state: _TeacherLiveJoinReadinessState.unavailable,
          icon: Icons.event_busy_outlined,
          title: 'Lektionen är över',
          body: 'Den här livelektionen är avslutad.',
        );
      }
      if (joinState.failureReasonCode ==
          liveClassroomTransportLiveClosingReason) {
        return const _TeacherLiveJoinReadinessPresentation(
          state: _TeacherLiveJoinReadinessState.unavailable,
          icon: Icons.timer_off_outlined,
          title: 'Lektionen håller på att stängas',
          body: 'Den drog över så långt att den stängs automatiskt.',
        );
      }
      return const _TeacherLiveJoinReadinessPresentation(
        state: _TeacherLiveJoinReadinessState.unavailable,
        icon: Icons.error_outline,
        title: 'Det gick inte att gå in',
        body:
            'Lektionen är igång, men din uppkoppling till klassrummet '
            'misslyckades. Du undervisar inte än.',
        retryable: true,
      );
    }
    return const _TeacherLiveJoinReadinessPresentation(
      state: _TeacherLiveJoinReadinessState.joining,
      icon: Icons.hourglass_top_rounded,
      title: 'Du tas in i klassrummet',
      body: 'Klassrummet öppnas för dig. Vänta en kort stund.',
    );
  }

  final _TeacherLiveJoinReadinessState state;
  final IconData icon;
  final String title;
  final String body;
  final bool retryable;
}

Color _teacherLiveJoinReadinessAccent(
  ThemeData theme,
  _TeacherLiveJoinReadinessState state,
) {
  return switch (state) {
    _TeacherLiveJoinReadinessState.ready => kBrandAzure,
    _TeacherLiveJoinReadinessState.joining => theme.colorScheme.tertiary,
    _TeacherLiveJoinReadinessState.denied => theme.colorScheme.error,
    _TeacherLiveJoinReadinessState.unavailable => theme.colorScheme.error,
    _TeacherLiveJoinReadinessState.preparing => theme.colorScheme.secondary,
    _TeacherLiveJoinReadinessState.notStarted => theme.colorScheme.secondary,
  };
}

IconData _waitingRoomStateIcon(String state) {
  return switch (state.trim().toLowerCase()) {
    'ready' => Icons.check_circle_outline,
    'waiting' => Icons.pending_actions_outlined,
    'unavailable' => Icons.error_outline,
    _ => Icons.info_outline,
  };
}

String _waitingRoomReadinessSnapshotKey(ClassroomWaitingRoom waitingRoom) {
  return [
    waitingRoom.state,
    waitingRoom.reasonCode,
    waitingRoom.teacher.state,
    waitingRoom.teacher.reasonCode,
    waitingRoom.gathering.state,
    waitingRoom.gathering.reasonCode,
    waitingRoom.live.state,
    waitingRoom.live.reasonCode,
    waitingRoom.participants.state,
    waitingRoom.participants.reasonCode,
  ].join('|');
}

String _waitingRoomParticipantSnapshotKey(ClassroomWaitingRoom waitingRoom) {
  final participants = waitingRoom.participants;
  return [
    participants.state,
    participants.reasonCode,
    participants.expectedCount,
    participants.joinedCount,
    participants.readyCount,
    participants.waitingCount,
    participants.pendingCount,
  ].join('|');
}

ClassroomConversationProjection _emptyTeacherConversation() {
  return const ClassroomConversationProjection(
    summary: ClassroomConversationProjectionSummary(
      state: 'empty',
      visibility: 'visible',
      reasonCode: 'conversation_empty',
      conversationId: '',
      rootThreadId: '',
      lifecycleStatus: 'active',
      unreadCount: 0,
      latestMessageSequence: null,
      pinnedCount: 0,
    ),
    messages: [],
    pinnedMessages: [],
  );
}

StudioClassroomNotificationIntentProjection
_emptyTeacherNotificationProjection() {
  return const StudioClassroomNotificationIntentProjection(
    state: 'empty',
    reasonCode: 'classroom.notifications.empty',
    items: [],
    allowedIntents: [
      'teacher_board_published',
      'live_starts_soon',
      'live_starts_now',
      'course_material_published',
      'replay_published',
      'important_announcement',
      'manual_message',
    ],
  );
}

String _teacherNotificationIntentLabel(String intent) {
  switch (intent.trim()) {
    case 'teacher_board_published':
      return 'Ny vägledning från läraren';
    case 'live_starts_soon':
      return 'Live startar snart';
    case 'live_starts_now':
      return 'Live startar nu';
    case 'course_material_published':
      return 'Nytt klassrumsmaterial';
    case 'replay_published':
      return 'Ny återblick';
    case 'important_announcement':
      return 'Viktig klassrumsnotis';
    case 'manual_message':
    default:
      return 'Eget meddelande';
  }
}

String _teacherNotificationStatusLabel(String status) {
  switch (status.trim()) {
    case 'pending':
      return 'Väntar';
    case 'queued':
      return 'På väg';
    case 'delivered':
      return 'Skickad';
    case 'cancelled':
      return 'Avbruten';
    case 'unavailable':
    default:
      return 'Inte tillgänglig';
  }
}

IconData _teacherNotificationStatusIcon(String status) {
  switch (status.trim()) {
    case 'delivered':
      return Icons.check_circle_outline;
    case 'cancelled':
      return Icons.cancel_outlined;
    case 'unavailable':
      return Icons.info_outline;
    case 'queued':
      return Icons.outbox_outlined;
    case 'pending':
    default:
      return Icons.hourglass_empty_outlined;
  }
}

bool _isTeacherNotificationCancellable(String status) {
  return status == 'pending' || status == 'queued';
}

IconData _teacherConversationAuthorIcon(ClassroomConversationMessage message) {
  if (message.authorState == 'tombstoned' || message.authorSubjectId == null) {
    return Icons.person_off_outlined;
  }
  if (message.visibility == 'teacher_only') {
    return Icons.visibility_outlined;
  }
  return Icons.person_outline;
}

String _teacherConversationAuthorLabel(ClassroomConversationMessage message) {
  if (message.visibility == 'teacher_only') {
    return 'Lärarvy';
  }
  if (message.authorState == 'tombstoned' || message.authorSubjectId == null) {
    return 'Tidigare deltagare';
  }
  return 'Deltagare';
}

String _teacherConversationBody(ClassroomConversationMessage message) {
  final body = message.messageBody?.trim();
  if (body != null && body.isNotEmpty) {
    return body;
  }
  if (message.visibility == 'deleted') {
    return 'En reflektion har tagits bort.';
  }
  return 'En reflektion visas inte längre.';
}

String? _formatTeacherClassroomDateTime(String? value) {
  final dateTime = _parseTeacherClassroomDateTime(value);
  if (dateTime == null) {
    return null;
  }
  return '${dateTime.day} ${_teacherClassroomMonthName(dateTime.month)} ${dateTime.year} kl. ${_teacherClassroomClock(dateTime)}';
}

DateTime? _parseTeacherClassroomDateTime(String? value) {
  if (value == null || value.trim().isEmpty) {
    return null;
  }
  return DateTime.tryParse(value)?.toLocal();
}

String _teacherClassroomMonthName(int month) {
  const months = [
    'januari',
    'februari',
    'mars',
    'april',
    'maj',
    'juni',
    'juli',
    'augusti',
    'september',
    'oktober',
    'november',
    'december',
  ];
  if (month < 1 || month > months.length) {
    return '';
  }
  return months[month - 1];
}

String _teacherClassroomClock(DateTime value) {
  final hour = value.hour.toString().padLeft(2, '0');
  final minute = value.minute.toString().padLeft(2, '0');
  return '$hour:$minute';
}

class _TeacherClassroomError extends StatelessWidget {
  const _TeacherClassroomError({required this.onRetry});

  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(20),
        child: GlassCard(
          padding: const EdgeInsets.all(24),
          opacity: 0.16,
          borderColor: theme.colorScheme.error.withValues(alpha: 0.28),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                'Lärarklassrummet kunde inte öppnas.',
                style: theme.textTheme.titleLarge?.copyWith(
                  fontWeight: FontWeight.w800,
                  color: theme.colorScheme.error,
                ),
              ),
              const SizedBox(height: 10),
              Text(
                'Försök igen om en stund.',
                style: theme.textTheme.bodyMedium,
              ),
              const SizedBox(height: 18),
              GradientButton.tonal(
                onPressed: onRetry,
                child: const Text('Försök igen'),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _TeacherClassroomBadge extends StatelessWidget {
  const _TeacherClassroomBadge({required this.icon, required this.label});

  final IconData icon;
  final String label;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return DecoratedBox(
      decoration: BoxDecoration(
        color: Colors.white.withValues(alpha: 0.11),
        borderRadius: BorderRadius.circular(999),
        border: Border.all(color: Colors.white.withValues(alpha: 0.14)),
      ),
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(icon, size: 16, color: theme.colorScheme.primary),
            const SizedBox(width: 7),
            Flexible(
              child: Text(
                label,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                softWrap: false,
                style: theme.textTheme.labelLarge?.copyWith(
                  fontWeight: FontWeight.w700,
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

String _gatheringSeed(ClassroomNextGathering gathering) {
  return [
    gathering.state,
    gathering.allRegisteredAccounts,
    gathering.gatheringId,
    gathering.title,
    gathering.description,
    gathering.startsAt,
    gathering.endsAt,
  ].join('|');
}

String _gatheringTitleSeed(ClassroomNextGathering gathering) {
  return gathering.title?.trim() ?? '';
}

String _gatheringDurationSeed(ClassroomNextGathering gathering) {
  final start = _parseTeacherClassroomDateTime(gathering.startsAt);
  final end = _parseTeacherClassroomDateTime(gathering.endsAt);
  if (start == null || end == null || !end.isAfter(start)) {
    return '';
  }
  return end.difference(start).inMinutes.toString();
}

String _gatheringTeacherStatus(ClassroomNextGathering gathering) {
  switch (gathering.state.trim()) {
    case 'scheduled':
      return 'Planerad';
    case 'cancelled':
      return 'Inställd';
    case 'unavailable':
      return 'Inte tillgänglig just nu';
    case 'empty':
    default:
      return 'Ingen samling planerad';
  }
}

bool _isKnownLiveAction(String action) {
  return const {'start_live', 'end_live', 'abort_live'}.contains(action);
}

String _liveActionLabel(String action) {
  switch (action) {
    case 'start_live':
      return 'Starta livelektionen';
    case 'end_live':
      return 'Avsluta lektion';
    case 'abort_live':
      return 'Avbryt livelektionen';
    default:
      return 'Live';
  }
}

String _liveLifecycleControlsTitle(String state) {
  switch (state.trim()) {
    case 'live':
    case 'ending':
      return 'Avsluta lektionen';
    case 'ended':
      return 'Klassrummet vilar';
    case 'opening':
      return 'Det är dags — starta livelektionen';
    default:
      return 'Starta livelektionen';
  }
}

String _liveLifecycleControlsHelp(String state) {
  switch (state.trim()) {
    case 'live':
    case 'ending':
      return 'Avsluta lektionen när undervisningen är färdig. Klassrummet finns kvar efteråt.';
    case 'ended':
      return 'Liveytan är stängd. Samtal och material finns kvar i klassrummet.';
    case 'opening':
      return 'Tiden för lektionen är inne och eleverna väntar. '
          'Klassrummet blir live när du startar.';
    default:
      return 'Starta livelektionen när allt är klart.';
  }
}

String _liveActionSuccess(String action) {
  switch (action) {
    case 'start_live':
      return 'Klassrummet är live. Du tas in i lektionen.';
    case 'end_live':
      return 'Lektionen avslutades.';
    case 'abort_live':
      return 'Livelektionen avbröts.';
    default:
      return 'Livelektionen uppdaterades.';
  }
}

String _liveActionFailure(String action) {
  switch (action) {
    case 'end_live':
      return 'Lektionen kunde inte avslutas.';
    case 'start_live':
      return 'Klassrummet väntar kvar.';
    default:
      return 'Livelektionen kunde inte uppdateras.';
  }
}

bool _isLiveClassroomTeachingState(String state) {
  return state == 'opening' || state == 'live';
}

bool _isTeacherSharedLiveActive(String state) => state.trim() == 'live';

bool _teacherLiveLessonHasStarted(String state) {
  return const {'live', 'ending'}.contains(state.trim());
}

bool _isTeacherTokenEligibleLiveState(String state, String? reasonCode) {
  final normalized = state.trim();
  if (const {'opening', 'live'}.contains(normalized)) return true;
  return normalized == 'ending' &&
      reasonCode?.trim() != _teacherOvertimeClosurePendingReason;
}

const _teacherOvertimeClosurePendingReason = 'live_overtime_closure_pending';

bool _isTeacherLiveClosingPastGrace(String state, String? reasonCode) {
  return state.trim() == 'ending' &&
      reasonCode?.trim() == _teacherOvertimeClosurePendingReason;
}

bool _isTeacherTeachingHierarchyContext(String state) {
  return const {'opening', 'live', 'ending', 'ended'}.contains(state.trim());
}

bool _teacherTeachingStatusOwnsPrimary(String state) {
  return const {'opening', 'ending', 'ended'}.contains(state.trim());
}

final GlobalKey _teacherSharedLiveConversationSlotKey = GlobalKey(
  debugLabel: 'teacher-shared-live-conversation-slot',
);

final GlobalKey _teacherRecordingControlsSlotKey = GlobalKey(
  debugLabel: 'teacher-recording-controls-slot',
);

enum _TeacherRecordingEdgeDestination { preview, liveSurface, endingScene }

_TeacherRecordingEdgeDestination _teacherRecordingEdgeDestination({
  required String liveState,
  required bool joined,
}) {
  if (joined) {
    return _TeacherRecordingEdgeDestination.liveSurface;
  }
  if (const {'ending', 'ended'}.contains(liveState.trim())) {
    return _TeacherRecordingEdgeDestination.endingScene;
  }
  return _TeacherRecordingEdgeDestination.preview;
}

bool _teacherHasJoined(WidgetRef ref, ClassroomEntryViewPayload payload) {
  final gatheringId = payload.liveState.gatheringId;
  if (gatheringId == null) return false;
  return ref
      .watch(
        liveClassroomTeacherJoinControllerProvider((
          classroomId: payload.classroomId,
          gatheringId: gatheringId,
        )),
      )
      .isJoined;
}

bool _teacherLiveConnectionApplies(ClassroomEntryViewPayload payload) {
  final liveState = payload.liveState;
  if (liveState.gatheringId == null) return false;
  return _isTeacherTokenEligibleLiveState(
        liveState.state,
        liveState.reasonCode,
      ) ||
      _isTeacherLiveClosingPastGrace(liveState.state, liveState.reasonCode);
}

String _teacherSharedLiveSnapshotKey(ClassroomEntryViewPayload payload) {
  final participants = payload.waitingRoom.participants;
  return [
    payload.liveState.state,
    payload.nextGathering.state,
    payload.teacherBoard.state,
    payload.conversation.state,
    payload.courseMaterial.state,
    participants.state,
    participants.expectedCount,
    participants.joinedCount,
    participants.readyCount,
    participants.waitingCount,
    participants.pendingCount,
  ].join('|');
}

String _teacherLiveStatus(String state) {
  switch (state.trim()) {
    case 'scheduled':
      return 'Live är planerad';
    case 'preparing':
      return 'Live förbereds';
    case 'opening':
      return 'Live öppnar snart';
    case 'live':
      return 'Live pågår';
    case 'ending':
      return 'Live avslutas';
    case 'unavailable':
    default:
      return 'Live är inte tillgänglig';
  }
}

String _teacherLiveHeaderStatus(String state) {
  switch (state.trim()) {
    case 'scheduled':
      return 'Live planerad';
    case 'preparing':
      return 'Live förbereds';
    case 'opening':
      return 'Live öppnar';
    case 'live':
      return 'Live pågår';
    case 'ending':
      return 'Live avslutas';
    case 'ended':
      return 'Live avslutad';
    case 'cancelled':
      return 'Live avbruten';
    case 'unavailable':
    default:
      return 'Live saknas';
  }
}

String _teacherLiveStatusHelp(String state) {
  switch (state.trim()) {
    case 'scheduled':
      return 'Du kan förbereda eller starta livelektionen när allt är klart.';
    case 'preparing':
      return 'Rummet är förberett inför start.';
    case 'opening':
      return 'Samlingen är nära och kan startas.';
    case 'live':
      return 'Eleverna ser att live pågår.';
    case 'ending':
      return 'Live är på väg att avslutas.';
    case 'ended':
      return 'Den här livelektionen är avslutad.';
    case 'cancelled':
      return 'Livelektionen är avbruten för den här samlingen.';
    case 'unavailable':
    default:
      return 'Planera en samling innan live kan styras här.';
  }
}

bool _isKnownRecordingAction(String action) {
  return const {
    'start_recording',
    'retry_recording',
    'stop_recording',
    'withdraw_recording',
  }.contains(action);
}

String _recordingActionLabel(String action) {
  switch (action) {
    case 'start_recording':
      return 'Starta inspelning';
    case 'retry_recording':
      return 'Försök starta igen';
    case 'stop_recording':
      return 'Stoppa inspelning';
    case 'withdraw_recording':
      return 'Dra tillbaka starten';
    default:
      return 'Inspelning';
  }
}

String _recordingActionSuccess(
  String action,
  StudioClassroomRecordingControlResult result,
) {
  if (result.recordingStatus == 'failed') {
    return 'Inspelningen kunde inte slutföras.';
  }
  if (result.recordingStatus == 'support_required') {
    return 'Inspelningen behöver kontrolleras innan du kan fortsätta.';
  }
  switch (action) {
    case 'start_recording':
      return 'Inspelningen startar.';
    case 'retry_recording':
      return 'Inspelningen försöker starta igen.';
    case 'stop_recording':
      return 'Inspelningen stoppas.';
    case 'withdraw_recording':
      return 'Inspelningen startar inte.';
    default:
      return 'Inspelningen uppdaterades.';
  }
}

String _recordingStatusLabel(String status) {
  switch (status.trim()) {
    case 'no_live_gathering':
      return 'Ingen livelektion att spela in ännu';
    case 'available':
      return 'Inspelning kan startas';
    case 'starting':
      return 'Inspelning startas';
    case 'recording':
      return 'Inspelning pågår';
    case 'stopping':
      return 'Inspelning stoppas';
    case 'finalizing':
      return 'Inspelningen färdigställs';
    case 'completed':
      return 'Inspelningen är klar';
    case 'failed':
      return 'Inspelningen misslyckades';
    case 'cancelled':
      return 'Inspelningen avbröts';
    case 'support_required':
      return 'Inspelningen behöver kontrolleras';
    case 'unavailable':
      return 'Inspelning är inte tillgänglig';
    default:
      return 'Okänt inspelningsläge';
  }
}

String _recordingStatusHelp(String status) {
  switch (status.trim()) {
    case 'no_live_gathering':
      return 'Klassrummet har ingen pågående livelektion att spela in ännu.';
    case 'available':
      return 'Inspelning kan startas när livelektionen pågår.';
    case 'starting':
      return 'Inspelningen startar. Den visas som aktiv när den är igång.';
    case 'recording':
      return 'Den pågående livelektionen spelas in.';
    case 'stopping':
      return 'Inspelningen stoppas. Du kan fortsätta undervisa under tiden.';
    case 'finalizing':
      return 'Inspelningen är stoppad och görs klar.';
    case 'completed':
      return 'Inspelningen är klar. Återblicken visas separat när den är tillgänglig.';
    case 'failed':
      return 'Inspelningen kunde inte slutföras. Försök igen om det är möjligt.';
    case 'cancelled':
      return 'Inspelningen startade inte.';
    case 'support_required':
      return 'Inspelningen kunde inte bekräftas. Försök igen eller be om hjälp.';
    case 'unavailable':
      return 'Inspelning kan bara styras under en pågående livelektion.';
    default:
      return 'Inspelningsläget kunde inte tolkas. Försök igen eller be om hjälp.';
  }
}

bool _recordingStatusIsProcessing(String status) {
  return const {'starting', 'stopping', 'finalizing'}.contains(status.trim());
}

const _recordingStatusBackendCanStillMove = <String, bool>{
  'starting': true, //  start_requested            5
  'recording': true, //  active                    3
  'stopping': true, //  stop_requested             4
  'finalizing': true, //  finalizing               3
  'support_required': true, //  reconciliation_required  6
  'completed': false, //  completed                0
  'failed': false, //  failed                     0
  'cancelled': false, //  cancelled                0
  'available': false, //  (none) waits for the teacher
  'unavailable': false, //  (none) backend refusal
  'no_live_gathering': false, //  (none) waits for a live lesson
};

bool _recordingStatusKeepsChanging(String status) {
  return _recordingStatusBackendCanStillMove[status.trim()] ?? false;
}

@visibleForTesting
bool recordingStatusKeepsChangingForTesting(String status) =>
    _recordingStatusKeepsChanging(status);

bool _recordingStatusIsFailure(String status) {
  return const {'failed', 'support_required'}.contains(status.trim());
}

Color _recordingStatusColor(ThemeData theme, String status) {
  final normalized = status.trim();
  if (normalized == 'recording') {
    return const Color(0xFF0F8A5F);
  }
  if (_recordingStatusIsProcessing(normalized)) {
    return theme.colorScheme.primary;
  }
  if (_recordingStatusIsFailure(normalized)) {
    return theme.colorScheme.error;
  }
  if (normalized == 'unavailable') {
    return theme.colorScheme.onSurface.withValues(alpha: 0.62);
  }
  return theme.colorScheme.secondary;
}

IconData _recordingFeedbackIcon(String status) {
  switch (status.trim()) {
    case 'recording':
      return Icons.fiber_manual_record_rounded;
    case 'completed':
      return Icons.stop_circle_outlined;
    case 'failed':
    case 'support_required':
      return Icons.error_outline_rounded;
    case 'no_live_gathering':
    case 'unavailable':
      return Icons.info_outline_rounded;
    case 'available':
      return Icons.check_circle_outline_rounded;
    default:
      return Icons.help_outline_rounded;
  }
}

String _recordingFeedbackLabel(String status) {
  switch (status.trim()) {
    case 'recording':
      return 'Synligt i klassrummet';
    case 'starting':
      return 'Klassrummet startar inspelning';
    case 'stopping':
      return 'Klassrummet stoppar inspelning';
    case 'finalizing':
      return 'Inspelningen görs klar';
    case 'completed':
      return 'Inspelningen är avslutad';
    case 'failed':
    case 'support_required':
      return 'Åtgärd krävs';
    case 'cancelled':
      return 'Starten avbröts säkert';
    case 'no_live_gathering':
      return 'Ingen livelektion ännu';
    case 'unavailable':
      return 'Inte tillgängligt just nu';
    case 'available':
      return 'Redo för lärarens val';
    default:
      return 'Okänt läge';
  }
}

String _recordingStatusEventName(String status) {
  switch (status.trim()) {
    case 'recording':
      return 'teacher_live_recording_started';
    case 'completed':
      return 'teacher_live_recording_stopped';
    case 'starting':
    case 'stopping':
    case 'finalizing':
      return 'teacher_live_recording_processing';
    case 'failed':
    case 'support_required':
      return 'teacher_live_recording_failed';
    case 'no_live_gathering':
    case 'unavailable':
      return 'teacher_live_recording_unavailable';
    case 'cancelled':
      return 'teacher_live_recording_cancelled';
    case 'available':
      return 'teacher_live_recording_ready';
    default:
      return 'teacher_live_recording_unknown_status';
  }
}

String _recordingStatusOutcome(String status) {
  final normalized = status.trim();
  if (_recordingStatusIsFailure(normalized) ||
      normalized == 'unavailable' ||
      normalized == 'no_live_gathering' ||
      !_recordingStatusBackendCanStillMove.containsKey(normalized)) {
    return 'failure';
  }
  if (_recordingStatusIsProcessing(normalized)) {
    return 'pending';
  }
  return 'success';
}

String _replayStatusLabel(String status) {
  switch (status.trim()) {
    case 'published':
      return 'Publicerad';
    case 'pending':
      return 'Redo att publiceras';
    case 'processing':
      return 'Görs klar';
    case 'hidden':
      return 'Dold';
    case 'archived':
      return 'Arkiverad';
    case 'removed':
      return 'Borttagen';
    case 'unavailable':
    default:
      return 'Inte tillgänglig';
  }
}

String _replayStatusHelp(String status) {
  switch (status.trim()) {
    case 'published':
      return 'Eleverna kan återvända till den här samlingen.';
    case 'pending':
      return 'Återblicken är klar. Välj om den ska visas för eleverna.';
    case 'processing':
      return 'Klassrummet gör återblicken klar.';
    case 'hidden':
      return 'Inspelningen var för kort för att publiceras av sig själv. '
          'Publicera den om du vill att eleverna ska se den.';
    case 'archived':
      return 'Återblicken är sparad utanför den aktiva klassrumsvyn.';
    case 'removed':
      return 'Återblicken visas inte längre i klassrummet.';
    case 'unavailable':
    default:
      return 'Återblicken kan inte publiceras ännu.';
  }
}

String _teacherReplayTransitionEventName(String state) {
  return switch (state.trim()) {
    'published' => 'teacher_replay_available',
    'pending' => 'teacher_replay_pending',
    'processing' => 'teacher_replay_processing',
    _ => 'teacher_replay_unavailable',
  };
}

IconData _replayStatusIcon(String status) {
  return switch (status.trim()) {
    'published' => Icons.visibility_outlined,
    'pending' => Icons.check_circle_outline,
    'processing' => Icons.hourglass_empty_outlined,
    'hidden' => Icons.visibility_off_outlined,
    'archived' => Icons.archive_outlined,
    'removed' => Icons.remove_circle_outline,
    _ => Icons.info_outline,
  };
}

String _replayMediaLabel(String? mediaType) {
  return switch (mediaType?.trim().toLowerCase()) {
    'audio' => 'Ljud',
    'image' => 'Bild',
    'video' => 'Video',
    'document' => 'Dokument',
    _ => 'Återblick',
  };
}

IconData _replayMediaIcon(String? mediaType) {
  return switch (mediaType?.trim().toLowerCase()) {
    'audio' => Icons.graphic_eq_outlined,
    'image' => Icons.image_outlined,
    'video' => Icons.play_circle_outline,
    'document' => Icons.description_outlined,
    _ => Icons.replay_outlined,
  };
}

String? _courseMaterialMediaTypeForName(String name) {
  final extension = name.split('.').last.trim().toLowerCase();
  if (extension == name || extension.isEmpty) {
    return null;
  }
  if (const {'pdf'}.contains(extension)) {
    return 'document';
  }
  if (const {'jpg', 'jpeg', 'png', 'webp'}.contains(extension)) {
    return 'image';
  }
  if (const {'mp3', 'm4a', 'wav'}.contains(extension)) {
    return 'audio';
  }
  if (const {'mp4', 'mov', 'webm'}.contains(extension)) {
    return 'video';
  }
  return null;
}

String? _courseMaterialContentTypeForName(String name) {
  final extension = name.split('.').last.trim().toLowerCase();
  return switch (extension) {
    'pdf' => 'application/pdf',
    'jpg' || 'jpeg' => 'image/jpeg',
    'png' => 'image/png',
    'webp' => 'image/webp',
    'mp3' => 'audio/mpeg',
    'm4a' => 'audio/mp4',
    'wav' => 'audio/wav',
    'mp4' => 'video/mp4',
    'mov' => 'video/quicktime',
    'webm' => 'video/webm',
    _ => null,
  };
}

DateTime _defaultBookingCalendarStart() {
  final now = DateTime.now().toLocal();
  return DateTime(now.year, now.month, now.day, now.hour + 1);
}

String _bookingCalendarViewModeValue(_BookingCalendarViewMode mode) {
  return switch (mode) {
    _BookingCalendarViewMode.day => 'day',
    _BookingCalendarViewMode.week => 'week',
    _BookingCalendarViewMode.month => 'month',
  };
}

_BookingCalendarWindow _bookingCalendarWindow(
  DateTime selectedDate,
  _BookingCalendarViewMode mode,
) {
  final day = DateTime(selectedDate.year, selectedDate.month, selectedDate.day);
  return switch (mode) {
    _BookingCalendarViewMode.day => _BookingCalendarWindow(
      start: day,
      end: day.add(const Duration(days: 1)),
    ),
    _BookingCalendarViewMode.week => () {
      final start = day.subtract(Duration(days: day.weekday - 1));
      return _BookingCalendarWindow(
        start: start,
        end: start.add(const Duration(days: 7)),
      );
    }(),
    _BookingCalendarViewMode.month => _BookingCalendarWindow(
      start: DateTime(day.year, day.month),
      end: DateTime(day.year, day.month + 1),
    ),
  };
}

String _formatBookingCalendarDateLabel(DateTime value) {
  return '${value.day} ${_teacherClassroomMonthName(value.month)} ${value.year}';
}

String _formatBookingCalendarWindowLabel(BookingCalendarProjection projection) {
  final start = projection.rangeStartAt.toLocal();
  final end = projection.rangeEndAt.toLocal().subtract(
    const Duration(milliseconds: 1),
  );
  final startLabel = _formatBookingCalendarDateLabel(start);
  final endLabel = _formatBookingCalendarDateLabel(end);
  if (startLabel == endLabel) {
    return 'Bokningar $startLabel';
  }
  return 'Bokningar $startLabel-$endLabel';
}

String _formatBookingCalendarBlockWindow(BookingCalendarBlock block) {
  final start = block.scheduledStartAt.toLocal();
  final end = block.scheduledEndAt.toLocal();
  final startDate = _formatBookingCalendarDateLabel(start);
  final endDate = _formatBookingCalendarDateLabel(end);
  if (startDate == endDate) {
    return '$startDate kl. ${_teacherClassroomClock(start)}-${_teacherClassroomClock(end)}';
  }
  return '$startDate kl. ${_teacherClassroomClock(start)} - $endDate kl. ${_teacherClassroomClock(end)}';
}

String _formatBookingCalendarClockMinutes(int value) {
  final hour = (value ~/ 60).toString().padLeft(2, '0');
  final minute = (value % 60).toString().padLeft(2, '0');
  return '$hour:$minute';
}

String? _bookingCalendarAdvisoryString(
  Map<String, Object?> advisory,
  String key,
) {
  final value = advisory[key];
  if (value is! String) {
    return null;
  }
  final trimmed = value.trim();
  return trimmed.isEmpty ? null : trimmed;
}

_BookingCalendarAdvisoryPresentation? _bookingCalendarAdvisoryPresentation(
  Map<String, Object?> advisory,
) {
  final level = _bookingCalendarAdvisoryString(advisory, 'awareness_level');
  final reasonCode = _bookingCalendarAdvisoryString(advisory, 'reason_code');
  final recommendationCode = _bookingCalendarAdvisoryString(
    advisory,
    'recommendation_code',
  );
  return switch (level) {
    'global_teacher_awareness' => _BookingCalendarAdvisoryPresentation(
      level: level!,
      label: 'Planeringsinfo',
      dialogTitle: 'Annan lärare syns i kalendern',
      dialogBody:
          'Den här bokningen visas för planering. Den gör inte tiden otillgänglig.',
      continueLabel: 'Fortsätt',
      requiresConfirmation: false,
      icon: Icons.groups_2_outlined,
      reasonCode: reasonCode,
      recommendationCode: recommendationCode,
    ),
    'adjacent' => _BookingCalendarAdvisoryPresentation(
      level: level!,
      label: 'Nära annan bokning',
      dialogTitle: 'Nära en annan bokning',
      dialogBody:
          'Den valda tiden ligger mycket nära en annan bokning. Fundera på om du har tillräckligt med övergångstid mellan livelektionerna. Du kan fortsätta om tiden fungerar för dig.',
      continueLabel: 'Fortsätt boka',
      requiresConfirmation: true,
      icon: Icons.info_outline,
      reasonCode: reasonCode,
      recommendationCode: recommendationCode,
    ),
    'overlapping' => _BookingCalendarAdvisoryPresentation(
      level: level!,
      label: 'Samtidig bokning',
      dialogTitle: 'Samtidiga livelektioner',
      dialogBody:
          'Den valda tiden innebär att två livelektioner pågår samtidigt. Bokningen är fortfarande möjlig om det är rätt beslut.',
      continueLabel: 'Boka ändå',
      requiresConfirmation: true,
      icon: Icons.warning_amber_outlined,
      reasonCode: reasonCode,
      recommendationCode: recommendationCode,
    ),
    _ => null,
  };
}

Color _bookingCalendarAdvisoryColor(
  ThemeData theme,
  _BookingCalendarAdvisoryPresentation advisory,
) {
  return switch (advisory.level) {
    'adjacent' => theme.colorScheme.tertiary,
    'overlapping' => theme.colorScheme.error,
    'global_teacher_awareness' => theme.colorScheme.secondary,
    _ => theme.colorScheme.primary,
  };
}

bool _bookingCalendarBlockMatchesSelection(
  BookingCalendarBlock block, {
  required DateTime startsAt,
  required int durationMinutes,
}) {
  return block.durationMinutes == durationMinutes &&
      _bookingCalendarSameLocalMinute(block.scheduledStartAt, startsAt);
}

bool _bookingCalendarSameLocalMinute(DateTime left, DateTime right) {
  final leftLocal = left.toLocal();
  final rightLocal = right.toLocal();
  return leftLocal.year == rightLocal.year &&
      leftLocal.month == rightLocal.month &&
      leftLocal.day == rightLocal.day &&
      leftLocal.hour == rightLocal.hour &&
      leftLocal.minute == rightLocal.minute;
}

String _titleFromMaterialName(String name) {
  final trimmed = name.trim();
  if (trimmed.isEmpty) {
    return '';
  }
  final dot = trimmed.lastIndexOf('.');
  final withoutExtension = dot > 0 ? trimmed.substring(0, dot) : trimmed;
  return withoutExtension.replaceAll(RegExp(r'[_-]+'), ' ').trim();
}

IconData _courseMaterialIcon(String mediaType) {
  return switch (mediaType.trim().toLowerCase()) {
    'audio' => Icons.graphic_eq_outlined,
    'image' => Icons.image_outlined,
    'video' => Icons.play_circle_outline,
    'document' => Icons.description_outlined,
    _ => Icons.library_books_outlined,
  };
}

String _formatGatheringInput(String? value) {
  final dateTime = _parseTeacherClassroomDateTime(value);
  if (dateTime == null) {
    return '';
  }
  return _formatGatheringDateTime(dateTime);
}

String _formatGatheringDateTime(DateTime value) {
  final dateTime = value.toLocal();
  final month = dateTime.month.toString().padLeft(2, '0');
  final day = dateTime.day.toString().padLeft(2, '0');
  return '${dateTime.year}-$month-$day ${_teacherClassroomClock(dateTime)}';
}

DateTime? _parseGatheringInput(String value) {
  final normalized = value.trim();
  if (normalized.isEmpty) {
    return null;
  }
  final direct = DateTime.tryParse(normalized);
  if (direct != null) {
    return direct;
  }
  final match = RegExp(
    r'^(\d{4})-(\d{2})-(\d{2})\s+(\d{2}):(\d{2})$',
  ).firstMatch(normalized);
  if (match == null) {
    return null;
  }
  final year = int.tryParse(match.group(1)!);
  final month = int.tryParse(match.group(2)!);
  final day = int.tryParse(match.group(3)!);
  final hour = int.tryParse(match.group(4)!);
  final minute = int.tryParse(match.group(5)!);
  if ([year, month, day, hour, minute].contains(null)) {
    return null;
  }
  return DateTime(year!, month!, day!, hour!, minute!);
}

String? _formatGatheringWindow(ClassroomNextGathering gathering) {
  final start = _parseTeacherClassroomDateTime(gathering.startsAt);
  final end = _parseTeacherClassroomDateTime(gathering.endsAt);
  if (start == null || end == null) {
    return null;
  }
  final date =
      '${start.day} ${_teacherClassroomMonthName(start.month)} ${start.year}';
  return '$date kl. ${_teacherClassroomClock(start)}-${_teacherClassroomClock(end)}';
}

bool _teacherClassroomUsesLargeText(BuildContext context) {
  return MediaQuery.textScalerOf(context).scale(14) >= 22.4;
}


String _gatheringSaveFailureMessage(Object error) {
  final detail = _errorDetailCode(error);
  switch (detail) {
    case 'audience_confirmation_required':
      return 'Samlingen sparades inte än – du behöver bekräfta vilka som '
          'får lektionen. Tryck Spara igen så visas publiken.';
    case 'audience_confirmation_invalid':
      return 'Bekräftelsen stämde inte med publiken. Tryck Spara igen så '
          'visas den aktuella publiken.';
    case 'invalid_classroom_gathering':
      return 'Samlingen kunde inte sparas just nu – det är ett tekniskt fel, '
          'inte något du gjort. Försök igen om en stund.';
    case 'classroom_identity_mismatch':
      return 'Samlingen hör inte till det här klassrummet. Ladda om sidan '
          'och försök igen.';
    default:
      return 'Samlingen kunde inte sparas.';
  }
}

String? _errorDetailCode(Object error) {
  if (error is! DioException) {
    return null;
  }
  final data = error.response?.data;
  if (data is Map) {
    final detail = data['detail'];
    if (detail is String) {
      return detail.trim().isEmpty ? null : detail.trim();
    }
    if (detail is Map) {
      final code = detail['code'];
      if (code is String && code.trim().isNotEmpty) {
        return code.trim();
      }
    }
  }
  return null;
}

@visibleForTesting
String gatheringSaveFailureMessageForTesting(Object error) =>
    _gatheringSaveFailureMessage(error);


String _replayPublishFailureMessage(Object error) {
  final detail = _errorDetailCode(error);
  if (detail == null) {
    return 'Återblicken kunde inte publiceras.';
  }
  if (_replayPublishDetailMatches(
    detail,
    'replay_publication_live_not_closed',
  )) {
    return 'Återblicken kunde inte publiceras än – lektionen är inte helt '
        'avslutad. Det är inte något du gjort. Försök igen om en stund.';
  }
  if (_replayPublishDetailMatches(
    detail,
    'replay_publication_policy_not_permitted',
  )) {
    return 'En spärr håller kvar återblicken, så den kan inte publiceras '
        'just nu.';
  }
  if (detail.startsWith('replay_publication_source_binding_')) {
    return 'Återblicken kunde inte publiceras – det är ett tekniskt fel i '
        'inspelningens härkomst, inte något du gjort. Att försöka igen '
        'löser det tyvärr inte.';
  }
  switch (detail) {
    case 'replay_publication_not_hidden':
      return 'Återblicken är redan publicerad och syns för eleverna.';
    case 'replay_publication_media_not_ready':
      return 'Inspelningen är inte färdig än – det är inte något du gjort. '
          'Försök igen om en stund.';
    case 'replay_publication_unresolved_reconciliation':
      return 'Ett olöst läge håller kvar återblicken. Det behöver ses över '
          'innan den kan publiceras – att försöka igen hjälper tyvärr inte.';
    case 'teacher_replay_publication_replay_not_in_classroom':
      return 'Återblicken hör inte till det här klassrummet. Ladda om sidan '
          'och försök igen.';
    default:
      return 'Återblicken kunde inte publiceras.';
  }
}

bool _replayPublishDetailMatches(String detail, String code) =>
    detail == code || detail.startsWith('$code:');

@visibleForTesting
String replayPublishFailureMessageForTesting(Object error) =>
    _replayPublishFailureMessage(error);
