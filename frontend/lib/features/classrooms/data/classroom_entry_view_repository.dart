import 'package:aveli/features/classrooms/data/classroom_invitation.dart';
import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:equatable/equatable.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/features/classrooms/data/classroom_lesson_end_state.dart';
import 'package:aveli/features/classrooms/data/classroom_live_waiting_state.dart';

class ClassroomEntryViewRepository {
  ClassroomEntryViewRepository(this._client, {ClassroomInvitation? invitation}) : _invitation = invitation;

  final ClassroomInvitation? _invitation;

  final ApiClient _client;

  Future<ClassroomEntryViewPayload> fetchEntryView(String classroomId) async {
    final response = await _client.raw.get<Object?>(
      _invitation.endpoint(classroomId, 'entry-view', 'entry-view'),
    );
    final view = ClassroomEntryViewPayload.fromJson(_requiredMap(response.data, 'classroom_entry_view'));
    if (_invitation.lessonFor(classroomId) != null && view.classroomId != classroomId) {
      throw StateError('Invitation belongs to a different classroom');
    }
    return view;
  }

  Future<ClassroomLiveStateProjection> fetchLiveState(
    String classroomId,
  ) async {
    try {
      final response = await _client.raw.get<Object?>(
        _invitation.endpoint(classroomId, 'live-state', 'live-state'),
      );
      return ClassroomLiveStateProjection.fromJson(
        _requiredMap(response.data, 'classroom_live_state'),
      );
    } on DioException catch (error) {
      final statusCode = error.response?.statusCode;
      if (statusCode == 401 || statusCode == 403 || statusCode == 404) {
        throw ClassroomStateDeliveryAccessDenied(statusCode: statusCode);
      }
      rethrow;
    }
  }

  Future<Uint8List> fetchBackendBytes(String endpoint) {
    return _client.getBytes(endpoint);
  }

  Future<ClassroomReplay> fetchReplayProjection(String classroomId) async {
    final encoded = Uri.encodeComponent(classroomId.trim());
    final response = await _client.raw.get<Object?>('/classrooms/$encoded/replay');
    return ClassroomReplay.fromJson(
      _requiredMap(response.data, 'replay'),
    );
  }

  Uri replayPlaybackUri({required String endpoint, required String token}) {
    return replayPlaybackUriFor(
      base: _client.resolveUri(endpoint),
      token: token,
    );
  }

  Future<ClassroomConversationProjection> fetchConversation(
    String classroomId,
  ) async {
    final encoded = Uri.encodeComponent(classroomId.trim());
    final response = await _client.raw.get<Object?>(
      '/classrooms/$encoded/conversation',
    );
    return ClassroomConversationProjection.fromJson(
      _requiredMap(response.data, 'conversation'),
    );
  }

  Future<ClassroomConversationProjection> postConversationMessage(
    String classroomId, {
    required String messageBody,
  }) async {
    final normalized = messageBody.trim();
    if (normalized.isEmpty) {
      throw StateError('Conversation message body is required');
    }
    final encoded = Uri.encodeComponent(classroomId.trim());
    final response = await _client.raw.post<Object?>(
      '/classrooms/$encoded/conversation/messages',
      data: {'message_body': normalized},
    );
    final payload = _requiredMap(response.data, 'conversation_message');
    return ClassroomConversationProjection.fromJson(
      _requiredMap(payload['conversation'], 'conversation'),
    );
  }

  Future<ClassroomConversationProjection> markConversationRead(
    String classroomId,
  ) async {
    final encoded = Uri.encodeComponent(classroomId.trim());
    final response = await _client.raw.post<Object?>(
      '/classrooms/$encoded/conversation/read-state',
      data: const <String, Object?>{},
    );
    final payload = _requiredMap(response.data, 'conversation_read_state');
    return ClassroomConversationProjection.fromJson(
      _requiredMap(payload['conversation'], 'conversation'),
    );
  }
}

class ClassroomEntryViewPayload extends Equatable {
  const ClassroomEntryViewPayload({
    required this.classroomId,
    required this.courseGroupId,
    required this.classroomIdentity,
    required this.authorizedCourses,
    required this.teacherBoard,
    required this.nextGathering,
    required this.conversation,
    required this.liveConversationAuthoring,
    required this.liveConversationModeration,
    required this.courseMaterial,
    required this.liveState,
    this.lessonEndState = ClassroomLessonEndState.inactive,
    this.liveWaitingState = ClassroomLiveWaitingState.inactive,
    this.livePreliveWindow = ClassroomLivePreliveWindow.inactive,
    this.gatheringCountdown = ClassroomGatheringCountdown.none,
    required this.timelyArea,
    this.roomOccupancy,
    required this.waitingRoom,
    required this.recording,
    required this.replay,
    this.joinPresence,
    this.cta = const ClassroomEntryCta.unavailable(),
  });

  factory ClassroomEntryViewPayload.fromJson(Map<String, dynamic> json) {
    _rejectProviderLeakage(json);
    final liveState = ClassroomLiveState.fromJson(
      _requiredMap(json['live_state'], 'live_state'),
    );
    final joinPresence = json['join_presence'] == null
        ? null
        : ClassroomJoinPresence.fromJson(
            _requiredMap(json['join_presence'], 'join_presence'),
          );
    final cta = ClassroomEntryCta.fromJson(
      json['cta'] == null
          ? const <String, Object?>{
              'type': 'unavailable',
              'enabled': false,
              'reason_code': 'join_unavailable',
              'action': null,
            }
          : _requiredMap(json['cta'], 'cta'),
    );
    if (cta.canJoin &&
        (joinPresence == null ||
            cta.gatheringId != joinPresence.gatheringId ||
            liveState.gatheringId != joinPresence.gatheringId)) {
      throw StateError('Classroom Join identity is not canonical');
    }
    if (!cta.canJoin && joinPresence != null) {
      throw StateError('Classroom Join Presence contradicts unavailable Join');
    }
    return ClassroomEntryViewPayload(
      classroomId: _requiredString(json['classroom_id'], 'classroom_id'),
      courseGroupId: _requiredString(
        json['course_group_id'],
        'course_group_id',
      ),
      classroomIdentity: ClassroomIdentity.fromJson(
        _requiredMap(json['classroom_identity'], 'classroom_identity'),
      ),
      authorizedCourses: _requiredList(
        json['authorized_courses'],
        'authorized_courses',
      ).map(ClassroomAuthorizedCourse.fromJson).toList(growable: false),
      teacherBoard: ClassroomTeacherBoard.fromJson(
        _requiredMap(json['teacher_board'], 'teacher_board'),
      ),
      nextGathering: ClassroomNextGathering.fromJson(
        _requiredMap(json['next_gathering'], 'next_gathering'),
      ),
      conversation: ClassroomConversationSummary.fromJson(
        _requiredMap(json['conversation'], 'conversation'),
      ),
      liveConversationAuthoring: ClassroomLiveConversationAuthoring.fromJson(
        _requiredMap(
          json['live_conversation_authoring'],
          'live_conversation_authoring',
        ),
      ),
      liveConversationModeration: ClassroomLiveConversationModeration.fromJson(
        _requiredMap(
          json['live_conversation_moderation'],
          'live_conversation_moderation',
        ),
      ),
      courseMaterial: ClassroomCourseMaterial.fromJson(
        _requiredMap(json['course_material'], 'course_material'),
      ),
      liveState: liveState,
      lessonEndState: json['lesson_end_state'] == null
          ? ClassroomLessonEndState.inactive
          : ClassroomLessonEndState.fromJson(
              _requiredMap(json['lesson_end_state'], 'lesson_end_state'),
            ),
      liveWaitingState: json['live_waiting_state'] == null
          ? ClassroomLiveWaitingState.inactive
          : ClassroomLiveWaitingState.fromJson(
              _requiredMap(json['live_waiting_state'], 'live_waiting_state'),
            ),
      livePreliveWindow: json['live_prelive_window'] == null
          ? ClassroomLivePreliveWindow.inactive
          : ClassroomLivePreliveWindow.fromJson(
              _requiredMap(json['live_prelive_window'], 'live_prelive_window'),
            ),
      gatheringCountdown: json['gathering_countdown'] == null
          ? ClassroomGatheringCountdown.none
          : ClassroomGatheringCountdown.fromJson(
              _requiredMap(json['gathering_countdown'], 'gathering_countdown'),
            ),
      timelyArea: ClassroomTimelyArea.fromJson(
        _requiredMap(json['timely_area'], 'timely_area'),
      ),
      roomOccupancy: json['room_occupancy'] == null
          ? null
          : ClassroomRoomOccupancy.fromJson(
              _requiredMap(json['room_occupancy'], 'room_occupancy'),
            ),
      waitingRoom: ClassroomWaitingRoom.fromJson(
        _requiredMap(json['waiting_room'], 'waiting_room'),
      ),
      recording: ClassroomRecording.fromJson(
        json['recording'] == null
            ? const <String, Object?>{
                'state': 'unavailable',
                'visibility': 'visible',
                'reason_code': 'classroom.recording.unavailable',
              }
            : _requiredMap(json['recording'], 'recording'),
      ),
      replay: ClassroomReplay.fromJson(_requiredMap(json['replay'], 'replay')),
      joinPresence: joinPresence,
      cta: cta,
    );
  }

