import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/learning_timeline/application/learning_timeline_build_result.dart';
import 'package:aveli/features/learning_timeline/application/learning_timeline_validation.dart';
import 'package:aveli/features/learning_timeline/domain/learning_node.dart';
import 'package:aveli/features/learning_timeline/domain/learning_relationship.dart';
import 'package:aveli/features/learning_timeline/domain/learning_rule.dart';
import 'package:aveli/features/learning_timeline/domain/learning_timeline.dart';
import 'package:aveli/features/learning_timeline/domain/learning_timeline_types.dart';

void main() {
  group('LearningTimelineBuildResult', () {
    test('contains timeline, validation, and statistics', () {
      final timeline = _timeline();
      const validation = LearningTimelineValidation.empty();
      const statistics = LearningTimelineBuildStatistics.empty;
      final result = LearningTimelineBuildResult(
        timeline: timeline,
        validation: validation,
        statistics: statistics,
      );

      expect(result.timeline, same(timeline));
      expect(result.validation, validation);
      expect(result.statistics, statistics);
    });

    test('uses value equality', () {
      final first = LearningTimelineBuildResult(
        timeline: _timeline(),
        validation: const LearningTimelineValidation.empty(),
        statistics: LearningTimelineBuildStatistics.empty,
      );
      final second = LearningTimelineBuildResult(
        timeline: _timeline(),
        validation: const LearningTimelineValidation.empty(),
        statistics: LearningTimelineBuildStatistics.empty,
      );
      final different = LearningTimelineBuildResult(
        timeline: _timeline(id: 'timeline-2'),
        validation: const LearningTimelineValidation.empty(),
        statistics: LearningTimelineBuildStatistics.empty,
      );

      expect(first, second);
      expect(first, isNot(different));
    });

    test('keeps validation separate from the timeline aggregate', () {
      final result = LearningTimelineBuildResult(
        timeline: _timeline(),
        validation: LearningTimelineValidation(issues: [_builderInputIssue()]),
        statistics: const LearningTimelineBuildStatistics(
          validationIssueCount: 1,
          errorCount: 1,
        ),
      );

      expect(result.timeline, isA<LearningTimeline>());
      expect(result.validation, isA<LearningTimelineValidation>());
      expect(result.timeline.props, isNot(contains(result.validation)));
    });
  });

  group('LearningTimelineBuildStatistics', () {
    test('empty statistics uses zero counts', () {
      const statistics = LearningTimelineBuildStatistics.empty;

      expect(statistics.inputNodeCount, 0);
      expect(statistics.builtNodeCount, 0);
      expect(statistics.excludedNodeCount, 0);
      expect(statistics.inputRelationshipCount, 0);
      expect(statistics.builtRelationshipCount, 0);
      expect(statistics.excludedRelationshipCount, 0);
      expect(statistics.inputRuleCount, 0);
      expect(statistics.builtRuleCount, 0);
      expect(statistics.excludedRuleCount, 0);
      expect(statistics.validationIssueCount, 0);
      expect(statistics.errorCount, 0);
      expect(statistics.warningCount, 0);
      expect(statistics.infoCount, 0);
    });

    test('stores immutable diagnostic counts only', () {
      const statistics = LearningTimelineBuildStatistics(
        inputNodeCount: 5,
        builtNodeCount: 3,
        excludedNodeCount: 2,
        inputRelationshipCount: 4,
        builtRelationshipCount: 2,
        excludedRelationshipCount: 2,
        inputRuleCount: 6,
        builtRuleCount: 4,
        excludedRuleCount: 2,
        validationIssueCount: 7,
        errorCount: 3,
        warningCount: 2,
        infoCount: 2,
      );

      expect(statistics.inputNodeCount, 5);
      expect(statistics.builtNodeCount, 3);
      expect(statistics.excludedNodeCount, 2);
      expect(statistics.inputRelationshipCount, 4);
      expect(statistics.builtRelationshipCount, 2);
      expect(statistics.excludedRelationshipCount, 2);
      expect(statistics.inputRuleCount, 6);
      expect(statistics.builtRuleCount, 4);
      expect(statistics.excludedRuleCount, 2);
      expect(statistics.validationIssueCount, 7);
      expect(statistics.errorCount, 3);
      expect(statistics.warningCount, 2);
      expect(statistics.infoCount, 2);
    });

    test('uses value equality', () {
      const first = LearningTimelineBuildStatistics(
        inputNodeCount: 2,
        builtNodeCount: 1,
        excludedNodeCount: 1,
      );
      const second = LearningTimelineBuildStatistics(
        inputNodeCount: 2,
        builtNodeCount: 1,
        excludedNodeCount: 1,
      );
      const different = LearningTimelineBuildStatistics(inputNodeCount: 3);

      expect(first, second);
      expect(first, isNot(different));
    });
  });

  group('source boundaries', () {
    test('build result lives in the application layer', () {
      final file = File(
        'lib/features/learning_timeline/application/'
        'learning_timeline_build_result.dart',
      );

      expect(file.existsSync(), isTrue);
      expect(file.path, contains('/application/'));
    });

    test('source has no Flutter, DTO, backend, UI, or runtime concerns', () {
      final source = _source();

      expect(source, isNot(contains('package:flutter')));
      expect(source, isNot(contains('dart:ui')));
      expect(source, isNot(contains('Dto')));
      expect(source, isNot(contains('DTO')));
      expect(source, isNot(contains('Repository')));
      expect(source, isNot(contains('repository')));
      expect(source, isNot(contains('Api')));
      expect(source, isNot(contains('api')));
      expect(source, isNot(contains('learner')));
      expect(source, isNot(contains('runtime')));
      expect(source, isNot(contains('execute(')));
      expect(source, isNot(contains('evaluate(')));
      expect(source, isNot(contains('mutate')));
      expect(source, isNot(contains('presentation')));
      expect(source, isNot(contains('renderer')));
      expect(source, isNot(contains('widget')));
    });

    test('statistics do not own raw DTOs or runtime state', () {
      final source = _source();

      expect(source, contains('final int inputNodeCount;'));
      expect(source, contains('final int builtRuleCount;'));
      expect(source, isNot(contains('Object raw')));
      expect(source, isNot(contains('Map<String, dynamic>')));
      expect(source, isNot(contains('List<dynamic>')));
      expect(source, isNot(contains('DateTime')));
      expect(source, isNot(contains('currentState')));
      expect(source, isNot(contains('unlockState')));
      expect(source, isNot(contains('completionRow')));
    });

    test('no builder implementation exists in this slice', () {
      final applicationFiles = Directory(
        'lib/features/learning_timeline/application',
      ).listSync().whereType<File>().map((file) => file.path).toList();
      final combinedSource = applicationFiles
          .map((path) => File(path).readAsStringSync())
          .join('\n');

      expect(
        applicationFiles.any((path) => path.endsWith('builder.dart')),
        isFalse,
      );
      expect(combinedSource, isNot(contains('class LearningTimelineBuilder')));
      expect(combinedSource, isNot(contains('LearningTimelineBuilder(')));
    });
  });
}

