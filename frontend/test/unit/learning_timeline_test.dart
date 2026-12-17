import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/learning_timeline/domain/learning_node.dart';
import 'package:aveli/features/learning_timeline/domain/learning_relationship.dart';
import 'package:aveli/features/learning_timeline/domain/learning_rule.dart';
import 'package:aveli/features/learning_timeline/domain/learning_timeline.dart';
import 'package:aveli/features/learning_timeline/domain/learning_timeline_types.dart';

void main() {
  group('LearningTimelineOwnerRef', () {
    test('uses owner type and id value equality', () {
      const first = LearningTimelineOwnerRef(
        type: LearningTimelineOwnerType.course,
        id: 'course-1',
      );
      const second = LearningTimelineOwnerRef(
        type: LearningTimelineOwnerType.course,
        id: 'course-1',
      );
      const different = LearningTimelineOwnerRef(
        type: LearningTimelineOwnerType.journey,
        id: 'journey-1',
      );

      expect(first, second);
      expect(first, isNot(different));
    });
  });

  group('LearningTimeline', () {
    test('accepts an empty timeline as a domain object', () {
      final timeline = _timeline();

      expect(timeline.id, 'timeline-1');
      expect(timeline.ownerRef, _ownerRef());
      expect(timeline.version, 1);
      expect(timeline.lifecycle, LearningTimelineLifecycle.draft);
      expect(timeline.nodes, isEmpty);
      expect(timeline.relationships, isEmpty);
      expect(timeline.rules, isEmpty);
      expect(timeline.nodeById('missing'), isNull);
      expect(timeline.relationshipById('missing'), isNull);
      expect(timeline.ruleById('missing'), isNull);
      expect(timeline.rulesForNodeTarget('missing'), isEmpty);
      expect(timeline.rulesForRelationshipTarget('missing'), isEmpty);
    });

    test('has deterministic identity-based stable key', () {
      final timeline = _timeline(id: 'timeline-2');

      expect(timeline.stableKey, 'learningTimeline:timeline-2');
    });

    test('uses value equality', () {
      final first = _timeline(
        nodes: [_node(id: 'node-1')],
        relationships: [_relationship(id: 'relationship-1')],
        rules: [_rule(id: 'rule-1')],
      );
      final second = _timeline(
        nodes: [_node(id: 'node-1')],
        relationships: [_relationship(id: 'relationship-1')],
        rules: [_rule(id: 'rule-1')],
      );
      final different = _timeline(id: 'timeline-2');

      expect(first, second);
      expect(first, isNot(different));
    });

    test('stores multiple nodes and supports node lookup', () {
      final node1 = _node(id: 'node-1');
      final node2 = _node(id: 'node-2', kind: LearningNodeKind.quiz);
      final timeline = _timeline(nodes: [node1, node2]);

      expect(timeline.nodes, [node1, node2]);
      expect(timeline.nodeById('node-1'), same(node1));
      expect(timeline.nodeById('node-2'), same(node2));
      expect(timeline.nodeById('node-3'), isNull);
    });

    test('stores multiple relationships and supports relationship lookup', () {
      final relationship1 = _relationship(id: 'relationship-1');
      final relationship2 = _relationship(
        id: 'relationship-2',
        sourceNodeId: 'node-2',
        targetNodeId: 'node-3',
      );
      final timeline = _timeline(relationships: [relationship1, relationship2]);

      expect(timeline.relationships, [relationship1, relationship2]);
      expect(timeline.relationshipById('relationship-1'), same(relationship1));
      expect(timeline.relationshipById('relationship-2'), same(relationship2));
      expect(timeline.relationshipById('relationship-3'), isNull);
    });

    test('stores multiple rules and supports rule lookup', () {
      final rule1 = _rule(id: 'rule-1');
      final rule2 = _rule(
        id: 'rule-2',
        kind: LearningRuleKind.completion,
        target: const LearningRuleTarget.relationship(
          relationshipId: 'relationship-1',
        ),
      );
      final timeline = _timeline(rules: [rule1, rule2]);

      expect(timeline.rules, [rule1, rule2]);
      expect(timeline.ruleById('rule-1'), same(rule1));
      expect(timeline.ruleById('rule-2'), same(rule2));
      expect(timeline.ruleById('rule-3'), isNull);
    });

    test('returns rules for node targets without executing them', () {
      final nodeRule1 = _rule(
        id: 'node-rule-1',
        target: const LearningRuleTarget.node(nodeId: 'node-1'),
      );
      final nodeRule2 = _rule(
        id: 'node-rule-2',
        kind: LearningRuleKind.visibility,
        target: const LearningRuleTarget.node(nodeId: 'node-1'),
      );
      final otherRule = _rule(
        id: 'relationship-rule',
        target: const LearningRuleTarget.relationship(
          relationshipId: 'relationship-1',
        ),
      );
      final timeline = _timeline(rules: [nodeRule1, nodeRule2, otherRule]);

      expect(timeline.rulesForNodeTarget('node-1'), [nodeRule1, nodeRule2]);
      expect(timeline.rulesForNodeTarget('node-2'), isEmpty);
    });

    test('returns rules for relationship targets without executing them', () {
      final relationshipRule = _rule(
        id: 'relationship-rule',
        target: const LearningRuleTarget.relationship(
          relationshipId: 'relationship-1',
        ),
      );
      final nodeRule = _rule(
        id: 'node-rule',
        target: const LearningRuleTarget.node(nodeId: 'node-1'),
      );
      final timeline = _timeline(rules: [relationshipRule, nodeRule]);

      expect(timeline.rulesForRelationshipTarget('relationship-1'), [
        relationshipRule,
      ]);
      expect(timeline.rulesForRelationshipTarget('relationship-2'), isEmpty);
    });

    test('does not expose mutable aggregate lists', () {
      final sourceNodes = <LearningNode>[_node(id: 'node-1')];
      final sourceRelationships = <LearningRelationship>[_relationship()];
      final sourceRules = <LearningRule>[_rule()];
      final timeline = _timeline(
        nodes: sourceNodes,
        relationships: sourceRelationships,
        rules: sourceRules,
      );

      sourceNodes.add(_node(id: 'node-2'));
      sourceRelationships.add(_relationship(id: 'relationship-2'));
      sourceRules.add(_rule(id: 'rule-2'));

      expect(timeline.nodes, hasLength(1));
      expect(timeline.relationships, hasLength(1));
      expect(timeline.rules, hasLength(1));
      expect(
        () => timeline.nodes.add(_node(id: 'node-3')),
        throwsUnsupportedError,
      );
      expect(
        () => timeline.relationships.add(_relationship(id: 'relationship-3')),
        throwsUnsupportedError,
      );
      expect(
        () => timeline.rules.add(_rule(id: 'rule-3')),
        throwsUnsupportedError,
      );
    });

    test('source has no validation, statistics, runtime, or UI concerns', () {
      final source = File(
        'lib/features/learning_timeline/domain/learning_timeline.dart',
      ).readAsStringSync();

      expect(source, isNot(contains('Validation')));
      expect(source, isNot(contains('validation')));
      expect(source, isNot(contains('Statistics')));
      expect(source, isNot(contains('statistics')));
      expect(source, isNot(contains('BuildResult')));
      expect(source, isNot(contains('builder')));
      expect(source, isNot(contains('Builder')));
      expect(source, isNot(contains('learner')));
      expect(source, isNot(contains('runtime')));
      expect(source, isNot(contains('unlock')));
      expect(source, isNot(contains('access')));
      expect(source, isNot(contains('completionRow')));
      expect(source, isNot(contains('projection')));
      expect(source, isNot(contains('displayNumber')));
      expect(source, isNot(contains('selected')));
      expect(source, isNot(contains('expanded')));
      expect(source, isNot(contains('focused')));
      expect(source, isNot(contains('loading')));
      expect(source, isNot(contains('dirty')));
      expect(source, isNot(contains('uiError')));
      expect(source, isNot(contains('presentation')));
      expect(source, isNot(contains('renderer')));
      expect(source, isNot(contains('widget')));
      expect(source, isNot(contains('package:flutter')));
      expect(source, isNot(contains('dart:ui')));
    });

    test('source has no rule execution or graph traversal behavior', () {
      final source = File(
        'lib/features/learning_timeline/domain/learning_timeline.dart',
      ).readAsStringSync();

      expect(source, isNot(contains('execute(')));
      expect(source, isNot(contains('evaluate(')));
      expect(source, isNot(contains('isAvailable(')));
      expect(source, isNot(contains('isComplete(')));
      expect(source, isNot(contains('traverse')));
      expect(source, isNot(contains('adjacency')));
      expect(source, isNot(contains('childrenFor')));
      expect(source, isNot(contains('parentsFor')));
      expect(source, isNot(contains('duplicate')));
      expect(source, isNot(contains('throw ')));
    });
  });
}

