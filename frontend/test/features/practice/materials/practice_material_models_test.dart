import 'dart:convert';
import 'dart:io';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/features/practice/materials/practice_material_models.dart';

Map<String, dynamic> materialFixture() =>
    jsonDecode(File('test/fixtures/dpp_m08/materials.json').readAsStringSync());

void main() {
  test('real preview preserves method and all three distinct PDF refs', () {
    final f = materialFixture(),
        d = PracticeMaterialDefinition.fromRequirements(f['preview']);
    expect(d.roundRef, isNull);
    expect(d.pdfRefs.length, 3);
    expect(d.pdfRefs.toSet().length, 3);
    expect(
      d.method,
      f['preview']['practice_definition_preview']['material']['method_text'],
    );
    for (var i = 0; i < d.pdfRefs.length; i++) {
      final pdf = PracticePdfRead(f['preview_pdfs'][i], d, d.pdfRefs[i]);
      expect(Uri.parse(pdf.endpoint).queryParameters, d.query);
    }
  });
  test(
    'old pin keeps its old method and template without newly published PDFs',
    () {
      final f = materialFixture(),
          d = PracticeMaterialDefinition.fromRequirements(f['old_pinned']);
      expect(d.roundRef, isNotNull);
      expect(d.pdfRefs, isEmpty);
      expect(d.method, 'Synthetic method');
      final t = PracticeTemplateRead(f['old_template'], d);
      expect(t.template.fields.length, 5);
      expect(t.restricted, true);
      expect(
        t.template.fields.any(
          (f) => {
            'intention',
            'help_needed',
            'perceived',
            'symbols_colours_messages',
          }.contains(f.id),
        ),
        false,
      );
    },
  );
  for (final mutation in ['version', 'order', 'duplicate', 'unknown']) {
    test('rejects requirements material $mutation mismatch', () {
      final raw = materialFixture()['preview'];
      final m = raw['practice_definition_preview']['material'];
      if (mutation == 'version') {
        m['content_ref'] = '00000000-0000-0000-0000-000000000001';
      }
      if (mutation == 'order') {
        m['reference_presentation']['pdf_templates'] =
            (m['reference_presentation']['pdf_templates'] as List).reversed
                .toList();
      }
      if (mutation == 'duplicate') {
        m['pdf_template_refs'][1] = m['pdf_template_refs'][0];
      }
      if (mutation == 'unknown') m['storage_url'] = 'forbidden';
      expect(
        () => PracticeMaterialDefinition.fromRequirements(raw),
        throwsStateError,
      );
    });
  }
  for (final mutation in [
    'host',
    'version',
    'duplicate_query',
    'method',
    'identity',
    'extra',
  ]) {
    test('refuses a PDF target with $mutation drift', () {
      final f = materialFixture(),
          d = PracticeMaterialDefinition.fromRequirements(f['preview']),
          raw = f['preview_pdfs'][0];
      final endpoint = raw['media']['resolved_url'] as String;
      if (mutation == 'host') {
        raw['media']['resolved_url'] = 'https://outside.invalid$endpoint';
      }
      if (mutation == 'version') {
        raw['media']['resolved_url'] = endpoint.replaceAll(
          d.versionRef,
          '00000000-0000-0000-0000-000000000001',
        );
      }
      if (mutation == 'duplicate_query') {
        raw['media']['resolved_url'] =
            '$endpoint&${d.query.keys.single}=${d.versionRef}';
      }
      if (mutation == 'method') raw['actions'][0]['target']['method'] = 'POST';
      if (mutation == 'identity') raw['material_ref'] = d.pdfRefs[1];
      if (mutation == 'extra') raw['secret'] = 'forbidden';
      expect(() => PracticePdfRead(raw, d, d.pdfRefs[0]), throwsStateError);
    });
  }
}
