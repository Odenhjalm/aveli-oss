import 'dart:convert';
import 'dart:io';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/studio/data/studio_assessment_models.dart';
import 'package:aveli/features/studio/presentation/studio_credential_forms.dart';

final text = SurfaceTextBundle.parseRequired(
  (jsonDecode(
        File(
          'test/features/assessments/w01_backend_catalog.json',
        ).readAsStringSync(),
      )
      as Map)['bundles'],
  bundleIds: const {'assessment.studio.v1'},
);
StudioCredentialDefinition definition(String title, {bool qa = false}) =>
    StudioCredentialDefinition.fromResponse({
      'presentation': {'title': 'Diplomerad $title'},
      'course_family_id': 'synthetic-family',
      'title': title,
      'title_status': 'proposed',
      'title_approved_by': null,
      'title_approved_at': null,
      'examiner_user_id': 'synthetic-teacher',
      'examiner_signature_name': 'Provläraren',
      'family_assessment_id': 'synthetic-assessment',
      'quality_assurance_confirmed_by': qa ? 'synthetic-teacher' : null,
      'quality_assurance_confirmed_at': qa ? '2026-11-18T09:00:00Z' : null,
      'active': false,
      'created_at': '2026-11-18T09:00:00Z',
      'updated_at': '2026-11-18T09:00:00Z',
    });
void main() {
  testWidgets(
    'first definition explains fields and never shows unacknowledged QA as saved',
    (tester) async {
      final requests = <StudioCredentialDefinitionPutRequest>[];
      Future<void> mount(StudioCredentialDefinition? d) => tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: SingleChildScrollView(
              child: CredentialDefinitionForms(
                definition: d,
                text: text,
                busy: false,
                onSubmit: requests.add,
              ),
            ),
          ),
        ),
      );
      await mount(null);
      expect(
        find.byKey(const ValueKey('credential-definition-help')),
        findsOneWidget,
      );
      expect(find.byKey(const ValueKey('credential-signature-field')), findsNothing);
      await tester.enterText(
        find.byKey(const ValueKey('credential-title-field')),
        'Spirituell Coach',
      );
      await tester.pump();
      expect(
        find.byKey(const ValueKey('credential-definition-help')),
        findsNothing,
      );
      final qa = find.byKey(const ValueKey('credential-qa-checkbox'));
      await tester.ensureVisible(qa);
      await tester.tap(qa);
      await tester.pump();
      expect(requests.single.qualityAssuranceConfirmed, isTrue);
      expect(requests.single.toJson().containsKey('examiner_signature_name'), isFalse);
      expect(tester.widget<CheckboxListTile>(qa).value, isFalse);
      await tester.tap(qa);
      await tester.pump();
      expect(requests.length, 2);
      await mount(definition('Spirituell Coach', qa: true));
      expect(tester.widget<CheckboxListTile>(qa).value, isTrue);
    },
  );
  testWidgets(
    'saved title remains editable and fresh reads preserve unsaved edits',
    (tester) async {
      Future<void> mount(String title) => tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: SingleChildScrollView(
              child: CredentialDefinitionForms(
                definition: definition(title),
                text: text,
                busy: false,
                onSubmit: (_) {},
              ),
            ),
          ),
        ),
      );
      final field = find.byKey(const ValueKey('credential-title-field'));
      await mount('Spirituell Coach');
      expect(
        tester.widget<TextField>(field).controller!.text,
        'Spirituell Coach',
      );
      await mount('Ny sparad titel');
      expect(
        tester.widget<TextField>(field).controller!.text,
        'Ny sparad titel',
      );
      await tester.enterText(field, 'Pågående ändring');
      await mount('Annan sparad titel');
      expect(
        tester.widget<TextField>(field).controller!.text,
        'Pågående ändring',
      );
    },
  );
}
