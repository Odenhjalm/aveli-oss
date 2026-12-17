import 'dart:math' as math;

import 'package:flutter/material.dart';

import 'package:aveli/features/courses/data/courses_repository.dart';

const _timelineGold = Color(0xFFFFE2B8);

enum LessonTimelineVariant { compact, expanded }

class LessonTimelineWidget extends StatelessWidget {
  const LessonTimelineWidget({
    super.key,
    required this.lessons,
    required this.currentLessonId,
    required this.variant,
    this.onLessonTap,
  });

  final List<CourseEntryLessonShellData> lessons;
  final String currentLessonId;
  final LessonTimelineVariant variant;
  final ValueChanged<String>? onLessonTap;

  @override
  Widget build(BuildContext context) {
    if (lessons.isEmpty) {
      return const SizedBox.shrink();
    }
    final orderedLessons = [...lessons]
      ..sort((left, right) {
        final positionCompare = left.position.compareTo(right.position);
        if (positionCompare != 0) return positionCompare;
        return left.id.compareTo(right.id);
      });
    final entries = orderedLessons
        .map(
          (lesson) => LessonTimelineEntry(
            id: lesson.id,
            title: lesson.lessonTitle,
            position: lesson.position,
            progressionState: lesson.progression.state,
            canOpen: lesson.availability.canOpen,
            reasonText: lesson.availability.reasonText,
          ),
        )
        .toList(growable: false);

    return switch (variant) {
      LessonTimelineVariant.compact => CompactLessonTimeline(
        entries: entries,
        currentLessonId: currentLessonId,
      ),
      LessonTimelineVariant.expanded => ExpandedLessonTimeline(
        entries: entries,
        currentLessonId: currentLessonId,
        onLessonTap: onLessonTap,
      ),
    };
  }
}

@visibleForTesting
class LessonTimelineEntry {
  const LessonTimelineEntry({
    required String id,
    required this.title,
    required this.position,
    required this.progressionState,
    required this.canOpen,
    this.reasonText,
  }) : lessonId = id;

  final String lessonId;
  final String title;
  final int position;
  final String progressionState;
  final bool canOpen;
  final String? reasonText;

  String get id => lessonId;
  bool get isCompleted => progressionState == 'completed';
}

class CompactLessonTimeline extends StatelessWidget {
  const CompactLessonTimeline({
    super.key,
    required this.entries,
    required this.currentLessonId,
  });

  final List<LessonTimelineEntry> entries;
  final String currentLessonId;

  @override
  Widget build(BuildContext context) {
    if (entries.isEmpty) {
      return const SizedBox.shrink();
    }
    return Semantics(
      label: 'Lesson progression',
      child: SizedBox(
        key: const ValueKey<String>('lesson_timeline_compact'),
        height: 18,
        width: double.infinity,
        child: _LessonTimelineDots(
          entries: entries,
          currentLessonId: currentLessonId,
          dotRadius: 4,
          currentDotRadius: 5,
          trackAlpha: 0.20,
        ),
      ),
    );
  }
}

class ExpandedLessonTimeline extends StatelessWidget {
  const ExpandedLessonTimeline({
    super.key,
    required this.entries,
    required this.currentLessonId,
    this.onLessonTap,
  });

  final List<LessonTimelineEntry> entries;
  final String currentLessonId;
  final ValueChanged<String>? onLessonTap;

  @override
  Widget build(BuildContext context) {
    if (entries.isEmpty) {
      return const SizedBox.shrink();
    }
    final useNumbers = _useNumericLabels(entries.length);
    return Padding(
      key: const ValueKey<String>('lesson_timeline_expanded'),
      padding: const EdgeInsets.fromLTRB(2, 4, 2, 0),
      child: SizedBox(
        height: _expandedHeightFor(context, useNumbers: useNumbers),
        width: double.infinity,
        child: Stack(
          clipBehavior: Clip.none,
          children: [
            Positioned(
              left: 0,
              right: 0,
              top: _expandedDotTop,
              height: 20,
              child: _LessonTimelineDots(
                entries: entries,
                currentLessonId: currentLessonId,
                dotRadius: 5,
                currentDotRadius: 7,
                trackAlpha: 0.24,
              ),
            ),
            Positioned.fill(
              top: _expandedLabelsTop(useNumbers: useNumbers),
              child: _ExpandedTimelineLabels(
                entries: entries,
                currentLessonId: currentLessonId,
                onLessonTap: onLessonTap,
              ),
            ),
          ],
        ),
      ),
    );
  }
}

const _expandedDotTop = 4.0;

const _timelineNumericLabelThreshold = 7;

const _numericLabelTapTarget = 24.0;

const _numericLabelTop = 6.0;

bool _useNumericLabels(int count) => count > _timelineNumericLabelThreshold;

double _expandedLabelsTop({required bool useNumbers}) =>
    useNumbers ? _expandedDotTop + 6 : _expandedDotTop + 18;

