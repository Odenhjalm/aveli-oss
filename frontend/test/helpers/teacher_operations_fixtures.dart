Map<String, Object?> sampleTeacherOperationsPayload() {
  return <String, Object?>{
    'schema_version': 'teacher_operations_projection_v1',
    'projection_version': 'teacher_operations_projection_2026_06_14',
    'generated_at': '2026-06-14T10:30:00Z',
    'source_authority': 'teacher_operations_projection',
    'teacher': <String, Object?>{
      'user_id': '11111111-1111-4111-8111-111111111111',
      'role': 'teacher',
      'status': 'active',
    },
    'scope': <String, Object?>{
      'teacher_id': '11111111-1111-4111-8111-111111111111',
      'course_ids': <Object?>[],
      'course_family_ids': <Object?>['aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'],
    },
    'courses': <Object?>[
      <String, Object?>{
        'course_id': '22222222-2222-4222-8222-222222222222',
        'slug': 'grounding',
        'title': 'Grounding',
        'course_group_id': 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
        'group_position': 1,
        'visibility': 'public',
        'required_enrollment_source': 'purchase',
        'enrollable': true,
        'purchasable': true,
        'drip_authoring': <String, Object?>{
          'mode': 'drip',
          'schedule_locked': true,
          'lock_reason': 'first_enrollment_exists',
        },
        'learner_count': 2,
      },
    ],
    'learners': <Object?>[
      <String, Object?>{
        'row_id':
            '33333333-3333-4333-8333-333333333333:22222222-2222-4222-8222-222222222222',
        'learner': <String, Object?>{
          'user_id': '33333333-3333-4333-8333-333333333333',
          'display_name': 'Alex',
          'email': 'demo-88174ee@example.invalid',
        },
        'course': <String, Object?>{
          'course_id': '22222222-2222-4222-8222-222222222222',
          'slug': 'grounding',
          'title': 'Grounding',
          'course_group_id': 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
          'group_position': 1,
        },
        'enrollment': <String, Object?>{
          'enrollment_id': '44444444-4444-4444-8444-444444444444',
          'source': 'purchase',
          'granted_at': '2026-06-01T08:00:00Z',
          'drip_started_at': '2026-06-01T08:00:00Z',
          'current_unlock_position': 1,
          'next_unlock_at': '2026-06-15T08:00:00Z',
        },
        'access': <String, Object?>{
          'can_access': true,
          'required_enrollment_source': 'purchase',
          'is_in_drip': true,
        },
        'progress': <String, Object?>{
          'completed_lesson_count': 1,
          'total_lesson_count': 4,
          'available_lesson_count': 2,
          'percent': 25,
          'last_activity_at': '2026-06-13T12:00:00Z',
          'state': 'in_progress',
        },
        'current_lesson': <String, Object?>{
          'lesson_id': '55555555-5555-4555-8555-555555555555',
          'title': 'Breath',
          'position': 2,
          'availability_state': 'unlocked',
          'progression_state': 'current',
        },
        'attention_state': <String, Object?>{
          'severity': 'action_needed',
          'codes': <Object?>['intro_selection_locked'],
        },
        'actions': <Object?>[
          <String, Object?>{
            'action': 'open_learner_detail',
            'enabled': true,
            'target': <String, Object?>{
              'learner_id': '33333333-3333-4333-8333-333333333333',
              'course_id': '22222222-2222-4222-8222-222222222222',
            },
            'route_path':
                '/teacher/operations/learners/33333333-3333-4333-8333-333333333333/courses/22222222-2222-4222-8222-222222222222',
            'authority_note': 'Read-only teacher projection detail endpoint.',
          },
        ],
      },
    ],
    'attention': <Object?>[
      <String, Object?>{
        'attention_id': 'info-signal',
        'severity': 'info',
        'code': 'lesson_drip_locked',
        'learner_id': '33333333-3333-4333-8333-333333333333',
        'course_id': '22222222-2222-4222-8222-222222222222',
        'lesson_id': '55555555-5555-4555-8555-555555555555',
        'source_authority': 'teacher_operations_projection',
        'reason_code': 'learner_has_locked_lessons',
        'message_text_id': 'teacher_operations.attention.lesson_drip_locked',
        'retry_after': '2026-06-15T08:00:00Z',
        'evidence': <String, Object?>{'current_unlock_position': 1},
        'allowed_actions': <Object?>[],
      },
      <String, Object?>{
        'attention_id': 'blocked-signal',
        'severity': 'blocked',
        'code': 'access_missing',
        'learner_id': '33333333-3333-4333-8333-333333333333',
        'course_id': '22222222-2222-4222-8222-222222222222',
        'source_authority': 'teacher_operations_projection',
        'reason_code': 'enrollment_source_does_not_grant_course_access',
        'evidence': <String, Object?>{},
        'allowed_actions': <Object?>[],
      },
      <String, Object?>{
        'attention_id': 'action-signal',
        'severity': 'action_needed',
        'code': 'intro_selection_locked',
        'learner_id': '33333333-3333-4333-8333-333333333333',
        'course_id': '22222222-2222-4222-8222-222222222222',
        'source_authority': 'teacher_operations_projection',
        'reason_code': 'intro_selection_locked',
        'evidence': <String, Object?>{},
        'allowed_actions': <Object?>[],
      },
    ],
    'actions': <Object?>[
      <String, Object?>{
        'action': 'create_invitation',
        'enabled': true,
        'target': <String, Object?>{'scope': 'teacher'},
        'reason': 'existing_teacher_invitation_mutation_surface',
        'route_path': '/studio/invitations',
        'authority_note': 'Descriptor only.',
      },
      <String, Object?>{
        'action': 'create_direct_access_grant',
        'enabled': false,
        'target': <String, Object?>{'scope': 'teacher'},
        'reason': 'no_purchase_classified_course_in_scope',
        'route_path': '/studio/direct-access-grants',
        'authority_note': 'Descriptor only.',
      },
    ],
    'sources': <Object?>[
      <String, Object?>{
        'source': 'course_and_lesson_structure',
        'authority': 'courses_service',
        'module_path': 'backend.app.services.courses_service',
        'symbol': 'list_studio_courses',
        'note': 'Teacher-owned course summaries.',
      },
    ],
  };
}

