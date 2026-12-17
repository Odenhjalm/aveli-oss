import 'package:equatable/equatable.dart';
import 'package:dio/dio.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/home/home_entry_view_startup_trace.dart';
import 'package:aveli/features/offers/navigation/special_offer_navigation.dart';

class HomeEntryViewPayload extends Equatable {
  const HomeEntryViewPayload({
    required this.continueLearning,
    this.celestialTimeline = HomeEntryCelestialTimeline.empty,
    required this.ongoingCourses,
    this.classrooms = const <HomeEntryClassroom>[],
  });

  static const empty = HomeEntryViewPayload(
    continueLearning: HomeEntryContinueLearning.none,
    celestialTimeline: HomeEntryCelestialTimeline.empty,
    ongoingCourses: <HomeEntryOngoingCourse>[],
    classrooms: <HomeEntryClassroom>[],
  );

  factory HomeEntryViewPayload.fromJson(Map<String, dynamic> json) {
    final items = _requiredList(json['ongoing_courses'], 'ongoing_courses');
    final classroomItems = json['classrooms'] == null
        ? const <Map<String, dynamic>>[]
        : _requiredList(json['classrooms'], 'classrooms');
    final celestialTimeline = json['celestial_timeline'];
    return HomeEntryViewPayload(
      continueLearning: HomeEntryContinueLearning.fromJson(
        _requiredMap(json['continue_learning'], 'continue_learning'),
      ),
      celestialTimeline: celestialTimeline == null
          ? HomeEntryCelestialTimeline.empty
          : HomeEntryCelestialTimeline.fromJson(
              _requiredMap(celestialTimeline, 'celestial_timeline'),
            ),
      ongoingCourses: items
          .map(HomeEntryOngoingCourse.fromJson)
          .toList(growable: false),
      classrooms: classroomItems
          .map(HomeEntryClassroom.fromJson)
          .toList(growable: false),
    );
  }

  final HomeEntryContinueLearning continueLearning;
  final HomeEntryCelestialTimeline celestialTimeline;
  final List<HomeEntryOngoingCourse> ongoingCourses;
  final List<HomeEntryClassroom> classrooms;

  @override
  List<Object?> get props => [
    continueLearning,
    celestialTimeline,
    ongoingCourses,
    classrooms,
  ];
}

class HomeEntryContinueLearning extends Equatable {
  const HomeEntryContinueLearning({
    required this.status,
    required this.target,
    required this.resumeState,
    required this.cta,
    this.recoveryTarget,
    this.recoveryAction,
    required this.reasonCode,
    required this.reasonText,
  });

  static const none = HomeEntryContinueLearning(
    status: 'none',
    target: null,
    resumeState: null,
    cta: HomeEntryCta(
      type: 'unavailable',
      label: 'Fortsätt',
      enabled: false,
      action: null,
      reasonCode: null,
      reasonText: null,
    ),
    recoveryTarget: null,
    recoveryAction: null,
    reasonCode: null,
    reasonText: null,
  );

  factory HomeEntryContinueLearning.fromJson(Map<String, dynamic> json) {
    final target = json['target'];
    final resumeState = json['resume_state'];
    final recoveryTarget = json['recovery_target'];
    final recoveryAction = json['recovery_action'];
    return HomeEntryContinueLearning(
      status: _requiredString(json['status'], 'continue_learning.status'),
      target: target == null
          ? null
          : HomeEntryContinueLearningTarget.fromJson(
              _requiredMap(target, 'continue_learning.target'),
            ),
      resumeState: resumeState == null
          ? null
          : HomeEntryContinueLearningResumeState.fromJson(
              _requiredMap(resumeState, 'continue_learning.resume_state'),
            ),
      cta: HomeEntryCta.fromJson(
        _requiredMap(json['cta'], 'continue_learning.cta'),
      ),
      recoveryTarget: recoveryTarget == null
          ? null
          : HomeEntryContinueLearningTarget.fromJson(
              _requiredMap(recoveryTarget, 'continue_learning.recovery_target'),
            ),
      recoveryAction: recoveryAction == null
          ? null
          : HomeEntryCta.fromJson(
              _requiredMap(recoveryAction, 'continue_learning.recovery_action'),
            ),
      reasonCode: _optionalString(
        json['reason_code'],
        'continue_learning.reason_code',
      ),
      reasonText: _optionalString(
        json['reason_text'],
        'continue_learning.reason_text',
      ),
    );
  }

  final String status;
  final HomeEntryContinueLearningTarget? target;
  final HomeEntryContinueLearningResumeState? resumeState;
  final HomeEntryCta cta;
  final HomeEntryContinueLearningTarget? recoveryTarget;
  final HomeEntryCta? recoveryAction;
  final String? reasonCode;
  final String? reasonText;

