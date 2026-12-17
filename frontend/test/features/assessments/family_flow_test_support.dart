import 'dart:async';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/features/assessments/application/assessment_presentation_provider.dart';
import 'package:aveli/features/assessments/application/assessment_providers.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/assessments/data/assessments_repository.dart';
import 'package:aveli/features/assessments/presentation/assessment_page.dart';
import 'package:aveli/features/pro/member/pro_member_providers.dart';
import 'package:aveli/features/pro/member/pro_member_repository.dart';
import 'package:aveli/features/pro/member/pro_member_models.dart';
import 'assessment_test_fixtures.dart';
import 'family_attempt_test_fixtures.dart';

FamilyAttemptLifecycle familyLifecycle({
  String state = 'open',
  String id = 'at-1',
  String? nextAction,
  bool passed = false,
  String credentialStatus = 'active',
  int count = 2,
  bool pendingPractice = false,
}) => FamilyAttemptLifecycle.fromResponse(
  familyAttemptFixture(
    state: state,
    attemptId: id,
    nextAction: nextAction,
    passed: passed,
    credentialStatus: credentialStatus,
    questionCount: count,
    pendingPractice: pendingPractice,
  ),
);

class FamilyFlowRepository implements AssessmentsRepository {
  int contextReads = 0;
  int overviewReads = 0;
  final List<String> reads = [];
  final List<FamilyAttemptStartCommand> starts = [];
  final List<({String attemptId, Map<String, List<int>> answers})> submits = [];
  final List<({String attemptId, String commandId})> cancels = [];
  Map<String, Object?> overview = familyOverviewFixture();
  Map<String, Object?>? contextPayload;
  Future<FamilyAttemptLifecycle> Function(FamilyAttemptStartCommand)? onStart;
  Future<FamilyAttemptLifecycle> Function(String)? onRead;
  Future<FamilyAttemptLifecycle> Function(String, Map<String, List<int>>)?
  onSubmit;
  Future<FamilyAttemptLifecycle> Function(String, String)? onCancel;
  Future<FamilyAttemptOverview> Function()? onOverview;
  Future<AssessmentContext> Function(String)? onContext;
  final List<String> recoveryReads = [];
  final List<({String attemptId, String commandId})> recoveryRequests = [];
  Future<EvidenceRecovery> Function(String)? onRecoveryRead;
  Future<EvidenceRecovery> Function(String, String)? onRecoveryRequest;

  @override
  dynamic noSuchMethod(Invocation invocation) => throw StateError(
    'Unexpected subtest operation: ${invocation.memberName}',
  );

  @override
  Future<AssessmentContext> fetchContext(String id) async {
    contextReads++;
    if (onContext != null) return onContext!(id);
    return AssessmentContext.fromResponse(
      contextPayload ?? familyContextFixture(overview: overview),
    );
  }

  @override
  Future<FamilyAttemptOverview> fetchFamilyAttemptState(String familyId) async {
    overviewReads++;
    if (onOverview != null) return onOverview!();
    return FamilyAttemptOverview.fromResponse(overview);
  }

  @override
  Future<FamilyAttemptLifecycle> fetchFamilyAttempt(String id) async {
    reads.add(id);
    return onRead == null ? familyLifecycle(id: id) : onRead!(id);
  }

  @override
  Future<FamilyAttemptLifecycle> startFamilyAttempt(
    FamilyAttemptStartCommand command,
  ) async {
    starts.add(command);
    return onStart == null ? familyLifecycle() : onStart!(command);
  }

  @override
  Future<FamilyAttemptLifecycle> submitFamilyAttempt(
    String id, {
    required Map<String, List<int>> answers,
  }) async {
    submits.add((attemptId: id, answers: answers));
    return onSubmit == null
        ? familyLifecycle(state: 'submitted', id: id)
        : onSubmit!(id, answers);
  }

  @override
  Future<FamilyAttemptLifecycle> cancelFamilyAttempt(
    String id, {
    required String commandId,
  }) async {
    cancels.add((attemptId: id, commandId: commandId));
    return onCancel == null
        ? familyLifecycle(state: 'aborted', id: id)
        : onCancel!(id, commandId);
  }

  @override
  Future<EvidenceRecovery> fetchQualificationRecovery(String id) async {
    recoveryReads.add(id);
    if (onRecoveryRead == null) throw StateError('no recovery read');
    return onRecoveryRead!(id);
  }

  @override
  Future<EvidenceRecovery> requestQualificationRecovery(
    String id, {
    required String commandId,
  }) async {
    recoveryRequests.add((attemptId: id, commandId: commandId));
    if (onRecoveryRequest == null) throw StateError('no recovery request');
    return onRecoveryRequest!(id, commandId);
  }
}

AssessmentRefusal familyRecoveryRefusal({bool malformed = false}) {
  final request = RequestOptions(path: '/assessments/attempts/at-1');
  final refusal = AssessmentRefusal.fromError(
    DioException(
      requestOptions: request,
      type: DioExceptionType.badResponse,
      response: Response(
        requestOptions: request,
        statusCode: 409,
        data: recoveryRefusalBody(malformed: malformed),
      ),
    ),
  );
  return refusal!;
}

