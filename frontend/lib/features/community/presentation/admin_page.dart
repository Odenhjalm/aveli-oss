import 'dart:convert';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/admin/application/admin_observatorium_provider.dart';
import 'package:aveli/features/admin/data/canonical_admin_view.dart';
import 'package:aveli/features/admin/presentation/admin_shell.dart';
import 'package:aveli/shared/widgets/glass_card.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';

class AdminPage extends ConsumerWidget {
  const AdminPage({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final flowId = _flowIdForAdminView(context);
    if (flowId == null) {
      return AdminShell(
        activeDestination: AdminShellDestination.controlRoom,
        title: 'Observatoriet',
        subtitle: 'CanonicalAdminView kräver ett explicit flow_id',
        statusChipLabel: 'flow_id saknas',
        isNominal: false,
        child: _MissingFlowIdState(
          startupTraceId: AveliObservability.startupTraceId,
        ),
      );
    }

    final canonicalView = ref.watch(adminObservatoriumProvider(flowId));
    final view = canonicalView.valueOrNull;

    return AdminShell(
      activeDestination: AdminShellDestination.controlRoom,
      title: 'Observatoriet',
      subtitle: 'CanonicalAdminView är enda ingång för observationsytan',
      statusChipLabel: _statusChipLabel(view),
      isNominal: _isPass(view?.stateSummary.systemHealthState),
      headerTrailing: IconButton(
        tooltip: 'Uppdatera observatoriet',
        onPressed: () => ref.invalidate(adminObservatoriumProvider(flowId)),
        icon: const Icon(Icons.refresh_rounded, color: Colors.white),
      ),
      child: canonicalView.when(
        loading: () => const _AdminControlRoomLoading(),
        error: (error, stackTrace) => _AdminControlRoomError(
          message: error.toString(),
          onRetry: () => ref.invalidate(adminObservatoriumProvider(flowId)),
        ),
        data: (view) => _CanonicalAdminViewBody(view: view),
      ),
    );
  }
}

class _MissingFlowIdState extends StatelessWidget {
  const _MissingFlowIdState({required this.startupTraceId});

  final String startupTraceId;

  @override
  Widget build(BuildContext context) {
    return GlassCard(
      padding: const EdgeInsets.all(28),
      opacity: 0.14,
      borderColor: Colors.amberAccent.withValues(alpha: 0.24),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'No flow_id selected. Add ?flow_id=... to inspect a canonical flow.',
            style: Theme.of(context).textTheme.headlineSmall?.copyWith(
              color: Colors.white,
              fontWeight: FontWeight.w800,
            ),
          ),
          const SizedBox(height: 14),
          _InfoLine(
            label: 'local_startup_trace_id',
            value: startupTraceId,
            accent: Colors.amberAccent,
          ),
          const SizedBox(height: 22),
          SizedBox(
            width: 260,
            child: GradientButton(
              onPressed: () {
                final encoded = Uri.encodeQueryComponent(startupTraceId);
                context.go('${RoutePath.admin}?flow_id=$encoded');
              },
              child: const Text('Use local startup trace'),
            ),
          ),
        ],
      ),
    );
  }
}

class _CanonicalAdminViewBody extends StatelessWidget {
  const _CanonicalAdminViewBody({required this.view});

  final CanonicalAdminView view;

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final panelWidth = constraints.maxWidth >= 1180
            ? (constraints.maxWidth - 16) / 2
            : constraints.maxWidth;

        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            _CanonicalHeaderPanel(view: view),
            const SizedBox(height: 16),
            Wrap(
              spacing: 16,
              runSpacing: 16,
              children: [
                SizedBox(
                  width: panelWidth,
                  child: _CanonicalAuthorityPanel(view: view),
                ),
                SizedBox(
                  width: panelWidth,
                  child: _PolicyDetailPanel(view: view),
                ),
                SizedBox(
                  width: panelWidth,
                  child: _ReplayDetailPanel(view: view),
                ),
                SizedBox(
                  width: panelWidth,
                  child: _ExplanationDetailPanel(view: view),
                ),
                SizedBox(
                  width: panelWidth,
                  child: _DomainSurfacePanel(view: view),
                ),
                SizedBox(
                  width: panelWidth,
                  child: _TimelinePanel(view: view),
                ),
                SizedBox(
                  width: panelWidth,
                  child: _WhyPanel(view: view),
                ),
                SizedBox(
                  width: panelWidth,
                  child: _DriftPanel(view: view),
                ),
              ],
            ),
            const SizedBox(height: 16),
            _ProjectionRegistryPanel(view: view),
          ],
        );
      },
    );
  }
}

