import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/assessments/data/assessment_presentation.dart';
import 'package:aveli/features/practice/data/practice_read_support.dart';
import 'package:aveli/features/practice/student/student_models.dart';

class PracticeMaterialDefinition {
  PracticeMaterialDefinition({
    required this.familyId,
    required this.versionRef,
    required this.roundRef,
    required this.method,
    required this.templateRef,
    required this.templateLabel,
    required this.pdfRefs,
    required this.pdfLabels,
    required this.presentation,
  }) {
    for (final id in [familyId, versionRef, if (roundRef != null) roundRef!]) {
      studentId(id);
    }
    if (pdfRefs.length != pdfLabels.length ||
        pdfRefs.toSet().length != pdfRefs.length) {
      throw StateError('Invalid material references');
    }
    for (final ref in pdfRefs) {
      studentId(ref);
    }
    practiceString(method);
    practiceString(templateRef);
    practiceString(templateLabel);
  }

  factory PracticeMaterialDefinition.fromRequirements(Object? raw) {
    final d = practiceMap(raw), state = d['read_state'];
    if (state != 'pinned' && state != 'preview') {
      throw StateError('Material requires an exact preview or pin');
    }
    final preview = state == 'preview';
    final version = studentId(
      d[preview
          ? 'requirements_version_preview_ref'
          : 'requirements_version_ref'],
    );
    final definition = practiceMap(
      d[preview ? 'practice_definition_preview' : 'practice_definition'],
    );
    final m = practiceMap(definition['material']);
    practiceClosed(m, {
      'content_ref',
      'method_text',
      'pdf_template_refs',
      'reflection_template_ref',
      'reference_presentation',
      'presentation',
    });
    if (m['content_ref'] != version) {
      throw StateError('Material version mismatch');
    }
    final refs = practiceMap(m['reference_presentation']);
    practiceClosed(refs, {'pdf_templates', 'reflection_template'});
    final template = practiceMap(refs['reflection_template']);
    practiceClosed(template, {'ref', 'presentation'});
    if (template['ref'] != m['reflection_template_ref']) {
      throw StateError('Template mismatch');
    }
    final pdfRefs = practiceList(
      m['pdf_template_refs'],
    ).map(studentId).toList();
    final labels = practiceList(
      refs['pdf_templates'],
    ).map(practiceMap).toList();
    if (labels.length != pdfRefs.length) throw StateError('PDF list mismatch');
    final pdfLabels = <String>[];
    for (var i = 0; i < labels.length; i++) {
      practiceClosed(labels[i], {'ref', 'presentation'});
      if (labels[i]['ref'] != pdfRefs[i]) {
        throw StateError('PDF order mismatch');
      }
      pdfLabels.add(
        practicePresentation(
          labels[i]['presentation'],
          requiredFields: {'label'},
        ).text('label'),
      );
    }
    return PracticeMaterialDefinition(
      familyId: studentId(d['course_family_id']),
      versionRef: version,
      roundRef: preview ? null : studentId(d['qualification_round_ref']),
      method: practiceString(m['method_text']),
      templateRef: practiceString(template['ref']),
      templateLabel: practicePresentation(
        template['presentation'],
        requiredFields: {'label'},
      ).text('label'),
      pdfRefs: List.unmodifiable(pdfRefs),
      pdfLabels: List.unmodifiable(pdfLabels),
      presentation: practicePresentation(
        m['presentation'],
        requiredFields: {'title', 'body'},
      ),
    );
  }
  final String familyId, versionRef, method, templateRef, templateLabel;
  final String? roundRef;
  final List<String> pdfRefs, pdfLabels;
  final SurfacePresentation presentation;
  String get identity => '$familyId/$roundRef/$versionRef';
  Map<String, String> get query => {
    roundRef == null
            ? 'requirements_version_preview_ref'
            : 'requirements_version_ref':
        versionRef,
  };
  String path(String materialRef) =>
      '/course-families/${Uri.encodeComponent(familyId)}/'
      '${roundRef == null ? 'diploma-requirements' : 'qualification-rounds/${Uri.encodeComponent(roundRef!)}'}'
      '/practice-materials/${Uri.encodeComponent(materialRef)}';
  String contentPath(String ref) =>
      Uri(path: '${path(ref)}/content', queryParameters: query).toString();
}

class PracticePdfRead {
  PracticePdfRead(
    Object? raw,
    PracticeMaterialDefinition definition,
    String ref,
  ) {
    final d = practiceMap(raw);
    practiceClosed(d, {
      'course_family_id',
      'material_ref',
      'kind',
      'media',
      'actions',
      'presentation',
      'text_bundles',
    });
    if (!definition.pdfRefs.contains(ref) ||
        d['course_family_id'] != definition.familyId ||
        d['material_ref'] != ref ||
        d['kind'] != 'pdf_template') {
      throw StateError('Wrong PDF identity');
    }
    final media = practiceMap(d['media']);
    practiceClosed(media, {'media_id', 'state', 'resolved_url'});
    if (media['media_id'] != ref || media['state'] != 'ready') {
      throw StateError('PDF is not ready');
    }
    endpoint = practiceString(media['resolved_url']);
    final expected = '${definition.path(ref)}/content';
    final uri = Uri.parse(endpoint);
    if (uri.hasScheme ||
        uri.hasAuthority ||
        uri.hasFragment ||
        uri.path != expected ||
        uri.queryParametersAll.length != 1 ||
        uri.queryParametersAll[definition.query.keys.single]?.length != 1 ||
        uri.queryParameters[definition.query.keys.single] !=
            definition.versionRef) {
      throw StateError('PDF target escaped its exact requirements');
    }
    final actions = practiceList(d['actions']);
    if (actions.length != 1) throw StateError('Invalid PDF actions');
    final action = practiceMap(actions.single),
        target = practiceMap(action['target']);
    practiceClosed(action, {'kind', 'target', 'presentation'});
    practiceClosed(target, {'method', 'href'});
    if (action['kind'] != 'open_pdf' ||
        target['method'] != 'GET' ||
        target['href'] != endpoint) {
      throw StateError('PDF action mismatch');
    }
    label = practicePresentation(
      action['presentation'],
      requiredFields: {'label'},
    ).text('label');
    title = practicePresentation(
      d['presentation'],
      requiredFields: {'title', 'body'},
    ).text('title');
    text = practiceBundle(raw, 'practice.material.v1');
  }
  late final String endpoint, label, title;
  late final SurfaceTextBundle text;
}

class PracticeTemplateRead {
  PracticeTemplateRead(Object? raw, PracticeMaterialDefinition definition) {
    final d = practiceMap(raw);
    practiceClosed(d, {
      'course_family_id',
      'material_ref',
      'kind',
      'template',
      'media',
      'actions',
      'presentation',
      'text_bundles',
    });
    if (d['media'] != null || practiceList(d['actions']).isNotEmpty) {
      throw StateError('Template cannot authorize a file');
    }
    template = StudentTemplate(
      raw,
      familyId: definition.familyId,
      templateRef: definition.templateRef,
    );
    presentation = practicePresentation(
      d['presentation'],
      requiredFields: {'title', 'body'},
    );
    final t = practiceMap(d['template']);
    restricted = practiceBool(t['fields_restricted']);
    restriction = restricted
        ? practicePresentation(t['restricted_presentation']).text('body')
        : null;
    text = practiceBundle(raw, 'practice.material.v1');
  }
  late final StudentTemplate template;
  late final SurfacePresentation presentation;
  late final SurfaceTextBundle text;
  late final bool restricted;
  late final String? restriction;
}
