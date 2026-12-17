import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/assessments/application/assessment_presentation_provider.dart';
import 'package:aveli/features/assessments/application/assessment_providers.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/assessments/data/assessments_repository.dart';
import 'package:aveli/features/assessments/presentation/assessment_async_view.dart';
import 'package:aveli/features/assessments/presentation/diploma_checklist_sheet.dart';
import 'package:aveli/features/courses/application/course_providers.dart';
import 'package:aveli/shared/utils/snack.dart';

class CourseSubtestRowSlot extends ConsumerWidget {
  const CourseSubtestRowSlot({
    super.key,
    required this.courseId,
    required this.lessonId,
    required this.lessonPosition,
    this.assessmentRowsAvailable,
  });

  final String courseId;
  final String lessonId;
  final int lessonPosition;
  final bool? assessmentRowsAvailable;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    if (assessmentRowsAvailable == false) return const SizedBox.shrink();
    final payload = ref.watch(courseAssessmentsProvider(courseId)).valueOrNull;
    if (payload == null) return const SizedBox.shrink();
    return Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        for (final row in payload.assessments)
          if (row.afterLessonPosition == lessonPosition)
            CourseSubtestRow(
              row: row,
              text: payload.text,
              onOpen: () =>
                  context.push(RoutePath.assessmentWithId(row.assessment.id)),
            ),
      ],
    );
  }
}

class CourseSubtestRow extends StatelessWidget {
  const CourseSubtestRow({
    super.key,
    required this.row,
    required this.text,
    required this.onOpen,
    this.ordinal,
    this.lessonPosition,
  });

  final CourseAssessmentRow row;
  final SurfaceTextBundle text;
  final VoidCallback onOpen;
  final int? ordinal;
  final int? lessonPosition;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final locked = row.state == AssessmentGateState.locked;
    final passed = row.state == AssessmentGateState.passed;
    final status = row.presentation.text('status');
    return Material(
      color: Colors.white,
      borderRadius: BorderRadius.circular(12),
      child: Opacity(
        opacity: locked ? 0.58 : 1,
        child: ListTile(
          key: ValueKey<String>('course-subtest-row-${row.assessment.id}'),
          leading: Icon(
            locked
                ? Icons.lock_outline_rounded
                : passed
                ? Icons.check_circle_rounded
                : Icons.quiz_outlined,
            color: locked
                ? theme.colorScheme.onSurfaceVariant
                : theme.colorScheme.primary,
          ),
          title: Text(row.presentation.text('title')),
          subtitle: Text(
            status,
            style: theme.textTheme.bodySmall?.copyWith(
              fontWeight: FontWeight.w600,
            ),
          ),
          onTap: () {
            if (locked) {
              showSnack(context, status);
            } else {
              onOpen();
            }
          },
        ),
      ),
    );
  }
}

class CourseDiplomaGateRowSlot extends ConsumerStatefulWidget {
  const CourseDiplomaGateRowSlot({
    super.key,
    required this.courseId,
    this.assessmentRowsAvailable,
    this.errorText,
    this.retryText,
  });
  final String courseId;
  final bool? assessmentRowsAvailable;
  final String? errorText;
  final String? retryText;

  @override
  ConsumerState<CourseDiplomaGateRowSlot> createState() =>
      _CourseDiplomaGateRowSlotState();
}