class _CanonicalHeaderPanel extends StatelessWidget {
  const _CanonicalHeaderPanel({required this.view});

  final CanonicalAdminView view;

  @override
  Widget build(BuildContext context) {
    return _CanonicalPanel(
      key: const ValueKey<String>('admin-canonical-header'),
      title: 'Header',
      accent: const Color(0xFF82C8FF),
      icon: Icons.account_tree_outlined,
      children: [
        _InfoLine(
          label: 'flow_id',
          value: view.identity.flowId,
          accent: const Color(0xFF82C8FF),
        ),
        _InfoLine(
          label: 'environment',
          value: view.identity.environment,
          accent: const Color(0xFF82C8FF),
        ),
        _InfoLine(
          label: 'lifecycle_state',
          value: view.stateSummary.lifecycleState,
          accent: const Color(0xFF82C8FF),
        ),
        _InfoLine(
          label: 'system_health_state',
          value: view.stateSummary.systemHealthState,
          accent: const Color(0xFF82C8FF),
        ),
        _InfoLine(
          label: 'risk_state',
          value: view.stateSummary.riskState,
          accent: const Color(0xFF82C8FF),
        ),
        _InfoLine(
          label: 'severity_level',
          value: view.uiHints.severityLevel,
          accent: const Color(0xFF82C8FF),
        ),
        _InfoLine(
          label: 'recommended_view_mode',
          value: view.uiHints.recommendedViewMode,
          accent: const Color(0xFF82C8FF),
        ),
      ],
    );
  }
}

class _CanonicalAuthorityPanel extends StatelessWidget {
  const _CanonicalAuthorityPanel({required this.view});

  final CanonicalAdminView view;

  @override
  Widget build(BuildContext context) {
    return _CanonicalPanel(
      key: const ValueKey<String>('admin-canonical-authority'),
      title: 'Canonical Authority',
      accent: const Color(0xFF9FB2D8),
      icon: Icons.fact_check_outlined,
      children: [
        _InfoLine(
          label: 'schema_version',
          value: view.schemaVersion,
          accent: const Color(0xFF9FB2D8),
        ),
        _InfoLine(
          label: 'authority_note',
          value: view.authorityNote,
          accent: const Color(0xFF9FB2D8),
        ),
        _InfoLine(
          label: 'replay_available',
          value: _displayBool(view.observabilityMetadata.replayAvailable),
          accent: const Color(0xFF9FB2D8),
        ),
        _InfoLine(
          label: 'event_count',
          value: _displayInt(view.observabilityMetadata.eventCount),
          accent: const Color(0xFF9FB2D8),
        ),
        _InfoLine(
          label: 'cache_hit_status',
          value: _displayMap(view.observabilityMetadata.cacheHitStatus.values),
          accent: const Color(0xFF9FB2D8),
        ),
      ],
    );
  }
}

class _PolicyDetailPanel extends StatelessWidget {
  const _PolicyDetailPanel({required this.view});

  final CanonicalAdminView view;

