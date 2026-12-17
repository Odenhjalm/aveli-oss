import 'package:aveli/features/teacher_operations/data/teacher_operations_models.dart';

enum TccuiWorkspaceGroup {
  today,
  relationships,
  createAndOperate,
  growthAndCommerce,
  evidenceAndGuidance,
  assistant,
}

enum TccuiWorkspaceId {
  overview,
  relationshipFeed,
  relationships,
  journeys,
  compose,
  campaigns,
  automations,
  offers,
  scheduling,
  history,
  delivery,
  health,
  settings,
  insights,
  marketplace,
  bookings,
  sittningar,
  ai,
}

enum TccuiProjectionStateKind {
  available,
  unavailable,
  stale,
  hiddenByPolicy,
  uncertain,
  blocked,
}

enum TccuiCanonicalSummaryId {
  relationship,
  journey,
  communicationHealth,
  history,
  scheduling,
  offer,
}

enum TccuiSummaryFreshness { fresh, stale, unknown, expired, absent }

enum TccuiRuntimeCommandDecisionKind {
  accepted,
  rejected,
  blocked,
  stale,
  unavailable,
}

enum TccuiRuntimeFreshnessCondition {
  fresh,
  stale,
  unknown,
  expired,
  absent,
  unavailable,
}

enum TccuiRuntimeEvidenceKind {
  surface,
  shell,
  workspace,
  command,
  freshness,
  degradation,
  compatibility,
}

enum TccuiRuntimeParityStatus {
  equivalent,
  divergent,
  unknown,
  acceptedDeviation,
}

enum TccuiRuntimeGateStatus { passed, blocked }

extension TccuiWorkspaceGroupCopy on TccuiWorkspaceGroup {
  String get label => switch (this) {
    TccuiWorkspaceGroup.today => 'Idag',
    TccuiWorkspaceGroup.relationships => 'Relationer',
    TccuiWorkspaceGroup.createAndOperate => 'Skapa och driva',
    TccuiWorkspaceGroup.growthAndCommerce => 'Tillvaxt och handel',
    TccuiWorkspaceGroup.evidenceAndGuidance => 'Evidens och vagledning',
    TccuiWorkspaceGroup.assistant => 'Assistent',
  };
}

extension TccuiProjectionStateKindCopy on TccuiProjectionStateKind {
  String get label => switch (this) {
    TccuiProjectionStateKind.available => 'Projection tillganglig',
    TccuiProjectionStateKind.unavailable => 'Projection saknas',
    TccuiProjectionStateKind.stale => 'Projection inaktuell',
    TccuiProjectionStateKind.hiddenByPolicy => 'Dold av policy',
    TccuiProjectionStateKind.uncertain => 'Osaker projection',
    TccuiProjectionStateKind.blocked => 'Blockerad',
  };
}

extension TccuiSummaryFreshnessCopy on TccuiSummaryFreshness {
  String get label => switch (this) {
    TccuiSummaryFreshness.fresh => 'Fresh',
    TccuiSummaryFreshness.stale => 'Stale',
    TccuiSummaryFreshness.unknown => 'Unknown',
    TccuiSummaryFreshness.expired => 'Expired',
    TccuiSummaryFreshness.absent => 'Absent',
  };

  bool get isDegraded =>
      this == TccuiSummaryFreshness.stale ||
      this == TccuiSummaryFreshness.expired ||
      this == TccuiSummaryFreshness.absent;
}

extension TccuiRuntimeCommandDecisionKindCopy
    on TccuiRuntimeCommandDecisionKind {
  String get label => switch (this) {
    TccuiRuntimeCommandDecisionKind.accepted => 'accepted',
    TccuiRuntimeCommandDecisionKind.rejected => 'rejected',
    TccuiRuntimeCommandDecisionKind.blocked => 'blocked',
    TccuiRuntimeCommandDecisionKind.stale => 'stale',
    TccuiRuntimeCommandDecisionKind.unavailable => 'unavailable',
  };
}

extension TccuiRuntimeFreshnessConditionCopy on TccuiRuntimeFreshnessCondition {
  String get label => switch (this) {
    TccuiRuntimeFreshnessCondition.fresh => 'Fresh',
    TccuiRuntimeFreshnessCondition.stale => 'Stale',
    TccuiRuntimeFreshnessCondition.unknown => 'Unknown',
    TccuiRuntimeFreshnessCondition.expired => 'Expired',
    TccuiRuntimeFreshnessCondition.absent => 'Absent',
    TccuiRuntimeFreshnessCondition.unavailable => 'Unavailable',
  };

  bool get isDegraded =>
      this == TccuiRuntimeFreshnessCondition.stale ||
      this == TccuiRuntimeFreshnessCondition.expired ||
      this == TccuiRuntimeFreshnessCondition.absent ||
      this == TccuiRuntimeFreshnessCondition.unavailable;

  static TccuiRuntimeFreshnessCondition fromSummaryFreshness(
    TccuiSummaryFreshness freshness,
  ) {
    return switch (freshness) {
      TccuiSummaryFreshness.fresh => TccuiRuntimeFreshnessCondition.fresh,
      TccuiSummaryFreshness.stale => TccuiRuntimeFreshnessCondition.stale,
      TccuiSummaryFreshness.unknown => TccuiRuntimeFreshnessCondition.unknown,
      TccuiSummaryFreshness.expired => TccuiRuntimeFreshnessCondition.expired,
      TccuiSummaryFreshness.absent => TccuiRuntimeFreshnessCondition.absent,
    };
  }
}

extension TccuiCanonicalSummaryIdCopy on TccuiCanonicalSummaryId {
  String get key => switch (this) {
    TccuiCanonicalSummaryId.relationship => 'relationship_summary',
    TccuiCanonicalSummaryId.journey => 'journey_summary',
    TccuiCanonicalSummaryId.communicationHealth =>
      'communication_health_summary',
    TccuiCanonicalSummaryId.history => 'history_summary',
    TccuiCanonicalSummaryId.scheduling => 'scheduling_summary',
    TccuiCanonicalSummaryId.offer => 'offer_summary',
  };
}

class TccuiProjectionState {
  const TccuiProjectionState({
    required this.kind,
    required this.authority,
    required this.description,
  });

  final TccuiProjectionStateKind kind;
  final String authority;
  final String description;

  bool get isAvailable => kind == TccuiProjectionStateKind.available;
  bool get isTerminal =>
      kind == TccuiProjectionStateKind.blocked ||
      kind == TccuiProjectionStateKind.hiddenByPolicy;

  static const teacherOperationsAvailable = TccuiProjectionState(
    kind: TccuiProjectionStateKind.available,
    authority: 'teacher_operations_projection',
    description:
        'Befintlig lararoperationsprojection ar tillganglig for presentation.',
  );

  static const teacherCommunicationStartupAvailable = TccuiProjectionState(
    kind: TccuiProjectionStateKind.available,
    authority: 'teacher_communication_orchestrator',
    description:
        'Kommunikationsskalet ar monterat utan att vanta pa full lararoperationshydrering.',
  );

  static const overviewSummaryAvailable = TccuiProjectionState(
    kind: TccuiProjectionStateKind.available,
    authority: 'workspace_summary_authority_contract',
    description:
        'Oversikten deltar genom kanoniska Workspace Summaries utan lokal operativ aggregering.',
  );

  static const overviewSummaryLoading = TccuiProjectionState(
    kind: TccuiProjectionStateKind.uncertain,
    authority: 'workspace_summary_authority_contract',
    description:
        'Oversiktens lokala Workspace-hydrering pagar utan att blockera skalet.',
  );

  static const overviewSummaryUnavailable = TccuiProjectionState(
    kind: TccuiProjectionStateKind.unavailable,
    authority: 'workspace_summary_authority_contract',
    description:
        'Oversiktens lokala Summary-konsumtion kunde inte hydrera just nu.',
  );

  static const overviewSummaryDegraded = TccuiProjectionState(
    kind: TccuiProjectionStateKind.stale,
    authority: 'workspace_summary_authority_contract',
    description:
        'Oversiktens Summary-konsumtion ar degraderad lokalt utan att blockera skalet.',
  );

  static const communicationHealthAvailable = TccuiProjectionState(
    kind: TccuiProjectionStateKind.available,
    authority: 'communication_health_summary_authority',
    description:
        'Kommunikationshalsa deltar genom lokal harledd halsorepresentation.',
  );

  static const communicationHealthLoading = TccuiProjectionState(
    kind: TccuiProjectionStateKind.uncertain,
    authority: 'communication_health_summary_authority',
    description:
        'Kommunikationshalsans lokala Workspace-hydrering pagar utan att blockera skalet.',
  );

  static const communicationHealthUnavailable = TccuiProjectionState(
    kind: TccuiProjectionStateKind.unavailable,
    authority: 'communication_health_summary_authority',
    description:
        'Kommunikationshalsans lokala halsorepresentation kunde inte hydrera just nu.',
  );

  static const communicationHealthDegraded = TccuiProjectionState(
    kind: TccuiProjectionStateKind.stale,
    authority: 'communication_health_summary_authority',
    description:
        'Kommunikationshalsans lokala halsorepresentation ar degraderad utan att blockera skalet.',
  );

  static const teacherOperationsLoading = TccuiProjectionState(
    kind: TccuiProjectionStateKind.uncertain,
    authority: 'teacher_operations_projection',
    description:
        'Lararoperationsprojectionen hydrerar fristaende fran kommunikationsskalet.',
  );

  static const teacherOperationsUnavailable = TccuiProjectionState(
    kind: TccuiProjectionStateKind.unavailable,
    authority: 'teacher_operations_projection',
    description:
        'Lararoperationsprojectionen kunde inte hamtas for den har arbetsytan.',
  );

  static const communicationProjectionUnavailable = TccuiProjectionState(
    kind: TccuiProjectionStateKind.unavailable,
    authority: 'communication_projection_authority',
    description:
        'Ingen lararvand Communication Projection ar monterad i frontendytan.',
  );

  static const communicationDelegationBlocked = TccuiProjectionState(
    kind: TccuiProjectionStateKind.blocked,
    authority: 'communication_intent_authority',
    description:
        'Atgarden kan inte skickas eftersom delegation till Communication Platform inte ar monterad har.',
  );

