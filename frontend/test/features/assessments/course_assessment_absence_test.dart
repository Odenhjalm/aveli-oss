import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/assessments/application/assessment_presentation_provider.dart';
import 'package:aveli/features/assessments/application/assessment_providers.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/assessments/data/assessments_repository.dart';
import 'package:aveli/features/assessments/presentation/assessment_async_view.dart';
import 'package:aveli/features/assessments/presentation/course_assessment_rows.dart';
import 'package:aveli/shared/widgets/glass_card.dart';

import 'assessment_test_fixtures.dart';

const _courseError = 'Provuppgifterna kunde inte hämtas. Försök igen.';
const _retry = 'Försök igen';

CourseAssessmentsPayload _emptyCourse() => CourseAssessmentsPayload(
  courseId: 'course-empty',
  courseFamilyId: null,
  isFamilyLastCourse: false,
  assessments: const [],
  text: neutralAssessmentBundle(),
);

class _EmptyRepository implements AssessmentsRepository {
  int reads = 0;

  @override
  Future<CourseAssessmentsPayload> fetchCourseAssessments(
    String courseId,
  ) async {
    reads++;
    return _emptyCourse();
  }

  @override
  dynamic noSuchMethod(Invocation invocation) =>
      throw StateError('Unexpected assessment call');
}

Widget _host(ProviderContainer container, Widget child) =>
    UncontrolledProviderScope(
      container: container,
      child: MaterialApp(home: Scaffold(body: child)),
    );

void main() {
  for (final status in [400, 401, 403, 404, 409, 410, 422, 429, 500, 503]) {
    testWidgets('no published row remains absent after HTTP $status', (
      tester,
    ) async {
      final error = AssessmentRefusal(
        code: 'synthetic_transport_refusal',
        statusCode: status,
        detail: const {},
        message: 'Server response must not become page copy',
      );
      final container = ProviderContainer(
        overrides: [
          courseAssessmentsProvider(
            'course-empty',
          ).overrideWith((ref) async => throw error),
          assessmentPresentationTextsProvider.overrideWith((ref) async {
            throw StateError('Independent text endpoint failed');
          }),
        ],
      );
      addTearDown(container.dispose);
      final subscription = container.listen(
        courseAssessmentsProvider('course-empty'),
        (previous, next) {},
      );
      addTearDown(subscription.close);
      await expectLater(
        container.read(courseAssessmentsProvider('course-empty').future),
        throwsA(same(error)),
      );
      await tester.pumpWidget(
        _host(
          container,
          const Column(
            children: [
              CourseSubtestRowSlot(
                courseId: 'course-empty',
                lessonId: 'lesson',
                lessonPosition: 1,
                assessmentRowsAvailable: false,
              ),
              CourseDiplomaGateRowSlot(
                courseId: 'course-empty',
                assessmentRowsAvailable: false,
                errorText: _courseError,
                retryText: _retry,
              ),
            ],
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.byType(GlassCard), findsNothing);
      expect(find.byType(AssessmentAsyncView), findsNothing);
      expect(find.byType(CircularProgressIndicator), findsNothing);
      expect(find.text(_courseError), findsNothing);
      expect(find.text(error.message), findsNothing);
    });
  }

  testWidgets('an initial unknown read creates no loading box', (tester) async {
    final held = Completer<CourseAssessmentsPayload>();
    final container = ProviderContainer(
      overrides: [
        courseAssessmentsProvider(
          'course-empty',
        ).overrideWith((ref) => held.future),
      ],
    );
    addTearDown(container.dispose);
    await tester.pumpWidget(
      _host(
        container,
        const CourseDiplomaGateRowSlot(courseId: 'course-empty'),
      ),
    );
    await tester.pump();
    expect(find.byType(AssessmentAsyncView), findsNothing);
    expect(find.byType(CircularProgressIndicator), findsNothing);
    held.complete(_emptyCourse());
    await tester.pumpAndSettle();
    expect(find.byType(GlassCard), findsNothing);
  });

  testWidgets(
    'known publication failure uses page copy in GlassCard and retries',
    (tester) async {
      var reads = 0;
      final container = ProviderContainer(
        overrides: [
          courseAssessmentsProvider('course-empty').overrideWith((ref) async {
            if (++reads == 1) throw StateError('transport failure');
            return _emptyCourse();
          }),
        ],
      );
      addTearDown(container.dispose);
      await tester.pumpWidget(
        _host(
          container,
          const CourseDiplomaGateRowSlot(
            courseId: 'course-empty',
            assessmentRowsAvailable: true,
            errorText: _courseError,
            retryText: _retry,
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.text(_courseError), findsOneWidget);
      expect(find.byType(GlassCard), findsOneWidget);
      expect(
        find.descendant(
          of: find.byType(AssessmentAsyncView),
          matching: find.byWidgetPredicate(
            (widget) => widget is Material && widget.color == Colors.white,
          ),
        ),
        findsNothing,
      );
      await tester.tap(find.text(_retry));
      await tester.pumpAndSettle();
      expect(reads, 2);
      expect(find.byType(GlassCard), findsNothing);
    },
  );

  for (final missingText in <String?>[null, '', '   ']) {
    testWidgets('a real error without page copy has no box ($missingText)', (
      tester,
    ) async {
      final container = ProviderContainer(
        overrides: [
          courseAssessmentsProvider('course-empty').overrideWith((ref) async {
            throw StateError('transport failure');
          }),
        ],
      );
      addTearDown(container.dispose);
      await tester.pumpWidget(
        _host(
          container,
          CourseDiplomaGateRowSlot(
            courseId: 'course-empty',
            assessmentRowsAvailable: true,
            errorText: missingText,
            retryText: _retry,
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(find.byType(GlassCard), findsNothing);
      expect(find.byIcon(Icons.cloud_off_outlined), findsNothing);
      expect(find.text(_retry), findsNothing);
    });
  }

  test(
    'course absence can be read even when the neutral text endpoint fails',
    () async {
      final repository = _EmptyRepository();
      var textReads = 0;
      final container = ProviderContainer(
        overrides: [
          authSessionScopeProvider.overrideWithValue(
            const AuthSessionScope.authenticated(
              userId: 'learner',
              generation: 1,
            ),
          ),
          assessmentsRepositoryProvider.overrideWithValue(repository),
          assessmentPresentationTextsProvider.overrideWith((ref) async {
            textReads++;
            throw StateError('text endpoint failure');
          }),
        ],
      );
      addTearDown(container.dispose);
      final payload = await container.read(
        courseAssessmentsProvider('course-empty').future,
      );
      expect(payload.assessments, isEmpty);
      expect(repository.reads, 1);
      expect(textReads, 0);
    },
  );
}
