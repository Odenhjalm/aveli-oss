import 'package:aveli/features/assessments/data/assessment_presentation.dart';
import 'package:aveli/features/assessments/operator/operator_assessment_models.dart';
import 'package:aveli/features/assessments/operator/operator_assessment_providers.dart';
import 'package:aveli/features/assessments/operator/operator_assessment_repository.dart';
import 'package:aveli/features/assessments/operator/operator_bank_editor.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'operator_fixtures.dart';

class _Repository implements OperatorAssessmentRepository {
  final List<List<Map<String, Object?>>> saves = [];
  int publications = 0;
  Object? refusal;
  OperatorBank? _saved;

  @override
  Future<OperatorBank> saveBank(List<OperatorBankQuestion> questions) async {
    final payload = questions.map((question) => question.toRequest()).toList();
    saves.add(payload);
    if (refusal case final error?) throw error;
    final raw = operatorTestBank();
    raw['questions'] = [
      for (final question in payload)
        {...question, 'id': question['id'] ?? 'new-question'},
    ];
    (raw['presentation'] as Map)['status'] = 'Frågorna är sparade i utkastet.';
    return _saved = OperatorBank.fromResponse(raw);
  }

  @override
  Future<String> publishBank() async {
    publications++;
    return 'Avelis bank är publicerad.';
  }

  @override
  Future<OperatorBank> bank() async => _saved!;

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

Future<void> _mount(
  WidgetTester tester,
  _Repository repository, {
  void Function(OperatorBankQuestion)? change,
}) async {
  final bank = OperatorBank.fromResponse(operatorTestBank());
  change?.call(bank.questions.single);
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        operatorAssessmentRepositoryProvider.overrideWithValue(repository),
      ],
      child: MaterialApp(
        home: Scaffold(
          body: SingleChildScrollView(child: OperatorBankEditor(bank: bank)),
        ),
      ),
    ),
  );
}

Finder _field(String part) => find.byKey(ValueKey('bank-$part-1'));
Finder _option(int index) => find.byKey(ValueKey('bank-option-1-$index'));
Finder _correct(int index) => find.byKey(ValueKey('bank-correct-1-$index'));
final _save = find.byKey(const ValueKey('bank-save'));
final _publish = find.byKey(const ValueKey('bank-publish'));

bool _enabled(WidgetTester tester, Finder button) =>
    tester.widget<FilledButton>(button).onPressed != null;

Future<void> _tap(WidgetTester tester, Finder target) async {
  await tester.ensureVisible(target);
  await tester.tap(target);
  await tester.pumpAndSettle();
}

Future<void> _kind(WidgetTester tester, String label) async {
  await _tap(tester, _field('kind'));
  await tester.tap(find.text(label).last);
  await tester.pumpAndSettle();
}