LearningTimeline _timeline({String id = 'timeline-1'}) {
  return LearningTimeline(
    id: id,
    ownerRef: const LearningTimelineOwnerRef(
      type: LearningTimelineOwnerType.course,
      id: 'course-1',
    ),
    version: 1,
    lifecycle: LearningTimelineLifecycle.draft,
    nodes: [_node()],
    relationships: [_relationship()],
    rules: [_rule()],
  );
}

LearningNode _node() {
  return const LearningNode(
    id: 'node-1',
    timelineId: 'timeline-1',
    kind: LearningNodeKind.lesson,
    title: 'Lesson',
    payloadRef: LearningNodePayloadRef(
      payloadType: 'lesson',
      payloadId: 'lesson-1',
    ),
  );
}

LearningRelationship _relationship() {
  return const LearningRelationship(
    id: 'relationship-1',
    timelineId: 'timeline-1',
    sourceNodeId: 'node-1',
    targetNodeId: 'node-2',
    kind: LearningRelationshipType.follows,
  );
}

LearningRule _rule() {
  return const LearningRule(
    id: 'rule-1',
    timelineId: 'timeline-1',
    kind: LearningRuleKind.availability,
    target: LearningRuleTarget.node(nodeId: 'node-1'),
    composition: LearningRuleComposition.all,
  );
}

BuilderInputValidationIssue _builderInputIssue() {
  return const BuilderInputValidationIssue(
    severity: LearningTimelineValidationSeverity.error,
    type: BuilderInputValidationIssueType.invalidPrecondition,
    builderStage: LearningTimelineValidationBuilderStage.builderInput,
    sourceRef: LearningTimelineValidationSourceRef.input(sourceId: 'nodes'),
    summary: 'Invalid input.',
  );
}

String _source() {
  return File(
    'lib/features/learning_timeline/application/'
    'learning_timeline_build_result.dart',
  ).readAsStringSync();
}
