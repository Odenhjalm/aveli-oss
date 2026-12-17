import 'package:dio/dio.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart'
    show SurfaceTextBundle;
import 'package:aveli/features/assessments/data/assessment_presentation.dart';
import 'package:aveli/features/practice/data/practice_read_support.dart';

class StudioPracticeAction {
  StudioPracticeAction(Object? raw, String family, String booking) {
    final data = practiceMap(raw),
        target = practiceMap(practiceMap(raw)['target']);
    practiceClosed(data, {'kind', 'target', 'presentation'});
    practiceClosed(target, {'course_family_id', 'booking_ref'});
    if (data['kind'] != 'view_teacher_reflection' ||
        target['course_family_id'] != family ||
        target['booking_ref'] != booking) {
      throw StateError('Unexpected practice action target');
    }
    label = practicePresentation(
      data['presentation'],
      requiredFields: {'label'},
    ).text('label');
  }
  late final String label;
}

class StudioPracticeItem {
  StudioPracticeItem(Object? raw, String family) {
    familyId = family;
    final data = practiceMap(raw);
    booking = practiceString(data['booking_ref']);
    round = practiceString(data['qualification_round_ref']);
    student = practiceIdentity(
      data['student_display_name'],
      data['student_name_presentation'],
    );
    recipient = practiceIdentity(
      data['recipient_display_name'],
      data['recipient_name_presentation'],
    );
    schedule = practiceString(data['schedule_display']);
    practiceBool(data['own_teacher_recipient']);
    practiceBool(data['mutual_confirmation']);
    relationships = List.unmodifiable(
      practiceList(
        data['relationship_presentations'],
      ).map((v) => practicePresentation(v).text('body')),
    );
    final qualification = practiceMap(data['qualification']);
    final state = practiceString(qualification['state']);
    if (!{
      'pending_practice',
      'issued',
      'revoked',
      'unavailable',
    }.contains(state)) {
      throw StateError('Unknown practice status');
    }
    status = practicePresentation(qualification['presentation']).text('body');
    final progress = <String>[];
    if (state != 'unavailable') {
      final value = practiceMap(qualification['qualification_progress']);
      practiceBool(value['fulfilled']);
      progress.add(practicePresentation(value['presentation']).text('body'));
      final policy = value['qualification_policy_kind'];
      if (policy == 'qualified_recipients_or_teacher_v1') {
        for (final key in ['diploma_peers', 'teacher']) {
          final branch = practiceMap(value[key]);
          _count(branch['qualified_count']);
          if (branch['required_count'] != (key == 'teacher' ? 1 : 3)) {
            throw StateError('Unexpected policy count');
          }
          progress.add(
            practicePresentation(branch['presentation']).text('body'),
          );
        }
      } else if (policy == 'legacy_recipient_count_v1') {
        _count(value['counted_recipient_count']);
        _count(value['required_count'], positive: true);
      } else if (policy == 'teacher_set_recipient_count_v1') {
        _count(value['approved_recipient_count']);
        _count(value['required_count'], positive: true);
        practiceBool(value['teacher_approved']);
        progress.add(
          practicePresentation(value['progress_presentation']).text('body'),
        );
      } else {
        throw StateError('Unknown practice qualification policy');
      }
    }
    progressTexts = List.unmodifiable(progress);
    outcome = data['session_outcome'] == null
        ? null
        : StudioPracticeOutcome(data['session_outcome']);
    approval = data['practice_approval'] == null
        ? null
        : StudioPracticeApproval(data['practice_approval'], family, round);
    actions = List.unmodifiable(
      practiceList(
        data['actions'],
      ).map((v) => StudioPracticeAction(v, family, booking)),
    );
    if (actions.length > 1) throw StateError('Duplicate practice action');
  }
  late final String familyId,
      booking,
      round,
      student,
      recipient,
      schedule,
      status;
  late final List<String> relationships, progressTexts;
  late final List<StudioPracticeAction> actions;
  late final StudioPracticeOutcome? outcome;
  late final StudioPracticeApproval? approval;
}

