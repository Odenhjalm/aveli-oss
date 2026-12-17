import 'package:equatable/equatable.dart';

import '../domain/learning_timeline_types.dart';

enum LearningTimelineValidationFamily implements LearningTimelineStableValue {
  identity('identity'),
  owner('owner'),
  lifecycle('lifecycle'),
  version('version'),
  node('node'),
  payload('payload'),
  relationship('relationship'),
  rule('rule'),
  ordering('ordering'),
  graph('graph'),
  builderInput('builderInput');

  const LearningTimelineValidationFamily(this.value);

  @override
  final String value;
}

enum LearningTimelineValidationBuilderStage
    implements LearningTimelineStableValue {
  builderInput('builderInput'),
  identity('identity'),
  owner('owner'),
  lifecycle('lifecycle'),
  version('version'),
  node('node'),
  payload('payload'),
  relationship('relationship'),
  rule('rule'),
  ordering('ordering'),
  graph('graph');

  const LearningTimelineValidationBuilderStage(this.value);

  @override
  final String value;
}

enum LearningTimelineValidationSourceKind
    implements LearningTimelineStableValue {
  input('input'),
  timeline('timeline'),
  owner('owner'),
  node('node'),
  payload('payload'),
  relationship('relationship'),
  rule('rule'),
  ordering('ordering'),
  graph('graph'),
  builderInput('builderInput');

  const LearningTimelineValidationSourceKind(this.value);

  @override
  final String value;
}

enum LearningTimelineValidationEntityKind
    implements LearningTimelineStableValue {
  timeline('timeline'),
  owner('owner'),
  node('node'),
  payload('payload'),
  relationship('relationship'),
  rule('rule');

  const LearningTimelineValidationEntityKind(this.value);

  @override
  final String value;
}

abstract interface class LearningTimelineValidationIssueType {
  String get value;
}

enum IdentityValidationIssueType
    implements LearningTimelineValidationIssueType {
  duplicateTimelineId('duplicateTimelineId'),
  duplicateNodeId('duplicateNodeId'),
  duplicateRelationshipId('duplicateRelationshipId'),
  duplicateRuleId('duplicateRuleId'),
  emptyRequiredId('emptyRequiredId'),
  stableKeyMismatch('stableKeyMismatch');

  const IdentityValidationIssueType(this.value);

  @override
  final String value;
}

enum OwnerValidationIssueType implements LearningTimelineValidationIssueType {
  missingOwner('missingOwner'),
  unsupportedOwnerType('unsupportedOwnerType'),
  missingOwnerId('missingOwnerId');

  const OwnerValidationIssueType(this.value);

  @override
  final String value;
}

enum LifecycleValidationIssueType
    implements LearningTimelineValidationIssueType {
  unsupportedLifecycle('unsupportedLifecycle'),
  lifecycleSourceMismatch('lifecycleSourceMismatch'),
  invalidLifecycleTransition('invalidLifecycleTransition');

  const LifecycleValidationIssueType(this.value);

  @override
  final String value;
}

enum VersionValidationIssueType implements LearningTimelineValidationIssueType {
  missingVersion('missingVersion'),
  invalidVersion('invalidVersion'),
  conflictingVersion('conflictingVersion');

  const VersionValidationIssueType(this.value);

  @override
  final String value;
}

enum NodeValidationIssueType implements LearningTimelineValidationIssueType {
  unsupportedNodeKind('unsupportedNodeKind'),
  missingNodeField('missingNodeField'),
  invalidNodeTimeline('invalidNodeTimeline');

  const NodeValidationIssueType(this.value);

  @override
  final String value;
}

enum PayloadValidationIssueType implements LearningTimelineValidationIssueType {
  missingPayloadRef('missingPayloadRef'),
  unsupportedPayloadType('unsupportedPayloadType'),
  missingPayloadId('missingPayloadId'),
  invalidPayloadVersion('invalidPayloadVersion'),
  payloadSourceMismatch('payloadSourceMismatch');

  const PayloadValidationIssueType(this.value);

  @override
  final String value;
}

enum RelationshipValidationIssueType
    implements LearningTimelineValidationIssueType {
  missingSourceNode('missingSourceNode'),
  missingTargetNode('missingTargetNode'),
  invalidEndpoint('invalidEndpoint'),
  unsupportedRelationshipType('unsupportedRelationshipType'),
  selfRelationshipNotAllowed('selfRelationshipNotAllowed');

  const RelationshipValidationIssueType(this.value);

  @override
  final String value;
}