  final String classroomId;
  final String courseGroupId;
  final ClassroomIdentity classroomIdentity;
  final List<ClassroomAuthorizedCourse> authorizedCourses;
  final ClassroomTeacherBoard teacherBoard;
  final ClassroomNextGathering nextGathering;
  final ClassroomConversationSummary conversation;
  final ClassroomLiveConversationAuthoring liveConversationAuthoring;
  final ClassroomLiveConversationModeration liveConversationModeration;
  final ClassroomCourseMaterial courseMaterial;
  final ClassroomLiveState liveState;
  final ClassroomLessonEndState lessonEndState;
  final ClassroomLiveWaitingState liveWaitingState;
  final ClassroomLivePreliveWindow livePreliveWindow;
  final ClassroomGatheringCountdown gatheringCountdown;
  final ClassroomTimelyArea timelyArea;

  final ClassroomRoomOccupancy? roomOccupancy;
  final ClassroomWaitingRoom waitingRoom;
  final ClassroomRecording recording;
  final ClassroomReplay replay;
  final ClassroomJoinPresence? joinPresence;
  final ClassroomEntryCta cta;

  bool get canJoinLive => joinPresence != null && cta.canJoin;

  @override
  List<Object?> get props => [
    classroomId,
    courseGroupId,
    classroomIdentity,
    authorizedCourses,
    teacherBoard,
    nextGathering,
    conversation,
    liveConversationAuthoring,
    liveConversationModeration,
    courseMaterial,
    liveState,
    lessonEndState,
    liveWaitingState,
    livePreliveWindow,
    gatheringCountdown,
    timelyArea,
    roomOccupancy,
    waitingRoom,
    recording,
    replay,
    joinPresence,
    cta,
  ];
}

class ClassroomJoinPresence extends Equatable {
  const ClassroomJoinPresence({
    required this.joinPresenceId,
    required this.gatheringId,
    required this.styleToken,
    required this.semanticColor,
  });

