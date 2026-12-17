import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'family_attempt_test_fixtures.dart';
import 'family_flow_test_support.dart';

void main() {
  Future<FamilyHarness> mount(
    WidgetTester tester,
    FamilyFlowRepository repo, {
    bool direct = true,
  }) async {
    final harness = FamilyHarness(repo, direct: direct);
    addTearDown(harness.dispose);
    addTearDown(() => tester.binding.setSurfaceSize(null));
    await harness.mount(tester);
    return harness;
  }

  testWidgets(
    'failed retained read retries selected B and keeps B for terminal refresh',
    (tester) async {
      final raw = familyAttemptFixture(state: 'closed_legacy');
      raw['closure'] = {
        ...raw['closure']! as Map,
        'retained_attempt_id': 'at-2',
        'retained_attempt': {
          'id': 'at-2',
          'version': 1,
          'started_at': '2026-09-23T12:00:00+00:00',
          'state': 'open',
          'href': '/assessments/attempts/at-2',
          'label':
              'Behållet försök · provversion 1 · startat 23 september 2026',
        },
      };
      var loseB = true;
      final repo = FamilyFlowRepository()
        ..onRead = (id) async {
          if (id == 'at-1') return FamilyAttemptLifecycle.fromResponse(raw);
          if (loseB) {
            loseB = false;
            throw StateError('lost selected read');
          }
          return familyLifecycle(state: 'submitted', id: id, passed: true);
        };
      await mount(tester, repo);
      await tapFamily(tester, 'family-retained-at-2');
      expect(repo.reads, ['at-1', 'at-2']);
      expect(find.byKey(const ValueKey('diploma-issued')), findsNothing);
      await tapFamily(tester, 'assessment-reload-result');
      expect(repo.reads, ['at-1', 'at-2', 'at-2']);
      expect(find.byKey(const ValueKey('diploma-issued')), findsOneWidget);
      await tapFamily(tester, 'family-refresh');
      expect(repo.reads, ['at-1', 'at-2', 'at-2', 'at-2']);
      expect(repo.starts, isEmpty);
      expect(repo.submits, isEmpty);
      expect(repo.cancels, isEmpty);
    },
  );

  testWidgets('legacy closure opens its actual retained attempt by GET', (
    tester,
  ) async {
    final raw = familyAttemptFixture(state: 'closed_legacy');
    raw['closure'] = {
      ...raw['closure']! as Map,
      'retained_attempt_id': 'at-2',
      'retained_attempt': {
        'id': 'at-2',
        'version': 2,
        'started_at': '2026-09-23T12:00:00+00:00',
        'state': 'open',
        'href': '/assessments/attempts/at-2',
        'label': 'Behållet försök · provversion 2 · startat 23 september 2026',
      },
    };
    final repo = FamilyFlowRepository()
      ..onRead = (id) async => id == 'at-1'
          ? FamilyAttemptLifecycle.fromResponse(raw)
          : familyLifecycle(id: id);
    await mount(tester, repo);
    await tapFamily(tester, 'family-retained-at-2');
    expect(repo.reads, ['at-1', 'at-2']);
    expect(repo.starts, isEmpty);
    expect(repo.cancels, isEmpty);
    expect(
      find.byKey(const ValueKey('assessment-question-q-1')),
      findsOneWidget,
    );
  });

  testWidgets(
    'late submit cannot replace another route after browser-style navigation',
    (tester) async {
      final pending = Completer<FamilyAttemptLifecycle>();
      final repo = FamilyFlowRepository()..onSubmit = (_, _) => pending.future;
      final h = await mount(tester, repo);
      await answerFamily(tester, settleLast: false);
      h.router.go('/other');
      await tester.pump();
      pending.complete(familyLifecycle(state: 'submitted', passed: true));
      await tester.pumpAndSettle();
      expect(find.text('other-marker'), findsOneWidget);
      expect(find.byKey(const ValueKey('diploma-issued')), findsNothing);
      expect(repo.submits, hasLength(1));
      expect(repo.cancels, isEmpty);
    },
  );

  testWidgets(
    'terminal owner course_target null cannot reuse earlier context course access',
    (tester) async {
      final repo = FamilyFlowRepository();
      final raw = familyAttemptFixture(state: 'submitted');
      raw['course_target'] = null;
      repo.onSubmit = (_, _) async => FamilyAttemptLifecycle.fromResponse(raw);
      await mount(tester, repo, direct: false);
      await acceptFamilyStart(tester);
      await answerFamily(tester);
      expect(
        find.byKey(const ValueKey('assessment-diploma-failed')),
        findsOneWidget,
      );
      expect(find.byKey(const ValueKey('assessment-back')), findsNothing);
    },
  );

  for (final missing in [
    'credential.conduct.body',
    'credential.conduct.title',
    'assessment.learner.diploma.intro.cta',
    'assessment.learner.diploma.conduct.title',
    'assessment.learner.diploma.conduct.accept',
  ]) {
    testWidgets('ready intro with missing $missing is controlled recovery', (
      tester,
    ) async {
      final raw = familyContextFixture();
      raw['text_bundles'] = [
        for (final bundle in raw['text_bundles']! as List)
          {
            ...bundle as Map,
            'texts': {...bundle['texts'] as Map}..remove(missing),
          },
      ];
      final repo = FamilyFlowRepository()..contextPayload = raw;
      await mount(tester, repo, direct: false);
      expect(tester.takeException(), isNull);
      expect(find.byKey(const ValueKey('family-recovery')), findsOneWidget);
      expect(repo.starts, isEmpty);
    });
  }

  testWidgets(
    'cold owner GET refusal shows server refusal instead of loading forever',
    (tester) async {
      final repo = FamilyFlowRepository()
        ..onRead = ((_) async => throw familyRefusal('attempt_not_found'));
      await mount(tester, repo);
      expect(find.text('Serverbesked: attempt_not_found'), findsOneWidget);
      expect(find.text('Hämtar provet…'), findsNothing);
      expect(repo.contextReads, 0);
      expect(repo.starts, isEmpty);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('explicit start freezes command and blocks double start', (
    tester,
  ) async {
    final pending = Completer<FamilyAttemptLifecycle>();
    final repo = FamilyFlowRepository()..onStart = (_) => pending.future;
    await mount(tester, repo, direct: false);
    expect(
      find.text(
        familyAttemptTexts['assessment.learner.attempt.unsaved_answers']!,
      ),
      findsOneWidget,
    );
    expect(
      tester
          .widget<FilledButton>(find.byKey(const ValueKey('assessment-start')))
          .onPressed,
      isNull,
    );
    await acceptFamilyStart(tester, settle: false);
    expect(repo.starts, hasLength(1));
    expect(repo.starts.single.commandId, matches(RegExp(r'^[0-9a-f-]{36}$')));
    expect(repo.starts.single.conductTextVersion, 1);
    await tester.tap(find.byKey(const ValueKey('assessment-start')));
    expect(repo.starts, hasLength(1));
    pending.complete(familyLifecycle());
    await tester.pumpAndSettle();
    expect(
      find.byKey(const ValueKey('assessment-question-q-1')),
      findsOneWidget,
    );
  });

  testWidgets(
    'lost start reads canonical state then retries identical command and body',
    (tester) async {
      final repo = FamilyFlowRepository()
        ..onStart = (_) async => throw StateError('lost response');
      await mount(tester, repo, direct: false);
      await acceptFamilyStart(tester);
      final first = repo.starts.single;
      expect(find.byKey(const ValueKey('family-retry-start')), findsNothing);
      await tapFamily(tester, 'assessment-reload-result');
      expect(repo.overviewReads, 1);
      repo.onStart = (_) async =>
          familyLifecycle(state: 'submitted', passed: true);
      await tapFamily(tester, 'family-retry-start');
      expect(repo.starts, hasLength(2));
      expect(identical(repo.starts[0], repo.starts[1]), isTrue);
      expect(repo.starts.last.toJson(), first.toJson());
      expect(find.byKey(const ValueKey('diploma-issued')), findsOneWidget);
      expect(
        find.byKey(const ValueKey('assessment-question-q-1')),
        findsNothing,
      );
    },
  );

  testWidgets(
    'definitively outdated conduct after lost start permits fresh accepted command after canonical read',
    (tester) async {
      final repo = FamilyFlowRepository()
        ..onStart = (_) async => throw StateError('lost');
      await mount(tester, repo, direct: false);
      await acceptFamilyStart(tester);
      final original = repo.starts.single;
      await tapFamily(tester, 'assessment-reload-result');
      repo.onStart = (_) async =>
          throw familyRefusal('conduct_text_version_unknown');
      await tapFamily(tester, 'family-retry-start');
      final raw = familyContextFixture();
      raw['gate'] = {...raw['gate']! as Map, 'conduct_text_version': 2};
      repo.contextPayload = raw;
      await tapFamily(tester, 'assessment-reload-result');
      expect(find.byKey(const ValueKey('family-retry-start')), findsNothing);
      expect(
        tester
            .widget<CheckboxListTile>(
              find.byKey(const ValueKey('assessment-conduct-accept')),
            )
            .value,
        isFalse,
      );
      repo.onStart = (_) async => familyLifecycle();
      await acceptFamilyStart(tester);
      expect(repo.starts, hasLength(3));
      expect(repo.starts[1].commandId, original.commandId);
      expect(repo.starts.last.commandId, isNot(original.commandId));
      expect(repo.starts.last.conductTextVersion, 2);
    },
  );

  testWidgets(
    'lost start finds an open attempt and resumes by GET without another POST',
    (tester) async {
      final repo = FamilyFlowRepository()
        ..onStart = (_) async => throw StateError('lost');
      await mount(tester, repo, direct: false);
      await acceptFamilyStart(tester);
      repo.overview = familyOverviewFixture(
        openAttempt: familyAttemptFixture(),
      );
      await tapFamily(tester, 'assessment-reload-result');
      expect(
        find.byKey(const ValueKey('assessment-conduct-accept')),
        findsNothing,
      );
      await tapFamily(tester, 'family-next-action');
      expect(repo.starts, hasLength(1));
      expect(repo.reads, ['at-1']);
      expect(
        find.byKey(const ValueKey('assessment-question-q-1')),
        findsOneWidget,
      );
    },
  );

  testWidgets(
    'direct attempt loads original questions without current gate or conduct',
    (tester) async {
      final repo = FamilyFlowRepository();
      await mount(tester, repo);
      expect(repo.contextReads, 0);
      expect(repo.overviewReads, 0);
      expect(repo.starts, isEmpty);
      expect(repo.reads, ['at-1']);
      expect(
        find.byKey(const ValueKey('assessment-conduct-accept')),
        findsNothing,
      );
      expect(
        find.text(
          'Provversion 1 · startat 23 september 2026 kl. 12.00 (svensk tid)',
        ),
        findsOneWidget,
      );
      expect(
        find.text(
          familyAttemptTexts['assessment.learner.attempt.unsaved_answers']!,
        ),
        findsOneWidget,
      );
      expect(
        tester.widget<RadioGroup<int>>(find.byType(RadioGroup<int>)).groupValue,
        isNull,
      );
    },
  );

  testWidgets(
    'two visits receive same attempt and clear only local answers on reentry',
    (tester) async {
      final repo = FamilyFlowRepository();
      final h = await mount(tester, repo);
      await tapFamily(tester, 'assessment-option-1');
      h.router.go('/other');
      await tester.pumpAndSettle();
      h.router.go('/assessments/attempts/at-1');
      await tester.pumpAndSettle();
      expect(repo.reads, ['at-1', 'at-1']);
      expect(repo.starts, isEmpty);
      expect(repo.cancels, isEmpty);
      expect(repo.submits, isEmpty);
      expect(
        tester.widget<RadioGroup<int>>(find.byType(RadioGroup<int>)).groupValue,
        isNull,
      );
    },
  );

  testWidgets(
    '25 unanswered questions submit empty student answers without local grading',
    (tester) async {
      final repo = FamilyFlowRepository()
        ..onRead = ((_) async => familyLifecycle(count: 25));
      await mount(tester, repo);
      await answerFamily(tester, count: 25, select: false);
      expect(repo.submits, hasLength(1));
      expect(repo.submits.single.answers, isEmpty);
      expect(
        find.byKey(const ValueKey('assessment-diploma-failed')),
        findsOneWidget,
      );
      expect(find.text('50 % rätt.'), findsOneWidget);
      expect(find.byKey(const ValueKey('assessment-wrong-1')), findsNothing);
    },
  );

  testWidgets(
    'pending submit locks input; unknown and failed read cannot submit again',
    (tester) async {
      final pending = Completer<FamilyAttemptLifecycle>();
      final repo = FamilyFlowRepository()..onSubmit = (_, _) => pending.future;
      await mount(tester, repo);
      await answerFamily(tester, settleLast: false);
      expect(repo.submits, hasLength(1));
      expect(
        tester
            .widget<FilledButton>(find.byKey(const ValueKey('assessment-next')))
            .onPressed,
        isNull,
      );
      expect(
        tester
            .widget<RadioListTile<int>>(
              find.byKey(const ValueKey('assessment-option-0')),
            )
            .enabled,
        isFalse,
      );
      pending.completeError(StateError('transport'));
      await tester.pumpAndSettle();
      repo.onRead = (_) async => throw StateError('read transport');
      await tapFamily(tester, 'assessment-reload-result');
      expect(repo.submits, hasLength(1));
      expect(
        tester
            .widget<FilledButton>(find.byKey(const ValueKey('assessment-next')))
            .onPressed,
        isNull,
      );
      repo.onRead = (_) async => familyLifecycle();
      await tapFamily(tester, 'assessment-reload-result');
      expect(
        find.byKey(const ValueKey('assessment-question-q-2')),
        findsOneWidget,
      );
      expect(
        tester.widget<RadioGroup<int>>(find.byType(RadioGroup<int>)).groupValue,
        1,
      );
      repo.onSubmit = (_, _) async => familyLifecycle(state: 'submitted');
      await tapFamily(tester, 'assessment-next');
      expect(repo.submits, hasLength(2));
      expect(repo.submits.last.answers, {
        'q-1': [1],
        'q-2': [1],
      });
      expect(repo.submits.last.attemptId, 'at-1');
    },
  );

  for (final state in [
    'submitted',
    'aborted',
    'closed_retired',
    'closed_legacy',
  ]) {
    testWidgets(
      'uncertain submit recovers canonical $state without another mutation',
      (tester) async {
        final repo = FamilyFlowRepository()
          ..onSubmit = (_, _) async => throw StateError('lost');
        await mount(tester, repo);
        await answerFamily(tester);
        repo.onRead = (_) async =>
            familyLifecycle(state: state, passed: state == 'submitted');
        await tapFamily(tester, 'assessment-reload-result');
        expect(repo.submits, hasLength(1));
        expect(repo.starts, isEmpty);
        expect(find.byKey(const ValueKey('assessment-next')), findsNothing);
        expect(
          find.byKey(
            ValueKey(
              state == 'submitted' ? 'diploma-issued' : 'family-closure-at-1',
            ),
          ),
          findsOneWidget,
        );
      },
    );
  }

  testWidgets(
    'answers_invalid preserves editable answers without a mandatory read',
    (tester) async {
      final repo = FamilyFlowRepository()
        ..onSubmit = (_, _) async => throw familyRefusal('answers_invalid');
      await mount(tester, repo);
      await answerFamily(tester);
      expect(find.text('Serverbesked: answers_invalid'), findsOneWidget);
      expect(
        find.byKey(const ValueKey('assessment-reload-result')),
        findsNothing,
      );
      await tapFamily(tester, 'assessment-option-0');
      repo.onSubmit = (_, _) async => familyLifecycle(state: 'submitted');
      await tapFamily(tester, 'assessment-next');
      expect(repo.submits.last.answers['q-2'], [0]);
      expect(repo.reads, ['at-1']);
    },
  );

  for (final code in [
    'assessment_integrity_invalid',
    'diploma_not_ready',
    'already_submitted',
  ]) {
    testWidgets('$code retains input and requires canonical read', (
      tester,
    ) async {
      final repo = FamilyFlowRepository()
        ..onSubmit = (_, _) async => throw familyRefusal(code);
      await mount(tester, repo);
      await answerFamily(tester);
      expect(find.text('Serverbesked: $code'), findsOneWidget);
      expect(
        tester.widget<RadioGroup<int>>(find.byType(RadioGroup<int>)).groupValue,
        1,
      );
      expect(
        tester
            .widget<FilledButton>(find.byKey(const ValueKey('assessment-next')))
            .onPressed,
        isNull,
      );
      await tapFamily(tester, 'assessment-reload-result');
      expect(repo.reads, ['at-1', 'at-1']);
      expect(repo.submits, hasLength(1));
    });
  }

  testWidgets(
    'changed pinned draw is refused on recovery with local answers intact',
    (tester) async {
      final repo = FamilyFlowRepository()
        ..onSubmit = (_, _) async => throw StateError('lost');
      await mount(tester, repo);
      await answerFamily(tester);
      final changed = familyAttemptFixture();
      final questions = List<Object?>.from(changed['questions']! as List);
      questions[0] = {
        ...questions[0]! as Map,
        'prompt': 'Changed source question',
      };
      changed['questions'] = questions;
      repo.onRead = (_) async => FamilyAttemptLifecycle.fromResponse(changed);
      await tapFamily(tester, 'assessment-reload-result');
      expect(find.text('Changed source question'), findsNothing);
      expect(
        tester.widget<RadioGroup<int>>(find.byType(RadioGroup<int>)).groupValue,
        1,
      );
      expect(
        tester
            .widget<FilledButton>(find.byKey(const ValueKey('assessment-next')))
            .onPressed,
        isNull,
      );
    },
  );

  for (final winner in ['submitted', 'aborted', 'closed_retired']) {
    testWidgets('cancel renders actual winning state $winner', (tester) async {
      final repo = FamilyFlowRepository()
        ..onCancel = (_, _) async =>
            familyLifecycle(state: winner, passed: winner == 'submitted');
      await mount(tester, repo);
      await tapFamily(tester, 'family-cancel');
      expect(repo.cancels, isEmpty);
      await tapFamily(tester, 'family-cancel-confirm');
      expect(repo.cancels, hasLength(1));
      expect(
        repo.cancels.single.commandId,
        matches(RegExp(r'^[0-9a-f-]{36}$')),
      );
      expect(find.byKey(const ValueKey('assessment-next')), findsNothing);
      if (winner == 'submitted') {
        expect(find.byKey(const ValueKey('diploma-issued')), findsOneWidget);
      }
      if (winner == 'closed_retired') {
        expect(find.textContaining('24 timmar'), findsNothing);
      }
    });
  }

  testWidgets(
    'lost cancel must reread and retries original cancel identity after confirmation',
    (tester) async {
      final repo = FamilyFlowRepository()
        ..onCancel = (_, _) async => throw StateError('lost');
      await mount(tester, repo);
      await tapFamily(tester, 'assessment-option-1');
      await tapFamily(tester, 'family-cancel');
      await tapFamily(tester, 'family-cancel-confirm');
      expect(
        tester
            .widget<TextButton>(find.byKey(const ValueKey('family-cancel')))
            .onPressed,
        isNull,
      );
      await tapFamily(tester, 'assessment-reload-result');
      expect(
        tester.widget<RadioGroup<int>>(find.byType(RadioGroup<int>)).groupValue,
        1,
      );
      repo.onCancel = (_, _) async => familyLifecycle(state: 'aborted');
      await tapFamily(tester, 'family-cancel');
      await tapFamily(tester, 'family-cancel-confirm');
      expect(repo.cancels, hasLength(2));
      expect(repo.cancels.first.commandId, repo.cancels.last.commandId);
    },
  );

  testWidgets(
    'retired next-start reads current intro and requires fresh explicit conduct',
    (tester) async {
      final repo = FamilyFlowRepository()
        ..onRead = ((_) async =>
            familyLifecycle(state: 'closed_retired', nextAction: 'start'));
      await mount(tester, repo);
      await tapFamily(tester, 'family-next-action');
      expect(repo.contextReads, 1);
      expect(repo.starts, isEmpty);
      expect(
        find.byKey(const ValueKey('assessment-conduct-accept')),
        findsOneWidget,
      );
      expect(
        tester
            .widget<CheckboxListTile>(
              find.byKey(const ValueKey('assessment-conduct-accept')),
            )
            .value,
        isFalse,
      );
      expect(
        tester
            .widget<FilledButton>(
              find.byKey(const ValueKey('assessment-start')),
            )
            .onPressed,
        isNull,
      );
    },
  );

  testWidgets(
    'revoked historical pass shows record without active gratitude or current context',
    (tester) async {
      final raw = familyAttemptFixture(
        state: 'submitted',
        passed: true,
        credentialStatus: 'revoked',
      );
      raw['course_target'] = null;
      final repo = FamilyFlowRepository()
        ..onRead = ((_) async => FamilyAttemptLifecycle.fromResponse(raw));
      await mount(tester, repo);
      expect(find.byKey(const ValueKey('diploma-issued')), findsNothing);
      expect(find.byKey(const ValueKey('diploma-revoked')), findsOneWidget);
      expect(find.text('Diplomet är återkallat'), findsOneWidget);
      expect(
        find.textContaining('provversion 1 · AV-2026-000041'),
        findsOneWidget,
      );
      expect(find.byKey(const ValueKey('assessment-back')), findsNothing);
      expect(repo.contextReads, 0);
    },
  );

  testWidgets(
    'passed result with pending practice renders the backend pending card',
    (tester) async {
      final pending = familyLifecycle(
        state: 'submitted',
        passed: true,
        pendingPractice: true,
      );
      final repo = FamilyFlowRepository()..onRead = ((_) async => pending);
      await mount(tester, repo);
      expect(tester.takeException(), isNull);
      expect(find.byKey(const ValueKey('diploma-pending')), findsOneWidget);
      expect(find.text('Du har klarat slutprovet.'), findsOneWidget);
      expect(
        find.text('Diplomet utfärdas när din praktik är bekräftad.'),
        findsOneWidget,
      );
      expect(find.byKey(const ValueKey('family-recovery')), findsNothing);
      expect(find.byKey(const ValueKey('diploma-issued')), findsNothing);
      expect(repo.starts, isEmpty);
    },
  );

  testWidgets(
    'direct constructed passed result without credential is controlled recovery',
    (tester) async {
      final valid = familyLifecycle(state: 'submitted', passed: true);
      final original = valid.result!;
      final invalid = FamilyAttemptLifecycle(
        state: valid.state,
        attempt: valid.attempt,
        version: valid.version,
        courseFamilyId: valid.courseFamilyId,
        questions: const [],
        nextAction: valid.nextAction,
        presentation: valid.presentation,
        text: valid.text,
        result: DiplomaResult(
          attemptId: original.attemptId,
          submittedAt: original.submittedAt,
          passed: true,
          text: original.text,
          presentation: original.presentation,
          percentCorrect: 100,
          nextAttemptAt: null,
          credential: null,
        ),
      );
      final repo = FamilyFlowRepository()..onRead = ((_) async => invalid);
      await mount(tester, repo);
      expect(tester.takeException(), isNull);
      expect(find.byKey(const ValueKey('family-recovery')), findsOneWidget);
      expect(find.byKey(const ValueKey('diploma-issued')), findsNothing);
      expect(repo.starts, isEmpty);
    },
  );

  testWidgets(
    'auth change discards answer buffer and old delayed submit result',
    (tester) async {
      final pending = Completer<FamilyAttemptLifecycle>();
      final repo = FamilyFlowRepository()..onSubmit = (_, _) => pending.future;
      final h = await mount(tester, repo);
      await answerFamily(tester, settleLast: false);
      repo.onRead = (_) async => throw familyRefusal('attempt_not_found');
      h.changeUser();
      await tester.pump();
      pending.complete(familyLifecycle(state: 'submitted', passed: true));
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey('diploma-issued')), findsNothing);
      expect(
        find.byKey(const ValueKey('assessment-question-q-2')),
        findsNothing,
      );
      expect(repo.submits, hasLength(1));
    },
  );

  group('evidence recovery (C1-S05a, DPP-M05-RATTELSE-3)', () {
    testWidgets(
      'a recovery refusal renders the case Aveli reads and the request opens it once',
      (tester) async {
        final repo = FamilyFlowRepository()
          ..onRead = ((_) async => throw familyRecoveryRefusal())
          ..onRecoveryRead = ((_) async =>
              EvidenceRecovery.fromResponse(evidenceRecoveryFixture()))
          ..onRecoveryRequest = ((_, _) async => EvidenceRecovery.fromResponse(
            evidenceRecoveryFixture(state: 'recorded'),
          ));
        await mount(tester, repo);
        expect(find.byKey(const ValueKey('diploma-recovery')), findsOneWidget);
        expect(find.text(evidenceRecoveryRequiredBody), findsOneWidget);
        expect(find.text(evidenceRecoveryRequestLabel), findsOneWidget);
        expect(find.byKey(const ValueKey('assessment-refusal')), findsNothing);
        expect(find.byKey(const ValueKey('family-recovery')), findsNothing);
        expect(find.text('Hämtar provet…'), findsNothing);
        expect(repo.recoveryReads, ['at-1']);
        expect(repo.starts, isEmpty);
        await tester.tap(find.byKey(const ValueKey('diploma-recovery-action')));
        await tester.pumpAndSettle();
        expect(repo.recoveryRequests, hasLength(1));
        expect(repo.recoveryRequests.single.attemptId, 'at-1');
        expect(
          repo.recoveryRequests.single.commandId,
          matches(RegExp(r'^[0-9a-f-]{36}$')),
        );
        expect(find.text(evidenceRecoveryRecordedBody), findsOneWidget);
        expect(find.text(evidenceRecoveryViewLabel), findsOneWidget);
        await tester.tap(find.byKey(const ValueKey('diploma-recovery-action')));
        await tester.pumpAndSettle();
        expect(repo.recoveryRequests, hasLength(1));
        expect(repo.recoveryReads, ['at-1', 'at-1']);
        expect(tester.takeException(), isNull);
      },
    );

    testWidgets('an already recorded case is shown without any request', (
      tester,
    ) async {
      final repo = FamilyFlowRepository()
        ..onRead = ((_) async => throw familyRecoveryRefusal())
        ..onRecoveryRead = ((_) async => EvidenceRecovery.fromResponse(
          evidenceRecoveryFixture(state: 'recorded', recoveryRef: 'case-9'),
        ));
      await mount(tester, repo);
      expect(find.text(evidenceRecoveryRecordedBody), findsOneWidget);
      await tester.tap(find.byKey(const ValueKey('diploma-recovery-action')));
      await tester.pumpAndSettle();
      expect(repo.recoveryRequests, isEmpty);
      expect(repo.recoveryReads, hasLength(2));
      expect(tester.takeException(), isNull);
    });

    testWidgets(
      'the request targets the attempt the backend names, not the one that was read',
      (tester) async {
        final repo = FamilyFlowRepository()
          ..onRead = ((_) async => throw familyRecoveryRefusal())
          ..onRecoveryRead = ((_) async => EvidenceRecovery.fromResponse(
            evidenceRecoveryFixture(attemptId: 'at-0'),
          ))
          ..onRecoveryRequest = ((_, _) async => EvidenceRecovery.fromResponse(
            evidenceRecoveryFixture(state: 'recorded', attemptId: 'at-0'),
          ));
        await mount(tester, repo);
        await tester.tap(find.byKey(const ValueKey('diploma-recovery-action')));
        await tester.pumpAndSettle();
        expect(repo.recoveryRequests.single.attemptId, 'at-0');
        expect(tester.takeException(), isNull);
      },
    );

    testWidgets(
      'when the case read is not a refusal the embedded required state still offers the request',
      (tester) async {
        final repo = FamilyFlowRepository()
          ..onRead = ((_) async => throw familyRecoveryRefusal())
          ..onRecoveryRead = ((_) async => throw StateError('offline'))
          ..onRecoveryRequest = ((_, _) async => EvidenceRecovery.fromResponse(
            evidenceRecoveryFixture(state: 'recorded'),
          ));
        await mount(tester, repo);
        expect(find.text(evidenceRecoveryRequiredBody), findsOneWidget);
        await tester.tap(find.byKey(const ValueKey('diploma-recovery-action')));
        await tester.pumpAndSettle();
        expect(repo.recoveryRequests, hasLength(1));
        expect(find.text(evidenceRecoveryRecordedBody), findsOneWidget);
        expect(tester.takeException(), isNull);
      },
    );

    testWidgets(
      'a request with an unknown outcome is retried with the same command id; '
      'an answered one is never reused',
      (tester) async {
        var attempt = 0;
        final repo = FamilyFlowRepository()
          ..onRead = ((_) async => throw familyRecoveryRefusal())
          ..onRecoveryRead = ((_) async =>
              EvidenceRecovery.fromResponse(evidenceRecoveryFixture()));
        repo.onRecoveryRequest = (_, _) async {
          attempt += 1;
          if (attempt == 1) throw StateError('offline');
          if (attempt == 2) throw familyRefusal('command_conflict');
          return EvidenceRecovery.fromResponse(
            evidenceRecoveryFixture(state: 'recorded'),
          );
        };
        await mount(tester, repo);
        await tester.tap(find.byKey(const ValueKey('diploma-recovery-action')));
        await tester.pumpAndSettle();
        expect(find.byKey(const ValueKey('diploma-recovery')), findsOneWidget);
        await tester.tap(find.byKey(const ValueKey('diploma-recovery-action')));
        await tester.pumpAndSettle();
        expect(repo.recoveryRequests, hasLength(2));
        expect(
          repo.recoveryRequests[1].commandId,
          repo.recoveryRequests[0].commandId,
        );
        expect(find.text('Serverbesked: command_conflict'), findsOneWidget);
        expect(find.byKey(const ValueKey('diploma-recovery')), findsNothing);
        await tester.tap(
          find.descendant(
            of: find.byKey(const ValueKey('family-recovery')),
            matching: find.byType(FilledButton),
          ),
        );
        await tester.pumpAndSettle();
        await tester.tap(find.byKey(const ValueKey('diploma-recovery-action')));
        await tester.pumpAndSettle();
        expect(repo.recoveryRequests, hasLength(3));
        expect(
          repo.recoveryRequests[2].commandId,
          isNot(repo.recoveryRequests[0].commandId),
        );
        expect(find.text(evidenceRecoveryRecordedBody), findsOneWidget);
        expect(tester.takeException(), isNull);
      },
    );

    testWidgets('a refused request shows the server refusal, not the case', (
      tester,
    ) async {
      final repo = FamilyFlowRepository()
        ..onRead = ((_) async => throw familyRecoveryRefusal())
        ..onRecoveryRead = ((_) async =>
            EvidenceRecovery.fromResponse(evidenceRecoveryFixture()))
        ..onRecoveryRequest = ((_, _) async =>
            throw familyRefusal('qualification_recovery_not_applicable'));
      await mount(tester, repo);
      await tester.tap(find.byKey(const ValueKey('diploma-recovery-action')));
      await tester.pumpAndSettle();
      expect(
        find.text('Serverbesked: qualification_recovery_not_applicable'),
        findsOneWidget,
      );
      expect(find.byKey(const ValueKey('diploma-recovery')), findsNothing);
      expect(tester.takeException(), isNull);
    });

    testWidgets(
      'without any backend text the view falls back to the neutral retry, never a composed refusal',
      (tester) async {
        final repo = FamilyFlowRepository()
          ..onRead = ((_) async => throw familyRecoveryRefusal(malformed: true))
          ..onRecoveryRead = ((_) async => throw const FormatException('bad'));
        await mount(tester, repo);
        expect(
          find.text('Resultatet kunde inte hämtas. Försök igen.'),
          findsOneWidget,
        );
        expect(find.byKey(const ValueKey('diploma-recovery')), findsNothing);
        expect(find.byKey(const ValueKey('assessment-refusal')), findsNothing);
        expect(tester.takeException(), isNull);
      },
    );
  });
}