  String? get _directActionLessonId {
    final action = cta.action;
    if ((status != 'available' && status != 'none') ||
        !cta.enabled ||
        action == null ||
        action.type != 'lesson') {
      return null;
    }
    final target = this.target;
    if (target != null && action.lessonId != target.lessonId) {
      return null;
    }
    return action.lessonId;
  }

  String? get recoveryActionLessonId {
    final actionCta = recoveryAction;
    final action = actionCta?.action;
    if (status != 'recovery_available' ||
        actionCta == null ||
        !actionCta.enabled ||
        action == null ||
        action.type != 'lesson') {
      return null;
    }
    final recoveryTarget = this.recoveryTarget;
    if (recoveryTarget != null && action.lessonId != recoveryTarget.lessonId) {
      return null;
    }
    return action.lessonId;
  }

  String? get actionLessonId => recoveryActionLessonId ?? _directActionLessonId;

  HomeEntryCta? get actionCta {
    if (recoveryActionLessonId != null) {
      return recoveryAction;
    }
    if (_directActionLessonId != null) {
      return cta;
    }
    return null;
  }

  bool get hasLessonAction => actionLessonId != null;

  bool get hasVisibleTarget =>
      target != null &&
      (status == 'available' || status == 'recovery_available');

  bool get shouldRenderCard => hasVisibleTarget || hasLessonAction;

  @override
  List<Object?> get props => [
    status,
    target,
    resumeState,
    cta,
    recoveryTarget,
    recoveryAction,
    reasonCode,
    reasonText,
  ];
}

class HomeEntryContinueLearningTarget extends Equatable {
  const HomeEntryContinueLearningTarget({
    required this.courseId,
    required this.lessonId,
    required this.courseTitle,
    required this.lessonTitle,
  });

  factory HomeEntryContinueLearningTarget.fromJson(Map<String, dynamic> json) {
    return HomeEntryContinueLearningTarget(
      courseId: _requiredString(
        json['course_id'],
        'continue_learning.target.course_id',
      ),
      lessonId: _requiredString(
        json['lesson_id'],
        'continue_learning.target.lesson_id',
      ),
      courseTitle: _optionalString(
        json['course_title'],
        'continue_learning.target.course_title',
      ),
      lessonTitle: _requiredString(
        json['lesson_title'],
        'continue_learning.target.lesson_title',
      ),
    );
  }

  final String courseId;
  final String lessonId;
  final String? courseTitle;
  final String lessonTitle;

  @override
  List<Object?> get props => [courseId, lessonId, courseTitle, lessonTitle];
}

class HomeEntryContinueLearningResumeState extends Equatable {
  const HomeEntryContinueLearningResumeState({
    required this.kind,
    required this.version,
  });

  factory HomeEntryContinueLearningResumeState.fromJson(
    Map<String, dynamic> json,
  ) {
    return HomeEntryContinueLearningResumeState(
      kind: _requiredString(
        json['kind'],
        'continue_learning.resume_state.kind',
      ),
      version: _requiredString(
        json['version'],
        'continue_learning.resume_state.version',
      ),
    );
  }

  final String kind;
  final String version;

  @override
  List<Object?> get props => [kind, version];
}

class HomeEntryOngoingCourse extends Equatable {
  const HomeEntryOngoingCourse({
    required this.courseId,
    required this.slug,
    required this.title,
    required this.coverMedia,
    required this.progress,
    required this.nextLesson,
    required this.cta,
    required this.status,
  });

  factory HomeEntryOngoingCourse.fromJson(Map<String, dynamic> json) {
    return HomeEntryOngoingCourse(
      courseId: _requiredString(json['course_id'], 'course_id'),
      slug: _requiredString(json['slug'], 'slug'),
      title: _requiredString(json['title'], 'title'),
      coverMedia: HomeEntryCoverMedia.fromJson(
        _requiredMap(json['cover_media'], 'cover_media'),
      ),
      progress: HomeEntryProgress.fromJson(
        _requiredMap(json['progress'], 'progress'),
      ),
      nextLesson: HomeEntryNextLesson.fromJson(
        _requiredMap(json['next_lesson'], 'next_lesson'),
      ),
      cta: HomeEntryCta.fromJson(_requiredMap(json['cta'], 'cta')),
      status: HomeEntryStatus.fromJson(_requiredMap(json['status'], 'status')),
    );
  }

  final String courseId;
  final String slug;
  final String title;
  final HomeEntryCoverMedia coverMedia;
  final HomeEntryProgress progress;
  final HomeEntryNextLesson nextLesson;
  final HomeEntryCta cta;
  final HomeEntryStatus status;

  @override
  List<Object?> get props => [
    courseId,
    slug,
    title,
    coverMedia,
    progress,
    nextLesson,
    cta,
    status,
  ];
}

class HomeEntryClassroomNotificationIndicator extends Equatable {
  const HomeEntryClassroomNotificationIndicator({
    required this.state,
    required this.count,
    required this.reasonCode,
  });