double _expandedHeightFor(BuildContext context, {required bool useNumbers}) {
  if (useNumbers) {
    return _expandedLabelsTop(useNumbers: true) +
        _numericLabelTop +
        _numericLabelTapTarget;
  }
  final width = MediaQuery.sizeOf(context).width;
  if (width < 480) {
    return 112;
  }
  if (width < 840) {
    return 106;
  }
  return 100;
}

class _LessonTimelineDots extends StatelessWidget {
  const _LessonTimelineDots({
    required this.entries,
    required this.currentLessonId,
    required this.dotRadius,
    required this.currentDotRadius,
    required this.trackAlpha,
  });

  final List<LessonTimelineEntry> entries;
  final String currentLessonId;
  final double dotRadius;
  final double currentDotRadius;
  final double trackAlpha;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final trackColor = theme.colorScheme.onSurfaceVariant.withValues(
      alpha: trackAlpha,
    );
    return LayoutBuilder(
      builder: (context, constraints) {
        final width = constraints.maxWidth.isFinite
            ? constraints.maxWidth
            : 0.0;
        if (width <= 0) {
          return const SizedBox.shrink();
        }
        final centerY = constraints.maxHeight / 2;
        final positions = _timelinePositions(
          count: entries.length,
          width: width,
          inset: math.max(currentDotRadius, dotRadius),
        );
        return Stack(
          clipBehavior: Clip.none,
          children: [
            if (entries.length > 1)
              Positioned(
                left: positions.first,
                right: width - positions.last,
                top: centerY - 0.5,
                child: DecoratedBox(
                  decoration: BoxDecoration(
                    color: trackColor,
                    borderRadius: BorderRadius.circular(999),
                  ),
                  child: const SizedBox(height: 1),
                ),
              ),
            for (var index = 0; index < entries.length; index += 1)
              Positioned(
                left: positions[index] - currentDotRadius,
                top: centerY - currentDotRadius,
                child: _LessonTimelineDot(
                  key: ValueKey<String>(
                    'lesson_timeline_dot_${entries[index].id}',
                  ),
                  entry: entries[index],
                  isCurrent: entries[index].id == currentLessonId,
                  dotRadius: dotRadius,
                  currentDotRadius: currentDotRadius,
                ),
              ),
          ],
        );
      },
    );
  }
}

class _LessonTimelineDot extends StatelessWidget {
  const _LessonTimelineDot({
    super.key,
    required this.entry,
    required this.isCurrent,
    required this.dotRadius,
    required this.currentDotRadius,
  });

  final LessonTimelineEntry entry;
  final bool isCurrent;
  final double dotRadius;
  final double currentDotRadius;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final completed = entry.isCompleted;
    final fillColor = isCurrent
        ? _timelineGold
        : completed
        ? _timelineGold.withValues(alpha: 0.52)
        : theme.colorScheme.onSurfaceVariant.withValues(alpha: 0.30);
    final ringColor = isCurrent
        ? _timelineGold.withValues(alpha: 0.42)
        : Colors.white.withValues(alpha: completed ? 0.22 : 0.12);
    final innerRadius = isCurrent ? currentDotRadius : dotRadius;

    return Semantics(
      label: entry.title,
      child: SizedBox.square(
        dimension: currentDotRadius * 2,
        child: Center(
          child: DecoratedBox(
            decoration: BoxDecoration(
              shape: BoxShape.circle,
              color: fillColor,
              border: Border.all(color: ringColor, width: isCurrent ? 1.4 : 1),
              boxShadow: isCurrent
                  ? [
                      BoxShadow(
                        color: _timelineGold.withValues(alpha: 0.20),
                        blurRadius: 10,
                        spreadRadius: 1,
                      ),
                    ]
                  : const [],
            ),
            child: SizedBox.square(dimension: innerRadius * 2),
          ),
        ),
      ),
    );
  }
}

class _ExpandedTimelineLabels extends StatelessWidget {
  const _ExpandedTimelineLabels({
    required this.entries,
    required this.currentLessonId,
    required this.onLessonTap,
  });

  final List<LessonTimelineEntry> entries;
  final String currentLessonId;
  final ValueChanged<String>? onLessonTap;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return LayoutBuilder(
      builder: (context, constraints) {
        final width = constraints.maxWidth.isFinite
            ? constraints.maxWidth
            : 0.0;
        if (width <= 0) {
          return const SizedBox.shrink();
        }
        final positions = _timelinePositions(
          count: entries.length,
          width: width,
          inset: 7,
        );
        final compact = width < 520;
        final useNumbers = _useNumericLabels(entries.length);
        final labelWidth = _labelWidth(
          width,
          entries.length,
          compact,
          useNumbers: useNumbers,
        );
        return Stack(
          clipBehavior: Clip.none,
          children: [
            for (var index = 0; index < entries.length; index += 1)
              Positioned(
                left: (positions[index] - labelWidth / 2)
                    .clamp(0.0, math.max(0.0, width - labelWidth))
                    .toDouble(),
                top: useNumbers
                    ? _numericLabelTop
                    : compact
                    ? 14
                    : 10,
                width: labelWidth,
                child: useNumbers
                    ? _NumericLessonLabel(
                        key: ValueKey<String>(
                          'lesson_timeline_title_${entries[index].id}',
                        ),
                        entry: entries[index],
                        isCurrent: entries[index].id == currentLessonId,
                        textStyle: theme.textTheme.labelMedium,
                        onLessonTap: onLessonTap,
                      )
                    : _AngledLessonLabel(
                        key: ValueKey<String>(
                          'lesson_timeline_title_${entries[index].id}',
                        ),
                        entry: entries[index],
                        isCurrent: entries[index].id == currentLessonId,
                        leanRight: _leanRight(index, entries.length),
                        textStyle: theme.textTheme.labelSmall,
                        onLessonTap: onLessonTap,
                      ),
              ),
          ],
        );
      },
    );
  }
}