class StudioPracticeOutcome {
  StudioPracticeOutcome(Object? raw) {
    final data = practiceMap(raw);
    practiceClosed(data, {
      'result',
      'reason_codes',
      'recipient_qualified',
      'presentation',
    });
    result = practiceString(data['result']);
    if (!{
      'approved',
      'failed',
      'awaiting_response',
      'withdrawn',
    }.contains(result)) {
      throw StateError('Unknown session outcome');
    }
    final codes = practiceList(data['reason_codes']);
    const allowedReasons = {
      'session_not_held',
      'not_recommended',
      'family_attestation_missing',
      'duration_mismatch',
    };
    if (codes.any((code) => !allowedReasons.contains(code)) ||
        codes.toSet().length != codes.length) {
      throw StateError('Unknown or duplicate session reason');
    }
    practiceBool(data['recipient_qualified']);
    final presentation = practiceMap(data['presentation']);
    label = practiceString(presentation['label']);
    reasons = List.unmodifiable(
      practiceList(presentation['reasons']).map(practiceString),
    );
    if (reasons.length != codes.length ||
        (result == 'failed') != codes.isNotEmpty) {
      throw StateError('Outcome reasons differ');
    }
    counting = practiceNullableString(presentation['counting']);
  }
  late final String result, label;
  late final List<String> reasons;
  late final String? counting;
  bool get failed => result == 'failed';
}

class StudioPracticeApproval {
  StudioPracticeApproval(Object? raw, String family, String round) {
    final data = practiceMap(raw), target = practiceMap(data['target']);
    practiceClosed(data, {'kind', 'target', 'presentation'});
    practiceClosed(target, {'course_family_id', 'qualification_round_ref'});
    if (data['kind'] != 'approve_practice' ||
        target['course_family_id'] != family ||
        target['qualification_round_ref'] != round) {
      throw StateError('Unexpected approval target');
    }
    final presentation = practiceMap(data['presentation']);
    label = practiceString(presentation['label']);
    confirm = practiceString(presentation['confirm']);
  }
  late final String label, confirm;
}

void _count(Object? value, {bool positive = false}) {
  if (value is! int || value < (positive ? 1 : 0)) {
    throw StateError('Invalid server practice count');
  }
}

class StudioPracticeRead {
  StudioPracticeRead(Object? raw, String family) {
    final envelope = practiceMap(raw), data = practiceMap(envelope['data']);
    text = practiceBundle(raw, 'practice.studio.v1');
    presentation = practicePresentation(
      data['presentation'],
      requiredFields: {'title', 'body'},
    );
    items = List.unmodifiable(
      practiceList(data['items']).map((v) => StudioPracticeItem(v, family)),
    );
    if (items.map((e) => e.booking).toSet().length != items.length) {
      throw StateError('Duplicate practice row');
    }
    cursor = practiceNullableString(data['next_cursor']);
    more = cursor == null
        ? null
        : practiceString(practiceMap(data['list_presentation'])['more_label']);
  }
  late final SurfaceTextBundle text;
  late final SurfacePresentation presentation;
  late final List<StudioPracticeItem> items;
  late final String? cursor, more;
}

