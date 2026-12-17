class CanonicalAdminView {
  const CanonicalAdminView({
    required this.schemaVersion,
    required this.authorityNote,
    required this.identity,
    required this.registry,
    required this.stateSummary,
    required this.projectionReferences,
    required this.aggregatedInsights,
    required this.policySurface,
    required this.replaySurface,
    required this.explanationSurface,
    required this.domainSurface,
    required this.observabilityMetadata,
    required this.driftContext,
    required this.uiHints,
  });

  final String? schemaVersion;
  final String? authorityNote;
  final CanonicalIdentity identity;
  final CanonicalRegistry registry;
  final CanonicalStateSummary stateSummary;
  final CanonicalProjectionReferences projectionReferences;
  final CanonicalAggregatedInsights aggregatedInsights;
  final CanonicalPolicySurface policySurface;
  final CanonicalReplaySurface replaySurface;
  final CanonicalExplanationSurface explanationSurface;
  final CanonicalDomainSurface domainSurface;
  final CanonicalObservabilityMetadata observabilityMetadata;
  final CanonicalDriftContext driftContext;
  final CanonicalUiHints uiHints;

  factory CanonicalAdminView.fromJson(Object? payload) {
    final json = _map(payload);
    return CanonicalAdminView(
      schemaVersion: _string(json['schema_version']),
      authorityNote: _string(json['authority_note']),
      identity: CanonicalIdentity.fromJson(json['identity']),
      registry: CanonicalRegistry.fromJson(json['registry']),
      stateSummary: CanonicalStateSummary.fromJson(json['state_summary']),
      projectionReferences: CanonicalProjectionReferences.fromJson(
        json['projection_references'],
      ),
      aggregatedInsights: CanonicalAggregatedInsights.fromJson(
        json['aggregated_insights'],
      ),
      policySurface: CanonicalPolicySurface.fromJson(json['policy_surface']),
      replaySurface: CanonicalReplaySurface.fromJson(json['replay_surface']),
      explanationSurface: CanonicalExplanationSurface.fromJson(
        json['explanation_surface'],
      ),
      domainSurface: CanonicalDomainSurface.fromJson(json['domain_surface']),
      observabilityMetadata: CanonicalObservabilityMetadata.fromJson(
        json['observability_metadata'],
      ),
      driftContext: CanonicalDriftContext.fromJson(json['drift_context']),
      uiHints: CanonicalUiHints.fromJson(json['ui_hints']),
    );
  }
}

class CanonicalIdentity {
  const CanonicalIdentity({
    required this.flowId,
    required this.userId,
    required this.environment,
  });

  final String? flowId;
  final String? userId;
  final String? environment;

  factory CanonicalIdentity.fromJson(Object? payload) {
    final json = _map(payload);
    return CanonicalIdentity(
      flowId: _string(json['flow_id']),
      userId: _string(json['user_id']),
      environment: _string(json['environment']),
    );
  }
}

class CanonicalRegistry {
  const CanonicalRegistry({
    required this.schemaVersion,
    required this.authorityNote,
    required this.entryStateProjectionRef,
    required this.flowExplanationProjectionRef,
    required this.policyPreflightProjectionRef,
    required this.counterfactualProjectionRef,
    required this.userDomainProjectionRef,
    required this.mediaProjectionRef,
    required this.paymentProjectionRef,
  });

  final String? schemaVersion;
  final String? authorityNote;
  final CanonicalProjectionReference entryStateProjectionRef;
  final CanonicalProjectionReference flowExplanationProjectionRef;
  final CanonicalProjectionReference policyPreflightProjectionRef;
  final CanonicalProjectionReference counterfactualProjectionRef;
  final CanonicalProjectionReference userDomainProjectionRef;
  final CanonicalProjectionReference mediaProjectionRef;
  final CanonicalProjectionReference paymentProjectionRef;

