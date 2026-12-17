import 'package:flutter/material.dart';

import 'package:aveli/features/home/data/home_entry_view_repository.dart';
import 'package:aveli/features/home/widgets/ongoing_course_card.dart';

class OngoingCoursesStrip extends StatelessWidget {
  const OngoingCoursesStrip({
    super.key,
    required this.courses,
    required this.onOpenLesson,
  });

  final List<HomeEntryOngoingCourse> courses;
  final ValueChanged<String> onOpenLesson;
  static const EdgeInsets _padding = EdgeInsets.symmetric(
    horizontal: 12,
    vertical: 6,
  );
  static const EdgeInsets _separatorMargin = EdgeInsets.symmetric(
    horizontal: 10,
  );
  static const double _borderWidth = 1;
  static const double _separatorWidth = 1;
  static const double _fallbackMaxWidth = 430;

  @override
  Widget build(BuildContext context) {
    if (courses.isEmpty) {
      return const SizedBox.shrink();
    }

    final theme = Theme.of(context);
    final colorScheme = theme.colorScheme;
    final visibleCourses = courses.take(2).toList(growable: false);

    return LayoutBuilder(
      builder: (context, constraints) {
        final stripWidth = constraints.maxWidth.isFinite
            ? constraints.maxWidth
            : _fallbackMaxWidth;
        final contentWidth =
            (stripWidth - _padding.horizontal - _borderWidth * 2).clamp(
              0.0,
              stripWidth,
            );
        final separatorTotalWidth = visibleCourses.length > 1
            ? _separatorWidth + _separatorMargin.horizontal
            : 0.0;
        final cardWidth =
            ((contentWidth - separatorTotalWidth) / visibleCourses.length)
                .clamp(0.0, contentWidth)
                .toDouble();

        return Semantics(
          label: 'Mina kurser',
          child: SizedBox(
            width: stripWidth,
            child: Container(
              constraints: const BoxConstraints(minHeight: 40, maxHeight: 50),
              padding: _padding,
              decoration: BoxDecoration(
                color: Colors.white.withValues(alpha: 0.65),
                borderRadius: BorderRadius.circular(20),
                border: Border.all(
                  color: colorScheme.outline.withValues(alpha: 0.16),
                  width: _borderWidth,
                ),
              ),
              child: visibleCourses.length == 1
                  ? Center(
                      child: SizedBox(
                        width: cardWidth,
                        child: OngoingCourseCard(
                          key: ValueKey(
                            'home-ongoing-course-${visibleCourses.first.courseId}',
                          ),
                          course: visibleCourses.first,
                          onPressed: _ctaPressed(visibleCourses.first),
                        ),
                      ),
                    )
                  : Row(
                      children: [
                        for (final course in visibleCourses) ...[
                          SizedBox(
                            width: cardWidth,
                            child: OngoingCourseCard(
                              key: ValueKey(
                                'home-ongoing-course-${course.courseId}',
                              ),
                              course: course,
                              onPressed: _ctaPressed(course),
                            ),
                          ),
                          if (course != visibleCourses.last)
                            Container(
                              width: _separatorWidth,
                              height: 20,
                              margin: _separatorMargin,
                              color: colorScheme.outline.withValues(
                                alpha: 0.18,
                              ),
                            ),
                        ],
                      ],
                    ),
            ),
          ),
        );
      },
    );
  }

  VoidCallback? _ctaPressed(HomeEntryOngoingCourse course) {
    final action = course.cta.action;
    if (!course.cta.enabled || action == null) {
      return null;
    }
    return () => onOpenLesson(action.lessonId);
  }
}