  factory ClassroomJoinPresence.fromJson(Map<String, dynamic> json) {
    final joinPresenceId = _requiredString(
      json['join_presence_id'],
      'join_presence.join_presence_id',
    );
    final gatheringId = _requiredString(
      json['gathering_id'],
      'join_presence.gathering_id',
    );
    final styleToken = _requiredString(
      json['style_token'],
      'join_presence.style_token',
    );
    final semanticColor = _requiredString(
      json['semantic_color'],
      'join_presence.semantic_color',
    );
    if (joinPresenceId != 'join_presence:$gatheringId' ||
        styleToken != 'constellation.blue' ||
        semanticColor != 'blue') {
      throw StateError('Classroom Join Presence identity is not canonical');
    }
    return ClassroomJoinPresence(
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

class ClassroomEntryCta extends Equatable {
  const ClassroomEntryCta({
    required this.type,
    required this.enabled,
    required this.reasonCode,
    required this.gatheringId,
  });

  const ClassroomEntryCta.unavailable()
    : type = 'unavailable',
      enabled = false,
      reasonCode = 'join_unavailable',
      gatheringId = null;

  factory ClassroomEntryCta.fromJson(Map<String, dynamic> json) {
    final action = json['action'] == null
        ? null
        : _requiredMap(json['action'], 'cta.action');
    final actionType = action == null
        ? null
        : _requiredString(action['type'], 'cta.action.type');
    final gatheringId = action == null
        ? null
        : _requiredString(action['gathering_id'], 'cta.action.gathering_id');
    final cta = ClassroomEntryCta(
      type: _requiredString(json['type'], 'cta.type'),
      enabled: _requiredBool(json['enabled'], 'cta.enabled'),
      reasonCode: _requiredString(json['reason_code'], 'cta.reason_code'),
      gatheringId: gatheringId,
    );
    if (cta.canJoin && actionType != 'join_live') {
      throw StateError('Classroom Join CTA action is not canonical');
    }
    if (!cta.canJoin && action != null) {
      throw StateError('Unavailable Classroom Join CTA exposes an action');
    }
    return cta;
  }

  final String type;
  final bool enabled;
  final String reasonCode;
  final String? gatheringId;

  bool get canJoin =>
      type == 'join_live' &&
      enabled &&
      reasonCode == 'join_available' &&
      gatheringId != null;

  @override
  List<Object?> get props => [type, enabled, reasonCode, gatheringId];
}

class ClassroomIdentity extends Equatable {
  const ClassroomIdentity({required this.courseFamilyName});

  factory ClassroomIdentity.fromJson(Map<String, dynamic> json) {
    return ClassroomIdentity(
      courseFamilyName: _requiredString(
        json['course_family_name'],
        'classroom_identity.course_family_name',
      ),
    );
  }

  final String courseFamilyName;

  @override
  List<Object?> get props => [courseFamilyName];
}

class ClassroomAuthorizedCourse extends Equatable {
  const ClassroomAuthorizedCourse({
    required this.courseId,
    required this.slug,
    required this.title,
    required this.groupPosition,
    required this.progressionLabel,
    required this.entry,
    required this.accessSource,
  });

  factory ClassroomAuthorizedCourse.fromJson(Map<String, dynamic> json) {
    return ClassroomAuthorizedCourse(
      courseId: _requiredString(
        json['course_id'],
        'authorized_course.course_id',
      ),
      slug: _requiredString(json['slug'], 'authorized_course.slug'),
      title: _requiredString(json['title'], 'authorized_course.title'),
      groupPosition: _requiredInt(
        json['group_position'],
        'authorized_course.group_position',
      ),
      progressionLabel: _requiredString(
        json['progression_label'],
        'authorized_course.progression_label',
      ),
      entry: ClassroomAuthorizedCourseEntry.fromJson(
        _requiredMap(json['entry'], 'authorized_course.entry'),
      ),
      accessSource: _requiredString(
        json['access_source'],
        'authorized_course.access_source',
      ),
    );
  }

  final String courseId;
  final String slug;
  final String title;
  final int groupPosition;
  final String progressionLabel;
  final ClassroomAuthorizedCourseEntry entry;
  final String accessSource;

  @override
  List<Object?> get props => [
    courseId,
    slug,
    title,
    groupPosition,
    progressionLabel,
    entry,
    accessSource,
  ];
}

class ClassroomAuthorizedCourseEntry extends Equatable {
  const ClassroomAuthorizedCourseEntry({
    required this.cover,
    required this.lessonTitle,
    required this.lessonLabel,
    required this.cta,
  });

  factory ClassroomAuthorizedCourseEntry.fromJson(Map<String, dynamic> json) {
    return ClassroomAuthorizedCourseEntry(
      cover: json['cover'] == null
          ? null
          : ClassroomAuthorizedCourseEntryCover.fromJson(
              _requiredMap(json['cover'], 'authorized_course.entry.cover'),
            ),
      lessonTitle: _requiredString(
        json['lesson_title'],
        'authorized_course.entry.lesson_title',
      ),
      lessonLabel: _requiredString(
        json['lesson_label'],
        'authorized_course.entry.lesson_label',
      ),
      cta: ClassroomAuthorizedCourseEntryCta.fromJson(
        _requiredMap(json['cta'], 'authorized_course.entry.cta'),
      ),
    );
  }

  final ClassroomAuthorizedCourseEntryCover? cover;
  final String lessonTitle;
  final String lessonLabel;
  final ClassroomAuthorizedCourseEntryCta cta;

  @override
  List<Object?> get props => [cover, lessonTitle, lessonLabel, cta];
}

class ClassroomAuthorizedCourseEntryCover extends Equatable {
  const ClassroomAuthorizedCourseEntryCover({required this.url, this.alt});

  factory ClassroomAuthorizedCourseEntryCover.fromJson(
    Map<String, dynamic> json,
  ) {
    return ClassroomAuthorizedCourseEntryCover(
      url: _requiredString(json['url'], 'authorized_course.entry.cover.url'),
      alt: _optionalString(json['alt'], 'authorized_course.entry.cover.alt'),
    );
  }

  final String url;
  final String? alt;

  @override
  List<Object?> get props => [url, alt];
}

class ClassroomAuthorizedCourseEntryCta extends Equatable {
  const ClassroomAuthorizedCourseEntryCta({
    required this.type,
    required this.label,
    required this.enabled,
    required this.reasonCode,
    required this.reasonText,
    required this.action,
  });

  factory ClassroomAuthorizedCourseEntryCta.fromJson(
    Map<String, dynamic> json,
  ) {
    return ClassroomAuthorizedCourseEntryCta(
      type: _requiredString(json['type'], 'authorized_course.entry.cta.type'),
      label: _requiredString(
        json['label'],
        'authorized_course.entry.cta.label',
      ),
      enabled: _requiredBool(
        json['enabled'],
        'authorized_course.entry.cta.enabled',
      ),
      reasonCode: _optionalString(
        json['reason_code'],
        'authorized_course.entry.cta.reason_code',
      ),
      reasonText: _optionalString(
        json['reason_text'],
        'authorized_course.entry.cta.reason_text',
      ),
      action: ClassroomAuthorizedCourseEntryCtaAction.fromJson(
        _requiredMap(json['action'], 'authorized_course.entry.cta.action'),
      ),
    );
  }

  final String type;
  final String label;
  final bool enabled;
  final String? reasonCode;
  final String? reasonText;
  final ClassroomAuthorizedCourseEntryCtaAction action;

  @override
  List<Object?> get props => [
    type,
    label,
    enabled,
    reasonCode,
    reasonText,
    action,
  ];
}

class ClassroomAuthorizedCourseEntryCtaAction extends Equatable {
  const ClassroomAuthorizedCourseEntryCtaAction({
    required this.type,
    required this.route,
    required this.courseId,
    required this.courseSlug,
  });

  factory ClassroomAuthorizedCourseEntryCtaAction.fromJson(
    Map<String, dynamic> json,
  ) {
    return ClassroomAuthorizedCourseEntryCtaAction(
      type: _requiredString(
        json['type'],
        'authorized_course.entry.cta.action.type',
      ),
      route: _requiredString(
        json['route'],
        'authorized_course.entry.cta.action.route',
      ),
      courseId: _requiredString(
        json['course_id'],
        'authorized_course.entry.cta.action.course_id',
      ),
      courseSlug: _requiredString(
        json['course_slug'],
        'authorized_course.entry.cta.action.course_slug',
      ),
    );
  }

  final String type;
  final String route;
  final String courseId;
  final String courseSlug;

  @override
  List<Object?> get props => [type, route, courseId, courseSlug];
}

class ClassroomTeacherBoard extends Equatable {
  const ClassroomTeacherBoard({
    required this.state,
    required this.visibility,
    required this.reasonCode,
    required this.message,
    required this.effectiveVersion,
    required this.publishedAt,
    this.teacher,
  });

  factory ClassroomTeacherBoard.fromJson(Map<String, dynamic> json) {
    return ClassroomTeacherBoard(
      state: _requiredString(json['state'], 'teacher_board.state'),
      visibility: _requiredString(
        json['visibility'],
        'teacher_board.visibility',
      ),
      reasonCode: _requiredString(
        json['reason_code'],
        'teacher_board.reason_code',
      ),
      message: _optionalString(json['message'], 'teacher_board.message'),
      effectiveVersion: _optionalInt(
        json['effective_version'],
        'teacher_board.effective_version',
      ),
      publishedAt: _optionalString(
        json['published_at'],
        'teacher_board.published_at',
      ),
      teacher: json['teacher'] == null
          ? null
          : ClassroomTeacherBoardTeacher.fromJson(
              _requiredMap(json['teacher'], 'teacher_board.teacher'),
            ),
    );
  }

  final String state;
  final String visibility;
  final String reasonCode;
  final String? message;
  final int? effectiveVersion;
  final String? publishedAt;
  final ClassroomTeacherBoardTeacher? teacher;

  @override
  List<Object?> get props => [
    state,
    visibility,
    reasonCode,
    message,
    effectiveVersion,
    publishedAt,
    teacher,
  ];
}

class ClassroomTeacherBoardTeacher extends Equatable {
  const ClassroomTeacherBoardTeacher({
    required this.id,
    required this.displayName,
    this.avatar,
  });

  factory ClassroomTeacherBoardTeacher.fromJson(Map<String, dynamic> json) {
    return ClassroomTeacherBoardTeacher(
      id: _requiredString(json['id'], 'teacher_board.teacher.id'),
      displayName: _requiredString(
        json['display_name'],
        'teacher_board.teacher.display_name',
      ),
      avatar: json['avatar'] == null
          ? null
          : ClassroomTeacherBoardAvatar.fromJson(
              _requiredMap(json['avatar'], 'teacher_board.teacher.avatar'),
            ),
    );
  }

  final String id;
  final String displayName;
  final ClassroomTeacherBoardAvatar? avatar;

  @override
  List<Object?> get props => [id, displayName, avatar];
}

class ClassroomTeacherBoardAvatar extends Equatable {
  const ClassroomTeacherBoardAvatar({required this.url});

  factory ClassroomTeacherBoardAvatar.fromJson(Map<String, dynamic> json) {
    return ClassroomTeacherBoardAvatar(
      url: _requiredString(json['url'], 'teacher_board.teacher.avatar.url'),
    );
  }

  final String url;

  @override
  List<Object?> get props => [url];
}

class ClassroomNextGathering extends Equatable {
  const ClassroomNextGathering({
    required this.state,
    this.allRegisteredAccounts = false,
    this.gatheringId,
    this.title,
    this.description,
    required this.startsAt,
    required this.endsAt,
  });

  factory ClassroomNextGathering.fromJson(Map<String, dynamic> json) {
    return ClassroomNextGathering(
      allRegisteredAccounts: json['all_registered_accounts'] == true,
      state: _requiredString(json['state'], 'next_gathering.state'),
      gatheringId: _optionalString(
        json['gathering_id'],
        'next_gathering.gathering_id',
      ),
      title: _optionalString(json['title'], 'next_gathering.title'),
      description: _optionalString(
        json['description'],
        'next_gathering.description',
      ),
      startsAt: _optionalString(json['starts_at'], 'next_gathering.starts_at'),
      endsAt: _optionalString(json['ends_at'], 'next_gathering.ends_at'),
    );
  }

  final bool allRegisteredAccounts;
  final String state;
  final String? gatheringId;
  final String? title;
  final String? description;
  final String? startsAt;
  final String? endsAt;

  @override
  List<Object?> get props => [
    state,
    allRegisteredAccounts,
    gatheringId,
    title,
    description,
    startsAt,
    endsAt,
  ];
}

class ClassroomConversationSummary extends Equatable {
  const ClassroomConversationSummary({
    required this.state,
    required this.unreadCount,
    required this.pinnedCount,
  });

  factory ClassroomConversationSummary.fromJson(Map<String, dynamic> json) {
    return ClassroomConversationSummary(
      state: _requiredString(json['state'], 'conversation.state'),
      unreadCount: _requiredInt(
        json['unread_count'],
        'conversation.unread_count',
      ),
      pinnedCount: _requiredInt(
        json['pinned_count'],
        'conversation.pinned_count',
      ),
    );
  }

  final String state;
  final int unreadCount;
  final int pinnedCount;

  @override
  List<Object?> get props => [state, unreadCount, pinnedCount];
}

class ClassroomLiveConversationAuthoring extends Equatable {
  const ClassroomLiveConversationAuthoring({
    required this.state,
    required this.reasonCode,
    required this.authoritySource,
    this.message,
  });

  factory ClassroomLiveConversationAuthoring.fromJson(
    Map<String, dynamic> json,
  ) {
    final state = _requiredString(
      json['state'],
      'live_conversation_authoring.state',
    );
    final message = _optionalString(
      json['message'],
      'live_conversation_authoring.message',
    );
    if (state == 'read_only' && (message == null || message.trim().isEmpty)) {
      throw StateError('Classroom authoring denial carries no honest message');
    }
    return ClassroomLiveConversationAuthoring(
      state: state,
      reasonCode: _requiredString(
        json['reason_code'],
        'live_conversation_authoring.reason_code',
      ),
      authoritySource: _requiredString(
        json['authority_source'],
        'live_conversation_authoring.authority_source',
      ),
      message: message,
    );
  }

  final String state;
  final String reasonCode;
  final String authoritySource;
  final String? message;

  bool get isAvailable => state == 'available';

  @override
  List<Object?> get props => [state, reasonCode, authoritySource, message];
}

class ClassroomLiveConversationModeration extends Equatable {
  const ClassroomLiveConversationModeration({
    required this.state,
    required this.reasonCode,
    required this.authoritySource,
  });

  factory ClassroomLiveConversationModeration.fromJson(
    Map<String, dynamic> json,
  ) {
    return ClassroomLiveConversationModeration(
      state: _requiredString(
        json['state'],
        'live_conversation_moderation.state',
      ),
      reasonCode: _requiredString(
        json['reason_code'],
        'live_conversation_moderation.reason_code',
      ),
      authoritySource: _requiredString(
        json['authority_source'],
        'live_conversation_moderation.authority_source',
      ),
    );
  }

  final String state;
  final String reasonCode;
  final String authoritySource;

  bool get isAvailable => state == 'available';

  @override
  List<Object?> get props => [state, reasonCode, authoritySource];
}

class ClassroomConversationProjection extends Equatable {
  const ClassroomConversationProjection({
    required this.summary,
    required this.messages,
    required this.pinnedMessages,
  });

  factory ClassroomConversationProjection.fromJson(Map<String, dynamic> json) {
    return ClassroomConversationProjection(
      summary: ClassroomConversationProjectionSummary.fromJson(
        _requiredMap(json['summary'], 'conversation.summary'),
      ),
      messages: _requiredList(
        json['messages'],
        'conversation.messages',
      ).map(ClassroomConversationMessage.fromJson).toList(growable: false),
      pinnedMessages: _requiredList(
        json['pinned_messages'],
        'conversation.pinned_messages',
      ).map(ClassroomConversationMessage.fromJson).toList(growable: false),
    );
  }

  final ClassroomConversationProjectionSummary summary;
  final List<ClassroomConversationMessage> messages;
  final List<ClassroomConversationMessage> pinnedMessages;

  @override
  List<Object?> get props => [summary, messages, pinnedMessages];
}

class ClassroomConversationProjectionSummary extends Equatable {
  const ClassroomConversationProjectionSummary({
    required this.state,
    required this.visibility,
    required this.reasonCode,
    required this.conversationId,
    required this.rootThreadId,
    required this.lifecycleStatus,
    required this.unreadCount,
    required this.latestMessageSequence,
    required this.pinnedCount,
  });

  factory ClassroomConversationProjectionSummary.fromJson(
    Map<String, dynamic> json,
  ) {
    return ClassroomConversationProjectionSummary(
      state: _requiredString(json['state'], 'conversation.summary.state'),
      visibility: _requiredString(
        json['visibility'],
        'conversation.summary.visibility',
      ),
      reasonCode: _requiredString(
        json['reason_code'],
        'conversation.summary.reason_code',
      ),
      conversationId: _requiredString(
        json['conversation_id'],
        'conversation.summary.conversation_id',
      ),
      rootThreadId: _requiredString(
        json['root_thread_id'],
        'conversation.summary.root_thread_id',
      ),
      lifecycleStatus: _requiredString(
        json['lifecycle_status'],
        'conversation.summary.lifecycle_status',
      ),
      unreadCount: _requiredInt(
        json['unread_count'],
        'conversation.summary.unread_count',
      ),
      latestMessageSequence: _optionalInt(
        json['latest_message_sequence'],
        'conversation.summary.latest_message_sequence',
      ),
      pinnedCount: _requiredInt(
        json['pinned_count'],
        'conversation.summary.pinned_count',
      ),
    );
  }

  final String state;
  final String visibility;
  final String reasonCode;
  final String conversationId;
  final String rootThreadId;
  final String lifecycleStatus;
  final int unreadCount;
  final int? latestMessageSequence;
  final int pinnedCount;

  @override
  List<Object?> get props => [
    state,
    visibility,
    reasonCode,
    conversationId,
    rootThreadId,
    lifecycleStatus,
    unreadCount,
    latestMessageSequence,
    pinnedCount,
  ];
}

class ClassroomConversationMessage extends Equatable {
  const ClassroomConversationMessage({
    required this.messageId,
    required this.threadId,
    required this.messageSequence,
    required this.authorSubjectId,
    required this.authorState,
    required this.lifecycleStatus,
    required this.visibility,
    required this.messageBody,
    required this.pinned,
    required this.createdAt,
    required this.updatedAt,
    this.authorDisplayName,
    this.authorAvatarUrl,
  });

  factory ClassroomConversationMessage.fromJson(Map<String, dynamic> json) {
    String? authorDisplayName;
    String? authorAvatarUrl;
    final authorDisplay = json['author_display'];
    if (authorDisplay is Map) {
      final name = authorDisplay['display_name'];
      if (name is String && name.trim().isNotEmpty) {
        authorDisplayName = name;
        final avatarUrl = authorDisplay['avatar_url'];
        if (avatarUrl is String && avatarUrl.isNotEmpty) {
          authorAvatarUrl = avatarUrl;
        }
      }
    }
    return ClassroomConversationMessage(
      messageId: _requiredString(json['message_id'], 'conversation.message_id'),
      threadId: _requiredString(json['thread_id'], 'conversation.thread_id'),
      messageSequence: _requiredInt(
        json['message_sequence'],
        'conversation.message_sequence',
      ),
      authorSubjectId: _optionalString(
        json['author_subject_id'],
        'conversation.author_subject_id',
      ),
      authorState: _requiredString(
        json['author_state'],
        'conversation.author_state',
      ),
      lifecycleStatus: _requiredString(
        json['lifecycle_status'],
        'conversation.lifecycle_status',
      ),
      visibility: _requiredString(
        json['visibility'],
        'conversation.visibility',
      ),
      messageBody: _optionalString(
        json['message_body'],
        'conversation.message_body',
      ),
      pinned: _requiredBool(json['pinned'], 'conversation.pinned'),
      createdAt: _requiredString(json['created_at'], 'conversation.created_at'),
      updatedAt: _requiredString(json['updated_at'], 'conversation.updated_at'),
      authorDisplayName: authorDisplayName,
      authorAvatarUrl: authorAvatarUrl,
    );
  }

  final String messageId;
  final String threadId;
  final int messageSequence;
  final String? authorSubjectId;
  final String authorState;
  final String lifecycleStatus;
  final String visibility;
  final String? messageBody;
  final bool pinned;
  final String createdAt;
  final String updatedAt;

  final String? authorDisplayName;
  final String? authorAvatarUrl;

  @override
  List<Object?> get props => [
    messageId,
    threadId,
    messageSequence,
    authorSubjectId,
    authorState,
    lifecycleStatus,
    visibility,
    messageBody,
    pinned,
    createdAt,
    updatedAt,
    authorDisplayName,
    authorAvatarUrl,
  ];
}

class ClassroomCourseMaterial extends Equatable {
  const ClassroomCourseMaterial({
    required this.state,
    required this.visibility,
    required this.reasonCode,
    required this.items,
    required this.unreadCount,
  });

  factory ClassroomCourseMaterial.fromJson(Map<String, dynamic> json) {
    return ClassroomCourseMaterial(
      state: _requiredString(json['state'], 'course_material.state'),
      visibility: _requiredString(
        json['visibility'],
        'course_material.visibility',
      ),
      reasonCode: _requiredString(
        json['reason_code'],
        'course_material.reason_code',
      ),
      items: _requiredList(
        json['items'],
        'course_material.items',
      ).map(ClassroomCourseMaterialItem.fromJson).toList(growable: false),
      unreadCount: _requiredInt(
        json['unread_count'],
        'course_material.unread_count',
      ),
    );
  }

  final String state;
  final String visibility;
  final String reasonCode;
  final List<ClassroomCourseMaterialItem> items;
  final int unreadCount;

  @override
  List<Object?> get props => [
    state,
    visibility,
    reasonCode,
    items,
    unreadCount,
  ];
}

class ClassroomCourseMaterialItem extends Equatable {
  const ClassroomCourseMaterialItem({
    required this.materialId,
    required this.versionId,
    required this.title,
    required this.description,
    required this.groupLabel,
    required this.displayOrder,
    required this.mediaType,
    required this.downloadEndpoint,
    required this.unread,
    required this.effectiveVersion,
    required this.publishedAt,
  });

  factory ClassroomCourseMaterialItem.fromJson(Map<String, dynamic> json) {
    return ClassroomCourseMaterialItem(
      materialId: _requiredString(json['material_id'], 'material_id'),
      versionId: _requiredString(json['version_id'], 'material.version_id'),
      title: _requiredString(json['title'], 'material.title'),
      description: _optionalString(json['description'], 'material.description'),
      groupLabel: _optionalString(json['group_label'], 'material.group_label'),
      displayOrder: _requiredInt(
        json['display_order'],
        'material.display_order',
      ),
      mediaType: _requiredString(json['media_type'], 'material.media_type'),
      downloadEndpoint: _requiredRelativeEndpoint(
        json['download_endpoint'],
        'material.download_endpoint',
      ),
      unread: _requiredBool(json['unread'], 'material.unread'),
      effectiveVersion: _requiredInt(
        json['effective_version'],
        'material.effective_version',
      ),
      publishedAt: _requiredString(
        json['published_at'],
        'material.published_at',
      ),
    );
  }

  final String materialId;
  final String versionId;
  final String title;
  final String? description;
  final String? groupLabel;
  final int displayOrder;
  final String mediaType;
  final String downloadEndpoint;
  final bool unread;
  final int effectiveVersion;
  final String publishedAt;

  @override
  List<Object?> get props => [
    materialId,
    versionId,
    title,
    description,
    groupLabel,
    displayOrder,
    mediaType,
    downloadEndpoint,
    unread,
    effectiveVersion,
    publishedAt,
  ];
}

class ClassroomLiveState extends Equatable {
  const ClassroomLiveState({
    required this.state,
    this.reasonCode,
    this.gatheringId,
    this.allowedActions = const [],
  });

  factory ClassroomLiveState.fromJson(Map<String, dynamic> json) {
    return ClassroomLiveState(
      state: _requiredString(json['state'], 'live_state.state'),
      reasonCode: _optionalString(
        json['reason_code'],
        'live_state.reason_code',
      ),
      gatheringId: _optionalString(
        json['gathering_id'],
        'live_state.gathering_id',
      ),
      allowedActions: _optionalStringList(
        json['allowed_actions'],
        'live_state.allowed_actions',
      ),
    );
  }

  final String state;
  final String? reasonCode;
  final String? gatheringId;
  final List<String> allowedActions;

  String get deliverySignature => classroomStateDeliverySignature(
    state: state,
    gatheringId: gatheringId,
    allowedActions: allowedActions,
  );

  @override
  List<Object?> get props => [state, reasonCode, gatheringId, allowedActions];
}

class ClassroomLiveStateProjection extends Equatable {
  const ClassroomLiveStateProjection({
    required this.state,
    required this.visibility,
    required this.reasonCode,
    required this.gatheringId,
    required this.startsAt,
    required this.endsAt,
    required this.allowedActions,
  });

  factory ClassroomLiveStateProjection.fromJson(Map<String, dynamic> json) {
    return ClassroomLiveStateProjection(
      state: _requiredString(json['state'], 'live_state.state'),
      visibility: _requiredString(json['visibility'], 'live_state.visibility'),
      reasonCode: _requiredString(
        json['reason_code'],
        'live_state.reason_code',
      ),
      gatheringId: _optionalString(
        json['gathering_id'],
        'live_state.gathering_id',
      ),
      startsAt: _optionalString(json['starts_at'], 'live_state.starts_at'),
      endsAt: _optionalString(json['ends_at'], 'live_state.ends_at'),
      allowedActions: _optionalStringList(
        json['allowed_actions'],
        'live_state.allowed_actions',
      ),
    );
  }

  final String state;
  final String visibility;
  final String reasonCode;
  final String? gatheringId;
  final String? startsAt;
  final String? endsAt;
  final List<String> allowedActions;

  String get deliverySignature => classroomStateDeliverySignature(
    state: state,
    gatheringId: gatheringId,
    allowedActions: allowedActions,
  );

  @override
  List<Object?> get props => [
    state,
    visibility,
    reasonCode,
    gatheringId,
    startsAt,
    endsAt,
    allowedActions,
  ];
}

class ClassroomStateDeliveryAccessDenied implements Exception {
  const ClassroomStateDeliveryAccessDenied({required this.statusCode});

  final int? statusCode;

  @override
  String toString() =>
      'ClassroomStateDeliveryAccessDenied(statusCode: $statusCode)';
}

String classroomStateDeliverySignature({
  required String state,
  required String? gatheringId,
  required List<String> allowedActions,
}) {
  final actions = List<String>.of(allowedActions)..sort();
  return jsonEncode(<Object?>[state, gatheringId, actions]);
}

class ClassroomTimelyArea extends Equatable {
  const ClassroomTimelyArea({
    required this.visibility,
    required this.reasonCode,
    required this.event,
  });

  factory ClassroomTimelyArea.fromJson(Map<String, dynamic> json) {
    final visibility = _requiredString(
      json['visibility'],
      'timely_area.visibility',
    );
    final reasonCode = _requiredString(
      json['reason_code'],
      'timely_area.reason_code',
    );
    if (visibility == 'hidden') {
      if (json['event'] != null) {
        throw StateError('Invalid timely_area.event payload');
      }
      return ClassroomTimelyArea(
        visibility: visibility,
        reasonCode: reasonCode,
        event: null,
      );
    }
    if (visibility == 'visible') {
      final event = ClassroomTimelyEvent.tryFromJson(
        _requiredMap(json['event'], 'timely_area.event'),
      );
      if (event == null) {
        return ClassroomTimelyArea(
          visibility: 'hidden',
          reasonCode: reasonCode,
          event: null,
        );
      }
      return ClassroomTimelyArea(
        visibility: visibility,
        reasonCode: reasonCode,
        event: event,
      );
    }
    throw StateError('Invalid timely_area.visibility payload');
  }

  final String visibility;
  final String reasonCode;
  final ClassroomTimelyEvent? event;

  bool get isVisible => visibility == 'visible';

  @override
  List<Object?> get props => [visibility, reasonCode, event];
}

class ClassroomTimelyEvent extends Equatable {
  const ClassroomTimelyEvent({
    required this.eventKind,
    required this.state,
    required this.title,
    required this.subtitle,
  });

  factory ClassroomTimelyEvent.fromJson(Map<String, dynamic> json) {
    final event = ClassroomTimelyEvent.tryFromJson(json);
    if (event == null) {
      throw StateError('Invalid timely_area.event payload');
    }
    return event;
  }

  static ClassroomTimelyEvent? tryFromJson(Map<String, dynamic> json) {
    final eventKind = _requiredString(
      json['event_kind'],
      'timely_area.event_kind',
    );
    final state = _requiredString(json['state'], 'timely_area.state');
    if (eventKind == 'live') {
      if (state != 'opening' && state != 'live' && state != 'ending') {
        throw StateError('Invalid timely_area.event payload');
      }
    } else if (eventKind == 'next_gathering') {
      if (state != 'scheduled' && state != 'held') {
        return null;
      }
    } else {
      return null;
    }
    return ClassroomTimelyEvent(
      eventKind: eventKind,
      state: state,
      title: _requiredString(json['title'], 'timely_area.title'),
      subtitle: _optionalString(json['subtitle'], 'timely_area.subtitle'),
    );
  }

  final String eventKind;
  final String state;
  final String title;
  final String? subtitle;

  @override
  List<Object?> get props => [eventKind, state, title, subtitle];
}

class ClassroomRoomOccupancy extends Equatable {
  const ClassroomRoomOccupancy({
    required this.state,
    required this.reasonCode,
    required this.label,
    this.learnerCount,
  });

  factory ClassroomRoomOccupancy.fromJson(Map<String, dynamic> json) {
    final state = _requiredString(json['state'], 'room_occupancy.state');
    final rawCount = json['learner_count'];
    if (state != 'counted' && rawCount != null) {
      throw StateError('Room occupancy reports a count outside counted state');
    }
    if (state == 'counted' && rawCount is! int) {
      throw StateError('Counted room occupancy requires a learner count');
    }
    return ClassroomRoomOccupancy(
      state: state,
      reasonCode: _requiredString(
        json['reason_code'],
        'room_occupancy.reason_code',
      ),
      label: _requiredString(json['label'], 'room_occupancy.label'),
      learnerCount: rawCount is int ? rawCount : null,
    );
  }

  final String state;
  final String reasonCode;
  final String label;
  final int? learnerCount;

  bool get isCounted => state == 'counted';
  bool get isUnknown => state == 'unknown';

  @override
  List<Object?> get props => [state, reasonCode, label, learnerCount];
}

class ClassroomWaitingRoom extends Equatable {
  const ClassroomWaitingRoom({
    required this.state,
    required this.visibility,
    required this.reasonCode,
    required this.label,
    required this.summary,
    required this.teacher,
    required this.gathering,
    required this.live,
    required this.participants,
  });

  factory ClassroomWaitingRoom.fromJson(Map<String, dynamic> json) {
    return ClassroomWaitingRoom(
      state: _requiredString(json['state'], 'waiting_room.state'),
      visibility: _requiredString(
        json['visibility'],
        'waiting_room.visibility',
      ),
      reasonCode: _requiredString(
        json['reason_code'],
        'waiting_room.reason_code',
      ),
      label: _requiredString(json['label'], 'waiting_room.label'),
      summary: _optionalString(json['summary'], 'waiting_room.summary'),
      teacher: ClassroomWaitingRoomReadinessItem.fromJson(
        _requiredMap(json['teacher'], 'waiting_room.teacher'),
      ),
      gathering: ClassroomWaitingRoomReadinessItem.fromJson(
        _requiredMap(json['gathering'], 'waiting_room.gathering'),
      ),
      live: ClassroomWaitingRoomReadinessItem.fromJson(
        _requiredMap(json['live'], 'waiting_room.live'),
      ),
      participants: ClassroomWaitingRoomParticipantReadiness.fromJson(
        _requiredMap(json['participants'], 'waiting_room.participants'),
      ),
    );
  }

  final String state;
  final String visibility;
  final String reasonCode;
  final String label;
  final String? summary;
  final ClassroomWaitingRoomReadinessItem teacher;
  final ClassroomWaitingRoomReadinessItem gathering;
  final ClassroomWaitingRoomReadinessItem live;
  final ClassroomWaitingRoomParticipantReadiness participants;

  @override
  List<Object?> get props => [
    state,
    visibility,
    reasonCode,
    label,
    summary,
    teacher,
    gathering,
    live,
    participants,
  ];
}

class ClassroomWaitingRoomReadinessItem extends Equatable {
  const ClassroomWaitingRoomReadinessItem({
    required this.state,
    required this.reasonCode,
    required this.label,
    required this.detail,
  });

  factory ClassroomWaitingRoomReadinessItem.fromJson(
    Map<String, dynamic> json,
  ) {
    return ClassroomWaitingRoomReadinessItem(
      state: _requiredString(json['state'], 'waiting_room.readiness.state'),
      reasonCode: _requiredString(
        json['reason_code'],
        'waiting_room.readiness.reason_code',
      ),
      label: _requiredString(json['label'], 'waiting_room.readiness.label'),
      detail: _optionalString(json['detail'], 'waiting_room.readiness.detail'),
    );
  }

  final String state;
  final String reasonCode;
  final String label;
  final String? detail;

  @override
  List<Object?> get props => [state, reasonCode, label, detail];
}

class ClassroomWaitingRoomParticipantReadiness extends Equatable {
  const ClassroomWaitingRoomParticipantReadiness({
    required this.state,
    required this.reasonCode,
    required this.label,
    required this.detail,
    required this.expectedCount,
    required this.joinedCount,
    required this.readyCount,
    required this.waitingCount,
    required this.pendingCount,
  });

  factory ClassroomWaitingRoomParticipantReadiness.fromJson(
    Map<String, dynamic> json,
  ) {
    return ClassroomWaitingRoomParticipantReadiness(
      state: _requiredString(json['state'], 'waiting_room.participants.state'),
      reasonCode: _requiredString(
        json['reason_code'],
        'waiting_room.participants.reason_code',
      ),
      label: _requiredString(json['label'], 'waiting_room.participants.label'),
      detail: _optionalString(
        json['detail'],
        'waiting_room.participants.detail',
      ),
      expectedCount: _requiredInt(
        json['expected_count'],
        'waiting_room.participants.expected_count',
      ),
      joinedCount: _requiredInt(
        json['joined_count'],
        'waiting_room.participants.joined_count',
      ),
      readyCount: _requiredInt(
        json['ready_count'],
        'waiting_room.participants.ready_count',
      ),
      waitingCount: _requiredInt(
        json['waiting_count'],
        'waiting_room.participants.waiting_count',
      ),
      pendingCount: _requiredInt(
        json['pending_count'],
        'waiting_room.participants.pending_count',
      ),
    );
  }

  final String state;
  final String reasonCode;
  final String label;
  final String? detail;
  final int expectedCount;
  final int joinedCount;
  final int readyCount;
  final int waitingCount;
  final int pendingCount;

  @override
  List<Object?> get props => [
    state,
    reasonCode,
    label,
    detail,
    expectedCount,
    joinedCount,
    readyCount,
    waitingCount,
    pendingCount,
  ];
}

class ClassroomRecording extends Equatable {
  const ClassroomRecording({
    required this.state,
    required this.visibility,
    required this.reasonCode,
  });

  factory ClassroomRecording.fromJson(Map<String, dynamic> json) {
    final state = _requiredString(json['state'], 'recording.state');
    const acceptedStates = <String>{
      'available',
      'unavailable',
      'starting',
      'recording',
      'stopping',
      'finalizing',
      'completed',
      'failed',
      'cancelled',
      'support_required',
    };
    if (!acceptedStates.contains(state)) {
      throw const FormatException('Unsupported Recording projection meaning');
    }
    return ClassroomRecording(
      state: state,
      visibility: _requiredString(json['visibility'], 'recording.visibility'),
      reasonCode: _requiredString(json['reason_code'], 'recording.reason_code'),
    );
  }

  final String state;
  final String visibility;
  final String reasonCode;

  @override
  List<Object?> get props => [state, visibility, reasonCode];
}

class ClassroomReplay extends Equatable {
  const ClassroomReplay({
    required this.state,
    required this.visibility,
    required this.reasonCode,
    required this.items,
    required this.pendingCount,
  });

  factory ClassroomReplay.fromJson(Map<String, dynamic> json) {
    return ClassroomReplay(
      state: _requiredString(json['state'], 'replay.state'),
      visibility: _requiredString(json['visibility'], 'replay.visibility'),
      reasonCode: _requiredString(json['reason_code'], 'replay.reason_code'),
      items: _requiredList(
        json['items'],
        'replay.items',
      ).map(ClassroomReplayItem.fromJson).toList(growable: false),
      pendingCount: _requiredInt(json['pending_count'], 'replay.pending_count'),
    );
  }

  final String state;
  final String visibility;
  final String reasonCode;
  final List<ClassroomReplayItem> items;
  final int pendingCount;

  @override
  List<Object?> get props => [
    state,
    visibility,
    reasonCode,
    items,
    pendingCount,
  ];
}

class ClassroomReplayItem extends Equatable {
  const ClassroomReplayItem({
    required this.replayId,
    required this.recordingArtifactId,
    required this.title,
    required this.description,
    required this.displayOrder,
    required this.mediaAssetId,
    required this.mediaType,
    required this.playbackEndpoint,
    this.playbackToken,
    required this.publishedAt,
  });

  factory ClassroomReplayItem.fromJson(Map<String, dynamic> json) {
    return ClassroomReplayItem(
      replayId: _requiredString(json['replay_id'], 'replay_id'),
      recordingArtifactId: _requiredString(
        json['recording_artifact_id'],
        'replay.recording_artifact_id',
      ),
      title: _requiredString(json['title'], 'replay.title'),
      description: _optionalString(json['description'], 'replay.description'),
      displayOrder: _requiredInt(json['display_order'], 'replay.display_order'),
      mediaAssetId: _requiredString(
        json['media_asset_id'],
        'replay.media_asset_id',
      ),
      mediaType: _requiredString(json['media_type'], 'replay.media_type'),
      playbackEndpoint: _requiredRelativeEndpoint(
        json['playback_endpoint'],
        'replay.playback_endpoint',
      ),
      playbackToken: _optionalString(
        json['playback_token'],
        'replay.playback_token',
      ),
      publishedAt: _requiredString(json['published_at'], 'replay.published_at'),
    );
  }

  final String replayId;
  final String recordingArtifactId;
  final String title;
  final String? description;
  final int displayOrder;
  final String mediaAssetId;
  final String mediaType;
  final String playbackEndpoint;
  final String? playbackToken;
  final String publishedAt;

  @override
  List<Object?> get props => [
    replayId,
    recordingArtifactId,
    title,
    description,
    displayOrder,
    mediaAssetId,
    mediaType,
    playbackEndpoint,
    playbackToken,
    publishedAt,
  ];
}

const _canonicalTeacherAvatarUrlPath = <String>[
  'teacher_board',
  'teacher',
  'avatar',
  'url',
];

const _canonicalCourseEntryCoverUrlPath = <String>[
  'authorized_courses',
  '*',
  'entry',
  'cover',
  'url',
];

const _forbiddenProviderLeakageTokens = <String>[
  'livekit',
  'provider_url',
  'storage_url',
  'raw_storage_url',
  'supabase',
  'storage/v1/object',
  'object/',
];

const _forbiddenProviderLeakageFields = <String>{
  'provider',
  'provider_metadata',
  'provider_url',
  'provider_room_id',
  'provider_recording_id',
  'raw_storage_url',
  'runtime_media',
  'storage_bucket',
  'storage_path',
  'storage_url',
  'object_path',
  'playback_object_path',
};

const _canonicalMediaUrlAllowedTokens = <String>{
  'supabase',
  'storage/v1/object',
  'object/',
};

void _rejectProviderLeakage(Map<String, dynamic> json) {
  _rejectProviderLeakageValue(json, const <String>[]);
}

void _rejectProviderLeakageValue(Object? value, List<String> path) {
  if (_allowsCanonicalMediaUrl(path, value)) {
    return;
  }
  if (value is Map) {
    for (final entry in value.entries) {
      final key = entry.key.toString();
      _rejectProviderLeakageField(key, [...path, key]);
      _rejectProviderLeakageValue(entry.value, [...path, key]);
    }
    return;
  }
  if (value is List) {
    for (var index = 0; index < value.length; index += 1) {
      _rejectProviderLeakageValue(value[index], [...path, '[$index]']);
    }
    return;
  }
  if (value is String) {
    _rejectProviderLeakageString(value, path);
  }
}

bool _allowsCanonicalMediaUrl(List<String> path, Object? value) {
  if (!_matchesCanonicalMediaUrlPath(path)) {
    return false;
  }
  if (value is! String) {
    return false;
  }
  final normalized = value.trim();
  final uri = Uri.tryParse(normalized);
  if (uri == null ||
      uri.host.isEmpty ||
      (uri.scheme != 'https' && uri.scheme != 'http')) {
    return false;
  }
  final lower = normalized.toLowerCase();
  final blockedOutsideCanonicalMediaTokens = _forbiddenProviderLeakageTokens
      .where((token) => !_canonicalMediaUrlAllowedTokens.contains(token));
  return !blockedOutsideCanonicalMediaTokens.any(lower.contains);
}

bool _matchesCanonicalMediaUrlPath(List<String> path) {
  return _matchesPath(path, _canonicalTeacherAvatarUrlPath) ||
      _matchesPath(path, _canonicalCourseEntryCoverUrlPath);
}

bool _matchesPath(List<String> actual, List<String> expected) {
  if (actual.length != expected.length) {
    return false;
  }
  for (var index = 0; index < expected.length; index += 1) {
    if (expected[index] == '*') {
      if (!_isListIndexPathSegment(actual[index])) {
        return false;
      }
      continue;
    }
    if (actual[index] != expected[index]) {
      return false;
    }
  }
  return true;
}

bool _isListIndexPathSegment(String value) {
  if (!value.startsWith('[') || !value.endsWith(']')) {
    return false;
  }
  final index = int.tryParse(value.substring(1, value.length - 1));
  return index != null && index >= 0;
}

void _rejectProviderLeakageField(String key, List<String> path) {
  final normalized = key.trim().toLowerCase();
  if (_forbiddenProviderLeakageFields.contains(normalized) ||
      normalized.startsWith('provider_') ||
      normalized.endsWith('_provider')) {
    _throwProviderLeakage(path);
  }
}

void _rejectProviderLeakageString(String value, List<String> path) {
  final normalized = value.toLowerCase();
  if (_forbiddenProviderLeakageTokens.any(normalized.contains)) {
    _throwProviderLeakage(path);
  }
}

Never _throwProviderLeakage(List<String> path) {
  final suffix = path.isEmpty ? '' : ' at ${path.join('.')}';
  throw StateError(
    'Classroom Entry View contains provider/storage leakage$suffix',
  );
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
  if (value == null) return null;
  if (value is String) return value;
  throw StateError('Invalid $fieldName payload');
}

List<String> _optionalStringList(Object? value, String fieldName) {
  if (value == null) return const [];
  if (value is List) {
    return value
        .map((item) {
          if (item is String && item.isNotEmpty) {
            return item;
          }
          throw StateError('Invalid $fieldName payload');
        })
        .toList(growable: false);
  }
  throw StateError('Invalid $fieldName payload');
}

int _requiredInt(Object? value, String fieldName) {
  if (value is int) return value;
  throw StateError('Invalid $fieldName payload');
}

int? _optionalInt(Object? value, String fieldName) {
  if (value == null) return null;
  if (value is int) return value;
  throw StateError('Invalid $fieldName payload');
}

bool _requiredBool(Object? value, String fieldName) {
  if (value is bool) return value;
  throw StateError('Invalid $fieldName payload');
}

String _requiredRelativeEndpoint(Object? value, String fieldName) {
  final endpoint = _requiredString(value, fieldName);
  final uri = Uri.tryParse(endpoint);
  if (uri == null || uri.hasScheme || !endpoint.startsWith('/')) {
    throw StateError('Invalid $fieldName payload');
  }
  return endpoint;
}

Uri replayPlaybackUriFor({required Uri base, required String token}) {
  return base.replace(
    queryParameters: <String, String>{
      ...base.queryParameters,
      'replay_token': token,
    },
  );
}
