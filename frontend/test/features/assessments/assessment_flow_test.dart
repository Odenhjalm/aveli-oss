import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/assessments/application/assessment_presentation_provider.dart';
import 'package:aveli/features/assessments/application/assessment_providers.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/assessments/data/assessments_repository.dart';
import 'package:aveli/features/assessments/presentation/assessment_page.dart';
import 'package:aveli/shared/theme/light_theme.dart';
import 'package:aveli/shared/widgets/glass_card.dart';
import 'assessment_test_fixtures.dart';
import 'family_attempt_test_fixtures.dart';

class _FakeRepository implements AssessmentsRepository {
  @override
  Future<EvidenceRecovery> fetchQualificationRecovery(String attemptId) =>
      throw UnimplementedError('family-only recovery');

  @override
  Future<EvidenceRecovery> requestQualificationRecovery(
    String attemptId, {
    required String commandId,
  }) => throw UnimplementedError('family-only recovery');

  _FakeRepository({this.diploma = false, AssessmentResult? result})
    : result = result ?? AssessmentResult.fromResponse(subtestResultFixture());

  final bool diploma;
  final AssessmentResult result;
  int contextCalls = 0;
  int startCalls = 0;
  int submitCalls = 0;
  int readCalls = 0;
  int? lastConductTextVersion;
  Map<String, List<int>>? submitted;
  Object? startError;
  Map<String, Object?>? startPayload;
  Future<AssessmentContext> Function()? contextHandler;
  Future<AssessmentResult> Function()? submitHandler;
  Future<AssessmentResult> Function()? readHandler;

  @override
  Future<AssessmentContext> fetchContext(String assessmentId) async {
    contextCalls += 1;
    if (contextHandler != null) return contextHandler!();
    return AssessmentContext.fromResponse(
      diploma ? familyContextFixture() : assessmentContextFixture(),
    );
  }

  @override
  Future<AssessmentAttemptStart> startAttempt(
    String assessmentId, {
    int? conductTextVersion,
  }) async {
    startCalls += 1;
    lastConductTextVersion = conductTextVersion;
    if (startError != null) throw startError!;
    return AssessmentAttemptStart.fromResponse(
      startPayload ?? assessmentStartFixture(diploma: diploma),
    );
  }

  @override
  Future<AssessmentResult> submitAttempt(
    String attemptId, {
    required Map<String, List<int>> answers,
  }) async {
    expect(attemptId, 'at-1');
    submitCalls += 1;
    submitted = answers;
    if (submitHandler != null) return submitHandler!();
    return result;
  }

  @override
  Future<AssessmentResult> fetchAttemptResult(String attemptId) async {
    expect(attemptId, 'at-1');
    readCalls += 1;
    if (readHandler != null) return readHandler!();
    return result;
  }

  @override
  Future<CourseAssessmentsPayload> fetchCourseAssessments(String courseId) =>
      throw StateError('not used by direct-link context');
  @override
  Future<DiplomaGatePayload> fetchDiplomaGate(String courseFamilyId) =>
      throw StateError('not used by direct-link context');

  @override
  Future<FamilyAttemptLifecycle> startFamilyAttempt(
    FamilyAttemptStartCommand command,
  ) async {
    startCalls += 1;
    lastConductTextVersion = command.conductTextVersion;
    if (startError != null) throw startError!;
    return FamilyAttemptLifecycle.fromResponse(
      familyAttemptFixture(
        command: {
          'id': command.commandId,
          'action': 'start',
          'resolution': 'started',
          'original_http_status': 201,
          'replayed': false,
        },
      ),
    );
  }

  @override
  Future<FamilyAttemptLifecycle> submitFamilyAttempt(
    String attemptId, {
    required Map<String, List<int>> answers,
  }) async {
    expect(attemptId, 'at-1');
    submitCalls += 1;
    submitted = answers;
    return FamilyAttemptLifecycle.fromResponse(
      familyAttemptFixture(state: 'submitted', passed: result.passed),
    );
  }

