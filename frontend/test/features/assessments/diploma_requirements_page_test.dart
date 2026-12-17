import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'package:dio/dio.dart';
import 'package:go_router/go_router.dart';
import 'package:aveli/features/assessments/application/assessment_providers.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/assessments/application/assessment_presentation_provider.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/assessments/presentation/diploma_requirements_page.dart';
import 'package:aveli/features/practice/student/student_repository.dart';
import 'package:aveli/features/pro/member/pro_member_element.dart';
import 'package:aveli/features/pro/member/pro_member_providers.dart';
import 'package:aveli/features/pro/member/pro_member_repository.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';
import '../pro/member/pro_member_contract_test.dart'
    show MemberHarness, proEnvelope, proFixture;
import 'family_flow_test_support.dart'
    show DarkProRepository, FamilyFlowRepository;

Map<String, dynamic> pendingFixture() => jsonDecode(
  File('test/fixtures/dpp_m06/student.json').readAsStringSync(),
)['pending'];
DiplomaRequirementsRead pendingRead() {
  final f = pendingFixture();
  return DiplomaRequirementsRead.fromResponse(
    f['requirements_current'],
    familyId: f['family'],
  );
}

class RequirementsStub extends DiplomaRequirementsRepository {
  RequirementsStub() : super(Dio());
  int calls = 0;
  Future<DiplomaRequirementsRead> Function(int)? respond;
  Object? restartRaw;
  @override
  Future<DiplomaRestartRead> restart(
    String familyId,
    String revokedId, {
    CancelToken? cancelToken,
  }) async => DiplomaRestartRead.fromResponse(
    restartRaw,
    familyId: familyId,
    revokedId: revokedId,
  );
  @override
  Future<DiplomaRequirementsRead> read(
    String familyId, {
    String? roundRef,
    String? versionRef,
    CancelToken? cancelToken,
  }) async {
    calls++;
    return respond == null ? pendingRead() : respond!(calls);
  }
}

class DeniedStudent implements StudentRepository {
  @override
  Future<SurfaceTextBundle> bootstrap({CancelToken? cancelToken}) async =>
      throw const StudentFailure(denied: true);
  @override
  dynamic noSuchMethod(Invocation i) =>
      throw StateError('No authorized student read');
}

Map<String, dynamic> lifeFixture() =>
    jsonDecode(File('test/fixtures/dpp_m06/lifecycle.json').readAsStringSync());
DiplomaRequirementsRead issuedRead(Map<String, dynamic> f) =>
    DiplomaRequirementsRead.fromResponse(
      f['issued']['requirements_current'],
      familyId: f['family'],
    );

class GateStub extends FamilyFlowRepository {
  GateStub(this.gate);
  final Object? gate;
  @override
  Future<DiplomaGatePayload> fetchDiplomaGate(String id) async =>
      DiplomaGatePayload.fromResponse(gate);
}

Future<GoRouter> mountLife(
  WidgetTester tester, {
  required Map<String, dynamic> f,
  required RequirementsStub repo,
  required GateStub gate,
  bool exact = false,
  String? revoked,
  bool own = true,
  bool onWeb = false,
  ProMemberRepository? pro,
}) async {
  final container = ProviderContainer(
    overrides: [
      authSessionScopeProvider.overrideWithValue(
        const AuthSessionScope.authenticated(
          userId: 'synthetic-owner',
          generation: 1,
        ),
      ),
      diplomaRequirementsRepositoryProvider.overrideWithValue(repo),
      assessmentsRepositoryProvider.overrideWithValue(gate),
      proMemberOnWebProvider.overrideWithValue(onWeb),
      proMemberRepositoryProvider.overrideWithValue(pro ?? DarkProRepository()),
      studentPracticeRepositoryProvider.overrideWithValue(DeniedStudent()),
      assessmentPresentationTextsProvider.overrideWith(
        (ref) async => pendingRead().text,
      ),
      brandLogoRenderInputProvider.overrideWith(
        (ref) => Completer<BrandLogoRenderInput>().future,
      ),
    ],
  );
  final router = GoRouter(
    initialLocation: '/own',
    routes: [
      GoRoute(
        path: '/own',
        builder: (context, state) => DiplomaRequirementsPage(
          familyId: f['family'],
          roundRef: exact ? f['round'] : null,
          versionRef: exact ? f['requirements_version_ref'] : null,
          diplomaView: own,
          restartCredentialId: revoked,
        ),
      ),
      GoRoute(
        path: '/assessments/attempts/:id',
        builder: (_, state) => Scaffold(
          body: Text('attempt-marker:${state.pathParameters['id']}'),
        ),
      ),
    ],
  );
  addTearDown(router.dispose);
  addTearDown(container.dispose);
  await tester.binding.setSurfaceSize(const Size(1100, 2200));
  await tester.pumpWidget(
    UncontrolledProviderScope(
      container: container,
      child: MaterialApp.router(routerConfig: router),
    ),
  );
  await tester.pumpAndSettle();
  return router;
}

