import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/learning_timeline/application/learning_timeline_validation.dart';
import 'package:aveli/features/learning_timeline/domain/learning_timeline_types.dart';

void main() {
  group('LearningTimelineValidation', () {
    test('empty validation has no errors, warnings, or infos', () {
      const validation = LearningTimelineValidation.empty();

      expect(validation.issues, isEmpty);
      expect(validation.hasErrors, isFalse);
      expect(validation.hasWarnings, isFalse);
      expect(validation.hasInfos, isFalse);
      expect(validation.errors, isEmpty);
      expect(validation.warnings, isEmpty);
      expect(validation.infos, isEmpty);
    });

    test('reports errors, warnings, and infos by issue-owned severity', () {
      final error = _identityIssue();
      final warning = _orderingIssue(
        severity: LearningTimelineValidationSeverity.warning,
      );
      final info = _builderInputIssue(
        severity: LearningTimelineValidationSeverity.info,
      );
      final validation = LearningTimelineValidation(
        issues: [error, warning, info],
      );

      expect(validation.hasErrors, isTrue);
      expect(validation.hasWarnings, isTrue);
      expect(validation.hasInfos, isTrue);
      expect(validation.errors, [error]);
      expect(validation.warnings, [warning]);
      expect(validation.infos, [info]);
      expect(
        validation.issuesForSeverity(LearningTimelineValidationSeverity.error),
        [error],
      );
    });

    test('filters by derived issue family', () {
      final identityIssue = _identityIssue();
      final ruleIssue = _ruleIssue();
      final validation = LearningTimelineValidation(
        issues: [identityIssue, ruleIssue],
      );

      expect(
        validation.issuesForFamily(LearningTimelineValidationFamily.identity),
        [identityIssue],
      );
      expect(
        validation.issuesForFamily(LearningTimelineValidationFamily.rule),
        [ruleIssue],
      );
    });

    test('does not expose mutable issue lists', () {
      final sourceIssues = <LearningTimelineValidationIssue>[_identityIssue()];
      final validation = LearningTimelineValidation(issues: sourceIssues);

      sourceIssues.add(_ruleIssue());

      expect(validation.issues, hasLength(1));
      expect(() => validation.issues.add(_ruleIssue()), throwsUnsupportedError);
      expect(() => validation.errors.add(_ruleIssue()), throwsUnsupportedError);
    });
  });

  group('issue families', () {
    test('each issue subclass exposes the correct derived family', () {
      final issues = <LearningTimelineValidationIssue>[
        _identityIssue(),
        _ownerIssue(),
        _lifecycleIssue(),
        _versionIssue(),
        _nodeIssue(),
        _payloadIssue(),
        _relationshipIssue(),
        _ruleIssue(),
        _orderingIssue(),
        _graphIssue(),
        _builderInputIssue(),
      ];

      expect(issues.map((issue) => issue.family), [
        LearningTimelineValidationFamily.identity,
        LearningTimelineValidationFamily.owner,
        LearningTimelineValidationFamily.lifecycle,
        LearningTimelineValidationFamily.version,
        LearningTimelineValidationFamily.node,
        LearningTimelineValidationFamily.payload,
        LearningTimelineValidationFamily.relationship,
        LearningTimelineValidationFamily.rule,
        LearningTimelineValidationFamily.ordering,
        LearningTimelineValidationFamily.graph,
        LearningTimelineValidationFamily.builderInput,
      ]);
    });

    test('stable issue key is deterministic', () {
      final first = _identityIssue();
      final second = _identityIssue();

      expect(first.stableIssueKey, second.stableIssueKey);
      expect(
        first.stableIssueKey,
        'learningTimelineValidation:identity:identity:duplicateNodeId:'
        'node:timeline:timeline-1:source:node-1',
      );
    });

    test('uses value equality', () {
      final first = _ruleIssue();
      final second = _ruleIssue();
      final different = _ruleIssue(
        type: RuleValidationIssueType.invalidRuleParameters,
      );

      expect(first, second);
      expect(first, isNot(different));
    });

    test('severity belongs to each issue', () {
      final issue = _graphIssue(
        severity: LearningTimelineValidationSeverity.warning,
      );

      expect(issue.severity, LearningTimelineValidationSeverity.warning);
      expect(issue.family, LearningTimelineValidationFamily.graph);
    });
  });

  group('diagnostics', () {
    test('identity diagnostics are typed and immutable', () {
      final duplicateRefs = <LearningTimelineValidationSourceRef>[
        _sourceRef(sourceId: 'node-1-a'),
      ];
      final diagnostics = IdentityValidationDiagnostics(
        entityKind: LearningTimelineValidationEntityKind.node,
        entityId: 'node-1',
        duplicateSourceRefs: duplicateRefs,
      );

      duplicateRefs.add(_sourceRef(sourceId: 'node-1-b'));

      expect(diagnostics.entityKind, LearningTimelineValidationEntityKind.node);
      expect(diagnostics.entityId, 'node-1');
      expect(diagnostics.duplicateSourceRefs, hasLength(1));
      expect(
        () => diagnostics.duplicateSourceRefs.add(
          _sourceRef(sourceId: 'node-1-c'),
        ),
        throwsUnsupportedError,
      );
    });

    test('relationship diagnostics are typed', () {
      const diagnostics = RelationshipValidationDiagnostics(
        relationshipId: 'relationship-1',
        sourceNodeId: 'node-1',
        targetNodeId: 'missing-node',
      );

      expect(diagnostics.relationshipId, 'relationship-1');
      expect(diagnostics.sourceNodeId, 'node-1');
      expect(diagnostics.targetNodeId, 'missing-node');
    });

    test('rule diagnostics are typed', () {
      const diagnostics = RuleValidationDiagnostics(
        ruleId: 'rule-1',
        targetType: LearningRuleTargetType.node,
        targetId: 'node-1',
        parameterName: 'offsetDays',
      );

      expect(diagnostics.ruleId, 'rule-1');
      expect(diagnostics.targetType, LearningRuleTargetType.node);
      expect(diagnostics.targetId, 'node-1');
      expect(diagnostics.parameterName, 'offsetDays');
    });

    test('graph diagnostics are typed and immutable', () {
      final nodeIds = <String>['node-1', 'node-2'];
      final relationshipIds = <String>['relationship-1'];
      final cyclePath = <String>['node-1', 'node-2', 'node-1'];
      final diagnostics = GraphValidationDiagnostics(
        involvedNodeIds: nodeIds,
        involvedRelationshipIds: relationshipIds,
        cyclePath: cyclePath,
      );

      nodeIds.add('node-3');
      relationshipIds.add('relationship-2');
      cyclePath.add('node-3');

      expect(diagnostics.involvedNodeIds, ['node-1', 'node-2']);
      expect(diagnostics.involvedRelationshipIds, ['relationship-1']);
      expect(diagnostics.cyclePath, ['node-1', 'node-2', 'node-1']);
      expect(
        () => diagnostics.involvedNodeIds.add('node-4'),
        throwsUnsupportedError,
      );
      expect(
        () => diagnostics.involvedRelationshipIds.add('relationship-3'),
        throwsUnsupportedError,
      );
      expect(() => diagnostics.cyclePath.add('node-4'), throwsUnsupportedError);
    });

    test('source refs have deterministic stable keys', () {
      const sourceRef = LearningTimelineValidationSourceRef(
        kind: LearningTimelineValidationSourceKind.relationship,
        timelineId: 'timeline-1',
        sourceId: 'relationship-1',
      );

      expect(
        sourceRef.stableKey,
        'relationship:timeline:timeline-1:source:relationship-1',
      );
    });
  });

  group('source boundaries', () {
    test('family is derived, not caller-supplied mutable state', () {
      final source = _source();

      expect(source, contains('LearningTimelineValidationFamily get family;'));
      expect(source, isNot(contains('final LearningTimelineValidationFamily')));
      expect(source, isNot(contains('required this.family')));
      expect(source, isNot(contains('this.family =')));
    });

    test('uses family-owned issue enums instead of one global mega enum', () {
      final source = _source();

      expect(
        source,
        isNot(contains('enum LearningTimelineValidationIssueType')),
      );
      expect(source, contains('enum IdentityValidationIssueType'));
      expect(source, contains('enum RelationshipValidationIssueType'));
      expect(source, contains('enum RuleValidationIssueType'));
      expect(source, contains('enum GraphValidationIssueType'));
    });

    test('validation does not own LearningTimeline or builder results', () {
      final source = _source();

      expect(source, isNot(contains("learning_timeline.dart")));
      expect(source, isNot(contains('final LearningTimeline ')));
      expect(source, isNot(contains('LearningTimeline timeline')));
      expect(source, isNot(contains('BuildResult')));
      expect(source, isNot(contains('Statistics')));
      expect(source, isNot(contains('statistics')));
    });

    test(
      'source has no Flutter, runtime learner, UI, or mutation concerns',
      () {
        final source = _source();

        expect(source, isNot(contains('package:flutter')));
        expect(source, isNot(contains('dart:ui')));
        expect(source, isNot(contains('learner')));
        expect(source, isNot(contains('currentState')));
        expect(source, isNot(contains('unlockState')));
        expect(source, isNot(contains('completionRow')));
        expect(source, isNot(contains('DateTime')));
        expect(source, isNot(contains('execute(')));
        expect(source, isNot(contains('evaluate(')));
        expect(source, isNot(contains('isAvailable(')));
        expect(source, isNot(contains('isComplete(')));
        expect(source, isNot(contains('mutate')));
        expect(source, isNot(contains('repair')));
        expect(source, isNot(contains('presentation')));
        expect(source, isNot(contains('renderer')));
        expect(source, isNot(contains('widget')));
      },
    );
  });
}