class StudioPracticeReport {
  StudioPracticeReport(
    Object? raw, {
    required String booking,
    required String round,
  }) {
    final data = practiceMap(practiceMap(raw)['data']);
    text = practiceBundle(raw, 'practice.studio.v1');
    if (data['booking_ref'] != booking ||
        data['qualification_round_ref'] != round ||
        practiceList(data['actions']).isNotEmpty) {
      throw StateError('Report target mismatch');
    }
    final template = practiceString(data['template_ref']);
    final isV2 = data['schema'] == 'C3_FAMILY_REFLECTION_VIEW_V2';
    if (data['schema'] != null && !isV2) {
      throw StateError('Unknown teacher report schema');
    }
    final hi = currentHiPracticeTemplates.contains(template);
    final revision = practiceNullableString(data['revision_ref']);
    final savedAt = practiceNullableString(data['saved_at']);
    if ((revision == null) != (savedAt == null)) {
      throw StateError('Invalid report revision');
    }
    student = practiceIdentity(
      data['student_display_name'],
      data['student_name_presentation'],
    );
    final required = <String>{
      'title',
      'body',
      if (isV2) ...['optional', 'privacy', 'readers'],
      if (hi) 'storage',
    };
    final presentation = practicePresentation(
      data['presentation'],
      requiredFields: required,
    );
    final fields = practiceList(data['fields'])
        .map((raw) {
          final f = practiceMap(raw);
          if (!{'read_only', 'editable'}.contains(f['access'])) {
            throw StateError('Closed report field');
          }
          return PracticeReadField(
            id: practiceString(f['field_id']),
            label: practiceString(f['label']),
            help: isV2 ? practiceString(f['help']) : null,
            value: practiceNullableString(f['value']),
            valuePresentation: f['value_presentation'] == null
                ? null
                : practicePresentation(f['value_presentation']).text('body'),
          );
        })
        .toList(growable: false);
    if (fields.map((e) => e.id).toSet().length != fields.length) {
      throw StateError('Duplicate report field');
    }
    final restricted = practiceBool(data['fields_restricted']);
    if (!restricted && data['restricted_presentation'] != null) {
      throw StateError('Unexpected restriction text');
    }
    content = PracticeReportContent(
      presentation: presentation,
      fields: List.unmodifiable(fields),
      variantLabel: isV2 ? practiceNullableString(data['variant_label']) : null,
      restricted: restricted
          ? practicePresentation(data['restricted_presentation']).text('body')
          : null,
    );
  }
  late final String student;
  late final SurfaceTextBundle text;
  late final PracticeReportContent content;
}

class StudioPracticeRepository {
  StudioPracticeRepository({required this.client});
  final Dio client;
  Future<StudioPracticeRead> read(
    String family, {
    String? cursor,
    CancelToken? cancelToken,
  }) async {
    try {
      return StudioPracticeRead(
        await practiceGet(
          client,
          '/studio/course-families/${Uri.encodeComponent(family)}/practice',
          query: cursor == null ? null : {'cursor': cursor},
          cancelToken: cancelToken,
        ),
        family,
      );
    } on StateError {
      throw const PracticeReadFailure(technical: true);
    }
  }

  Future<String> approve(
    String family,
    StudioPracticeItem item,
    String commandId,
  ) async {
    if (item.approval == null || item.familyId != family) {
      throw const PracticeReadFailure(technical: true);
    }
    try {
      final raw = await practicePost(
        client,
        '/studio/course-families/${Uri.encodeComponent(family)}/practice/rounds/${Uri.encodeComponent(item.round)}/approval',
        {'command_id': commandId},
      );
      final data = practiceMap(practiceMap(raw)['data']);
      if (data['qualification_round_ref'] != item.round) {
        throw StateError('Approval target mismatch');
      }
      practiceString(data['approval_ref']);
      practiceString(data['approved_at']);
      practiceBool(data['diploma_issued']);
      return practicePresentation(data['presentation']).text('body');
    } on StateError {
      throw const PracticeReadFailure(technical: true);
    }
  }

  Future<StudioPracticeReport> report(
    String family,
    StudioPracticeItem item, {
    CancelToken? cancelToken,
  }) async {
    if (item.actions.isEmpty || item.familyId != family) {
      throw const PracticeReadFailure(technical: true);
    }
    try {
      return StudioPracticeReport(
        await practiceGet(
          client,
          '/studio/course-families/${Uri.encodeComponent(family)}/practice/bookings/${Uri.encodeComponent(item.booking)}/reflection',
          cancelToken: cancelToken,
        ),
        booking: item.booking,
        round: item.round,
      );
    } on StateError {
      throw const PracticeReadFailure(technical: true);
    }
  }
}
