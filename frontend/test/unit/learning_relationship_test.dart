import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/learning_timeline/domain/learning_relationship.dart';
import 'package:aveli/features/learning_timeline/domain/learning_timeline_types.dart';

void main() {
  group('LearningRelationship', () {
    test('uses value equality', () {
      const first = LearningRelationship(
        id: 'relationship-1',
        timelineId: 'timeline-1',
        sourceNodeId: 'node-1',
        targetNodeId: 'node-2',
        kind: LearningRelationshipType.follows,
      );
      const second = LearningRelationship(
        id: 'relationship-1',
        timelineId: 'timeline-1',
        sourceNodeId: 'node-1',
        targetNodeId: 'node-2',
        kind: LearningRelationshipType.follows,
      );
      const different = LearningRelationship(
        id: 'relationship-2',
        timelineId: 'timeline-1',
        sourceNodeId: 'node-1',
        targetNodeId: 'node-2',
        kind: LearningRelationshipType.follows,
      );

      expect(first, second);
      expect(first, isNot(different));
    });

    test('has deterministic stable key format', () {
      final relationship = _relationship();

      expect(relationship.stableKey, 'relationship:timeline-1:relationship-1');
    });

    test('preserves source node id', () {
      final relationship = _relationship(sourceNodeId: 'source-node');

      expect(relationship.sourceNodeId, 'source-node');
    });

    test('preserves target node id', () {
      final relationship = _relationship(targetNodeId: 'target-node');

      expect(relationship.targetNodeId, 'target-node');
    });

    test('preserves relationship kind', () {
      final relationship = _relationship(
        kind: LearningRelationshipType.requiresCompletionOf,
      );

      expect(relationship.kind, LearningRelationshipType.requiresCompletionOf);
    });

    test('preserves timeline id', () {
      final relationship = _relationship(timelineId: 'timeline-2');

      expect(relationship.timelineId, 'timeline-2');
      expect(relationship.stableKey, 'relationship:timeline-2:relationship-1');
    });

    test('source remains immutable and structural-reference only', () {
      final source = File(
        'lib/features/learning_timeline/domain/learning_relationship.dart',
      ).readAsStringSync();

      expect(source, contains('final class LearningRelationship'));
      expect(source, contains('final String id;'));
      expect(source, contains('final String timelineId;'));
      expect(source, contains('final String sourceNodeId;'));
      expect(source, contains('final String targetNodeId;'));
      expect(source, contains('final LearningRelationshipType kind;'));
      expect(source, isNot(contains('set ')));
      expect(source, isNot(contains('Map<')));
    });

    test('source has no forbidden imports', () {
      final source = File(
        'lib/features/learning_timeline/domain/learning_relationship.dart',
      ).readAsStringSync();

      expect(source, isNot(contains('package:flutter')));
      expect(source, isNot(contains('dart:ui')));
      expect(source, isNot(contains('backend')));
      expect(source, isNot(contains('repository')));
    });

    test('source has no forbidden concepts', () {
      final source = File(
        'lib/features/learning_timeline/domain/learning_relationship.dart',
      ).readAsStringSync();

      expect(source, isNot(contains('LearningRule')));
      expect(source, isNot(contains('Rule')));
      expect(source, isNot(contains('validation')));
      expect(source, isNot(contains('builder')));
      expect(source, isNot(contains('aggregate')));
      expect(source, isNot(contains('adjacency')));
      expect(source, isNot(contains('traverse')));
      expect(source, isNot(contains('children')));
      expect(source, isNot(contains('parent')));
      expect(source, isNot(contains('weight')));
      expect(source, isNot(contains('condition')));
      expect(source, isNot(contains('visibility')));
      expect(source, isNot(contains('runtime')));
      expect(source, isNot(contains('status')));
      expect(source, isNot(contains('order')));
      expect(source, isNot(contains('json')));
      expect(source, isNot(contains('presentation')));
      expect(source, isNot(contains('renderer')));
      expect(source, isNot(contains('widget')));
    });
  });
}

LearningRelationship _relationship({
  String id = 'relationship-1',
  String timelineId = 'timeline-1',
  String sourceNodeId = 'node-1',
  String targetNodeId = 'node-2',
  LearningRelationshipType kind = LearningRelationshipType.follows,
}) {
  return LearningRelationship(
    id: id,
    timelineId: timelineId,
    sourceNodeId: sourceNodeId,
    targetNodeId: targetNodeId,
    kind: kind,
  );
}