  factory HomeEntryClassroomNotificationIndicator.fromJson(
    Map<String, dynamic> json,
  ) {
    return HomeEntryClassroomNotificationIndicator(
      state: _requiredString(json['state'], 'classroom.notification.state'),
      count: _requiredInt(json['count'], 'classroom.notification.count'),
      reasonCode: _optionalString(
        json['reason_code'],
        'classroom.notification.reason_code',
      ),
    );
  }

  final String state;
  final int count;
  final String? reasonCode;

  bool get hasIndicator => state == 'available' && count > 0;

  @override
  List<Object?> get props => [state, count, reasonCode];
}

class HomeEntryClassroomAction extends Equatable {
  const HomeEntryClassroomAction({
    required this.type,
    required this.classroomId,
    required this.route,
    this.invitedLessonId,
  });

  factory HomeEntryClassroomAction.fromJson(Map<String, dynamic> json) {
    return HomeEntryClassroomAction(
      type: _requiredString(json['type'], 'classroom.action.type'),
      classroomId: _requiredString(
        json['classroom_id'],
        'classroom.action.classroom_id',
      ),
      route: _requiredString(json['route'], 'classroom.action.route'),
      invitedLessonId: _optionalString(
        json['invited_lesson_id'],
        'classroom.action.invited_lesson_id',
      ),
    );
  }

  final String type;
  final String classroomId;
  final String route;
  final String? invitedLessonId;

  bool get canOpen => type == 'open_classroom' && classroomId.isNotEmpty;

  @override
  List<Object?> get props => [type, classroomId, route, invitedLessonId];
}

class HomeEntryJoinPresence extends Equatable {
  const HomeEntryJoinPresence({
    required this.joinPresenceId,
    required this.gatheringId,
    required this.styleToken,
    required this.semanticColor,
  });

  factory HomeEntryJoinPresence.fromJson(Map<String, dynamic> json) {
    final joinPresenceId = _requiredString(
      json['join_presence_id'],
      'classroom.join_presence.join_presence_id',
    );
    final gatheringId = _requiredString(
      json['gathering_id'],
      'classroom.join_presence.gathering_id',
    );
    final style = _requiredMap(json['style'], 'classroom.join_presence.style');
    final styleToken = _requiredString(
      style['token'],
      'classroom.join_presence.style.token',
    );
    final semanticColor = _requiredString(
      style['semantic_color'],
      'classroom.join_presence.style.semantic_color',
    );
    if (joinPresenceId != 'join_presence:$gatheringId' ||
        styleToken != 'constellation.blue' ||
        semanticColor != 'blue') {
      throw StateError('Home Join Presence identity is not canonical');
    }
    return HomeEntryJoinPresence(
      joinPresenceId: joinPresenceId,
      gatheringId: gatheringId,
      styleToken: styleToken,
      semanticColor: semanticColor,
    );
  }

  final String joinPresenceId;
  final String gatheringId;
  final String styleToken;
  final String semanticColor;

  @override
  List<Object?> get props => [
    joinPresenceId,
    gatheringId,
    styleToken,
    semanticColor,
  ];
}

class HomeEntryClassroom extends Equatable {
  const HomeEntryClassroom({
    required this.classroomId,
    required this.courseGroupId,
    required this.title,
    required this.visibility,
    required this.orderIndex,
    required this.authorizedCourseCount,
    required this.notificationIndicator,
    this.joinPresence,
    required this.action,
  });

  factory HomeEntryClassroom.fromJson(Map<String, dynamic> json) {
    _rejectHomeClassroomInternals(json);
    return HomeEntryClassroom(
      classroomId: _requiredString(json['classroom_id'], 'classroom_id'),
      courseGroupId: _requiredString(
        json['course_group_id'],
        'course_group_id',
      ),
      title: _requiredString(json['title'], 'title'),
      visibility: _requiredString(json['visibility'], 'visibility'),
      orderIndex: _requiredInt(json['order_index'], 'order_index'),
      authorizedCourseCount: _requiredInt(
        json['authorized_course_count'],
        'authorized_course_count',
      ),
      notificationIndicator: HomeEntryClassroomNotificationIndicator.fromJson(
        _requiredMap(json['notification_indicator'], 'notification_indicator'),
      ),
      joinPresence: json['join_presence'] == null
          ? null
          : HomeEntryJoinPresence.fromJson(
              _requiredMap(json['join_presence'], 'join_presence'),
            ),
      action: HomeEntryClassroomAction.fromJson(
        _requiredMap(json['action'], 'action'),
      ),
    );
  }

  final String classroomId;
  final String courseGroupId;
  final String title;
  final String visibility;
  final int orderIndex;
  final int authorizedCourseCount;
  final HomeEntryClassroomNotificationIndicator notificationIndicator;
  final HomeEntryJoinPresence? joinPresence;
  final HomeEntryClassroomAction action;