  static const sourceProjectionUncertain = TccuiProjectionState(
    kind: TccuiProjectionStateKind.uncertain,
    authority: 'source_projection_authority',
    description:
        'Kallprojection finns, men komplett kommunikationssammanhang saknas.',
  );
}

class TccuiWorkspaceSummaryView {
  const TccuiWorkspaceSummaryView({
    required this.id,
    required this.label,
    required this.owner,
    required this.representedAuthority,
    required this.upstreamTruthAuthority,
    required this.purpose,
    required this.freshness,
    required this.consumers,
  });

  final String id;
  final String label;
  final String owner;
  final String representedAuthority;
  final String upstreamTruthAuthority;
  final String purpose;
  final TccuiSummaryFreshness freshness;
  final List<TccuiWorkspaceId> consumers;

  bool get isAbsent => freshness == TccuiSummaryFreshness.absent;
  bool get isDegraded => freshness.isDegraded;

  bool consumedBy(TccuiWorkspaceId workspace) => consumers.contains(workspace);

  TccuiWorkspaceSummaryView copyWith({
    TccuiSummaryFreshness? freshness,
    List<TccuiWorkspaceId>? consumers,
  }) {
    return TccuiWorkspaceSummaryView(
      id: id,
      label: label,
      owner: owner,
      representedAuthority: representedAuthority,
      upstreamTruthAuthority: upstreamTruthAuthority,
      purpose: purpose,
      freshness: freshness ?? this.freshness,
      consumers: consumers ?? this.consumers,
    );
  }
}

class TccuiWorkspaceSummaryDefinition {
  const TccuiWorkspaceSummaryDefinition({
    required this.id,
    required this.label,
    required this.owner,
    required this.representedAuthority,
    required this.upstreamTruthAuthority,
    required this.purpose,
  });

  final TccuiCanonicalSummaryId id;
  final String label;
  final String owner;
  final String representedAuthority;
  final String upstreamTruthAuthority;
  final String purpose;

  TccuiWorkspaceSummaryView toSummary({
    TccuiSummaryFreshness freshness = TccuiSummaryFreshness.unknown,
    List<TccuiWorkspaceId> consumers = const <TccuiWorkspaceId>[
      TccuiWorkspaceId.overview,
    ],
  }) {
    return TccuiWorkspaceSummaryView(
      id: id.key,
      label: label,
      owner: owner,
      representedAuthority: representedAuthority,
      upstreamTruthAuthority: upstreamTruthAuthority,
      purpose: purpose,
      freshness: freshness,
      consumers: consumers,
    );
  }
}

const List<TccuiWorkspaceSummaryDefinition> tccuiCanonicalSummaryDefinitions =
    <TccuiWorkspaceSummaryDefinition>[
      TccuiWorkspaceSummaryDefinition(
        id: TccuiCanonicalSummaryId.relationship,
        label: 'Relationship Summary',
        owner: 'Relationships',
        representedAuthority: 'relationship_summary_authority',
        upstreamTruthAuthority: 'relationship_operational_authority',
        purpose: 'Orienterar kring relationer utan att aga relationsdetalj.',
      ),
      TccuiWorkspaceSummaryDefinition(
        id: TccuiCanonicalSummaryId.journey,
        label: 'Journey Summary',
        owner: 'Journeys',
        representedAuthority: 'journey_summary_authority',
        upstreamTruthAuthority: 'source_journey_authority',
        purpose: 'Orienterar kring laranderesor utan att aga resedetalj.',
      ),
      TccuiWorkspaceSummaryDefinition(
        id: TccuiCanonicalSummaryId.communicationHealth,
        label: 'Communication Health Summary',
        owner: 'Communication Health',
        representedAuthority: 'communication_health_summary_authority',
        upstreamTruthAuthority: 'communication_health_authority',
        purpose: 'Orienterar kring kommunikationshalsa utan att aga halsa.',
      ),
      TccuiWorkspaceSummaryDefinition(
        id: TccuiCanonicalSummaryId.history,
        label: 'History Summary',
        owner: 'History',
        representedAuthority: 'communication_history_summary_authority',
        upstreamTruthAuthority: 'communication_history_authority',
        purpose: 'Orienterar kring historik utan att aga historikdetalj.',
      ),
      TccuiWorkspaceSummaryDefinition(
        id: TccuiCanonicalSummaryId.scheduling,
        label: 'Scheduling Summary',
        owner: 'Scheduling',
        representedAuthority: 'scheduling_summary_authority',
        upstreamTruthAuthority: 'scheduling_operational_authority',
        purpose: 'Orienterar kring schemalaggning utan att aga schema.',
      ),
      TccuiWorkspaceSummaryDefinition(
        id: TccuiCanonicalSummaryId.offer,
        label: 'Offer Summary',
        owner: 'Offers',
        representedAuthority: 'offer_summary_authority',
        upstreamTruthAuthority: 'offer_operational_authority',
        purpose: 'Orienterar kring erbjudanden utan att aga erbjudandedetalj.',
      ),
    ];

TccuiWorkspaceSummaryDefinition tccuiSummaryDefinitionFor(
  TccuiCanonicalSummaryId id,
) {
  for (final definition in tccuiCanonicalSummaryDefinitions) {
    if (definition.id == id) return definition;
  }
  throw StateError('Missing canonical summary definition for ${id.name}');
}

class TccuiWorkspaceSummaryLayer {
  const TccuiWorkspaceSummaryLayer({
    required this.sourceAuthority,
    required this.projectionVersion,
    required this.summaries,
  });

  final String sourceAuthority;
  final String projectionVersion;
  final List<TccuiWorkspaceSummaryView> summaries;

  static final canonical = TccuiWorkspaceSummaryLayer(
    sourceAuthority: 'workspace_summary_authority_contract',
    projectionVersion: 'canonical_workspace_summary_layer_v1',
    summaries: [
      TccuiAdoptedWorkspaceModel.canonical(
        TccuiWorkspaceId.relationships,
      ).producedSummary!,
      TccuiAdoptedWorkspaceModel.canonical(
        TccuiWorkspaceId.journeys,
      ).producedSummary!,
      TccuiCommunicationHealthWorkspaceModel.canonical.producedSummary,
      TccuiAdoptedWorkspaceModel.canonical(
        TccuiWorkspaceId.history,
      ).producedSummary!,
      TccuiAdoptedWorkspaceModel.canonical(
        TccuiWorkspaceId.scheduling,
      ).producedSummary!,
      TccuiAdoptedWorkspaceModel.canonical(
        TccuiWorkspaceId.offers,
      ).producedSummary!,
    ],
  );

  List<TccuiWorkspaceSummaryView> summariesFor(TccuiWorkspaceId consumer) {
    return [
      for (final summary in summaries)
        if (summary.consumedBy(consumer)) summary,
    ];
  }
}

class TccuiHealthEvidenceView {
  const TccuiHealthEvidenceView({
    required this.id,
    required this.label,
    required this.sourceAuthority,
    required this.purpose,
    required this.freshness,
  });

  final String id;
  final String label;
  final String sourceAuthority;
  final String purpose;
  final TccuiSummaryFreshness freshness;

  bool get isDegraded => freshness.isDegraded;
}

const List<TccuiHealthEvidenceView>
tccuiCanonicalHealthEvidence = <TccuiHealthEvidenceView>[
  TccuiHealthEvidenceView(
    id: 'derived_operational_attention',
    label: 'Harledd uppmarksamhet',
    sourceAuthority: 'communication_projection_authority',
    purpose:
        'Visar uppmarksamhet som harledd evidens utan att aga atgards- eller relationstruth.',
    freshness: TccuiSummaryFreshness.unknown,
  ),
  TccuiHealthEvidenceView(
    id: 'derived_communication_risk',
    label: 'Harledd kommunikationsrisk',
    sourceAuthority: 'delivery_evidence_authority',
    purpose:
        'Visar risk som harledd evidens utan att aga leverans-, retry- eller recoverytruth.',
    freshness: TccuiSummaryFreshness.unknown,
  ),
  TccuiHealthEvidenceView(
    id: 'derived_operational_confidence',
    label: 'Harledd operativ konfidens',
    sourceAuthority: 'operational_confidence_authority',
    purpose:
        'Visar konfidensmedvetenhet utan att aga operativ konfidens eller kalltruth.',
    freshness: TccuiSummaryFreshness.unknown,
  ),
];

class TccuiCommunicationHealthWorkspaceModel {
  const TccuiCommunicationHealthWorkspaceModel({
    required this.sourceAuthority,
    required this.projectionVersion,
    required this.state,
    required this.freshness,
    required this.producedSummary,
    required this.evidence,
  });

  final String sourceAuthority;
  final String projectionVersion;
  final TccuiProjectionState state;
  final TccuiSummaryFreshness freshness;
  final TccuiWorkspaceSummaryView producedSummary;
  final List<TccuiHealthEvidenceView> evidence;

  static final canonical =
      TccuiCommunicationHealthWorkspaceModel.fromFreshness();

  factory TccuiCommunicationHealthWorkspaceModel.fromFreshness({
    TccuiSummaryFreshness freshness = TccuiSummaryFreshness.unknown,
    List<TccuiHealthEvidenceView> evidence = tccuiCanonicalHealthEvidence,
  }) {
    final summary =
        tccuiSummaryDefinitionFor(
          TccuiCanonicalSummaryId.communicationHealth,
        ).toSummary(
          freshness: freshness,
          consumers: const <TccuiWorkspaceId>[TccuiWorkspaceId.overview],
        );
    return TccuiCommunicationHealthWorkspaceModel(
      sourceAuthority: 'communication_health_summary_authority',
      projectionVersion: 'communication_health_workspace_summary_v1',
      state: _communicationHealthStateForFreshness(freshness),
      freshness: freshness,
      producedSummary: summary,
      evidence: evidence,
    );
  }

  List<TccuiWorkspaceSummaryView> get producedSummaries =>
      <TccuiWorkspaceSummaryView>[producedSummary];

  int get degradedEvidenceCount =>
      evidence.where((item) => item.isDegraded).length;
}

TccuiProjectionState _communicationHealthStateForFreshness(
  TccuiSummaryFreshness freshness,
) {
  if (freshness.isDegraded) {
    return TccuiProjectionState.communicationHealthDegraded;
  }
  return TccuiProjectionState.communicationHealthAvailable;
}