enum RuleValidationIssueType implements LearningTimelineValidationIssueType {
  missingRuleTarget('missingRuleTarget'),
  unsupportedRuleKind('unsupportedRuleKind'),
  invalidRuleTargetType('invalidRuleTargetType'),
  invalidRuleParameters('invalidRuleParameters'),
  missingRuleComposition('missingRuleComposition'),
  runtimeStateInsideRule('runtimeStateInsideRule'),
  ruleReferenceCycle('ruleReferenceCycle');

  const RuleValidationIssueType(this.value);

  @override
  final String value;
}

enum OrderingValidationIssueType
    implements LearningTimelineValidationIssueType {
  invalidOrder('invalidOrder'),
  duplicateSiblingOrder('duplicateSiblingOrder'),
  nonDeterministicOrder('nonDeterministicOrder'),
  nonContiguousOrder('nonContiguousOrder');

  const OrderingValidationIssueType(this.value);

  @override
  final String value;
}

enum GraphValidationIssueType implements LearningTimelineValidationIssueType {
  dependencyCycle('dependencyCycle'),
  parentCycle('parentCycle'),
  unreachableNode('unreachableNode'),
  invalidDependencyDag('invalidDependencyDag'),
  invalidParentDag('invalidParentDag');

  const GraphValidationIssueType(this.value);

  @override
  final String value;
}

enum BuilderInputValidationIssueType
    implements LearningTimelineValidationIssueType {
  missingInputCollection('missingInputCollection'),
  unsupportedSourceVersion('unsupportedSourceVersion'),
  malformedSourceEnvelope('malformedSourceEnvelope'),
  ambiguousSourceOwnership('ambiguousSourceOwnership'),
  invalidPrecondition('invalidPrecondition');

  const BuilderInputValidationIssueType(this.value);

  @override
  final String value;
}

final class LearningTimelineValidation extends Equatable {
  factory LearningTimelineValidation({
    Iterable<LearningTimelineValidationIssue> issues =
        const <LearningTimelineValidationIssue>[],
  }) {
    return LearningTimelineValidation._(
      List<LearningTimelineValidationIssue>.unmodifiable(issues),
    );
  }

  const LearningTimelineValidation.empty()
    : _issues = const <LearningTimelineValidationIssue>[];

  const LearningTimelineValidation._(this._issues);

  final List<LearningTimelineValidationIssue> _issues;

  List<LearningTimelineValidationIssue> get issues => _issues;

  bool get hasErrors => errors.isNotEmpty;

  bool get hasWarnings => warnings.isNotEmpty;

  bool get hasInfos => infos.isNotEmpty;

  List<LearningTimelineValidationIssue> get errors =>
      issuesForSeverity(LearningTimelineValidationSeverity.error);

  List<LearningTimelineValidationIssue> get warnings =>
      issuesForSeverity(LearningTimelineValidationSeverity.warning);

  List<LearningTimelineValidationIssue> get infos =>
      issuesForSeverity(LearningTimelineValidationSeverity.info);

  List<LearningTimelineValidationIssue> issuesForSeverity(
    LearningTimelineValidationSeverity severity,
  ) {
    return List<LearningTimelineValidationIssue>.unmodifiable(
      _issues.where((issue) => issue.severity == severity),
    );
  }

  List<LearningTimelineValidationIssue> issuesForFamily(
    LearningTimelineValidationFamily family,
  ) {
    return List<LearningTimelineValidationIssue>.unmodifiable(
      _issues.where((issue) => issue.family == family),
    );
  }

  @override
  List<Object?> get props => [_issues];
}

sealed class LearningTimelineValidationIssue<
  T extends LearningTimelineValidationIssueType,
  D extends LearningTimelineValidationDiagnostics
>
    extends Equatable {
  const LearningTimelineValidationIssue({
    required this.severity,
    required this.type,
    required this.builderStage,
    required this.sourceRef,
    required this.summary,
    required this.diagnostics,
  });

  final LearningTimelineValidationSeverity severity;
  final T type;
  final LearningTimelineValidationBuilderStage builderStage;
  final LearningTimelineValidationSourceRef sourceRef;
  final String summary;
  final D diagnostics;

  LearningTimelineValidationFamily get family;

  String get stableIssueKey =>
      'learningTimelineValidation:${builderStage.value}:'
      '${family.value}:${type.value}:${sourceRef.stableKey}';

  @override
  List<Object?> get props => [
    severity,
    type,
    builderStage,
    sourceRef,
    summary,
    diagnostics,
  ];
}

final class IdentityValidationIssue
    extends
        LearningTimelineValidationIssue<
          IdentityValidationIssueType,
          IdentityValidationDiagnostics
        > {
  const IdentityValidationIssue({
    required super.severity,
    required super.type,
    required super.builderStage,
    required super.sourceRef,
    required super.summary,
    required super.diagnostics,
  });

  @override
  LearningTimelineValidationFamily get family =>
      LearningTimelineValidationFamily.identity;
}