  bool get isVisible => visibility == 'visible';
  bool get canOpen => isVisible && action.canOpen;

  @override
  List<Object?> get props => [
    classroomId,
    courseGroupId,
    title,
    visibility,
    orderIndex,
    authorizedCourseCount,
    notificationIndicator,
    joinPresence,
    action,
  ];
}

class HomeEntryCoverMedia extends Equatable {
  const HomeEntryCoverMedia({
    required this.mediaId,
    required this.state,
    required this.resolvedUrl,
  });

  factory HomeEntryCoverMedia.fromJson(Map<String, dynamic> json) {
    return HomeEntryCoverMedia(
      mediaId: _optionalString(json['media_id'], 'media_id'),
      state: _requiredString(json['state'], 'state'),
      resolvedUrl: _optionalString(json['resolved_url'], 'resolved_url'),
    );
  }

  final String? mediaId;
  final String state;
  final String? resolvedUrl;

  @override
  List<Object?> get props => [mediaId, state, resolvedUrl];
}

class HomeEntryProgress extends Equatable {
  const HomeEntryProgress({
    required this.state,
    required this.completedLessonCount,
    required this.totalLessonCount,
    required this.availableLessonCount,
    required this.percent,
    required this.lastActivityAt,
  });

  factory HomeEntryProgress.fromJson(Map<String, dynamic> json) {
    return HomeEntryProgress(
      state: _requiredString(json['state'], 'state'),
      completedLessonCount: _requiredInt(
        json['completed_lesson_count'],
        'completed_lesson_count',
      ),
      totalLessonCount: _requiredInt(
        json['total_lesson_count'],
        'total_lesson_count',
      ),
      availableLessonCount: _requiredInt(
        json['available_lesson_count'],
        'available_lesson_count',
      ),
      percent: _requiredDouble(json['percent'], 'percent'),
      lastActivityAt: _optionalDateTime(
        json['last_activity_at'],
        'last_activity_at',
      ),
    );
  }

  final String state;
  final int completedLessonCount;
  final int totalLessonCount;
  final int availableLessonCount;
  final double percent;
  final DateTime? lastActivityAt;

  @override
  List<Object?> get props => [
    state,
    completedLessonCount,
    totalLessonCount,
    availableLessonCount,
    percent,
    lastActivityAt,
  ];
}

class HomeEntryNextLesson extends Equatable {
  const HomeEntryNextLesson({
    required this.id,
    required this.lessonTitle,
    required this.position,
  });

  factory HomeEntryNextLesson.fromJson(Map<String, dynamic> json) {
    return HomeEntryNextLesson(
      id: _requiredString(json['id'], 'id'),
      lessonTitle: _requiredString(json['lesson_title'], 'lesson_title'),
      position: _requiredInt(json['position'], 'position'),
    );
  }

  final String id;
  final String lessonTitle;
  final int position;

  @override
  List<Object?> get props => [id, lessonTitle, position];
}

class HomeEntryCtaAction extends Equatable {
  const HomeEntryCtaAction({required this.type, required this.lessonId});

  factory HomeEntryCtaAction.fromJson(Map<String, dynamic> json) {
    return HomeEntryCtaAction(
      type: _requiredString(json['type'], 'type'),
      lessonId: _requiredString(json['lesson_id'], 'lesson_id'),
    );
  }

  final String type;
  final String lessonId;

  @override
  List<Object?> get props => [type, lessonId];
}

class HomeEntryCta extends Equatable {
  const HomeEntryCta({
    required this.type,
    required this.label,
    required this.enabled,
    required this.action,
    required this.reasonCode,
    required this.reasonText,
  });

  factory HomeEntryCta.fromJson(Map<String, dynamic> json) {
    final action = json['action'];
    return HomeEntryCta(
      type: _requiredString(json['type'], 'type'),
      label: _requiredString(json['label'], 'label'),
      enabled: _requiredBool(json['enabled'], 'enabled'),
      action: action == null
          ? null
          : HomeEntryCtaAction.fromJson(_requiredMap(action, 'action')),
      reasonCode: _optionalString(json['reason_code'], 'reason_code'),
      reasonText: _optionalString(json['reason_text'], 'reason_text'),
    );
  }

  final String type;
  final String label;
  final bool enabled;
  final HomeEntryCtaAction? action;
  final String? reasonCode;
  final String? reasonText;

  @override
  List<Object?> get props => [
    type,
    label,
    enabled,
    action,
    reasonCode,
    reasonText,
  ];
}

class HomeEntryStatus extends Equatable {
  const HomeEntryStatus({required this.eligibility, required this.reasonCode});

  factory HomeEntryStatus.fromJson(Map<String, dynamic> json) {
    return HomeEntryStatus(
      eligibility: _requiredString(json['eligibility'], 'eligibility'),
      reasonCode: _optionalString(json['reason_code'], 'reason_code'),
    );
  }