Map<String, Object?> emptyTeacherOperationsPayload() {
  final payload = Map<String, Object?>.from(sampleTeacherOperationsPayload());
  payload['courses'] = <Object?>[];
  payload['learners'] = <Object?>[];
  payload['attention'] = <Object?>[];
  payload['actions'] = <Object?>[];
  return payload;
}

Map<String, Object?> sampleTeacherLearnerDetailPayload() {
  return <String, Object?>{
    'learner': <String, Object?>{
      'user_id': '33333333-3333-4333-8333-333333333333',
      'display_name': 'Alex',
      'email': 'demo-88174ee@example.invalid',
    },
    'course': <String, Object?>{
      'course_id': '22222222-2222-4222-8222-222222222222',
      'slug': 'grounding',
      'title': 'Grounding',
      'course_group_id': 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
      'group_position': 1,
    },
    'enrollment': <String, Object?>{
      'enrollment_id': '44444444-4444-4444-8444-444444444444',
      'source': 'purchase',
      'granted_at': '2026-06-01T08:00:00Z',
      'drip_started_at': '2026-06-01T08:00:00Z',
      'current_unlock_position': 1,
      'next_unlock_at': '2026-06-15T08:00:00Z',
    },
    'course_access': <String, Object?>{
      'can_access': true,
      'required_enrollment_source': 'purchase',
      'is_in_drip': true,
    },
    'progress_summary': <String, Object?>{
      'completed_lesson_count': 1,
      'total_lesson_count': 4,
      'available_lesson_count': 2,
      'percent': 25,
      'last_activity_at': '2026-06-13T12:00:00Z',
      'state': 'in_progress',
    },
    'lesson_timeline': <Object?>[
      <String, Object?>{
        'lesson_id': '55555555-5555-4555-8555-555555555554',
        'title': 'Ground',
        'position': 1,
        'availability': 'unlocked',
        'progression': 'completed',
        'completed_at': '2026-06-13T12:00:00Z',
      },
      <String, Object?>{
        'lesson_id': '55555555-5555-4555-8555-555555555555',
        'title': 'Breath',
        'position': 2,
        'availability': 'unlocked',
        'progression': 'current',
        'completed_at': null,
      },
      <String, Object?>{
        'lesson_id': '55555555-5555-4555-8555-555555555556',
        'title': 'Center',
        'position': 3,
        'availability': 'locked',
        'progression': 'upcoming',
        'completed_at': null,
      },
    ],
    'continue_learning': <String, Object?>{
      'status': 'available',
      'target': <String, Object?>{
        'lesson_id': '55555555-5555-4555-8555-555555555555',
        'course_id': '22222222-2222-4222-8222-222222222222',
      },
      'last_opened_at': '2026-06-14T09:00:00Z',
      'update_source': 'lesson_view',
    },
    'latest_completion': <String, Object?>{
      'completion_id': '66666666-6666-4666-8666-666666666666',
      'lesson_id': '55555555-5555-4555-8555-555555555554',
      'completed_at': '2026-06-13T12:00:00Z',
      'completion_source': 'learner',
    },
    'course_family_next_step': <String, Object?>{
      'outcome': 'blocked',
      'reason_code': 'next_course_locked',
      'target_course_id': '77777777-7777-4777-8777-777777777777',
      'target_lesson_id': '88888888-8888-4888-8888-888888888888',
      'blocked_reason': <String, Object?>{'code': 'next_course_locked'},
      'evidence': <String, Object?>{'evaluated_at_omitted_reason': 'test'},
    },
    'attention': <Object?>[
      <String, Object?>{
        'attention_id': 'detail-info-signal',
        'severity': 'info',
        'code': 'lesson_drip_locked',
        'learner_id': '33333333-3333-4333-8333-333333333333',
        'course_id': '22222222-2222-4222-8222-222222222222',
        'lesson_id': '55555555-5555-4555-8555-555555555556',
        'source_authority': 'teacher_operations_projection',
        'reason_code': 'learner_has_locked_lessons',
        'message_text_id': 'teacher_operations.attention.lesson_drip_locked',
        'retry_after': '2026-06-15T08:00:00Z',
        'evidence': <String, Object?>{'current_unlock_position': 1},
        'allowed_actions': <Object?>[],
      },
      <String, Object?>{
        'attention_id': 'detail-blocked-signal',
        'severity': 'blocked',
        'code': 'course_family_progression_blocked',
        'learner_id': '33333333-3333-4333-8333-333333333333',
        'course_id': '22222222-2222-4222-8222-222222222222',
        'source_authority': 'teacher_operations_projection',
        'reason_code': 'next_course_locked',
        'evidence': <String, Object?>{'outcome': 'blocked'},
        'allowed_actions': <Object?>[],
      },
      <String, Object?>{
        'attention_id': 'detail-action-signal',
        'severity': 'action_needed',
        'code': 'intro_selection_locked',
        'learner_id': '33333333-3333-4333-8333-333333333333',
        'course_id': '22222222-2222-4222-8222-222222222222',
        'source_authority': 'teacher_operations_projection',
        'reason_code': 'intro_selection_locked',
        'evidence': <String, Object?>{},
        'allowed_actions': <Object?>[],
      },
    ],
    'actions': <Object?>[
      <String, Object?>{
        'action': 'open_learner_detail',
        'enabled': true,
        'target': <String, Object?>{
          'learner_id': '33333333-3333-4333-8333-333333333333',
          'course_id': '22222222-2222-4222-8222-222222222222',
        },
        'route_path':
            '/teacher/operations/learners/33333333-3333-4333-8333-333333333333/courses/22222222-2222-4222-8222-222222222222',
        'authority_note': 'Read-only teacher projection detail endpoint.',
      },
      <String, Object?>{
        'action': 'open_lesson_preview',
        'enabled': true,
        'target': <String, Object?>{
          'course_id': '22222222-2222-4222-8222-222222222222',
          'lesson_id': '55555555-5555-4555-8555-555555555555',
        },
        'route_path':
            '/studio/lessons/55555555-5555-4555-8555-555555555555/content',
        'authority_note': 'Existing Studio lesson content read surface.',
      },
      <String, Object?>{
        'action': 'create_direct_access_grant',
        'enabled': true,
        'target': <String, Object?>{
          'learner_id': '33333333-3333-4333-8333-333333333333',
          'course_id': '22222222-2222-4222-8222-222222222222',
        },
        'reason': 'purchase_course_available',
        'route_path': '/studio/direct-access-grants',
        'authority_note': 'Descriptor only.',
      },
    ],
    'sources': <Object?>[
      <String, Object?>{
        'source': 'teacher_operations_projection',
        'authority': 'teacher_operations_projection',
        'module_path': 'backend.app.services.teacher_operations_projection',
        'symbol': 'build_teacher_learner_detail_projection',
        'note': 'Read-only learner detail.',
      },
    ],
  };
}

Map<String, Object?> nullableTeacherLearnerDetailPayload() {
  final payload = Map<String, Object?>.from(
    sampleTeacherLearnerDetailPayload(),
  );
  payload['continue_learning'] = null;
  payload['latest_completion'] = null;
  payload['course_family_next_step'] = null;
  return payload;
}
