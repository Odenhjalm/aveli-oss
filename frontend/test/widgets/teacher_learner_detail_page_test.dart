import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/features/teacher_operations/application/teacher_operations_providers.dart';
import 'package:aveli/features/teacher_operations/data/teacher_operations_models.dart';
import 'package:aveli/features/teacher_operations/presentation/teacher_learner_detail_page.dart';

import '../features/widget_screenshots/iphone_widget_screenshot_test_helpers.dart';
import '../helpers/app_shell_test_overrides.dart';
import '../helpers/teacher_operations_fixtures.dart';

void main() {
  const detailKey = TeacherLearnerDetailKey(
    learnerId: '33333333-3333-4333-8333-333333333333',
    courseId: '22222222-2222-4222-8222-222222222222',
  );

  testWidgets('renders loading state', (tester) async {
    final pending = Completer<TeacherLearnerDetailProjection>();
    await _pumpDetail(
      tester,
      keyData: detailKey,
      overrides: [
        teacherLearnerDetailProvider(
          detailKey,
        ).overrideWith((ref) => pending.future),
      ],
    );

    expect(
      find.byKey(const ValueKey<String>('teacher-learner-detail-loading')),
      findsOneWidget,
    );
  });

  testWidgets('renders error state with retry', (tester) async {
    await _pumpDetail(
      tester,
      keyData: detailKey,
      overrides: [
        teacherLearnerDetailProvider(
          detailKey,
        ).overrideWith((ref) async => throw StateError('detail failed')),
      ],
    );
    await tester.pump();

    expect(
      find.byKey(const ValueKey<String>('teacher-learner-detail-error')),
      findsOneWidget,
    );
    expect(find.text('Försök igen'), findsOneWidget);
  });

  testWidgets('renders summary and projection sections', (tester) async {
    await _pumpDetail(tester, keyData: detailKey);

    expect(
      find.byKey(const ValueKey<String>('teacher-learner-detail-content')),
      findsOneWidget,
    );
    expect(find.text('Alex'), findsOneWidget);
    expect(find.text('Grounding'), findsOneWidget);
    expect(find.text('Åtkomst OK'), findsOneWidget);
    expect(find.text('Drip aktiv'), findsOneWidget);
    expect(find.text('25% · in_progress'), findsOneWidget);
    expect(find.text('Progress'), findsOneWidget);
    expect(find.text('Continue learning'), findsOneWidget);
    expect(find.text('Breath'), findsOneWidget);
  });

  testWidgets('orders attention by blocked, action needed, info', (
    tester,
  ) async {
    await _pumpDetail(tester, keyData: detailKey);

    final blockedTop = tester.getTopLeft(find.text('Kursfamilj blockerad')).dy;
    final actionTop = tester.getTopLeft(find.text('Introval låst')).dy;
    final infoTop = tester.getTopLeft(find.text('Drip-låst lektion')).dy;

    expect(blockedTop, lessThan(actionTop));
    expect(actionTop, lessThan(infoTop));
  });

  testWidgets('timeline and provenance are collapsed by default', (
    tester,
  ) async {
    await _pumpDetail(tester, keyData: detailKey);

    expect(find.text('3 lektioner'), findsOneWidget);
    expect(find.text('Center'), findsNothing);
    expect(find.text('1 källor'), findsOneWidget);
    expect(find.text('Read-only learner detail.'), findsNothing);
  });

  testWidgets('course-family next step hides when null', (tester) async {
    await _pumpDetail(
      tester,
      keyData: detailKey,
      detail: TeacherLearnerDetailProjection.fromJson(
        nullableTeacherLearnerDetailPayload(),
      ),
    );

    expect(find.text('Course-family next step'), findsNothing);
  });

  testWidgets('course-family next step shows when present', (tester) async {
    await _pumpDetail(tester, keyData: detailKey);

    for (var i = 0; i < 8; i += 1) {
      if (find.text('Course-family next step').evaluate().isNotEmpty) {
        break;
      }
      await tester.drag(
        find.byKey(const ValueKey<String>('teacher-learner-detail-content')),
        const Offset(0, -420),
      );
      await tester.pump();
    }
    expect(find.text('Course-family next step'), findsOneWidget);
    expect(find.text('next_course_locked'), findsWidgets);
  });

  testWidgets('actions are descriptor-only and forbidden labels are absent', (
    tester,
  ) async {
    await _pumpDetail(tester, keyData: detailKey);

    final previewButton = tester.widget<OutlinedButton>(
      find.widgetWithText(OutlinedButton, 'Förhandsvisa'),
    );
    expect(previewButton.onPressed, isNull);
    expect(find.text('demo-88174ee@example.invalid'), findsNothing);
    expect(find.textContaining('payment', findRichText: true), findsNothing);
    expect(find.textContaining('StoreKit', findRichText: true), findsNothing);
    expect(find.textContaining('Apple', findRichText: true), findsNothing);
    expect(find.textContaining('settlement', findRichText: true), findsNothing);
    expect(find.textContaining('replay', findRichText: true), findsNothing);
    expect(find.textContaining('policy', findRichText: true), findsNothing);
  });

  testWidgets('renders local error for invalid route params', (tester) async {
    await _pumpDetail(
      tester,
      keyData: const TeacherLearnerDetailKey(learnerId: '', courseId: ''),
    );

    expect(
      find.byKey(const ValueKey<String>('teacher-learner-detail-local-error')),
      findsOneWidget,
    );
  });
}

Future<void> _pumpDetail(
  WidgetTester tester, {
  required TeacherLearnerDetailKey keyData,
  TeacherLearnerDetailProjection? detail,
  List<Override> overrides = const [],
}) async {
  await tester.binding.setSurfaceSize(const Size(1000, 2400));
  addTearDown(() => tester.binding.setSurfaceSize(null));
  final resolvedDetail =
      detail ??
      TeacherLearnerDetailProjection.fromJson(
        sampleTeacherLearnerDetailPayload(),
      );
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        ...appShellRenderInputOverrides(),
        appConfigProvider.overrideWithValue(
          const AppConfig(
            apiBaseUrl: 'https://api.test',
            subscriptionsEnabled: false,
          ),
        ),
        authControllerProvider.overrideWith(
          (ref) => TestAuthController(
            profile: testProfile(displayName: 'Teacher'),
            entryState: _teacherEntryState,
          ),
        ),
        if (overrides.isEmpty)
          teacherLearnerDetailProvider(
            keyData.normalized,
          ).overrideWith((ref) async => resolvedDetail),
        ...overrides,
      ],
      child: MaterialApp(home: TeacherLearnerDetailPage(keyData: keyData)),
    ),
  );
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 20));
}

const EntryState _teacherEntryState = EntryState(
  canEnterApp: true,
  onboardingState: EntryOnboardingState.completed,
  onboardingCompleted: true,
  membershipActive: true,
  needsOnboarding: false,
  needsPayment: false,
  role: 'teacher',
);