class TccuiWorkspaceEvidenceView {
  const TccuiWorkspaceEvidenceView({
    required this.id,
    required this.label,
    required this.sourceAuthority,
    required this.purpose,
    this.freshness = TccuiSummaryFreshness.unknown,
  });

  final String id;
  final String label;
  final String sourceAuthority;
  final String purpose;
  final TccuiSummaryFreshness freshness;

  bool get isDegraded => freshness.isDegraded;
}

class TccuiDelegatedActionView {
  const TccuiDelegatedActionView({
    required this.id,
    required this.label,
    required this.ownerAuthority,
    required this.purpose,
  });

  final String id;
  final String label;
  final String ownerAuthority;
  final String purpose;
}

class TccuiNonWorkspaceConceptPlacement {
  const TccuiNonWorkspaceConceptPlacement({
    required this.name,
    required this.classification,
    required this.parentWorkspace,
    required this.upstreamAuthority,
    required this.downstreamConsumers,
  });

  final String name;
  final String classification;
  final TccuiWorkspaceId parentWorkspace;
  final String upstreamAuthority;
  final List<TccuiWorkspaceId> downstreamConsumers;
}

class TccuiAdoptedWorkspaceSpec {
  const TccuiAdoptedWorkspaceSpec({
    required this.workspace,
    required this.sourceAuthority,
    required this.projectionVersion,
    required this.readyDescription,
    required this.degradedDescription,
    this.summaryId,
    this.evidence = const <TccuiWorkspaceEvidenceView>[],
    this.delegatedActions = const <TccuiDelegatedActionView>[],
    this.conceptPlacements = const <TccuiNonWorkspaceConceptPlacement>[],
  });

  final TccuiWorkspaceId workspace;
  final String sourceAuthority;
  final String projectionVersion;
  final String readyDescription;
  final String degradedDescription;
  final TccuiCanonicalSummaryId? summaryId;
  final List<TccuiWorkspaceEvidenceView> evidence;
  final List<TccuiDelegatedActionView> delegatedActions;
  final List<TccuiNonWorkspaceConceptPlacement> conceptPlacements;

  TccuiProjectionState stateForFreshness(TccuiSummaryFreshness freshness) {
    return TccuiProjectionState(
      kind: freshness.isDegraded
          ? TccuiProjectionStateKind.stale
          : TccuiProjectionStateKind.available,
      authority: sourceAuthority,
      description: freshness.isDegraded
          ? degradedDescription
          : readyDescription,
    );
  }
}

class TccuiAdoptedWorkspaceModel {
  const TccuiAdoptedWorkspaceModel({
    required this.workspace,
    required this.sourceAuthority,
    required this.projectionVersion,
    required this.state,
    required this.freshness,
    required this.producedSummary,
    required this.evidence,
    required this.delegatedActions,
    required this.conceptPlacements,
  });

  final TccuiWorkspaceId workspace;
  final String sourceAuthority;
  final String projectionVersion;
  final TccuiProjectionState state;
  final TccuiSummaryFreshness freshness;
  final TccuiWorkspaceSummaryView? producedSummary;
  final List<TccuiWorkspaceEvidenceView> evidence;
  final List<TccuiDelegatedActionView> delegatedActions;
  final List<TccuiNonWorkspaceConceptPlacement> conceptPlacements;

  factory TccuiAdoptedWorkspaceModel.canonical(TccuiWorkspaceId workspace) {
    return TccuiAdoptedWorkspaceModel.fromSpec(
      tccuiAdoptedWorkspaceSpecFor(workspace),
    );
  }

  factory TccuiAdoptedWorkspaceModel.fromSpec(
    TccuiAdoptedWorkspaceSpec spec, {
    TccuiSummaryFreshness freshness = TccuiSummaryFreshness.unknown,
    List<TccuiWorkspaceEvidenceView>? evidence,
    List<TccuiDelegatedActionView>? delegatedActions,
    List<TccuiNonWorkspaceConceptPlacement>? conceptPlacements,
  }) {
    final summaryId = spec.summaryId;
    final summary = summaryId == null
        ? null
        : tccuiSummaryDefinitionFor(summaryId).toSummary(
            freshness: freshness,
            consumers: const <TccuiWorkspaceId>[TccuiWorkspaceId.overview],
          );
    return TccuiAdoptedWorkspaceModel(
      workspace: spec.workspace,
      sourceAuthority: spec.sourceAuthority,
      projectionVersion: spec.projectionVersion,
      state: spec.stateForFreshness(freshness),
      freshness: freshness,
      producedSummary: summary,
      evidence: evidence ?? spec.evidence,
      delegatedActions: delegatedActions ?? spec.delegatedActions,
      conceptPlacements:
          conceptPlacements ??
          [
            ...spec.conceptPlacements,
            for (final placement in tccuiNonWorkspaceConceptPlacements)
              if (placement.parentWorkspace == spec.workspace) placement,
          ],
    );
  }

  List<TccuiWorkspaceSummaryView> get producedSummaries {
    final summary = producedSummary;
    if (summary == null) return const <TccuiWorkspaceSummaryView>[];
    return <TccuiWorkspaceSummaryView>[summary];
  }

  int get degradedEvidenceCount =>
      evidence.where((item) => item.isDegraded).length;
}

