import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:mocktail/mocktail.dart';

import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/admin/data/operator_workload_registry.dart';
import 'package:aveli/features/admin/presentation/admin_operators_page.dart';
import 'package:aveli/features/community/application/community_providers.dart';
import 'package:aveli/features/community/data/admin_repository.dart';
import '../helpers/admin_test_fixtures.dart';
import '../helpers/app_shell_test_overrides.dart';
import '../helpers/test_asset_bundle.dart';

class _MockAdminRepository extends Mock implements AdminRepository {}

void main() {
  late _MockAdminRepository adminRepository;

  setUpAll(installTestAssetBundle);

  setUp(() {
    adminRepository = _MockAdminRepository();
  });

  testWidgets('/admin/operators renders operator workload registry surfaces', (
    tester,
  ) async {
    when(() => adminRepository.fetchOperatorWorkloadRegistry()).thenAnswer(
      (_) async => OperatorWorkloadRegistry.fromJson(
        sampleOperatorWorkloadRegistryPayload(),
      ),
    );

    await _pumpOperatorsPage(
      tester,
      adminRepository: adminRepository,
      initialLocation: RoutePath.adminOperators,
    );

    expect(
      find.byKey(const ValueKey<String>('admin-nav-operators')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('operator-status-panel')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('operator-workload-list')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('operator-detail-panel')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('operator-capability-panel')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey<String>('operator-evidence-panel')),
      findsOneWidget,
    );
    expect(find.textContaining('operator.account_deletion'), findsWidgets);
    expect(
      find.textContaining('workload_registry_only_no_execution'),
      findsWidgets,
    );
    expect(find.textContaining('backend.app.routes.operator'), findsWidgets);
    expect(
      find.byKey(
        const ValueKey<String>(
          'operator-panel-operator.account_deletion.lifecycle',
        ),
      ),
      findsOneWidget,
    );
    expect(
      find.textContaining(
        'Select a user_id to mount the account deletion lifecycle projection.',
      ),
      findsWidgets,
    );
    expect(find.widgetWithText(ElevatedButton, 'Execute'), findsNothing);
    expect(find.widgetWithText(TextButton, 'Execute'), findsNothing);

    verify(() => adminRepository.fetchOperatorWorkloadRegistry()).called(1);
    verifyNever(() => adminRepository.fetchOperatorPanelRoute(any()));
    verifyNever(() => adminRepository.fetchSettings());
    verifyNever(() => adminRepository.fetchCanonicalObservatory(any()));
  });

  testWidgets(
    '/admin/operators fetches account deletion lifecycle evidence by descriptor',
    (tester) async {
      const userId = '00000000-0000-4000-8000-000000000001';
      final route = '/operator/tmp/demo';
      when(() => adminRepository.fetchOperatorWorkloadRegistry()).thenAnswer(
        (_) async => OperatorWorkloadRegistry.fromJson(
          sampleOperatorWorkloadRegistryPayload(),
        ),
      );
      when(() => adminRepository.fetchOperatorPanelRoute(route)).thenAnswer(
        (_) async =>
            sampleAccountDeletionLifecycleProjectionPayload(userId: userId),
      );

      await _pumpOperatorsPage(
        tester,
        adminRepository: adminRepository,
        initialLocation:
            '${RoutePath.adminOperators}?workload_id=operator.account_deletion&user_id=$userId',
      );
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 50));

      expect(find.textContaining(route), findsWidgets);
      expect(find.text('Lifecycle state'), findsOneWidget);
      expect(find.text('Timeline'), findsOneWidget);
      expect(find.text('Post verification'), findsOneWidget);
      expect(find.textContaining('execution_completed'), findsWidgets);
      expect(find.textContaining('provider_auth_verified'), findsWidgets);
      expect(find.textContaining('2026-06-23T10:07:00Z'), findsWidgets);
      expect(find.widgetWithText(ElevatedButton, 'Execute'), findsNothing);
      expect(find.widgetWithText(TextButton, 'Execute'), findsNothing);

      verify(() => adminRepository.fetchOperatorPanelRoute(route)).called(1);
    },
  );

  testWidgets(
    '/admin/operators fetches StoreKit matrix evidence by descriptor',
    (tester) async {
      const route = '/operator/storekit/apple-product-matrix';
      when(() => adminRepository.fetchOperatorWorkloadRegistry()).thenAnswer(
        (_) async => OperatorWorkloadRegistry.fromJson(
          sampleOperatorWorkloadRegistryPayload(),
        ),
      );
      when(
        () => adminRepository.fetchOperatorPanelRoute(route),
      ).thenAnswer((_) async => sampleStoreKitProductMatrixPayload());

      await _pumpOperatorsPage(
        tester,
        adminRepository: adminRepository,
        initialLocation:
            '${RoutePath.adminOperators}?workload_id=operator.storekit_matrix',
      );
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 50));

      expect(find.textContaining(route), findsWidgets);
      expect(find.text('Matrix health'), findsOneWidget);
      expect(find.text('Products discovered'), findsOneWidget);
      expect(find.text('Products missing'), findsOneWidget);
      expect(find.text('Mapping status'), findsOneWidget);
      expect(find.textContaining('sandbox'), findsWidgets);
      expect(find.textContaining('org.example.membership.monthly'), findsWidgets);
      expect(
        find.textContaining(
          'course:33333333-3333-3333-3333-333333333333:purchase',
        ),
        findsWidgets,
      );
      expect(find.textContaining('apple_iap_mapping_missing'), findsWidgets);
      expect(find.textContaining('auto_renewable_subscription'), findsWidgets);
      expect(find.widgetWithText(ElevatedButton, 'Execute'), findsNothing);
      expect(find.widgetWithText(TextButton, 'Execute'), findsNothing);

      verify(() => adminRepository.fetchOperatorPanelRoute(route)).called(1);
    },
  );

  testWidgets(
    '/admin/operators renders invitation membership evidence and audit by descriptor',
    (tester) async {
      const userId = '00000000-0000-4000-8000-000000000011';
      const membershipId = '00000000-0000-4000-8000-000000000012';
      const evidenceRoute =
          '/operator/tmp/demo$membershipId/retirement/evidence';
      const auditRoute =
          '/operator/tmp/demo$membershipId/retirement/audit-log';
      when(() => adminRepository.fetchOperatorWorkloadRegistry()).thenAnswer(
        (_) async => OperatorWorkloadRegistry.fromJson(
          sampleOperatorWorkloadRegistryPayload(),
        ),
      );
      when(
        () => adminRepository.fetchOperatorPanelRoute(evidenceRoute),
      ).thenAnswer(
        (_) async => sampleInvitationMembershipRetirementEvidencePayload(
          userId: userId,
          membershipId: membershipId,
        ),
      );
      when(
        () => adminRepository.fetchOperatorPanelRoute(auditRoute),
      ).thenAnswer(
        (_) async => sampleInvitationMembershipRetirementAuditPayload(
          userId: userId,
          membershipId: membershipId,
        ),
      );

      await _pumpOperatorsPage(
        tester,
        adminRepository: adminRepository,
        initialLocation:
            '${RoutePath.adminOperators}?workload_id=operator.invitation_membership_retirement&user_id=$userId&membership_id=$membershipId',
      );
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 50));

      expect(find.textContaining(evidenceRoute), findsWidgets);
      expect(find.textContaining(auditRoute), findsWidgets);
      expect(find.text('Membership Evidence'), findsOneWidget);
      expect(find.text('Audit Log'), findsOneWidget);
      expect(find.text('Dry-run classification'), findsOneWidget);
      expect(find.text('Billing logs'), findsOneWidget);
      expect(find.textContaining('would_mutate'), findsWidgets);
      expect(
        find.textContaining('operator_invitation_membership_retired'),
        findsWidgets,
      );
      expect(
        find.textContaining('retire_active_invitation_membership'),
        findsWidgets,
      );
      expect(find.widgetWithText(ElevatedButton, 'Execute'), findsNothing);
      expect(find.widgetWithText(TextButton, 'Execute'), findsNothing);

      verify(
        () => adminRepository.fetchOperatorPanelRoute(evidenceRoute),
      ).called(1);
      verify(
        () => adminRepository.fetchOperatorPanelRoute(auditRoute),
      ).called(1);
    },
  );

  testWidgets(
    '/admin/operators renders invitation deliverability evidence and audit by descriptor',
    (tester) async {
      const invitationId = '00000000-0000-4000-8000-000000000021';
      const evidenceRoute =
          '/operator/invitations/$invitationId/deliverability/evidence';
      const auditRoute =
          '/operator/invitations/$invitationId/deliverability/audit-log';
      when(() => adminRepository.fetchOperatorWorkloadRegistry()).thenAnswer(
        (_) async => OperatorWorkloadRegistry.fromJson(
          sampleOperatorWorkloadRegistryPayload(),
        ),
      );
      when(
        () => adminRepository.fetchOperatorPanelRoute(evidenceRoute),
      ).thenAnswer(
        (_) async => sampleInvitationDeliverabilityEvidencePayload(
          invitationId: invitationId,
        ),
      );
      when(
        () => adminRepository.fetchOperatorPanelRoute(auditRoute),
      ).thenAnswer(
        (_) async => sampleInvitationDeliverabilityAuditPayload(
          invitationId: invitationId,
        ),
      );

      await _pumpOperatorsPage(
        tester,
        adminRepository: adminRepository,
        initialLocation:
            '${RoutePath.adminOperators}?workload_id=operator.invitation_deliverability&invitation_id=$invitationId',
      );
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 50));

      expect(find.textContaining(evidenceRoute), findsWidgets);
      expect(find.textContaining(auditRoute), findsWidgets);
      expect(find.text('Deliverability Evidence'), findsOneWidget);
      expect(find.text('Audit Log'), findsOneWidget);
      expect(find.text('Deliverability state'), findsOneWidget);
      expect(find.text('Lifecycle events'), findsOneWidget);
      expect(find.textContaining('demo-edae53d@example.invalid'), findsWidgets);
      expect(find.textContaining('would_mutate'), findsWidgets);
      expect(
        find.textContaining('operator_invitation_marked_undeliverable'),
        findsWidgets,
      );
      expect(
        find.textContaining('mark_active_invitation_undeliverable'),
        findsWidgets,
      );
      expect(find.widgetWithText(ElevatedButton, 'Execute'), findsNothing);
      expect(find.widgetWithText(TextButton, 'Execute'), findsNothing);

      verify(
        () => adminRepository.fetchOperatorPanelRoute(evidenceRoute),
      ).called(1);
      verify(
        () => adminRepository.fetchOperatorPanelRoute(auditRoute),
      ).called(1);
    },
  );

  testWidgets('/admin/operators shows StoreKit matrix empty state', (
    tester,
  ) async {
    const route = '/operator/storekit/apple-product-matrix';
    when(() => adminRepository.fetchOperatorWorkloadRegistry()).thenAnswer(
      (_) async => OperatorWorkloadRegistry.fromJson(
        sampleOperatorWorkloadRegistryPayload(),
      ),
    );
    when(
      () => adminRepository.fetchOperatorPanelRoute(route),
    ).thenAnswer((_) async => <String, dynamic>{});

    await _pumpOperatorsPage(
      tester,
      adminRepository: adminRepository,
      initialLocation:
          '${RoutePath.adminOperators}?workload_id=operator.storekit_matrix',
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));

    expect(
      find.textContaining('StoreKit product matrix payload is not mounted.'),
      findsWidgets,
    );
    verify(() => adminRepository.fetchOperatorPanelRoute(route)).called(1);
  });

  testWidgets('/admin/operators can select a workload by query parameter', (
    tester,
  ) async {
    when(() => adminRepository.fetchOperatorWorkloadRegistry()).thenAnswer(
      (_) async => OperatorWorkloadRegistry.fromJson(
        sampleOperatorWorkloadRegistryPayload(),
      ),
    );

    await _pumpOperatorsPage(
      tester,
      adminRepository: adminRepository,
      initialLocation:
          '${RoutePath.adminOperators}?workload_id=operator.commerce_repair',
    );

    expect(find.textContaining('Commerce Repair'), findsWidgets);
    expect(find.textContaining('service_only'), findsWidgets);
    expect(
      find.textContaining('repair services have no Phase 1 HTTP adapter'),
      findsWidgets,
    );
  });

  testWidgets(
    '/admin/operators fetches Commerce Inventory through descriptor route',
    (tester) async {
      const route = '/operator/commerce/family-offers/inventory';
      when(() => adminRepository.fetchOperatorWorkloadRegistry()).thenAnswer(
        (_) async => OperatorWorkloadRegistry.fromJson(
          sampleOperatorWorkloadRegistryPayload(),
        ),
      );
      when(() => adminRepository.fetchOperatorPanelRoute(route)).thenAnswer(
        (_) async => {
          'schema_version':
              'canonical_family_offer_commerce_inventory_projection_v1',
          'generated_at': '2026-06-25T12:00:00Z',
          'environment': 'staging',
          'total_family_count': 1,
          'eligible_family_count': 1,
          'ready_family_count': 0,
          'family_rows': [
            {
              'course_group_id': 'family-1',
              'family_name': 'Intuition',
              'inventory_status': 'missing_binding',
              'readiness_summary': {'existing_offer_count': 1},
              'stripe_summary': {'mapped_offer_count': 1},
              'binding_summary': {'active_binding_count': 0},
            },
          ],
        },
      );

      await _pumpOperatorsPage(
        tester,
        adminRepository: adminRepository,
        initialLocation:
            '${RoutePath.adminOperators}?workload_id=operator.canonical_family_offer.commerce_inventory',
      );
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 50));

      expect(find.textContaining('Commerce Inventory'), findsWidgets);
      expect(find.textContaining(route), findsWidgets);
      expect(find.textContaining('missing_binding'), findsWidgets);
      verify(() => adminRepository.fetchOperatorPanelRoute(route)).called(1);
    },
  );

  testWidgets(
    '/admin/operators fetches Canonical Offer Ratification through descriptor route',
    (tester) async {
      const route = '/operator/commerce/family-offers/ratification';
      when(() => adminRepository.fetchOperatorWorkloadRegistry()).thenAnswer(
        (_) async => OperatorWorkloadRegistry.fromJson(
          sampleOperatorWorkloadRegistryPayload(),
        ),
      );
      when(() => adminRepository.fetchOperatorPanelRoute(route)).thenAnswer(
        (_) async => {
          'schema_version': 'canonical_family_offer_ratification_projection_v1',
          'generated_at': '2026-06-25T12:00:00Z',
          'environment': 'staging',
          'policy': {
            'discount_percent': 25,
            'openai_hero_image_required': true,
            'openai_product_description_required': true,
            'learner_time_window_authority':
                'intro_completion_special_offer_eligibility',
            'binding_creation_policy': 'after_ratification_only',
            'content_generation_policy':
                'operator_approved_no_automatic_generation',
          },
          'eligible_family_count': 1,
          'ratified_family_count': 0,
          'decision_required_count': 1,
          'create_new_count': 0,
          'clone_archived_count': 0,
          'ready_count': 0,
          'family_rows': [
            {
              'course_group_id': 'family-1',
              'family_name': 'Intuition',
              'recommended_classification': 'operator_decision_required',
              'canonical_recommendation': {
                'action': 'operator_decision_required',
                'special_offer_id': null,
                'title': null,
                'recommendation_basis': [
                  'multiple_existing_candidates',
                  'human_choice_required',
                ],
                'product_policy': {'discount_percent': 25},
              },
              'missing_assets': ['operator_canonical_decision'],
              'operator_decision_required': true,
              'decision_reason': 'multiple plausible family offer candidates',
              'existing_candidates': [
                {
                  'special_offer_id': 'offer-1',
                  'title': 'Intuition',
                  'lifecycle_status': 'active',
                  'package_course_titles': ['Premium Course'],
                  'strengths': ['checkout_ready'],
                  'blockers': <String>[],
                },
              ],
            },
          ],
        },
      );

      await _pumpOperatorsPage(
        tester,
        adminRepository: adminRepository,
        initialLocation:
            '${RoutePath.adminOperators}?workload_id=operator.canonical_family_offer.ratification',
      );
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 50));

      expect(find.textContaining('Canonical Offer Ratification'), findsWidgets);
      expect(find.textContaining('Candidate Comparison'), findsWidgets);
      expect(find.textContaining('Canonical Recommendation'), findsWidgets);
      expect(find.textContaining(route), findsWidgets);
      expect(find.textContaining('operator_decision_required'), findsWidgets);
      verify(() => adminRepository.fetchOperatorPanelRoute(route)).called(1);
    },
  );

  testWidgets(
    '/admin/operators fetches Canonical Family Offer Preparation Plan through descriptor route',
    (tester) async {
      const route = '/operator/commerce/family-offers/preparation-plan';
      when(() => adminRepository.fetchOperatorWorkloadRegistry()).thenAnswer(
        (_) async => OperatorWorkloadRegistry.fromJson(
          sampleOperatorWorkloadRegistryPayload(),
        ),
      );
      when(() => adminRepository.fetchOperatorPanelRoute(route)).thenAnswer(
        (_) async => {
          'schema_version':
              'canonical_family_offer_preparation_plan_projection_v1',
          'authority_note': 'dry_run_operator_plan_no_execution',
          'generated_at': '2026-06-25T12:00:00Z',
          'environment': 'staging',
          'plan_state': 'ready_for_execute_review',
          'policy': {
            'discount_percent': 25,
            'openai_hero_image_required': true,
            'openai_product_description_required': true,
            'learner_time_window_authority':
                'intro_completion_special_offer_eligibility',
            'binding_creation_policy': 'after_ratification_only',
            'content_generation_policy':
                'operator_approved_no_automatic_generation',
          },
          'eligible_family_count': 1,
          'planned_family_count': 1,
          'blocked_family_count': 0,
          'total_action_count': 2,
          'mutation_free': true,
          'execute_supported': true,
          'allowed_actions': [
            'CREATE_SPECIAL_OFFER',
            'GENERATE_OPENAI_IMAGE',
            'CREATE_BINDING',
          ],
          'family_plans': [
            {
              'course_group_id': 'family-1',
              'family_name': 'Manifestera',
              'inventory_status': 'missing_offer',
              'ratification_classification': 'create_new',
              'plan_status': 'ready_for_runtime_after_execute',
              'ready_for_runtime': false,
              'required_actions': [
                {
                  'action_id': 'family-1:01:create_special_offer',
                  'action_type': 'CREATE_SPECIAL_OFFER',
                  'sequence': 1,
                  'reason':
                      'no existing canonical family offer candidate exists',
                  'authority_owner': 'commerce_operator',
                  'dependencies': <String>[],
                  'expected_result': 'canonical offer exists',
                  'mutation_scope': 'app.special_offers',
                },
                {
                  'action_id': 'family-1:02:create_binding',
                  'action_type': 'CREATE_BINDING',
                  'sequence': 2,
                  'reason': 'family offer runtime requires binding',
                  'authority_owner': 'premium_offer_family_binding_operator',
                  'dependencies': ['family-1:01:create_special_offer'],
                  'expected_result': 'binding targets canonical offer',
                  'mutation_scope': 'app.premium_offer_family_bindings',
                },
              ],
              'dependency_graph': {
                'nodes': [
                  'family-1:01:create_special_offer',
                  'family-1:02:create_binding',
                ],
                'edges': [
                  {
                    'from_action_id': 'family-1:01:create_special_offer',
                    'to_action_id': 'family-1:02:create_binding',
                    'reason': 'dependency must complete before this action',
                  },
                ],
                'ready_for_runtime_depends_on': ['family-1:02:create_binding'],
                'final_state': 'READY_FOR_RUNTIME',
              },
            },
          ],
        },
      );

      await _pumpOperatorsPage(
        tester,
        adminRepository: adminRepository,
        initialLocation:
            '${RoutePath.adminOperators}?workload_id=operator.canonical_family_offer.preparation_plan',
      );
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 50));

      expect(
        find.textContaining('Canonical Family Offer Preparation Plan'),
        findsWidgets,
      );
      expect(find.textContaining('Preparation Plan'), findsWidgets);
      expect(find.textContaining('Dependency Graph'), findsWidgets);
      expect(find.textContaining('Required Actions'), findsWidgets);
      expect(find.textContaining('Dry Run'), findsWidgets);
      expect(find.textContaining(route), findsWidgets);
      expect(find.textContaining('CREATE_SPECIAL_OFFER'), findsWidgets);
      expect(find.textContaining('READY_FOR_RUNTIME'), findsWidgets);
      verify(() => adminRepository.fetchOperatorPanelRoute(route)).called(1);
    },
  );

  testWidgets(
    '/admin/operators renders fake workload panels in descriptor order',
    (tester) async {
      when(() => adminRepository.fetchOperatorWorkloadRegistry()).thenAnswer(
        (_) async => OperatorWorkloadRegistry.fromJson(
          _fakeWorkloadPayload(includeNonGetPanel: true),
        ),
      );

      await _pumpOperatorsPage(
        tester,
        adminRepository: adminRepository,
        initialLocation:
            '${RoutePath.adminOperators}?workload_id=operator.fake',
      );

      expect(find.textContaining('Fake Operator'), findsWidgets);
      expect(find.text('Zero Fake Panel'), findsOneWidget);
      expect(find.text('First Fake Panel'), findsOneWidget);
      expect(
        tester.getTopLeft(find.text('Zero Fake Panel')).dy,
        lessThan(tester.getTopLeft(find.text('First Fake Panel')).dy),
      );
      expect(find.textContaining('Fake user context missing.'), findsWidgets);
      expect(
        find.textContaining('non-GET data source is reference-only'),
        findsWidgets,
      );
      expect(find.textContaining('data_source.method'), findsWidgets);
      expect(find.textContaining('POST'), findsWidgets);
      verifyNever(() => adminRepository.fetchOperatorPanelRoute(any()));
    },
  );

  testWidgets(
    '/admin/operators renders fake descriptor GET payload without operator branching',
    (tester) async {
      const userId = 'fake-user-1';
      const route = '/operator/fake/$userId';
      when(() => adminRepository.fetchOperatorWorkloadRegistry()).thenAnswer(
        (_) async => OperatorWorkloadRegistry.fromJson(_fakeWorkloadPayload()),
      );
      when(() => adminRepository.fetchOperatorPanelRoute(route)).thenAnswer(
        (_) async => {
          'fake_status': 'mounted_by_descriptor',
          'steps': ['collect', 'render'],
        },
      );

      await _pumpOperatorsPage(
        tester,
        adminRepository: adminRepository,
        initialLocation:
            '${RoutePath.adminOperators}?workload_id=operator.fake&user_id=$userId',
      );
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 50));

      expect(find.textContaining(route), findsWidgets);
      expect(find.textContaining('mounted_by_descriptor'), findsWidgets);
      expect(find.textContaining('collect, render'), findsWidgets);
      verify(() => adminRepository.fetchOperatorPanelRoute(route)).called(1);
    },
  );

  testWidgets('/admin/operators capability flags disable gated panels', (
    tester,
  ) async {
    when(() => adminRepository.fetchOperatorWorkloadRegistry()).thenAnswer(
      (_) async => OperatorWorkloadRegistry.fromJson(
        _fakeWorkloadPayload(evidenceSupported: false),
      ),
    );

    await _pumpOperatorsPage(
      tester,
      adminRepository: adminRepository,
      initialLocation: '${RoutePath.adminOperators}?workload_id=operator.fake',
    );

    expect(
      find.textContaining('missing required capabilities: evidence_supported'),
      findsWidgets,
    );
    verifyNever(() => adminRepository.fetchOperatorPanelRoute(any()));
  });
}