  List<CanonicalProjectionReference> get references => [
    entryStateProjectionRef,
    flowExplanationProjectionRef,
    policyPreflightProjectionRef,
    counterfactualProjectionRef,
    userDomainProjectionRef,
    mediaProjectionRef,
    paymentProjectionRef,
  ];

  factory CanonicalRegistry.fromJson(Object? payload) {
    final json = _map(payload);
    return CanonicalRegistry(
      schemaVersion: _string(json['schema_version']),
      authorityNote: _string(json['authority_note']),
      entryStateProjectionRef: CanonicalProjectionReference.fromJson(
        json['entry_state_projection_ref'],
      ),
      flowExplanationProjectionRef: CanonicalProjectionReference.fromJson(
        json['flow_explanation_projection_ref'],
      ),
      policyPreflightProjectionRef: CanonicalProjectionReference.fromJson(
        json['policy_preflight_projection_ref'],
      ),
      counterfactualProjectionRef: CanonicalProjectionReference.fromJson(
        json['counterfactual_projection_ref'],
      ),
      userDomainProjectionRef: CanonicalProjectionReference.fromJson(
        json['user_domain_projection_ref'],
      ),
      mediaProjectionRef: CanonicalProjectionReference.fromJson(
        json['media_projection_ref'],
      ),
      paymentProjectionRef: CanonicalProjectionReference.fromJson(
        json['payment_projection_ref'],
      ),
    );
  }
}

class CanonicalStateSummary {
  const CanonicalStateSummary({
    required this.lifecycleState,
    required this.systemHealthState,
    required this.riskState,
  });

  final String? lifecycleState;
  final String? systemHealthState;
  final String? riskState;

  factory CanonicalStateSummary.fromJson(Object? payload) {
    final json = _map(payload);
    return CanonicalStateSummary(
      lifecycleState: _string(json['lifecycle_state']),
      systemHealthState: _string(json['system_health_state']),
      riskState: _string(json['risk_state']),
    );
  }
}

class CanonicalProjectionReference {
  const CanonicalProjectionReference({
    required this.projectionKey,
    required this.owner,
    required this.referenceKind,
    required this.modulePath,
    required this.symbol,
    required this.routePath,
    required this.lookup,
    required this.authorityNote,
    required this.unresolvedReason,
    required this.suggestedNextTool,
  });

  final String? projectionKey;
  final String? owner;
  final String? referenceKind;
  final String? modulePath;
  final String? symbol;
  final String? routePath;
  final Map<String, String?> lookup;
  final String? authorityNote;
  final String? unresolvedReason;
  final String? suggestedNextTool;

  factory CanonicalProjectionReference.fromJson(Object? payload) {
    final json = _map(payload);
    return CanonicalProjectionReference(
      projectionKey: _string(json['projection_key']),
      owner: _string(json['owner']),
      referenceKind: _string(json['reference_kind']),
      modulePath: _string(json['module_path']),
      symbol: _string(json['symbol']),
      routePath: _string(json['route_path']),
      lookup: _lookup(json['lookup']),
      authorityNote: _string(json['authority_note']),
      unresolvedReason: _string(json['unresolved_reason']),
      suggestedNextTool: _string(json['suggested_next_tool']),
    );
  }
}

class CanonicalProjectionReferences {
  const CanonicalProjectionReferences({
    required this.entryStateRef,
    required this.flowExplanationRef,
    required this.policyPreflightRef,
    required this.counterfactualRef,
    required this.userDomainRef,
    required this.mediaRef,
    required this.paymentRef,
  });

  final CanonicalProjectionReference entryStateRef;
  final CanonicalProjectionReference flowExplanationRef;
  final CanonicalProjectionReference policyPreflightRef;
  final CanonicalProjectionReference counterfactualRef;
  final CanonicalProjectionReference userDomainRef;
  final CanonicalProjectionReference mediaRef;
  final CanonicalProjectionReference paymentRef;