IdentityValidationIssue _identityIssue({
  LearningTimelineValidationSeverity severity =
      LearningTimelineValidationSeverity.error,
  IdentityValidationIssueType type =
      IdentityValidationIssueType.duplicateNodeId,
}) {
  return IdentityValidationIssue(
    severity: severity,
    type: type,
    builderStage: LearningTimelineValidationBuilderStage.identity,
    sourceRef: _sourceRef(),
    summary: 'Duplicate node id.',
    diagnostics: IdentityValidationDiagnostics(
      entityKind: LearningTimelineValidationEntityKind.node,
      entityId: 'node-1',
      duplicateSourceRefs: [_sourceRef(sourceId: 'node-1-a')],
    ),
  );
}

OwnerValidationIssue _ownerIssue() {
  return const OwnerValidationIssue(
    severity: LearningTimelineValidationSeverity.error,
    type: OwnerValidationIssueType.missingOwner,
    builderStage: LearningTimelineValidationBuilderStage.owner,
    sourceRef: LearningTimelineValidationSourceRef(
      kind: LearningTimelineValidationSourceKind.owner,
      timelineId: 'timeline-1',
      sourceId: 'owner-1',
    ),
    summary: 'Missing owner.',
  );
}

LifecycleValidationIssue _lifecycleIssue() {
  return const LifecycleValidationIssue(
    severity: LearningTimelineValidationSeverity.error,
    type: LifecycleValidationIssueType.unsupportedLifecycle,
    builderStage: LearningTimelineValidationBuilderStage.lifecycle,
    sourceRef: LearningTimelineValidationSourceRef(
      kind: LearningTimelineValidationSourceKind.timeline,
      timelineId: 'timeline-1',
      sourceId: 'timeline-1',
    ),
    summary: 'Unsupported lifecycle.',
  );
}