  @override
  Future<FamilyAttemptLifecycle> fetchFamilyAttempt(String attemptId) async {
    readCalls += 1;
    return FamilyAttemptLifecycle.fromResponse(
      familyAttemptFixture(attemptId: attemptId),
    );
  }

  @override
  Future<FamilyAttemptOverview> fetchFamilyAttemptState(
    String familyId,
  ) async => FamilyAttemptOverview.fromResponse(familyOverviewFixture());

  @override
  Future<FamilyAttemptLifecycle> cancelFamilyAttempt(
    String attemptId, {
    required String commandId,
  }) => throw StateError('Cancel is not requested in this regression');
}

Widget _app(
  _FakeRepository repository, {
  String? courseId,
  String? familyId,
  Future<SurfaceTextBundle> Function()? bootstrap,
  bool contrastHost = false,
}) => ProviderScope(
  overrides: [
    authSessionScopeProvider.overrideWithValue(
      const AuthSessionScope.authenticated(userId: 'learner-a', generation: 1),
    ),
    assessmentsRepositoryProvider.overrideWithValue(repository),
    assessmentPresentationTextsProvider.overrideWith((ref) async {
      if (bootstrap != null) return bootstrap();
      return neutralAssessmentBundle();
    }),
  ],
  child: MaterialApp(
    theme: contrastHost ? buildLightTheme() : null,
    home: Scaffold(
      backgroundColor: contrastHost ? Colors.black : null,
      body: AssessmentFlow(
        assessmentId: repository.diploma ? 'd-1' : 'a-1',
        courseId: courseId,
        courseFamilyId: familyId,
      ),
    ),
  ),
);

Future<void> _answerAll(WidgetTester tester) async {
  for (var i = 0; i < 2; i++) {
    await tester.tap(find.byKey(const ValueKey<String>('assessment-option-1')));
    await tester.pump();
    if (i == 1) expect(find.text('Lämna in svaren'), findsOneWidget);
    await tester.tap(find.byKey(const ValueKey<String>('assessment-next')));
    await tester.pumpAndSettle();
  }
}

Future<void> _start(WidgetTester tester) async {
  await tester.tap(find.byKey(const ValueKey<String>('assessment-start')));
  await tester.pumpAndSettle();
}

