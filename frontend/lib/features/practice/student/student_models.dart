import 'package:aveli/features/assessments/data/assessment_models.dart'
    show SurfaceTextBundle;
import 'package:aveli/features/assessments/data/assessment_presentation.dart';
import 'package:aveli/features/practice/data/practice_read_support.dart';

String studentId(Object? value) {
  final id = practiceString(value);
  if (!RegExp(
    r'^[0-9a-fA-F]{8}-(?:[0-9a-fA-F]{4}-){3}[0-9a-fA-F]{12}$',
  ).hasMatch(id)) {
    throw StateError('Invalid practice identity');
  }
  return id;
}

int _count(Object? value, {bool positive = false}) {
  if (value is! int || value < (positive ? 1 : 0)) {
    throw StateError('Invalid count');
  }
  return value;
}

Map<String, Object?> studentData(Object? raw) =>
    practiceMap(practiceMap(raw)['data']);

class StudentAction {
  StudentAction(Object? raw, Map<String, Map<String, String>> offered) {
    final data = practiceMap(raw);
    practiceClosed(data, {'kind', 'target', 'presentation'});
    kind = practiceString(data['kind']);
    final expected = offered[kind];
    final target = practiceMap(data['target']);
    if (expected == null ||
        target.length != expected.length ||
        expected.entries.any((e) => target[e.key] != e.value)) {
      throw StateError('Action does not belong to this projection');
    }
    label = practicePresentation(
      data['presentation'],
      requiredFields: {'label'},
    ).text('label');
  }
  late final String kind, label;
}

List<StudentAction> studentActions(
  Object? raw,
  Map<String, Map<String, String>> offered,
) {
  final result = practiceList(
    raw,
  ).map((v) => StudentAction(v, offered)).toList();
  if (result.map((a) => a.kind).toSet().length != result.length) {
    throw StateError('Duplicate action');
  }
  return List.unmodifiable(result);
}

StudentAction? studentAction(List<StudentAction> actions, String kind) {
  for (final action in actions) {
    if (action.kind == kind) return action;
  }
  return null;
}

class StudentWorkspace {
  StudentWorkspace(
    Object? raw, {
    required String familyId,
    required String roundRef,
  }) {
    final data = studentData(raw);
    if (data['course_family_id'] != familyId ||
        data['qualification_round_ref'] != roundRef) {
      throw StateError('Workspace identity mismatch');
    }
    versionRef = studentId(data['requirements_version_ref']);
    durationMinutes = _count(data['required_duration_minutes'], positive: true);
    state = practiceString(data['state']);
    if (!{'pending_practice', 'issued', 'revoked'}.contains(state)) {
      throw StateError('Unknown workspace state');
    }
    presentation = practicePresentation(
      data['presentation'],
      requiredFields: {'title', 'body'},
    );
    text = practiceBundle(raw, 'practice.member.v1');
    final progress = practiceMap(data['qualification_progress']);
    fulfilled = practiceBool(progress['fulfilled']);
    final lines = [practicePresentation(progress['presentation']).text('body')];
    if (progress['qualification_policy_kind'] ==
        'qualified_recipients_or_teacher_v1') {
      for (final key in ['diploma_peers', 'teacher']) {
        final branch = practiceMap(progress[key]);
        _count(branch['qualified_count']);
        if (branch['required_count'] != (key == 'teacher' ? 1 : 3)) {
          throw StateError('Unknown qualification branch');
        }
        lines.add(practicePresentation(branch['presentation']).text('body'));
      }
    } else if (progress['qualification_policy_kind'] ==
        'legacy_recipient_count_v1') {
      _count(progress['counted_recipient_count']);
      _count(progress['required_count'], positive: true);
    } else if (progress['qualification_policy_kind'] ==
        'teacher_set_recipient_count_v1') {
      _count(progress['approved_recipient_count']);
      _count(progress['required_count'], positive: true);
      practiceBool(progress['teacher_approved']);
      lines.add(
        practicePresentation(progress['progress_presentation']).text('body'),
      );
    } else {
      throw StateError('Unknown qualification policy');
    }
    progressTexts = List.unmodifiable(lines);
    final target = {
      'course_family_id': familyId,
      'qualification_round_ref': roundRef,
    };
    actions = studentActions(data['actions'], {
      'view_slots': target,
      'create_link': target,
      'create_slot': target,
      'edit_contact': {},
    });
  }
  late final String versionRef, state;
  late final int durationMinutes;
  late final bool fulfilled;
  late final SurfacePresentation presentation;
  late final SurfaceTextBundle text;
  late final List<String> progressTexts;
  late final List<StudentAction> actions;
}