void main() {
  test('real child gate and old exact requirements both remain parsable', () {
    final f = lifeFixture();
    DiplomaGatePayload.fromResponse(f['old_history_after_restart']['gate']);
    DiplomaRequirementsRead.fromResponse(
      f['old_history_after_restart']['requirements_exact'],
      familyId: f['family'],
      expectedRound: f['round'],
      expectedVersion: f['requirements_version_ref'],
    );
  });
  test(
    'actual restart context binds original source; malformed resume/requirements fail before rendering',
    () {
      final f = lifeFixture();
      final revoked =
          f['revoked']['result']['credential']['credential_id'] as String;
      final start = DiplomaRestartRead.fromResponse(
        f['revoked']['restart_context'],
        familyId: f['family'],
        revokedId: revoked,
      );
      expect(start.action, 'start');
      expect(start.conductVersion, greaterThan(0));
      final resume = DiplomaRestartRead.fromResponse(
        f['restart']['context_after_start'],
        familyId: f['family'],
        revokedId: revoked,
      );
      expect(resume.action, 'resume');
      for (final action in ['resume', 'view_requirements']) {
        final raw =
            jsonDecode(jsonEncode(f['restart']['context_after_start']))
                as Map<String, dynamic>;
        raw['next_action'] = action;
        raw['action_target'] = {};
        expect(
          () => DiplomaRestartRead.fromResponse(
            raw,
            familyId: f['family'],
            revokedId: revoked,
          ),
          throwsStateError,
        );
      }
    },
  );
  testWidgets('actual active original diploma renders with original version', (
    tester,
  ) async {
    final f = lifeFixture();
    final repo = RequirementsStub()
      ..respond = ((_) async => DiplomaRequirementsRead.fromResponse(
        f['issued']['requirements_current'],
        familyId: f['family'],
      ));
    await mountLife(
      tester,
      f: f,
      repo: repo,
      gate: GateStub(f['issued']['gate']),
    );
    expect(find.byKey(const ValueKey('diploma-issued')), findsOneWidget);
    expect(
      find.text(f['issued']['result']['credential']['presentation']['number']),
      findsOneWidget,
    );
  });
  testWidgets('the own diploma asks about Aveli Pro on the web', (
    tester,
  ) async {
    final f = lifeFixture();
    final h = MemberHarness(
      (r) => (
        r.path.endsWith('presentation-texts')
            ? proFixture['bootstrap']
            : proEnvelope('question_shown_lit'),
        200,
      ),
    );
    await mountLife(
      tester,
      f: f,
      repo: RequirementsStub()..respond = ((_) async => issuedRead(f)),
      gate: GateStub(f['issued']['gate']),
      onWeb: true,
      pro: ProMemberRepository(h.dio),
    );
    final question = find.text(
      proEnvelope('question_shown_lit')['data']['question']['question']['body'],
    );
    expect(question, findsOneWidget);
    expect(find.widgetWithText(TextButton, 'Ja'), findsOneWidget);
    expect(
      tester.getTopLeft(question).dy,
      greaterThan(
        tester.getBottomLeft(find.byKey(const ValueKey('diploma-issued'))).dy,
      ),
    );
    expect(
      tester.getBottomLeft(find.widgetWithText(TextButton, 'Ja')).dy,
      lessThan(
        tester
            .getTopLeft(find.text(issuedRead(f).presentation.text('title')))
            .dy,
      ),
    );
    expect(h.requests.map((r) => r.path), [
      '/pro/presentation-texts',
      '/pro/me',
    ]);
    expect(h.requests.last.queryParameters, {
      'context': 'diploma_view',
      'course_family_id': f['family'],
      'surface': 'web',
    });
  });
  testWidgets(
    'Aveli Pro stays at the own diploma when the page cannot be read',
    (tester) async {
      final f = lifeFixture();
      final h = MemberHarness(
        (r) => (
          r.path.endsWith('presentation-texts')
              ? proFixture['bootstrap']
              : proEnvelope('question_shown_lit'),
          200,
        ),
      );
      await mountLife(
        tester,
        f: f,
        repo: RequirementsStub()
          ..respond = ((_) async => throw StateError('refused')),
        gate: GateStub(f['issued']['gate']),
        onWeb: true,
        pro: ProMemberRepository(h.dio),
      );
      expect(find.byKey(const ValueKey('diploma-issued')), findsNothing);
      expect(find.widgetWithText(TextButton, 'Ja'), findsOneWidget);
    },
  );
  testWidgets('the own diploma on any other platform asks nothing about Pro', (
    tester,
  ) async {
    final f = lifeFixture();
    final pro = DarkProRepository();
    await mountLife(
      tester,
      f: f,
      repo: RequirementsStub()..respond = ((_) async => issuedRead(f)),
      gate: GateStub(f['issued']['gate']),
      pro: pro,
    );
    expect(find.byKey(const ValueKey('diploma-issued')), findsOneWidget);
    expect(tester.getSize(find.byType(ProMemberElement)).height, 0);
    expect(pro.requests, 0);
  });
  testWidgets('the requirements before the diploma say nothing about Pro', (
    tester,
  ) async {
    final f = lifeFixture();
    for (final (family, read) in [
      (pendingFixture()['family'], pendingRead()),
      (f['family'], issuedRead(f)),
    ]) {
      final pro = DarkProRepository();
      await mountLife(
        tester,
        f: {'family': family},
        repo: RequirementsStub()..respond = ((_) async => read),
        gate: GateStub(f['issued']['gate']),
        own: false,
        onWeb: true,
        pro: pro,
      );
      expect(find.text(read.presentation.text('title')), findsOneWidget);
      expect(find.byType(ProMemberElement), findsNothing);
      expect(pro.requests, 0);
      await tester.pumpWidget(const SizedBox.shrink());
    }
  });
  testWidgets('an issued diploma with the way to the profile open renders', (
    tester,
  ) async {
    final f = lifeFixture();
    f['issued']['gate']['credential']['profile_action_available'] = true;
    final repo = RequirementsStub()
      ..respond = ((_) async => DiplomaRequirementsRead.fromResponse(
        f['issued']['requirements_current'],
        familyId: f['family'],
      ));
    await mountLife(
      tester,
      f: f,
      repo: repo,
      gate: GateStub(f['issued']['gate']),
    );
    expect(tester.takeException(), isNull);
    expect(find.byKey(const ValueKey('diploma-issued')), findsOneWidget);
    final bundles = (f['issued']['gate']['text_bundles'] as List).cast<Map>();
    final cta = bundles.firstWhere(
      (b) => b['bundle_id'] == 'credential.v1',
    )['texts']['credential.issued.cta'];
    expect(
      find.text(cta is Map ? cta['value'] as String : cta as String),
      findsOneWidget,
    );
  });
  testWidgets(
    'exact old requirements remain readable after current gate advances to a new round',
    (tester) async {
      final f = lifeFixture();
      final history = f['old_history_after_restart'];
      final repo = RequirementsStub()
        ..respond = ((_) async => DiplomaRequirementsRead.fromResponse(
          history['requirements_exact'],
          familyId: f['family'],
          expectedRound: f['round'],
          expectedVersion: f['requirements_version_ref'],
        ));
      await mountLife(
        tester,
        f: f,
        repo: repo,
        gate: GateStub(history['gate']),
        exact: true,
      );
      expect(
        find.text(history['requirements_exact']['presentation']['title']),
        findsOneWidget,
      );
      expect(find.byKey(const ValueKey('diploma-issued')), findsNothing);
      expect(
        find.byKey(const ValueKey('requirements-action-view_requirements')),
        findsOneWidget,
      );
    },
  );
  testWidgets(
    'revoked navigation context resumes the actual child attempt from a preview',
    (tester) async {
      final f = lifeFixture();
      final revoked = f['revoked']['result']['credential']['credential_id'];
      final repo = RequirementsStub()
        ..restartRaw = f['restart']['context_after_start']
        ..respond = ((_) async => DiplomaRequirementsRead.fromResponse(
          f['restart']['requirements_after_start'],
          familyId: f['family'],
        ));
      await mountLife(
        tester,
        f: f,
        repo: repo,
        gate: GateStub(f['revoked']['gate']),
        revoked: revoked,
      );
      final next = find.byKey(const ValueKey('requirements-restart-next'));
      await tester.ensureVisible(next);
      await tester.tap(next);
      await tester.pumpAndSettle();
      expect(
        find.text('attempt-marker:${f['restart']['started']['attempt']['id']}'),
        findsOneWidget,
      );
    },
  );
  testWidgets(
    'uncertain restart reuses exact command and original revoked target',
    (tester) async {
      final f = lifeFixture();
      final revoked = f['revoked']['result']['credential']['credential_id'];
      final repo = RequirementsStub()
        ..restartRaw = f['revoked']['restart_context']
        ..respond = ((_) async => DiplomaRequirementsRead.fromResponse(
          f['revoked']['requirements_current'],
          familyId: f['family'],
        ));
      final gate = GateStub(f['revoked']['gate']);
      gate.onStart = (command) async {
        if (gate.starts.length == 1) {
          throw StateError('Transport outcome unknown');
        }
        return FamilyAttemptLifecycle.fromResponse(f['restart']['started']);
      };
      await mountLife(tester, f: f, repo: repo, gate: gate, revoked: revoked);
      final accept = find.byKey(const ValueKey('restart-conduct-accept'));
      final next = find.byKey(const ValueKey('requirements-restart-next'));
      expect(tester.widget<TextButton>(next).onPressed, isNull);
      await tester.ensureVisible(accept);
      await tester.tap(accept);
      await tester.pumpAndSettle();
      await tester.ensureVisible(next);
      await tester.tap(next);
      await tester.pumpAndSettle();
      expect(gate.starts.length, 1);
      await tester.ensureVisible(next);
      await tester.tap(next);
      await tester.pumpAndSettle();
      expect(gate.starts.length, 2);
      expect(identical(gate.starts[0], gate.starts[1]), isTrue);
      expect(gate.starts[0].toJson()['restart_target'], {
        'revoked_credential_id': revoked,
      });
      expect(
        find.text('attempt-marker:${f['restart']['started']['attempt']['id']}'),
        findsOneWidget,
      );
    },
  );
  test(
    'real C2 current and exact reads preserve server progress and finished text',
    () {
      final f = pendingFixture();
      for (final key in ['requirements_current', 'requirements_exact']) {
        final value = DiplomaRequirementsRead.fromResponse(
          f[key],
          familyId: f['family'],
          expectedRound: f['round'],
          expectedVersion: f[key]['requirements_version_ref'],
        );
        expect(value.items.length, 3);
        expect(value.progress!.pendingPractice, isTrue);
        expect(value.credentialId, isNull);
        expect(
          value.items.last.text('body'),
          f[key]['items'][2]['presentation']['body'],
        );
      }
    },
  );
  for (final part in ['family', 'round', 'version']) {
    test('wrong $part cannot substitute the requested requirements', () {
      final f = pendingFixture();
      expect(
        () => DiplomaRequirementsRead.fromResponse(
          f['requirements_exact'],
          familyId: part == 'family' ? 'another-family' : f['family'],
          expectedRound: part == 'round' ? 'another-round' : f['round'],
          expectedVersion: part == 'version'
              ? 'another-version'
              : f['requirements_exact']['requirements_version_ref'],
        ),
        throwsStateError,
      );
    });
  }
  test('unknown or contradictory requirement progress is refused', () {
    final f = pendingFixture();
    final raw = f['requirements_current'];
    raw['credential'] = {'credential_id': 'fabricated'};
    expect(
      () => DiplomaRequirementsRead.fromResponse(raw, familyId: f['family']),
      throwsStateError,
    );
    raw['credential'] = null;
    raw['read_state'] = 'future_version';
    expect(
      () => DiplomaRequirementsRead.fromResponse(raw, familyId: f['family']),
      throwsStateError,
    );
  });
  test('repository binds exact version and requests no-store', () async {
    final f = pendingFixture();
    final dio = Dio();
    RequestOptions? seen;
    dio.interceptors.add(
      InterceptorsWrapper(
        onRequest: (r, h) {
          seen = r;
          h.resolve(Response(requestOptions: r, data: f['requirements_exact']));
        },
      ),
    );
    final repo = DiplomaRequirementsRepository(dio);
    await repo.read(
      f['family'],
      roundRef: f['round'],
      versionRef: f['requirements_exact']['requirements_version_ref'],
    );
    expect(seen!.queryParameters, {
      'requirements_version_ref':
          f['requirements_exact']['requirements_version_ref'],
    });
    expect(seen!.headers['Cache-Control'], 'no-store');
    await expectLater(
      repo.read(f['family'], roundRef: f['round']),
      throwsStateError,
    );
  });
  testWidgets(
    'Pro and practice failure never replace own pending requirements; session change removes them',
    (tester) async {
      final repo = RequirementsStub();
      final pro = DarkProRepository();
      final session = StateProvider(
        (ref) =>
            const AuthSessionScope.authenticated(userId: 'one', generation: 1),
      );
      final container = ProviderContainer(
        overrides: [
          authSessionScopeProvider.overrideWith((ref) => ref.watch(session)),
          diplomaRequirementsRepositoryProvider.overrideWithValue(repo),
          proMemberOnWebProvider.overrideWithValue(true),
          proMemberRepositoryProvider.overrideWithValue(pro),
          studentPracticeRepositoryProvider.overrideWithValue(DeniedStudent()),
          assessmentPresentationTextsProvider.overrideWith(
            (ref) async => pendingRead().text,
          ),
          brandLogoRenderInputProvider.overrideWith(
            (ref) => Completer<BrandLogoRenderInput>().future,
          ),
        ],
      );
      addTearDown(container.dispose);
      await tester.pumpWidget(
        UncontrolledProviderScope(
          container: container,
          child: MaterialApp(
            home: DiplomaRequirementsPage(
              familyId: pendingFixture()['family'],
              diplomaView: true,
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      final title = pendingRead().presentation.text('title');
      expect(pro.requests, 1);
      expect(find.text(title), findsOneWidget);
      expect(find.text(pendingRead().items.last.text('body')), findsOneWidget);
      repo.respond = (_) async => throw StateError('Denied');
      container.read(session.notifier).state =
          const AuthSessionScope.authenticated(userId: 'two', generation: 2);
      await tester.pumpAndSettle();
      expect(find.text(title), findsNothing);
      expect(repo.calls, 2);
    },
  );
  testWidgets(
    'late requirements from an old account cannot appear in the next account',
    (tester) async {
      final late = Completer<DiplomaRequirementsRead>();
      final repo = RequirementsStub()
        ..respond = ((n) =>
            n == 1 ? late.future : Future.error(StateError('Denied')));
      final session = StateProvider(
        (ref) =>
            const AuthSessionScope.authenticated(userId: 'one', generation: 1),
      );
      final container = ProviderContainer(
        overrides: [
          authSessionScopeProvider.overrideWith((ref) => ref.watch(session)),
          diplomaRequirementsRepositoryProvider.overrideWithValue(repo),
          assessmentPresentationTextsProvider.overrideWith(
            (ref) async => pendingRead().text,
          ),
          brandLogoRenderInputProvider.overrideWith(
            (ref) => Completer<BrandLogoRenderInput>().future,
          ),
        ],
      );
      addTearDown(container.dispose);
      await tester.pumpWidget(
        UncontrolledProviderScope(
          container: container,
          child: MaterialApp(
            home: DiplomaRequirementsPage(familyId: pendingFixture()['family']),
          ),
        ),
      );
      await tester.pump();
      container.read(session.notifier).state =
          const AuthSessionScope.authenticated(userId: 'two', generation: 2);
      await tester.pump();
      await tester.pump();
      late.complete(pendingRead());
      await tester.pumpAndSettle();
      expect(find.text(pendingRead().presentation.text('title')), findsNothing);
    },
  );
}
