import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/learning_timeline/domain/learning_node.dart';
import 'package:aveli/features/learning_timeline/domain/learning_timeline_types.dart';

void main() {
  group('LearningNodePayloadRef', () {
    test('owns only payload identity and optional version', () {
      const payloadRef = LearningNodePayloadRef(
        payloadType: 'lesson',
        payloadId: 'lesson-1',
        version: 'v1',
      );

      expect(payloadRef.payloadType, 'lesson');
      expect(payloadRef.payloadId, 'lesson-1');
      expect(payloadRef.version, 'v1');
    });

    test('supports omitted version', () {
      const payloadRef = LearningNodePayloadRef(
        payloadType: 'journal',
        payloadId: 'journal-1',
      );

      expect(payloadRef.version, isNull);
    });

    test('uses value equality', () {
      const first = LearningNodePayloadRef(
        payloadType: 'quiz',
        payloadId: 'quiz-1',
        version: 'v2',
      );
      const second = LearningNodePayloadRef(
        payloadType: 'quiz',
        payloadId: 'quiz-1',
        version: 'v2',
      );
      const different = LearningNodePayloadRef(
        payloadType: 'quiz',
        payloadId: 'quiz-1',
        version: 'v3',
      );

      expect(first, second);
      expect(first, isNot(different));
    });
  });

  group('LearningNode', () {
    test('owns only canonical node identity fields', () {
      final node = _node();

      expect(node.id, 'node-1');
      expect(node.timelineId, 'timeline-1');
      expect(node.kind, LearningNodeKind.lesson);
      expect(node.title, 'Lesson one');
      expect(node.payloadRef, _payloadRef());
    });

    test('has deterministic identity-based stable key', () {
      final node = _node();
      final samePositionElsewhere = _node(
        timelineId: 'timeline-2',
        id: 'node-1',
      );

      expect(node.stableKey, 'node:timeline-1:node-1');
      expect(samePositionElsewhere.stableKey, 'node:timeline-2:node-1');
    });

    test('uses value equality', () {
      final first = _node();
      final second = _node();
      final different = _node(id: 'node-2');

      expect(first, second);
      expect(first, isNot(different));
    });

    test('accepts an empty title as canonical identity data only', () {
      final node = _node(title: '');

      expect(node.title, '');
      expect(node.stableKey, 'node:timeline-1:node-1');
    });

    test('keeps payload reference without payload body', () {
      final payloadRef = _payloadRef(version: 'draft-7');
      final node = _node(payloadRef: payloadRef);

      expect(node.payloadRef, same(payloadRef));
      expect(node.payloadRef.payloadType, 'lesson');
      expect(node.payloadRef.payloadId, 'lesson-1');
      expect(node.payloadRef.version, 'draft-7');
    });

    test('source remains immutable and identity-only', () {
      final source = File(
        'lib/features/learning_timeline/domain/learning_node.dart',
      ).readAsStringSync();

      expect(source, contains('final class LearningNodePayloadRef'));
      expect(source, contains('final class LearningNode'));
      expect(source, contains('final String id;'));
      expect(source, contains('final String timelineId;'));
      expect(source, contains('final LearningNodeKind kind;'));
      expect(source, contains('final String title;'));
      expect(source, contains('final LearningNodePayloadRef payloadRef;'));
      expect(source, isNot(contains('set ')));
      expect(source, isNot(contains('Map<')));
    });

    test('source has no rules, relationships, runtime, or UI concepts', () {
      final source = File(
        'lib/features/learning_timeline/domain/learning_node.dart',
      ).readAsStringSync();

      expect(source, isNot(contains('LearningRule')));
      expect(source, isNot(contains('Rule')));
      expect(source, isNot(contains('relationship')));
      expect(source, isNot(contains('sourceNodeId')));
      expect(source, isNot(contains('targetNodeId')));
      expect(source, isNot(contains('availability')));
      expect(source, isNot(contains('completion')));
      expect(source, isNot(contains('progression')));
      expect(source, isNot(contains('visibility')));
      expect(source, isNot(contains('schedule')));
      expect(source, isNot(contains('reminder')));
      expect(source, isNot(contains('expiry')));
      expect(source, isNot(contains('learner')));
      expect(source, isNot(contains('runtime')));
      expect(source, isNot(contains('selection')));
      expect(source, isNot(contains('expanded')));
      expect(source, isNot(contains('presentation')));
      expect(source, isNot(contains('renderer')));
      expect(source, isNot(contains('widget')));
      expect(source, isNot(contains('package:flutter')));
      expect(source, isNot(contains('dart:ui')));
    });
  });
}

LearningNode _node({
  String id = 'node-1',
  String timelineId = 'timeline-1',
  LearningNodeKind kind = LearningNodeKind.lesson,
  String title = 'Lesson one',
  LearningNodePayloadRef? payloadRef,
}) {
  return LearningNode(
    id: id,
    timelineId: timelineId,
    kind: kind,
    title: title,
    payloadRef: payloadRef ?? _payloadRef(),
  );
}

LearningNodePayloadRef _payloadRef({
  String payloadType = 'lesson',
  String payloadId = 'lesson-1',
  String? version,
}) {
  return LearningNodePayloadRef(
    payloadType: payloadType,
    payloadId: payloadId,
    version: version,
  );
}