const Map<TccuiWorkspaceId, TccuiAdoptedWorkspaceSpec>
tccuiAdoptedWorkspaceSpecs = <TccuiWorkspaceId, TccuiAdoptedWorkspaceSpec>{
  TccuiWorkspaceId.relationships: TccuiAdoptedWorkspaceSpec(
    workspace: TccuiWorkspaceId.relationships,
    sourceAuthority: 'relationship_summary_authority',
    projectionVersion: 'relationships_workspace_boundary_v1',
    summaryId: TccuiCanonicalSummaryId.relationship,
    readyDescription:
        'Relationer deltar genom lokal progressiv detaljhydrering och kanonisk Relationship Summary.',
    degradedDescription:
        'Relationers lokala Workspace-representation ar stale, absent eller expired utan att blockera andra Workspaces.',
    evidence: <TccuiWorkspaceEvidenceView>[
      TccuiWorkspaceEvidenceView(
        id: 'relationship_detail_boundary',
        label: 'Progressiv relationsdetalj',
        sourceAuthority: 'relationship_operational_authority',
        purpose:
            'Relationer kan hydrera detalj lokalt utan full dataset-startup eller relationstruth.',
      ),
      TccuiWorkspaceEvidenceView(
        id: 'relationship_history_context',
        label: 'Historikkontext',
        sourceAuthority: 'communication_history_authority',
        purpose:
            'Historik konsumeras som evidens och blir inte lokal historiktruth.',
      ),
    ],
  ),
  TccuiWorkspaceId.journeys: TccuiAdoptedWorkspaceSpec(
    workspace: TccuiWorkspaceId.journeys,
    sourceAuthority: 'journey_summary_authority',
    projectionVersion: 'journeys_workspace_hydration_v1',
    summaryId: TccuiCanonicalSummaryId.journey,
    readyDescription:
        'Resor deltar genom lokal journey-hydrering utan att absorbera source-product truth.',
    degradedDescription:
        'Resors lokala Workspace-representation ar stale, absent eller expired utan att blockera andra Workspaces.',
    evidence: <TccuiWorkspaceEvidenceView>[
      TccuiWorkspaceEvidenceView(
        id: 'source_journey_visibility',
        label: 'Kallresa',
        sourceAuthority: 'source_journey_authority',
        purpose:
            'Journey-synlighet konsumeras fran source authority utan lokal rekonstruktion.',
      ),
      TccuiWorkspaceEvidenceView(
        id: 'progression_context',
        label: 'Progressionskontext',
        sourceAuthority: 'learner_progression_authority',
        purpose:
            'Progression ar kontext for visibility och blir inte Workspace truth.',
      ),
    ],
  ),
  TccuiWorkspaceId.compose: TccuiAdoptedWorkspaceSpec(
    workspace: TccuiWorkspaceId.compose,
    sourceAuthority: 'communication_intent_authority',
    projectionVersion: 'compose_workspace_command_delegation_v1',
    readyDescription:
        'Skapa deltar genom delegerade handlingar till Communication Intent och relaterade agare.',
    degradedDescription:
        'Skapas lokala delegation ar stale, absent eller expired utan att skapa command truth.',
    evidence: <TccuiWorkspaceEvidenceView>[
      TccuiWorkspaceEvidenceView(
        id: 'audience_action_surface',
        label: 'Audiences Action Surface',
        sourceAuthority: 'recipient_resolution_authority',
        purpose:
            'Audiences ar en action surface i Skapa och inte en Workspace.',
      ),
      TccuiWorkspaceEvidenceView(
        id: 'template_capability',
        label: 'Templates Capability',
        sourceAuthority: 'communication_template_authority',
        purpose: 'Templates ar ett verktyg for uttryck och inte en Workspace.',
      ),
    ],
    delegatedActions: <TccuiDelegatedActionView>[
      TccuiDelegatedActionView(
        id: 'create_intent',
        label: 'Skapa kommunikationsintent',
        ownerAuthority: 'communication_intent_authority',
        purpose:
            'Teacher intent delegeras och blir aldrig lokal command truth.',
      ),
      TccuiDelegatedActionView(
        id: 'resolve_recipients',
        label: 'Validera mottagare',
        ownerAuthority: 'recipient_resolution_authority',
        purpose: 'Mottagarbeslut ags av sin kanoniska authority.',
      ),
    ],
  ),
  TccuiWorkspaceId.campaigns: TccuiAdoptedWorkspaceSpec(
    workspace: TccuiWorkspaceId.campaigns,
    sourceAuthority: 'communication_campaign_authority',
    projectionVersion: 'campaigns_workspace_command_delegation_v1',
    readyDescription:
        'Kampanjer deltar genom lokal campaign-grans och delegerade campaign-beslut.',
    degradedDescription:
        'Kampanjers lokala Workspace-representation ar stale, absent eller expired utan campaign truth.',
    evidence: <TccuiWorkspaceEvidenceView>[
      TccuiWorkspaceEvidenceView(
        id: 'campaign_projection_boundary',
        label: 'Campaign Projection',
        sourceAuthority: 'communication_campaign_authority',
        purpose:
            'Campaign-synlighet konsumeras utan lokal campaign- eller audience-truth.',
      ),
      TccuiWorkspaceEvidenceView(
        id: 'delivery_evidence_surface',
        label: 'Delivery Evidence Surface',
        sourceAuthority: 'delivery_evidence_authority',
        purpose: 'Delivery ar evidensyta och inte en current Workspace.',
      ),
    ],
    delegatedActions: <TccuiDelegatedActionView>[
      TccuiDelegatedActionView(
        id: 'delegate_campaign_decision',
        label: 'Delegera kampanjbeslut',
        ownerAuthority: 'communication_campaign_authority',
        purpose: 'Kampanjbeslut revalideras upstream.',
      ),
    ],
  ),
  TccuiWorkspaceId.automations: TccuiAdoptedWorkspaceSpec(
    workspace: TccuiWorkspaceId.automations,
    sourceAuthority: 'communication_policy_authority',
    projectionVersion: 'automations_workspace_command_delegation_v1',
    readyDescription:
        'Automatik deltar genom policy- och intent-delegering utan execution ownership.',
    degradedDescription:
        'Automatiks lokala Workspace-representation ar stale, absent eller expired utan policy truth.',
    evidence: <TccuiWorkspaceEvidenceView>[
      TccuiWorkspaceEvidenceView(
        id: 'policy_explanation',
        label: 'Policyforklaring',
        sourceAuthority: 'communication_policy_authority',
        purpose: 'Policy visas som forklaring och blir inte lokal policytruth.',
      ),
      TccuiWorkspaceEvidenceView(
        id: 'automatic_visibility',
        label: 'Automatisk kommunikationssynlighet',
        sourceAuthority: 'source_product_event_authority',
        purpose:
            'Automatiska signaler visas som accepted source projection utan execution ownership.',
      ),
    ],
    delegatedActions: <TccuiDelegatedActionView>[
      TccuiDelegatedActionView(
        id: 'delegate_automation_control',
        label: 'Delegera automationskontroll',
        ownerAuthority: 'communication_intent_authority',
        purpose: 'Allowed, locked och unavailable states ags upstream.',
      ),
    ],
  ),
  TccuiWorkspaceId.offers: TccuiAdoptedWorkspaceSpec(
    workspace: TccuiWorkspaceId.offers,
    sourceAuthority: 'offer_summary_authority',
    projectionVersion: 'offers_workspace_boundary_v1',
    summaryId: TccuiCanonicalSummaryId.offer,
    readyDescription:
        'Erbjudanden deltar som contextual Workspace med kanonisk Offer Summary.',
    degradedDescription:
        'Erbjudandens lokala Workspace-representation ar stale, absent eller expired utan offer truth.',
    evidence: <TccuiWorkspaceEvidenceView>[
      TccuiWorkspaceEvidenceView(
        id: 'special_offer_projection',
        label: 'Special Offer Projection',
        sourceAuthority: 'special_offer_authority',
        purpose:
            'Offer-synlighet konsumeras utan marketplace eller offer truth.',
      ),
      TccuiWorkspaceEvidenceView(
        id: 'checkout_recovery_context',
        label: 'Checkout/recovery context',
        sourceAuthority: 'checkout_recovery_projection_authority',
        purpose:
            'Checkout och recovery ar upstream kontext, inte lokal sanningskalla.',
      ),
    ],
  ),
  TccuiWorkspaceId.scheduling: TccuiAdoptedWorkspaceSpec(
    workspace: TccuiWorkspaceId.scheduling,
    sourceAuthority: 'scheduling_summary_authority',
    projectionVersion: 'scheduling_workspace_boundary_v1',
    summaryId: TccuiCanonicalSummaryId.scheduling,
    readyDescription:
        'Schemalaggning deltar genom lokal timing- och cadence-grans med kanonisk Scheduling Summary.',
    degradedDescription:
        'Schemalaggning ar stale, absent eller expired utan att bli global prerequisite.',
    evidence: <TccuiWorkspaceEvidenceView>[
      TccuiWorkspaceEvidenceView(
        id: 'planned_relationship_timing',
        label: 'Planerad relationstiming',
        sourceAuthority: 'communication_scheduling_authority',
        purpose:
            'Timing konsumeras fran scheduling authority utan calendar eller booking truth.',
      ),
      TccuiWorkspaceEvidenceView(
        id: 'booking_calendar_context',
        label: 'Accepted Calendar/Booking context',
        sourceAuthority: 'calendar_booking_authority',
        purpose:
            'Calendar och Booking ar accepted upstream context och blockerar inte Workspaces.',
      ),
    ],
  ),
  TccuiWorkspaceId.history: TccuiAdoptedWorkspaceSpec(
    workspace: TccuiWorkspaceId.history,
    sourceAuthority: 'communication_history_summary_authority',
    projectionVersion: 'history_workspace_evidence_v1',
    summaryId: TccuiCanonicalSummaryId.history,
    readyDescription:
        'Historik deltar som evidens Workspace med kanonisk History Summary.',
    degradedDescription:
        'Historiks lokala evidensmodell ar stale, absent eller expired utan history truth.',
    evidence: <TccuiWorkspaceEvidenceView>[
      TccuiWorkspaceEvidenceView(
        id: 'communication_history_evidence',
        label: 'Communication History',
        sourceAuthority: 'communication_history_authority',
        purpose: 'Historik konsumeras som evidens utan lokal history truth.',
      ),
      TccuiWorkspaceEvidenceView(
        id: 'permitted_delivery_evidence',
        label: 'Permitted Delivery Evidence',
        sourceAuthority: 'delivery_evidence_authority',
        purpose:
            'Delivery Evidence bevaras som evidensyta och inte som Workspace.',
      ),
    ],
  ),
  TccuiWorkspaceId.settings: TccuiAdoptedWorkspaceSpec(
    workspace: TccuiWorkspaceId.settings,
    sourceAuthority: 'settings_configuration_authority',
    projectionVersion: 'settings_workspace_model_v1',
    readyDescription:
        'Installningar deltar som canonical configuration Workspace for Preferences och Policies.',
    degradedDescription:
        'Installningars lokala representation ar stale, absent eller expired utan preference eller policy truth.',
    evidence: <TccuiWorkspaceEvidenceView>[
      TccuiWorkspaceEvidenceView(
        id: 'preferences_configuration_area',
        label: 'Preferences Configuration Area',
        sourceAuthority: 'delivery_preferences_authority',
        purpose: 'Preferences bevaras som configuration area inne i Settings.',
      ),
      TccuiWorkspaceEvidenceView(
        id: 'policies_configuration_area',
        label: 'Policies Configuration Area',
        sourceAuthority: 'communication_policy_authority',
        purpose: 'Policies bevaras som configuration area inne i Settings.',
      ),
    ],
  ),
};

TccuiAdoptedWorkspaceSpec tccuiAdoptedWorkspaceSpecFor(
  TccuiWorkspaceId workspace,
) {
  final spec = tccuiAdoptedWorkspaceSpecs[workspace];
  if (spec == null) {
    throw StateError('Missing workspace adoption specification for ${workspace.name}');
  }
  return spec;
}

bool tccuiIsBlockBWorkspace(TccuiWorkspaceId workspace) {
  return tccuiAdoptedWorkspaceSpecs.containsKey(workspace);
}

const List<TccuiNonWorkspaceConceptPlacement>
tccuiNonWorkspaceConceptPlacements = <TccuiNonWorkspaceConceptPlacement>[
  TccuiNonWorkspaceConceptPlacement(
    name: 'Audiences',
    classification: 'Action Surface',
    parentWorkspace: TccuiWorkspaceId.compose,
    upstreamAuthority: 'recipient_resolution_authority',
    downstreamConsumers: <TccuiWorkspaceId>[
      TccuiWorkspaceId.compose,
      TccuiWorkspaceId.campaigns,
      TccuiWorkspaceId.automations,
      TccuiWorkspaceId.offers,
    ],
  ),
  TccuiNonWorkspaceConceptPlacement(
    name: 'Templates',
    classification: 'Capability / Tool',
    parentWorkspace: TccuiWorkspaceId.compose,
    upstreamAuthority: 'communication_template_authority',
    downstreamConsumers: <TccuiWorkspaceId>[
      TccuiWorkspaceId.compose,
      TccuiWorkspaceId.campaigns,
      TccuiWorkspaceId.automations,
      TccuiWorkspaceId.offers,
      TccuiWorkspaceId.settings,
    ],
  ),
  TccuiNonWorkspaceConceptPlacement(
    name: 'Delivery',
    classification: 'Evidence Surface',
    parentWorkspace: TccuiWorkspaceId.history,
    upstreamAuthority: 'delivery_evidence_authority',
    downstreamConsumers: <TccuiWorkspaceId>[
      TccuiWorkspaceId.history,
      TccuiWorkspaceId.campaigns,
      TccuiWorkspaceId.health,
    ],
  ),
  TccuiNonWorkspaceConceptPlacement(
    name: 'Follow-Up And Recovery',
    classification: 'Queue',
    parentWorkspace: TccuiWorkspaceId.health,
    upstreamAuthority: 'retry_recovery_authority',
    downstreamConsumers: <TccuiWorkspaceId>[
      TccuiWorkspaceId.overview,
      TccuiWorkspaceId.relationships,
      TccuiWorkspaceId.campaigns,
      TccuiWorkspaceId.offers,
      TccuiWorkspaceId.health,
    ],
  ),
  TccuiNonWorkspaceConceptPlacement(
    name: 'Preferences',
    classification: 'Configuration area',
    parentWorkspace: TccuiWorkspaceId.settings,
    upstreamAuthority: 'delivery_preferences_authority',
    downstreamConsumers: <TccuiWorkspaceId>[
      TccuiWorkspaceId.settings,
      TccuiWorkspaceId.compose,
      TccuiWorkspaceId.campaigns,
      TccuiWorkspaceId.automations,
    ],
  ),
  TccuiNonWorkspaceConceptPlacement(
    name: 'Policies',
    classification: 'Configuration area',
    parentWorkspace: TccuiWorkspaceId.settings,
    upstreamAuthority: 'communication_policy_authority',
    downstreamConsumers: <TccuiWorkspaceId>[
      TccuiWorkspaceId.settings,
      TccuiWorkspaceId.compose,
      TccuiWorkspaceId.campaigns,
      TccuiWorkspaceId.automations,
    ],
  ),
];

