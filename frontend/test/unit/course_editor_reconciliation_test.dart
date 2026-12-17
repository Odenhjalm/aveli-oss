import 'package:aveli/features/studio/application/course_editor_reconciliation.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('course editor structure reconciliation', () {
    test('clean ready same-target response merges without editor boot', () {
      expect(
        decideCourseEditorStructureReconciliation(
          request: _request(),
          current: _current(),
        ),
        CourseEditorStructureReconciliationDecision.merge,
      );
    });

    test('title revision advancing defers active-session mutation', () {
      expect(
        decideCourseEditorStructureReconciliation(
          request: _request(),
          current: _current(titleEditRevision: 8),
        ),
        CourseEditorStructureReconciliationDecision.defer,
      );
    });

    test('body revision advancing defers active-session mutation', () {
      expect(
        decideCourseEditorStructureReconciliation(
          request: _request(),
          current: _current(bodyEditRevision: 12),
        ),
        CourseEditorStructureReconciliationDecision.defer,
      );
    });

    test('dirty editor or title interaction defers active mutation', () {
      expect(
        decideCourseEditorStructureReconciliation(
          request: _request(),
          current: _current(localEditorDirty: true),
        ),
        CourseEditorStructureReconciliationDecision.defer,
      );
      expect(
        decideCourseEditorStructureReconciliation(
          request: _request(),
          current: _current(titleInteractionActive: true),
        ),
        CourseEditorStructureReconciliationDecision.defer,
      );
    });

    test('target or course change rejects stale response', () {
      expect(
        decideCourseEditorStructureReconciliation(
          request: _request(),
          current: _current(
            target: const CourseEditorReconciliationTarget.lesson('lesson-2'),
          ),
        ),
        CourseEditorStructureReconciliationDecision.ignoredStale,
      );
      expect(
        decideCourseEditorStructureReconciliation(
          request: _request(),
          current: _current(courseId: 'course-2'),
        ),
        CourseEditorStructureReconciliationDecision.ignoredStale,
      );
    });

    test('newer request, session, or content generation rejects response', () {
      expect(
        decideCourseEditorStructureReconciliation(
          request: _request(),
          current: _current(requestGeneration: 10),
        ),
        CourseEditorStructureReconciliationDecision.ignoredStale,
      );
      expect(
        decideCourseEditorStructureReconciliation(
          request: _request(),
          current: _current(editorSessionKey: 4),
        ),
        CourseEditorStructureReconciliationDecision.ignoredStale,
      );
      expect(
        decideCourseEditorStructureReconciliation(
          request: _request(),
          current: _current(contentRequestGeneration: 22),
        ),
        CourseEditorStructureReconciliationDecision.ignoredStale,
      );
    });

    test(
      'missing dirty target conflicts while missing clean target applies',
      () {
        expect(
          decideCourseEditorStructureReconciliation(
            request: _request(),
            current: _current(targetIsPresent: false, localEditorDirty: true),
          ),
          CourseEditorStructureReconciliationDecision.conflict,
        );
        expect(
          decideCourseEditorStructureReconciliation(
            request: _request(),
            current: _current(targetIsPresent: false),
          ),
          CourseEditorStructureReconciliationDecision.apply,
        );
      },
    );

    test('exercise target identity includes its parent lesson', () {
      final exerciseRequest = _request(
        target: const CourseEditorReconciliationTarget.exercise(
          id: 'exercise-1',
          parentLessonId: 'lesson-1',
        ),
      );
      expect(
        decideCourseEditorStructureReconciliation(
          request: exerciseRequest,
          current: _current(
            target: const CourseEditorReconciliationTarget.exercise(
              id: 'exercise-1',
              parentLessonId: 'lesson-1',
            ),
          ),
        ),
        CourseEditorStructureReconciliationDecision.merge,
      );
      expect(
        decideCourseEditorStructureReconciliation(
          request: exerciseRequest,
          current: _current(
            target: const CourseEditorReconciliationTarget.exercise(
              id: 'exercise-1',
              parentLessonId: 'lesson-2',
            ),
          ),
        ),
        CourseEditorStructureReconciliationDecision.ignoredStale,
      );
      expect(
        decideCourseEditorStructureReconciliation(
          request: exerciseRequest,
          current: _current(
            target: const CourseEditorReconciliationTarget.exercise(
              id: 'exercise-1',
              parentLessonId: 'lesson-1',
            ),
            bodyEditRevision: 12,
          ),
        ),
        CourseEditorStructureReconciliationDecision.defer,
      );
      expect(
        decideCourseEditorStructureReconciliation(
          request: exerciseRequest,
          current: _current(
            target: const CourseEditorReconciliationTarget.exercise(
              id: 'exercise-1',
              parentLessonId: 'lesson-1',
            ),
            targetIsPresent: false,
            localEditorDirty: true,
          ),
        ),
        CourseEditorStructureReconciliationDecision.conflict,
      );
    });
  });

  group('course editor title reconciliation', () {
    test('equal title is a true control no-op', () {
      expect(
        decideCourseEditorTitleReconciliation(
          incomingTitle: 'Samma titel',
          currentTitle: 'Samma titel',
          requestTitleEditRevision: 3,
          currentTitleEditRevision: 4,
          locallyDirty: true,
          interactionActive: true,
        ),
        CourseEditorTitleReconciliationDecision.noOp,
      );
    });

    test('dirty, focused, or revision-advanced title is deferred', () {
      for (final decision in <CourseEditorTitleReconciliationDecision>[
        decideCourseEditorTitleReconciliation(
          incomingTitle: 'Server',
          currentTitle: 'Local',
          requestTitleEditRevision: 3,
          currentTitleEditRevision: 3,
          locallyDirty: true,
          interactionActive: false,
        ),
        decideCourseEditorTitleReconciliation(
          incomingTitle: 'Server',
          currentTitle: 'Baseline',
          requestTitleEditRevision: 3,
          currentTitleEditRevision: 3,
          locallyDirty: false,
          interactionActive: true,
        ),
        decideCourseEditorTitleReconciliation(
          incomingTitle: 'Server',
          currentTitle: 'Baseline',
          requestTitleEditRevision: 3,
          currentTitleEditRevision: 4,
          locallyDirty: false,
          interactionActive: false,
        ),
      ]) {
        expect(decision, CourseEditorTitleReconciliationDecision.defer);
      }
    });

    test('clean inactive title accepts changed structure title', () {
      expect(
        decideCourseEditorTitleReconciliation(
          incomingTitle: 'Server',
          currentTitle: 'Baseline',
          requestTitleEditRevision: 3,
          currentTitleEditRevision: 3,
          locallyDirty: false,
          interactionActive: false,
        ),
        CourseEditorTitleReconciliationDecision.apply,
      );
    });
  });
}