VersionValidationIssue _versionIssue() {
  return const VersionValidationIssue(
    severity: LearningTimelineValidationSeverity.error,
    type: VersionValidationIssueType.invalidVersion,
    builderStage: LearningTimelineValidationBuilderStage.version,
    sourceRef: LearningTimelineValidationSourceRef(
      kind: LearningTimelineValidationSourceKind.timeline,
      timelineId: 'timeline-1',
      sourceId: 'timeline-1',
    ),
    summary: 'Invalid version.',
  );
}

NodeValidationIssue _nodeIssue() {
  return const NodeValidationIssue(
    severity: LearningTimelineValidationSeverity.error,
    type: NodeValidationIssueType.unsupportedNodeKind,
    builderStage: LearningTimelineValidationBuilderStage.node,
    sourceRef: LearningTimelineValidationSourceRef(
      kind: LearningTimelineValidationSourceKind.node,
      timelineId: 'timeline-1',
      sourceId: 'node-1',
    ),
    summary: 'Unsupported node kind.',
  );
}

PayloadValidationIssue _payloadIssue() {
  return const PayloadValidationIssue(
    severity: LearningTimelineValidationSeverity.error,
    type: PayloadValidationIssueType.missingPayloadRef,
    builderStage: LearningTimelineValidationBuilderStage.payload,
    sourceRef: LearningTimelineValidationSourceRef(
      kind: LearningTimelineValidationSourceKind.payload,
      timelineId: 'timeline-1',
      sourceId: 'payload-1',
    ),
    summary: 'Missing payload reference.',
  );
}

