import 'dart:async';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/features/studio/application/studio_providers.dart';
import 'package:aveli/features/studio/application/teacher_course_family_operational_index_provider.dart';
import 'package:aveli/features/studio/data/studio_models.dart';
import 'package:aveli/features/studio/data/studio_repository.dart';
import 'package:aveli/features/studio/data/teacher_course_family_operational_index.dart';
import 'package:aveli/features/studio/presentation/teacher_home_page.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';
import 'package:go_router/go_router.dart';

const AppRenderInputs _testAppRenderInputs = AppRenderInputs(
  brand: BrandRenderInputs(
    logo: BrandLogoRenderInput(resolvedUrl: 'https://cdn.test/logo.png'),
  ),
  ui: UiRenderInputs(
    backgrounds: UiBackgroundRenderInputs(
      defaultBackground: UiBackgroundRenderInput(
        resolvedUrl: 'https://cdn.test/default.jpg',
      ),
      lesson: UiBackgroundRenderInput(
        resolvedUrl: 'https://cdn.test/lesson.jpg',
      ),
      observatory: UiBackgroundRenderInput(
        resolvedUrl: 'https://cdn.test/observatory.jpg',
      ),
    ),
  ),
);

void main() {
  testWidgets(
    'teacher classroom entry renders activation state and delegates activation',
    (tester) async {
      final repo = _FakeStudioRepository(
        classroomCreateResult: const StudioClassroomCreateResult(
          classroom: StudioClassroom(
            classroomId: 'created-classroom',
            courseGroupId: 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
            courseId: null,
            lessonId: null,
            classroomStatus: 'active',
          ),
        ),
      );
      await _pumpTeacherHomeRouter(tester, repository: repo);

      expect(
        find.byKey(const ValueKey<String>('teacher-classroom-entry-section')),
        findsOneWidget,
      );
      expect(find.text('Purchase Family'), findsWidgets);
      expect(find.text('Intro Family'), findsWidgets);
      expect(find.text('Aktivt klassrum'), findsOneWidget);
      expect(find.text('Inget aktivt klassrum'), findsOneWidget);
      expect(find.text('Öppna klassrum'), findsOneWidget);
      expect(find.text('Aktivera klassrum'), findsOneWidget);
      expect(find.textContaining('aaaaaaaa-aaaa'), findsNothing);
      expect(find.textContaining('created-classroom'), findsNothing);

      await tester.ensureVisible(find.text('Aktivera klassrum'));
      await tester.tap(find.text('Aktivera klassrum'));
      await tester.pumpAndSettle();

      expect(repo.activateClassroomCalls, 1);
      expect(
        repo.lastActivatedCourseFamilyId,
        'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
      );
      expect(find.text('Teacher room created-classroom'), findsOneWidget);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('direct access and invitation cards render compact by default', (
    tester,
  ) async {
    await _pumpTeacherHome(tester);

    final directCard = find.byKey(
      const ValueKey<String>('direct_access_grant_card'),
    );
    expect(find.text('Ge tillgång till medlem'), findsOneWidget);
    expect(
      find.byKey(const ValueKey<String>('direct_access_email_field')),
      findsNothing,
    );
    expect(find.text('Skapa inbjudningskod'), findsOneWidget);
    expect(find.widgetWithText(TextFormField, 'E-post'), findsNothing);

    final directTop = tester
        .getTopLeft(find.text('Ge tillgång till medlem'))
        .dy;
    final invitationTop = tester
        .getTopLeft(find.text('Skapa inbjudningskod'))
        .dy;
    expect(directTop, lessThan(invitationTop));

    await _expandDirectAccessGrant(tester);
    expect(
      find.byKey(const ValueKey<String>('direct_access_email_field')),
      findsOneWidget,
    );
    expect(
      find.descendant(of: directCard, matching: find.text('Enskilda kurser')),
      findsOneWidget,
    );
    expect(
      find.descendant(of: directCard, matching: find.text('Purchase Course')),
      findsOneWidget,
    );
    expect(
      find.descendant(of: directCard, matching: find.text('Kursfamiljer')),
      findsNothing,
    );

    await _expandDirectAccessFamilyGrant(tester);
    expect(
      find.descendant(of: directCard, matching: find.text('Enskilda kurser')),
      findsOneWidget,
    );
    expect(
      find.descendant(of: directCard, matching: find.text('Purchase Family')),
      findsOneWidget,
    );
    expect(
      find.descendant(of: directCard, matching: find.text('Purchase Course')),
      findsOneWidget,
    );
    expect(
      find.descendant(of: directCard, matching: find.text('Intro Course')),
      findsNothing,
    );
  });

  testWidgets('special offers default compact and expand', (tester) async {
    await _pumpTeacherHome(tester, specialOffer: _specialOffer());

    expect(
      find.byKey(const ValueKey<String>('special-offer-compact-surface')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('special-offer-expanded-surface')),
      findsNothing,
    );

    await tester.tap(
      find.byKey(const ValueKey<String>('special-offer-expand-button')),
    );
    await tester.pumpAndSettle();

    expect(
      find.byKey(const ValueKey<String>('special-offer-expanded-surface')),
      findsOneWidget,
    );
  });

  testWidgets(
    'direct access email accepts incremental typing and updates submit state',
    (tester) async {
      await _pumpTeacherHome(tester);
      await _expandDirectAccessGrant(tester);

      final submit = find.byKey(
        const ValueKey<String>('direct_access_submit_button'),
      );
      final courseCheckbox = find.byKey(
        const ValueKey<String>(
          'direct_access_course_11111111-1111-4111-8111-111111111111',
        ),
      );
      await tester.ensureVisible(courseCheckbox);
      await tester.tap(courseCheckbox);
      await tester.enterText(
        find.byKey(const ValueKey<String>('direct_access_reason_field')),
        'manual correction',
      );
      await tester.pump();

      expect(tester.widget<GradientButton>(submit).onPressed, isNull);

      const email = 'demo-00a5089@example.invalid';
      await _enterDirectAccessEmailIncrementally(tester, email);

      final emailValue = _directAccessEmailEditingValue(tester);
      expect(emailValue.text, email);
      expect(emailValue.text.endsWith('m'), isTrue);
      expect(emailValue.selection.isCollapsed, isTrue);
      expect(emailValue.selection.baseOffset, email.length);
      expect(emailValue.selection.extentOffset, email.length);
      expect(tester.widget<GradientButton>(submit).onPressed, isNotNull);

      const invalidEmail = 'member.typing-stability+long@example';
      tester.testTextInput.updateEditingValue(
        const TextEditingValue(
          text: invalidEmail,
          selection: TextSelection.collapsed(offset: invalidEmail.length),
        ),
      );
      await tester.pump();

      expect(_directAccessEmailEditingValue(tester).text, invalidEmail);
      expect(tester.widget<GradientButton>(submit).onPressed, isNull);
    },
  );

  testWidgets(
    'validation, selections, duration, confirmation, and success work',
    (tester) async {
      final repo = _FakeStudioRepository();
      final pendingGrant = Completer<DirectAccessGrantResponse>();
      repo.directAccessResponseCompleter = pendingGrant;
      await _pumpTeacherHome(tester, repository: repo);
      await _expandDirectAccessGrant(tester);

      final submit = find.byKey(
        const ValueKey<String>('direct_access_submit_button'),
      );
      expect(tester.widget<GradientButton>(submit).onPressed, isNull);

      await tester.enterText(
        find.byKey(const ValueKey<String>('direct_access_email_field')),
        'demo-b6e346d@example.invalid',
      );
      await tester.enterText(
        find.byKey(const ValueKey<String>('direct_access_reason_field')),
        'manual correction',
      );
      await tester.pump();
      expect(tester.widget<GradientButton>(submit).onPressed, isNull);

      final familyCheckbox = find.byKey(
        const ValueKey<String>(
          'direct_access_family_aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
        ),
      );
      await _expandDirectAccessFamilyGrant(tester);
      await tester.ensureVisible(familyCheckbox);
      await tester.tap(familyCheckbox);
      final courseCheckbox = find.byKey(
        const ValueKey<String>(
          'direct_access_course_11111111-1111-4111-8111-111111111111',
        ),
      );
      await tester.ensureVisible(courseCheckbox);
      await tester.tap(courseCheckbox);
      await tester.ensureVisible(
        find.byKey(const ValueKey<String>('direct_access_membership_toggle')),
      );
      await tester.tap(
        find.byKey(const ValueKey<String>('direct_access_membership_toggle')),
      );
      await tester.pump();

      expect(find.text('30 dagar'), findsOneWidget);
      expect(find.text('90 dagar'), findsOneWidget);
      await tester.tap(
        find.byKey(const ValueKey<String>('direct_access_duration_preset_90')),
      );
      await tester.enterText(
        find.byKey(
          const ValueKey<String>('direct_access_custom_duration_field'),
        ),
        '45',
      );
      await tester.enterText(
        find.byKey(const ValueKey<String>('direct_access_note_field')),
        'internal support note',
      );
      await tester.pump();
      expect(tester.widget<GradientButton>(submit).onPressed, isNotNull);

      await tester.ensureVisible(submit);
      await tester.tap(submit);
      await tester.pumpAndSettle();

      expect(find.text('Bekräfta tillgång'), findsOneWidget);
      expect(
        find.text(
          'Tillgången ges direkt till medlemmen. Ingen inbjudan eller e-post skickas.',
        ),
        findsOneWidget,
      );
      expect(find.text('demo-b6e346d@example.invalid'), findsWidgets);
      expect(find.text('Purchase Family'), findsWidgets);
      expect(find.text('Purchase Course'), findsWidgets);
      expect(find.text('45 dagar'), findsOneWidget);
      expect(find.text('manual correction'), findsWidgets);

      await tester.tap(_directAccessConfirmButton());
      await tester.pump();
      expect(repo.directAccessCalls, 1);
      expect(
        find.descendant(
          of: submit,
          matching: find.byType(CircularProgressIndicator),
        ),
        findsOneWidget,
      );

      pendingGrant.complete(_directAccessResponse());
      await tester.pumpAndSettle();

      expect(repo.lastDirectAccessRequest!.email, 'demo-b6e346d@example.invalid');
      expect(repo.lastDirectAccessRequest!.courseIds, <String>[
        '11111111-1111-4111-8111-111111111111',
      ]);
      expect(repo.lastDirectAccessRequest!.courseFamilyIds, <String>[
        'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
      ]);
      expect(repo.lastDirectAccessRequest!.membershipDurationDays, 45);
      expect(repo.lastDirectAccessRequest!.reason, 'manual correction');
      expect(repo.lastDirectAccessRequest!.note, 'internal support note');

      expect(find.text('Tillgången har lagts till.'), findsWidgets);
      expect(find.text('Medlem: demo-b6e346d@example.invalid'), findsOneWidget);
      expect(find.text('Medlemskap skapades till 2026-09-05.'), findsOneWidget);
      expect(find.text('1 nya kursåtkomster'), findsOneWidget);
      expect(find.text('1 fanns redan'), findsOneWidget);
      expect(find.text('2 kurser totalt'), findsOneWidget);

      expect(
        find.text('Tilldelningsreferens: aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'),
        findsNothing,
      );
      await tester.tap(find.text('Referenser för uppföljning'));
      await tester.pumpAndSettle();
      expect(
        find.text('Tilldelningsreferens: aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'),
        findsOneWidget,
      );
      expect(
        find.text('Uppföljningsreferens: bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb'),
        findsOneWidget,
      );
    },
  );

  testWidgets('idempotent replay is rendered as success', (tester) async {
    final repo = _FakeStudioRepository(
      directAccessResponse: _directAccessResponse(status: 'idempotent_replay'),
    );
    await _pumpTeacherHome(tester, repository: repo);

    await _fillMinimumDirectAccessGrant(tester);
    await tester.ensureVisible(
      find.byKey(const ValueKey<String>('direct_access_membership_toggle')),
    );
    await tester.tap(
      find.byKey(const ValueKey<String>('direct_access_membership_toggle')),
    );
    await tester.pump();
    await tester.ensureVisible(
      find.byKey(const ValueKey<String>('direct_access_submit_button')),
    );
    await tester.tap(
      find.byKey(const ValueKey<String>('direct_access_submit_button')),
    );
    await tester.pumpAndSettle();
    await tester.tap(_directAccessConfirmButton());
    await tester.pumpAndSettle();

    expect(
      find.text(
        'Samma begäran har redan behandlats. Ingen dubbel tillgång skapades.',
      ),
      findsWidgets,
    );
    expect(repo.directAccessCalls, 1);
  });

  for (final scenario in const <_ErrorScenario>[
    _ErrorScenario(
      code: 'unknown_user',
      message: 'Ingen befintlig medlem hittades med den e-postadressen.',
    ),
    _ErrorScenario(
      code: 'empty_grant',
      message: 'Välj medlemskap eller minst en kursfamilj eller kurs.',
    ),
    _ErrorScenario(
      code: 'membership_blocked_provider',
      message: 'Det här medlemskapet ingår i ett köp och kan inte ändras här.',
    ),
    _ErrorScenario(
      code: 'duplicate_request_conflict',
      message:
          'Samma begäran har skickats med annat innehåll. Ladda om och försök igen.',
    ),
  ]) {
    testWidgets('direct access maps ${scenario.code} error', (tester) async {
      final repo = _FakeStudioRepository(directAccessErrorCode: scenario.code);
      await _pumpTeacherHome(tester, repository: repo);

      await _fillMinimumDirectAccessGrant(tester);
      await tester.ensureVisible(
        find.byKey(const ValueKey<String>('direct_access_membership_toggle')),
      );
      await tester.tap(
        find.byKey(const ValueKey<String>('direct_access_membership_toggle')),
      );
      await tester.pump();
      await tester.ensureVisible(
        find.byKey(const ValueKey<String>('direct_access_submit_button')),
      );
      await tester.tap(
        find.byKey(const ValueKey<String>('direct_access_submit_button')),
      );
      await tester.pumpAndSettle();
      await tester.tap(_directAccessConfirmButton());
      await tester.pumpAndSettle();

      expect(find.text(scenario.message), findsOneWidget);
    });
  }

  testWidgets('invitation workflow remains functional', (tester) async {
    final repo = _FakeStudioRepository();
    await _pumpTeacherHome(tester, repository: repo);

    await _expandInvitationGrant(tester);
    await tester.ensureVisible(find.text('Skapa inbjudningskod'));
    await tester.pumpAndSettle();
    await tester.enterText(
      find.widgetWithText(TextFormField, 'E-post'),
      'demo-edae53d@example.invalid',
    );
    await tester.ensureVisible(find.text('Skicka inbjudan'));
    await tester.tap(find.text('Skicka inbjudan'));
    await tester.pumpAndSettle();

    expect(repo.invitationCalls, 1);
    expect(repo.lastInvitationEmail, 'demo-edae53d@example.invalid');
    expect(repo.lastInvitationFreeDays, 14);
    expect(
      find.text('Inbjudan skickad till demo-edae53d@example.invalid'),
      findsWidgets,
    );
  });
}

Future<void> _pumpTeacherHome(
  WidgetTester tester, {
  _FakeStudioRepository? repository,
  SpecialOfferExecutionState? specialOffer,
}) async {
  await tester.binding.setSurfaceSize(const Size(1000, 1800));
  addTearDown(() => tester.binding.setSurfaceSize(null));
  final repo = repository ?? _FakeStudioRepository();
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        appConfigProvider.overrideWithValue(
          const AppConfig(
            apiBaseUrl: 'https://api.test',
            subscriptionsEnabled: false,
          ),
        ),
        appRenderInputsProvider.overrideWith(
          (ref) async => _testAppRenderInputs,
        ),
        studioRepositoryProvider.overrideWithValue(repo),
        studioCoursesProvider.overrideWith((ref) async => _studioCourses()),
        studioCourseFamiliesProvider.overrideWith(
          (ref) async => _studioFamilies(),
        ),
        teacherCourseFamilyOperationalIndexProvider.overrideWith(
          (ref) async => _operationalIndex(),
        ),
        teacherSpecialOfferExecutionProvider.overrideWith(
          (ref) async => specialOffer,
        ),
      ],
      child: const MaterialApp(home: TeacherHomeScreen()),
    ),
  );
  await tester.pumpAndSettle();
  _drainNetworkImageExceptions(tester);
}

