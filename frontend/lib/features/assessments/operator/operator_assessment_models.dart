import 'package:aveli/features/assessments/data/assessment_review_models.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/assessments/data/assessment_presentation.dart';

const operatorPrefix = 'assessment.operator.';

Map<String, Object?> operatorMap(Object? value) {
  if (value is! Map) throw StateError('Missing operator object');
  return Map<String, Object?>.from(value);
}

String operatorString(Object? value) {
  if (value is! String || value.trim().isEmpty) {
    throw StateError('Missing operator string');
  }
  return value;
}

int operatorInt(Object? value) {
  if (value is! int) throw StateError('Missing operator integer');
  return value;
}

List<Object?> operatorList(Object? value) {
  if (value is! List) throw StateError('Missing operator list');
  return value.cast<Object?>();
}

SurfaceTextBundle operatorTexts(Map<String, Object?> row) =>
    SurfaceTextBundle.parseRequired(
      row['text_bundles'],
      bundleIds: const {'assessment.operator.v1'},
    );

void _rejectPrivate(Object? value) {
  if (value is Map) {
    const forbidden = {
      'snapshot',
      'correct',
      'correct_options',
      'answer_keys',
      'keys',
      'answers',
      'attempts',
      'email',
      'credentials',
    };
    if (value.keys.any(forbidden.contains)) {
      throw StateError('Private operator review field');
    }
    for (final child in value.values) {
      _rejectPrivate(child);
    }
  } else if (value is List) {
    for (final child in value) {
      _rejectPrivate(child);
    }
  }
}

class OperatorDefinition {
  OperatorDefinition.fromResponse(Object? raw) {
    final row = operatorMap(raw);
    familyId = operatorString(row['course_family_id']);
    title = operatorString(row['title']);
    updatedAt = operatorString(row['updated_at']);
    if (DateTime.tryParse(updatedAt) == null) {
      throw StateError('Invalid definition revision');
    }
    approved = row['title_status'] == 'approved';
    presentation = SurfacePresentation.fromResponse(
      row['presentation'],
      requiredFields: const {'proposed_title'},
    );
  }
  late final String familyId, title, updatedAt;
  late final bool approved;
  late final SurfacePresentation presentation;
  Map<String, Object?> get approvalRequest => {
    'expected_title': title,
    'expected_definition_updated_at': updatedAt,
  };
}

class OperatorVersion {
  OperatorVersion.fromResponse(Object? raw) {
    final row = operatorMap(raw);
    number = operatorInt(row['version']);
    presentation = SurfacePresentation.fromResponse(
      row['presentation'],
      requiredFields: const {'status'},
    );
  }
  late final int number;
  late final SurfacePresentation presentation;
}

class OperatorFamily {
  OperatorFamily.fromResponse(Object? raw) {
    final row = operatorMap(raw);
    familyId = operatorString(operatorMap(row['course_family'])['id']);
    assessmentId = row['assessment'] == null
        ? null
        : operatorString(operatorMap(row['assessment'])['id']);
    teacherName = operatorMap(row['teacher'])['display_name'] as String?;
    definition = row['definition'] == null
        ? null
        : OperatorDefinition.fromResponse(row['definition']);
    versions = operatorList(
      row['versions'],
    ).map(OperatorVersion.fromResponse).toList(growable: false);
    presentation = SurfacePresentation.fromResponse(
      row['presentation'],
      requiredFields: const {'title'},
    );
  }
  late final String familyId;
  late final String? assessmentId, teacherName;
  late final OperatorDefinition? definition;
  late final List<OperatorVersion> versions;
  late final SurfacePresentation presentation;
}

class OperatorInventory {
  OperatorInventory.fromResponse(Object? raw) {
    _rejectPrivate(raw);
    final row = operatorMap(raw);
    items = operatorList(
      row['items'],
    ).map(OperatorFamily.fromResponse).toList(growable: false);
    nextCursor = row['next_cursor'] as String?;
    presentation = SurfacePresentation.fromResponse(
      row['presentation'],
      requiredFields: const {'label'},
    );
    text = operatorTexts(row);
    notices = AssessmentReviewNotice.list(row['review_notices']);
  }
  late final List<AssessmentReviewNotice> notices;
  late final List<OperatorFamily> items;
  late final String? nextCursor;
  late final SurfacePresentation presentation;
  late final SurfaceTextBundle text;
}

class OperatorQuestion {
  OperatorQuestion.fromResponse(Object? raw) {
    _rejectPrivate(raw);
    final row = operatorMap(raw);
    id = operatorString(row['id']);
    prompt = operatorString(row['prompt']);
    explanation = operatorString(row['explanation']);
    options = operatorList(row['options'])
        .map((value) {
          if (value is bool) return value;
          return operatorString(value);
        })
        .toList(growable: false);
    sourceText = row['source_text'] as String?;
    presentation = SurfacePresentation.fromResponse(
      row['presentation'] ?? <String, Object?>{},
      requiredFields: options.any((value) => value is bool)
          ? const {'label'}
          : const {},
    );
  }
  late final String id, prompt, explanation;
  late final String? sourceText;
  late final List<Object> options;
  late final SurfacePresentation presentation;
}

