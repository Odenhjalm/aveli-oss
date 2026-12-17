import 'package:equatable/equatable.dart';

import 'learning_timeline_types.dart';

final class LearningNodePayloadRef extends Equatable {
  const LearningNodePayloadRef({
    required this.payloadType,
    required this.payloadId,
    this.version,
  });

  final String payloadType;
  final String payloadId;
  final String? version;

  @override
  List<Object?> get props => [payloadType, payloadId, version];
}

final class LearningNode extends Equatable {
  const LearningNode({
    required this.id,
    required this.timelineId,
    required this.kind,
    required this.title,
    required this.payloadRef,
  });

  final String id;
  final String timelineId;
  final LearningNodeKind kind;
  final String title;
  final LearningNodePayloadRef payloadRef;

  String get stableKey => 'node:$timelineId:$id';

  @override
  List<Object?> get props => [id, timelineId, kind, title, payloadRef];
}