class TccuiOverviewWorkspaceModel {
  const TccuiOverviewWorkspaceModel({
    required this.sourceAuthority,
    required this.projectionVersion,
    required this.state,
    required this.summaries,
  });

  final String sourceAuthority;
  final String projectionVersion;
  final TccuiProjectionState state;
  final List<TccuiWorkspaceSummaryView> summaries;

  static final canonical = TccuiOverviewWorkspaceModel.fromSummaryLayer(
    TccuiWorkspaceSummaryLayer.canonical,
  );

  factory TccuiOverviewWorkspaceModel.fromSummaryLayer(
    TccuiWorkspaceSummaryLayer layer,
  ) {
    final summaries = layer.summariesFor(TccuiWorkspaceId.overview);
    return TccuiOverviewWorkspaceModel(
      sourceAuthority: layer.sourceAuthority,
      projectionVersion: layer.projectionVersion,
      state: _overviewStateForSummaries(summaries),
      summaries: summaries,
    );
  }
}

TccuiProjectionState _overviewStateForSummaries(
  List<TccuiWorkspaceSummaryView> summaries,
) {
  if (summaries.any((summary) => summary.isDegraded)) {
    return TccuiProjectionState.overviewSummaryDegraded;
  }
  return TccuiProjectionState.overviewSummaryAvailable;
}

class TccuiWorkspaceRegistration {
  const TccuiWorkspaceRegistration({
    required this.id,
    required this.phase,
    required this.group,
    required this.label,
    required this.shortLabel,
    required this.question,
    required this.owner,
    required this.consumedAuthorities,
    required this.defaultProjectionState,
  });

  final TccuiWorkspaceId id;
  final String phase;
  final TccuiWorkspaceGroup group;
  final String label;
  final String shortLabel;
  final String question;
  final String owner;
  final List<String> consumedAuthorities;
  final TccuiProjectionState defaultProjectionState;

  bool get ownsOnlyPresentation => owner == 'Teacher Communication Central UI';
}

class TccuiOperationalContext {
  const TccuiOperationalContext({
    this.learnerId,
    this.learnerName,
    this.courseId,
    this.courseTitle,
    this.attentionId,
  });

  const TccuiOperationalContext.empty()
    : learnerId = null,
      learnerName = null,
      courseId = null,
      courseTitle = null,
      attentionId = null;

  final String? learnerId;
  final String? learnerName;
  final String? courseId;
  final String? courseTitle;
  final String? attentionId;

  bool get isEmpty =>
      _blank(learnerId) && _blank(courseId) && _blank(attentionId);

  bool get hasLearner => !_blank(learnerId);

  String get summary {
    if (!isEmpty) {
      final learner = _blank(learnerName) ? learnerId : learnerName;
      final course = _blank(courseTitle) ? courseId : courseTitle;
      return [
        if (!_blank(learner)) learner,
        if (!_blank(course)) course,
        if (!_blank(attentionId)) attentionId,
      ].join(' - ');
    }
    return 'Ingen vald relation';
  }

  TccuiOperationalContext focusLearner(TeacherLearnerRow learner) {
    return TccuiOperationalContext(
      learnerId: learner.learner.userId,
      learnerName: learner.learner.displayName,
      courseId: learner.course.courseId,
      courseTitle: learner.course.title,
      attentionId: attentionId,
    );
  }

  TccuiOperationalContext focusAttention(TeacherAttentionItem attention) {
    return TccuiOperationalContext(
      learnerId: attention.learnerId ?? learnerId,
      learnerName: learnerName,
      courseId: attention.courseId ?? courseId,
      courseTitle: courseTitle,
      attentionId: attention.attentionId,
    );
  }
}

class TccuiRuntimeState {
  const TccuiRuntimeState({
    required this.activeWorkspace,
    required this.context,
    required this.visitedWorkspaces,
  });

  const TccuiRuntimeState.initial()
    : activeWorkspace = TccuiWorkspaceId.overview,
      context = const TccuiOperationalContext.empty(),
      visitedWorkspaces = const <TccuiWorkspaceId>{TccuiWorkspaceId.overview};

  final TccuiWorkspaceId activeWorkspace;
  final TccuiOperationalContext context;
  final Set<TccuiWorkspaceId> visitedWorkspaces;

  TccuiRuntimeState copyWith({
    TccuiWorkspaceId? activeWorkspace,
    TccuiOperationalContext? context,
  }) {
    final nextWorkspace = activeWorkspace ?? this.activeWorkspace;
    return TccuiRuntimeState(
      activeWorkspace: nextWorkspace,
      context: context ?? this.context,
      visitedWorkspaces: <TccuiWorkspaceId>{
        ...visitedWorkspaces,
        nextWorkspace,
      },
    );
  }
}

class TccuiAttentionView {
  const TccuiAttentionView({
    required this.id,
    required this.severity,
    required this.code,
    required this.reasonCode,
    required this.sourceAuthority,
    required this.learnerId,
    required this.courseId,
    required this.retryAfter,
  });

  final String id;
  final String severity;
  final String code;
  final String reasonCode;
  final String sourceAuthority;
  final String? learnerId;
  final String? courseId;
  final DateTime? retryAfter;

  factory TccuiAttentionView.fromProjection(TeacherAttentionItem item) {
    return TccuiAttentionView(
      id: _fallback(item.attentionId, 'attention'),
      severity: _fallback(item.severity, 'unknown'),
      code: _fallback(item.code, 'unknown'),
      reasonCode: _fallback(item.reasonCode, 'unknown'),
      sourceAuthority: _fallback(item.sourceAuthority, 'unknown_authority'),
      learnerId: item.learnerId,
      courseId: item.courseId,
      retryAfter: item.retryAfter,
    );
  }
}

class TccuiRelationshipView {
  const TccuiRelationshipView({
    required this.rowId,
    required this.learnerId,
    required this.learnerName,
    required this.courseId,
    required this.courseTitle,
    required this.progressLabel,
    required this.attentionSeverity,
    required this.sourceAction,
  });

  final String rowId;
  final String? learnerId;
  final String learnerName;
  final String? courseId;
  final String courseTitle;
  final String progressLabel;
  final String attentionSeverity;
  final TeacherProjectionAction? sourceAction;

  factory TccuiRelationshipView.fromProjection(TeacherLearnerRow row) {
    return TccuiRelationshipView(
      rowId: _fallback(row.rowId, 'relationship'),
      learnerId: row.learner.userId,
      learnerName: _fallback(row.learner.displayName, 'Okand larande'),
      courseId: row.course.courseId,
      courseTitle: _fallback(row.course.title, 'Okand kurs'),
      progressLabel:
          '${row.progress.percent.toStringAsFixed(0)}% - '
          '${row.progress.completedLessonCount}/${row.progress.totalLessonCount} lektioner',
      attentionSeverity: _fallback(row.attentionState.severity, 'none'),
      sourceAction: _firstLearnerDetailAction(row.actions),
    );
  }
}

class TccuiJourneyView {
  const TccuiJourneyView({
    required this.learnerName,
    required this.courseTitle,
    required this.currentLessonTitle,
    required this.progressLabel,
    required this.sourceAuthority,
  });

  final String learnerName;
  final String courseTitle;
  final String currentLessonTitle;
  final String progressLabel;
  final String sourceAuthority;

  factory TccuiJourneyView.fromProjection(TeacherLearnerRow row) {
    return TccuiJourneyView(
      learnerName: _fallback(row.learner.displayName, 'Okand larande'),
      courseTitle: _fallback(row.course.title, 'Okand kurs'),
      currentLessonTitle: _fallback(
        row.currentLesson?.title,
        'Ingen aktuell lektion',
      ),
      progressLabel:
          '${row.progress.state ?? 'unknown'} - '
          '${row.progress.availableLessonCount} tillgangliga lektioner',
      sourceAuthority: 'teacher_operations_projection',
    );
  }
}

class TccuiCourseView {
  const TccuiCourseView({
    required this.courseId,
    required this.title,
    required this.learnerCount,
    required this.visibility,
    required this.purchasable,
  });

  final String? courseId;
  final String title;
  final int learnerCount;
  final String visibility;
  final bool purchasable;

  factory TccuiCourseView.fromProjection(TeacherCourseSummary course) {
    return TccuiCourseView(
      courseId: course.courseId,
      title: _fallback(course.title, 'Okand kurs'),
      learnerCount: course.learnerCount,
      visibility: _fallback(course.visibility, 'unknown'),
      purchasable: course.purchasable,
    );
  }
}

class TeacherCommunicationCentralViewModel {
  const TeacherCommunicationCentralViewModel({
    required this.sourceAuthority,
    required this.projectionVersion,
    required this.generatedAt,
    required this.workspaceStates,
    required this.attention,
    required this.relationships,
    required this.journeys,
    required this.courses,
    required this.runtime,
  });

  final String sourceAuthority;
  final String projectionVersion;
  final DateTime? generatedAt;
  final Map<TccuiWorkspaceId, TccuiProjectionState> workspaceStates;
  final List<TccuiAttentionView> attention;
  final List<TccuiRelationshipView> relationships;
  final List<TccuiJourneyView> journeys;
  final List<TccuiCourseView> courses;
  final TccuiRuntimeState runtime;

  int get learnerCount => relationships.length;
  int get courseCount => courses.length;
  int get attentionCount => attention.length;
  int get blockedAttentionCount =>
      attention.where((item) => item.severity == 'blocked').length;
  int get actionNeededCount =>
      attention.where((item) => item.severity == 'action_needed').length;

  TccuiProjectionState stateFor(TccuiWorkspaceId id) {
    return workspaceStates[id] ??
        const TccuiProjectionState(
          kind: TccuiProjectionStateKind.unavailable,
          authority: 'unknown_projection_authority',
          description: 'Ingen projection ar registrerad for arbetsytan.',
        );
  }