  @override
  Widget build(BuildContext context) {
    final policy = view.policySurface;
    return _CanonicalPanel(
      key: const ValueKey<String>('admin-canonical-policy-detail'),
      title: 'Policy Detail',
      accent: const Color(0xFFFFC46B),
      icon: Icons.rule_folder_outlined,
      children: [
        _InfoLine(
          label: 'policy_version_used',
          value: policy.policyVersionUsed,
          accent: const Color(0xFFFFC46B),
        ),
        _InfoLine(
          label: 'active_policy_version_id',
          value: policy.activePolicyVersionId,
          accent: const Color(0xFFFFC46B),
        ),
        _InfoLine(
          label: 'ruleset_hash',
          value: policy.rulesetHash,
          accent: const Color(0xFFFFC46B),
        ),
        _InfoLine(
          label: 'policy_status',
          value: policy.policyStatus,
          accent: const Color(0xFFFFC46B),
        ),
        _InfoLine(
          label: 'evaluation_context_hash',
          value: policy.evaluationContextHash,
          accent: const Color(0xFFFFC46B),
        ),
        _InfoLine(
          label: 'evaluation_timestamp',
          value: policy.evaluationTimestamp,
          accent: const Color(0xFFFFC46B),
        ),
        _InfoLine(
          label: 'cache_hit',
          value: _displayBool(policy.cacheHit),
          accent: const Color(0xFFFFC46B),
        ),
        _InfoLine(
          label: 'reason_codes',
          value: _displayList(policy.reasonCodes),
          accent: const Color(0xFFFFC46B),
        ),
        _InfoLine(
          label: 'violations',
          value: _displayMapList(policy.violations),
          accent: const Color(0xFFFFC46B),
        ),
        _InfoLine(
          label: 'recommendation',
          value: policy.recommendation,
          accent: const Color(0xFFFFC46B),
        ),
        _InfoLine(
          label: 'drift_risk_assessment',
          value: _displayNullableMap(policy.driftRiskAssessment),
          accent: const Color(0xFFFFC46B),
        ),
      ],
    );
  }
}

class _ReplayDetailPanel extends StatelessWidget {
  const _ReplayDetailPanel({required this.view});

  final CanonicalAdminView view;

  @override
  Widget build(BuildContext context) {
    final replay = view.replaySurface;
    return _CanonicalPanel(
      key: const ValueKey<String>('admin-canonical-replay-detail'),
      title: 'Replay Detail',
      accent: const Color(0xFF8DE39D),
      icon: Icons.account_tree_outlined,
      children: [
        _InfoLine(
          label: 'replay_event_count',
          value: _displayInt(replay.replayEventCount),
          accent: const Color(0xFF8DE39D),
        ),
        _InfoLine(
          label: 'replay_stage_count',
          value: _displayInt(replay.replayStageCount),
          accent: const Color(0xFF8DE39D),
        ),
        _InfoLine(
          label: 'replay_sources',
          value: _displayList(replay.replaySources),
          accent: const Color(0xFF8DE39D),
        ),
        _InfoLine(
          label: 'ordered_stage_names',
          value: _displayList(replay.orderedStageNames),
          accent: const Color(0xFF8DE39D),
        ),
        _InfoLine(
          label: 'timeline_available',
          value: _displayBool(replay.timelineAvailable),
          accent: const Color(0xFF8DE39D),
        ),
        _InfoLine(
          label: 'missing_stage_reasons',
          value: _displayList(replay.missingStageReasons),
          accent: const Color(0xFF8DE39D),
        ),
      ],
    );
  }
}

class _ExplanationDetailPanel extends StatelessWidget {
  const _ExplanationDetailPanel({required this.view});

  final CanonicalAdminView view;

  @override
  Widget build(BuildContext context) {
    final explanation = view.explanationSurface;
    return _CanonicalPanel(
      key: const ValueKey<String>('admin-canonical-explanation-detail'),
      title: 'Explanation Detail',
      accent: const Color(0xFFB59BFF),
      icon: Icons.schema_outlined,
      children: [
        _InfoLine(
          label: 'routing_decision_chain',
          value: _displayMapList(explanation.routingDecisionChain),
          accent: const Color(0xFFB59BFF),
        ),
        _InfoLine(
          label: 'storekit_lifecycle_summary',
          value: _displayMap(explanation.storekitLifecycleSummary),
          accent: const Color(0xFFB59BFF),
        ),
        _InfoLine(
          label: 'apple_stage_timeline',
          value: _displayMapList(explanation.appleStageTimeline),
          accent: const Color(0xFFB59BFF),
        ),
        _InfoLine(
          label: 'settlement_outcome',
          value: _displayMap(explanation.settlementOutcome),
          accent: const Color(0xFFB59BFF),
        ),
      ],
    );
  }
}

class _DomainSurfacePanel extends StatelessWidget {
  const _DomainSurfacePanel({required this.view});

  final CanonicalAdminView view;

