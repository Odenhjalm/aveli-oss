import 'dart:async';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';
import 'package:aveli/features/assessments/application/assessment_presentation_provider.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/features/assessments/data/assessment_presentation.dart';
import 'package:aveli/features/assessments/operator/operator_assessment_models.dart';
import 'package:aveli/features/assessments/operator/operator_assessment_providers.dart';
import 'package:aveli/features/assessments/operator/operator_assessment_repository.dart';
import 'package:aveli/features/assessments/operator/operator_assessments_page.dart';
import 'package:aveli/features/assessments/operator/operator_bank_editor.dart';
import 'package:aveli/shared/theme/app_text_colors.dart';
import 'package:aveli/shared/theme/light_theme.dart';
import '../../../helpers/app_shell_test_overrides.dart';
import 'operator_fixtures.dart';

class _Repository implements OperatorAssessmentRepository {
  Map<String, Object?>? sent;
  Object? refusal;
  String? returnedReason;
  @override
  Future<String> returnReview(OperatorReview review, String reason) async {
    returnedReason = reason;
    return 'Versionen har lämnats tillbaka.';
  }

  @override
  Future<String> approve(OperatorReview review, Set<String> read) async {
    sent = review.approvalRequest(read, commandId: 'command');
    if (refusal case final error?) throw error;
    return 'Version 2 är godkänd av Aveli.';
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

Widget _review(
  _Repository repo, {
  bool available = true,
  Map<String, Object?>? payload,
}) => ProviderScope(
  overrides: [operatorAssessmentRepositoryProvider.overrideWithValue(repo)],
  child: MaterialApp(
    theme: buildLightTheme(),
    home: Scaffold(
      backgroundColor: const Color(0xFF080D15),
      body: SingleChildScrollView(
        child: OperatorAssessmentSurface(
          child: OperatorReviewPanel(
            review: OperatorReview.fromResponse(
              payload ?? operatorTestReview(approvalAvailable: available),
            ),
            onRefresh: () {},
            onApproved: () {},
            onApproveTitle: (_) {},
          ),
        ),
      ),
    ),
  ),
);

Future<void> _mark(WidgetTester tester, String id) async {
  final checkbox = find.byKey(ValueKey('read-$id'));
  await tester.ensureVisible(checkbox);
  await tester.tap(checkbox);
  await tester.pump();
}

void main() {
  for (final entry in [
    (state: 'invalidated', reason: 'source_changed', visible: false),
    (
      state: 'returned',
      reason: 'Kontrollera det ändrade kursinnehållet.',
      visible: true,
    ),
    (state: 'returned', reason: 'comparison_changed', visible: true),
  ]) {
    testWidgets(
      'operator ${entry.state} distinguishes comment ${entry.reason}',
      (tester) async {
        const status = 'Kanonisk granskningsstatus från servern.';
        final payload = operatorTestReview(approvalAvailable: false);
        final review = payload['review'] as Map;
        review['state'] = entry.state;
        review['reason'] = entry.reason;
        (review['presentation'] as Map)['status'] = status;
        final repository = _Repository();
        await tester.pumpWidget(_review(repository, payload: payload));
        expect(find.text(status), findsOneWidget);
        expect(
          find.text(entry.reason),
          entry.visible ? findsOneWidget : findsNothing,
        );
        expect(
          find.byKey(const ValueKey('operator-comparison-recovery')),
          findsNothing,
        );
        expect(
          find.byKey(const ValueKey('operator-comparison-changed')),
          findsNothing,
        );
        expect(repository.sent, isNull);
        expect(tester.takeException(), isNull);
      },
    );
  }
  for (final withMessage in [false, true]) {
    testWidgets(
      'canonical operator comparison invalidation has message=$withMessage',
      (tester) async {
        const message =
            'Delprovsunderlaget har ändrats. Läraren behöver granska diplomfrågorna och skicka in versionen igen.';
        final payload = operatorTestReview(approvalAvailable: false);
        final review = payload['review'] as Map;
        review['state'] = 'invalidated';
        review['reason'] = 'comparison_changed';
        if (withMessage) {
          (review['presentation'] as Map)['comparison_changed'] = message;
        }
        final repository = _Repository();
        await tester.pumpWidget(_review(repository, payload: payload));
        expect(find.text('comparison_changed'), findsNothing);
        expect(find.text(message), withMessage ? findsOneWidget : findsNothing);
        if (withMessage) {
          expect(
            tester
                .widget<FilledButton>(
                  find.byKey(const ValueKey('operator-approve-version')),
                )
                .onPressed,
            isNull,
          );
        } else {
          expect(
            find.byKey(const ValueKey('operator-comparison-recovery')),
            findsOneWidget,
          );
          expect(
            find.byKey(const ValueKey('operator-approve-version')),
            findsNothing,
          );
        }
        expect(repository.sent, isNull);
        expect(tester.takeException(), isNull);
      },
    );
  }
  for (final hasComparisons in [false, true]) {
    testWidgets(
      'comparison=$hasComparisons preserves the second-reading minimum',
      (tester) async {
        const checklist =
            'De granskade diplomfrågorna är tydligt omformulerade jämfört med delprovens frågor. Samma kunskap får prövas.';
        final payload = operatorTestReview();
        if (hasComparisons) {
          for (final question in payload['questions'] as List) {
            (question['presentation'] as Map)['checklist'] = checklist;
          }
        }
        final repository = _Repository();
        await tester.pumpWidget(_review(repository, payload: payload));
        expect(
          find.text(checklist),
          hasComparisons ? findsNWidgets(6) : findsNothing,
        );
        expect(find.byType(CheckboxListTile), findsNWidgets(6));
        final approve = find.byKey(const ValueKey('operator-approve-version'));
        await _mark(tester, 'q-0');
        expect(tester.widget<FilledButton>(approve).onPressed, isNull);
        await _mark(tester, 'q-1');
        expect(tester.widget<FilledButton>(approve).onPressed, isNotNull);
        await tester.ensureVisible(approve);
        await tester.tap(approve);
        await tester.pumpAndSettle();
        expect(repository.sent!['reviewed_question_ids'], ['q-0', 'q-1']);
        expect(repository.sent, isNot(contains('consent')));
      },
    );
  }

  testWidgets(
    'changed comparison keeps current read state locked pending refresh',
    (tester) async {
      const message =
          'Delprovsunderlaget har ändrats. Läraren behöver granska diplomfrågorna och skicka in versionen igen.';
      final repository = _Repository()
        ..refusal = const OperatorCommandRefused(
          SurfaceRefusal(
            code: 'comparison_changed',
            facts: {},
            message: message,
          ),
        );
      await tester.pumpWidget(_review(repository));
      await _mark(tester, 'q-0');
      await _mark(tester, 'q-1');
      final approve = find.byKey(const ValueKey('operator-approve-version'));
      await tester.ensureVisible(approve);
      await tester.tap(approve);
      await tester.pumpAndSettle();
      expect(find.text(message), findsOneWidget);
      expect(tester.widget<FilledButton>(approve).onPressed, isNull);
      expect(
        find.byKey(const ValueKey('operator-return-version')),
        findsOneWidget,
      );
      expect(tester.takeException(), isNull);
    },
  );
  testWidgets(
    'unchanged title approval preserves reading but new revision clears it',
    (tester) async {
      final repo = _Repository();
      await tester.pumpWidget(_review(repo));
      await _mark(tester, 'q-0');
      await _mark(tester, 'q-1');
      final button = find.byKey(const ValueKey('operator-approve-version'));
      expect(tester.widget<FilledButton>(button).onPressed, isNotNull);
      final titleApproved = operatorTestReview();
      (titleApproved['definition'] as Map)['title_status'] = 'approved';
      await tester.pumpWidget(_review(repo, payload: titleApproved));
      expect(tester.widget<FilledButton>(button).onPressed, isNotNull);
      final changed = operatorTestReview()..['review_revision'] = 'b' * 64;
      (changed['review'] as Map)['review_revision'] = 'b' * 64;
      await tester.pumpWidget(_review(repo, payload: changed));
      expect(tester.widget<FilledButton>(button).onPressed, isNull);
    },
  );
  testWidgets(
    'return requires a nonblank private comment and needs no fake reading',
    (tester) async {
      final repo = _Repository();
      await tester.pumpWidget(_review(repo));
      final button = find.byKey(const ValueKey('operator-return-version'));
      await tester.ensureVisible(button);
      await tester.tap(button);
      await tester.pumpAndSettle();
      final confirm = find.byKey(const ValueKey('operator-return-confirm'));
      expect(tester.widget<FilledButton>(confirm).onPressed, isNull);
      await tester.enterText(
        find.byKey(const ValueKey('operator-return-reason')),
        '  ',
      );
      await tester.pump();
      expect(tester.widget<FilledButton>(confirm).onPressed, isNull);
      await tester.enterText(
        find.byKey(const ValueKey('operator-return-reason')),
        'Kontrollera källan.',
      );
      await tester.pump();
      await tester.tap(confirm);
      await tester.pumpAndSettle();
      expect(repo.returnedReason, 'Kontrollera källan.');
      expect(repo.sent, isNull);
      expect(tester.takeException(), isNull);
    },
  );
  testWidgets(
    'email destination opens the exact version on a fresh canonical read',
    (tester) async {
      var reads = 0;
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            ...adminShellTestOverrides(),
            appRenderInputsProvider.overrideWith(
              (ref) => Completer<AppRenderInputs>().future,
            ),
            assessmentPresentationTextsProvider.overrideWith(
              (ref) async =>
                  OperatorReview.fromResponse(operatorTestReview()).text,
            ),
            operatorAssessmentInventoryProvider(
              initialOperatorQuery,
            ).overrideWith(
              (ref) async =>
                  OperatorInventory.fromResponse(operatorTestInventory()),
            ),
            operatorAssessmentReviewProvider((
              assessmentId: 'from-mail',
              version: 8,
            )).overrideWith((ref) async {
              reads++;
              return OperatorReview.fromResponse(operatorTestReview());
            }),
          ],
          child: const MaterialApp(
            home: OperatorAssessmentsPage(
              assessmentId: 'from-mail',
              version: 8,
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(reads, 1);
      expect(find.text('Granska Etik · version 2'), findsOneWidget);
      expect(find.text('Vad gäller för fråga 0?'), findsOneWidget);
    },
  );
  testWidgets('operator review and acknowledgement keep readable black text', (
    tester,
  ) async {
    await tester.pumpWidget(_review(_Repository()));
    final surface = tester.widget<Material>(
      find.byKey(const ValueKey('operator-assessment-surface')),
    );
    expect(surface.color, Colors.white);
    final heading = find.text('Godkänn diplomprovets version 2');
    final style = tester.widget<Text>(heading).style!;
    expect(style.color, AppTextColor.body);
    final contrast =
        (surface.color!.computeLuminance() + 0.05) /
        (style.color!.computeLuminance() + 0.05);
    expect(contrast, greaterThanOrEqualTo(4.5));
    expect(
      find.ancestor(of: heading, matching: find.byWidget(surface)),
      findsOneWidget,
    );

    await _mark(tester, 'q-0');
    await _mark(tester, 'q-1');
    final approve = find.byKey(const ValueKey('operator-approve-version'));
    await tester.ensureVisible(approve);
    await tester.tap(approve);
    await tester.pumpAndSettle();
    final acknowledgement = find.text('Version 2 är godkänd av Aveli.');
    expect(
      DefaultTextStyle.of(tester.element(acknowledgement)).style.color,
      AppTextColor.body,
    );
    expect(
      find.ancestor(of: acknowledgement, matching: find.byWidget(surface)),
      findsOneWidget,
    );
  });
  testWidgets('operator navigation stays legible on the dark admin sidebar', (
    tester,
  ) async {
    const sidebar = Color(0xFF101724);
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          operatorAssessmentInventoryProvider(
            initialOperatorQuery,
          ).overrideWith(
            (ref) async =>
                OperatorInventory.fromResponse(operatorTestInventory()),
          ),
        ],
        child: MaterialApp(
          theme: buildLightTheme(),
          home: const Scaffold(
            backgroundColor: sidebar,
            body: OperatorAssessmentNavigation(),
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();
    final button = tester.widget<TextButton>(find.byType(TextButton));
    final foreground = button.style!.foregroundColor!.resolve({})!;
    expect(
      (foreground.computeLuminance() + 0.05) /
          (sidebar.computeLuminance() + 0.05),
      greaterThanOrEqualTo(4.5),
    );
    expect(find.text('Diplomprov och kvalitetsförsäkran'), findsOneWidget);
  });
  testWidgets(
    'invalid boolean bank stays visible with read-only accessible values',
    (tester) async {
      final raw = operatorTestReview();
      final question = (raw['questions'] as List).first as Map;
      question['options'] = [true, false];
      (question['presentation'] as Map)['label'] = 'Sant eller falskt';
      raw['publication_refusal_details'] = [
        {
          'code': 'boolean_in_diploma',
          'facts': {},
          'message': 'Sant/falskt-frågor kan inte serveras i diplomprovet.',
        },
      ];
      await tester.pumpWidget(
        ProviderScope(
          child: MaterialApp(
            home: Scaffold(
              body: SingleChildScrollView(
                child: OperatorReviewPanel(
                  review: OperatorReview.fromResponse(raw),
                  onRefresh: () {},
                  onApproved: () {},
                  onApproveTitle: (_) {},
                ),
              ),
            ),
          ),
        ),
      );
      expect(find.text('Granska Etik · version 2'), findsOneWidget);
      expect(find.text('Sant eller falskt'), findsOneWidget);
      expect(
        find.text('Sant/falskt-frågor kan inte serveras i diplomprovet.'),
        findsOneWidget,
      );
      final values = tester
          .widgetList<Checkbox>(find.byType(Checkbox))
          .where((w) => w.onChanged == null)
          .toList();
      expect(values.map((w) => w.value), [true, false]);
      final semanticValues = tester
          .widgetList<Semantics>(find.byType(Semantics))
          .where((w) => w.properties.label == 'Sant eller falskt')
          .toList();
      expect(semanticValues.map((w) => w.properties.checked), [true, false]);
      expect(
        semanticValues.every((w) => w.properties.enabled == false),
        isTrue,
      );
      expect(find.text('true'), findsNothing);
      expect(find.text('false'), findsNothing);
    },
  );
  testWidgets(
    'operator reads named sources and explicitly submits minimum subset',
    (tester) async {
      final repo = _Repository();
      await tester.pumpWidget(_review(repo));
      final button = find.byKey(const ValueKey('operator-approve-version'));
      expect(tester.widget<FilledButton>(button).onPressed, isNull);
      expect(find.text('Källa: Etiska gränser, 2'), findsNWidgets(6));
      await _mark(tester, 'q-0');
      expect(tester.widget<FilledButton>(button).onPressed, isNull);
      await _mark(tester, 'q-1');
      await tester.ensureVisible(button);
      await tester.tap(button);
      await tester.pumpAndSettle();
      expect(repo.sent, {
        'submission_id': 'submission',
        'command_id': 'command',
        'review_revision': 'a' * 64,
        'reviewed_question_ids': ['q-0', 'q-1'],
      });
      expect(find.text('Version 2 är godkänd av Aveli.'), findsOneWidget);
      expect(tester.widget<FilledButton>(button).onPressed, isNull);
    },
  );
  testWidgets('changed candidate shows backend refusal and requires refresh', (
    tester,
  ) async {
    final repo = _Repository()
      ..refusal = const OperatorCommandRefused(
        SurfaceRefusal(
          code: 'review_changed',
          facts: {},
          message: 'Hämta och läs den ändrade kandidaten.',
        ),
      );
    await tester.pumpWidget(_review(repo));
    await _mark(tester, 'q-0');
    await _mark(tester, 'q-1');
    final button = find.byKey(const ValueKey('operator-approve-version'));
    await tester.ensureVisible(button);
    await tester.tap(button);
    await tester.pumpAndSettle();
    expect(find.text('Hämta och läs den ändrade kandidaten.'), findsOneWidget);
    expect(find.text('review_changed'), findsNothing);
    expect(tester.widget<FilledButton>(button).onPressed, isNull);
  });
  testWidgets(
    'a subtest_missing publish refusal renders the server sentence, never the code',
    (tester) async {
      const sentence =
          'Diplomprovet kan inte publiceras förrän varje steg har ett '
          'publicerat delprov. Steg utan: Steg 1.';
      final raw = operatorTestReview();
      raw['publication_refusal_details'] = [
        {'code': 'subtest_missing', 'facts': {}, 'message': sentence},
      ];
      await tester.pumpWidget(
        ProviderScope(
          child: MaterialApp(
            home: Scaffold(
              body: SingleChildScrollView(
                child: OperatorReviewPanel(
                  review: OperatorReview.fromResponse(raw),
                  onRefresh: () {},
                  onApproved: () {},
                  onApproveTitle: (_) {},
                ),
              ),
            ),
          ),
        ),
      );
      expect(find.text(sentence), findsOneWidget);
      expect(find.textContaining('subtest_missing'), findsNothing);
    },
  );
  testWidgets('published or retired review cannot attest again', (
    tester,
  ) async {
    await tester.pumpWidget(_review(_Repository(), available: false));
    expect(
      tester
          .widget<CheckboxListTile>(find.byKey(const ValueKey('read-q-0')))
          .onChanged,
      isNull,
    );
    expect(
      tester
          .widget<FilledButton>(
            find.byKey(const ValueKey('operator-approve-version')),
          )
          .onPressed,
      isNull,
    );
  });
  testWidgets('dark inventory never fabricates operator navigation', (
    tester,
  ) async {
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          operatorAssessmentInventoryProvider(
            initialOperatorQuery,
          ).overrideWith((ref) => throw StateError('dark')),
        ],
        child: const MaterialApp(home: OperatorAssessmentNavigation()),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.byType(TextButton), findsNothing);
  });
  testWidgets(
    'bank editing disables publication until the modified bank is saved',
    (tester) async {
      await tester.pumpWidget(
        ProviderScope(
          child: MaterialApp(
            home: Scaffold(
              body: SingleChildScrollView(
                child: OperatorBankEditor(
                  bank: OperatorBank.fromResponse(operatorTestBank()),
                ),
              ),
            ),
          ),
        ),
      );
      final publish = find.widgetWithText(
        FilledButton,
        'Publicera Avelis bank',
      );
      expect(tester.widget<FilledButton>(publish).onPressed, isNotNull);
      await tester.enterText(
        find.byType(TextFormField).first,
        'En ändrad handskriven fråga',
      );
      await tester.pump();
      expect(tester.widget<FilledButton>(publish).onPressed, isNull);
      expect(
        tester
            .widget<FilledButton>(
              find.widgetWithText(FilledButton, 'Spara frågorna'),
            )
            .onPressed,
        isNotNull,
      );
    },
  );
}
