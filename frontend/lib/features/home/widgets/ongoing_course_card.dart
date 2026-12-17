import 'package:flutter/material.dart';

import 'package:aveli/features/home/data/home_entry_view_repository.dart';

class OngoingCourseCard extends StatelessWidget {
  const OngoingCourseCard({
    super.key,
    required this.course,
    required this.onPressed,
  });

  final HomeEntryOngoingCourse course;
  final VoidCallback? onPressed;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final colorScheme = theme.colorScheme;
    final ctaStyle =
        theme.textTheme.labelSmall?.copyWith(
          color: onPressed == null
              ? colorScheme.onSurfaceVariant
              : colorScheme.primary,
          fontWeight: FontWeight.w800,
        ) ??
        TextStyle(
          color: onPressed == null
              ? colorScheme.onSurfaceVariant
              : colorScheme.primary,
          fontWeight: FontWeight.w800,
        );

    return Semantics(
      button: onPressed != null,
      label: course.title,
      child: MouseRegion(
        cursor: onPressed == null
            ? SystemMouseCursors.basic
            : SystemMouseCursors.click,
        child: GestureDetector(
          behavior: HitTestBehavior.opaque,
          onTap: onPressed,
          child: ConstrainedBox(
            constraints: const BoxConstraints(minHeight: 30),
            child: Padding(
              padding: const EdgeInsets.symmetric(horizontal: 2, vertical: 3),
              child: Row(
                children: [
                  Expanded(
                    child: Text(
                      course.title,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: theme.textTheme.labelMedium?.copyWith(
                        color: colorScheme.onSurface.withValues(alpha: 0.86),
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                  ),
                  const SizedBox(width: 6),
                  Text(
                    '${course.cta.label} →',
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: ctaStyle,
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}