  @override
  Widget build(BuildContext context) {
    final user = view.domainSurface.userDomain;
    final media = view.domainSurface.mediaDomain;
    return _CanonicalPanel(
      key: const ValueKey<String>('admin-canonical-domain-surface'),
      title: 'Domain Surface',
      accent: const Color(0xFFFFA28B),
      icon: Icons.manage_search_outlined,
      children: [
        _InfoLine(
          label: 'user_domain.resolved',
          value: _displayBool(user.resolved),
          accent: const Color(0xFFFFA28B),
        ),
        _InfoLine(
          label: 'user_domain.status',
          value: user.status,
          accent: const Color(0xFFFFA28B),
        ),
        _InfoLine(
          label: 'user_domain.auth_state_summary',
          value: _displayMap(user.authStateSummary),
          accent: const Color(0xFFFFA28B),
        ),
        _InfoLine(
          label: 'user_domain.onboarding_state',
          value: user.onboardingState,
          accent: const Color(0xFFFFA28B),
        ),
        _InfoLine(
          label: 'user_domain.profile_present',
          value: _displayBool(user.profilePresent),
          accent: const Color(0xFFFFA28B),
        ),
        _InfoLine(
          label: 'user_domain.membership_truth_source',
          value: user.membershipTruthSource,
          accent: const Color(0xFFFFA28B),
        ),
        _InfoLine(
          label: 'user_domain.course_truth_available',
          value: _displayBool(user.courseTruthAvailable),
          accent: const Color(0xFFFFA28B),
        ),
        _InfoLine(
          label: 'user_domain.unresolved_reason',
          value: user.unresolvedReason,
          accent: const Color(0xFFFFA28B),
        ),
        _InfoLine(
          label: 'media_domain.resolved',
          value: _displayBool(media.resolved),
          accent: const Color(0xFFFFA28B),
        ),
        _InfoLine(
          label: 'media_domain.status',
          value: media.status,
          accent: const Color(0xFFFFA28B),
        ),
        _InfoLine(
          label: 'media_domain.safe_media_health_summary',
          value: _displayMap(media.safeMediaHealthSummary),
          accent: const Color(0xFFFFA28B),
        ),
        _InfoLine(
          label: 'media_domain.runtime_projection_status',
          value: media.runtimeProjectionStatus,
          accent: const Color(0xFFFFA28B),
        ),
        _InfoLine(
          label: 'media_domain.worker_media_issue_count',
          value: _displayInt(media.workerMediaIssueCount),
          accent: const Color(0xFFFFA28B),
        ),
        _InfoLine(
          label: 'media_domain.unresolved_reason',
          value: media.unresolvedReason,
          accent: const Color(0xFFFFA28B),
        ),
        _InfoLine(
          label: 'media_domain.suggested_next_tool',
          value: media.suggestedNextTool,
          accent: const Color(0xFFFFA28B),
        ),
      ],
    );
  }
}

class _TimelinePanel extends StatelessWidget {
  const _TimelinePanel({required this.view});

  final CanonicalAdminView view;