Future<void> _pumpTeacherHomeRouter(
  WidgetTester tester, {
  _FakeStudioRepository? repository,
}) async {
  await tester.binding.setSurfaceSize(const Size(1000, 1800));
  addTearDown(() => tester.binding.setSurfaceSize(null));
  final repo = repository ?? _FakeStudioRepository();
  final router = GoRouter(
    routes: [
      GoRoute(
        path: '/',
        builder: (context, state) => const TeacherHomeScreen(),
      ),
      GoRoute(
        path: '/home',
        name: AppRoute.home,
        builder: (context, state) => const Scaffold(body: Text('Home')),
      ),
      GoRoute(
        path: '/studio',
        name: AppRoute.studio,
        builder: (context, state) => const TeacherHomeScreen(),
      ),
      GoRoute(
        path: '/studio/classrooms/:classroomId',
        name: AppRoute.teacherClassroom,
        builder: (context, state) => Scaffold(
          body: Text('Teacher room ${state.pathParameters['classroomId']}'),
        ),
      ),
      GoRoute(
        path: '/teacher/editor',
        name: AppRoute.teacherEditor,
        builder: (context, state) => const Scaffold(body: Text('Editor')),
      ),
      GoRoute(
        path: '/studio/teacher-identity',
        name: AppRoute.teacherIdentityStudio,
        builder: (context, state) => const Scaffold(body: Text('Identity')),
      ),
      GoRoute(
        path: '/studio/profile',
        name: AppRoute.studioProfile,
        builder: (context, state) => const Scaffold(body: Text('Profile')),
      ),
    ],
  );
  addTearDown(router.dispose);
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        appConfigProvider.overrideWithValue(
          const AppConfig(
            apiBaseUrl: 'https://api.test',
            subscriptionsEnabled: false,
          ),
        ),
        appRenderInputsProvider.overrideWith(
          (ref) async => _testAppRenderInputs,
        ),
        studioRepositoryProvider.overrideWithValue(repo),
        studioCoursesProvider.overrideWith((ref) async => _studioCourses()),
        studioCourseFamiliesProvider.overrideWith(
          (ref) async => _studioFamilies(),
        ),
        teacherCourseFamilyOperationalIndexProvider.overrideWith(
          (ref) async => _operationalIndex(),
        ),
        teacherSpecialOfferExecutionProvider.overrideWith((ref) async => null),
      ],
      child: MaterialApp.router(routerConfig: router),
    ),
  );
  await tester.pumpAndSettle();
  _drainNetworkImageExceptions(tester);
}