void main() {
  testWidgets(
    'single and multi use the approved help; boolean is not offered',
    (tester) async {
      await _mount(tester, _Repository());
      expect(
        find.text('Ange minst fyra alternativ och markera ett rätt svar.'),
        findsOneWidget,
      );
      final field = tester.widget<DropdownButtonFormField<String>>(
        _field('kind'),
      );
      expect(
        tester
            .widget<DropdownButton<String>>(find.byType(DropdownButton<String>))
            .items!
            .map((item) => item.value),
        ['single', 'multi'],
      );
      await _tap(tester, _field('kind'));
      expect(find.text('Sant/falskt'), findsNothing);
      expect(find.text('Sant'), findsNothing);
      expect(field.enabled, isTrue);
      await tester.tap(find.text('Flera rätta svar').last);
      await tester.pumpAndSettle();
      expect(
        find.text('Ange minst fyra alternativ och markera alla rätta svar.'),
        findsOneWidget,
      );
      expect(find.byKey(const ValueKey('bank-key-error-1')), findsNothing);
      expect(_enabled(tester, _save), isTrue);
    },
  );

  testWidgets('an empty key is shown and repaired before any save is sent', (
    tester,
  ) async {
    final repository = _Repository();
    await _mount(tester, repository);
    await _tap(tester, _correct(0));
    expect(
      find.text(
        'Facit saknas eller stämmer inte med frågetypen och alternativen.',
      ),
      findsOneWidget,
    );
    expect(_enabled(tester, _save), isFalse);
    expect(_enabled(tester, _publish), isFalse);
    expect(repository.saves, isEmpty);
    await _tap(tester, _correct(2));
    expect(find.byKey(const ValueKey('bank-key-error-1')), findsNothing);
    await _tap(tester, _save);
    expect(repository.saves.single.single['correct'], [2]);
    expect(_enabled(tester, _publish), isTrue);
  });

  for (final selection in <Set<int>>[
    {-1},
    {4},
    {0, 4},
  ]) {
    testWidgets('invalid key index $selection never saves or publishes', (
      tester,
    ) async {
      final repository = _Repository();
      await _mount(
        tester,
        repository,
        change: (question) {
          question.kind = 'multi';
          question.correct = selection;
        },
      );
      await tester.enterText(_field('prompt'), 'Ändrad fråga');
      await tester.pump();
      expect(find.byKey(const ValueKey('bank-key-error-1')), findsOneWidget);
      expect(_enabled(tester, _save), isFalse);
      expect(_enabled(tester, _publish), isFalse);
      expect(repository.saves, isEmpty);
    });
  }

  testWidgets(
    'multi accepts one correct option and keeps several if selected',
    (tester) async {
      final repository = _Repository();
      await _mount(tester, repository);
      await _kind(tester, 'Flera rätta svar');
      await _tap(tester, _save);
      expect(repository.saves.last.single['correct'], [0]);
      expect(repository.saves.last.single['kind'], 'multi');
      await _tap(tester, _correct(2));
      await _tap(tester, _save);
      expect(repository.saves.last.single['correct'], [0, 2]);
      expect(repository.saves.length, 2);
    },
  );

  testWidgets('multi to single preserves the key until an explicit choice', (
    tester,
  ) async {
    final repository = _Repository();
    await _mount(
      tester,
      repository,
      change: (question) {
        question.kind = 'multi';
        question.correct = {0, 2};
      },
    );
    await _kind(tester, 'Ett rätt svar');
    expect(tester.widget<CheckboxListTile>(_correct(0)).value, isTrue);
    expect(tester.widget<CheckboxListTile>(_correct(2)).value, isTrue);
    expect(find.byKey(const ValueKey('bank-key-error-1')), findsOneWidget);
    expect(_enabled(tester, _save), isFalse);
    expect(repository.saves, isEmpty);
    await _tap(tester, _correct(1));
    expect(tester.widget<CheckboxListTile>(_correct(0)).value, isFalse);
    expect(tester.widget<CheckboxListTile>(_correct(2)).value, isFalse);
    expect(tester.widget<CheckboxListTile>(_correct(1)).value, isTrue);
    await _tap(tester, _save);
    expect(repository.saves.single.single['kind'], 'single');
    expect(repository.saves.single.single['correct'], [1]);
  });

  testWidgets('fewer than four options shows the approved options error', (
    tester,
  ) async {
    final repository = _Repository();
    await _mount(
      tester,
      repository,
      change: (question) {
        question.options = ['A', 'B', 'C'];
      },
    );
    await tester.enterText(_field('prompt'), 'Ändrad fråga');
    await tester.pump();
    expect(
      find.text('Svarsalternativen följer inte reglerna för frågetypen.'),
      findsOneWidget,
    );
    expect(_enabled(tester, _save), isFalse);
    expect(_enabled(tester, _publish), isFalse);
    expect(repository.saves, isEmpty);
  });

  const blankCodePoints = [
    0x09,
    0x0a,
    0x0b,
    0x0c,
    0x0d,
    0x1c,
    0x1d,
    0x1e,
    0x1f,
    0x20,
    0x85,
    0xa0,
    0x1680,
    0x2000,
    0x2001,
    0x2002,
    0x2003,
    0x2004,
    0x2005,
    0x2006,
    0x2007,
    0x2008,
    0x2009,
    0x200a,
    0x2028,
    0x2029,
    0x202f,
    0x205f,
    0x3000,
  ];
  for (final codePoint in blankCodePoints) {
    testWidgets(
      'blank option U+${codePoint.toRadixString(16)} cannot be sent',
      (tester) async {
        final repository = _Repository();
        await _mount(tester, repository);
        await tester.enterText(_option(0), String.fromCharCode(codePoint));
        await tester.pump();
        expect(
          find.byKey(const ValueKey('bank-options-error-1')),
          findsOneWidget,
        );
        expect(_enabled(tester, _save), isFalse);
        expect(repository.saves, isEmpty);
      },
    );
  }

  testWidgets(
    'empty and mixed blank options recover without rewriting content',
    (tester) async {
      final repository = _Repository();
      await _mount(tester, repository);
      await tester.enterText(_field('prompt'), 'Ändrad fråga');
      await tester.pump();
      final earlierSave = tester.widget<FilledButton>(_save).onPressed!;
      for (final blank in ['', String.fromCharCodes(blankCodePoints)]) {
        await tester.enterText(_option(0), blank);
        await tester.pump();
        expect(_enabled(tester, _save), isFalse);
        earlierSave();
        await tester.pump();
        expect(repository.saves, isEmpty);
      }
      const authored = '\u001c Svar \u0085';
      await tester.enterText(_option(0), authored);
      await tester.pump();
      expect(find.byKey(const ValueKey('bank-options-error-1')), findsNothing);
      await _tap(tester, _save);
      expect(repository.saves.single.single['options'], [
        authored,
        'B',
        'C',
        'D',
      ]);
    },
  );

  testWidgets('backend-valid U+FEFF survives save and the returned bank wire', (
    tester,
  ) async {
    final repository = _Repository();
    await _mount(tester, repository);
    await tester.enterText(_field('prompt'), '\ufeff');
    await tester.enterText(_option(0), '\ufeff');
    await tester.pump();
    expect(find.byKey(const ValueKey('bank-options-error-1')), findsNothing);
    expect(_enabled(tester, _save), isTrue);
    await _tap(tester, _save);
    expect(repository.saves.single.single['prompt'], '\ufeff');
    expect(repository.saves.single.single['options'], [
      '\ufeff',
      'B',
      'C',
      'D',
    ]);
    final reloaded = await repository.bank();
    expect(reloaded.questions.single.prompt, '\ufeff');
    expect(reloaded.questions.single.options.first, '\ufeff');
    expect(_enabled(tester, _publish), isTrue);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'empty Aveli explanation saves, reloads and permits publication',
    (tester) async {
      final repository = _Repository();
      await _mount(tester, repository);
      await tester.enterText(_field('explanation'), '');
      await tester.pump();
      expect(_enabled(tester, _save), isTrue);
      expect(_enabled(tester, _publish), isFalse);
      await _tap(tester, _save);
      expect(repository.saves.single.single['explanation'], '');
      expect(find.text('Frågorna är sparade i utkastet.'), findsWidgets);
      expect(_enabled(tester, _save), isFalse);
      expect(_enabled(tester, _publish), isTrue);
      await _tap(tester, _publish);
      expect(repository.publications, 0);
      await tester.tap(
        find.descendant(
          of: find.byType(AlertDialog),
          matching: find.widgetWithText(FilledButton, 'Publicera Avelis bank'),
        ),
      );
      await tester.pumpAndSettle();
      expect(repository.publications, 1);
      expect(find.text('Avelis bank är publicerad.'), findsOneWidget);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('backend refusal remains authoritative and requests a refresh', (
    tester,
  ) async {
    final repository = _Repository()
      ..refusal = const OperatorCommandRefused(
        SurfaceRefusal(
          code: 'version_frozen',
          facts: {},
          message: 'Den här versionen är låst. Hämta senaste läget.',
        ),
      );
    await _mount(tester, repository);
    await tester.enterText(_field('prompt'), 'Ändrad fråga');
    await tester.pump();
    await _tap(tester, _save);
    expect(repository.saves, hasLength(1));
    expect(
      find.text('Den här versionen är låst. Hämta senaste läget.'),
      findsOneWidget,
    );
    expect(find.textContaining('version_frozen'), findsNothing);
    expect(_enabled(tester, _save), isFalse);
    expect(_enabled(tester, _publish), isFalse);
    expect(tester.widget<TextFormField>(_field('prompt')).enabled, isFalse);
    expect(
      tester
          .widget<OutlinedButton>(
            find.widgetWithText(OutlinedButton, 'Hämta senaste läget'),
          )
          .onPressed,
      isNotNull,
    );
  });
}
