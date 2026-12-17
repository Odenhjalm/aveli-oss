import 'assessment_presentation.dart';

class AssessmentReviewState {
  AssessmentReviewState.fromResponse(Object? raw) {
    rejectReviewSecrets(raw);
    final row = _map(raw);
    submissionId = row['submission_id'] as String?;
    state = row['state'] as String?;
    if (state != null &&
        !const {
          'requested',
          'approved',
          'withdrawn',
          'returned',
          'invalidated',
          'published',
        }.contains(state)) {
      throw StateError('Invalid review state');
    }
    revision = _string(row['review_revision']);
    if (!RegExp(r'^[a-f0-9]{64}$').hasMatch(revision)) {
      throw StateError('Invalid review revision');
    }
    if (row['editable'] is! bool || row['actions'] is! List) {
      throw StateError('Missing review authority');
    }
    editable = row['editable'] as bool;
    actions = Set.unmodifiable((row['actions'] as List).map(_string));
    if (!const {
      'request',
      'withdraw',
      'approve',
      'return',
      'publish',
    }.containsAll(actions)) {
      throw StateError('Unknown review action');
    }
    if (state != null && submissionId == null) {
      throw StateError('Missing review submission');
    }
    reason = row['reason'] as String?;
    presentation = SurfacePresentation.fromResponse(row['presentation'] ?? {});
  }
  late final String revision;
  late final String? submissionId, state, reason;
  late final bool editable;
  late final Set<String> actions;
  late final SurfacePresentation presentation;
  bool allows(String action) => actions.contains(action);
  Map<String, Object?> command(String commandId) => {
    'command_id': commandId,
    'expected_review_revision': revision,
  };
  Map<String, Object?> publishCommand(String commandId) {
    if (submissionId == null || !allows('publish')) {
      throw StateError('Review does not permit publication');
    }
    return {...command(commandId), 'submission_id': submissionId};
  }

  static AssessmentReviewState? optional(Object? raw) =>
      raw == null ? null : AssessmentReviewState.fromResponse(raw);
}

class AssessmentReviewNotice {
  AssessmentReviewNotice.fromResponse(Object? raw) {
    rejectReviewSecrets(raw);
    final row = _map(raw);
    eventId = _string(row['event_id']);
    submissionId = _string(row['submission_id']);
    eventType = _string(row['event_type']);
    target = _string(row['target']);
    final uri = Uri.tryParse(target);
    if (uri == null ||
        uri.hasScheme ||
        uri.hasAuthority ||
        !(uri.path == '/admin/assessments' ||
            RegExp(
              r'^/teacher/editor/assessments/[^/]+$',
            ).hasMatch(uri.path))) {
      throw StateError('Invalid review destination');
    }
    presentation = SurfacePresentation.fromResponse(
      {'message': _map(row['presentation'])['message']},
      requiredFields: const {'message'},
    );
  }
  late final String eventId, submissionId, eventType, target;
  late final SurfacePresentation presentation;
  static List<AssessmentReviewNotice> list(Object? raw) {
    if (raw == null) return const [];
    if (raw is! List) throw StateError('Invalid review notices');
    return List.unmodifiable(raw.map(AssessmentReviewNotice.fromResponse));
  }
}

void rejectReviewSecrets(Object? value) {
  if (value is Map) {
    if (value.keys.any(
      const {
        'snapshot',
        'correct',
        'correct_options',
        'answer_keys',
        'keys',
        'answers',
      }.contains,
    )) {
      throw StateError('Private review data');
    }
    value.values.forEach(rejectReviewSecrets);
  } else if (value is List) {
    value.forEach(rejectReviewSecrets);
  }
}

Map<String, Object?> _map(Object? raw) {
  if (raw is! Map) throw StateError('Missing review object');
  return Map<String, Object?>.from(raw);
}

String _string(Object? value) {
  if (value is! String || value.trim().isEmpty) {
    throw StateError('Missing review string');
  }
  return value;
}