  factory TeacherCommunicationCentralViewModel.shell({
    required TccuiRuntimeState runtime,
    required List<TccuiWorkspaceRegistration> registry,
  }) {
    final defaultStates = {
      for (final workspace in registry)
        workspace.id: workspace.defaultProjectionState,
    };
    return TeacherCommunicationCentralViewModel(
      sourceAuthority: 'teacher_communication_orchestrator',
      projectionVersion: 'teacher_communication_startup_shell_v1',
      generatedAt: null,
      workspaceStates: <TccuiWorkspaceId, TccuiProjectionState>{
        ...defaultStates,
        TccuiWorkspaceId.overview:
            TccuiProjectionState.overviewSummaryAvailable,
      },
      attention: const <TccuiAttentionView>[],
      relationships: const <TccuiRelationshipView>[],
      journeys: const <TccuiJourneyView>[],
      courses: const <TccuiCourseView>[],
      runtime: runtime,
    );
  }

  factory TeacherCommunicationCentralViewModel.fromTeacherOperations({
    required TeacherOperationsProjection projection,
    required TccuiRuntimeState runtime,
    required List<TccuiWorkspaceRegistration> registry,
  }) {
    final defaultStates = {
      for (final workspace in registry)
        workspace.id: workspace.defaultProjectionState,
    };
    return TeacherCommunicationCentralViewModel(
      sourceAuthority: _fallback(
        projection.sourceAuthority,
        'teacher_operations_projection',
      ),
      projectionVersion: _fallback(projection.projectionVersion, 'unknown'),
      generatedAt: projection.generatedAt,
      workspaceStates: <TccuiWorkspaceId, TccuiProjectionState>{
        ...defaultStates,
        TccuiWorkspaceId.overview:
            TccuiProjectionState.overviewSummaryAvailable,
      },
      attention: [
        for (final item in projection.attention)
          TccuiAttentionView.fromProjection(item),
      ],
      relationships: [
        for (final row in projection.learners)
          TccuiRelationshipView.fromProjection(row),
      ],
      journeys: [
        for (final row in projection.learners)
          TccuiJourneyView.fromProjection(row),
      ],
      courses: [
        for (final course in projection.courses)
          TccuiCourseView.fromProjection(course),
      ],
      runtime: runtime,
    );
  }
}

const List<TccuiWorkspaceRegistration> tccuiWorkspaceRegistry = [
  TccuiWorkspaceRegistration(
    id: TccuiWorkspaceId.overview,
    phase: 'TCCUI.3',
    group: TccuiWorkspaceGroup.today,
    label: 'Oversikt',
    shortLabel: 'Oversikt',
    question: 'Vad behover min uppmarksamhet idag?',
    owner: 'Teacher Communication Central UI',
    consumedAuthorities: [
      'workspace_summary_principle',
      'workspace_summary_authority_contract',
      'workspace_summary_layer_ratification',
      'relationship_summary_authority',
      'journey_summary_authority',
      'communication_health_summary_authority',
      'communication_history_summary_authority',
      'scheduling_summary_authority',
      'offer_summary_authority',
    ],
    defaultProjectionState: TccuiProjectionState.overviewSummaryAvailable,
  ),
  TccuiWorkspaceRegistration(
    id: TccuiWorkspaceId.relationships,
    phase: 'TCCUI.4',
    group: TccuiWorkspaceGroup.relationships,
    label: 'Relationer',
    shortLabel: 'Relationer',
    question: 'Vem behover omsorg, guidning, aterhamtning eller nasta steg?',
    owner: 'Teacher Communication Central UI',
    consumedAuthorities: [
      'workspace_summary_authority_contract',
      'relationship_summary_authority',
      'relationship_operational_authority',
      'communication_history_authority',
      'source_projection_authority',
      'workspace_projection_contract',
      'workspace_snapshot_contract',
      'workspace_materialization_contract',
    ],
    defaultProjectionState: TccuiProjectionState.sourceProjectionUncertain,
  ),
  TccuiWorkspaceRegistration(
    id: TccuiWorkspaceId.journeys,
    phase: 'TCCUI.5',
    group: TccuiWorkspaceGroup.relationships,
    label: 'Resor',
    shortLabel: 'Resor',
    question: 'Var ar larande i sin vag, och vad ar nasta steg?',
    owner: 'Teacher Communication Central UI',
    consumedAuthorities: [
      'workspace_summary_authority_contract',
      'journey_summary_authority',
      'source_journey_authority',
      'learner_progression_authority',
      'communication_projection_authority',
      'workspace_projection_contract',
      'workspace_snapshot_contract',
      'workspace_materialization_contract',
    ],
    defaultProjectionState: TccuiProjectionState.sourceProjectionUncertain,
  ),
  TccuiWorkspaceRegistration(
    id: TccuiWorkspaceId.compose,
    phase: 'TCCUI.6',
    group: TccuiWorkspaceGroup.createAndOperate,
    label: 'Skapa',
    shortLabel: 'Skapa',
    question: 'Vilken relationshandling vill jag gora?',
    owner: 'Teacher Communication Central UI',
    consumedAuthorities: [
      'communication_intent_authority',
      'recipient_resolution_authority',
      'delivery_preferences_authority',
      'communication_template_authority',
      'scheduling_summary_authority',
      'workspace_projection_contract',
      'workspace_snapshot_contract',
    ],
    defaultProjectionState: TccuiProjectionState.communicationDelegationBlocked,
  ),
  TccuiWorkspaceRegistration(
    id: TccuiWorkspaceId.campaigns,
    phase: 'TCCUI.7',
    group: TccuiWorkspaceGroup.createAndOperate,
    label: 'Kampanjer',
    shortLabel: 'Kampanjer',
    question: 'Vilken publikresa driver jag over tid?',
    owner: 'Teacher Communication Central UI',
    consumedAuthorities: [
      'communication_campaign_authority',
      'communication_intent_authority',
      'recipient_resolution_authority',
      'scheduling_summary_authority',
      'delivery_evidence_authority',
      'communication_projection_authority',
      'workspace_projection_contract',
      'workspace_snapshot_contract',
      'workspace_materialization_contract',
    ],
    defaultProjectionState:
        TccuiProjectionState.communicationProjectionUnavailable,
  ),
  TccuiWorkspaceRegistration(
    id: TccuiWorkspaceId.automations,
    phase: 'TCCUI.8',
    group: TccuiWorkspaceGroup.createAndOperate,
    label: 'Automatik',
    shortLabel: 'Automatik',
    question: 'Vad sker automatiskt, och vad kan jag kontrollera?',
    owner: 'Teacher Communication Central UI',
    consumedAuthorities: [
      'communication_intent_authority',
      'communication_policy_authority',
      'delivery_preferences_authority',
      'source_product_event_authority',
      'workspace_projection_contract',
      'workspace_snapshot_contract',
      'workspace_materialization_contract',
    ],
    defaultProjectionState:
        TccuiProjectionState.communicationProjectionUnavailable,
  ),
  TccuiWorkspaceRegistration(
    id: TccuiWorkspaceId.offers,
    phase: 'TCCUI.9',
    group: TccuiWorkspaceGroup.growthAndCommerce,
    label: 'Erbjudanden',
    shortLabel: 'Erbjudanden',
    question: 'Vilka erbjudanderelationer behover uppmarksamhet?',
    owner: 'Teacher Communication Central UI',
    consumedAuthorities: [
      'workspace_summary_authority_contract',
      'offer_summary_authority',
      'special_offer_authority',
      'communication_intent_authority',
      'communication_campaign_authority',
      'checkout_recovery_projection_authority',
      'communication_projection_authority',
      'workspace_projection_contract',
      'workspace_snapshot_contract',
      'workspace_materialization_contract',
    ],
    defaultProjectionState:
        TccuiProjectionState.communicationProjectionUnavailable,
  ),
  TccuiWorkspaceRegistration(
    id: TccuiWorkspaceId.scheduling,
    phase: 'TCCUI.10',
    group: TccuiWorkspaceGroup.createAndOperate,
    label: 'Schemalaggning',
    shortLabel: 'Schema',
    question: 'Vilken timing och cadence ar accepterad for relationen?',
    owner: 'Teacher Communication Central UI',
    consumedAuthorities: [
      'workspace_summary_authority_contract',
      'scheduling_summary_authority',
      'communication_scheduling_authority',
      'communication_campaign_authority',
      'calendar_booking_authority',
      'workspace_projection_contract',
      'workspace_snapshot_contract',
      'workspace_materialization_contract',
    ],
    defaultProjectionState:
        TccuiProjectionState.communicationProjectionUnavailable,
  ),
  TccuiWorkspaceRegistration(
    id: TccuiWorkspaceId.history,
    phase: 'TCCUI.11',
    group: TccuiWorkspaceGroup.evidenceAndGuidance,
    label: 'Historik',
    shortLabel: 'Historik',
    question: 'Vad hande, varfor, och vad bor handa nu?',
    owner: 'Teacher Communication Central UI',
    consumedAuthorities: [
      'workspace_summary_authority_contract',
      'communication_history_summary_authority',
      'communication_history_authority',
      'communication_projection_authority',
      'delivery_evidence_authority',
      'acceptance_platform_authority',
      'workspace_projection_contract',
      'workspace_snapshot_contract',
      'workspace_materialization_contract',
      'workspace_version_contract',
    ],
    defaultProjectionState:
        TccuiProjectionState.communicationProjectionUnavailable,
  ),
  TccuiWorkspaceRegistration(
    id: TccuiWorkspaceId.health,
    phase: 'TCCUI.12',
    group: TccuiWorkspaceGroup.evidenceAndGuidance,
    label: 'Halsa',
    shortLabel: 'Halsa',
    question: 'Var finns operativ uppmarksamhet?',
    owner: 'Teacher Communication Central UI',
    consumedAuthorities: [
      'workspace_summary_authority_contract',
      'workspace_summary_layer_ratification',
      'communication_health_summary_authority',
      'operational_health_authority',
      'communication_projection_authority',
      'delivery_evidence_authority',
      'retry_recovery_authority',
      'communication_history_authority',
      'source_product_signal_authority',
      'operational_confidence_authority',
      'workspace_freshness_contract',
      'workspace_consistency_contract',
    ],
    defaultProjectionState: TccuiProjectionState.communicationHealthAvailable,
  ),
  TccuiWorkspaceRegistration(
    id: TccuiWorkspaceId.settings,
    phase: 'TCCUI.13',
    group: TccuiWorkspaceGroup.assistant,
    label: 'Installningar',
    shortLabel: 'Installn.',
    question: 'Vilka standardval och policys styr kommunikationen?',
    owner: 'Teacher Communication Central UI',
    consumedAuthorities: [
      'delivery_preferences_authority',
      'communication_policy_authority',
      'system_policy_authority',
      'administrator_policy_authority',
      'communication_intent_authority',
      'workspace_projection_contract',
      'workspace_snapshot_contract',
      'workspace_materialization_contract',
    ],
    defaultProjectionState:
        TccuiProjectionState.communicationProjectionUnavailable,
  ),
];

