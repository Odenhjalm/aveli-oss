import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/features/assessments/operator/operator_assessment_models.dart';
import 'operator_fixtures.dart';

void main() {
  test('invalid boolean candidate remains readable without an answer key', () {
    final raw = operatorTestReview();
    final question = (raw['questions'] as List).first as Map;
    question['options'] = [true, false];
    (question['presentation'] as Map)['label'] = 'Sant eller falskt';
    final review = OperatorReview.fromResponse(raw);
    expect(review.questions.first.options, [true, false]);
    expect(
      review.questions.first.presentation.text('label'),
      'Sant eller falskt',
    );
    (question['presentation'] as Map).remove('label');
    expect(() => OperatorReview.fromResponse(raw), throwsStateError);
  });
  test('review request preserves exact backend revision and explicit IDs', () {
    final review = OperatorReview.fromResponse(operatorTestReview());
    expect(review.approvalRequest({'q-0', 'q-2'}, commandId: 'command'), {
      'command_id': 'command',
      'submission_id': 'submission',
      'review_revision': 'a' * 64,
      'reviewed_question_ids': ['q-0', 'q-2'],
    });
    expect(review.requiredCount, 2);
    expect(review.presentation.text('bank'), contains('25'));
  });
  test('title request preserves exact title and aware revision from GET', () {
    final definition = OperatorDefinition.fromResponse(
      operatorTestDefinition(),
    );
    expect(definition.approvalRequest, {
      'expected_title': 'Etikhandledare',
      'expected_definition_updated_at': '2026-09-23T12:00:00+00:00',
    });
  });
  test('teacher answer keys and account fields are rejected recursively', () {
    for (final key in [
      'correct',
      'correct_options',
      'keys',
      'answer_keys',
      'email',
      'attempts',
    ]) {
      final raw = operatorTestReview();
      (raw['questions'] as List).first[key] = <Object?>[0];
      expect(
        () => OperatorReview.fromResponse(raw),
        throwsStateError,
        reason: key,
      );
    }
  });
  test(
    'missing completed prose or unresolved facts never receive local fallback',
    () {
      final missing = operatorTestReview()..remove('presentation');
      expect(() => OperatorReview.fromResponse(missing), throwsStateError);
      final unresolved = operatorTestReview();
      (unresolved['presentation'] as Map)['bank'] = 'Frågor: {antal}';
      expect(() => OperatorReview.fromResponse(unresolved), throwsStateError);
      final noBundle = operatorTestInventory()..remove('text_bundles');
      expect(() => OperatorInventory.fromResponse(noBundle), throwsStateError);
    },
  );
  test('Aveli authored bank alone carries editable answer keys', () {
    final bank = OperatorBank.fromResponse(operatorTestBank());
    expect(bank.version, 3);
    expect(bank.questions.single.toRequest()['correct'], [0]);
    expect(
      bank.presentation.text('publish_body'),
      contains('versionen ändras inte'),
    );
  });
  test('Aveli explanation may be empty but must remain a string', () {
    final raw = operatorTestBank();
    final question = Map<String, Object?>.from(
      (raw['questions'] as List).single as Map,
    );
    raw['questions'] = [question];
    for (final explanation in ['', ' ', 'En förklaring']) {
      question['explanation'] = explanation;
      final bank = OperatorBank.fromResponse(raw);
      expect(bank.questions.single.explanation, explanation);
      expect(bank.questions.single.toRequest()['explanation'], explanation);
    }
    for (final explanation in <Object?>[null, false, 7, <Object?>[]]) {
      question['explanation'] = explanation;
      expect(() => OperatorBank.fromResponse(raw), throwsStateError);
    }
  });
  test('Aveli authored prompt and options preserve backend-valid U+FEFF', () {
    final raw = operatorTestBank();
    final question = (raw['questions'] as List).single as Map;
    question['prompt'] = '\ufeff';
    question['options'] = ['\ufeff', 'B', 'C', 'D'];
    final parsed = OperatorBank.fromResponse(raw).questions.single;
    expect(parsed.prompt, '\ufeff');
    expect(parsed.options, ['\ufeff', 'B', 'C', 'D']);
    expect(parsed.toRequest()['prompt'], '\ufeff');
    expect(parsed.toRequest()['options'], ['\ufeff', 'B', 'C', 'D']);
    question['id'] = '\ufeff';
    expect(() => OperatorBank.fromResponse(raw), throwsStateError);
  });
  test(
    'Aveli wire rejects each of SL07s 29 blank characters in authored text',
    () {
      const blanks =
          '\u0009\u000a\u000b\u000c\u000d\u001c\u001d\u001e\u001f\u0020'
          '\u0085\u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007'
          '\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000';
      expect(blanks.runes.length, 29);
      for (final blank in [
        '',
        ...blanks.runes.map(String.fromCharCode),
        blanks,
      ]) {
        for (final field in ['prompt', 'options']) {
          final raw = operatorTestBank();
          final question = (raw['questions'] as List).single as Map;
          question[field] = field == 'prompt' ? blank : [blank, 'B', 'C', 'D'];
          expect(
            () => OperatorBank.fromResponse(raw),
            throwsStateError,
            reason: '$field: ${blank.runes.toList()}',
          );
        }
      }
    },
  );
  test('families without placement or definition remain visible', () {
    final raw = operatorTestInventory();
    raw['items'] = [
      {
        'course_family': {'id': 'family'},
        'teacher': {'display_name': null},
        'assessment': null,
        'definition': null,
        'versions': <Object?>[],
        'presentation': {'title': 'Etik'},
      },
    ];
    final row = OperatorInventory.fromResponse(raw).items.single;
    expect(row.assessmentId, isNull);
    expect(row.definition, isNull);
    expect(row.presentation.text('title'), 'Etik');
  });
}
