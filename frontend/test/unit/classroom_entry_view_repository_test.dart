import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/classrooms/data/classroom_entry_view_repository.dart';

const _canonicalCourseCoverStorageUrl =
    'https://local.example.invalid/storage/v1/object/public/public-media/'
    'media/derived/cover/courses/course-1/cover.jpg';

void main() {
  test('parses the canonical live-state detector projection', () {
    final projection = ClassroomLiveStateProjection.fromJson(
      const <String, Object?>{
        'state': 'live',
        'visibility': 'visible',
        'reason_code': 'live_active',
        'gathering_id': 'gathering-1',
        'starts_at': '2026-07-17T12:00:00Z',
        'ends_at': null,
        'allowed_actions': <String>['join'],
      },
    );

    expect(projection.state, 'live');
    expect(projection.gatheringId, 'gathering-1');
    expect(projection.allowedActions, const <String>['join']);
    expect(
      projection.deliverySignature,
      const ClassroomLiveState(
        state: 'live',
        gatheringId: 'gathering-1',
        allowedActions: <String>['join'],
      ).deliverySignature,
    );
  });

  test('parses backend-composed Classroom Entry View', () {
    final payload = ClassroomEntryViewPayload.fromJson(_entryViewJson());

    expect(payload.classroomId, 'classroom-1');
    expect(payload.classroomIdentity.courseFamilyName, 'Meditation');
    expect(payload.authorizedCourses.single.slug, 'course-one');
    expect(payload.authorizedCourses.single.title, 'Course One');
    expect(payload.authorizedCourses.single.progressionLabel, 'Introduktion');
    expect(payload.authorizedCourses.single.accessSource, 'course_access');
    expect(
      payload.authorizedCourses.single.entry.cover?.url,
      'https://cdn.test/course-one.jpg',
    );
    expect(
      payload.authorizedCourses.single.entry.cover?.alt,
      'Course One cover',
    );
    expect(payload.authorizedCourses.single.entry.lessonTitle, 'Lesson One');
    expect(payload.authorizedCourses.single.entry.lessonLabel, 'Introduktion');
    expect(payload.authorizedCourses.single.entry.cta.label, 'Fortsätt');
    expect(payload.authorizedCourses.single.entry.cta.enabled, true);
    expect(
      payload.authorizedCourses.single.entry.cta.action.route,
      '/course/course-one',
    );
    expect(payload.teacherBoard.message, 'Välkommen.');
    expect(payload.teacherBoard.visibility, 'visible');
    expect(payload.teacherBoard.reasonCode, 'teacher_board_published');
    expect(payload.teacherBoard.publishedAt, '2026-07-02T10:00:00Z');
    expect(payload.teacherBoard.teacher?.id, 'teacher-1');
    expect(payload.teacherBoard.teacher?.displayName, 'Aveli Teacher');
    expect(
      payload.teacherBoard.teacher?.avatar?.url,
      '/profiles/avatar/avatar-1',
    );
    expect(payload.courseMaterial.visibility, 'visible');
    expect(payload.courseMaterial.reasonCode, 'course_material_available');
    expect(payload.courseMaterial.items.single.description, 'A gentle guide.');
    expect(payload.courseMaterial.items.single.groupLabel, 'Practice');
    expect(payload.courseMaterial.items.single.effectiveVersion, 2);
    expect(
      payload.courseMaterial.items.single.publishedAt,
      '2026-07-02T10:00:00Z',
    );
    expect(
      payload.courseMaterial.items.single.downloadEndpoint,
      startsWith('/'),
    );
    expect(payload.waitingRoom.state, 'waiting');
    expect(payload.waitingRoom.teacher.state, 'ready');
    expect(payload.waitingRoom.participants.expectedCount, 3);
    expect(payload.waitingRoom.participants.pendingCount, 1);
    expect(payload.timelyArea.visibility, 'visible');
    expect(payload.timelyArea.reasonCode, 'timely_area.live_active');
    expect(payload.timelyArea.event?.eventKind, 'live');
    expect(payload.timelyArea.event?.state, 'live');
    expect(payload.timelyArea.event?.title, 'Live pågår');
    expect(payload.timelyArea.event?.subtitle, 'Välkommen in.');
    expect(payload.recording.state, 'recording');
    expect(payload.recording.visibility, 'visible');
    expect(payload.recording.reasonCode, 'classroom.recording.recording');
    expect(payload.replay.visibility, 'visible');
    expect(payload.replay.reasonCode, 'classroom.replay.published');
    expect(payload.replay.items.single.recordingArtifactId, 'artifact-1');
    expect(payload.replay.items.single.description, 'A quiet return.');
    expect(payload.replay.items.single.displayOrder, 1);
    expect(payload.replay.items.single.mediaAssetId, 'media-1');
    expect(payload.replay.items.single.publishedAt, '2026-07-02T10:00:00Z');
    expect(payload.replay.items.single.playbackEndpoint, startsWith('/'));
  });

  test('binds Join CTA to one blue canonical Gathering identity', () {
    final json = _entryViewJson();
    json['live_state'] = {'state': 'live', 'gathering_id': 'gathering-1'};
    json['join_presence'] = {
      'join_presence_id': 'join_presence:gathering-1',
      'gathering_id': 'gathering-1',
      'style_token': 'constellation.blue',
      'semantic_color': 'blue',
    };
    json['cta'] = {
      'type': 'join_live',
      'enabled': true,
      'reason_code': 'join_available',
      'action': {'type': 'join_live', 'gathering_id': 'gathering-1'},
    };

    final payload = ClassroomEntryViewPayload.fromJson(json);

    expect(payload.canJoinLive, isTrue);
    expect(payload.joinPresence?.joinPresenceId, 'join_presence:gathering-1');
    expect(payload.joinPresence?.styleToken, 'constellation.blue');
    expect(payload.cta.gatheringId, 'gathering-1');
  });

  test('rejects split or contradictory Classroom Join identity', () {
    final json = _entryViewJson();
    json['live_state'] = {'state': 'live', 'gathering_id': 'gathering-1'};
    json['join_presence'] = {
      'join_presence_id': 'join_presence:gathering-1',
      'gathering_id': 'gathering-1',
      'style_token': 'constellation.blue',
      'semantic_color': 'blue',
    };
    json['cta'] = {
      'type': 'join_live',
      'enabled': true,
      'reason_code': 'join_available',
      'action': {'type': 'join_live', 'gathering_id': 'gathering-2'},
    };

    expect(() => ClassroomEntryViewPayload.fromJson(json), throwsStateError);

    json['cta'] = {
      'type': 'unavailable',
      'enabled': false,
      'reason_code': 'join_unavailable',
      'action': null,
    };
    expect(() => ClassroomEntryViewPayload.fromJson(json), throwsStateError);
  });


  test('reads the backend-composed live authoring availability', () {
    final payload = ClassroomEntryViewPayload.fromJson(_entryViewJson());

    expect(payload.liveConversationAuthoring.state, 'available');
    expect(payload.liveConversationAuthoring.isAvailable, true);
    expect(payload.liveConversationAuthoring.message, isNull);
  });

  test('reads a denied authoring state and the message it carries', () {
    final json = _entryViewJson();
    json['live_conversation_authoring'] = {
      'state': 'read_only',
      'reason_code': 'deny_beta_classroom_mutation',
      'authority_source': 'capability_route_registry',
      'message':
          'Du följer lektionen live. Just nu kan du läsa samtalet '
          'men inte skriva.',
    };

    final payload = ClassroomEntryViewPayload.fromJson(json);

    expect(payload.liveConversationAuthoring.isAvailable, false);
    expect(
      payload.liveConversationAuthoring.reasonCode,
      'deny_beta_classroom_mutation',
    );
    expect(
      payload.liveConversationAuthoring.authoritySource,
      'capability_route_registry',
    );
    expect(
      payload.liveConversationAuthoring.message,
      'Du följer lektionen live. Just nu kan du läsa samtalet men inte skriva.',
    );
  });

  test('a denial without an honest message is refused, not rendered silent', () {
    final json = _entryViewJson();
    for (final message in <Object?>[null, '', '   ']) {
      json['live_conversation_authoring'] = {
        'state': 'read_only',
        'reason_code': 'deny_beta_classroom_mutation',
        'authority_source': 'capability_route_registry',
        'message': message,
      };
      expect(() => ClassroomEntryViewPayload.fromJson(json), throwsStateError);
    }
  });

  test('an entry view without authoring availability is rejected, not guessed', () {
    final json = _entryViewJson();
    json.remove('live_conversation_authoring');

    expect(() => ClassroomEntryViewPayload.fromJson(json), throwsStateError);
  });

  test('parses authorized course entry without cover', () {
    final json = _entryViewJson();
    final courses = List<Map<String, dynamic>>.from(
      (json['authorized_courses'] as List<dynamic>).map(
        (item) => Map<String, dynamic>.from(item as Map),
      ),
    );
    final course = courses.single;
    course['entry'] = {
      ...Map<String, dynamic>.from(course['entry'] as Map),
      'cover': null,
    };
    json['authorized_courses'] = courses;

    final payload = ClassroomEntryViewPayload.fromJson(json);

    expect(payload.authorizedCourses.single.entry.cover, isNull);
    expect(payload.authorizedCourses.single.progressionLabel, 'Introduktion');
    expect(payload.authorizedCourses.single.entry.lessonTitle, 'Lesson One');
    expect(payload.authorizedCourses.single.entry.lessonLabel, 'Introduktion');
  });

  test('parses canonical authorized course cover storage URL', () {
    final json = _entryViewJson();
    _replaceFirstAuthorizedCourseCover(json, {
      'url': _canonicalCourseCoverStorageUrl,
      'alt': 'Course One cover',
    });

    final payload = ClassroomEntryViewPayload.fromJson(json);

    expect(
      payload.authorizedCourses.single.entry.cover?.url,
      _canonicalCourseCoverStorageUrl,
    );
    expect(
      payload.authorizedCourses.single.entry.cover?.alt,
      'Course One cover',
    );
  });

  test('parses canonical teacher avatar media URL', () {
    final json = _entryViewJson();
    final teacherBoard = Map<String, dynamic>.from(
      json['teacher_board'] as Map,
    );
    final teacher = Map<String, dynamic>.from(teacherBoard['teacher'] as Map);
    final avatar = Map<String, dynamic>.from(teacher['avatar'] as Map);
    avatar['url'] =
        'https://local.example.invalid/storage/v1/object/public/media/profile/avatar-1.jpg';
    json['teacher_board'] = {
      ...teacherBoard,
      'teacher': {...teacher, 'avatar': avatar},
    };

    final payload = ClassroomEntryViewPayload.fromJson(json);

    expect(
      payload.teacherBoard.teacher?.avatar?.url,
      'https://local.example.invalid/storage/v1/object/public/media/profile/avatar-1.jpg',
    );
  });

  test('rejects provider URL leakage', () {
    final json = _entryViewJson();
    final replay = Map<String, dynamic>.from(json['replay'] as Map);
    final item = Map<String, dynamic>.from(
      (replay['items'] as List<dynamic>).single as Map,
    );
    item['provider_url'] = 'https://provider.example/replay.mp4';
    json['replay'] = {
      ...replay,
      'items': [item],
    };

    expect(() => ClassroomEntryViewPayload.fromJson(json), throwsStateError);
  });

  test('rejects storage URL outside canonical media URL fields', () {
    final json = _entryViewJson();
    final courses = _copyAuthorizedCourses(json);
    courses[0] = {...courses[0], 'title': _canonicalCourseCoverStorageUrl};
    json['authorized_courses'] = courses;

    expect(
      () => ClassroomEntryViewPayload.fromJson(json),
      throwsA(
        isA<StateError>().having(
          (error) => error.message,
          'message',
          contains('authorized_courses.[0].title'),
        ),
      ),
    );
  });

  test('rejects provider metadata leakage', () {
    final json = _entryViewJson();
    final replay = Map<String, dynamic>.from(json['replay'] as Map);
    final item = Map<String, dynamic>.from(
      (replay['items'] as List<dynamic>).single as Map,
    );
    item['provider_metadata'] = {
      'provider': 'livekit',
      'provider_recording_id': 'raw-recording-id',
    };
    json['replay'] = {
      ...replay,
      'items': [item],
    };

    expect(
      () => ClassroomEntryViewPayload.fromJson(json),
      throwsA(
        isA<StateError>().having(
          (error) => error.message,
          'message',
          contains('replay.items.[0].provider_metadata'),
        ),
      ),
    );
  });

  test('accepts only canonical learner Recording projection meanings', () {
    const states = <String>{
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

    for (final state in states) {
      final json = _entryViewJson();
      json['recording'] = {
        'state': state,
        'visibility': 'visible',
        'reason_code': 'classroom.recording.$state',
      };

      expect(ClassroomEntryViewPayload.fromJson(json).recording.state, state);
    }
  });

  test('rejects legacy learner Recording status', () {
    final json = _entryViewJson();
    json['recording'] = {
      'state': 'recording_active',
      'visibility': 'visible',
      'reason_code': 'classroom.recording.active',
    };

    expect(
      () => ClassroomEntryViewPayload.fromJson(json),
      throwsA(isA<FormatException>()),
    );
  });

  test('rejects provider and storage truth in Recording projection', () {
    for (final leakage in <Map<String, Object?>>[
      {'provider_egress_id': 'EG_private'},
      {'storage_path': 'recordings/private/output.mp4'},
      {'provider_url': 'https://provider.example/private.mp4'},
    ]) {
      final json = _entryViewJson();
      json['recording'] = {
        'state': 'recording',
        'visibility': 'visible',
        'reason_code': 'classroom.recording.recording',
        ...leakage,
      };

      expect(
        () => ClassroomEntryViewPayload.fromJson(json),
        throwsStateError,
        reason: leakage.keys.single,
      );
    }
  });

  test('rejects raw media ids inside forbidden runtime media payloads', () {
    final json = _entryViewJson();
    _replaceFirstAuthorizedCourseCover(json, {
      'url': _canonicalCourseCoverStorageUrl,
      'alt': 'Course One cover',
      'runtime_media': {'media_id': 'raw-media-id'},
    });

    expect(
      () => ClassroomEntryViewPayload.fromJson(json),
      throwsA(
        isA<StateError>().having(
          (error) => error.message,
          'message',
          contains('authorized_courses.[0].entry.cover.runtime_media'),
        ),
      ),
    );
  });

  test('rejects raw storage object path in teacher avatar URL', () {
    final json = _entryViewJson();
    final teacherBoard = Map<String, dynamic>.from(
      json['teacher_board'] as Map,
    );
    final teacher = Map<String, dynamic>.from(teacherBoard['teacher'] as Map);
    final avatar = Map<String, dynamic>.from(teacher['avatar'] as Map);
    avatar['url'] = 'profile-media/object/avatar-1.jpg';
    json['teacher_board'] = {
      ...teacherBoard,
      'teacher': {...teacher, 'avatar': avatar},
    };

    expect(() => ClassroomEntryViewPayload.fromJson(json), throwsStateError);
  });

  test('rejects runtime storage payload leakage', () {
    final json = _entryViewJson();
    final teacherBoard = Map<String, dynamic>.from(
      json['teacher_board'] as Map,
    );
    final teacher = Map<String, dynamic>.from(teacherBoard['teacher'] as Map);
    final avatar = Map<String, dynamic>.from(teacher['avatar'] as Map);
    avatar['runtime_media'] = {
      'playback_object_path': 'profile-media/avatar-1.jpg',
      'storage_bucket': 'media',
    };
    json['teacher_board'] = {
      ...teacherBoard,
      'teacher': {...teacher, 'avatar': avatar},
    };

    expect(() => ClassroomEntryViewPayload.fromJson(json), throwsStateError);
  });

  test('parses hidden backend-owned Timely Area', () {
    final json = _entryViewJson();
    json['live_state'] = {'state': 'ended'};
    json['timely_area'] = {
      'visibility': 'hidden',
      'reason_code': 'timely_area.no_current_event',
      'event': null,
    };

    final payload = ClassroomEntryViewPayload.fromJson(json);

    expect(payload.timelyArea.visibility, 'hidden');
    expect(payload.timelyArea.reasonCode, 'timely_area.no_current_event');
    expect(payload.timelyArea.event, isNull);
  });

  test('parses a held gathering in the Timely Area', () {
    final json = _entryViewJson();
    json['live_state'] = {'state': 'ended'};
    json['timely_area'] = {
      'visibility': 'visible',
      'reason_code': 'timely_area.held_gathering',
      'event': {
        'event_kind': 'next_gathering',
        'state': 'held',
        'title': 'Livelektionen hölls',
        'subtitle': 'Morgoncirkel',
      },
    };

    final payload = ClassroomEntryViewPayload.fromJson(json);

    expect(payload.timelyArea.visibility, 'visible');
    expect(payload.timelyArea.reasonCode, 'timely_area.held_gathering');
    expect(payload.timelyArea.event!.state, 'held');
    expect(payload.timelyArea.event!.title, 'Livelektionen hölls');
  });

  test('an unknown gathering state costs a section, not the page', () {
    final json = _entryViewJson();
    json['live_state'] = {'state': 'ended'};
    json['timely_area'] = {
      'visibility': 'visible',
      'reason_code': 'timely_area.some_future_reason',
      'event': {
        'event_kind': 'next_gathering',
        'state': 'a_state_from_a_newer_backend',
        'title': 'Något nytt',
        'subtitle': null,
      },
    };

    final payload = ClassroomEntryViewPayload.fromJson(json);

    expect(payload.timelyArea.isVisible, isFalse);
    expect(payload.timelyArea.event, isNull);
  });

  test('rejects completed live as visible Timely Area event', () {
    final json = _entryViewJson();
    json['timely_area'] = {
      'visibility': 'visible',
      'reason_code': 'timely_area.live_active',
      'event': {
        'event_kind': 'live',
        'state': 'ended',
        'title': 'Live är avslutad',
        'subtitle': null,
      },
    };

    expect(() => ClassroomEntryViewPayload.fromJson(json), throwsStateError);
  });

  test('parses backend-owned Conversation projection', () {
    final projection = ClassroomConversationProjection.fromJson(
      _conversationProjectionJson(),
    );

    expect(projection.summary.state, 'active');
    expect(projection.summary.visibility, 'visible');
    expect(projection.summary.reasonCode, 'conversation_active');
    expect(projection.summary.unreadCount, 2);
    expect(projection.summary.latestMessageSequence, 2);
    expect(projection.summary.pinnedCount, 1);
    expect(projection.messages.first.messageId, 'message-1');
    expect(projection.messages.first.messageSequence, 1);
    expect(projection.messages.first.authorSubjectId, 'teacher-subject');
    expect(projection.messages.first.messageBody, 'Vad tar du med dig?');
    expect(projection.messages.first.pinned, true);
    expect(projection.messages.first.authorDisplayName, 'Läraren Lo');
    expect(
      projection.messages.first.authorAvatarUrl,
      'https://media.aveli.test/profile/lo.jpg',
    );
    expect(projection.messages.last.authorDisplayName, isNull);
    expect(projection.messages.last.authorAvatarUrl, isNull);
    expect(projection.pinnedMessages.single.messageId, 'message-1');
  });

  test('a malformed author display reads as nothing at all, never a throw', () {
    final json = _conversationProjectionJson();
    final messages = json['messages'] as List<dynamic>;
    (messages[0] as Map<String, dynamic>)['author_display'] = 'garbage';
    (messages[1] as Map<String, dynamic>)['author_display'] = {
      'display_name': '   ',
      'avatar_url': 'https://media.aveli.test/profile/blank.jpg',
    };

    final projection = ClassroomConversationProjection.fromJson(json);

    expect(projection.messages.first.authorDisplayName, isNull);
    expect(projection.messages.first.authorAvatarUrl, isNull);
    expect(projection.messages.last.authorDisplayName, isNull);
    expect(projection.messages.last.authorAvatarUrl, isNull);
  });
}

Map<String, dynamic> _entryViewJson() {
  return {
    'classroom_id': 'classroom-1',
    'course_group_id': 'family-1',
    'classroom_identity': {'course_family_name': 'Meditation'},
    'authorized_courses': [
      {
        'course_id': 'course-1',
        'slug': 'course-one',
        'title': 'Course One',
        'group_position': 0,
        'progression_label': 'Introduktion',
        'entry': {
          'cover': {
            'url': 'https://cdn.test/course-one.jpg',
            'alt': 'Course One cover',
          },
          'lesson_title': 'Lesson One',
          'lesson_label': 'Introduktion',
          'cta': {
            'type': 'open_course_entry',
            'label': 'Fortsätt',
            'enabled': true,
            'reason_code': null,
            'reason_text': null,
            'action': {
              'type': 'open_course_entry',
              'route': '/course/course-one',
              'course_id': 'course-1',
              'course_slug': 'course-one',
            },
          },
        },
        'access_source': 'course_access',
      },
    ],
    'teacher_board': {
      'state': 'published',
      'visibility': 'visible',
      'reason_code': 'teacher_board_published',
      'message': 'Välkommen.',
      'effective_version': 1,
      'published_at': '2026-07-02T10:00:00Z',
      'teacher': {
        'id': 'teacher-1',
        'display_name': 'Aveli Teacher',
        'avatar': {'url': '/profiles/avatar/avatar-1'},
      },
    },
    'next_gathering': {'state': 'empty', 'starts_at': null, 'ends_at': null},
    'conversation': {'state': 'empty', 'unread_count': 0, 'pinned_count': 0},
    'live_conversation_authoring': {
      'state': 'available',
      'reason_code': 'authoring_available',
      'authority_source': 'classroom_access_authority',
      'message': null,
    },
    'live_conversation_moderation': {
      'state': 'unavailable',
      'reason_code': 'subject_does_not_own_parent_gathering',
      'authority_source': 'gathering_teacher_ownership',
    },
    'course_material': {
      'state': 'available',
      'visibility': 'visible',
      'reason_code': 'course_material_available',
      'unread_count': 1,
      'items': [
        {
          'material_id': 'material-1',
          'version_id': 'material-version-1',
          'title': 'Workbook',
          'description': 'A gentle guide.',
          'group_label': 'Practice',
          'display_order': 1,
          'media_type': 'document',
          'download_endpoint':
              '/classrooms/classroom-1/course-material/material-1/download',
          'unread': true,
          'effective_version': 2,
          'published_at': '2026-07-02T10:00:00Z',
        },
      ],
    },
    'live_state': {'state': 'live'},
    'timely_area': {
      'visibility': 'visible',
      'reason_code': 'timely_area.live_active',
      'event': {
        'event_kind': 'live',
        'state': 'live',
        'title': 'Live pågår',
        'subtitle': 'Välkommen in.',
      },
    },
    'waiting_room': {
      'state': 'waiting',
      'visibility': 'visible',
      'reason_code': 'classroom.waiting_room.waiting',
      'label': 'Väntrummet väntar',
      'summary': 'Klassrummet väntar på att alla delar ska bli redo.',
      'teacher': {
        'state': 'ready',
        'reason_code': 'classroom.waiting_room.teacher.ready',
        'label': 'Läraren är redo',
        'detail': 'Läraråtkomsten är bekräftad av klassrummet.',
      },
      'gathering': {
        'state': 'ready',
        'reason_code': 'classroom.waiting_room.gathering.ready',
        'label': 'Samlingen är vald',
        'detail': 'Nästa samling är förberedd för klassrummet.',
      },
      'live': {
        'state': 'ready',
        'reason_code': 'classroom.waiting_room.live.ready',
        'label': 'Live är redo',
        'detail': 'Klassrummet tillåter nästa live-steg.',
      },
      'participants': {
        'state': 'waiting',
        'reason_code': 'classroom.waiting_room.participants.waiting',
        'label': '3 elever inväntas',
        'detail': 'Deltagarberedskap är klassrumsägd.',
        'expected_count': 3,
        'joined_count': 1,
        'ready_count': 1,
        'waiting_count': 0,
        'pending_count': 1,
      },
    },
    'recording': {
      'state': 'recording',
      'visibility': 'visible',
      'reason_code': 'classroom.recording.recording',
    },
    'replay': {
      'state': 'published',
      'visibility': 'visible',
      'reason_code': 'classroom.replay.published',
      'pending_count': 0,
      'items': [
        {
          'replay_id': 'replay-1',
          'recording_artifact_id': 'artifact-1',
          'title': 'Replay',
          'description': 'A quiet return.',
          'display_order': 1,
          'media_asset_id': 'media-1',
          'media_type': 'video',
          'playback_endpoint': '/classrooms/classroom-1/replay/replay-1/media',
          'published_at': '2026-07-02T10:00:00Z',
        },
      ],
    },
  };
}

List<Map<String, dynamic>> _copyAuthorizedCourses(Map<String, dynamic> json) {
  return List<Map<String, dynamic>>.from(
    (json['authorized_courses'] as List<dynamic>).map(
      (item) => Map<String, dynamic>.from(item as Map),
    ),
  );
}

void _replaceFirstAuthorizedCourseCover(
  Map<String, dynamic> json,
  Map<String, dynamic>? cover,
) {
  final courses = _copyAuthorizedCourses(json);
  final course = Map<String, dynamic>.from(courses[0]);
  final entry = Map<String, dynamic>.from(course['entry'] as Map);
  entry['cover'] = cover;
  courses[0] = {...course, 'entry': entry};
  json['authorized_courses'] = courses;
}

Map<String, dynamic> _conversationProjectionJson() {
  return {
    'summary': {
      'state': 'active',
      'visibility': 'visible',
      'reason_code': 'conversation_active',
      'conversation_id': 'conversation-1',
      'root_thread_id': 'thread-1',
      'lifecycle_status': 'active',
      'unread_count': 2,
      'latest_message_sequence': 2,
      'pinned_count': 1,
    },
    'messages': [
      {
        'message_id': 'message-1',
        'thread_id': 'thread-1',
        'message_sequence': 1,
        'author_subject_id': 'teacher-subject',
        'author_state': 'active',
        'author_display': {
          'display_name': 'Läraren Lo',
          'avatar_url': 'https://media.aveli.test/profile/lo.jpg',
        },
        'lifecycle_status': 'accepted',
        'visibility': 'visible',
        'message_body': 'Vad tar du med dig?',
        'pinned': true,
        'created_at': '2026-07-02T10:00:00Z',
        'updated_at': '2026-07-02T10:00:00Z',
      },
      {
        'message_id': 'message-2',
        'thread_id': 'thread-1',
        'message_sequence': 2,
        'author_subject_id': null,
        'author_state': 'tombstoned',
        'lifecycle_status': 'deleted',
        'visibility': 'deleted',
        'message_body': null,
        'pinned': false,
        'created_at': '2026-07-02T10:05:00Z',
        'updated_at': '2026-07-02T10:05:00Z',
      },
    ],
    'pinned_messages': [
      {
        'message_id': 'message-1',
        'thread_id': 'thread-1',
        'message_sequence': 1,
        'author_subject_id': 'teacher-subject',
        'author_state': 'active',
        'lifecycle_status': 'accepted',
        'visibility': 'visible',
        'message_body': 'Vad tar du med dig?',
        'pinned': true,
        'created_at': '2026-07-02T10:00:00Z',
        'updated_at': '2026-07-02T10:00:00Z',
      },
    ],
  };
}