RelationshipValidationIssue _relationshipIssue() {
  return const RelationshipValidationIssue(
    severity: LearningTimelineValidationSeverity.error,
    type: RelationshipValidationIssueType.missingTargetNode,
    builderStage: LearningTimelineValidationBuilderStage.relationship,
    sourceRef: LearningTimelineValidationSourceRef(
      kind: LearningTimelineValidationSourceKind.relationship,
      timelineId: 'timeline-1',
      sourceId: 'relationship-1',
    ),
    summary: 'Missing relationship target.',
    diagnostics: RelationshipValidationDiagnostics(
      relationshipId: 'relationship-1',
      sourceNodeId: 'node-1',
      targetNodeId: 'missing-node',
    ),
  );
}

RuleValidationIssue _ruleIssue({
  RuleValidationIssueType type = RuleValidationIssueType.missingRuleTarget,
}) {
  return RuleValidationIssue(
    severity: LearningTimelineValidationSeverity.error,
    type: type,
    builderStage: LearningTimelineValidationBuilderStage.rule,
    sourceRef: const LearningTimelineValidationSourceRef(
      kind: LearningTimelineValidationSourceKind.rule,
      timelineId: 'timeline-1',
      sourceId: 'rule-1',
    ),
    summary: 'Missing rule target.',
    diagnostics: const RuleValidationDiagnostics(ruleId: 'rule-1'),
  );
}

OrderingValidationIssue _orderingIssue({
  LearningTimelineValidationSeverity severity =
      LearningTimelineValidationSeverity.error,
}) {
  return OrderingValidationIssue(
    severity: severity,
    type: OrderingValidationIssueType.duplicateSiblingOrder,
    builderStage: LearningTimelineValidationBuilderStage.ordering,
    sourceRef: const LearningTimelineValidationSourceRef(
      kind: LearningTimelineValidationSourceKind.ordering,
      timelineId: 'timeline-1',
      sourceId: 'node-order',
    ),
    summary: 'Duplicate sibling order.',
  );
}

GraphValidationIssue _graphIssue({
  LearningTimelineValidationSeverity severity =
      LearningTimelineValidationSeverity.error,
}) {
  return GraphValidationIssue(
    severity: severity,
    type: GraphValidationIssueType.dependencyCycle,
    builderStage: LearningTimelineValidationBuilderStage.graph,
    sourceRef: const LearningTimelineValidationSourceRef(
      kind: LearningTimelineValidationSourceKind.graph,
      timelineId: 'timeline-1',
      sourceId: 'dependency-cycle',
    ),
    summary: 'Dependency cycle.',
    diagnostics: GraphValidationDiagnostics(
      involvedNodeIds: const ['node-1', 'node-2'],
      involvedRelationshipIds: const ['relationship-1'],
      cyclePath: const ['node-1', 'node-2', 'node-1'],
    ),
  );
}

BuilderInputValidationIssue _builderInputIssue({
  LearningTimelineValidationSeverity severity =
      LearningTimelineValidationSeverity.error,
}) {
  return BuilderInputValidationIssue(
    severity: severity,
    type: BuilderInputValidationIssueType.missingInputCollection,
    builderStage: LearningTimelineValidationBuilderStage.builderInput,
    sourceRef: const LearningTimelineValidationSourceRef.input(
      sourceId: 'nodes',
    ),
    summary: 'Missing nodes input.',
  );
}

LearningTimelineValidationSourceRef _sourceRef({String sourceId = 'node-1'}) {
  return LearningTimelineValidationSourceRef(
    kind: LearningTimelineValidationSourceKind.node,
    timelineId: 'timeline-1',
    sourceId: sourceId,
  );
}

String _source() {
  return File(
    'lib/features/learning_timeline/application/'
    'learning_timeline_validation.dart',
  ).readAsStringSync();
}