final class OwnerValidationIssue
    extends
        LearningTimelineValidationIssue<
          OwnerValidationIssueType,
          EmptyValidationDiagnostics
        > {
  const OwnerValidationIssue({
    required super.severity,
    required super.type,
    required super.builderStage,
    required super.sourceRef,
    required super.summary,
    super.diagnostics = const EmptyValidationDiagnostics(),
  });

  @override
  LearningTimelineValidationFamily get family =>
      LearningTimelineValidationFamily.owner;
}

final class LifecycleValidationIssue
    extends
        LearningTimelineValidationIssue<
          LifecycleValidationIssueType,
          EmptyValidationDiagnostics
        > {
  const LifecycleValidationIssue({
    required super.severity,
    required super.type,
    required super.builderStage,
    required super.sourceRef,
    required super.summary,
    super.diagnostics = const EmptyValidationDiagnostics(),
  });

  @override
  LearningTimelineValidationFamily get family =>
      LearningTimelineValidationFamily.lifecycle;
}

final class VersionValidationIssue
    extends
        LearningTimelineValidationIssue<
          VersionValidationIssueType,
          EmptyValidationDiagnostics
        > {
  const VersionValidationIssue({
    required super.severity,
    required super.type,
    required super.builderStage,
    required super.sourceRef,
    required super.summary,
    super.diagnostics = const EmptyValidationDiagnostics(),
  });

  @override
  LearningTimelineValidationFamily get family =>
      LearningTimelineValidationFamily.version;
}

final class NodeValidationIssue
    extends
        LearningTimelineValidationIssue<
          NodeValidationIssueType,
          EmptyValidationDiagnostics
        > {
  const NodeValidationIssue({
    required super.severity,
    required super.type,
    required super.builderStage,
    required super.sourceRef,
    required super.summary,
    super.diagnostics = const EmptyValidationDiagnostics(),
  });

  @override
  LearningTimelineValidationFamily get family =>
      LearningTimelineValidationFamily.node;
}

final class PayloadValidationIssue
    extends
        LearningTimelineValidationIssue<
          PayloadValidationIssueType,
          EmptyValidationDiagnostics
        > {
  const PayloadValidationIssue({
    required super.severity,
    required super.type,
    required super.builderStage,
    required super.sourceRef,
    required super.summary,
    super.diagnostics = const EmptyValidationDiagnostics(),
  });

  @override
  LearningTimelineValidationFamily get family =>
      LearningTimelineValidationFamily.payload;
}

final class RelationshipValidationIssue
    extends
        LearningTimelineValidationIssue<
          RelationshipValidationIssueType,
          RelationshipValidationDiagnostics
        > {
  const RelationshipValidationIssue({
    required super.severity,
    required super.type,
    required super.builderStage,
    required super.sourceRef,
    required super.summary,
    required super.diagnostics,
  });

  @override
  LearningTimelineValidationFamily get family =>
      LearningTimelineValidationFamily.relationship;
}

final class RuleValidationIssue
    extends
        LearningTimelineValidationIssue<
          RuleValidationIssueType,
          RuleValidationDiagnostics
        > {
  const RuleValidationIssue({
    required super.severity,
    required super.type,
    required super.builderStage,
    required super.sourceRef,
    required super.summary,
    required super.diagnostics,
  });

  @override
  LearningTimelineValidationFamily get family =>
      LearningTimelineValidationFamily.rule;
}

final class OrderingValidationIssue
    extends
        LearningTimelineValidationIssue<
          OrderingValidationIssueType,
          EmptyValidationDiagnostics
        > {
  const OrderingValidationIssue({
    required super.severity,
    required super.type,
    required super.builderStage,
    required super.sourceRef,
    required super.summary,
    super.diagnostics = const EmptyValidationDiagnostics(),
  });

  @override
  LearningTimelineValidationFamily get family =>
      LearningTimelineValidationFamily.ordering;
}

final class GraphValidationIssue
    extends
        LearningTimelineValidationIssue<
          GraphValidationIssueType,
          GraphValidationDiagnostics
        > {
  const GraphValidationIssue({
    required super.severity,
    required super.type,
    required super.builderStage,
    required super.sourceRef,
    required super.summary,
    required super.diagnostics,
  });

  @override
  LearningTimelineValidationFamily get family =>
      LearningTimelineValidationFamily.graph;
}

final class BuilderInputValidationIssue
    extends
        LearningTimelineValidationIssue<
          BuilderInputValidationIssueType,
          EmptyValidationDiagnostics
        > {
  const BuilderInputValidationIssue({
    required super.severity,
    required super.type,
    required super.builderStage,
    required super.sourceRef,
    required super.summary,
    super.diagnostics = const EmptyValidationDiagnostics(),
  });

  @override
  LearningTimelineValidationFamily get family =>
      LearningTimelineValidationFamily.builderInput;
}