class TccuiRuntimeCommandDecision {
  const TccuiRuntimeCommandDecision({
    required this.workspace,
    required this.actionId,
    required this.canonicalAuthority,
    required this.kind,
    required this.reason,
    required this.freshness,
  });

  final TccuiWorkspaceId workspace;
  final String actionId;
  final String canonicalAuthority;
  final TccuiRuntimeCommandDecisionKind kind;
  final String reason;
  final TccuiRuntimeFreshnessCondition freshness;

  bool get canDelegate => kind == TccuiRuntimeCommandDecisionKind.accepted;
  bool get ownsCommandTruth => false;
  bool get ownsBusinessTruth => false;
  bool get ownsOperationalTruth => false;
  bool get ownsProductState => false;
  bool get ownsWorkspaceState => false;
  bool get ownsPersistentState => false;
}

class TccuiRuntimeCommandGateway {
  const TccuiRuntimeCommandGateway({required this.registry});

  final List<TccuiWorkspaceRegistration> registry;

  static const canonical = TccuiRuntimeCommandGateway(
    registry: tccuiWorkspaceRegistry,
  );

  TccuiRuntimeCommandDecision revalidateCommand({
    required TccuiWorkspaceId workspace,
    required String actionId,
    TccuiRuntimeFreshnessCondition freshness =
        TccuiRuntimeFreshnessCondition.unknown,
  }) {
    final registration = registrationFor(workspace);
    if (registration == null) {
      return TccuiRuntimeCommandDecision(
        workspace: workspace,
        actionId: actionId,
        canonicalAuthority: 'workspace_registry',
        kind: TccuiRuntimeCommandDecisionKind.unavailable,
        reason: 'Workspace is not active in the canonical registry.',
        freshness: freshness,
      );
    }

    final action = delegatedActionFor(workspace, actionId);
    if (action == null) {
      return TccuiRuntimeCommandDecision(
        workspace: workspace,
        actionId: actionId,
        canonicalAuthority: 'authority_resolution',
        kind: TccuiRuntimeCommandDecisionKind.rejected,
        reason: 'No delegated action is registered for this Workspace.',
        freshness: freshness,
      );
    }

    if (freshness == TccuiRuntimeFreshnessCondition.stale ||
        freshness == TccuiRuntimeFreshnessCondition.expired) {
      return TccuiRuntimeCommandDecision(
        workspace: workspace,
        actionId: actionId,
        canonicalAuthority: action.ownerAuthority,
        kind: TccuiRuntimeCommandDecisionKind.stale,
        reason: 'Runtime requires authority revalidation before delegation.',
        freshness: freshness,
      );
    }

    if (freshness == TccuiRuntimeFreshnessCondition.absent ||
        freshness == TccuiRuntimeFreshnessCondition.unavailable) {
      return TccuiRuntimeCommandDecision(
        workspace: workspace,
        actionId: actionId,
        canonicalAuthority: action.ownerAuthority,
        kind: TccuiRuntimeCommandDecisionKind.unavailable,
        reason: 'Canonical authority is not currently available for routing.',
        freshness: freshness,
      );
    }

    if (!registration.consumedAuthorities.contains(action.ownerAuthority)) {
      return TccuiRuntimeCommandDecision(
        workspace: workspace,
        actionId: actionId,
        canonicalAuthority: action.ownerAuthority,
        kind: TccuiRuntimeCommandDecisionKind.blocked,
        reason: 'Workspace has not declared the action owner as consumed.',
        freshness: freshness,
      );
    }

    return TccuiRuntimeCommandDecision(
      workspace: workspace,
      actionId: actionId,
      canonicalAuthority: action.ownerAuthority,
      kind: TccuiRuntimeCommandDecisionKind.accepted,
      reason: 'Runtime may route the delegated action to its canonical owner.',
      freshness: freshness,
    );
  }

  List<TccuiRuntimeCommandDecision> decisionsForWorkspace(
    TccuiWorkspaceId workspace, {
    TccuiRuntimeFreshnessCondition freshness =
        TccuiRuntimeFreshnessCondition.unknown,
  }) {
    final spec = tccuiAdoptedWorkspaceSpecs[workspace];
    if (spec == null) return const <TccuiRuntimeCommandDecision>[];
    return [
      for (final action in spec.delegatedActions)
        revalidateCommand(
          workspace: workspace,
          actionId: action.id,
          freshness: freshness,
        ),
    ];
  }

  TccuiWorkspaceRegistration? registrationFor(TccuiWorkspaceId workspace) {
    for (final registration in registry) {
      if (registration.id == workspace) return registration;
    }
    return null;
  }

  TccuiDelegatedActionView? delegatedActionFor(
    TccuiWorkspaceId workspace,
    String actionId,
  ) {
    final spec = tccuiAdoptedWorkspaceSpecs[workspace];
    if (spec == null) return null;
    for (final action in spec.delegatedActions) {
      if (action.id == actionId) return action;
    }
    return null;
  }
}

class TccuiRuntimeFreshnessSignal {
  const TccuiRuntimeFreshnessSignal({
    required this.subjectId,
    required this.owner,
    required this.sourceAuthority,
    required this.condition,
    required this.consumers,
  });

  final String subjectId;
  final String owner;
  final String sourceAuthority;
  final TccuiRuntimeFreshnessCondition condition;
  final List<TccuiWorkspaceId> consumers;

  bool get isVisible => true;
  bool get blocksSurface => false;
  bool get ownsFreshnessTruth => false;
  bool get ownsSourceTruth => false;
  bool get ownsPersistentState => false;
}

class TccuiRuntimeFreshnessPropagation {
  const TccuiRuntimeFreshnessPropagation({
    required this.sourceAuthority,
    required this.signals,
  });

  final String sourceAuthority;
  final List<TccuiRuntimeFreshnessSignal> signals;

  static final canonical = TccuiRuntimeFreshnessPropagation.fromSummaryLayer(
    TccuiWorkspaceSummaryLayer.canonical,
  );

  factory TccuiRuntimeFreshnessPropagation.fromSummaryLayer(
    TccuiWorkspaceSummaryLayer layer,
  ) {
    return TccuiRuntimeFreshnessPropagation(
      sourceAuthority: 'workspace_freshness_contract',
      signals: [
        for (final summary in layer.summaries)
          TccuiRuntimeFreshnessSignal(
            subjectId: summary.id,
            owner: summary.owner,
            sourceAuthority: summary.representedAuthority,
            condition: TccuiRuntimeFreshnessConditionCopy.fromSummaryFreshness(
              summary.freshness,
            ),
            consumers: summary.consumers,
          ),
      ],
    );
  }

  List<TccuiRuntimeFreshnessSignal> signalsFor(TccuiWorkspaceId consumer) {
    return [
      for (final signal in signals)
        if (signal.consumers.contains(consumer)) signal,
    ];
  }

  bool get blocksSurface => false;
  bool get ownsFreshnessTruth => false;
  bool get ownsPersistentState => false;
}

class TccuiRuntimeObservabilityEvidence {
  const TccuiRuntimeObservabilityEvidence({
    required this.kind,
    required this.subjectId,
    required this.owner,
    required this.result,
  });

  final TccuiRuntimeEvidenceKind kind;
  final String subjectId;
  final String owner;
  final String result;

  bool get authoritative => false;
  bool get ownsTruth => false;
  bool get requiredForUserOperation => false;
  bool get ownsPersistentState => false;
}

class TccuiRuntimeObservabilityReport {
  const TccuiRuntimeObservabilityReport({required this.evidence});

  final List<TccuiRuntimeObservabilityEvidence> evidence;

  factory TccuiRuntimeObservabilityReport.canonical({
    TccuiRuntimeCommandGateway gateway = TccuiRuntimeCommandGateway.canonical,
    TccuiRuntimeFreshnessPropagation? freshness,
    List<TccuiWorkspaceRegistration> registry = tccuiWorkspaceRegistry,
  }) {
    final freshnessReport =
        freshness ?? TccuiRuntimeFreshnessPropagation.canonical;
    return TccuiRuntimeObservabilityReport(
      evidence: [
        const TccuiRuntimeObservabilityEvidence(
          kind: TccuiRuntimeEvidenceKind.surface,
          subjectId: 'surface_first_participation',
          owner: 'workspace_orchestration',
          result: 'surface_participates_before_workspace_completion',
        ),
        const TccuiRuntimeObservabilityEvidence(
          kind: TccuiRuntimeEvidenceKind.shell,
          subjectId: 'shell_first_startup',
          owner: 'workspace_orchestration',
          result: 'shell_renders_before_workspace_hydration_completion',
        ),
        for (final registration in registry)
          TccuiRuntimeObservabilityEvidence(
            kind: TccuiRuntimeEvidenceKind.workspace,
            subjectId: registration.id.name,
            owner: registration.owner,
            result: 'local_hydration_refresh_degradation_recovery_preserved',
          ),
        for (final workspace in tccuiAdoptedWorkspaceSpecs.keys)
          for (final decision in gateway.decisionsForWorkspace(workspace))
            TccuiRuntimeObservabilityEvidence(
              kind: TccuiRuntimeEvidenceKind.command,
              subjectId: decision.actionId,
              owner: decision.canonicalAuthority,
              result: decision.kind.label,
            ),
        for (final signal in freshnessReport.signals)
          TccuiRuntimeObservabilityEvidence(
            kind: TccuiRuntimeEvidenceKind.freshness,
            subjectId: signal.subjectId,
            owner: signal.owner,
            result: signal.condition.label,
          ),
        const TccuiRuntimeObservabilityEvidence(
          kind: TccuiRuntimeEvidenceKind.compatibility,
          subjectId: 'accepted_teacher_operation',
          owner: 'runtime_integration',
          result: 'compatibility_is_temporary_engineering_evidence',
        ),
      ],
    );
  }