class StudentRequirements {
  StudentRequirements(
    Object? raw, {
    required String familyId,
    required String roundRef,
    required String versionRef,
  }) {
    final data = practiceMap(raw);
    if (data['read_state'] != 'pinned' ||
        data['course_family_id'] != familyId ||
        data['qualification_round_ref'] != roundRef ||
        data['requirements_version_ref'] != versionRef) {
      throw StateError('Requirements identity mismatch');
    }
    final material = practiceMap(
      practiceMap(data['practice_definition'])['material'],
    );
    if (material['content_ref'] != versionRef) {
      throw StateError('Material version mismatch');
    }
    templateRef = practiceString(material['reflection_template_ref']);
    methodText = practiceString(material['method_text']);
    pdfRefs = List.unmodifiable(
      practiceList(material['pdf_template_refs']).map(studentId),
    );
    final refs = practiceMap(material['reference_presentation']);
    final reference = practiceMap(refs['reflection_template']);
    if (reference['ref'] != templateRef) {
      throw StateError('Template reference mismatch');
    }
    templateLabel = practicePresentation(
      reference['presentation'],
      requiredFields: {'label'},
    ).text('label');
    final pdfs = practiceList(refs['pdf_templates']).map(practiceMap).toList();
    if (pdfs.length != pdfRefs.length) {
      throw StateError('PDF reference mismatch');
    }
    pdfLabels = List.unmodifiable(
      List.generate(pdfs.length, (i) {
        if (pdfs[i]['ref'] != pdfRefs[i]) {
          throw StateError('PDF order mismatch');
        }
        return practicePresentation(
          pdfs[i]['presentation'],
          requiredFields: {'label'},
        ).text('label');
      }),
    );
    presentation = practicePresentation(
      material['presentation'],
      requiredFields: {'title', 'body'},
    );
  }
  late final String methodText, templateRef, templateLabel;
  late final List<String> pdfRefs, pdfLabels;
  late final SurfacePresentation presentation;
}

class StudentContact {
  StudentContact(Object? raw) {
    final d = studentData(raw);
    revision = d['revision_ref'] == null ? null : studentId(d['revision_ref']);
    name = practiceNullableString(d['provider_given_name']);
    phone = practiceNullableString(d['phone_number']);
    presentation = practicePresentation(
      d['presentation'],
      requiredFields: {'title', 'body'},
    );
    final fields = practiceMap(d['field_presentation']);
    nameLabel = practicePresentation(
      fields['provider_given_name'],
      requiredFields: {'label'},
    ).text('label');
    phoneLabel = practicePresentation(
      fields['phone_number'],
      requiredFields: {'label'},
    ).text('label');
    actions = studentActions(d['actions'], {
      'edit_contact': {},
      'save_contact': {},
    });
  }
  late final String? revision, name, phone;
  late final String nameLabel, phoneLabel;
  late final SurfacePresentation presentation;
  late final List<StudentAction> actions;
}

bool _invitationUrlAllowed(String url) {
  final uri = Uri.tryParse(url);
  if (uri == null) return false;
  if (uri.scheme == 'https') return true;
  return uri.scheme == 'http' &&
      const {'127.0.0.1', 'localhost', '::1'}.contains(uri.host);
}

class StudentLink {
  StudentLink(
    Object? raw, {
    required String familyId,
    required String roundRef,
  }) {
    final d = studentData(raw);
    if (d['qualification_round_ref'] != roundRef) {
      throw StateError('Link round mismatch');
    }
    final link = d['link'] == null ? null : practiceMap(d['link']);
    ref = link == null ? null : studentId(link['link_ref']);
    url = link == null ? null : practiceNullableString(link['invitation_url']);
    if (link != null &&
        !{'active', 'expired', 'revoked', 'issued'}.contains(link['state'])) {
      throw StateError('Unknown link state');
    }
    if (url != null &&
        (link!['state'] != 'active' || !_invitationUrlAllowed(url!))) {
      throw StateError('Invalid invitation URL');
    }
    presentation = practicePresentation(
      d['presentation'],
      requiredFields: {'title', 'body'},
    );
    final target = {
      'course_family_id': familyId,
      'qualification_round_ref': roundRef,
    };
    actions = studentActions(d['actions'], {
      'create_link': target,
      'rotate_link': target,
      if (ref != null) 'revoke_link': {'link_ref': ref!},
      if (url != null) 'copy_link': {'invitation_url': url!},
    });
  }
  late final String? ref, url;
  late final SurfacePresentation presentation;
  late final List<StudentAction> actions;
}

