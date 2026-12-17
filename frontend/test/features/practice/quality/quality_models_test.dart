import 'dart:convert';
import 'dart:io';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/features/practice/quality/quality_models.dart';

Map<String, dynamic> qualityFixture() =>
    jsonDecode(File('test/fixtures/dpp_m10_quality.json').readAsStringSync())
        as Map<String, dynamic>;

void main() {
  test('real list, later corrected detail and pagination remain read-only', () {
    final f = qualityFixture();
    final first = QualityPageResult.fromResponse(f['first']);
    final second = QualityPageResult.fromResponse(f['second']);
    final id = f['normal']['data']['quality_ref'] as String;
    final normal = QualityEntry.fromResponse(f['normal'], expectedRef: id);
    final warning = QualityEntry.fromResponse(f['warning'], expectedRef: id);
    expect(first.next, isNotNull);
    expect(first.more, f['first']['data']['list_presentation']['more_label']);
    expect(
      first.items
          .map((e) => e.ref)
          .toSet()
          .intersection(second.items.map((e) => e.ref).toSet()),
      isEmpty,
    );
    expect(normal.warning, isFalse);
    expect(warning.warning, isTrue);
    expect(warning.body, f['warning']['data']['presentation']['body']);
    expect(warning.credential, normal.credential);
    expect(warning.schedules, isNotEmpty);
    expect(warning.corrections, isNotEmpty);
  });

  for (final change in [
    'note',
    'report',
    'write_action',
    'other_ref',
    'other_bundle',
    'warning_text',
    'unknown_state',
    'schedule_field',
    'relation_text',
  ]) {
    test('invalid or excessive quality detail is discarded: $change', () {
      final json = qualityFixture()['warning'];
      final row = json['data'];
      String ref = row['quality_ref'];
      switch (change) {
        case 'note':
          row['private_note'] = 'private';
        case 'report':
          row['report_body'] = 'private';
        case 'write_action':
          row['actions'].add({'kind': 'revoke'});
        case 'other_ref':
          ref = 'other';
        case 'other_bundle':
          json['text_bundles'][0]['bundle_id'] = 'practice.studio.v1';
        case 'warning_text':
          row['presentation']['body'] = 'unbound';
        case 'unknown_state':
          row['warning_state'] = 'unverified';
        case 'schedule_field':
          row['session_times'][0]['phone'] = 'private';
        case 'relation_text':
          row['relationship_presentations'].add({'body': 'unbound'});
      }
      expect(
        () => QualityEntry.fromResponse(json, expectedRef: ref),
        throwsA(anyOf(isA<StateError>(), isA<FormatException>())),
      );
    });
  }

  test('a next page needs its finished label', () {
    final raw = qualityFixture()['first'];
    raw['data']['list_presentation'] = null;
    expect(() => QualityPageResult.fromResponse(raw), throwsFormatException);
  });
}