  final String eligibility;
  final String? reasonCode;

  @override
  List<Object?> get props => [eligibility, reasonCode];
}

class HomeEntryCelestialTimeline extends Equatable {
  const HomeEntryCelestialTimeline({
    this.projectionVersion,
    this.generatedAt,
    required this.windowStartAt,
    required this.windowEndAt,
    this.densityPolicyVersion,
    required this.events,
  });

  static const empty = HomeEntryCelestialTimeline(
    projectionVersion: null,
    generatedAt: null,
    windowStartAt: null,
    windowEndAt: null,
    densityPolicyVersion: null,
    events: <HomeEntryCelestialEvent>[],
  );

  factory HomeEntryCelestialTimeline.fromJson(Map<String, dynamic> json) {
    final events = _requiredList(json['events'], 'celestial_timeline.events');
    return HomeEntryCelestialTimeline(
      projectionVersion: _optionalString(
        _field(json, 'projection_version', 'projectionVersion'),
        'celestial_timeline.projection_version',
      ),
      generatedAt: _optionalDateTime(
        _field(json, 'generated_at', 'generatedAt'),
        'celestial_timeline.generated_at',
      ),
      windowStartAt: _requiredDateTime(
        _field(json, 'window_start_at', 'windowStartAt'),
        'celestial_timeline.window_start_at',
      ),
      windowEndAt: _requiredDateTime(
        _field(json, 'window_end_at', 'windowEndAt'),
        'celestial_timeline.window_end_at',
      ),
      densityPolicyVersion: _optionalString(
        _field(json, 'density_policy_version', 'densityPolicyVersion'),
        'celestial_timeline.density_policy_version',
      ),
      events: events
          .map(HomeEntryCelestialEvent.fromJson)
          .toList(growable: false),
    );
  }

  final String? projectionVersion;
  final DateTime? generatedAt;
  final DateTime? windowStartAt;
  final DateTime? windowEndAt;
  final String? densityPolicyVersion;
  final List<HomeEntryCelestialEvent> events;

  bool get hasEvents => events.isNotEmpty;

  @override
  List<Object?> get props => [
    projectionVersion,
    generatedAt,
    windowStartAt,
    windowEndAt,
    densityPolicyVersion,
    events,
  ];
}

class HomeEntryCelestialEvent extends Equatable {
  const HomeEntryCelestialEvent({
    required this.eventId,
    this.category = 'lesson_release',
    required this.kind,
    this.sourceAuthority,
    this.sourceId,
    required this.title,
    required this.subtitle,
    this.description,
    required this.occursAt,
    this.endsAt,
    required this.state,
    required this.isNext,
    this.style = HomeEntryCelestialEventStyle.legacyLessonRelease,
    this.countdown = HomeEntryCelestialCountdown.none,
    this.action = HomeEntryCelestialAction.none,
    this.payload = const <String, dynamic>{},
    this.legacyLessonRelease = true,
    required this.courseId,
    required this.lessonId,
    this.courseTitle,
    this.lessonTitle,
    this.unlockAt,
    this.displayUnlockAt,
    this.eventType,
    this.eventTitle,
    this.eventDescription,
  });