  List<CanonicalProjectionReference> get references => [
    entryStateRef,
    flowExplanationRef,
    policyPreflightRef,
    counterfactualRef,
    userDomainRef,
    mediaRef,
    paymentRef,
  ];

  factory CanonicalProjectionReferences.fromJson(Object? payload) {
    final json = _map(payload);
    return CanonicalProjectionReferences(
      entryStateRef: CanonicalProjectionReference.fromJson(
        json['entry_state_ref'],
      ),
      flowExplanationRef: CanonicalProjectionReference.fromJson(
        json['flow_explanation_ref'],
      ),
      policyPreflightRef: CanonicalProjectionReference.fromJson(
        json['policy_preflight_ref'],
      ),
      counterfactualRef: CanonicalProjectionReference.fromJson(
        json['counterfactual_ref'],
      ),
      userDomainRef: CanonicalProjectionReference.fromJson(
        json['user_domain_ref'],
      ),
      mediaRef: CanonicalProjectionReference.fromJson(json['media_ref']),
      paymentRef: CanonicalProjectionReference.fromJson(json['payment_ref']),
    );
  }
}

class CanonicalAggregatedInsights {
  const CanonicalAggregatedInsights({
    required this.primaryFailureDomain,
    required this.routingSummary,
    required this.appleVerificationSummary,
    required this.paymentSummary,
  });

  final String? primaryFailureDomain;
  final CanonicalRoutingSummary routingSummary;
  final CanonicalAppleVerificationSummary appleVerificationSummary;
  final CanonicalPaymentSummary paymentSummary;

  factory CanonicalAggregatedInsights.fromJson(Object? payload) {
    final json = _map(payload);
    return CanonicalAggregatedInsights(
      primaryFailureDomain: _string(json['primary_failure_domain']),
      routingSummary: CanonicalRoutingSummary.fromJson(json['routing_summary']),
      appleVerificationSummary: CanonicalAppleVerificationSummary.fromJson(
        json['apple_verification_summary'],
      ),
      paymentSummary: CanonicalPaymentSummary.fromJson(json['payment_summary']),
    );
  }
}

class CanonicalRoutingSummary {
  const CanonicalRoutingSummary({
    required this.source,
    required this.traceCount,
    required this.finalRoute,
    required this.decisionReasonClass,
    required this.decisionPath,
  });

  final String? source;
  final int? traceCount;
  final String? finalRoute;
  final String? decisionReasonClass;
  final List<String> decisionPath;

  factory CanonicalRoutingSummary.fromJson(Object? payload) {
    final json = _map(payload);
    return CanonicalRoutingSummary(
      source: _string(json['source']),
      traceCount: _int(json['trace_count']),
      finalRoute: _string(json['final_route']),
      decisionReasonClass: _string(json['decision_reason_class']),
      decisionPath: _stringList(json['decision_path']),
    );
  }
}

class CanonicalAppleVerificationSummary {
  const CanonicalAppleVerificationSummary({
    required this.source,
    required this.finalVerificationStatus,
    required this.failureCluster,
    required this.failureReasonClass,
    required this.stageCount,
    required this.stages,
  });

  final String? source;
  final String? finalVerificationStatus;
  final String? failureCluster;
  final String? failureReasonClass;
  final int? stageCount;
  final List<String> stages;

  factory CanonicalAppleVerificationSummary.fromJson(Object? payload) {
    final json = _map(payload);
    return CanonicalAppleVerificationSummary(
      source: _string(json['source']),
      finalVerificationStatus: _string(json['final_verification_status']),
      failureCluster: _string(json['failure_cluster']),
      failureReasonClass: _string(json['failure_reason_class']),
      stageCount: _int(json['stage_count']),
      stages: _stringList(json['stages']),
    );
  }
}

class CanonicalPaymentSummary {
  const CanonicalPaymentSummary({
    required this.source,
    required this.productId,
    required this.verifyRequested,
    required this.settled,
    required this.membershipActivated,
    required this.settlementEventId,
  });

