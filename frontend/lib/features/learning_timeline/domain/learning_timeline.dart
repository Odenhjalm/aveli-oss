import 'package:equatable/equatable.dart';

import 'learning_node.dart';
import 'learning_relationship.dart';
import 'learning_rule.dart';
import 'learning_timeline_types.dart';

final class LearningTimelineOwnerRef extends Equatable {
  const LearningTimelineOwnerRef({required this.type, required this.id});

  final LearningTimelineOwnerType type;
  final String id;

  @override
  List<Object?> get props => [type, id];
}

final class LearningTimeline extends Equatable {
  factory LearningTimeline({
    required String id,
    required LearningTimelineOwnerRef ownerRef,
    required int version,
    required LearningTimelineLifecycle lifecycle,
    Iterable<LearningNode> nodes = const <LearningNode>[],
    Iterable<LearningRelationship> relationships =
        const <LearningRelationship>[],
    Iterable<LearningRule> rules = const <LearningRule>[],
  }) {
    return LearningTimeline._(
      id: id,
      ownerRef: ownerRef,
      version: version,
      lifecycle: lifecycle,
      nodes: List<LearningNode>.unmodifiable(nodes),
      relationships: List<LearningRelationship>.unmodifiable(relationships),
      rules: List<LearningRule>.unmodifiable(rules),
    );
  }

  const LearningTimeline._({
    required this.id,
    required this.ownerRef,
    required this.version,
    required this.lifecycle,
    required List<LearningNode> nodes,
    required List<LearningRelationship> relationships,
    required List<LearningRule> rules,
  }) : _nodes = nodes,
       _relationships = relationships,
       _rules = rules;

  final String id;
  final LearningTimelineOwnerRef ownerRef;
  final int version;
  final LearningTimelineLifecycle lifecycle;
  final List<LearningNode> _nodes;
  final List<LearningRelationship> _relationships;
  final List<LearningRule> _rules;

  String get stableKey => 'learningTimeline:$id';

  List<LearningNode> get nodes => _nodes;

  List<LearningRelationship> get relationships => _relationships;

  List<LearningRule> get rules => _rules;

  LearningNode? nodeById(String nodeId) {
    for (final node in _nodes) {
      if (node.id == nodeId) return node;
    }
    return null;
  }

  LearningRelationship? relationshipById(String relationshipId) {
    for (final relationship in _relationships) {
      if (relationship.id == relationshipId) return relationship;
    }
    return null;
  }

  LearningRule? ruleById(String ruleId) {
    for (final rule in _rules) {
      if (rule.id == ruleId) return rule;
    }
    return null;
  }

  List<LearningRule> rulesForNodeTarget(String nodeId) {
    return List<LearningRule>.unmodifiable(
      _rules.where((rule) {
        final target = rule.target;
        return target is LearningNodeRuleTarget && target.nodeId == nodeId;
      }),
    );
  }

  List<LearningRule> rulesForRelationshipTarget(String relationshipId) {
    return List<LearningRule>.unmodifiable(
      _rules.where((rule) {
        final target = rule.target;
        return target is LearningRelationshipRuleTarget &&
            target.relationshipId == relationshipId;
      }),
    );
  }

  @override
  List<Object?> get props => [
    id,
    ownerRef,
    version,
    lifecycle,
    _nodes,
    _relationships,
    _rules,
  ];
}