  @override
  Widget build(BuildContext context) {
    final routing = view.aggregatedInsights.routingSummary;
    final apple = view.aggregatedInsights.appleVerificationSummary;
    final payment = view.aggregatedInsights.paymentSummary;

    return _CanonicalPanel(
      key: const ValueKey<String>('admin-canonical-timeline'),
      title: 'Timeline',
      accent: const Color(0xFF87E7E7),
      icon: Icons.timeline_outlined,
      children: [
        _InfoLine(
          label: 'routing_summary.final_route',
          value: routing.finalRoute,
          accent: const Color(0xFF87E7E7),
        ),
        _InfoLine(
          label: 'routing_summary.decision_reason_class',
          value: routing.decisionReasonClass,
          accent: const Color(0xFF87E7E7),
        ),
        _InfoLine(
          label: 'routing_summary.trace_count',
          value: _displayInt(routing.traceCount),
          accent: const Color(0xFF87E7E7),
        ),
        _InfoLine(
          label: 'routing_summary.decision_path',
          value: _displayList(routing.decisionPath),
          accent: const Color(0xFF87E7E7),
        ),
        _InfoLine(
          label: 'apple_verification_summary.final_verification_status',
          value: apple.finalVerificationStatus,
          accent: const Color(0xFF87E7E7),
        ),
        _InfoLine(
          label: 'apple_verification_summary.failure_reason_class',
          value: apple.failureReasonClass,
          accent: const Color(0xFF87E7E7),
        ),
        _InfoLine(
          label: 'apple_verification_summary.failure_cluster',
          value: apple.failureCluster,
          accent: const Color(0xFF87E7E7),
        ),
        _InfoLine(
          label: 'apple_verification_summary.stage_count',
          value: _displayInt(apple.stageCount),
          accent: const Color(0xFF87E7E7),
        ),
        _InfoLine(
          label: 'apple_verification_summary.stages',
          value: _displayList(apple.stages),
          accent: const Color(0xFF87E7E7),
        ),
        _InfoLine(
          label: 'payment_summary.product_id',
          value: payment.productId,
          accent: const Color(0xFF87E7E7),
        ),
        _InfoLine(
          label: 'payment_summary.verify_requested',
          value: _displayBool(payment.verifyRequested),
          accent: const Color(0xFF87E7E7),
        ),
        _InfoLine(
          label: 'payment_summary.settled',
          value: _displayBool(payment.settled),
          accent: const Color(0xFF87E7E7),
        ),
        _InfoLine(
          label: 'payment_summary.membership_activated',
          value: _displayBool(payment.membershipActivated),
          accent: const Color(0xFF87E7E7),
        ),
        _InfoLine(
          label: 'payment_summary.settlement_event_id',
          value: payment.settlementEventId,
          accent: const Color(0xFF87E7E7),
        ),
      ],
    );
  }
}

class _WhyPanel extends StatelessWidget {
  const _WhyPanel({required this.view});

  final CanonicalAdminView view;

  @override
  Widget build(BuildContext context) {
    final routing = view.aggregatedInsights.routingSummary;
    final apple = view.aggregatedInsights.appleVerificationSummary;

    return _CanonicalPanel(
      key: const ValueKey<String>('admin-canonical-why'),
      title: 'Why',
      accent: const Color(0xFFF79AB8),
      icon: Icons.psychology_alt_outlined,
      children: [
        _InfoLine(
          label: 'primary_failure_domain',
          value: view.aggregatedInsights.primaryFailureDomain,
          accent: const Color(0xFFF79AB8),
        ),
        _InfoLine(
          label: 'routing_summary.decision_reason_class',
          value: routing.decisionReasonClass,
          accent: const Color(0xFFF79AB8),
        ),
        _InfoLine(
          label: 'apple_verification_summary.failure_reason_class',
          value: apple.failureReasonClass,
          accent: const Color(0xFFF79AB8),
        ),
        _InfoLine(
          label: 'apple_verification_summary.failure_cluster',
          value: apple.failureCluster,
          accent: const Color(0xFFF79AB8),
        ),
        _InfoLine(
          label: 'state_summary.risk_state',
          value: view.stateSummary.riskState,
          accent: const Color(0xFFF79AB8),
        ),
        _InfoLine(
          label: 'ui_hints.severity_level',
          value: view.uiHints.severityLevel,
          accent: const Color(0xFFF79AB8),
        ),
        _InfoLine(
          label: 'drift_context.policy_drift_state',
          value: _displayNullableMap(view.driftContext.policyDriftState),
          accent: const Color(0xFFF79AB8),
        ),
        _InfoLine(
          label: 'drift_context.explanation_drift_state',
          value: _displayNullableMap(view.driftContext.explanationDriftState),
          accent: const Color(0xFFF79AB8),
        ),
      ],
    );
  }
}

class _ProjectionRegistryPanel extends StatelessWidget {
  const _ProjectionRegistryPanel({required this.view});

  final CanonicalAdminView view;

  @override
  Widget build(BuildContext context) {
    return _CanonicalPanel(
      key: const ValueKey<String>('admin-canonical-projection-registry'),
      title: 'Projection Registry',
      accent: const Color(0xFFC2A0FF),
      icon: Icons.hub_outlined,
      children: [
        _InfoLine(
          label: 'registry.schema_version',
          value: view.registry.schemaVersion,
          accent: const Color(0xFFC2A0FF),
        ),
        _InfoLine(
          label: 'registry.authority_note',
          value: view.registry.authorityNote,
          accent: const Color(0xFFC2A0FF),
        ),
        const SizedBox(height: 4),
        for (final reference in view.projectionReferences.references) ...[
          _ProjectionReferenceBlock(reference: reference),
          if (reference != view.projectionReferences.references.last)
            const SizedBox(height: 12),
        ],
      ],
    );
  }
}

