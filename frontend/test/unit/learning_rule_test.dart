import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/learning_timeline/domain/learning_rule.dart';
import 'package:aveli/features/learning_timeline/domain/learning_timeline_types.dart';

void main() {
  group('LearningRuleTarget', () {
    test('supports timeline target', () {
      const target = LearningRuleTarget.timeline();

      expect(target.type, LearningRuleTargetType.timeline);
      expect(target.targetId, isNull);
    });

    test('supports node target', () {
      const target = LearningRuleTarget.node(nodeId: 'node-1');

      expect(target.type, LearningRuleTargetType.node);
      expect(target.targetId, 'node-1');
      expect(target, isA<LearningNodeRuleTarget>());
    });

    test('supports relationship target', () {
      const target = LearningRuleTarget.relationship(
        relationshipId: 'relationship-1',
      );

      expect(target.type, LearningRuleTargetType.relationship);
      expect(target.targetId, 'relationship-1');
      expect(target, isA<LearningRelationshipRuleTarget>());
    });

    test('uses value equality', () {
      const first = LearningRuleTarget.node(nodeId: 'node-1');
      const second = LearningRuleTarget.node(nodeId: 'node-1');
      const different = LearningRuleTarget.node(nodeId: 'node-2');

      expect(first, second);
      expect(first, isNot(different));
    });
  });

  group('LearningRuleParameters', () {
    test('stores immutable typed parameters', () {
      final sourceParameters = <LearningRuleParameter>[
        const LearningRuleParameter(
          key: 'offsetDays',
          value: LearningRuleIntParameterValue(3),
        ),
      ];
      final parameters = LearningRuleParameters(sourceParameters);

      sourceParameters.add(
        const LearningRuleParameter(
          key: 'lateMutation',
          value: LearningRuleBoolParameterValue(true),
        ),
      );

      expect(parameters.parameters, hasLength(1));
      expect(
        () => parameters.parameters.add(
          const LearningRuleParameter(
            key: 'anotherMutation',
            value: LearningRuleBoolParameterValue(false),
          ),
        ),
        throwsUnsupportedError,
      );
    });

    test('uses deterministic value equality independent of input order', () {
      final first = LearningRuleParameters(const [
        LearningRuleParameter(
          key: 'b',
          value: LearningRuleStringParameterValue('second'),
        ),
        LearningRuleParameter(
          key: 'a',
          value: LearningRuleStringParameterValue('first'),
        ),
      ]);
      final second = LearningRuleParameters(const [
        LearningRuleParameter(
          key: 'a',
          value: LearningRuleStringParameterValue('first'),
        ),
        LearningRuleParameter(
          key: 'b',
          value: LearningRuleStringParameterValue('second'),
        ),
      ]);

      expect(first, second);
      expect(first.parameters.map((parameter) => parameter.key), ['a', 'b']);
    });

    test('stores immutable string-list parameter values', () {
      final sourceList = <String>['node-1'];
      final value = LearningRuleStringListParameterValue(sourceList);

      sourceList.add('node-2');

      expect(value.value, ['node-1']);
      expect(() => value.value.add('node-3'), throwsUnsupportedError);
    });

    test('supports primitive parameter value types', () {
      const stringValue = LearningRuleStringParameterValue('sv-SE');
      const intValue = LearningRuleIntParameterValue(2);
      const doubleValue = LearningRuleDoubleParameterValue(0.75);
      const boolValue = LearningRuleBoolParameterValue(true);

      expect(stringValue.value, 'sv-SE');
      expect(intValue.value, 2);
      expect(doubleValue.value, 0.75);
      expect(boolValue.value, isTrue);
    });
  });

  group('LearningRule', () {
    test('uses value equality', () {
      final first = _rule();
      final second = _rule();
      final different = _rule(id: 'rule-2');

      expect(first, second);
      expect(first, isNot(different));
    });

    test('has deterministic stable key', () {
      final rule = _rule();

      expect(rule.stableKey, 'rule:timeline-1:rule-1');
    });

    test('preserves declarative identity and target fields', () {
      final target = const LearningRuleTarget.relationship(
        relationshipId: 'relationship-1',
      );
      final rule = _rule(
        kind: LearningRuleKind.progression,
        target: target,
        composition: LearningRuleComposition.ordered,
      );

      expect(rule.id, 'rule-1');
      expect(rule.timelineId, 'timeline-1');
      expect(rule.kind, LearningRuleKind.progression);
      expect(rule.target, target);
      expect(rule.composition, LearningRuleComposition.ordered);
    });

    test('preserves immutable typed parameters', () {
      final parameters = LearningRuleParameters(const [
        LearningRuleParameter(
          key: 'maxAttempts',
          value: LearningRuleIntParameterValue(3),
        ),
      ]);
      final rule = _rule(parameters: parameters);

      expect(rule.parameters, parameters);
      expect(rule.parameters.parameters.single.key, 'maxAttempts');
      expect(
        rule.parameters.parameters.single.value,
        const LearningRuleIntParameterValue(3),
      );
    });

    test('source remains immutable and declarative only', () {
      final source = File(
        'lib/features/learning_timeline/domain/learning_rule.dart',
      ).readAsStringSync();

      expect(source, contains('final class LearningRule'));
      expect(source, contains('final String id;'));
      expect(source, contains('final String timelineId;'));
      expect(source, contains('final LearningRuleKind kind;'));
      expect(source, contains('final LearningRuleTarget target;'));
      expect(source, contains('final LearningRuleComposition composition;'));
      expect(source, contains('final LearningRuleParameters parameters;'));
      expect(source, isNot(contains('set ')));
    });

    test('source has no execution or runtime methods', () {
      final source = File(
        'lib/features/learning_timeline/domain/learning_rule.dart',
      ).readAsStringSync();

      expect(source, isNot(contains('execute(')));
      expect(source, isNot(contains('evaluate(')));
      expect(source, isNot(contains('isAvailable(')));
      expect(source, isNot(contains('isComplete(')));
      expect(source, isNot(contains('currentState')));
      expect(source, isNot(contains('learner')));
      expect(source, isNot(contains('runtime')));
      expect(source, isNot(contains('unlockState')));
      expect(source, isNot(contains('completionRow')));
      expect(source, isNot(contains('notificationDelivery')));
      expect(source, isNot(contains('DateTime')));
    });

    test('source has no forbidden dependencies', () {
      final source = File(
        'lib/features/learning_timeline/domain/learning_rule.dart',
      ).readAsStringSync();

      expect(source, isNot(contains('package:flutter')));
      expect(source, isNot(contains('dart:ui')));
      expect(source, isNot(contains('builder')));
      expect(source, isNot(contains('Builder')));
      expect(source, isNot(contains('repository')));
      expect(source, isNot(contains('service')));
      expect(source, isNot(contains('Function')));
      expect(source, isNot(contains('callback')));
      expect(source, isNot(contains('selection')));
      expect(source, isNot(contains('focus')));
      expect(source, isNot(contains('interaction')));
      expect(source, isNot(contains('presentation')));
      expect(source, isNot(contains('renderer')));
      expect(source, isNot(contains('widget')));
    });
  });
}

LearningRule _rule({
  String id = 'rule-1',
  String timelineId = 'timeline-1',
  LearningRuleKind kind = LearningRuleKind.availability,
  LearningRuleTarget target = const LearningRuleTarget.node(nodeId: 'node-1'),
  LearningRuleComposition composition = LearningRuleComposition.all,
  LearningRuleParameters parameters = const LearningRuleParameters.empty(),
}) {
  return LearningRule(
    id: id,
    timelineId: timelineId,
    kind: kind,
    target: target,
    composition: composition,
    parameters: parameters,
  );
}