CourseEditorStructureRequestToken _request({
  CourseEditorReconciliationTarget target =
      const CourseEditorReconciliationTarget.lesson('lesson-1'),
}) {
  return CourseEditorStructureRequestToken(
    requestGeneration: 9,
    courseId: 'course-1',
    target: target,
    editorSessionKey: 3,
    contentRequestGeneration: 21,
    titleEditRevision: 7,
    bodyEditRevision: 11,
    targetWasReady: true,
  );
}

CourseEditorCurrentReconciliationState _current({
  int requestGeneration = 9,
  String courseId = 'course-1',
  CourseEditorReconciliationTarget target =
      const CourseEditorReconciliationTarget.lesson('lesson-1'),
  int editorSessionKey = 3,
  int contentRequestGeneration = 21,
  int titleEditRevision = 7,
  int? bodyEditRevision = 11,
  bool targetIsReady = true,
  bool targetIsPresent = true,
  bool localEditorDirty = false,
  bool titleInteractionActive = false,
}) {
  return CourseEditorCurrentReconciliationState(
    requestGeneration: requestGeneration,
    courseId: courseId,
    target: target,
    editorSessionKey: editorSessionKey,
    contentRequestGeneration: contentRequestGeneration,
    titleEditRevision: titleEditRevision,
    bodyEditRevision: bodyEditRevision,
    targetIsReady: targetIsReady,
    targetIsPresent: targetIsPresent,
    localEditorDirty: localEditorDirty,
    titleInteractionActive: titleInteractionActive,
  );
}