class _CourseDiplomaGateRowSlotState
    extends ConsumerState<CourseDiplomaGateRowSlot> {
  bool _openingLastCourse = false;

  @override
  Widget build(BuildContext context) {
    if (widget.assessmentRowsAvailable == false) {
      return const SizedBox.shrink(
        key: ValueKey<String>('course-diploma-row-absent'),
      );
    }
    final courseId = widget.courseId;
    void retry() {
      ref.invalidate(courseAssessmentsProvider(courseId));
    }

    Widget failure(Object? error, VoidCallback onRetry) {
      if (error is AssessmentRefusal &&
          const {403, 404, 410}.contains(error.statusCode)) {
        return const SizedBox.shrink();
      }
      return AssessmentAsyncView.course(
        message: widget.errorText,
        retryLabel: widget.retryText,
        onRetry: onRetry,
      );
    }

    final course = ref.watch(courseAssessmentsProvider(courseId));
    if (course.isLoading && !course.hasValue) {
      return const SizedBox.shrink();
    }
    if (course.hasError) {
      return widget.assessmentRowsAvailable == true
          ? failure(course.error, retry)
          : const SizedBox.shrink();
    }
    final payload = course.requireValue;
    final familyId = payload.courseFamilyId;
    if (familyId == null) return const SizedBox.shrink();
    final pointer = payload.diplomaPointer;
    if (pointer != null && !pointer.published) {
      return const SizedBox.shrink(
        key: ValueKey<String>('course-diploma-row-absent'),
      );
    }
    if (!payload.isFamilyLastCourse) {
      if (pointer?.row == null) return const SizedBox.shrink();
      final lastCourseId = pointer!.lastCourseId;
      return CourseDiplomaPointerRow(
        pointer: pointer,
        onOpen: lastCourseId == null
            ? null
            : () => unawaited(_openLastCourse(lastCourseId, payload.text)),
      );
    }
    final gate = ref.watch(diplomaGateProvider(familyId));
    if (gate.isLoading && !gate.hasValue) {
      return const SizedBox.shrink();
    }
    if (gate.hasError) {
      return failure(gate.error, () {
        if (ref.read(assessmentPresentationTextsProvider).hasError) {
          ref.invalidate(assessmentPresentationTextsProvider);
        }
        ref.invalidate(diplomaGateProvider(familyId));
      });
    }
    return CourseDiplomaGateRow(
      gate: gate.requireValue,
      onOpen: () => context.push(
        RoutePath.assessmentWithId(gate.requireValue.assessment.id),
      ),
    );
  }

  Future<void> _openLastCourse(
    String lastCourseId,
    SurfaceTextBundle text,
  ) async {
    if (_openingLastCourse) return;
    _openingLastCourse = true;
    try {
      final String slug;
      try {
        final view = await ref.read(
          courseEntryViewProvider(lastCourseId).future,
        );
        slug = view.course.slug;
      } catch (_) {
        if (!mounted) return;
        const textId = 'assessment.learner.load_failed';
        final message = widget.errorText ?? text.textOrNull(textId);
        if (message != null) showSnack(context, message);
        return;
      }
      if (!mounted) return;
      unawaited(context.push(RoutePath.courseWithSlug(slug)));
    } finally {
      _openingLastCourse = false;
    }
  }
}

class CourseDiplomaGateRow extends StatelessWidget {
  const CourseDiplomaGateRow({
    super.key,
    required this.gate,
    required this.onOpen,
  });
  final DiplomaGatePayload gate;
  final VoidCallback onOpen;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final locked = gate.state == AssessmentGateState.locked;
    final status = gate.presentation.text('status');
    return Material(
      color: Colors.white,
      borderRadius: BorderRadius.circular(12),
      child: Opacity(
        opacity: locked ? 0.58 : 1,
        child: ListTile(
          key: const ValueKey<String>('course-diploma-gate-row'),
          leading: Icon(
            locked
                ? Icons.lock_outline_rounded
                : gate.state == AssessmentGateState.passed &&
                      !gate.pendingPractice
                ? Icons.workspace_premium_rounded
                : Icons.workspace_premium_outlined,
            color: locked
                ? theme.colorScheme.onSurfaceVariant
                : theme.colorScheme.primary,
          ),
          title: Text(gate.displayTitle),
          subtitle: Text(
            status,
            style: theme.textTheme.bodySmall?.copyWith(
              fontWeight: FontWeight.w600,
            ),
          ),
          onTap: () {
            if (gate.pendingPractice) {
              final target = gate.diplomaActions.single.target;
              unawaited(
                context.push(
                  RoutePath.diplomaRequirementsWithFamily(
                    gate.courseFamilyId,
                    roundRef: target['qualification_round_ref'],
                    requirementsVersionRef: target['requirements_version_ref'],
                  ),
                ),
              );
            } else if (locked) {
              unawaited(showDiplomaChecklistSheet(context, gate: gate));
            } else if (gate.state == AssessmentGateState.ready) {
              onOpen();
            } else {
              unawaited(
                context.push(
                  RoutePath.ownDiplomaWithFamily(gate.courseFamilyId),
                ),
              );
            }
          },
        ),
      ),
    );
  }
}

class CourseDiplomaPointerRow extends StatelessWidget {
  const CourseDiplomaPointerRow({
    super.key,
    required this.pointer,
    required this.onOpen,
  });

  final DiplomaPointer pointer;
  final VoidCallback? onOpen;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Material(
      color: Colors.white,
      borderRadius: BorderRadius.circular(12),
      child: ListTile(
        key: const ValueKey<String>('course-diploma-pointer-row'),
        leading: Icon(
          Icons.workspace_premium_outlined,
          color: theme.colorScheme.primary,
        ),
        title: Text(
          pointer.presentation.text('row'),
          style: theme.textTheme.bodyMedium?.copyWith(
            fontWeight: FontWeight.w600,
          ),
        ),
        trailing: onOpen == null
            ? null
            : Icon(
                Icons.chevron_right_rounded,
                color: theme.colorScheme.onSurfaceVariant,
              ),
        onTap: onOpen,
      ),
    );
  }
}