Future<void> _expandDirectAccessGrant(WidgetTester tester) async {
  final field = find.byKey(const ValueKey<String>('direct_access_email_field'));
  if (field.evaluate().isNotEmpty) return;
  await tester.tap(
    find.byKey(const ValueKey<String>('direct_access_grant_toggle')),
  );
  await tester.pumpAndSettle();
}

Future<void> _expandDirectAccessFamilyGrant(WidgetTester tester) async {
  final familyCheckbox = find.byKey(
    const ValueKey<String>(
      'direct_access_family_aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
    ),
  );
  if (familyCheckbox.evaluate().isNotEmpty) return;
  final toggle = find.text('Tillgång via kursgrupper');
  await tester.ensureVisible(toggle);
  await tester.tap(toggle);
  await tester.pumpAndSettle();
}

Future<void> _expandInvitationGrant(WidgetTester tester) async {
  final emailField = find.widgetWithText(TextFormField, 'E-post');
  if (emailField.evaluate().isNotEmpty) return;
  final toggle = find.byKey(const ValueKey<String>('invitation_grant_toggle'));
  await tester.ensureVisible(toggle);
  await tester.tap(toggle);
  await tester.pumpAndSettle();
}

Future<void> _fillMinimumDirectAccessGrant(WidgetTester tester) async {
  await _expandDirectAccessGrant(tester);
  await tester.ensureVisible(
    find.byKey(const ValueKey<String>('direct_access_email_field')),
  );
  await tester.enterText(
    find.byKey(const ValueKey<String>('direct_access_email_field')),
    'demo-b6e346d@example.invalid',
  );
  await tester.enterText(
    find.byKey(const ValueKey<String>('direct_access_reason_field')),
    'manual correction',
  );
  await tester.pump();
}