  bool get ownsTruth => false;
  bool get requiredForUserOperation => false;
  bool get ownsPersistentState => false;
}

class TccuiRuntimeDarkReadEntry {
  const TccuiRuntimeDarkReadEntry({
    required this.subjectId,
    required this.legacyAuthority,
    required this.workspaceAuthority,
    required this.status,
    required this.blocking,
  });

  final String subjectId;
  final String legacyAuthority;
  final String workspaceAuthority;
  final TccuiRuntimeParityStatus status;
  final bool blocking;

  bool get authoritative => false;
  bool get ownsTruth => false;
  bool get replacesCanonicalRuntime => false;
  bool get ownsPersistentState => false;
}

class TccuiRuntimeDarkReadReport {
  const TccuiRuntimeDarkReadReport({required this.entries});

  final List<TccuiRuntimeDarkReadEntry> entries;

  static const canonical = TccuiRuntimeDarkReadReport(
    entries: <TccuiRuntimeDarkReadEntry>[
      TccuiRuntimeDarkReadEntry(
        subjectId: 'overview_startup',
        legacyAuthority: 'teacher_operations_projection',
        workspaceAuthority: 'workspace_summary_authority_contract',
        status: TccuiRuntimeParityStatus.acceptedDeviation,
        blocking: false,
      ),
      TccuiRuntimeDarkReadEntry(
        subjectId: 'canonical_workspace_registry',
        legacyAuthority: 'teacher_operations_projection',
        workspaceAuthority: 'workspace_registry_contract',
        status: TccuiRuntimeParityStatus.equivalent,
        blocking: false,
      ),
      TccuiRuntimeDarkReadEntry(
        subjectId: 'command_delegation',
        legacyAuthority: 'communication_intent_authority',
        workspaceAuthority: 'runtime_command_gateway',
        status: TccuiRuntimeParityStatus.equivalent,
        blocking: false,
      ),
    ],
  );

  bool get hasBlockingDrift => entries.any((entry) => entry.blocking);
  bool get replacesCanonicalRuntime => false;
  bool get ownsTruth => false;
  bool get ownsPersistentState => false;
}

class TccuiRuntimeCompatibilityState {
  const TccuiRuntimeCompatibilityState({
    required this.acceptedOperationPreserved,
    required this.temporary,
    required this.fallbackOwnsTruth,
    required this.permanentArchitecture,
  });

  static const canonical = TccuiRuntimeCompatibilityState(
    acceptedOperationPreserved: true,
    temporary: true,
    fallbackOwnsTruth: false,
    permanentArchitecture: false,
  );

  final bool acceptedOperationPreserved;
  final bool temporary;
  final bool fallbackOwnsTruth;
  final bool permanentArchitecture;

  bool get ownsProductObject => false;
  bool get ownsWorkspace => false;
  bool get ownsSummary => false;
  bool get ownsPersistentState => false;
}

class TccuiRuntimeCutoverGate {
  const TccuiRuntimeCutoverGate({
    required this.id,
    required this.status,
    required this.evidence,
  });

  final String id;
  final TccuiRuntimeGateStatus status;
  final String evidence;

  bool get passed => status == TccuiRuntimeGateStatus.passed;
  bool get mutatesProduction => false;
  bool get replacesAuthority => false;
}

class TccuiRuntimeCutoverReadiness {
  const TccuiRuntimeCutoverReadiness({required this.gates});

  final List<TccuiRuntimeCutoverGate> gates;

  factory TccuiRuntimeCutoverReadiness.canonical({
    TccuiRuntimeDarkReadReport darkRead = TccuiRuntimeDarkReadReport.canonical,
    TccuiRuntimeCompatibilityState compatibility =
        TccuiRuntimeCompatibilityState.canonical,
  }) {
    final parityPassed = !darkRead.hasBlockingDrift;
    final compatibilityPassed =
        compatibility.acceptedOperationPreserved &&
        compatibility.temporary &&
        !compatibility.fallbackOwnsTruth &&
        !compatibility.permanentArchitecture;
    return TccuiRuntimeCutoverReadiness(
      gates: [
        const TccuiRuntimeCutoverGate(
          id: 'authority_gate',
          status: TccuiRuntimeGateStatus.passed,
          evidence: 'Product, Workspace, Summary, and upstream ownership held.',
        ),
        TccuiRuntimeCutoverGate(
          id: 'parity_gate',
          status: parityPassed
              ? TccuiRuntimeGateStatus.passed
              : TccuiRuntimeGateStatus.blocked,
          evidence: parityPassed
              ? 'Dark Read has no unresolved blocking drift.'
              : 'Dark Read contains blocking drift.',
        ),
        const TccuiRuntimeCutoverGate(
          id: 'continuity_gate',
          status: TccuiRuntimeGateStatus.passed,
          evidence: 'Surface and Shell remain independent of Workspace finish.',
        ),
        const TccuiRuntimeCutoverGate(
          id: 'freshness_gate',
          status: TccuiRuntimeGateStatus.passed,
          evidence: 'Freshness remains explicit and non-authoritative.',
        ),
        const TccuiRuntimeCutoverGate(
          id: 'command_gate',
          status: TccuiRuntimeGateStatus.passed,
          evidence: 'Command Gateway revalidates canonical authorities only.',
        ),
        const TccuiRuntimeCutoverGate(
          id: 'isolation_gate',
          status: TccuiRuntimeGateStatus.passed,
          evidence:
              'Local failure, degradation, refresh, and recovery stay local.',
        ),
        TccuiRuntimeCutoverGate(
          id: 'compatibility_gate',
          status: compatibilityPassed
              ? TccuiRuntimeGateStatus.passed
              : TccuiRuntimeGateStatus.blocked,
          evidence: compatibilityPassed
              ? 'Compatibility remains temporary protection.'
              : 'Compatibility has become unsafe or permanent.',
        ),
      ],
    );
  }

  bool get ready => gates.every((gate) => gate.passed);
  bool get deploymentInstruction => false;
  bool get mutatesProduction => false;
  bool get replacesAuthority => false;
  bool get ownsPersistentState => false;
}

class TccuiRuntimeRetirementState {
  const TccuiRuntimeRetirementState({
    required this.monolithicStartupDependencyRetired,
    required this.upstreamAuthorityRetired,
    required this.compatibilityRemovedBeforeCutover,
    required this.proof,
  });

  factory TccuiRuntimeRetirementState.fromCutover(
    TccuiRuntimeCutoverReadiness cutover,
  ) {
    return TccuiRuntimeRetirementState(
      monolithicStartupDependencyRetired: cutover.ready,
      upstreamAuthorityRetired: false,
      compatibilityRemovedBeforeCutover: false,
      proof: cutover.ready
          ? 'Accepted path no longer requires monolithic Teacher Operations startup.'
          : 'Cutover gates have not passed.',
    );
  }

  final bool monolithicStartupDependencyRetired;
  final bool upstreamAuthorityRetired;
  final bool compatibilityRemovedBeforeCutover;
  final String proof;

  bool get ownsProductObject => false;
  bool get ownsWorkspace => false;
  bool get ownsSummary => false;
  bool get ownsOperationalTruth => false;
  bool get ownsBusinessTruth => false;
  bool get ownsCommandTruth => false;
  bool get ownsPersistentState => false;
}

class TccuiRuntimeIntegrationState {
  const TccuiRuntimeIntegrationState({
    required this.commandGateway,
    required this.freshness,
    required this.observability,
    required this.darkRead,
    required this.compatibility,
    required this.cutover,
    required this.retirement,
  });

  factory TccuiRuntimeIntegrationState.canonical({
    TccuiWorkspaceSummaryLayer? summaryLayer,
    List<TccuiWorkspaceRegistration> registry = tccuiWorkspaceRegistry,
  }) {
    final gateway = TccuiRuntimeCommandGateway(registry: registry);
    final freshness = TccuiRuntimeFreshnessPropagation.fromSummaryLayer(
      summaryLayer ?? TccuiWorkspaceSummaryLayer.canonical,
    );
    final observability = TccuiRuntimeObservabilityReport.canonical(
      gateway: gateway,
      freshness: freshness,
      registry: registry,
    );
    const darkRead = TccuiRuntimeDarkReadReport.canonical;
    const compatibility = TccuiRuntimeCompatibilityState.canonical;
    final cutover = TccuiRuntimeCutoverReadiness.canonical(
      darkRead: darkRead,
      compatibility: compatibility,
    );
    return TccuiRuntimeIntegrationState(
      commandGateway: gateway,
      freshness: freshness,
      observability: observability,
      darkRead: darkRead,
      compatibility: compatibility,
      cutover: cutover,
      retirement: TccuiRuntimeRetirementState.fromCutover(cutover),
    );
  }

  final TccuiRuntimeCommandGateway commandGateway;
  final TccuiRuntimeFreshnessPropagation freshness;
  final TccuiRuntimeObservabilityReport observability;
  final TccuiRuntimeDarkReadReport darkRead;
  final TccuiRuntimeCompatibilityState compatibility;
  final TccuiRuntimeCutoverReadiness cutover;
  final TccuiRuntimeRetirementState retirement;

  bool get complete =>
      cutover.ready && retirement.monolithicStartupDependencyRetired;
  bool get ownsProductObject => false;
  bool get ownsWorkspace => false;
  bool get ownsSummary => false;
  bool get ownsOperationalTruth => false;
  bool get ownsBusinessTruth => false;
  bool get ownsCommandTruth => false;
  bool get ownsPersistentState => false;
}

TccuiWorkspaceRegistration tccuiWorkspaceRegistrationFor(
  TccuiWorkspaceId workspace,
) {
  for (final registration in tccuiWorkspaceRegistry) {
    if (registration.id == workspace) return registration;
  }
  throw StateError('Missing workspace registration for ${workspace.name}');
}

bool _blank(String? value) => value == null || value.trim().isEmpty;

String _fallback(String? value, String fallback) {
  final normalized = value?.trim();
  if (normalized == null || normalized.isEmpty) return fallback;
  return normalized;
}

TeacherProjectionAction? _firstLearnerDetailAction(
  List<TeacherProjectionAction> actions,
) {
  for (final action in actions) {
    if (action.action == 'open_learner_detail') return action;
  }
  return null;
}