  factory HomeEntryCelestialEvent.fromJson(Map<String, dynamic> json) {
    final kind = _requiredString(
      _field(json, 'kind', 'kind'),
      'celestial_event.kind',
    );
    final category = _optionalString(
      _field(json, 'category', 'category'),
      'celestial_event.category',
    );
    final legacyLessonRelease =
        category == null &&
        (kind == 'next_lesson_release' || kind == 'lesson_unlock');
    final lessonId = _optionalString(
      _field(json, 'lesson_id', 'lessonId'),
      'celestial_event.lesson_id',
    );
    final state = _requiredString(json['state'], 'celestial_event.state');
    final style = HomeEntryCelestialEventStyle.fromJson(
      _optionalMap(_field(json, 'style', 'style'), 'celestial_event.style'),
      legacyLessonRelease: legacyLessonRelease,
    );
    final countdown = HomeEntryCelestialCountdown.fromJson(
      _optionalMap(
        _field(json, 'countdown', 'countdown'),
        'celestial_event.countdown',
      ),
    );
    final action = HomeEntryCelestialAction.fromJson(
      _optionalMap(_field(json, 'action', 'action'), 'celestial_event.action'),
      legacyLessonId: legacyLessonRelease ? lessonId : null,
      legacyEnabled: legacyLessonRelease && state != 'upcoming',
    );
    return HomeEntryCelestialEvent(
      eventId: _requiredString(
        _field(json, 'event_id', 'eventId'),
        'celestial_event.event_id',
      ),
      category:
          category ?? (legacyLessonRelease ? 'lesson_release' : 'unknown'),
      kind: kind,
      sourceAuthority: _optionalString(
        _field(json, 'source_authority', 'sourceAuthority'),
        'celestial_event.source_authority',
      ),
      sourceId: _optionalString(
        _field(json, 'source_id', 'sourceId'),
        'celestial_event.source_id',
      ),
      title: _requiredString(
        _field(json, 'title', 'title'),
        'celestial_event.title',
      ),
      subtitle: _optionalString(
        _field(json, 'subtitle', 'subtitle'),
        'celestial_event.subtitle',
      ),
      description: _optionalString(
        _field(json, 'description', 'description'),
        'celestial_event.description',
      ),
      occursAt: _requiredDateTime(
        _field(json, 'occurs_at', 'occursAt'),
        'celestial_event.occurs_at',
      ),
      endsAt: _optionalDateTime(
        _field(json, 'ends_at', 'endsAt'),
        'celestial_event.ends_at',
      ),
      state: state,
      isNext: _requiredBool(
        _field(json, 'is_next', 'isNext'),
        'celestial_event.is_next',
      ),
      style: style,
      countdown: countdown,
      action: action,
      payload:
          _optionalMap(
            _field(json, 'payload', 'payload'),
            'celestial_event.payload',
          ) ??
          const <String, dynamic>{},
      legacyLessonRelease: legacyLessonRelease,
      courseId: _optionalString(
        _field(json, 'course_id', 'courseId'),
        'celestial_event.course_id',
      ),
      lessonId: lessonId,
      courseTitle: _optionalString(
        _field(json, 'course_title', 'courseTitle'),
        'celestial_event.course_title',
      ),
      lessonTitle: _optionalString(
        _field(json, 'lesson_title', 'lessonTitle'),
        'celestial_event.lesson_title',
      ),
      unlockAt: _optionalDateTime(
        _field(json, 'unlock_at', 'unlockAt'),
        'celestial_event.unlock_at',
      ),
      displayUnlockAt: _optionalDateTime(
        _field(json, 'display_unlock_at', 'displayUnlockAt'),
        'celestial_event.display_unlock_at',
      ),
      eventType: _optionalString(
        _field(json, 'event_type', 'eventType'),
        'celestial_event.event_type',
      ),
      eventTitle: _optionalString(
        _field(json, 'event_title', 'eventTitle'),
        'celestial_event.event_title',
      ),
      eventDescription: _optionalString(
        _field(json, 'event_description', 'eventDescription'),
        'celestial_event.event_description',
      ),
    );
  }

  final String eventId;
  final String category;
  final String kind;
  final String? sourceAuthority;
  final String? sourceId;
  final String title;
  final String? subtitle;
  final String? description;
  final DateTime occursAt;
  final DateTime? endsAt;
  final String state;
  final bool isNext;
  final HomeEntryCelestialEventStyle style;
  final HomeEntryCelestialCountdown countdown;
  final HomeEntryCelestialAction action;
  final Map<String, dynamic> payload;
  final bool legacyLessonRelease;
  final String? courseId;
  final String? lessonId;
  final String? courseTitle;
  final String? lessonTitle;
  final DateTime? unlockAt;
  final DateTime? displayUnlockAt;
  final String? eventType;
  final String? eventTitle;
  final String? eventDescription;

  bool get isPast => state == 'past';
  bool get isCurrentOrNext => isNext || state == 'current';
  bool get supportsLegacyLessonRows =>
      legacyLessonRelease && category == 'lesson_release';

  @override
  List<Object?> get props => [
    eventId,
    category,
    kind,
    sourceAuthority,
    sourceId,
    title,
    subtitle,
    description,
    occursAt,
    endsAt,
    state,
    isNext,
    style,
    countdown,
    action,
    payload.toString(),
    legacyLessonRelease,
    courseId,
    lessonId,
    courseTitle,
    lessonTitle,
    unlockAt,
    displayUnlockAt,
    eventType,
    eventTitle,
    eventDescription,
  ];
}

class HomeEntryCelestialEventStyle extends Equatable {
  const HomeEntryCelestialEventStyle({
    required this.token,
    required this.semanticColor,
  });

  static const legacyLessonRelease = HomeEntryCelestialEventStyle(
    token: 'constellation.purple',
    semanticColor: 'purple',
  );

  static const unsupported = HomeEntryCelestialEventStyle(
    token: 'constellation.unsupported',
    semanticColor: 'unsupported',
  );

  factory HomeEntryCelestialEventStyle.fromJson(
    Map<String, dynamic>? json, {
    required bool legacyLessonRelease,
  }) {
    if (json == null) {
      return legacyLessonRelease
          ? HomeEntryCelestialEventStyle.legacyLessonRelease
          : HomeEntryCelestialEventStyle.unsupported;
    }
    final token = _optionalString(
      _field(json, 'token', 'token'),
      'celestial_event.style.token',
    );
    final semanticColor = _optionalString(
      _field(json, 'semantic_color', 'semanticColor'),
      'celestial_event.style.semantic_color',
    );
    if (token == null) return HomeEntryCelestialEventStyle.unsupported;
    return HomeEntryCelestialEventStyle(
      token: token,
      semanticColor: semanticColor ?? 'unsupported',
    );
  }

