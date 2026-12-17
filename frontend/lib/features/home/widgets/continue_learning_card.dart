import 'package:flutter/material.dart';

import 'package:aveli/features/home/data/home_entry_view_repository.dart';

class ContinueLearningCard extends StatelessWidget {
  const ContinueLearningCard({
    super.key,
    required this.continueLearning,
    required this.onOpenLesson,
  });

  final HomeEntryContinueLearning continueLearning;
  final ValueChanged<String> onOpenLesson;

  @override
  Widget build(BuildContext context) {
    final lessonId = continueLearning.actionLessonId;
    final actionCta = continueLearning.actionCta;
    final target = continueLearning.target;
    if (target == null && lessonId == null) {
      return const SizedBox.shrink();
    }

    final theme = Theme.of(context);
    final colorScheme = theme.colorScheme;
    final courseTitle = target?.courseTitle?.trim();
    final lessonTitle = target?.lessonTitle.trim();
    final subtitle = courseTitle == null || courseTitle.isEmpty
        ? lessonTitle == null || lessonTitle.isEmpty
              ? continueLearning.cta.label
              : lessonTitle
        : '$courseTitle • ${target!.lessonTitle}';
    final ctaStyle =
        theme.textTheme.labelSmall?.copyWith(
          color: colorScheme.primary,
          fontWeight: FontWeight.w800,
        ) ??
        TextStyle(color: colorScheme.primary, fontWeight: FontWeight.w800);

    return Semantics(
      button: lessonId != null,
      label: actionCta?.label ?? continueLearning.cta.label,
      child: MouseRegion(
        cursor: lessonId == null
            ? SystemMouseCursors.basic
            : SystemMouseCursors.click,
        child: GestureDetector(
          key: const ValueKey('home-continue-learning-button'),
          behavior: HitTestBehavior.opaque,
          onTap: lessonId == null ? null : () => onOpenLesson(lessonId),
          child: Container(
            constraints: const BoxConstraints(minHeight: 40, maxHeight: 56),
            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
            decoration: BoxDecoration(
              color: Colors.white.withValues(alpha: 0.68),
              borderRadius: BorderRadius.circular(20),
              border: Border.all(
                color: colorScheme.outline.withValues(alpha: 0.16),
              ),
            ),
            child: Row(
              children: [
                Expanded(
                  child: Text(
                    subtitle,
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: theme.textTheme.labelMedium?.copyWith(
                      color: colorScheme.onSurface.withValues(alpha: 0.86),
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                ),
                if (actionCta != null) ...[
                  const SizedBox(width: 8),
                  Text(
                    '${actionCta.label} →',
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: ctaStyle,
                  ),
                ],
              ],
            ),
          ),
        ),
      ),
    );
  }
}
