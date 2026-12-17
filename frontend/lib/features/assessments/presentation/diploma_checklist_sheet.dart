import 'package:flutter/material.dart';
import 'package:aveli/features/assessments/presentation/assessment_button_style.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';

Future<void> showDiplomaChecklistSheet(
  BuildContext context, {
  required DiplomaGatePayload gate,
}) {
  return showModalBottomSheet<void>(
    context: context,
    isScrollControlled: true,
    useSafeArea: true,
    builder: (sheetContext) => DiplomaChecklistSheet(
      gate: gate,
      onOpenLesson: (lessonId) {
        Navigator.of(sheetContext).pop();
        sheetContext.push(RoutePath.lessonWithId(lessonId));
      },
      onOpenSubtest: (assessmentId, courseId) {
        Navigator.of(sheetContext).pop();
        sheetContext.push(
          RoutePath.assessmentWithId(assessmentId, courseId: courseId),
        );
      },
      onClose: () => Navigator.of(sheetContext).pop(),
    ),
  );
}

class DiplomaChecklistSheet extends StatelessWidget {
  const DiplomaChecklistSheet({
    super.key,
    required this.gate,
    required this.onOpenLesson,
    required this.onOpenSubtest,
    required this.onClose,
  });

  final DiplomaGatePayload gate;
  final ValueChanged<String> onOpenLesson;
  final void Function(String assessmentId, String? courseId) onOpenSubtest;
  final VoidCallback onClose;

  @override
  Widget build(BuildContext context) {
    final text = gate.text;
    if (text.isEmpty) {
      throw StateError('Diploma checklist requires its catalog');
    }
    final t = Theme.of(context).textTheme;
    return SafeArea(
      child: SingleChildScrollView(
        key: const ValueKey<String>('diploma-checklist'),
        padding: const EdgeInsets.fromLTRB(20, 20, 20, 24),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          mainAxisSize: MainAxisSize.min,
          children: [
            Text(
              text.text(AssessmentLearnerTextIds.gateChecklistTitle),
              style: t.titleLarge?.copyWith(fontWeight: FontWeight.w700),
            ),
            if (gate.issuanceReadiness case final readiness?
                when !readiness.isReady) ...[
              const SizedBox(height: 16),
              Text(readiness.presentation.text('title'), style: t.titleMedium),
              Text(readiness.presentation.text('body')),
              for (final refusal in readiness.refusals) Text(refusal.message),
            ],
            for (final entry in gate.checklist) ...[
              const SizedBox(height: 16),
              _ChecklistCourse(
                entry: entry,
                text: text,
                onOpenLesson: onOpenLesson,
                onOpenSubtest: onOpenSubtest,
              ),
            ],
            const SizedBox(height: 20),
            FilledButton(
              style: assessmentFilledButtonStyle(),
              key: const ValueKey<String>('diploma-checklist-close'),
              onPressed: onClose,
              child: Text(text.text(AssessmentLearnerTextIds.gateChecklistCta)),
            ),
          ],
        ),
      ),
    );
  }
}

class _ChecklistCourse extends StatelessWidget {
  const _ChecklistCourse({
    required this.entry,
    required this.text,
    required this.onOpenLesson,
    required this.onOpenSubtest,
  });

  final DiplomaChecklistEntry entry;
  final SurfaceTextBundle text;
  final ValueChanged<String> onOpenLesson;
  final void Function(String assessmentId, String? courseId) onOpenSubtest;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final title = entry.title;
    return Column(
      key: ValueKey<String>('diploma-checklist-course-${entry.courseId}'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          children: [
            Icon(
              entry.isDone
                  ? Icons.check_circle_rounded
                  : Icons.radio_button_unchecked,
              size: 20,
            ),
            const SizedBox(width: 8),
            if (title != null)
              Expanded(
                child: Text(
                  title,
                  style: t.titleSmall?.copyWith(fontWeight: FontWeight.w700),
                ),
              ),
          ],
        ),
        if (entry.isDone)
          Text(text.text(AssessmentLearnerTextIds.gateChecklistCourseDone)),
        for (final item in entry.items)
          _ChecklistItem(
            item: item,
            courseId: entry.courseId,
            text: text,
            onOpenLesson: onOpenLesson,
            onOpenSubtest: onOpenSubtest,
          ),
      ],
    );
  }
}

class _ChecklistItem extends StatelessWidget {
  const _ChecklistItem({
    required this.item,
    required this.courseId,
    required this.text,
    required this.onOpenLesson,
    required this.onOpenSubtest,
  });

  final AssessmentGateItem item;
  final String? courseId;
  final SurfaceTextBundle text;
  final ValueChanged<String> onOpenLesson;
  final void Function(String assessmentId, String? courseId) onOpenSubtest;

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final label = item.title;
    if (label == null || label.trim().isEmpty) {
      throw StateError('Checklist item requires its authorized title');
    }
    final Widget action = switch ((item.kind, item.state)) {
      (AssessmentItemKind.lesson, AssessmentItemState.notCompleted) =>
        TextButton(
          key: ValueKey<String>('diploma-checklist-open-${item.id}'),
          onPressed: () => onOpenLesson(item.id),
          child: Text(text.text(AssessmentLearnerTextIds.gateItemOpen)),
        ),
      (AssessmentItemKind.subtest, AssessmentItemState.notCompleted) =>
        TextButton(
          key: ValueKey<String>('diploma-checklist-do-${item.id}'),
          onPressed: () => onOpenSubtest(item.id, courseId),
          child: Text(text.text(AssessmentLearnerTextIds.gateItemDo)),
        ),
      (_, AssessmentItemState.locked) => Text(
        item.presentation.text('status'),
        key: ValueKey<String>('diploma-checklist-locked-${item.id}'),
        style: t.bodySmall,
      ),
      (_, AssessmentItemState.cannotComplete) => Text(
        item.presentation.text('status'),
        style: t.bodySmall,
      ),
      (_, AssessmentItemState.mustRepublish) => Text(
        item.presentation.text('status'),
        style: t.bodySmall,
      ),
      (_, AssessmentItemState.notCompleted) => Text(
        item.presentation.text('status'),
        style: t.bodySmall,
      ),
    };
    return Padding(
      padding: const EdgeInsets.only(left: 28, top: 4),
      child: Row(
        children: [
          Expanded(child: Text(label, style: t.bodyMedium)),
          action,
        ],
      ),
    );
  }
}