  final String token;
  final String semanticColor;

  @override
  List<Object?> get props => [token, semanticColor];
}

class HomeEntryCelestialCountdown extends Equatable {
  const HomeEntryCelestialCountdown({
    required this.mode,
    required this.targetAt,
    required this.textId,
  });

  static const none = HomeEntryCelestialCountdown(
    mode: 'none',
    targetAt: null,
    textId: null,
  );

  factory HomeEntryCelestialCountdown.fromJson(Map<String, dynamic>? json) {
    if (json == null) return HomeEntryCelestialCountdown.none;
    return HomeEntryCelestialCountdown(
      mode:
          _optionalString(json['mode'], 'celestial_event.countdown.mode') ??
          'none',
      targetAt: _optionalDateTime(
        _field(json, 'target_at', 'targetAt'),
        'celestial_event.countdown.target_at',
      ),
      textId: _optionalString(
        _field(json, 'text_id', 'textId'),
        'celestial_event.countdown.text_id',
      ),
    );
  }

  final String mode;
  final DateTime? targetAt;
  final String? textId;

  bool get hasTarget =>
      targetAt != null && (mode == 'until_occurs' || mode == 'until_ends');

  bool isExpired(DateTime now) {
    final target = targetAt;
    return hasTarget && target != null && !target.isAfter(now);
  }

  @override
  List<Object?> get props => [mode, targetAt, textId];
}

class HomeEntryCelestialAction extends Equatable {
  const HomeEntryCelestialAction({
    required this.type,
    required this.enabled,
    required this.labelTextId,
    required this.label,
    required this.target,
  });

  static const none = HomeEntryCelestialAction(
    type: 'none',
    enabled: false,
    labelTextId: null,
    label: null,
    target: <String, dynamic>{},
  );

  factory HomeEntryCelestialAction.fromJson(
    Map<String, dynamic>? json, {
    String? legacyLessonId,
    bool legacyEnabled = false,
  }) {
    if (json == null) {
      final normalizedLegacyLessonId = legacyLessonId?.trim();
      if (normalizedLegacyLessonId != null &&
          normalizedLegacyLessonId.isNotEmpty) {
        return HomeEntryCelestialAction(
          type: 'open_lesson',
          enabled: legacyEnabled,
          labelTextId: null,
          label: '\u00d6ppna lektion',
          target: <String, dynamic>{'lesson_id': normalizedLegacyLessonId},
        );
      }
      return HomeEntryCelestialAction.none;
    }
    return HomeEntryCelestialAction(
      type:
          _optionalString(
            _field(json, 'type', 'type'),
            'celestial_event.action.type',
          ) ??
          'none',
      enabled:
          _optionalBool(
            _field(json, 'enabled', 'enabled'),
            'celestial_event.action.enabled',
          ) ??
          false,
      labelTextId: _optionalString(
        _field(json, 'label_text_id', 'labelTextId'),
        'celestial_event.action.label_text_id',
      ),
      label: _optionalString(
        _field(json, 'label', 'labelText'),
        'celestial_event.action.label',
      ),
      target:
          _optionalMap(
            _field(json, 'target', 'target'),
            'celestial_event.action.target',
          ) ??
          const <String, dynamic>{},
    );
  }

  final String type;
  final bool enabled;
  final String? labelTextId;
  final String? label;
  final Map<String, dynamic> target;

  String? get lessonId => _optionalString(
    _field(target, 'lesson_id', 'lessonId'),
    'celestial_event.action.target.lesson_id',
  );

  String? get specialOfferId => _optionalString(
    _field(target, 'special_offer_id', 'specialOfferId'),
    'celestial_event.action.target.special_offer_id',
  );

  SpecialOfferAuthorityContext? get specialOfferAuthorityContext =>
      SpecialOfferAuthorityContext.maybeFromTarget(target);

  String? get courseSlug => _optionalString(
    _field(target, 'course_slug', 'courseSlug'),
    'celestial_event.action.target.course_slug',
  );

  String? get classroomId => _optionalString(
    _field(target, 'classroom_id', 'classroomId'),
    'celestial_event.action.target.classroom_id',
  );

  String? get route => _optionalString(
    _field(target, 'route', 'route'),
    'celestial_event.action.target.route',
  );

  String? get canonicalClassroomId {
    if (type != 'open_live_event') return null;
    final id = classroomId?.trim();
    final targetRoute = route?.trim();
    if (id == null || id.isEmpty || targetRoute == null) return null;
    return targetRoute == RoutePath.classroomWithId(id) ? id : null;
  }