class StudentSlot {
  StudentSlot(Object? raw, String roundRef) {
    final d = practiceMap(raw);
    ref = studentId(d['slot_ref']);
    if (d['qualification_round_ref'] != roundRef ||
        !{
          'available',
          'booked',
          'withdrawn',
          'expired',
          'round_closed',
        }.contains(d['state'])) {
      throw StateError('Invalid slot');
    }
    schedule = practiceString(d['schedule_display']);
    presentation = practicePresentation(d['presentation']);
    actions = studentActions(d['actions'], {
      'withdraw_slot': {'slot_ref': ref},
    });
  }
  late final String ref, schedule;
  late final SurfacePresentation presentation;
  late final List<StudentAction> actions;
}

class StudentSlots {
  StudentSlots(Object? raw, String roundRef) {
    final d = studentData(raw);
    items = List.unmodifiable(
      practiceList(d['items']).map((v) => StudentSlot(v, roundRef)),
    );
    cursor = practiceNullableString(d['next_cursor']);
    moreLabel = cursor == null
        ? null
        : practiceString(practiceMap(d['list_presentation'])['more_label']);
    presentation = practicePresentation(d['presentation']);
    final fields = practiceMap(d['field_presentation']);
    startsAtLabel = practicePresentation(
      fields['starts_at'],
      requiredFields: {'label'},
    ).text('label');
    durationLabel = practicePresentation(
      fields['duration_minutes'],
      requiredFields: {'label'},
    ).text('label');
  }
  late final List<StudentSlot> items;
  late final String? cursor, moreLabel;
  late final String startsAtLabel, durationLabel;
  late final SurfacePresentation presentation;
}

class StudentBooking {
  StudentBooking(Object? raw, String roundRef) {
    final d = practiceMap(raw);
    practiceClosed(d, {
      'booking_ref',
      'qualification_round_ref',
      'starts_at',
      'ends_at',
      'schedule_display',
      'state',
      'rebooks_booking_ref',
      'presentation',
      'actions',
      'viewer',
      'recipient_display_name',
      'recipient_name_presentation',
    });
    ref = studentId(d['booking_ref']);
    if (d['viewer'] != 'provider' ||
        d['qualification_round_ref'] != roundRef ||
        !{
          'booked',
          'cancelled',
          'awaiting_response',
          'response_closed',
          'response_received',
        }.contains(d['state'])) {
      throw StateError('Invalid provider booking');
    }
    schedule = practiceString(d['schedule_display']);
    recipient = practiceIdentity(
      d['recipient_display_name'],
      d['recipient_name_presentation'],
    );
    presentation = practicePresentation(d['presentation']);
    final target = {'booking_ref': ref};
    actions = studentActions(d['actions'], {
      'view_booking': target,
      'cancel_booking': target,
      'edit_reflection': target,
    });
  }
  late final String ref, schedule, recipient;
  late final SurfacePresentation presentation;
  late final List<StudentAction> actions;
}

class StudentBookings {
  StudentBookings(Object? raw, String roundRef) {
    final d = studentData(raw);
    items = List.unmodifiable(
      practiceList(d['items'])
          .map(practiceMap)
          .where(
            (v) =>
                v['viewer'] == 'provider' &&
                v['qualification_round_ref'] == roundRef,
          )
          .map((v) => StudentBooking(v, roundRef)),
    );
    cursor = practiceNullableString(d['next_cursor']);
    moreLabel = cursor == null
        ? null
        : practiceString(practiceMap(d['list_presentation'])['more_label']);
    presentation = practicePresentation(d['presentation']);
  }
  late final List<StudentBooking> items;
  late final String? cursor, moreLabel;
  late final SurfacePresentation presentation;
}