  final String? source;
  final String? productId;
  final bool? verifyRequested;
  final bool? settled;
  final bool? membershipActivated;
  final String? settlementEventId;

  factory CanonicalPaymentSummary.fromJson(Object? payload) {
    final json = _map(payload);
    return CanonicalPaymentSummary(
      source: _string(json['source']),
      productId: _string(json['product_id']),
      verifyRequested: _bool(json['verify_requested']),
      settled: _bool(json['settled']),
      membershipActivated: _bool(json['membership_activated']),
      settlementEventId: _string(json['settlement_event_id']),
    );
  }
}

class CanonicalPolicySurface {
  const CanonicalPolicySurface({
    required this.policyVersionUsed,
    required this.activePolicyVersionId,
    required this.rulesetHash,
    required this.description,
    required this.evaluationContextHash,
    required this.evaluationTimestamp,
    required this.policyStatus,
    required this.violations,
    required this.reasonCodes,
    required this.recommendation,
    required this.cacheHit,
    required this.driftRiskAssessment,
  });

  final String? policyVersionUsed;
  final String? activePolicyVersionId;
  final String? rulesetHash;
  final String? description;
  final String? evaluationContextHash;
  final String? evaluationTimestamp;
  final String? policyStatus;
  final List<Map<String, dynamic>> violations;
  final List<String> reasonCodes;
  final String? recommendation;
  final bool? cacheHit;
  final Map<String, dynamic>? driftRiskAssessment;

  factory CanonicalPolicySurface.fromJson(Object? payload) {
    final json = _map(payload);
    return CanonicalPolicySurface(
      policyVersionUsed: _string(json['policy_version_used']),
      activePolicyVersionId: _string(json['active_policy_version_id']),
      rulesetHash: _string(json['ruleset_hash']),
      description: _string(json['description']),
      evaluationContextHash: _string(json['evaluation_context_hash']),
      evaluationTimestamp: _string(json['evaluation_timestamp']),
      policyStatus: _string(json['policy_status']),
      violations: _mapList(json['violations']),
      reasonCodes: _stringList(json['reason_codes']),
      recommendation: _string(json['recommendation']),
      cacheHit: _bool(json['cache_hit']),
      driftRiskAssessment: _nullableMap(json['drift_risk_assessment']),
    );
  }
}

class CanonicalReplaySurface {
  const CanonicalReplaySurface({
    required this.replayEventCount,
    required this.replayStageCount,
    required this.replaySources,
    required this.orderedStageNames,
    required this.timelineAvailable,
    required this.missingStageReasons,
  });

  final int? replayEventCount;
  final int? replayStageCount;
  final List<String> replaySources;
  final List<String> orderedStageNames;
  final bool? timelineAvailable;
  final List<String> missingStageReasons;

  factory CanonicalReplaySurface.fromJson(Object? payload) {
    final json = _map(payload);
    return CanonicalReplaySurface(
      replayEventCount: _int(json['replay_event_count']),
      replayStageCount: _int(json['replay_stage_count']),
      replaySources: _stringList(json['replay_sources']),
      orderedStageNames: _stringList(json['ordered_stage_names']),
      timelineAvailable: _bool(json['timeline_available']),
      missingStageReasons: _stringList(json['missing_stage_reasons']),
    );
  }
}

class CanonicalExplanationSurface {
  const CanonicalExplanationSurface({
    required this.routingDecisionChain,
    required this.storekitLifecycleSummary,
    required this.appleStageTimeline,
    required this.settlementOutcome,
  });

  final List<Map<String, dynamic>> routingDecisionChain;
  final Map<String, dynamic> storekitLifecycleSummary;
  final List<Map<String, dynamic>> appleStageTimeline;
  final Map<String, dynamic> settlementOutcome;

