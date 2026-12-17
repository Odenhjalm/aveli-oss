import 'package:equatable/equatable.dart';

import 'learning_timeline_types.dart';

final class LearningRelationship extends Equatable {
  const LearningRelationship({
    required this.id,
    required this.timelineId,
    required this.sourceNodeId,
    required this.targetNodeId,
    required this.kind,
  });

  final String id;
  final String timelineId;
  final String sourceNodeId;
  final String targetNodeId;
  final LearningRelationshipType kind;

  String get stableKey => 'relationship:$timelineId:$id';

  @override
  List<Object?> get props => [id, timelineId, sourceNodeId, targetNodeId, kind];
}