Future<void> _pumpOperatorsPage(
  WidgetTester tester, {
  required AdminRepository adminRepository,
  required String initialLocation,
}) async {
  tester.view.physicalSize = const Size(1440, 1080);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(() {
    tester.view.resetPhysicalSize();
    tester.view.resetDevicePixelRatio();
  });

  final router = GoRouter(
    initialLocation: initialLocation,
    routes: [
      GoRoute(
        path: RoutePath.adminOperators,
        builder: (context, state) => const AdminOperatorsPage(),
      ),
    ],
  );
  addTearDown(router.dispose);

  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        ...adminShellTestOverrides(),
        adminRepositoryProvider.overrideWithValue(adminRepository),
      ],
      child: MaterialApp.router(routerConfig: router),
    ),
  );

  await tester.pump();
  await tester.pump(const Duration(milliseconds: 50));
}

Map<String, dynamic> _fakeWorkloadPayload({
  bool includeNonGetPanel = false,
  bool evidenceSupported = true,
}) {
  final payload =
      json.decode(json.encode(sampleOperatorWorkloadRegistryPayload()))
          as Map<String, dynamic>;
  final workloads = payload['workloads'] as List<dynamic>;
  workloads.add({
    'workload_id': 'operator.fake',
    'operator_id': 'fake',
    'label': 'Fake Operator',
    'domain': 'fake_domain',
    'risk_class': 'low',
    'status': 'ready',
    'supported_modes': ['evidence'],
    'authority_owner': 'fake_service',
    'backing_route': null,
    'dry_run_supported': false,
    'execute_supported': false,
    'evidence_supported': evidenceSupported,
    'audit_supported': false,
    'ownership_reference': {
      'projection_key': 'operator.fake',
      'owner': 'fake_service',
      'reference_kind': 'function',
      'module_path': 'backend.app.services.fake',
      'symbol': 'inspect_fake',
      'route_path': null,
      'lookup': <String, String?>{},
      'authority_note': 'reference_only',
      'unresolved_reason': null,
      'suggested_next_tool': 'fake_service.inspect_fake',
    },
  });
  final panelRegistry = payload['panel_registry'] as Map<String, dynamic>;
  final panels = panelRegistry['panels'] as List<dynamic>;
  panels.addAll([
    _fakePanel(
      panelId: 'operator.fake.first',
      panelType: 'external_reference',
      label: 'First Fake Panel',
      displayOrder: 5,
      dataSource: {'kind': 'external_reference'},
    ),
    _fakePanel(
      panelId: 'operator.fake.zero',
      panelType: 'summary',
      label: 'Zero Fake Panel',
      displayOrder: 1,
      dataSource: {'kind': 'workload_descriptor'},
    ),
    _fakePanel(
      panelId: 'operator.fake.missing_params',
      panelType: 'lifecycle',
      label: 'Missing Params Panel',
      displayOrder: 15,
      requiredModes: ['evidence'],
      requiredCapabilities: ['evidence_supported'],
      dataSource: {
        'kind': 'route',
        'method': 'GET',
        'route_template': '/operator/fake/{user_id}',
        'required_params': ['user_id'],
        'response_contract': 'fake_projection_v1',
      },
      renderSchema: {
        'sections': [
          {
            'label': 'Fake lifecycle',
            'fields': ['fake_status', 'steps'],
          },
        ],
      },
      emptyState: 'Fake user context missing.',
    ),
  ]);
  if (includeNonGetPanel) {
    panels.add(
      _fakePanel(
        panelId: 'operator.fake.non_get',
        panelType: 'dry_run',
        label: 'Reference Only POST Panel',
        displayOrder: 20,
        visibilityPolicy: 'disabled_reference_only',
        dataSource: {
          'kind': 'route',
          'method': 'POST',
          'route_template': '/operator/fake/dry-run',
          'required_params': <String>[],
          'response_contract': 'fake_dry_run_v1',
        },
        disabledReason: 'Dry run POST stays reference-only.',
      ),
    );
  }
  return payload;
}

Map<String, dynamic> _fakePanel({
  required String panelId,
  required String panelType,
  required String label,
  required int displayOrder,
  required Map<String, dynamic> dataSource,
  List<String> requiredModes = const <String>[],
  List<String> requiredCapabilities = const <String>[],
  String visibilityPolicy = 'show',
  String emptyState = 'Fake panel is not mounted.',
  String? disabledReason,
  Map<String, dynamic>? renderSchema,
}) {
  return {
    'panel_id': panelId,
    'supported_workload_ids': ['operator.fake'],
    'panel_type': panelType,
    'label': label,
    'display_order': displayOrder,
    'required_modes': requiredModes,
    'required_capabilities': requiredCapabilities,
    'visibility_policy': visibilityPolicy,
    'data_source': dataSource,
    'evidence_route': null,
    'render_schema':
        renderSchema ??
        {
          'fields': ['workload_id', 'label', 'status'],
        },
    'authority_note': 'operator_panel_descriptor_only_no_execution',
    'redaction_policy': 'operator_safe_redacted',
    'empty_state': emptyState,
    'disabled_reason': disabledReason,
  };
}