  factory CanonicalExplanationSurface.fromJson(Object? payload) {
    final json = _map(payload);
    return CanonicalExplanationSurface(
      routingDecisionChain: _mapList(json['routing_decision_chain']),
      storekitLifecycleSummary: _map(json['storekit_lifecycle_summary']),
      appleStageTimeline: _mapList(json['apple_stage_timeline']),
      settlementOutcome: _map(json['settlement_outcome']),
    );
  }
}

class CanonicalDomainSurface {
  const CanonicalDomainSurface({
    required this.userDomain,
    required this.mediaDomain,
  });

  final CanonicalUserDomainSurface userDomain;
  final CanonicalMediaDomainSurface mediaDomain;

  factory CanonicalDomainSurface.fromJson(Object? payload) {
    final json = _map(payload);
    return CanonicalDomainSurface(
      userDomain: CanonicalUserDomainSurface.fromJson(json['user_domain']),
      mediaDomain: CanonicalMediaDomainSurface.fromJson(json['media_domain']),
    );
  }
}

class CanonicalUserDomainSurface {
  const CanonicalUserDomainSurface({
    required this.resolved,
    required this.unresolvedReason,
    required this.suggestedNextTool,
    required this.status,
    required this.authStateSummary,
    required this.onboardingState,
    required this.profilePresent,
    required this.membershipTruthSource,
    required this.courseTruthAvailable,
    required this.inconsistencies,
  });

  final bool? resolved;
  final String? unresolvedReason;
  final String? suggestedNextTool;
  final String? status;
  final Map<String, dynamic> authStateSummary;
  final String? onboardingState;
  final bool? profilePresent;
  final String? membershipTruthSource;
  final bool? courseTruthAvailable;
  final List<Map<String, dynamic>> inconsistencies;

  factory CanonicalUserDomainSurface.fromJson(Object? payload) {
    final json = _map(payload);
    return CanonicalUserDomainSurface(
      resolved: _bool(json['resolved']),
      unresolvedReason: _string(json['unresolved_reason']),
      suggestedNextTool: _string(json['suggested_next_tool']),
      status: _string(json['status']),
      authStateSummary: _map(json['auth_state_summary']),
      onboardingState: _string(json['onboarding_state']),
      profilePresent: _bool(json['profile_present']),
      membershipTruthSource: _string(json['membership_truth_source']),
      courseTruthAvailable: _bool(json['course_truth_available']),
      inconsistencies: _mapList(json['inconsistencies']),
    );
  }
}

class CanonicalMediaDomainSurface {
  const CanonicalMediaDomainSurface({
    required this.resolved,
    required this.unresolvedReason,
    required this.suggestedNextTool,
    required this.status,
    required this.safeMediaHealthSummary,
    required this.runtimeProjectionStatus,
    required this.workerMediaIssueCount,
    required this.inconsistencies,
  });

  final bool? resolved;
  final String? unresolvedReason;
  final String? suggestedNextTool;
  final String? status;
  final Map<String, dynamic> safeMediaHealthSummary;
  final String? runtimeProjectionStatus;
  final int? workerMediaIssueCount;
  final List<Map<String, dynamic>> inconsistencies;

  factory CanonicalMediaDomainSurface.fromJson(Object? payload) {
    final json = _map(payload);
    return CanonicalMediaDomainSurface(
      resolved: _bool(json['resolved']),
      unresolvedReason: _string(json['unresolved_reason']),
      suggestedNextTool: _string(json['suggested_next_tool']),
      status: _string(json['status']),
      safeMediaHealthSummary: _map(json['safe_media_health_summary']),
      runtimeProjectionStatus: _string(json['runtime_projection_status']),
      workerMediaIssueCount: _int(json['worker_media_issue_count']),
      inconsistencies: _mapList(json['inconsistencies']),
    );
  }
}

class CanonicalObservabilityMetadata {
  const CanonicalObservabilityMetadata({
    required this.eventCount,
    required this.replayAvailable,
    required this.cacheHitStatus,
  });