LearningTimeline _timeline({
  String id = 'timeline-1',
  LearningTimelineOwnerRef? ownerRef,
  int version = 1,
  LearningTimelineLifecycle lifecycle = LearningTimelineLifecycle.draft,
  Iterable<LearningNode> nodes = const <LearningNode>[],
  Iterable<LearningRelationship> relationships = const <LearningRelationship>[],
  Iterable<LearningRule> rules = const <LearningRule>[],
}) {
  return LearningTimeline(
    id: id,
    ownerRef: ownerRef ?? _ownerRef(),
    version: version,
    lifecycle: lifecycle,
    nodes: nodes,
    relationships: relationships,
    rules: rules,
  );
}

LearningTimelineOwnerRef _ownerRef({
  LearningTimelineOwnerType type = LearningTimelineOwnerType.course,
  String id = 'course-1',
}) {
  return LearningTimelineOwnerRef(type: type, id: id);
}

LearningNode _node({
  String id = 'node-1',
  LearningNodeKind kind = LearningNodeKind.lesson,
}) {
  return LearningNode(
    id: id,
    timelineId: 'timeline-1',
    kind: kind,
    title: 'Node $id',
    payloadRef: LearningNodePayloadRef(payloadType: kind.value, payloadId: id),
  );
}

LearningRelationship _relationship({
  String id = 'relationship-1',
  String sourceNodeId = 'node-1',
  String targetNodeId = 'node-2',
  LearningRelationshipType kind = LearningRelationshipType.follows,
}) {
  return LearningRelationship(
    id: id,
    timelineId: 'timeline-1',
    sourceNodeId: sourceNodeId,
    targetNodeId: targetNodeId,
    kind: kind,
  );
}

LearningRule _rule({
  String id = 'rule-1',
  LearningRuleKind kind = LearningRuleKind.availability,
  LearningRuleTarget target = const LearningRuleTarget.node(nodeId: 'node-1'),
}) {
  return LearningRule(
    id: id,
    timelineId: 'timeline-1',
    kind: kind,
    target: target,
    composition: LearningRuleComposition.all,
  );
}
