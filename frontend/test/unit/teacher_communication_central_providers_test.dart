import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/communication_central/application/teacher_communication_central_providers.dart';
import 'package:aveli/features/communication_central/data/teacher_communication_central_models.dart';
import 'package:aveli/features/teacher_operations/application/teacher_operations_providers.dart';
import 'package:aveli/features/teacher_operations/data/teacher_operations_models.dart';

import '../helpers/teacher_operations_fixtures.dart';

void main() {
  test(
    'workspace registry has one owner and unique independent workspaces',
    () {
      final ids = tccuiWorkspaceRegistry
          .map((workspace) => workspace.id)
          .toList();
      final phases = tccuiWorkspaceRegistry
          .map((workspace) => workspace.phase)
          .toSet();

      expect(ids.toSet(), hasLength(ids.length));
      expect(tccuiWorkspaceRegistry, hasLength(11));
      expect(
        ids,
        containsAll(const <TccuiWorkspaceId>[
          TccuiWorkspaceId.overview,
          TccuiWorkspaceId.relationships,
          TccuiWorkspaceId.journeys,
          TccuiWorkspaceId.compose,
          TccuiWorkspaceId.campaigns,
          TccuiWorkspaceId.automations,
          TccuiWorkspaceId.offers,
          TccuiWorkspaceId.scheduling,
          TccuiWorkspaceId.history,
          TccuiWorkspaceId.health,
          TccuiWorkspaceId.settings,
        ]),
      );
      expect(ids, isNot(contains(TccuiWorkspaceId.delivery)));
      expect(ids, isNot(contains(TccuiWorkspaceId.insights)));
      expect(
        tccuiWorkspaceRegistry.every(
          (workspace) => workspace.ownsOnlyPresentation,
        ),
        isTrue,
      );
      expect(
        phases,
        containsAll(List.generate(11, (index) => 'TCCUI.${index + 3}')),
      );
      expect(
        tccuiWorkspaceRegistry.any(
          (workspace) => workspace.owner != 'Teacher Communication Central UI',
        ),
        isFalse,
      );
    },
  );

  test(
    'block b workspaces hydrate locally without teacher operations',
    () async {
      final pending = Completer<TeacherOperationsProjection>();
      final container = ProviderContainer(
        overrides: [
          teacherOperationsProvider.overrideWith((ref) => pending.future),
        ],
      );
      addTearDown(container.dispose);

      for (final workspace in tccuiAdoptedWorkspaceSpecs.keys) {
        final model = await container.read(
          teacherCommunicationAdoptedWorkspaceProvider(workspace).future,
        );

        expect(model.workspace, workspace);
        expect(model.sourceAuthority, isNot('teacher_operations_projection'));
        expect(model.state.authority, model.sourceAuthority);
        expect(model.state.kind, TccuiProjectionStateKind.available);
        expect(
          model.evidence.every(
            (item) => item.sourceAuthority != 'teacher_operations_projection',
          ),
          isTrue,
        );

        final expectedSummary =
            tccuiAdoptedWorkspaceSpecs[workspace]!.summaryId;
        if (expectedSummary == null) {
          expect(model.producedSummaries, isEmpty);
        } else {
          expect(model.producedSummaries, hasLength(1));
          expect(model.producedSummary!.id, expectedSummary.key);
          expect(
            model.producedSummary!.consumedBy(TccuiWorkspaceId.overview),
            isTrue,
          );
          expect(model.producedSummary!.owner, isNot('Overview'));
        }
      }
    },
  );

  test('non-workspace concepts are placed without workspace duplication', () {
    final placementsByName = {
      for (final placement in tccuiNonWorkspaceConceptPlacements)
        placement.name: placement,
    };
    final activeIds = tccuiWorkspaceRegistry
        .map((workspace) => workspace.id)
        .toSet();

    expect(placementsByName.keys.toSet(), {
      'Audiences',
      'Templates',
      'Delivery',
      'Follow-Up And Recovery',
      'Preferences',
      'Policies',
    });
    expect(activeIds, isNot(contains(TccuiWorkspaceId.delivery)));
    expect(placementsByName['Delivery']!.classification, 'Evidence Surface');
    expect(
      placementsByName['Preferences']!.parentWorkspace,
      TccuiWorkspaceId.settings,
    );
    expect(
      placementsByName['Policies']!.parentWorkspace,
      TccuiWorkspaceId.settings,
    );
  });

  test('view model returns startup shell without teacher operations', () {
    final pending = Completer<TeacherOperationsProjection>();
    final container = ProviderContainer(
      overrides: [
        teacherOperationsProvider.overrideWith((ref) => pending.future),
      ],
    );
    addTearDown(container.dispose);

    final model = container
        .read(teacherCommunicationCentralViewModelProvider)
        .requireValue;

    expect(model.sourceAuthority, 'teacher_communication_orchestrator');
    expect(model.projectionVersion, 'teacher_communication_startup_shell_v1');
    expect(model.learnerCount, 0);
    expect(model.attentionCount, 0);
    expect(
      model.stateFor(TccuiWorkspaceId.overview).authority,
      'workspace_summary_authority_contract',
    );
    expect(
      model.stateFor(TccuiWorkspaceId.relationships).kind,
      TccuiProjectionStateKind.uncertain,
    );
  });

  test(
    'overview workspace hydrates canonical summaries without teacher operations',
    () async {
      final pending = Completer<TeacherOperationsProjection>();
      final container = ProviderContainer(
        overrides: [
          teacherOperationsProvider.overrideWith((ref) => pending.future),
        ],
      );
      addTearDown(container.dispose);

      final overview = await container.read(
        teacherCommunicationOverviewWorkspaceProvider.future,
      );

      expect(overview.sourceAuthority, 'workspace_summary_authority_contract');
      expect(
        overview.projectionVersion,
        'canonical_workspace_summary_layer_v1',
      );
      expect(overview.state.authority, 'workspace_summary_authority_contract');
      expect(overview.summaries, hasLength(6));
      expect(
        overview.summaries.map((summary) => summary.label),
        containsAll(const [
          'Relationship Summary',
          'Journey Summary',
          'Communication Health Summary',
          'History Summary',
          'Scheduling Summary',
          'Offer Summary',
        ]),
      );
      expect(
        overview.summaries.every(
          (summary) => summary.freshness == TccuiSummaryFreshness.unknown,
        ),
        isTrue,
      );
      expect(
        overview.summaries.every(
          (summary) =>
              summary.owner != 'Overview' &&
              summary.owner != 'Teacher Communication Central UI',
        ),
        isTrue,
      );
    },
  );

  test('summary layer preserves deterministic owners and absence', () {
    final layer = TccuiWorkspaceSummaryLayer.canonical;
    final summaries = layer.summariesFor(TccuiWorkspaceId.overview);

    expect(layer.sourceAuthority, 'workspace_summary_authority_contract');
    expect(layer.projectionVersion, 'canonical_workspace_summary_layer_v1');
    expect(summaries, hasLength(6));
    expect(summaries.map((summary) => summary.id).toSet(), hasLength(6));
    expect(
      summaries.map((summary) => summary.owner),
      containsAll(const [
        'Relationships',
        'Journeys',
        'Communication Health',
        'History',
        'Scheduling',
        'Offers',
      ]),
    );
    expect(
      summaries.every(
        (summary) =>
            summary.representedAuthority.endsWith('_summary_authority') &&
            summary.upstreamTruthAuthority.isNotEmpty,
      ),
      isTrue,
    );

    final absentLayer = TccuiWorkspaceSummaryLayer(
      sourceAuthority: 'workspace_summary_authority_contract',
      projectionVersion: 'canonical_workspace_summary_layer_absent',
      summaries: [
        summaries.first.copyWith(freshness: TccuiSummaryFreshness.absent),
      ],
    );
    final overview = TccuiOverviewWorkspaceModel.fromSummaryLayer(absentLayer);

    expect(overview.state.kind, TccuiProjectionStateKind.stale);
    expect(overview.summaries.single.freshness, TccuiSummaryFreshness.absent);
    expect(overview.summaries.single.isAbsent, isTrue);
  });

  test('summary layer consumes owner-produced summaries', () {
    final layer = TccuiWorkspaceSummaryLayer.canonical;
    final producedSummaries = <TccuiWorkspaceSummaryView>[
      for (final workspace in const <TccuiWorkspaceId>[
        TccuiWorkspaceId.relationships,
        TccuiWorkspaceId.journeys,
        TccuiWorkspaceId.offers,
        TccuiWorkspaceId.scheduling,
        TccuiWorkspaceId.history,
      ])
        TccuiAdoptedWorkspaceModel.canonical(workspace).producedSummary!,
      TccuiCommunicationHealthWorkspaceModel.canonical.producedSummary,
    ];

    for (final producedSummary in producedSummaries) {
      final layerSummary = layer.summaries.singleWhere(
        (summary) => summary.id == producedSummary.id,
      );
      expect(layerSummary.owner, producedSummary.owner);
      expect(
        layerSummary.representedAuthority,
        producedSummary.representedAuthority,
      );
      expect(
        layerSummary.upstreamTruthAuthority,
        producedSummary.upstreamTruthAuthority,
      );
      expect(layerSummary.freshness, producedSummary.freshness);
      expect(layerSummary.consumers, producedSummary.consumers);
    }
  });

  test('summary consumers do not receive ownership transfer', () {
    final summary = TccuiWorkspaceSummaryLayer.canonical.summaries.first
        .copyWith(
          consumers: const <TccuiWorkspaceId>[
            TccuiWorkspaceId.overview,
            TccuiWorkspaceId.relationships,
          ],
        );

    expect(summary.owner, 'Relationships');
    expect(summary.consumedBy(TccuiWorkspaceId.overview), isTrue);
    expect(summary.consumedBy(TccuiWorkspaceId.relationships), isTrue);
    expect(summary.consumedBy(TccuiWorkspaceId.journeys), isFalse);
  });

  test(
    'communication health hydrates locally and produces one Summary',
    () async {
      final pending = Completer<TeacherOperationsProjection>();
      final container = ProviderContainer(
        overrides: [
          teacherOperationsProvider.overrideWith((ref) => pending.future),
        ],
      );
      addTearDown(container.dispose);

      final health = await container.read(
        teacherCommunicationHealthWorkspaceProvider.future,
      );

      expect(health.sourceAuthority, 'communication_health_summary_authority');
      expect(
        health.projectionVersion,
        'communication_health_workspace_summary_v1',
      );
      expect(health.state.authority, 'communication_health_summary_authority');
      expect(health.producedSummaries, hasLength(1));
      expect(health.producedSummary.label, 'Communication Health Summary');
      expect(health.producedSummary.owner, 'Communication Health');
      expect(
        health.producedSummary.representedAuthority,
        'communication_health_summary_authority',
      );
      expect(
        health.producedSummary.upstreamTruthAuthority,
        'communication_health_authority',
      );
      expect(
        health.producedSummary.consumedBy(TccuiWorkspaceId.overview),
        isTrue,
      );
      expect(
        health.producedSummary.consumedBy(TccuiWorkspaceId.health),
        isFalse,
      );
    },
  );

  test('communication health supports local absence and degradation', () {
    final absentHealth = TccuiCommunicationHealthWorkspaceModel.fromFreshness(
      freshness: TccuiSummaryFreshness.absent,
      evidence: const <TccuiHealthEvidenceView>[],
    );

    expect(absentHealth.state.kind, TccuiProjectionStateKind.stale);
    expect(absentHealth.producedSummaries, hasLength(1));
    expect(
      absentHealth.producedSummary.freshness,
      TccuiSummaryFreshness.absent,
    );
    expect(absentHealth.evidence, isEmpty);
    expect(absentHealth.degradedEvidenceCount, 0);
  });

  test('overview consumes the Communication Health produced Summary', () {
    final producedSummary =
        TccuiCommunicationHealthWorkspaceModel.canonical.producedSummary;
    final overview = TccuiOverviewWorkspaceModel.canonical;
    final consumedSummary = overview.summaries.singleWhere(
      (summary) => summary.id == producedSummary.id,
    );

    expect(consumedSummary.owner, 'Communication Health');
    expect(
      consumedSummary.representedAuthority,
      producedSummary.representedAuthority,
    );
    expect(
      consumedSummary.upstreamTruthAuthority,
      producedSummary.upstreamTruthAuthority,
    );
    expect(consumedSummary.consumedBy(TccuiWorkspaceId.overview), isTrue);
  });

  test('overview workspace model supports stale and empty local states', () {
    const staleOverview = TccuiOverviewWorkspaceModel(
      sourceAuthority: 'workspace_summary_authority_contract',
      projectionVersion: 'canonical_workspace_summary_layer_stale',
      state: TccuiProjectionState(
        kind: TccuiProjectionStateKind.stale,
        authority: 'workspace_summary_authority_contract',
        description: 'Stale Overview Summary representation.',
      ),
      summaries: <TccuiWorkspaceSummaryView>[
        TccuiWorkspaceSummaryView(
          id: 'relationship_summary',
          label: 'Relationship Summary',
          owner: 'Relationships',
          representedAuthority: 'relationship_summary_authority',
          upstreamTruthAuthority: 'relationship_operational_authority',
          purpose: 'Orienterar kring relationer utan att aga relationsdetalj.',
          freshness: TccuiSummaryFreshness.stale,
          consumers: <TccuiWorkspaceId>[TccuiWorkspaceId.overview],
        ),
      ],
    );
    const emptyOverview = TccuiOverviewWorkspaceModel(
      sourceAuthority: 'workspace_summary_authority_contract',
      projectionVersion: 'canonical_workspace_summary_layer_empty',
      state: TccuiProjectionState.overviewSummaryAvailable,
      summaries: <TccuiWorkspaceSummaryView>[],
    );

    expect(staleOverview.state.kind, TccuiProjectionStateKind.stale);
    expect(
      staleOverview.summaries.single.freshness,
      TccuiSummaryFreshness.stale,
    );
    expect(emptyOverview.summaries, isEmpty);
  });

  test(
    'operations hydration model consumes teacher operations without creating CP truth',
    () {
      final projection = TeacherOperationsProjection.fromJson(
        sampleTeacherOperationsPayload(),
      );
      final model = TeacherCommunicationCentralViewModel.fromTeacherOperations(
        projection: projection,
        runtime: const TccuiRuntimeState.initial(),
        registry: tccuiWorkspaceRegistry,
      );

      expect(model.sourceAuthority, 'teacher_operations_projection');
      expect(model.learnerCount, 1);
      expect(model.attentionCount, 3);
      expect(
        model.stateFor(TccuiWorkspaceId.overview).authority,
        'workspace_summary_authority_contract',
      );
      expect(
        model.stateFor(TccuiWorkspaceId.relationships).authority,
        'source_projection_authority',
      );
      expect(
        model.stateFor(TccuiWorkspaceId.compose).kind,
        TccuiProjectionStateKind.blocked,
      );
      expect(
        model.stateFor(TccuiWorkspaceId.campaigns).kind,
        TccuiProjectionStateKind.unavailable,
      );
    },
  );

  test('runtime keeps operational context across workspace changes', () {
    final container = ProviderContainer(
      overrides: [
        teacherOperationsProvider.overrideWith(
          (ref) async => TeacherOperationsProjection.fromJson(
            sampleTeacherOperationsPayload(),
          ),
        ),
      ],
    );
    addTearDown(container.dispose);
    final controller = container.read(
      teacherCommunicationCentralControllerProvider.notifier,
    );

    controller.selectWorkspace(TccuiWorkspaceId.relationships);
    controller.setContext(
      const TccuiOperationalContext(
        learnerId: 'learner-1',
        learnerName: 'Alex',
        courseId: 'course-1',
        courseTitle: 'Grounding',
      ),
    );
    controller.selectWorkspace(TccuiWorkspaceId.compose);

    final state = container.read(teacherCommunicationCentralControllerProvider);
    expect(state.activeWorkspace, TccuiWorkspaceId.compose);
    expect(state.context.summary, 'Alex - Grounding');
    expect(state.visitedWorkspaces, contains(TccuiWorkspaceId.relationships));
    expect(state.visitedWorkspaces, contains(TccuiWorkspaceId.compose));
  });

  test('runtime command gateway revalidates authority only', () {
    const gateway = TccuiRuntimeCommandGateway.canonical;

    final accepted = gateway.revalidateCommand(
      workspace: TccuiWorkspaceId.compose,
      actionId: 'create_intent',
    );
    final stale = gateway.revalidateCommand(
      workspace: TccuiWorkspaceId.compose,
      actionId: 'create_intent',
      freshness: TccuiRuntimeFreshnessCondition.stale,
    );
    final missing = gateway.revalidateCommand(
      workspace: TccuiWorkspaceId.compose,
      actionId: 'missing_action',
    );

    expect(accepted.kind, TccuiRuntimeCommandDecisionKind.accepted);
    expect(accepted.canonicalAuthority, 'communication_intent_authority');
    expect(accepted.canDelegate, isTrue);
    expect(accepted.ownsCommandTruth, isFalse);
    expect(accepted.ownsBusinessTruth, isFalse);
    expect(accepted.ownsOperationalTruth, isFalse);
    expect(accepted.ownsProductState, isFalse);
    expect(accepted.ownsWorkspaceState, isFalse);
    expect(accepted.ownsPersistentState, isFalse);

    expect(stale.kind, TccuiRuntimeCommandDecisionKind.stale);
    expect(stale.canDelegate, isFalse);
    expect(missing.kind, TccuiRuntimeCommandDecisionKind.rejected);
  });

  test('controller exposes command revalidation without mutating runtime', () {
    final container = ProviderContainer();
    addTearDown(container.dispose);
    final controller = container.read(
      teacherCommunicationCentralControllerProvider.notifier,
    );
    final before = container.read(
      teacherCommunicationCentralControllerProvider,
    );

    final decision = controller.revalidateCommand(
      workspace: TccuiWorkspaceId.campaigns,
      actionId: 'delegate_campaign_decision',
    );
    final after = container.read(teacherCommunicationCentralControllerProvider);

    expect(decision.kind, TccuiRuntimeCommandDecisionKind.accepted);
    expect(decision.canonicalAuthority, 'communication_campaign_authority');
    expect(identical(before, after), isTrue);
  });

  test(
    'runtime freshness propagation distributes without ownership',
    () {
      final layer = TccuiWorkspaceSummaryLayer(
        sourceAuthority: 'workspace_summary_authority_contract',
        projectionVersion: 'freshness_runtime_test',
        summaries: [
          TccuiWorkspaceSummaryLayer.canonical.summaries[0].copyWith(
            freshness: TccuiSummaryFreshness.fresh,
          ),
          TccuiWorkspaceSummaryLayer.canonical.summaries[1].copyWith(
            freshness: TccuiSummaryFreshness.stale,
          ),
          TccuiWorkspaceSummaryLayer.canonical.summaries[2].copyWith(
            freshness: TccuiSummaryFreshness.unknown,
          ),
          TccuiWorkspaceSummaryLayer.canonical.summaries[3].copyWith(
            freshness: TccuiSummaryFreshness.expired,
          ),
          TccuiWorkspaceSummaryLayer.canonical.summaries[4].copyWith(
            freshness: TccuiSummaryFreshness.absent,
          ),
        ],
      );
      final propagation = TccuiRuntimeFreshnessPropagation.fromSummaryLayer(
        layer,
      );

      expect(propagation.sourceAuthority, 'workspace_freshness_contract');
      expect(
        propagation.signals.map((signal) => signal.condition).toSet(),
        containsAll(const <TccuiRuntimeFreshnessCondition>{
          TccuiRuntimeFreshnessCondition.fresh,
          TccuiRuntimeFreshnessCondition.stale,
          TccuiRuntimeFreshnessCondition.unknown,
          TccuiRuntimeFreshnessCondition.expired,
          TccuiRuntimeFreshnessCondition.absent,
        }),
      );
      expect(TccuiRuntimeFreshnessCondition.unavailable.label, 'Unavailable');
      expect(propagation.signalsFor(TccuiWorkspaceId.overview), hasLength(5));
      expect(propagation.blocksSurface, isFalse);
      expect(propagation.ownsFreshnessTruth, isFalse);
      expect(propagation.ownsPersistentState, isFalse);
      expect(
        propagation.signals.every(
          (signal) =>
              signal.isVisible &&
              !signal.blocksSurface &&
              !signal.ownsFreshnessTruth &&
              !signal.ownsSourceTruth &&
              !signal.ownsPersistentState,
        ),
        isTrue,
      );
    },
  );

  test('runtime observability remains engineering evidence', () {
    final report = TccuiRuntimeObservabilityReport.canonical();
    final kinds = report.evidence.map((item) => item.kind).toSet();

    expect(
      kinds,
      containsAll(const <TccuiRuntimeEvidenceKind>{
        TccuiRuntimeEvidenceKind.surface,
        TccuiRuntimeEvidenceKind.shell,
        TccuiRuntimeEvidenceKind.workspace,
        TccuiRuntimeEvidenceKind.command,
        TccuiRuntimeEvidenceKind.freshness,
        TccuiRuntimeEvidenceKind.compatibility,
      }),
    );
    expect(
      report.evidence.where(
        (item) => item.kind == TccuiRuntimeEvidenceKind.workspace,
      ),
      hasLength(11),
    );
    expect(report.ownsTruth, isFalse);
    expect(report.requiredForUserOperation, isFalse);
    expect(report.ownsPersistentState, isFalse);
    expect(
      report.evidence.every(
        (item) =>
            !item.authoritative &&
            !item.ownsTruth &&
            !item.requiredForUserOperation &&
            !item.ownsPersistentState,
      ),
      isTrue,
    );
  });

  test('runtime dark read is non-authoritative parity evidence', () {
    const report = TccuiRuntimeDarkReadReport.canonical;

    expect(report.hasBlockingDrift, isFalse);
    expect(report.replacesCanonicalRuntime, isFalse);
    expect(report.ownsTruth, isFalse);
    expect(report.ownsPersistentState, isFalse);
    expect(
      report.entries.map((entry) => entry.status),
      contains(TccuiRuntimeParityStatus.acceptedDeviation),
    );
    expect(
      report.entries.every(
        (entry) =>
            !entry.authoritative &&
            !entry.ownsTruth &&
            !entry.replacesCanonicalRuntime &&
            !entry.ownsPersistentState,
      ),
      isTrue,
    );
  });

  test('runtime compatibility is temporary protection only', () {
    const compatibility = TccuiRuntimeCompatibilityState.canonical;

    expect(compatibility.acceptedOperationPreserved, isTrue);
    expect(compatibility.temporary, isTrue);
    expect(compatibility.fallbackOwnsTruth, isFalse);
    expect(compatibility.permanentArchitecture, isFalse);
    expect(compatibility.ownsProductObject, isFalse);
    expect(compatibility.ownsWorkspace, isFalse);
    expect(compatibility.ownsSummary, isFalse);
    expect(compatibility.ownsPersistentState, isFalse);
  });

  test('runtime cutover gates are readiness only', () {
    final cutover = TccuiRuntimeCutoverReadiness.canonical();

    expect(cutover.ready, isTrue);
    expect(cutover.gates, hasLength(7));
    expect(
      cutover.gates.map((gate) => gate.id),
      containsAll(const <String>[
        'authority_gate',
        'parity_gate',
        'continuity_gate',
        'freshness_gate',
        'command_gate',
        'isolation_gate',
        'compatibility_gate',
      ]),
    );
    expect(cutover.deploymentInstruction, isFalse);
    expect(cutover.mutatesProduction, isFalse);
    expect(cutover.replacesAuthority, isFalse);
    expect(cutover.ownsPersistentState, isFalse);
    expect(
      cutover.gates.every(
        (gate) =>
            gate.passed && !gate.mutatesProduction && !gate.replacesAuthority,
      ),
      isTrue,
    );
  });

  test('runtime retirement removes startup dependency only', () {
    final cutover = TccuiRuntimeCutoverReadiness.canonical();
    final retirement = TccuiRuntimeRetirementState.fromCutover(cutover);

    expect(retirement.monolithicStartupDependencyRetired, isTrue);
    expect(retirement.upstreamAuthorityRetired, isFalse);
    expect(retirement.compatibilityRemovedBeforeCutover, isFalse);
    expect(retirement.proof, contains('Teacher Operations startup'));
    expect(retirement.ownsProductObject, isFalse);
    expect(retirement.ownsWorkspace, isFalse);
    expect(retirement.ownsSummary, isFalse);
    expect(retirement.ownsOperationalTruth, isFalse);
    expect(retirement.ownsBusinessTruth, isFalse);
    expect(retirement.ownsCommandTruth, isFalse);
    expect(retirement.ownsPersistentState, isFalse);
  });

  test('runtime integration provider completes without owning authority', () {
    final container = ProviderContainer();
    addTearDown(container.dispose);

    final integration = container.read(
      teacherCommunicationRuntimeIntegrationProvider,
    );

    expect(integration.complete, isTrue);
    expect(integration.commandGateway.registry, hasLength(11));
    expect(integration.freshness.blocksSurface, isFalse);
    expect(integration.darkRead.hasBlockingDrift, isFalse);
    expect(integration.cutover.ready, isTrue);
    expect(integration.retirement.monolithicStartupDependencyRetired, isTrue);
    expect(integration.ownsProductObject, isFalse);
    expect(integration.ownsWorkspace, isFalse);
    expect(integration.ownsSummary, isFalse);
    expect(integration.ownsOperationalTruth, isFalse);
    expect(integration.ownsBusinessTruth, isFalse);
    expect(integration.ownsCommandTruth, isFalse);
    expect(integration.ownsPersistentState, isFalse);
  });
}