Future<void> _enterDirectAccessEmailIncrementally(
  WidgetTester tester,
  String email,
) async {
  final field = find.byKey(const ValueKey<String>('direct_access_email_field'));
  await tester.ensureVisible(field);
  await tester.tap(field);
  await tester.pump();

  for (var index = 1; index <= email.length; index += 1) {
    final next = email.substring(0, index);
    tester.testTextInput.updateEditingValue(
      TextEditingValue(
        text: next,
        selection: TextSelection.collapsed(offset: next.length),
      ),
    );
    await tester.pump();

    final value = _directAccessEmailEditingValue(tester);
    expect(value.text, next);
    expect(value.selection.isCollapsed, isTrue);
    expect(value.selection.baseOffset, next.length);
    expect(value.selection.extentOffset, next.length);
  }
}

TextEditingValue _directAccessEmailEditingValue(WidgetTester tester) {
  final field = find.byKey(const ValueKey<String>('direct_access_email_field'));
  final editable = find.descendant(
    of: field,
    matching: find.byType(EditableText),
  );
  return tester.widget<EditableText>(editable).controller.value;
}

Finder _directAccessConfirmButton() {
  return find.descendant(
    of: find.byType(AlertDialog),
    matching: find.widgetWithText(FilledButton, 'Ge tillgång'),
  );
}