final class LearningTimelineValidationSourceRef extends Equatable {
  const LearningTimelineValidationSourceRef({
    required this.kind,
    this.timelineId,
    this.sourceId,
  });

  const LearningTimelineValidationSourceRef.input({this.sourceId})
    : kind = LearningTimelineValidationSourceKind.input,
      timelineId = null;

  final LearningTimelineValidationSourceKind kind;
  final String? timelineId;
  final String? sourceId;

  String get stableKey {
    final parts = <String>[kind.value];
    final timelineId = this.timelineId;
    final sourceId = this.sourceId;
    if (timelineId != null) parts.add('timeline:$timelineId');
    if (sourceId != null) parts.add('source:$sourceId');
    return parts.join(':');
  }

  @override
  List<Object?> get props => [kind, timelineId, sourceId];
}

sealed class LearningTimelineValidationDiagnostics extends Equatable {
  const LearningTimelineValidationDiagnostics();
}

final class EmptyValidationDiagnostics
    extends LearningTimelineValidationDiagnostics {
  const EmptyValidationDiagnostics();

  @override
  List<Object?> get props => const [];
}

final class IdentityValidationDiagnostics
    extends LearningTimelineValidationDiagnostics {
  factory IdentityValidationDiagnostics({
    required LearningTimelineValidationEntityKind entityKind,
    String? entityId,
    Iterable<LearningTimelineValidationSourceRef> duplicateSourceRefs =
        const <LearningTimelineValidationSourceRef>[],
  }) {
    return IdentityValidationDiagnostics._(
      entityKind: entityKind,
      entityId: entityId,
      duplicateSourceRefs:
          List<LearningTimelineValidationSourceRef>.unmodifiable(
            duplicateSourceRefs,
          ),
    );
  }

  const IdentityValidationDiagnostics._({
    required this.entityKind,
    required this.entityId,
    required List<LearningTimelineValidationSourceRef> duplicateSourceRefs,
  }) : _duplicateSourceRefs = duplicateSourceRefs;

  final LearningTimelineValidationEntityKind entityKind;
  final String? entityId;
  final List<LearningTimelineValidationSourceRef> _duplicateSourceRefs;

  List<LearningTimelineValidationSourceRef> get duplicateSourceRefs =>
      _duplicateSourceRefs;

  @override
  List<Object?> get props => [entityKind, entityId, _duplicateSourceRefs];
}

final class RelationshipValidationDiagnostics
    extends LearningTimelineValidationDiagnostics {
  const RelationshipValidationDiagnostics({
    required this.relationshipId,
    this.sourceNodeId,
    this.targetNodeId,
  });

  final String relationshipId;
  final String? sourceNodeId;
  final String? targetNodeId;

  @override
  List<Object?> get props => [relationshipId, sourceNodeId, targetNodeId];
}

final class RuleValidationDiagnostics
    extends LearningTimelineValidationDiagnostics {
  const RuleValidationDiagnostics({
    required this.ruleId,
    this.targetType,
    this.targetId,
    this.parameterName,
  });

  final LearningRuleTargetType? targetType;
  final String ruleId;
  final String? targetId;
  final String? parameterName;

  @override
  List<Object?> get props => [ruleId, targetType, targetId, parameterName];
}

final class GraphValidationDiagnostics
    extends LearningTimelineValidationDiagnostics {
  factory GraphValidationDiagnostics({
    Iterable<String> involvedNodeIds = const <String>[],
    Iterable<String> involvedRelationshipIds = const <String>[],
    Iterable<String> cyclePath = const <String>[],
  }) {
    return GraphValidationDiagnostics._(
      involvedNodeIds: List<String>.unmodifiable(involvedNodeIds),
      involvedRelationshipIds: List<String>.unmodifiable(
        involvedRelationshipIds,
      ),
      cyclePath: List<String>.unmodifiable(cyclePath),
    );
  }

  const GraphValidationDiagnostics._({
    required List<String> involvedNodeIds,
    required List<String> involvedRelationshipIds,
    required List<String> cyclePath,
  }) : _involvedNodeIds = involvedNodeIds,
       _involvedRelationshipIds = involvedRelationshipIds,
       _cyclePath = cyclePath;

  final List<String> _involvedNodeIds;
  final List<String> _involvedRelationshipIds;
  final List<String> _cyclePath;

  List<String> get involvedNodeIds => _involvedNodeIds;

  List<String> get involvedRelationshipIds => _involvedRelationshipIds;

  List<String> get cyclePath => _cyclePath;

  @override
  List<Object?> get props => [
    _involvedNodeIds,
    _involvedRelationshipIds,
    _cyclePath,
  ];
}
