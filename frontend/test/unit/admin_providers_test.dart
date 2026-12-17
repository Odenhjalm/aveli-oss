import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mocktail/mocktail.dart';

import 'package:aveli/features/admin/application/admin_observatorium_provider.dart';
import 'package:aveli/features/admin/data/canonical_admin_view.dart';
import 'package:aveli/features/admin/data/operator_workload_registry.dart';
import 'package:aveli/features/community/application/community_providers.dart';
import 'package:aveli/features/community/data/admin_repository.dart';
import '../helpers/admin_test_fixtures.dart';

class _MockAdminRepository extends Mock implements AdminRepository {}

void main() {
  late _MockAdminRepository adminRepository;

  setUp(() {
    adminRepository = _MockAdminRepository();
  });

  test(
    'adminSettingsProvider parses canonical metrics and priorities',
    () async {
      when(
        () => adminRepository.fetchSettings(),
      ).thenAnswer((_) async => sampleAdminSettingsPayload());

      final container = ProviderContainer(
        overrides: [adminRepositoryProvider.overrideWithValue(adminRepository)],
      );
      addTearDown(container.dispose);

      final state = await container.read(adminSettingsProvider.future);

      expect(state.metrics.totalUsers, 42);
      expect(state.metrics.paidOrders30d, 8);
      expect(state.priorities, hasLength(2));
      expect(state.priorities.first.displayName, 'Aveli Teacher');
      expect(state.priorities.first.priority, 1);
    },
  );

  test(
    'CanonicalAdminView model preserves registry and projection metadata',
    () async {
      final view = CanonicalAdminView.fromJson(
        sampleCanonicalAdminViewPayload(flowId: 'flow-model'),
      );

      expect(view.schemaVersion, 'canonical_admin_view_v1');
      expect(view.authorityNote, 'observability_projection_not_domain_truth');
      expect(
        view.registry.schemaVersion,
        'canonical_observability_registry_v1',
      );
      expect(
        view.registry.flowExplanationProjectionRef.routePath,
        '/flow/flow-model/explain',
      );
      expect(
        view.projectionReferences.counterfactualRef.owner,
        'counterfactual_execution',
      );
      expect(
        view.projectionReferences.counterfactualRef.unresolvedReason,
        'requires an explicit CounterfactualScenario',
      );
      expect(
        view.projectionReferences.mediaRef.suggestedNextTool,
        'MCP media_control_plane.validate_runtime_projection',
      );
      expect(view.projectionReferences.mediaRef.lookup['lesson_id'], isNull);
      expect(view.policySurface.policyStatus, 'WARN');
      expect(
        view.policySurface.violations.first['rule_id'],
        'missing_router_decision_chain',
      );
      expect(
        view.policySurface.recommendation,
        'Resolve policy violations before App Review submission.',
      );
      expect(view.replaySurface.orderedStageNames, [
        'RECEIVED',
        'VALIDATION_RESULT',
      ]);
      expect(
        view.explanationSurface.appleStageTimeline.first['stage'],
        'VALIDATION_RESULT',
      );
      expect(view.domainSurface.userDomain.resolved, isTrue);
      expect(view.domainSurface.mediaDomain.resolved, isFalse);
      expect(
        view.domainSurface.mediaDomain.unresolvedReason,
        'flow replay does not expose media_id or lesson_id',
      );
    },
  );

  test(
    'adminObservatoriumProvider calls only canonical observatory repository API',
    () async {
      when(
        () => adminRepository.fetchCanonicalObservatory('flow-test'),
      ).thenAnswer(
        (_) async => CanonicalAdminView.fromJson(
          sampleCanonicalAdminViewPayload(flowId: 'flow-test'),
        ),
      );

      final container = ProviderContainer(
        overrides: [adminRepositoryProvider.overrideWithValue(adminRepository)],
      );
      addTearDown(container.dispose);

      final view = await container.read(
        adminObservatoriumProvider('flow-test').future,
      );

      expect(view.identity.flowId, 'flow-test');
      verify(
        () => adminRepository.fetchCanonicalObservatory('flow-test'),
      ).called(1);
      verifyNever(() => adminRepository.fetchSettings());
    },
  );

  test(
    'OperatorWorkloadRegistry model preserves workload ownership metadata',
    () async {
      final registry = OperatorWorkloadRegistry.fromJson(
        sampleOperatorWorkloadRegistryPayload(),
      );

      expect(registry.schemaVersion, 'operator_workload_registry_v1');
      expect(registry.authorityNote, 'workload_registry_only_no_execution');
      expect(registry.workloads, hasLength(8));
      expect(
        registry.panelRegistry.schemaVersion,
        'operator_panel_registry_v1',
      );
      expect(
        registry.panelRegistry.panels.map((panel) => panel.panelId),
        containsAll(<String>[
          'operator.summary',
          'operator.capability',
          'operator.evidence',
          'operator.account_deletion.lifecycle',
          'operator.invitation_deliverability.evidence',
          'operator.invitation_deliverability.audit_log',
          'operator.storekit_matrix.apple_product_matrix',
          'operator.canonical_family_offer.commerce_inventory',
          'operator.canonical_family_offer.ratification.candidate_comparison',
          'operator.canonical_family_offer.ratification.canonical_recommendation',
          'operator.canonical_family_offer.preparation_plan.plan',
          'operator.canonical_family_offer.preparation_plan.dependency_graph',
          'operator.canonical_family_offer.preparation_plan.required_actions',
          'operator.canonical_family_offer.preparation_plan.dry_run',
        ]),
      );
      expect(
        registry.panelRegistry
            .panelsFor('operator.account_deletion')
            .map((panel) => panel.panelId)
            .toList(),
        <String>[
          'operator.summary',
          'operator.capability',
          'operator.evidence',
          'operator.account_deletion.lifecycle',
        ],
      );
      expect(
        registry.workloadById('operator.account_deletion')?.executeSupported,
        isTrue,
      );
      expect(
        registry.panelRegistry
            .panelsFor('operator.storekit_matrix')
            .map((panel) => panel.panelId)
            .toList(),
        <String>[
          'operator.summary',
          'operator.capability',
          'operator.evidence',
          'operator.storekit_matrix.apple_product_matrix',
        ],
      );
      expect(
        registry.workloadById('operator.storekit_matrix')?.executeSupported,
        isFalse,
      );
      expect(
        registry.panelRegistry
            .panelsFor('operator.canonical_family_offer.commerce_inventory')
            .map((panel) => panel.panelId)
            .toList(),
        <String>[
          'operator.summary',
          'operator.capability',
          'operator.evidence',
          'operator.canonical_family_offer.commerce_inventory',
        ],
      );
      expect(
        registry
            .workloadById('operator.canonical_family_offer.commerce_inventory')
            ?.executeSupported,
        isFalse,
      );
      expect(
        registry.panelRegistry
            .panelsFor('operator.canonical_family_offer.ratification')
            .map((panel) => panel.panelId)
            .toList(),
        <String>[
          'operator.summary',
          'operator.capability',
          'operator.evidence',
          'operator.canonical_family_offer.ratification.candidate_comparison',
          'operator.canonical_family_offer.ratification.canonical_recommendation',
        ],
      );
      expect(
        registry
            .workloadById('operator.canonical_family_offer.ratification')
            ?.executeSupported,
        isFalse,
      );
      expect(
        registry.panelRegistry
            .panelsFor('operator.canonical_family_offer.preparation_plan')
            .map((panel) => panel.panelId)
            .toList(),
        <String>[
          'operator.summary',
          'operator.capability',
          'operator.evidence',
          'operator.canonical_family_offer.preparation_plan.plan',
          'operator.canonical_family_offer.preparation_plan.dependency_graph',
          'operator.canonical_family_offer.preparation_plan.required_actions',
          'operator.canonical_family_offer.preparation_plan.dry_run',
        ],
      );
      expect(
        registry
            .workloadById('operator.canonical_family_offer.preparation_plan')
            ?.dryRunSupported,
        isTrue,
      );
      expect(
        registry
            .workloadById('operator.canonical_family_offer.preparation_plan')
            ?.executeSupported,
        isTrue,
      );
      expect(
        registry.panelRegistry
            .panelsFor('operator.invitation_deliverability')
            .map((panel) => panel.panelId)
            .toList(),
        <String>[
          'operator.summary',
          'operator.capability',
          'operator.evidence',
          'operator.invitation_deliverability.evidence',
          'operator.invitation_deliverability.audit_log',
        ],
      );
      expect(
        registry
            .workloadById('operator.invitation_deliverability')
            ?.executeSupported,
        isFalse,
      );
      expect(
        registry
            .workloadById('operator.commerce_repair')
            ?.ownershipReference
            .referenceKind,
        'function',
      );
    },
  );

  test(
    'operatorWorkloadRegistryProvider calls only operator workload API',
    () async {
      when(() => adminRepository.fetchOperatorWorkloadRegistry()).thenAnswer(
        (_) async => OperatorWorkloadRegistry.fromJson(
          sampleOperatorWorkloadRegistryPayload(),
        ),
      );

      final container = ProviderContainer(
        overrides: [adminRepositoryProvider.overrideWithValue(adminRepository)],
      );
      addTearDown(container.dispose);

      final registry = await container.read(
        operatorWorkloadRegistryProvider.future,
      );

      expect(registry.workloads.first.workloadId, 'operator.account_deletion');
      verify(() => adminRepository.fetchOperatorWorkloadRegistry()).called(1);
      verifyNever(() => adminRepository.fetchSettings());
      verifyNever(() => adminRepository.fetchCanonicalObservatory(any()));
    },
  );

  test(
    'operatorPanelRouteProvider calls only descriptor route repository API',
    () async {
      const route =
          '/operator/tmp/demo';
      when(() => adminRepository.fetchOperatorPanelRoute(route)).thenAnswer(
        (_) async => sampleAccountDeletionLifecycleProjectionPayload(),
      );

      final container = ProviderContainer(
        overrides: [adminRepositoryProvider.overrideWithValue(adminRepository)],
      );
      addTearDown(container.dispose);

      final payload = await container.read(
        operatorPanelRouteProvider(route).future,
      );

      expect(payload['status'], 'completed');
      verify(() => adminRepository.fetchOperatorPanelRoute(route)).called(1);
      verifyNever(() => adminRepository.fetchSettings());
      verifyNever(() => adminRepository.fetchOperatorWorkloadRegistry());
      verifyNever(() => adminRepository.fetchCanonicalObservatory(any()));
    },
  );
}