void _drainNetworkImageExceptions(WidgetTester tester) {
  Object? exception;
  while ((exception = tester.takeException()) != null) {
    if (exception is NetworkImageLoadException) {
      continue;
    }
    if (exception.toString().startsWith('Multiple exceptions')) {
      continue;
    }
    throw exception!;
  }
}

List<CourseFamilyStudio> _studioFamilies() {
  return <CourseFamilyStudio>[
    CourseFamilyStudio(
      id: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
      name: 'Purchase Family',
      teacherId: 'teacher-1',
      createdAt: DateTime.utc(2026),
      courseCount: 2,
    ),
    CourseFamilyStudio(
      id: 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
      name: 'Intro Family',
      teacherId: 'teacher-1',
      createdAt: DateTime.utc(2026),
      courseCount: 1,
    ),
  ];
}

TeacherCourseFamilyOperationalIndexPayload _operationalIndex() {
  return const TeacherCourseFamilyOperationalIndexPayload(
    items: <TeacherCourseFamilyOperationalIndexItem>[
      TeacherCourseFamilyOperationalIndexItem(
        courseFamilyId: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
        name: 'Purchase Family',
        courseCount: 2,
        operationalState: TeacherCourseFamilyOperationalState.existingClassroom,
        classroomId: 'active-classroom',
        action: OpenTeacherClassroomAction(classroomId: 'active-classroom'),
      ),
      TeacherCourseFamilyOperationalIndexItem(
        courseFamilyId: 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
        name: 'Intro Family',
        courseCount: 1,
        operationalState:
            TeacherCourseFamilyOperationalState.noCurrentClassroom,
        classroomId: null,
        action: ActivateTeacherClassroomAction(
          courseFamilyId: 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
        ),
      ),
    ],
  );
}