  final int? eventCount;
  final bool? replayAvailable;
  final CanonicalCacheHitStatus cacheHitStatus;

  factory CanonicalObservabilityMetadata.fromJson(Object? payload) {
    final json = _map(payload);
    return CanonicalObservabilityMetadata(
      eventCount: _int(json['event_count']),
      replayAvailable: _bool(json['replay_available']),
      cacheHitStatus: CanonicalCacheHitStatus.fromJson(
        json['cache_hit_status'],
      ),
    );
  }
}

class CanonicalCacheHitStatus {
  const CanonicalCacheHitStatus({
    required this.preflight,
    required this.policy,
    required this.explanation,
  });

  final bool? preflight;
  final bool? policy;
  final bool? explanation;

  Map<String, bool?> get values => {
    'preflight': preflight,
    'policy': policy,
    'explanation': explanation,
  };

  factory CanonicalCacheHitStatus.fromJson(Object? payload) {
    final json = _map(payload);
    return CanonicalCacheHitStatus(
      preflight: _bool(json['preflight']),
      policy: _bool(json['policy']),
      explanation: _bool(json['explanation']),
    );
  }
}

class CanonicalDriftContext {
  const CanonicalDriftContext({
    required this.policyDriftState,
    required this.explanationDriftState,
  });

  final Map<String, dynamic>? policyDriftState;
  final Map<String, dynamic>? explanationDriftState;

  factory CanonicalDriftContext.fromJson(Object? payload) {
    final json = _map(payload);
    return CanonicalDriftContext(
      policyDriftState: _nullableMap(json['policy_drift_state']),
      explanationDriftState: _nullableMap(json['explanation_drift_state']),
    );
  }
}

class CanonicalUiHints {
  const CanonicalUiHints({
    required this.severityLevel,
    required this.recommendedViewMode,
  });

  final String? severityLevel;
  final String? recommendedViewMode;

  factory CanonicalUiHints.fromJson(Object? payload) {
    final json = _map(payload);
    return CanonicalUiHints(
      severityLevel: _string(json['severity_level']),
      recommendedViewMode: _string(json['recommended_view_mode']),
    );
  }
}

Map<String, dynamic> _map(Object? value) {
  if (value is Map<String, dynamic>) return Map<String, dynamic>.from(value);
  if (value is Map) return Map<String, dynamic>.from(value);
  return <String, dynamic>{};
}

Map<String, dynamic>? _nullableMap(Object? value) {
  if (value == null) return null;
  final map = _map(value);
  return map.isEmpty ? null : map;
}

List<Map<String, dynamic>> _mapList(Object? value) {
  if (value is Iterable) {
    return value
        .map(_map)
        .where((item) => item.isNotEmpty)
        .toList(growable: false);
  }
  final map = _map(value);
  return map.isEmpty
      ? const <Map<String, dynamic>>[]
      : <Map<String, dynamic>>[map];
}

Map<String, String?> _lookup(Object? value) {
  final map = _map(value);
  return map.map((key, value) => MapEntry(key, _string(value)));
}

List<String> _stringList(Object? value) {
  if (value is Iterable) {
    return value.map((item) => _string(item)).nonNulls.toList(growable: false);
  }
  final string = _string(value);
  return string == null ? const <String>[] : <String>[string];
}

String? _string(Object? value) {
  if (value == null) return null;
  final text = value.toString().trim();
  return text.isEmpty ? null : text;
}

int? _int(Object? value) {
  if (value is int) return value;
  if (value is num) return value.toInt();
  return int.tryParse(value?.toString() ?? '');
}

bool? _bool(Object? value) {
  if (value is bool) return value;
  final text = value?.toString().trim().toLowerCase();
  if (text == 'true' || text == '1' || text == 'yes') return true;
  if (text == 'false' || text == '0' || text == 'no') return false;
  return null;
}