class OperatorReview {
  OperatorReview.fromResponse(Object? raw) {
    _rejectPrivate(raw);
    final row = operatorMap(raw);
    assessmentId = operatorString(operatorMap(row['assessment'])['id']);
    version = OperatorVersion.fromResponse(row['version']);
    definition = row['definition'] == null
        ? null
        : OperatorDefinition.fromResponse(row['definition']);
    questions = operatorList(
      row['questions'],
    ).map(OperatorQuestion.fromResponse).toList(growable: false);
    revision = operatorString(row['review_revision']);
    if (!RegExp(r'^[a-f0-9]{64}$').hasMatch(revision)) {
      throw StateError('Invalid review revision');
    }
    requiredCount = operatorInt(row['review_required_count']);
    review = AssessmentReviewState.optional(row['review']);
    if (review != null && review!.revision != revision) {
      throw StateError('Conflicting review revisions');
    }
    notices = AssessmentReviewNotice.list(row['review_notices']);
    if (row['approval_available'] is! bool ||
        row['quality_assurance_confirmed'] is! bool) {
      throw StateError('Missing operator state');
    }
    approvalAvailable =
        row['approval_available'] as bool && review?.allows('approve') == true;
    qualityAssuranceConfirmed = row['quality_assurance_confirmed'] as bool;
    refusals = operatorList(
      row['publication_refusal_details'],
    ).map(SurfaceRefusal.fromResponse).toList(growable: false);
    presentation = SurfacePresentation.fromResponse(
      row['presentation'],
      requiredFields: const {
        'title',
        'bank',
        'review_minimum',
        'approve_title',
      },
    );
    text = operatorTexts(row);
  }
  late final String assessmentId, revision;
  late final AssessmentReviewState? review;
  late final List<AssessmentReviewNotice> notices;
  late final OperatorVersion version;
  late final OperatorDefinition? definition;
  late final List<OperatorQuestion> questions;
  late final int requiredCount;
  late final bool approvalAvailable, qualityAssuranceConfirmed;
  late final List<SurfaceRefusal> refusals;
  late final SurfacePresentation presentation;
  late final SurfaceTextBundle text;
  Map<String, Object?> approvalRequest(
    Set<String> reviewed, {
    required String commandId,
  }) {
    final submission = review;
    if (submission == null || !submission.allows('approve')) {
      throw StateError('Missing submitted review');
    }
    return {
      'submission_id': submission.submissionId,
      'command_id': commandId,
      'review_revision': revision,
      'reviewed_question_ids': reviewed.toList(growable: false),
    };
  }
}

final _operatorBankBlankText = RegExp(
  r'^[\u0009-\u000d\u001c-\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]*$',
  unicode: true,
);

bool operatorBankTextIsBlank(String value) =>
    _operatorBankBlankText.hasMatch(value);

String _operatorBankRequiredText(Object? value) {
  if (value is! String || operatorBankTextIsBlank(value)) {
    throw StateError('Missing authored bank text');
  }
  return value;
}

class OperatorBankQuestion {
  OperatorBankQuestion({
    this.id,
    required this.position,
    this.kind = 'single',
    this.prompt = '',
    List<String>? options,
    this.explanation = '',
    Set<int>? correct,
  }) : options = options ?? List.filled(4, ''),
       correct = correct ?? <int>{};
  factory OperatorBankQuestion.fromResponse(Object? raw) {
    final row = operatorMap(raw);
    final explanation = row['explanation'];
    if (explanation is! String) {
      throw StateError('Missing Aveli question explanation string');
    }
    return OperatorBankQuestion(
      id: operatorString(row['id']),
      position: operatorInt(row['position']),
      kind: operatorString(row['kind']),
      prompt: _operatorBankRequiredText(row['prompt']),
      options: operatorList(
        row['options'],
      ).map(_operatorBankRequiredText).toList(),
      explanation: explanation,
      correct: operatorList(row['correct']).map(operatorInt).toSet(),
    );
  }
  final String? id;
  final int position;
  String kind, prompt, explanation;
  List<String> options;
  Set<int> correct;
  Map<String, Object?> toRequest() => {
    if (id != null) 'id': id,
    'position': position,
    'kind': kind,
    'prompt': prompt,
    'options': options,
    'explanation': explanation,
    'correct': correct.toList()..sort(),
  };
}

class OperatorBank {
  OperatorBank.fromResponse(Object? raw) {
    final row = operatorMap(raw);
    version = operatorInt(row['draft_version']);
    questions = operatorList(
      row['questions'],
    ).map(OperatorBankQuestion.fromResponse).toList();
    presentation = SurfacePresentation.fromResponse(
      row['presentation'],
      requiredFields: const {'status', 'publish_title', 'publish_body'},
    );
    text = operatorTexts(row);
  }
  late final int version;
  late final List<OperatorBankQuestion> questions;
  late final SurfacePresentation presentation;
  late final SurfaceTextBundle text;
}