List<CourseStudio> _studioCourses() {
  return const <CourseStudio>[
    CourseStudio(
      id: '11111111-1111-4111-8111-111111111111',
      title: 'Purchase Course',
      slug: 'purchase-course',
      courseGroupId: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
      groupPosition: 0,
      dripEnabled: false,
      dripIntervalDays: null,
      coverMediaId: null,
      cover: null,
      priceAmountCents: 49000,
      requiredEnrollmentSource: 'purchase',
    ),
    CourseStudio(
      id: '33333333-3333-4333-8333-333333333333',
      title: 'Purchase Course Two',
      slug: 'purchase-course-two',
      courseGroupId: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
      groupPosition: 1,
      dripEnabled: false,
      dripIntervalDays: null,
      coverMediaId: null,
      cover: null,
      priceAmountCents: 49000,
      requiredEnrollmentSource: 'purchase',
    ),
    CourseStudio(
      id: '22222222-2222-4222-8222-222222222222',
      title: 'Intro Course',
      slug: 'intro-course',
      courseGroupId: 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
      groupPosition: 0,
      dripEnabled: false,
      dripIntervalDays: null,
      coverMediaId: null,
      cover: null,
      priceAmountCents: null,
      requiredEnrollmentSource: 'intro',
    ),
  ];
}

