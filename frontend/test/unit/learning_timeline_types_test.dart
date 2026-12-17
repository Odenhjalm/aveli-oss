import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/learning_timeline/domain/learning_timeline_types.dart';

void main() {
  group('LearningTimeline primitive enums', () {
    test('timeline lifecycle exposes stable values', () {
      _expectStableValues<LearningTimelineLifecycle>(
        LearningTimelineLifecycle.values,
        const {
          LearningTimelineLifecycle.draft: 'draft',
          LearningTimelineLifecycle.published: 'published',
          LearningTimelineLifecycle.archived: 'archived',
        },
        LearningTimelineLifecycle.fromValue,
      );
    });

    test('owner type exposes stable values', () {
      _expectStableValues<LearningTimelineOwnerType>(
        LearningTimelineOwnerType.values,
        const {
          LearningTimelineOwnerType.course: 'course',
          LearningTimelineOwnerType.courseFamily: 'courseFamily',
          LearningTimelineOwnerType.journey: 'journey',
          LearningTimelineOwnerType.template: 'template',
        },
        LearningTimelineOwnerType.fromValue,
      );
    });

    test('node kind exposes stable values', () {
      _expectStableValues<LearningNodeKind>(LearningNodeKind.values, const {
        LearningNodeKind.lesson: 'lesson',
        LearningNodeKind.exercise: 'exercise',
        LearningNodeKind.meditation: 'meditation',
        LearningNodeKind.reflection: 'reflection',
        LearningNodeKind.journal: 'journal',
        LearningNodeKind.quiz: 'quiz',
        LearningNodeKind.audio: 'audio',
        LearningNodeKind.video: 'video',
        LearningNodeKind.reading: 'reading',
        LearningNodeKind.assignment: 'assignment',
        LearningNodeKind.liveEvent: 'liveEvent',
        LearningNodeKind.reminder: 'reminder',
        LearningNodeKind.practice: 'practice',
        LearningNodeKind.customAction: 'customAction',
      }, LearningNodeKind.fromValue);
    });

    test('relationship type exposes stable values', () {
      _expectStableValues<LearningRelationshipType>(
        LearningRelationshipType.values,
        const {
          LearningRelationshipType.parentGroup: 'parentGroup',
          LearningRelationshipType.requiresCompletionOf: 'requiresCompletionOf',
          LearningRelationshipType.unlocksAfter: 'unlocksAfter',
          LearningRelationshipType.follows: 'follows',
        },
        LearningRelationshipType.fromValue,
      );
    });

    test('rule kind exposes stable values', () {
      _expectStableValues<LearningRuleKind>(LearningRuleKind.values, const {
        LearningRuleKind.availability: 'availability',
        LearningRuleKind.completion: 'completion',
        LearningRuleKind.progression: 'progression',
        LearningRuleKind.visibility: 'visibility',
        LearningRuleKind.schedule: 'schedule',
        LearningRuleKind.reminder: 'reminder',
        LearningRuleKind.repeatability: 'repeatability',
        LearningRuleKind.expiry: 'expiry',
      }, LearningRuleKind.fromValue);
    });

    test('rule target type exposes stable values', () {
      _expectStableValues<LearningRuleTargetType>(
        LearningRuleTargetType.values,
        const {
          LearningRuleTargetType.timeline: 'timeline',
          LearningRuleTargetType.node: 'node',
          LearningRuleTargetType.relationship: 'relationship',
        },
        LearningRuleTargetType.fromValue,
      );
    });

    test('rule composition exposes stable values', () {
      _expectStableValues<LearningRuleComposition>(
        LearningRuleComposition.values,
        const {
          LearningRuleComposition.all: 'all',
          LearningRuleComposition.any: 'any',
          LearningRuleComposition.threshold: 'threshold',
          LearningRuleComposition.ordered: 'ordered',
        },
        LearningRuleComposition.fromValue,
      );
    });

    test('validation severity exposes stable values', () {
      _expectStableValues<LearningTimelineValidationSeverity>(
        LearningTimelineValidationSeverity.values,
        const {
          LearningTimelineValidationSeverity.error: 'error',
          LearningTimelineValidationSeverity.warning: 'warning',
          LearningTimelineValidationSeverity.info: 'info',
        },
        LearningTimelineValidationSeverity.fromValue,
      );
    });

    test('unknown values are not guessed', () {
      expect(LearningTimelineLifecycle.fromValue('active'), isNull);
      expect(LearningTimelineOwnerType.fromValue('course_family'), isNull);
      expect(LearningNodeKind.fromValue('lessonGroup'), isNull);
      expect(LearningRelationshipType.fromValue('dependency'), isNull);
      expect(LearningRuleKind.fromValue('unlock'), isNull);
      expect(LearningRuleTargetType.fromValue('event'), isNull);
      expect(LearningRuleComposition.fromValue('first'), isNull);
      expect(LearningTimelineValidationSeverity.fromValue('fatal'), isNull);
    });

    test('domain primitives do not import Flutter or UI layers', () {
      final source = File(
        'lib/features/learning_timeline/domain/learning_timeline_types.dart',
      ).readAsStringSync();

      expect(source, isNot(contains("package:flutter")));
      expect(source, isNot(contains("dart:ui")));
      expect(source, isNot(contains("presentation")));
      expect(source, isNot(contains("renderer")));
      expect(source, isNot(contains("widget")));
    });
  });
}

void _expectStableValues<T extends LearningTimelineStableValue>(
  List<T> actualValues,
  Map<T, String> expectedValues,
  T? Function(String value) fromValue,
) {
  expect(actualValues, expectedValues.keys.toList());
  expect(
    actualValues.map((value) => value.value).toList(),
    expectedValues.values.toList(),
  );

  for (final entry in expectedValues.entries) {
    expect(fromValue(entry.value), entry.key);
  }
}