double _labelWidth(
  double width,
  int count,
  bool compact, {
  required bool useNumbers,
}) {
  if (useNumbers) {
    return math.min(32.0, width / math.max(1, count));
  }
  if (count <= 1) {
    return math.min(width, compact ? 132 : 160);
  }
  final slot = width / count;
  final desired = compact ? 104.0 : 132.0;
  final densityFactor = count > 5 ? 0.62 : 0.78;
  final collisionSafe = math.max(10.0, slot * densityFactor);
  return math.min(desired, collisionSafe);
}

bool _leanRight(int index, int count) {
  if (count <= 1) return true;
  return index < (count - 1) / 2;
}

class _AngledLessonLabel extends StatelessWidget {
  const _AngledLessonLabel({
    super.key,
    required this.entry,
    required this.isCurrent,
    required this.leanRight,
    required this.textStyle,
    required this.onLessonTap,
  });

  final LessonTimelineEntry entry;
  final bool isCurrent;
  final bool leanRight;
  final TextStyle? textStyle;
  final ValueChanged<String>? onLessonTap;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final color = isCurrent
        ? theme.colorScheme.onSurface
        : theme.colorScheme.onSurfaceVariant.withValues(alpha: 0.76);
    final style = (textStyle ?? const TextStyle(fontSize: 11)).copyWith(
      color: color,
      fontWeight: isCurrent ? FontWeight.w800 : FontWeight.w600,
      height: 1.12,
    );
    final canNavigate = onLessonTap != null && entry.canOpen && !isCurrent;
    final label = Text(
      entry.title,
      maxLines: 2,
      overflow: TextOverflow.ellipsis,
      textAlign: leanRight ? TextAlign.left : TextAlign.right,
      style: style,
    );
    final labelContent = canNavigate
        ? MouseRegion(
            cursor: SystemMouseCursors.click,
            child: GestureDetector(
              behavior: HitTestBehavior.opaque,
              onTap: () => onLessonTap?.call(entry.lessonId),
              child: label,
            ),
          )
        : label;
    return Transform.rotate(
      angle: leanRight ? math.pi / 5.8 : -math.pi / 5.8,
      child: Align(
        alignment: leanRight ? Alignment.topLeft : Alignment.topRight,
        child: labelContent,
      ),
    );
  }
}

class _NumericLessonLabel extends StatelessWidget {
  const _NumericLessonLabel({
    super.key,
    required this.entry,
    required this.isCurrent,
    required this.textStyle,
    required this.onLessonTap,
  });

  final LessonTimelineEntry entry;
  final bool isCurrent;
  final TextStyle? textStyle;
  final ValueChanged<String>? onLessonTap;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final color = isCurrent
        ? theme.colorScheme.onSurface
        : theme.colorScheme.onSurfaceVariant.withValues(alpha: 0.76);
    final style = (textStyle ?? const TextStyle(fontSize: 12)).copyWith(
      color: color,
      fontWeight: isCurrent ? FontWeight.w800 : FontWeight.w600,
      height: 1.12,
    );
    final canNavigate = onLessonTap != null && entry.canOpen && !isCurrent;
    final number = SizedBox(
      height: _numericLabelTapTarget,
      child: Center(
        child: Text(
          '${entry.position}',
          maxLines: 1,
          textAlign: TextAlign.center,
          style: style,
        ),
      ),
    );
    final labelContent = canNavigate
        ? MouseRegion(
            cursor: SystemMouseCursors.click,
            child: GestureDetector(
              behavior: HitTestBehavior.opaque,
              onTap: () => onLessonTap?.call(entry.lessonId),
              child: number,
            ),
          )
        : number;
    return Semantics(
      label: entry.title,
      child: Tooltip(message: entry.title, child: labelContent),
    );
  }
}

List<double> _timelinePositions({
  required int count,
  required double width,
  required double inset,
}) {
  if (count <= 0) {
    return const <double>[];
  }
  if (count == 1) {
    return <double>[width / 2];
  }
  final usableWidth = math.max(0, width - inset * 2);
  return List<double>.generate(
    count,
    (index) => inset + (usableWidth * index / (count - 1)),
  );
}