SpecialOfferExecutionState _specialOffer() {
  return SpecialOfferExecutionState(
    specialOfferId: 'offer-1',
    activeOutputId: null,
    activeMediaAssetId: null,
    activeCompositorVersion: null,
    activeOutputWidth: null,
    activeOutputHeight: null,
    activeOutputAspectRatio: null,
    stateHash: 'state-hash',
    productTitle: 'Sommarskolan',
    productDescription: 'Paketbeskrivning',
    productTagline: 'Fördjupa praktiken',
    attemptId: null,
    status: null,
    textId: null,
    sourceCount: 1,
    overwriteApplied: false,
    imageCurrent: false,
    imageRequired: true,
    priceAmountCents: 49000,
    priceCurrency: 'sek',
    formattedPrice: '490 kr',
    sellable: false,
    lifecycleStatus: 'draft',
    checkoutReady: false,
    activationReady: false,
    activationBlockedReason: null,
    prepared: false,
    preparedAt: null,
    commerceStatus: null,
    blockedReason: null,
    productTitleReady: true,
    productDescriptionReady: true,
    productSurfaceReadyForPrepare: true,
    productSurfaceReadyForDiscovery: false,
    courseIds: const <String>['11111111-1111-4111-8111-111111111111'],
    image: null,
    letterImageUrl: null,
    packageDescriptionCurrent: null,
  );
}

DirectAccessGrantResponse _directAccessResponse({String status = 'succeeded'}) {
  return DirectAccessGrantResponse(
    status: status,
    requestId: 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
    auditEventId: 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
    targetUserId: 'cccccccc-cccc-4ccc-8ccc-cccccccccccc',
    targetEmail: 'demo-b6e346d@example.invalid',
    membershipResult: DirectAccessGrantMembershipResult(
      status: 'created',
      membershipId: 'dddddddd-dddd-4ddd-8ddd-dddddddddddd',
      source: 'teacher_manual_grant',
      expiresAt: DateTime.utc(2026, 9, 5),
    ),
    requestedCourses: const <String>['11111111-1111-4111-8111-111111111111'],
    requestedFamilies: const <String>['aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa'],
    expandedCourses: const <String>[
      '11111111-1111-4111-8111-111111111111',
      '33333333-3333-4333-8333-333333333333',
    ],
    createdEnrollments: const <DirectAccessGrantCreatedEnrollment>[
      DirectAccessGrantCreatedEnrollment(
        courseId: '11111111-1111-4111-8111-111111111111',
        enrollmentId: 'eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee',
      ),
    ],
    existingEnrollments: const <DirectAccessGrantExistingEnrollment>[
      DirectAccessGrantExistingEnrollment(
        courseId: '33333333-3333-4333-8333-333333333333',
        enrollmentId: 'ffffffff-ffff-4fff-8fff-ffffffffffff',
        source: 'purchase',
      ),
    ],
  );
}