void main() {
  for (final options in [
    <String>['Falskt', 'Sant'],
    <String>['Sant', 'Falskt'],
  ]) {
    testWidgets('boolean wire order $options keeps selected index', (
      tester,
    ) async {
      final repository = _FakeRepository();
      final payload = assessmentStartFixture();
      final questions = List<Object?>.from(payload['questions']! as List);
      payload['questions'] = questions;
      questions[0] = {
        ...Map<String, Object?>.from(questions[0] as Map),
        'kind': 'boolean',
        'options': options,
      };
      repository.startPayload = payload;
      await tester.pumpWidget(_app(repository));
      await tester.pumpAndSettle();
      await _start(tester);
      expect(find.text('Välj ett alternativ.'), findsOneWidget);
      final radios = tester
          .widgetList<RadioListTile<int>>(find.byType(RadioListTile<int>))
          .toList();
      expect(radios.map((r) => (r.title! as Text).data), options);
      await _answerAll(tester);
      expect(repository.submitted!['q-1'], [1]);
      expect(repository.submitCalls, 1);
    });
  }
  for (final indexes in [
    <int>[0],
    <int>[0, 2],
  ]) {
    testWidgets(
      'multi help permits selections $indexes without counting correct answers',
      (tester) async {
        final repository = _FakeRepository();
        final payload = assessmentStartFixture();
        final questions = List<Object?>.from(payload['questions']! as List);
        payload['questions'] = questions;
        questions[0] = {
          ...Map<String, Object?>.from(questions[0] as Map),
          'kind': 'multi',
          'presentation': {'help': 'Markera alla alternativ som stämmer.'},
        };
        repository.startPayload = payload;
        await tester.pumpWidget(_app(repository));
        await tester.pumpAndSettle();
        await _start(tester);
        expect(
          find.text('Markera alla alternativ som stämmer.'),
          findsOneWidget,
        );
        for (final index in indexes) {
          await tester.tap(
            find.byKey(ValueKey<String>('assessment-option-$index')),
          );
          await tester.pump();
        }
        await tester.tap(find.byKey(const ValueKey<String>('assessment-next')));
        await tester.pumpAndSettle();
        await tester.tap(
          find.byKey(const ValueKey<String>('assessment-option-1')),
        );
        await tester.pump();
        await tester.tap(find.byKey(const ValueKey<String>('assessment-next')));
        await tester.pumpAndSettle();
        expect(repository.submitted!['q-1'], indexes);
      },
    );
  }
  testWidgets(
    'intro questions and results keep opaque surfaces over dark media',
    (tester) async {
      await tester.pumpWidget(_app(_FakeRepository(), contrastHost: true));
      await tester.pumpAndSettle();
      void check() {
        final cards = tester
            .widgetList<GlassCard>(find.byType(GlassCard))
            .toList();
        expect(cards, isNotEmpty);
        for (final card in cards) {
          final background = Color.alphaBlend(
            Colors.white.withValues(alpha: card.opacity),
            Colors.black,
          );
          expect(
            (background.computeLuminance() + 0.05) / 0.05,
            greaterThanOrEqualTo(4.5),
          );
          expect(card.opacity, 1);
        }
      }

      check();
      await _start(tester);
      check();
      await _answerAll(tester);
      check();
    },
  );
  testWidgets(
    'direct subtest link renders canonical context and wrong source title, retry starts again',
    (tester) async {
      final repository = _FakeRepository();
      await tester.pumpWidget(
        _app(
          repository,
          courseId: 'foreign-course',
          familyId: 'foreign-family',
        ),
      );
      await tester.pumpAndSettle();
      expect(repository.contextCalls, 1);
      expect(find.text('Delprov 1 av 1'), findsOneWidget);
      expect(
        find.byKey(const ValueKey<String>('assessment-conduct-accept')),
        findsNothing,
      );
      await _start(tester);
      expect(find.text('Fråga 1 av 2'), findsOneWidget);
      await _answerAll(tester);
      expect(repository.submitted, {
        'q-1': [1],
        'q-2': [1],
      });
      expect(find.text('1 av 2 rätt.'), findsOneWidget);
      expect(find.text('Fråga 2 · Solen · block 1'), findsOneWidget);
      expect(find.textContaining('l-3'), findsNothing);
      expect(find.text('Läs om stycket om Solen.'), findsOneWidget);
      expect(
        find.byKey(const ValueKey<String>('assessment-open-lesson-l-3')),
        findsOneWidget,
      );
      await tester.tap(find.byKey(const ValueKey<String>('assessment-retry')));
      await tester.pumpAndSettle();
      expect(repository.startCalls, 2);
      expect(find.text('Fråga 1 av 2'), findsOneWidget);
    },
  );

  testWidgets(
    'diploma direct link requires conduct and renders complete draw and failed cooldown',
    (tester) async {
      final repository = _FakeRepository(
        diploma: true,
        result: AssessmentResult.fromResponse(diplomaFailureFixture()),
      );
      await tester.pumpWidget(_app(repository));
      await tester.pumpAndSettle();
      expect(find.text('Du lovar aldrig ett resultat.'), findsOneWidget);
      expect(find.text('Examinator: Demo'), findsOneWidget);
      expect(
        find.textContaining('22 frågor från hela utbildningen'),
        findsOneWidget,
      );
      final start = find.byKey(const ValueKey<String>('assessment-start'));
      expect(tester.widget<FilledButton>(start).onPressed, isNull);
      await tester.tap(
        find.byKey(const ValueKey<String>('assessment-conduct-accept')),
      );
      await tester.pump();
      await _start(tester);
      expect(repository.lastConductTextVersion, 1);
      await _answerAll(tester);
      expect(find.text('50 % rätt.'), findsOneWidget);
      expect(
        find.text(
          'Alla rätt krävs. Du kan göra om provet 24 september 2026 kl. 12.05 (svensk tid).',
        ),
        findsOneWidget,
      );
      expect(
        find.text(
          'Du kan tidigast starta ett nytt diplomförsök 24 september 2026 kl. 12.05 (svensk tid). Då behöver de vanliga startvillkoren också vara uppfyllda.',
        ),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey<String>('assessment-wrong-1')),
        findsNothing,
      );
      expect(find.textContaining('Fråga nummer'), findsNothing);
    },
  );

  testWidgets(
    'uncertain submit retains answers and reads the same result without a second submit',
    (tester) async {
      final repository = _FakeRepository(
        result: AssessmentResult.fromResponse(
          subtestResultFixture(passed: true),
        ),
      );
      repository.submitHandler = () async =>
          throw StateError('response lost after commit');
      await tester.pumpWidget(_app(repository));
      await tester.pumpAndSettle();
      await _start(tester);
      await _answerAll(tester);
      expect(find.textContaining('Dina svar finns kvar här'), findsOneWidget);
      expect(repository.submitCalls, 1);
      expect(
        tester
            .widget<FilledButton>(
              find.byKey(const ValueKey<String>('assessment-next')),
            )
            .onPressed,
        isNull,
      );
      await tester.tap(
        find.byKey(const ValueKey<String>('assessment-reload-result')),
      );
      await tester.pumpAndSettle();
      expect(repository.readCalls, 1);
      expect(repository.submitCalls, 1);
      expect(repository.startCalls, 1);
      expect(find.text('2 av 2 rätt.'), findsOneWidget);
    },
  );

  testWidgets(
    'canonical not-submitted read permits retry with the retained answers',
    (tester) async {
      final repository = _FakeRepository();
      repository.submitHandler = () async => throw StateError('transport');
      repository.readHandler = () async => throw const AssessmentRefusal(
        code: 'attempt_not_submitted',
        statusCode: 409,
        detail: {'code': 'attempt_not_submitted', 'facts': {}},
        message: 'Försöket är inte inlämnat ännu.',
      );
      await tester.pumpWidget(_app(repository));
      await tester.pumpAndSettle();
      await _start(tester);
      await _answerAll(tester);
      await tester.tap(
        find.byKey(const ValueKey<String>('assessment-reload-result')),
      );
      await tester.pumpAndSettle();
      expect(find.text('Försöket är inte inlämnat ännu.'), findsOneWidget);
      repository.submitHandler = null;
      await tester.tap(find.byKey(const ValueKey<String>('assessment-next')));
      await tester.pumpAndSettle();
      expect(repository.submitCalls, 2);
      expect(repository.submitted, {
        'q-1': [1],
        'q-2': [1],
      });
      expect(repository.startCalls, 1);
    },
  );

  testWidgets(
    'first context transport failure has retry and no invented context',
    (tester) async {
      final repository = _FakeRepository();
      repository.contextHandler = () async =>
          throw StateError('first read failed');
      await tester.pumpWidget(_app(repository));
      await tester.pumpAndSettle();
      expect(
        find.text('Provet kunde inte hämtas. Försök igen.'),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey<String>('assessment-start')),
        findsNothing,
      );
      repository.contextHandler = null;
      await tester.tap(find.text('Försök igen'));
      await tester.pumpAndSettle();
      expect(repository.contextCalls, 2);
      expect(find.text('Delprov 1 av 1'), findsOneWidget);
    },
  );

  testWidgets(
    'bootstrap failure does not read domain context and has non-textual retry',
    (tester) async {
      final repository = _FakeRepository();
      var calls = 0;
      await tester.pumpWidget(
        _app(
          repository,
          bootstrap: () async {
            if (++calls == 1) throw StateError('bootstrap transport');
            return neutralAssessmentBundle();
          },
        ),
      );
      await tester.pumpAndSettle();
      expect(repository.contextCalls, 0);
      expect(
        find.byKey(const ValueKey<String>('assessment-neutral-retry')),
        findsOneWidget,
      );
      await tester.tap(
        find.byKey(const ValueKey<String>('assessment-neutral-retry')),
      );
      await tester.pumpAndSettle();
      expect(repository.contextCalls, 1);
      expect(find.text('Delprov 1 av 1'), findsOneWidget);
    },
  );

  testWidgets('denied context renders only its completed refusal', (
    tester,
  ) async {
    final repository = _FakeRepository();
    repository.contextHandler = () async => throw const AssessmentRefusal(
      code: 'assessment_access_denied',
      statusCode: 403,
      detail: {'facts': {}},
      message: 'Du har inte tillgång till det här provet.',
    );
    await tester.pumpWidget(_app(repository));
    await tester.pumpAndSettle();
    expect(
      find.text('Du har inte tillgång till det här provet.'),
      findsOneWidget,
    );
    expect(find.textContaining('assessment_access_denied'), findsNothing);
    expect(
      find.byKey(const ValueKey<String>('assessment-start')),
      findsNothing,
    );
  });

  testWidgets(
    'administrative block is shown without a fabricated pupil obligation',
    (tester) async {
      final repository = _FakeRepository(diploma: true);
      repository.contextHandler = () async =>
          AssessmentContext.fromResponse(familyContextFixture(blocked: true));
      await tester.pumpWidget(_app(repository));
      await tester.pumpAndSettle();
      expect(find.text('Diplomprovet är inte redo ännu'), findsOneWidget);
      expect(
        find.text('Diplomtiteln väntar på Avelis godkännande.'),
        findsOneWidget,
      );
      expect(find.textContaining('Lektioner kvar'), findsNothing);
      expect(
        tester
            .widget<FilledButton>(
              find.byKey(const ValueKey<String>('assessment-start')),
            )
            .onPressed,
        isNull,
      );
      expect(
        find.byKey(const ValueKey<String>('assessment-conduct-accept')),
        findsNothing,
      );
    },
  );

  testWidgets('pending context is a visible loading state', (tester) async {
    final repository = _FakeRepository();
    final waiting = Completer<AssessmentContext>();
    repository.contextHandler = () => waiting.future;
    await tester.pumpWidget(_app(repository));
    await tester.pump();
    await tester.pump();
    expect(find.byType(CircularProgressIndicator), findsOneWidget);
    expect(find.text('Hämtar provet…'), findsOneWidget);
    waiting.complete(
      AssessmentContext.fromResponse(assessmentContextFixture()),
    );
    await tester.pumpAndSettle();
  });

  testWidgets(
    'a course sub-test intro shows the server purpose sentence before the law-bearing body',
    (tester) async {
      const purpose =
          'Delprovet visar att du har tagit till dig steget. Alla delprov ska vara klara före diplomprovet.';
      final repository = _FakeRepository()
        ..contextHandler = () async {
          final fixture = assessmentContextFixture();
          (fixture['presentation'] as Map<String, String>)['purpose'] = purpose;
          return AssessmentContext.fromResponse(fixture);
        };
      await tester.pumpWidget(_app(repository));
      await tester.pumpAndSettle();
      final purposeText = find.byKey(
        const ValueKey<String>('assessment-intro-purpose'),
      );
      expect(purposeText, findsOneWidget);
      expect(find.text(purpose), findsOneWidget);
      expect(
        tester.getTopLeft(purposeText).dy,
        lessThan(tester.getTopLeft(find.text('2 frågor. Alla rätt krävs.')).dy),
      );
      expect(
        tester.getTopLeft(purposeText).dy,
        greaterThan(tester.getTopLeft(find.text('Delprov 1 av 1')).dy),
      );
    },
  );

  testWidgets('a sub-test intro without a purpose sentence shows none', (
    tester,
  ) async {
    await tester.pumpWidget(_app(_FakeRepository()));
    await tester.pumpAndSettle();
    expect(
      find.byKey(const ValueKey<String>('assessment-intro-purpose')),
      findsNothing,
    );
    expect(find.text('2 frågor. Alla rätt krävs.'), findsOneWidget);
  });
}