const _oldV2Templates = {
  'c3-reflection:00000000-0000-4000-8000-000000000201:sha256:acdedbf9143e55418b5b482de82bf4355409eeda1b46d8eb3350b43c42f860fb',
  'c3-reflection:00000000-0000-4000-8000-000000000202:sha256:2908b96507d3629f24d983a6c7a02f6524f098d6151f112458cdc4ed368f4411',
};
const _v1Templates = {
  'c3-reflection:00000000-0000-4000-8000-000000000301:sha256:762ee47c820d07c27381067a308e5926f761133753f59c02bfb4950b70b38574',
  'c3-reflection:00000000-0000-4000-8000-000000000302:sha256:6e33de4f0e6562c15328ba241fe8c207317f5b012269db6f39211f2d9e98ccc9',
};

class StudentField {
  StudentField(Object? raw, {required bool v2}) {
    final d = practiceMap(raw);
    id = practiceString(d['field_id']);
    label = practiceString(d['label']);
    access = practiceString(d['access']);
    if (!{'editable', 'read_only'}.contains(access)) {
      throw StateError('Closed report field');
    }
    help = v2 ? practiceString(d['help']) : null;
    if (v2 && d['required'] != false) {
      throw StateError('Reflection must remain optional');
    }
  }
  late final String id, label, access;
  late final String? help;
}

class StudentVariant {
  StudentVariant(Object? raw) {
    final d = practiceMap(raw);
    id = practiceString(d['variant_id']);
    label = practiceString(d['label']);
    fields = List.unmodifiable(
      practiceList(d['fields']).map((v) => StudentField(v, v2: true)),
    );
    if (fields.map((f) => f.id).toSet().length != fields.length) {
      throw StateError('Duplicate field');
    }
  }
  late final String id, label;
  late final List<StudentField> fields;
}

class StudentTemplate {
  StudentTemplate(
    Object? raw, {
    required String familyId,
    required String templateRef,
  }) {
    final d = practiceMap(raw), t = practiceMap(d['template']);
    if (d['course_family_id'] != familyId ||
        d['kind'] != 'reflection_template' ||
        d['material_ref'] != templateRef ||
        t['template_ref'] != templateRef ||
        !templateRef.startsWith('c3-reflection:$familyId:sha256:')) {
      throw StateError('Template identity mismatch');
    }
    ref = templateRef;
    v2 = t['schema'] == 'C3_FAMILY_REFLECTION_DEFINITION_V2';
    current = currentHiPracticeTemplates.contains(ref);
    if (v2
        ? !(current || _oldV2Templates.contains(ref))
        : !_v1Templates.contains(ref)) {
      throw StateError('Unknown template version');
    }
    if (v2) {
      final binding = practiceMap(t['presentation_binding']);
      presentationBinding = Map.unmodifiable(binding);
      final bundleId = current
          ? 'practice.reflection.variants.v2'
          : 'practice.reflection.variants.v1';
      final bundles = practiceList(
        d['text_bundles'],
      ).map(practiceMap).where((b) => b['bundle_id'] == bundleId).toList();
      if (bundles.length != 1 ||
          [
            'bundle_id',
            'locale',
            'version',
            'hash',
          ].any((k) => binding[k] != bundles.single[k])) {
        throw StateError('Template text version mismatch');
      }
      if (current &&
          (binding['version'] != '2026-10-29.2' ||
              binding['hash'] !=
                  'c634da6279b13932ad0de310a076b59c0f6e2ff2647fb34df4bf9279a9d6409f')) {
        throw StateError('Unknown reflection presentation');
      }
      variants = List.unmodifiable(
        practiceList(t['variants']).map(StudentVariant.new),
      );
      final expected = familyId == '00000000-0000-4000-8000-000000000201'
          ? {'scanning', 'helande_samtal', 'aura_chakra', 'intuitiv_healing'}
          : {'spirituell_coaching', 'klarvoajant_sittning', 'medial_sittning'};
      if (variants.map((v) => v.id).toSet().length != variants.length ||
          variants.any((v) => !expected.contains(v.id))) {
        throw StateError('Unknown report variant');
      }
      if (!practiceBool(t['fields_restricted']) &&
          variants.length != expected.length) {
        throw StateError('Incomplete report variant set');
      }
      fields = const [];
    } else {
      presentationBinding = null;
      variants = const [];
      fields = List.unmodifiable(
        practiceList(t['fields']).map((v) => StudentField(v, v2: false)),
      );
    }
  }
  late final String ref;
  late final bool v2, current;
  late final List<StudentVariant> variants;
  late final List<StudentField> fields;
  late final Map<String, Object?>? presentationBinding;
  List<StudentField> fieldsFor(String? variant) {
    if (!v2) return fields;
    if (variant == null) return const [];
    return variants
        .firstWhere(
          (v) => v.id == variant,
          orElse: () => throw StateError('Unknown variant'),
        )
        .fields;
  }
}

