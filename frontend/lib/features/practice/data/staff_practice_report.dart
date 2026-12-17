import 'package:dio/dio.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart'
    show SurfaceTextBundle;
import 'practice_read_support.dart';

class StaffPracticeReportTarget {
  const StaffPracticeReportTarget({
    required this.caseRef,
    required this.reportRef,
    required this.revisionRef,
  });
  final String caseRef, reportRef, revisionRef;
  @override
  bool operator ==(Object other) =>
      other is StaffPracticeReportTarget &&
      caseRef == other.caseRef &&
      reportRef == other.reportRef &&
      revisionRef == other.revisionRef;
  @override
  int get hashCode => Object.hash(caseRef, reportRef, revisionRef);
  @override
  String toString() => 'StaffPracticeReportTarget';
}

class StaffPracticeReport {
  StaffPracticeReport(Object? raw, StaffPracticeReportTarget target) {
    final envelope = practiceMap(raw), data = practiceMap(envelope['data']);
    practiceClosed(envelope, {'data', 'text_bundles'});
    practiceClosed(data, {
      'schema',
      'case_ref',
      'report_ref',
      'revision_ref',
      'template_ref',
      'saved_at',
      'variant_id',
      'variant_label',
      'fields',
      'fields_restricted',
      'restricted_presentation',
      'presentation',
      'actions',
    });
    if (data['schema'] != 'C3_STAFF_REFLECTION_READ_V1' ||
        data['case_ref'] != target.caseRef ||
        data['report_ref'] != target.reportRef ||
        data['revision_ref'] != target.revisionRef ||
        !currentHiPracticeTemplates.contains(data['template_ref']) ||
        practiceList(data['actions']).isNotEmpty) {
      throw StateError('Staff report target or schema mismatch');
    }
    practiceString(
      data['saved_at'],
    ); // Machine instant is deliberately not formatted client-side.
    practiceString(data['variant_id']);
    final body = practiceMap(data['presentation']);
    const bodyKeys = {
      'title',
      'body',
      'optional',
      'privacy',
      'readers',
      'storage',
    };
    practiceClosed(body, bodyKeys);
    final fields = practiceList(data['fields'])
        .map((raw) {
          final f = practiceMap(raw);
          practiceClosed(f, {'field_id', 'label', 'help', 'value'});
          if (!f.containsKey('value')) {
            throw StateError('Missing staff field value');
          }
          return PracticeReadField(
            id: practiceString(f['field_id']),
            label: practiceString(f['label']),
            help: practiceString(f['help']),
            value: practiceNullableString(f['value']),
          );
        })
        .toList(growable: false);
    if (fields.isEmpty ||
        fields.map((e) => e.id).toSet().length != fields.length) {
      throw StateError('Empty or duplicate staff projection');
    }
    final restricted = practiceBool(data['fields_restricted']);
    if (!restricted && data.containsKey('restricted_presentation')) {
      throw StateError('Unexpected staff restriction');
    }
    if (restricted) {
      practiceClosed(practiceMap(data['restricted_presentation']), {'body'});
    }
    text = practiceBundle(raw, 'practice.operator.v1');
    content = PracticeReportContent(
      presentation: practicePresentation(body, requiredFields: bodyKeys),
      fields: List.unmodifiable(fields),
      variantLabel: practiceString(data['variant_label']),
      restricted: restricted
          ? practicePresentation(data['restricted_presentation']).text('body')
          : null,
    );
  }
  late final SurfaceTextBundle text;
  late final PracticeReportContent content;
}

class StaffPracticeReportRepository {
  StaffPracticeReportRepository({required this.client});
  final Dio client;
  Future<SurfaceTextBundle> bootstrap({CancelToken? cancelToken}) =>
      practiceBootstrap(client, cancelToken: cancelToken);
  Future<StaffPracticeReport> read(
    StaffPracticeReportTarget target, {
    CancelToken? cancelToken,
  }) async {
    try {
      for (final ref in [
        target.caseRef,
        target.reportRef,
        target.revisionRef,
      ]) {
        practiceString(ref);
      }
      final data = await practiceGet(
        client,
        '/practice/report-access/cases/${Uri.encodeComponent(target.caseRef)}/reports/${Uri.encodeComponent(target.reportRef)}/revisions/${Uri.encodeComponent(target.revisionRef)}',
        cancelToken: cancelToken,
      );
      return StaffPracticeReport(data, target);
    } on StateError {
      throw const PracticeReadFailure(technical: true);
    }
  }
}
