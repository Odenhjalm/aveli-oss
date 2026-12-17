import 'dart:convert';
import 'dart:io';
import 'package:go_router/go_router.dart';
import 'package:aveli/features/assessments/presentation/course_assessment_rows.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'family_flow_test_support.dart';
import 'package:aveli/features/pro/member/pro_member_element.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/assessments/presentation/diploma_issued_view.dart';

import 'family_attempt_test_fixtures.dart';

Map<String, Object?> pending() => familyAttemptFixture(
  state: 'submitted',
  passed: true,
  pendingPractice: true,
);

void main() {
  testWidgets('the result asks nothing about Pro before or after the diploma', (
    tester,
  ) async {
    final repo = FamilyFlowRepository();
    repo.onRead = (_) async => familyLifecycle(
      state: 'submitted',
      passed: true,
      pendingPractice: repo.reads.length == 1,
    );
    final harness = FamilyHarness(repo);
    addTearDown(harness.dispose);
    await harness.mount(tester);
    expect(find.byKey(const ValueKey('diploma-pending')), findsOneWidget);
    expect(find.byType(ProMemberElement), findsNothing);
    await tapFamily(tester, 'diploma-action-view_requirements');
    harness.router.pop();
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('diploma-issued')), findsOneWidget);
    expect(find.byType(ProMemberElement), findsNothing);
    expect(harness.pro.requests, 0);
    expect(repo.reads, ['at-1', 'at-1']);
    expect(repo.starts, isEmpty);
  });
  testWidgets(
    'real pending course gate renders intro title and opens exact backend requirements',
    (tester) async {
      final f = jsonDecode(
        File('test/fixtures/dpp_m06/lifecycle.json').readAsStringSync(),
      );
      final gate = DiplomaGatePayload.fromResponse(f['new_pending']['gate']);
      expect(gate.pendingPractice, isTrue);
      expect(gate.credential, isNull);
      final router = GoRouter(
        initialLocation: '/',
        routes: [
          GoRoute(
            path: '/',
            builder: (_, _) => Scaffold(
              body: CourseDiplomaGateRow(
                gate: gate,
                onOpen: () => fail('No new exam from pending practice'),
              ),
            ),
          ),
          GoRoute(
            path: '/diploma/requirements/:familyId',
            builder: (_, state) =>
                Scaffold(body: Text('requirements-marker:${state.uri}')),
          ),
        ],
      );
      addTearDown(router.dispose);
      await tester.pumpWidget(MaterialApp.router(routerConfig: router));
      await tester.pumpAndSettle();
      expect(find.text(gate.presentation.text('intro_title')), findsOneWidget);
      await tester.tap(find.byKey(const ValueKey('course-diploma-gate-row')));
      await tester.pumpAndSettle();
      final marker = tester.widget<Text>(
        find.textContaining('requirements-marker:'),
      );
      final uri = Uri.parse(
        marker.data!.substring('requirements-marker:'.length),
      );
      expect(uri.path, '/diploma/requirements/${gate.courseFamilyId}');
      expect(uri.queryParameters, {
        'round': gate.diplomaProgress!.qualificationRoundRef,
        'version': gate.diplomaProgress!.requirementsVersionRef,
      });
    },
  );
  test(
    'actual issued, revoked and retake history preserve original identity and version',
    () {
      final f = jsonDecode(
        File('test/fixtures/dpp_m06/lifecycle.json').readAsStringSync(),
      );
      final original = DiplomaResult.fromResponse(
        f['issued']['result'],
      ).credential!;
      for (final key in ['issued', 'revoked', 'old_history_after_restart']) {
        final result = DiplomaResult.fromResponse(f[key]['result']);
        final lifecycle = FamilyAttemptLifecycle.fromResponse(
          f[key]['lifecycle'],
        );
        expect(result.credential!.credentialId, original.credentialId);
        expect(
          result.credential!.assessmentVersion,
          original.assessmentVersion,
        );
        expect(result.credential!.credentialNumber, original.credentialNumber);
        expect(
          lifecycle.result!.credential!.status,
          key == 'issued' ? 'active' : 'revoked',
        );
      }
      expect(
        DiplomaResult.fromResponse(f['new_pending']['result']).pendingPractice,
        isTrue,
      );
      expect(
        DiplomaResult.fromResponse(f['new_pending']['result']).credential,
        isNull,
      );
    },
  );
  testWidgets(
    'issued result keeps the original diploma and asks nothing about Pro',
    (tester) async {
      final f = jsonDecode(
        File('test/fixtures/dpp_m06/lifecycle.json').readAsStringSync(),
      );
      final actual = FamilyAttemptLifecycle.fromResponse(
        f['issued']['lifecycle'],
      );
      final repo = FamilyFlowRepository()..onRead = ((_) async => actual);
      final harness = FamilyHarness(repo);
      harness.router.go('/assessments/attempts/${actual.attempt.id}');
      addTearDown(harness.dispose);
      await harness.mount(tester);
      expect(find.byKey(const ValueKey('diploma-issued')), findsOneWidget);
      expect(
        find.text(actual.result!.credential!.presentation.text('number')),
        findsOneWidget,
      );
      expect(find.byType(ProMemberElement), findsNothing);
      expect(harness.pro.requests, 0);
    },
  );
  test(
    'actual local backend pending result and lifecycle preserve same round',
    () {
      final fixture = jsonDecode(
        File('test/fixtures/dpp_m06/student.json').readAsStringSync(),
      )['pending'];
      final result = DiplomaResult.fromResponse(fixture['result']);
      final lifecycle = FamilyAttemptLifecycle.fromResponse(
        fixture['lifecycle'],
      );
      expect(result.pendingPractice, isTrue);
      expect(result.credential, isNull);
      expect(
        lifecycle.result!.diplomaProgress!.qualificationRoundRef,
        result.diplomaProgress!.qualificationRoundRef,
      );
      expect(
        result.diplomaActions.single.target['course_family_id'],
        lifecycle.courseFamilyId,
      );
    },
  );
  testWidgets(
    'pending result navigates exact requirements and refreshes the same attempt on return',
    (tester) async {
      final repo = FamilyFlowRepository()
        ..onRead = ((_) async => familyLifecycle(
          state: 'submitted',
          passed: true,
          pendingPractice: true,
        ));
      final harness = FamilyHarness(repo);
      addTearDown(harness.dispose);
      await harness.mount(tester);
      expect(find.byKey(const ValueKey('diploma-pending')), findsOneWidget);
      expect(find.byKey(const ValueKey('diploma-issued')), findsNothing);
      await tapFamily(tester, 'diploma-action-view_requirements');
      final marker = tester.widget<Text>(
        find.textContaining('requirements-marker:'),
      );
      final uri = Uri.parse(
        marker.data!.substring('requirements-marker:'.length),
      );
      expect(uri.queryParameters, {'round': 'round-1', 'version': 'req-v1'});
      expect(uri.path, '/diploma/requirements/f-1');
      harness.router.pop();
      await tester.pumpAndSettle();
      expect(repo.reads, ['at-1', 'at-1']);
      expect(repo.starts, isEmpty);
      expect(find.byKey(const ValueKey('diploma-pending')), findsOneWidget);
    },
  );
  test('pending pass preserves the exact backend requirements destination', () {
    final value = FamilyAttemptLifecycle.fromResponse(pending());
    expect(value.result!.pendingPractice, isTrue);
    expect(value.result!.credential, isNull);
    expect(DiplomaIssuedView.applies(value.result!), isFalse);
    final target = value.result!.diplomaActions.single.target;
    expect(target['course_family_id'], value.courseFamilyId);
    expect(target['qualification_round_ref'], 'round-1');
    expect(target['requirements_version_ref'], 'req-v1');
  });

  test('pending pass without finished body is a controlled parse failure', () {
    final raw = pending();
    (raw['presentation'] as Map).remove('body');
    expect(() => FamilyAttemptLifecycle.fromResponse(raw), throwsStateError);
  });

  for (final field in [
    'qualification_round_ref',
    'requirements_version_ref',
    'course_family_id',
  ]) {
    test('pending destination cannot substitute $field', () {
      final raw = pending();
      final action = (raw['diploma_actions'] as List).single as Map;
      (action['target'] as Map)[field] = 'another-identity';
      expect(() => FamilyAttemptLifecycle.fromResponse(raw), throwsStateError);
    });
  }

  test('failed attempt cannot claim pending diploma progress', () {
    final raw = pending();
    raw['passed'] = false;
    raw['next_attempt_at'] = '2026-11-06T12:00:00Z';
    expect(() => DiplomaResult.fromResponse(raw), throwsStateError);
  });

  test(
    'unknown state and contradictory credential never become an issued view',
    () {
      final raw = pending();
      (raw['diploma_progress'] as Map)['state'] = 'nearly_issued';
      expect(() => DiplomaResult.fromResponse(raw), throwsStateError);
      final contradictory = pending();
      contradictory['credential'] = familyAttemptFixture(
        state: 'submitted',
        passed: true,
      )['credential'];
      expect(() => DiplomaResult.fromResponse(contradictory), throwsStateError);
    },
  );

  test('active and revoked originals retain version and number', () {
    for (final status in ['active', 'revoked']) {
      final raw = familyAttemptFixture(
        state: 'submitted',
        passed: true,
        credentialStatus: status,
      );
      final value = FamilyAttemptLifecycle.fromResponse(raw);
      expect(value.result!.credential!.status, status);
      expect(value.result!.credential!.assessmentVersion, value.version);
      expect(value.result!.credential!.credentialNumber.isNotEmpty, isTrue);
      expect(value.result!.pendingPractice, isFalse);
    }
  });
}