class _FakeStudioRepository extends StudioRepository {
  _FakeStudioRepository({
    DirectAccessGrantResponse? directAccessResponse,
    StudioClassroomCreateResult? classroomCreateResult,
    this.directAccessErrorCode,
  }) : directAccessResponse = directAccessResponse ?? _directAccessResponse(),
       classroomCreateResult =
           classroomCreateResult ??
           const StudioClassroomCreateResult(
             classroom: StudioClassroom(
               classroomId: 'created-classroom',
               courseGroupId: 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
               courseId: null,
               lessonId: null,
               classroomStatus: 'active',
             ),
           ),
       super(
         client: ApiClient(
           baseUrl: 'https://api.test',
           tokenStorage: const _FakeTokenStorage(),
         ),
       );

  DirectAccessGrantResponse directAccessResponse;
  StudioClassroomCreateResult classroomCreateResult;
  String? directAccessErrorCode;
  Completer<DirectAccessGrantResponse>? directAccessResponseCompleter;
  DirectAccessGrantRequest? lastDirectAccessRequest;
  int directAccessCalls = 0;
  int activateClassroomCalls = 0;
  String? lastActivatedCourseFamilyId;
  int invitationCalls = 0;
  String? lastInvitationEmail;
  int? lastInvitationFreeDays;

  @override
  Future<DirectAccessGrantResponse> createDirectAccessGrant(
    DirectAccessGrantRequest request,
  ) async {
    directAccessCalls += 1;
    lastDirectAccessRequest = request;
    final errorCode = directAccessErrorCode;
    if (errorCode != null) {
      final requestOptions = RequestOptions(
        path: '/studio/direct-access-grants',
      );
      throw DioException(
        requestOptions: requestOptions,
        response: Response<Object?>(
          requestOptions: requestOptions,
          statusCode: 409,
          data: <String, Object?>{
            'detail': <String, Object?>{'code': errorCode},
          },
        ),
      );
    }
    final completer = directAccessResponseCompleter;
    if (completer != null) {
      return completer.future;
    }
    return directAccessResponse;
  }

  @override
  Future<StudioClassroomCreateResult> activateCourseFamilyClassroom({
    required String courseFamilyId,
  }) async {
    activateClassroomCalls += 1;
    lastActivatedCourseFamilyId = courseFamilyId;
    return classroomCreateResult;
  }

  @override
  Future<Map<String, Object?>> createInvitation({
    required String email,
    required List<String> courseIds,
    int? freeDays,
    int? freeMonths,
    bool sendEmail = true,
  }) async {
    invitationCalls += 1;
    lastInvitationEmail = email;
    lastInvitationFreeDays = freeDays;
    return <String, Object?>{'id': 'invitation-1', 'email': email};
  }
}

class _FakeTokenStorage implements TokenStorage {
  const _FakeTokenStorage();

  @override
  Future<void> clear({int? expectedSessionRevision}) async {}

  @override
  Future<String?> readAccessToken() async => null;

  @override
  Future<String?> readRefreshToken() async => null;

  @override
  Future<void> saveTokens({
    required String accessToken,
    required String refreshToken,
    bool Function()? shouldAcceptSession,
    int? expectedSessionRevision,
  }) async {}

  @override
  Future<void> updateAccessToken(String accessToken) async {}
}

class _ErrorScenario {
  const _ErrorScenario({required this.code, required this.message});

  final String code;
  final String message;
}
