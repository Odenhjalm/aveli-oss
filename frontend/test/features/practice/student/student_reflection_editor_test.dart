import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/features/practice/student/student_reflection_editor.dart';
import 'student_models_test.dart' show studentFixture, fixtureReport;

void main() {
  testWidgets(
    'closed reflection has no input and preserves readable saved values',
    (tester) async {
      final family = studentFixture()['families'][0];
      final saved = family['variants'][0]['saved'];
      final data = saved['data'] ?? saved;
      data['actions'] = <Object>[];
      data['presentation']['status'] =
          'Praktikrapporter är inte öppna i den här versionen.';
      final report = fixtureReport(family, saved);
      var calls = 0;
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: SingleChildScrollView(
              child: StudentReflectionEditor(
                report: report,
                onSave: (_, _) async {
                  calls++;
                },
              ),
            ),
          ),
        ),
      );
      expect(find.byType(TextField), findsNothing);
      expect(find.byType(DropdownButton<String>), findsNothing);
      expect(find.byType(FilledButton), findsNothing);
      expect(
        find.text('Praktikrapporter är inte öppna i den här versionen.'),
        findsOneWidget,
      );
      for (final value in report.answers.values.whereType<String>()) {
        expect(find.text(value), findsWidgets);
      }
      expect(calls, 0);
    },
  );

  for (final family in studentFixture()['families']) {
    for (final variant in family['variants']) {
      testWidgets(
        'renders exact private optional form ${variant['request']['variant_id']}',
        (tester) async {
          final report = fixtureReport(family, variant['saved']);
          await tester.pumpWidget(
            MaterialApp(
              home: Scaffold(
                body: SingleChildScrollView(
                  child: StudentReflectionEditor(
                    report: report,
                    onSave: (_, _) async {},
                  ),
                ),
              ),
            ),
          );
          for (final field in report.fields) {
            final widget = tester.widget<TextField>(
              find.byKey(ValueKey('reflection:${field.id}')),
            );
            expect(widget.decoration!.labelText, field.label);
            expect(widget.decoration!.helperText, field.help);
            expect(widget.controller!.text, report.answers[field.id]);
            expect(widget.maxLength, isNull);
          }
          expect(
            find.text(report.presentation.text('privacy')),
            findsOneWidget,
          );
          expect(
            find.text(report.presentation.text('readers')),
            findsOneWidget,
          );
          expect(
            find.text(report.presentation.text('storage')),
            findsOneWidget,
          );
        },
      );
    }
  }
  testWidgets(
    'variant cancel keeps draft; confirmed switch clears shared fields; parent rebuild keeps draft',
    (tester) async {
      final family = studentFixture()['families'][0];
      final report = fixtureReport(family, family['variants'][0]['saved']);
      var unrelated = 0;
      late StateSetter rebuild;
      Future<void> mount() => tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: StatefulBuilder(
              builder: (context, setState) {
                rebuild = setState;
                return SingleChildScrollView(
                  child: Column(
                    children: [
                      Text('Pro status $unrelated'),
                      StudentReflectionEditor(
                        report: report,
                        onSave: (_, _) async {},
                      ),
                    ],
                  ),
                );
              },
            ),
          ),
        ),
      );
      await mount();
      final own = find.byKey(const ValueKey('reflection:own_development'));
      await tester.ensureVisible(own);
      await tester.enterText(own, 'Private unsaved text');
      rebuild(() => unrelated++);
      await tester.pump();
      expect(
        tester.widget<TextField>(own).controller!.text,
        'Private unsaved text',
      );
      Future<void> choose() async {
        final dropdown = find.byType(DropdownButton<String>);
        await tester.ensureVisible(dropdown);
        await tester.tap(dropdown);
        await tester.pumpAndSettle();
        await tester.tap(find.text('Aura- och chakrabalansering').last);
        await tester.pumpAndSettle();
      }

      await choose();
      expect(find.text(report.changeVariant!.text('body')), findsOneWidget);
      await tester.tap(find.text(report.changeVariant!.text('cancel')));
      await tester.pumpAndSettle();
      expect(
        tester.widget<TextField>(own).controller!.text,
        'Private unsaved text',
      );
      expect(
        tester
            .widget<DropdownButton<String>>(find.byType(DropdownButton<String>))
            .value,
        'scanning',
      );
      await choose();
      await tester.tap(find.text(report.changeVariant!.text('confirm')));
      await tester.pumpAndSettle();
      expect(tester.widget<TextField>(own).controller!.text, isEmpty);
      expect(
        find.byKey(const ValueKey('reflection:scanning_limits')),
        findsNothing,
      );
      expect(
        find.byKey(const ValueKey('reflection:aura_explanation')),
        findsOneWidget,
      );
    },
  );
  testWidgets(
    'empty optional report is savable with null variant and no inferred values',
    (tester) async {
      final family = studentFixture()['families'][0];
      final report = fixtureReport(family, family['initial']);
      String? variant = 'not called';
      Map<String, String?>? values;
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: SingleChildScrollView(
              child: StudentReflectionEditor(
                report: report,
                onSave: (v, a) async {
                  variant = v;
                  values = a;
                },
              ),
            ),
          ),
        ),
      );
      final save = find.widgetWithText(
        FilledButton,
        report.actions.single.label,
      );
      await tester.ensureVisible(save);
      await tester.tap(save);
      await tester.pump();
      expect(variant, isNull);
      expect(values, isEmpty);
    },
  );
}