  String? get invitedLessonId => _optionalString(
    target['invited_lesson_id'],
    'celestial_event.action.target.invited_lesson_id',
  );

  @override
  List<Object?> get props => [
    type,
    enabled,
    labelTextId,
    label,
    target.toString(),
  ];
}

class HomeEntryViewRepository {
  HomeEntryViewRepository(this._client);

  final ApiClient _client;

  Future<HomeEntryViewPayload> fetchHomeEntryView() async {
    final traceEnabled = HomeEntryViewStartupTrace.enabled;
    final requestId = traceEnabled
        ? HomeEntryViewStartupTrace.reserveRequestId()
        : null;
    if (traceEnabled) {
      HomeEntryViewStartupTrace.httpRequestStarted(requestId: requestId);
    }
    final startedAt = traceEnabled ? DateTime.now() : null;
    final phaseRecorder = ApiPhaseRecorder();
    final response = await _client.raw.get<Object?>(
      '/home/entry-view',
      options: Options(
        extra: <String, dynamic>{ApiPhaseRecorder.extraKey: phaseRecorder},
        headers: requestId == null
            ? null
            : <String, Object?>{
                AveliObservability.requestIdHeader: requestId,
              },
      ),
    );
    phaseRecorder.markAwaitReturned();
    if (traceEnabled && startedAt != null) {
      final responseRequestId =
          response.headers.value(AveliObservability.requestIdHeader) ??
          requestId;
      HomeEntryViewStartupTrace.httpResponseReceived(
        requestId: responseRequestId,
        statusCode: response.statusCode,
        clientElapsedMs: DateTime.now().difference(startedAt).inMilliseconds,
        backendDurationMs: double.tryParse(
          response.headers.value(AveliObservability.backendDurationHeader) ??
              '',
        ),
        clientPhaseSplit: phaseRecorder.toPhases().toEventFields(),
      );
    }
    return HomeEntryViewPayload.fromJson(
      _requiredMap(response.data, 'home_entry_view'),
    );
  }
}

void _rejectHomeClassroomInternals(Map<String, dynamic> json) {
  const forbiddenKeys = <String>{
    'teacher_board',
    'next_gathering',
    'conversation',
    'course_material',
    'live_state',
    'replay',
    'authorized_courses',
    'messages',
    'materials',
    'provider',
    'livekit',
  };
  final present = forbiddenKeys.where(json.containsKey).toList(growable: false);
  if (present.isNotEmpty) {
    throw StateError('Home Classroom entry contains Classroom internals');
  }
}

List<Map<String, dynamic>> _requiredList(Object? value, String fieldName) {
  if (value is List) {
    return value
        .map((item) => _requiredMap(item, fieldName))
        .toList(growable: false);
  }
  throw StateError('Invalid $fieldName payload');
}

Map<String, dynamic> _requiredMap(Object? value, String fieldName) {
  if (value is Map<String, dynamic>) {
    return value;
  }
  if (value is Map) {
    return Map<String, dynamic>.from(value);
  }
  throw StateError('Invalid $fieldName payload');
}

String _requiredString(Object? value, String fieldName) {
  if (value is String && value.isNotEmpty) {
    return value;
  }
  throw StateError('Invalid $fieldName payload');
}

String? _optionalString(Object? value, String fieldName) {
  if (value == null) {
    return null;
  }
  if (value is String) {
    return value;
  }
  throw StateError('Invalid $fieldName payload');
}

int _requiredInt(Object? value, String fieldName) {
  if (value is int) {
    return value;
  }
  throw StateError('Invalid $fieldName payload');
}

double _requiredDouble(Object? value, String fieldName) {
  if (value is num) {
    return value.toDouble();
  }
  throw StateError('Invalid $fieldName payload');
}

bool _requiredBool(Object? value, String fieldName) {
  if (value is bool) {
    return value;
  }
  throw StateError('Invalid $fieldName payload');
}

bool? _optionalBool(Object? value, String fieldName) {
  if (value == null) {
    return null;
  }
  if (value is bool) {
    return value;
  }
  throw StateError('Invalid $fieldName payload');
}

DateTime? _optionalDateTime(Object? value, String fieldName) {
  if (value == null) {
    return null;
  }
  if (value is String) {
    return DateTime.parse(value);
  }
  throw StateError('Invalid $fieldName payload');
}

DateTime _requiredDateTime(Object? value, String fieldName) {
  final parsed = _optionalDateTime(value, fieldName);
  if (parsed != null) {
    return parsed;
  }
  throw StateError('Invalid $fieldName payload');
}

Map<String, dynamic>? _optionalMap(Object? value, String fieldName) {
  if (value == null) {
    return null;
  }
  return _requiredMap(value, fieldName);
}

Object? _field(Map<String, dynamic> json, String snakeCase, String camelCase) {
  if (json.containsKey(snakeCase)) {
    return json[snakeCase];
  }
  return json[camelCase];
}