class _ProjectionReferenceBlock extends StatelessWidget {
  const _ProjectionReferenceBlock({required this.reference});

  final CanonicalProjectionReference reference;

  @override
  Widget build(BuildContext context) {
    const accent = Color(0xFFC2A0FF);
    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(8),
        color: Colors.white.withValues(alpha: 0.06),
        border: Border.all(color: Colors.white.withValues(alpha: 0.1)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          _InfoLine(
            label: 'projection_key',
            value: reference.projectionKey,
            accent: accent,
          ),
          _InfoLine(label: 'owner', value: reference.owner, accent: accent),
          _InfoLine(
            label: 'reference_kind',
            value: reference.referenceKind,
            accent: accent,
          ),
          _InfoLine(label: 'symbol', value: reference.symbol, accent: accent),
          _InfoLine(
            label: 'module_path',
            value: reference.modulePath,
            accent: accent,
          ),
          _InfoLine(
            label: 'route_path',
            value: reference.routePath,
            accent: accent,
          ),
          _InfoLine(
            label: 'lookup',
            value: _displayMap(reference.lookup),
            accent: accent,
          ),
          _InfoLine(
            label: 'authority_note',
            value: reference.authorityNote,
            accent: accent,
          ),
          _InfoLine(
            label: 'unresolved_reason',
            value: reference.unresolvedReason,
            accent: accent,
          ),
          _InfoLine(
            label: 'suggested_next_tool',
            value: reference.suggestedNextTool,
            accent: accent,
          ),
        ],
      ),
    );
  }
}

class _DriftPanel extends StatelessWidget {
  const _DriftPanel({required this.view});

  final CanonicalAdminView view;

  @override
  Widget build(BuildContext context) {
    return _CanonicalPanel(
      key: const ValueKey<String>('admin-canonical-drift'),
      title: 'Drift',
      accent: const Color(0xFF9BE6A6),
      icon: Icons.policy_outlined,
      children: [
        _InfoLine(
          label: 'policy_drift_state',
          value: _displayNullableMap(view.driftContext.policyDriftState),
          accent: const Color(0xFF9BE6A6),
        ),
        _InfoLine(
          label: 'explanation_drift_state',
          value: _displayNullableMap(view.driftContext.explanationDriftState),
          accent: const Color(0xFF9BE6A6),
        ),
      ],
    );
  }
}

class _CanonicalPanel extends StatelessWidget {
  const _CanonicalPanel({
    super.key,
    required this.title,
    required this.icon,
    required this.accent,
    required this.children,
  });

  final String title;
  final IconData icon;
  final Color accent;
  final List<Widget> children;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return GlassCard(
      padding: const EdgeInsets.all(22),
      opacity: 0.14,
      sigmaX: 10,
      sigmaY: 10,
      borderColor: accent.withValues(alpha: 0.38),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Container(
                width: 46,
                height: 46,
                decoration: BoxDecoration(
                  borderRadius: BorderRadius.circular(8),
                  color: accent.withValues(alpha: 0.18),
                ),
                child: Icon(icon, color: accent),
              ),
              const SizedBox(width: 14),
              Expanded(
                child: Text(
                  title,
                  style: theme.textTheme.headlineSmall?.copyWith(
                    color: Colors.white,
                    fontWeight: FontWeight.w800,
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 18),
          for (final child in children) ...[child, const SizedBox(height: 10)],
        ],
      ),
    );
  }
}

class _InfoLine extends StatelessWidget {
  const _InfoLine({
    required this.label,
    required this.value,
    required this.accent,
  });

  final String label;
  final String? value;
  final Color accent;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Padding(
          padding: const EdgeInsets.only(top: 6),
          child: Container(
            width: 8,
            height: 8,
            decoration: BoxDecoration(color: accent, shape: BoxShape.circle),
          ),
        ),
        const SizedBox(width: 10),
        Expanded(
          child: RichText(
            text: TextSpan(
              style: theme.textTheme.bodyMedium?.copyWith(
                color: Colors.white.withValues(alpha: 0.72),
              ),
              children: [
                TextSpan(
                  text: '$label: ',
                  style: const TextStyle(fontWeight: FontWeight.w800),
                ),
                TextSpan(text: _display(value)),
              ],
            ),
          ),
        ),
      ],
    );
  }
}

