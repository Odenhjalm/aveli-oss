import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/assessments/application/assessment_presentation_provider.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/assessments/data/assessment_presentation.dart';
import 'package:aveli/features/assessments/data/assessment_text.dart';
import 'package:aveli/features/assessments/data/verification_answer.dart';
import 'assessment_test_fixtures.dart';

void main() {
  test(
    'completed presentation refuses absent, empty and unresolved required text',
    () {
      for (final raw in [
        null,
        {},
        {'title': ''},
        {'title': ' '},
        {'title': 'Diplomerad {titel}'},
      ]) {
        expect(
          () =>
              SurfacePresentation.fromResponse(raw, requiredFields: {'title'}),
          throwsStateError,
        );
      }
      final value = SurfacePresentation.fromResponse(
        {'title': 'Backendens exakta titel'},
        requiredFields: {'title'},
      );
      expect(value.text('title'), 'Backendens exakta titel');
      expect(value.optional('examiner'), isNull);
      expect(() => value.text('examiner'), throwsStateError);
    },
  );

  test('a refusal never substitutes a code for its missing message', () {
    expect(
      () => SurfaceRefusal.fromResponse({'code': 'blocked', 'facts': {}}),
      throwsStateError,
    );
    final refusal = SurfaceRefusal.fromResponse({
      'code': 'blocked',
      'facts': {'id': 'private-machine-id'},
      'message': 'Backendens vägran.',
    });
    expect(refusal.message, 'Backendens vägran.');
    expect(refusal.facts['id'], 'private-machine-id');
  });

  test('question progress is the only typed numeric substitution', () {
    final text = SurfaceTextBundle.parseRequired(
      learnerTestBundles(),
      bundleIds: {'assessment.learner.v1'},
    );
    expect(questionProgressText(text: text, n: 2, total: 4), 'Fråga 2 av 4');
    expect(
      () => questionProgressText(text: text, n: 0, total: 4),
      throwsStateError,
    );
    expect(
      () => questionProgressText(text: text, n: 5, total: 4),
      throwsStateError,
    );
    final dynamic untyped = '2';
    expect(
      () => questionProgressText(text: text, n: untyped, total: 4),
      throwsA(isA<TypeError>()),
    );
    final broken = SurfaceTextBundle.parseRequired(
      [
        {
          'bundle_id': 'assessment.learner.v1',
          'texts': {
            'assessment.learner.question.progress':
                'Fråga {n} av {total} om {titel}',
          },
        },
      ],
      bundleIds: {'assessment.learner.v1'},
    );
    expect(
      () => questionProgressText(text: broken, n: 2, total: 4),
      throwsStateError,
    );
  });

  test(
    'neutral bootstrap is exactly 33 static ids and retains version/hash',
    () {
      expect(neutralAssessmentTexts.length, 33);
      expect(
        assessmentPublicPresentationIds.values.expand((ids) => ids).toSet(),
        neutralAssessmentTexts.keys.toSet(),
      );
      final result = parseAssessmentPresentationTexts(
        neutralAssessmentPayload(),
      );
      expect(result.identities.length, 6);
      expect(result.identities['assessment.learner.v1']?.version, '1');
      expect(
        result.identities['assessment.learner.v1']?.hash,
        'sha256:neutral-fixture',
      );
      expect(result.has('assessment.learner.submit_failed'), isFalse);
      expect(result.has('credential.conduct.body'), isFalse);
      expect(
        result.has('credential.badges.visibility.consent_changed'),
        isFalse,
      );
      expect(result.has('credential.badges.optin.body'), isFalse);
    },
  );

  test(
    'bootstrap rejects whole bundles, facts, templates and missing metadata',
    () {
      for (final mutate in <void Function(Map<String, Object?>)>[
        (payload) => payload['resource_id'] = 'secret-id',
        (payload) =>
            ((payload['text_bundles'] as List).first as Map)['version'] = null,
        (payload) =>
            ((((payload['text_bundles'] as List).first as Map)['texts'])
                    as Map)['assessment.studio.title.preview'] =
                'Diplomerad {titel}',
        (payload) =>
            ((((payload['text_bundles'] as List).first as Map)['texts'])
                    as Map)['assessment.studio.loading'] =
                '{person}',
        (payload) => (payload['text_bundles'] as List).removeLast(),
      ]) {
        final payload = neutralAssessmentPayload();
        mutate(payload);
        expect(
          () => parseAssessmentPresentationTexts(payload),
          throwsStateError,
        );
      }
    },
  );

  test(
    'context requires completed fields and the same authorized placement identity',
    () {
      final payload = assessmentContextFixture();
      final context = AssessmentContext.fromResponse(payload);
      expect(context.presentation.text('intro_title'), 'Delprov 1 av 1');
      expect(context.courseId, 'c-1');
      expect(
        () => AssessmentContext.fromResponse({
          ...payload,
          'assessment_id': 'foreign',
        }),
        throwsStateError,
      );
      expect(
        () =>
            AssessmentContext.fromResponse({...payload, 'presentation': null}),
        throwsStateError,
      );
    },
  );

  test('wrong result item cannot fall back to its raw lesson id', () {
    final result = subtestResultFixture();
    ((result['wrong_positions'] as List).single as Map).remove('presentation');
    expect(() => AssessmentResult.fromResponse(result), throwsStateError);
  });

  test(
    'neutral verification 404 rejects any subject fact and any extra text',
    () {
      final unknown = CredentialVerificationNotFound.fromResponse(
        verificationNotFoundPayload(),
      );
      expect(unknown.message, 'Inget diplom med det numret');
      expect(
        () => CredentialVerificationNotFound.fromResponse({
          ...verificationNotFoundPayload(),
          'holder_name': 'Hemlig person',
        }),
        throwsStateError,
      );
      final extra = verificationNotFoundPayload();
      (((extra['text_bundles'] as List).single as Map)['texts']
              as Map)['credential.verify.holder'] =
          'Hemlig person';
      expect(
        () => CredentialVerificationNotFound.fromResponse(extra),
        throwsStateError,
      );
      for (final missing in ['locale', 'version', 'hash']) {
        final missingIdentity = verificationNotFoundPayload();
        ((missingIdentity['text_bundles'] as List).single as Map).remove(
          missing,
        );
        expect(
          () => CredentialVerificationNotFound.fromResponse(missingIdentity),
          throwsStateError,
          reason: missing,
        );
      }
    },
  );
}
