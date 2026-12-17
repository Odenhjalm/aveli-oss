import 'package:equatable/equatable.dart';

import '../domain/learning_timeline.dart';
import 'learning_timeline_validation.dart';

final class LearningTimelineBuildResult extends Equatable {
  const LearningTimelineBuildResult({
    required this.timeline,
    required this.validation,
    required this.statistics,
  });

  final LearningTimeline timeline;
  final LearningTimelineValidation validation;
  final LearningTimelineBuildStatistics statistics;

  @override
  List<Object?> get props => [timeline, validation, statistics];
}

final class LearningTimelineBuildStatistics extends Equatable {
  const LearningTimelineBuildStatistics({
    this.inputNodeCount = 0,
    this.builtNodeCount = 0,
    this.excludedNodeCount = 0,
    this.inputRelationshipCount = 0,
    this.builtRelationshipCount = 0,
    this.excludedRelationshipCount = 0,
    this.inputRuleCount = 0,
    this.builtRuleCount = 0,
    this.excludedRuleCount = 0,
    this.validationIssueCount = 0,
    this.errorCount = 0,
    this.warningCount = 0,
    this.infoCount = 0,
  });

  final int inputNodeCount;
  final int builtNodeCount;
  final int excludedNodeCount;
  final int inputRelationshipCount;
  final int builtRelationshipCount;
  final int excludedRelationshipCount;
  final int inputRuleCount;
  final int builtRuleCount;
  final int excludedRuleCount;
  final int validationIssueCount;
  final int errorCount;
  final int warningCount;
  final int infoCount;

  static const empty = LearningTimelineBuildStatistics();

  @override
  List<Object?> get props => [
    inputNodeCount,
    builtNodeCount,
    excludedNodeCount,
    inputRelationshipCount,
    builtRelationshipCount,
    excludedRelationshipCount,
    inputRuleCount,
    builtRuleCount,
    excludedRuleCount,
    validationIssueCount,
    errorCount,
    warningCount,
    infoCount,
  ];
}