class StudentReflection {
  StudentReflection(
    Object? raw, {
    required this.template,
    required String bookingRef,
    required String roundRef,
  }) {
    final d = studentData(raw);
    if (d['booking_ref'] != bookingRef ||
        d['qualification_round_ref'] != roundRef ||
        d['template_ref'] != template.ref ||
        (template.v2
            ? d['schema'] != 'C3_FAMILY_REFLECTION_VIEW_V2'
            : d['schema'] != null)) {
      throw StateError('Report identity mismatch');
    }
    booking = bookingRef;
    if (template.v2) {
      final binding = template.presentationBinding!;
      final bundles = practiceList(practiceMap(raw)['text_bundles'])
          .map(practiceMap)
          .where((b) => b['bundle_id'] == binding['bundle_id'])
          .toList();
      if (bundles.length != 1 ||
          [
            'bundle_id',
            'locale',
            'version',
            'hash',
          ].any((k) => bundles.single[k] != binding[k])) {
        throw StateError('Report text version mismatch');
      }
    }
    revision = d['revision_ref'] == null ? null : studentId(d['revision_ref']);
    savedAt = practiceNullableString(d['saved_at']);
    if ((revision == null) != (savedAt == null)) {
      throw StateError('Invalid save receipt');
    }
    variant = practiceNullableString(d['variant_id']);
    final definition = template.fieldsFor(variant);
    final rawPresentation = practiceMap(d['presentation']);
    final change = rawPresentation['change_variant'];
    presentation = practicePresentation(
      {...rawPresentation}..remove('change_variant'),
      requiredFields: {
        'title',
        'body',
        if (template.v2) ...[
          'optional',
          'privacy',
          'readers',
          'variant_label',
          'variant_help',
          'placeholder',
        ],
        if (template.current) 'storage',
      },
    );
    changeVariant = change == null
        ? null
        : practicePresentation(
            change,
            requiredFields: {'title', 'body', 'confirm', 'cancel'},
          );
    if (template.v2 && changeVariant == null) {
      throw StateError('Missing change confirmation');
    }
    final restricted = practiceBool(d['fields_restricted']);
    restriction = restricted
        ? practicePresentation(d['restricted_presentation']).text('body')
        : null;
    final values = <String, String?>{}, shown = <StudentField>[];
    for (final value in practiceList(d['fields'])) {
      final f = practiceMap(value),
          field = StudentField(value, v2: template.v2);
      final matches = definition.where((v) => v.id == field.id).toList();
      if (matches.length != 1 ||
          values.containsKey(field.id) ||
          matches.single.label != field.label ||
          matches.single.help != field.help ||
          matches.single.access != field.access) {
        throw StateError('Field does not belong to pinned variant');
      }
      values[field.id] = practiceNullableString(f['value']);
      shown.add(field);
    }
    if (!restricted &&
        (shown.length != definition.length ||
            List.generate(
              shown.length,
              (i) => shown[i].id != definition[i].id,
            ).any((v) => v))) {
      throw StateError('Report field order mismatch');
    }
    fields = List.unmodifiable(shown);
    answers = Map.unmodifiable(values);
    actions = studentActions(d['actions'], {
      'save_reflection': {'booking_ref': booking},
    });
    practiceBundle(raw, 'practice.member.v1');
  }
  final StudentTemplate template;
  late final String booking;
  late final String? revision, savedAt, variant, restriction;
  late final SurfacePresentation presentation;
  late final SurfacePresentation? changeVariant;
  late final List<StudentField> fields;
  late final Map<String, String?> answers;
  late final List<StudentAction> actions;
}
