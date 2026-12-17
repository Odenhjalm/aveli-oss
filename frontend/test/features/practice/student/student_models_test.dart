import 'dart:convert';
import 'dart:io';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/features/practice/student/student_models.dart';

Map<String, dynamic> studentFixture() =>
    jsonDecode(File('test/fixtures/dpp_m06/student.json').readAsStringSync())
        as Map<String, dynamic>;

StudentTemplate fixtureTemplate(Map<String, dynamic> family) => StudentTemplate(
  family['material'],
  familyId: family['family'],
  templateRef: family['material']['material_ref'],
);
StudentReflection fixtureReport(Map<String, dynamic> family, Object? raw) =>
    StudentReflection(
      raw,
      template: fixtureTemplate(family),
      bookingRef: family['booking'],
      roundRef: family['round'],
    );

void main() {
  test('an invitation address is https, or http on loopback from a local server', () {
    StudentLink read(String url) {
      final p = studentFixture()['pending'];
      final data = p['link_created']['data'];
      data['link']['invitation_url'] = url;
      for (final action in data['actions']) {
        if (action['kind'] == 'copy_link') {
          action['target']['invitation_url'] = url;
        }
      }
      return StudentLink(
        p['link_created'],
        familyId: p['family'],
        roundRef: p['round'],
      );
    }

    const path = '/practice/invite/f683a4d8344e44af922348193c54a4cb.kod';
    for (final origin in [
      'https://app.example.invalid',
      'http://127.0.0.1:3090',
      'http://localhost:3090',
      'http://[::1]:3090',
    ]) {
      expect(read(origin + path).url, origin + path);
    }
    for (final origin in [
      'http://app.example.invalid',
      'http://127.0.0.1.example.test',
      'http://example.test',
      'ftp://127.0.0.1',
      'javascript:alert(1)//',
    ]) {
      expect(() => read(origin + path), throwsStateError, reason: origin);
    }
  });

  test('the teacher-set policy reads its rule and its own count line', () {
    final p = studentFixture()['pending'];
    p['workspace']['data']['qualification_progress'] = {
      'qualification_policy_kind': 'teacher_set_recipient_count_v1',
      'approved_recipient_count': 1,
      'required_count': 4,
      'teacher_approved': false,
      'fulfilled': false,
      'progress_presentation': {
        'body': 'Godkända sessioner med olika kvalificerade mottagare: 1 av 4.',
      },
      'presentation': {'body': 'Serverns regeltext'},
    };
    final w = StudentWorkspace(
      p['workspace'],
      familyId: p['family'],
      roundRef: p['round'],
    );
    expect(w.fulfilled, false);
    expect(w.progressTexts, [
      'Serverns regeltext',
      'Godkända sessioner med olika kvalificerade mottagare: 1 av 4.',
    ]);
    p['workspace']['data']['qualification_progress']['required_count'] = 0;
    expect(
      () => StudentWorkspace(
        p['workspace'],
        familyId: p['family'],
        roundRef: p['round'],
      ),
      throwsStateError,
    );
  });

  test(
    'real pending workspace keeps three peers OR one teacher as separate lines',
    () {
      final p = studentFixture()['pending'];
      final w = StudentWorkspace(
        p['workspace'],
        familyId: p['family'],
        roundRef: p['round'],
      );
      expect(w.state, 'pending_practice');
      expect(w.fulfilled, false);
      expect(w.progressTexts, hasLength(3));
      expect(w.progressTexts[1], contains('0 av 3'));
      expect(w.progressTexts[2], contains('0 av 1'));
      expect(
        () => StudentWorkspace(
          p['workspace'],
          familyId: p['family'],
          roundRef: 'other',
        ),
        throwsStateError,
      );
      p['workspace']['data']['qualification_progress']['teacher']['required_count'] =
          3;
      expect(
        () => StudentWorkspace(
          p['workspace'],
          familyId: p['family'],
          roundRef: p['round'],
        ),
        throwsStateError,
      );
    },
  );
  test(
    'actual provider cancellation preserves booking and excludes recipient private fields',
    () {
      final p = studentFixture()['pending'];
      final before = StudentBooking(p['booking']['data'], p['round']);
      final after = StudentBooking(p['cancelled']['data'], p['round']);
      expect(after.ref, before.ref);
      expect(studentAction(after.actions, 'cancel_booking'), isNull);
      p['booking']['data']['phone'] = {'number': 'private'};
      expect(
        () => StudentBooking(p['booking']['data'], p['round']),
        throwsStateError,
      );
    },
  );
  for (final family in studentFixture()['families']) {
    test(
      'exact template and optional empty report for ${family['family']}',
      () {
        final template = fixtureTemplate(family);
        final initial = fixtureReport(family, family['initial']);
        final empty = fixtureReport(family, family['empty_saved']['saved']);
        expect(template.current, true);
        expect(initial.variant, isNull);
        expect(initial.fields, isEmpty);
        expect(empty.revision, isNotNull);
        expect(empty.savedAt, isNotNull);
        expect(empty.presentation.text('storage'), contains('12 månader'));
        expect(empty.presentation.text('readers'), contains('Owner'));
        expect(initial.changeVariant!.text('body'), contains('töms'));
      },
    );
    for (final variant in family['variants']) {
      test(
        'server field order/help/revision retained for ${variant['request']['variant_id']}',
        () {
          final saved = fixtureReport(family, variant['saved']);
          final reread = fixtureReport(family, variant['reread']);
          final replay = fixtureReport(family, variant['replay']);
          final fields = variant['saved']['data']['fields'] as List;
          expect(
            saved.fields.map((f) => f.id),
            fields.map((f) => f['field_id']),
          );
          expect(saved.fields.map((f) => f.help), fields.map((f) => f['help']));
          expect(saved.answers, variant['request']['answers']);
          expect(replay.revision, saved.revision);
          expect(reread.answers, saved.answers);
        },
      );
    }
  }
  test(
    'unknown template, bundle mismatch and mixed variant are controlled parse refusals',
    () {
      var f = studentFixture()['families'][0] as Map<String, dynamic>;
      f['material']['template']['presentation_binding']['version'] = 'future';
      expect(() => fixtureTemplate(f), throwsStateError);
      f = studentFixture()['families'][0] as Map<String, dynamic>;
      f['material']['material_ref'] = '${f['material']['material_ref']}unknown';
      expect(() => fixtureTemplate(f), throwsStateError);
      f = studentFixture()['families'][0] as Map<String, dynamic>;
      final raw = f['variants'][0]['saved'];
      raw['data']['variant_id'] = 'aura_chakra';
      expect(() => fixtureReport(f, raw), throwsStateError);
    },
  );
  test('exact requirements rejects newer or other-round material', () {
    final f = studentFixture()['families'][0];
    final r = StudentRequirements(
      f['requirements'],
      familyId: f['family'],
      roundRef: f['round'],
      versionRef: f['requirements_version_ref'],
    );
    expect(r.methodText, 'Synthetic method');
    expect(
      () => StudentRequirements(
        f['requirements'],
        familyId: f['family'],
        roundRef: 'new-round',
        versionRef: f['requirements_version_ref'],
      ),
      throwsStateError,
    );
  });
}