AssessmentRefusal familyRefusal(String code) => AssessmentRefusal(
  code: code,
  statusCode: 409,
  detail: const {},
  message: 'Serverbesked: $code',
);

class DarkProRepository implements ProMemberRepository {
  int requests = 0;
  @override
  Future<SurfaceTextBundle> bootstrap() async {
    requests++;
    throw const ProSurfaceDark();
  }

  @override
  dynamic noSuchMethod(Invocation invocation) =>
      throw StateError('Dark Pro has no action');
}

class FamilyHarness {
  FamilyHarness(this.repository, {this.direct = true, this.pushed = false}) {
    router = GoRouter(
      initialLocation: pushed
          ? '/origin'
          : direct
          ? '/assessments/attempts/at-1'
          : '/assessment/d-1',
      routes: [
        GoRoute(
          path: '/',
          name: AppRoute.home,
          builder: (_, _) => const Scaffold(body: Text('home-marker')),
        ),
        GoRoute(
          path: '/profile',
          name: AppRoute.profile,
          builder: (_, _) => const Scaffold(body: Text('profile-marker')),
        ),
        GoRoute(
          path: '/origin',
          builder: (context, _) => Scaffold(
            body: TextButton(
              onPressed: () => context.push(
                direct ? '/assessments/attempts/at-1' : '/assessment/d-1',
              ),
              child: const Text('open-marker'),
            ),
          ),
        ),
        GoRoute(
          path: '/assessment/:id',
          builder: (_, state) =>
              AssessmentPage(assessmentId: state.pathParameters['id']!),
        ),
        GoRoute(
          path: '/assessments/attempts/:id',
          builder: (_, state) =>
              AssessmentPage.attempt(attemptId: state.pathParameters['id']!),
        ),
        GoRoute(
          path: '/diploma/requirements/:familyId',
          builder: (context, state) => Scaffold(
            body: TextButton(
              onPressed: () => context.pop(),
              child: Text('requirements-marker:${state.uri}'),
            ),
          ),
        ),
        GoRoute(
          path: '/other',
          builder: (_, _) => const Scaffold(body: Text('other-marker')),
        ),
      ],
    );
    container = ProviderContainer(
      overrides: [
        authSessionScopeProvider.overrideWithValue(
          const AuthSessionScope.authenticated(
            userId: 'learner-a',
            generation: 1,
          ),
        ),
        brandLogoRenderInputProvider.overrideWith(
          (ref) => Completer<BrandLogoRenderInput>().future,
        ),
        proMemberOnWebProvider.overrideWithValue(true),
        proMemberRepositoryProvider.overrideWithValue(pro),
        assessmentsRepositoryProvider.overrideWithValue(repository),
        assessmentPresentationTextsProvider.overrideWith(
          (ref) async => neutralAssessmentBundle(),
        ),
      ],
    );
  }
  final FamilyFlowRepository repository;
  final pro = DarkProRepository();
  final bool direct;
  final bool pushed;
  late final GoRouter router;
  late final ProviderContainer container;
  void changeUser() {
    container.updateOverrides([
      authSessionScopeProvider.overrideWithValue(
        const AuthSessionScope.authenticated(
          userId: 'learner-b',
          generation: 2,
        ),
      ),
      brandLogoRenderInputProvider.overrideWith(
        (ref) => Completer<BrandLogoRenderInput>().future,
      ),
      proMemberOnWebProvider.overrideWithValue(true),
      proMemberRepositoryProvider.overrideWithValue(pro),
      assessmentsRepositoryProvider.overrideWithValue(repository),
      assessmentPresentationTextsProvider.overrideWith(
        (ref) async => neutralAssessmentBundle(),
      ),
    ]);
  }

  Future<void> mount(WidgetTester tester) async {
    await tester.binding.setSurfaceSize(const Size(1100, 1800));
    await tester.pumpWidget(
      UncontrolledProviderScope(
        container: container,
        child: MaterialApp.router(routerConfig: router),
      ),
    );
    await tester.pumpAndSettle();
    if (pushed) {
      await tester.tap(find.text('open-marker'));
      await tester.pumpAndSettle();
    }
  }

  void dispose() {
    router.dispose();
    container.dispose();
  }
}

Future<void> tapFamily(
  WidgetTester tester,
  String key, {
  bool settle = true,
}) async {
  final finder = find.byKey(ValueKey(key));
  await tester.ensureVisible(finder);
  await tester.tap(finder);
  if (settle) {
    await tester.pumpAndSettle();
  } else {
    await tester.pump();
  }
}

Future<void> acceptFamilyStart(
  WidgetTester tester, {
  bool settle = true,
}) async {
  await tapFamily(tester, 'assessment-conduct-accept');
  await tapFamily(tester, 'assessment-start', settle: settle);
}

Future<void> answerFamily(
  WidgetTester tester, {
  int count = 2,
  bool select = true,
  bool settleLast = true,
}) async {
  for (var n = 0; n < count; n++) {
    if (select) await tapFamily(tester, 'assessment-option-1');
    await tapFamily(
      tester,
      'assessment-next',
      settle: n + 1 < count || settleLast,
    );
  }
}
