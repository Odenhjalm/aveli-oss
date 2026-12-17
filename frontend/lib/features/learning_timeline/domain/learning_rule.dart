import 'package:equatable/equatable.dart';

import 'learning_timeline_types.dart';

final class LearningRule extends Equatable {
  const LearningRule({
    required this.id,
    required this.timelineId,
    required this.kind,
    required this.target,
    required this.composition,
    this.parameters = const LearningRuleParameters.empty(),
  });

  final String id;
  final String timelineId;
  final LearningRuleKind kind;
  final LearningRuleTarget target;
  final LearningRuleComposition composition;
  final LearningRuleParameters parameters;

  String get stableKey => 'rule:$timelineId:$id';

  @override
  List<Object?> get props => [
    id,
    timelineId,
    kind,
    target,
    composition,
    parameters,
  ];
}

sealed class LearningRuleTarget extends Equatable {
  const LearningRuleTarget();

  const factory LearningRuleTarget.timeline() = LearningTimelineRuleTarget;

  const factory LearningRuleTarget.node({required String nodeId}) =
      LearningNodeRuleTarget;

  const factory LearningRuleTarget.relationship({
    required String relationshipId,
  }) = LearningRelationshipRuleTarget;

  LearningRuleTargetType get type;

  String? get targetId;
}

final class LearningTimelineRuleTarget extends LearningRuleTarget {
  const LearningTimelineRuleTarget();

  @override
  LearningRuleTargetType get type => LearningRuleTargetType.timeline;

  @override
  String? get targetId => null;

  @override
  List<Object?> get props => [type];
}

final class LearningNodeRuleTarget extends LearningRuleTarget {
  const LearningNodeRuleTarget({required this.nodeId});

  final String nodeId;

  @override
  LearningRuleTargetType get type => LearningRuleTargetType.node;

  @override
  String get targetId => nodeId;

  @override
  List<Object?> get props => [type, nodeId];
}

final class LearningRelationshipRuleTarget extends LearningRuleTarget {
  const LearningRelationshipRuleTarget({required this.relationshipId});

  final String relationshipId;

  @override
  LearningRuleTargetType get type => LearningRuleTargetType.relationship;

  @override
  String get targetId => relationshipId;

  @override
  List<Object?> get props => [type, relationshipId];
}

final class LearningRuleParameters extends Equatable {
  factory LearningRuleParameters([
    Iterable<LearningRuleParameter> parameters =
        const <LearningRuleParameter>[],
  ]) {
    final orderedParameters = List<LearningRuleParameter>.of(parameters)
      ..sort((first, second) => first.key.compareTo(second.key));
    return LearningRuleParameters._(
      List<LearningRuleParameter>.unmodifiable(orderedParameters),
    );
  }

  const LearningRuleParameters.empty()
    : _parameters = const <LearningRuleParameter>[];

  const LearningRuleParameters._(this._parameters);

  final List<LearningRuleParameter> _parameters;

  List<LearningRuleParameter> get parameters => _parameters;

  @override
  List<Object?> get props => [_parameters];
}

final class LearningRuleParameter extends Equatable {
  const LearningRuleParameter({required this.key, required this.value});

  final String key;
  final LearningRuleParameterValue value;

  @override
  List<Object?> get props => [key, value];
}

sealed class LearningRuleParameterValue extends Equatable {
  const LearningRuleParameterValue();

  Object get value;
}

final class LearningRuleStringParameterValue
    extends LearningRuleParameterValue {
  const LearningRuleStringParameterValue(this.value);

  @override
  final String value;

  @override
  List<Object?> get props => [value];
}

final class LearningRuleIntParameterValue extends LearningRuleParameterValue {
  const LearningRuleIntParameterValue(this.value);

  @override
  final int value;

  @override
  List<Object?> get props => [value];
}

final class LearningRuleDoubleParameterValue
    extends LearningRuleParameterValue {
  const LearningRuleDoubleParameterValue(this.value);

  @override
  final double value;

  @override
  List<Object?> get props => [value];
}

final class LearningRuleBoolParameterValue extends LearningRuleParameterValue {
  const LearningRuleBoolParameterValue(this.value);

  @override
  final bool value;

  @override
  List<Object?> get props => [value];
}

final class LearningRuleStringListParameterValue
    extends LearningRuleParameterValue {
  factory LearningRuleStringListParameterValue(Iterable<String> value) {
    return LearningRuleStringListParameterValue._(
      List<String>.unmodifiable(value),
    );
  }

  const LearningRuleStringListParameterValue._(this.value);

  @override
  final List<String> value;

  @override
  List<Object?> get props => [value];
}