class _AdminControlRoomLoading extends StatelessWidget {
  const _AdminControlRoomLoading();

  @override
  Widget build(BuildContext context) {
    return GlassCard(
      padding: const EdgeInsets.all(28),
      opacity: 0.14,
      borderColor: Colors.white.withValues(alpha: 0.12),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const CircularProgressIndicator(),
          const SizedBox(height: 18),
          Text(
            'Synkar canonical admin view...',
            style: Theme.of(context).textTheme.headlineSmall?.copyWith(
              color: Colors.white,
              fontWeight: FontWeight.w800,
            ),
          ),
          const SizedBox(height: 8),
          Text(
            'Hämtar endast /admin/observatory/{flow_id}.',
            style: Theme.of(context).textTheme.bodyLarge?.copyWith(
              color: Colors.white.withValues(alpha: 0.7),
            ),
          ),
        ],
      ),
    );
  }
}

class _AdminControlRoomError extends StatelessWidget {
  const _AdminControlRoomError({required this.message, required this.onRetry});

  final String message;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    return GlassCard(
      padding: const EdgeInsets.all(28),
      opacity: 0.14,
      borderColor: Colors.redAccent.withValues(alpha: 0.24),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            'Observatoriet kunde inte laddas',
            style: Theme.of(context).textTheme.headlineSmall?.copyWith(
              color: Colors.white,
              fontWeight: FontWeight.w800,
            ),
          ),
          const SizedBox(height: 10),
          Text(
            message,
            style: Theme.of(context).textTheme.bodyLarge?.copyWith(
              color: Colors.white.withValues(alpha: 0.72),
            ),
          ),
          const SizedBox(height: 20),
          SizedBox(
            width: 220,
            child: GradientButton(
              onPressed: onRetry,
              child: const Text('Försök igen'),
            ),
          ),
        ],
      ),
    );
  }
}

String? _flowIdForAdminView(BuildContext context) {
  try {
    final query = GoRouterState.of(context).uri.queryParameters;
    final fromQuery = query['flow_id'] ?? query['flowId'];
    final normalized = fromQuery?.trim();
    if (normalized != null && normalized.isNotEmpty) {
      return normalized;
    }
    return null;
  } on Object {
    return null;
  }
}

String _statusChipLabel(CanonicalAdminView? view) {
  if (view == null) return 'CanonicalAdminView laddar';
  return 'system_health_state: ${_display(view.stateSummary.systemHealthState)}';
}

bool _isPass(String? status) {
  return (status ?? '').trim().toUpperCase() == 'PASS';
}

String _display(String? value) {
  final normalized = value?.trim();
  return normalized == null || normalized.isEmpty ? 'not reported' : normalized;
}

String _displayBool(bool? value) {
  if (value == null) return 'not reported';
  return value.toString();
}

String _displayInt(int? value) {
  return value?.toString() ?? 'not reported';
}

String _displayList(List<String> values) {
  if (values.isEmpty) return 'not reported';
  return values.join(' > ');
}

String _displayMap(Map<String, Object?> values) {
  if (values.isEmpty) return 'not reported';
  return values.entries
      .map((entry) => '${entry.key}: ${_displayObject(entry.value)}')
      .join('\n');
}

String _displayMapList(List<Map<String, dynamic>> values) {
  if (values.isEmpty) return 'not reported';
  return values.map(json.encode).join('\n');
}

String _displayNullableMap(Map<String, dynamic>? value) {
  if (value == null || value.isEmpty) return 'not reported';
  return json.encode(value);
}

String _displayObject(Object? value) {
  if (value == null) return 'null';
  if (value is bool) return value.toString();
  if (value is num) return value.toString();
  if (value is Iterable) return value.map(_displayObject).join(', ');
  if (value is Map) return json.encode(value);
  final text = value.toString().trim();
  return text.isEmpty ? 'not reported' : text;
}
