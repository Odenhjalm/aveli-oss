import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/bootstrap/safe_media.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/features/courses/application/course_providers.dart';
import 'package:aveli/features/courses/data/courses_repository.dart';
import 'package:aveli/shared/theme/design_tokens.dart';
import 'package:aveli/shared/theme/ui_consts.dart';
import 'package:aveli/shared/utils/course_cover_contract.dart';
import 'package:aveli/shared/utils/course_stage_label.dart';
import 'package:aveli/shared/widgets/course_owned_badge.dart';
import 'package:aveli/shared/widgets/effects_backdrop_filter.dart';
import 'package:aveli/shared/widgets/glass_card.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';
import 'package:aveli/shared/widgets/horizontal_scroll_hint.dart';
import 'package:aveli/shared/widgets/menu_course_card.dart';
import 'package:aveli/shared/widgets/menu_section_status.dart';

class HomeOwnedCoursesSection extends ConsumerWidget {
  const HomeOwnedCoursesSection({super.key, this.focused = false});

  final bool focused;

  static const Key sectionKey = ValueKey<String>('home-owned-courses-section');
  static const Key railKey = ValueKey<String>(
    'home-owned-courses-horizontal-scroll',
  );

  static Key tileKeyFor(String courseId) =>
      ValueKey<String>('home-owned-course:$courseId');

  static const double _topGap = 28;
  static const double _tileGap = 12;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final isAuthenticated = ref.watch(
      authSessionScopeProvider.select((scope) => scope.isAuthenticated),
    );
    if (!isAuthenticated) {
      return const SizedBox.shrink();
    }
    final result = ref.watch(myCoursesProvider);
    final courses = result.valueOrNull;
    if (courses == null) {
      if (!focused) return const SizedBox.shrink();
      return MenuSectionStatus(
        title: 'Mina kurser',
        message: result.hasError ? 'Dina kurser kunde inte hämtas.' : null,
        onRetry: result.hasError
            ? () => ref.invalidate(myCoursesProvider)
            : null,
      );
    }
    final visible = orderForRail(
      courses.where((course) => course.slug.trim().isNotEmpty),
    );
    if (visible.isEmpty) {
      return focused
          ? const MenuSectionStatus(
              title: 'Mina kurser',
              message: 'Du har inga kurser ännu.',
            )
          : const SizedBox.shrink();
    }

    if (focused) {
      return _OwnedCoursesPage(key: sectionKey, courses: visible);
    }

    final theme = Theme.of(context);
    return Padding(
      key: sectionKey,
      padding: const EdgeInsets.only(top: _topGap),
      child: GlassCard(
        padding: const EdgeInsets.fromLTRB(16, 18, 16, 20),
        opacity: 0.1,
        sigmaX: 10,
        sigmaY: 10,
        borderColor: Colors.white.withValues(alpha: 0.16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              'Mina kurser',
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: (theme.textTheme.headlineSmall ?? const TextStyle())
                  .copyWith(
                    color: DesignTokens.bodyTextColor,
                    fontWeight: FontWeight.w800,
                  ),
            ),
            const SizedBox(height: 4),
            Text(
              'Allt du har tillgång till, samlat på ett ställe.',
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
              style: theme.textTheme.bodyMedium?.copyWith(
                color: DesignTokens.bodyTextColor.withValues(alpha: 0.78),
              ),
            ),
            const SizedBox(height: 14),
            HorizontalScrollHint(
              child: SizedBox(
                height: _OwnedCourseTile.cardHeight,
                child: ListView.separated(
                  key: railKey,
                  primary: false,
                  scrollDirection: Axis.horizontal,
                  physics: const ClampingScrollPhysics(),
                  keyboardDismissBehavior:
                      ScrollViewKeyboardDismissBehavior.onDrag,
                  itemCount: visible.length,
                  separatorBuilder: (context, index) =>
                      const SizedBox(width: _tileGap),
                  itemBuilder: (context, index) {
                    final course = visible[index];
                    return SizedBox(
                      width: _OwnedCourseTile.cardWidth,
                      height: _OwnedCourseTile.cardHeight,
                      child: _OwnedCourseTile(
                        key: tileKeyFor(course.id),
                        course: course,
                      ),
                    );
                  },
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }

  static List<CourseSummary> orderForRail(Iterable<CourseSummary> courses) {
    final indexed = courses.toList(growable: false).asMap().entries.toList();
    indexed.sort((a, b) {
      final familyA = a.value.family?.name.trim().toLowerCase();
      final familyB = b.value.family?.name.trim().toLowerCase();
      if (familyA != familyB) {
        if (familyA == null || familyA.isEmpty) return 1;
        if (familyB == null || familyB.isEmpty) return -1;
        final byFamily = familyA.compareTo(familyB);
        if (byFamily != 0) return byFamily;
      }
      final byPosition = a.value.groupPosition.compareTo(b.value.groupPosition);
      if (byPosition != 0) return byPosition;
      final byTitle = a.value.title.trim().toLowerCase().compareTo(
        b.value.title.trim().toLowerCase(),
      );
      if (byTitle != 0) return byTitle;
      return a.key.compareTo(b.key);
    });
    return [for (final entry in indexed) entry.value];
  }
}

class _OwnedCoursesPage extends StatelessWidget {
  const _OwnedCoursesPage({super.key, required this.courses});

  final List<CourseSummary> courses;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final groups = <(String, List<CourseSummary>)>[];
    for (final course in courses) {
      final familyName = course.family?.name.trim() ?? '';
      if (groups.isEmpty || groups.last.$1 != familyName) {
        groups.add((familyName, <CourseSummary>[]));
      }
      groups.last.$2.add(course);
    }

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      mainAxisSize: MainAxisSize.min,
      children: [
        const MenuSectionHeading(
          'Mina kurser',
          subtitle: 'Allt du har tillgång till, samlat på ett ställe.',
        ),
        for (var index = 0; index < groups.length; index += 1) ...[
          if (index > 0) const SizedBox(height: 24),
          if (groups[index].$1.isNotEmpty) ...[
            Semantics(
              header: true,
              child: Text(
                groups[index].$1,
                key: ValueKey<String>(
                  'home-owned-courses-family:${groups[index].$1}',
                ),
                style: theme.textTheme.titleMedium?.copyWith(
                  color: DesignTokens.bodyTextColor,
                  fontWeight: FontWeight.w800,
                ),
              ),
            ),
            const SizedBox(height: 10),
          ],
          MenuCardGrid(
            itemCount: groups[index].$2.length,
            itemBuilder:
                (context, item, {required horizontal, required width}) {
                  final course = groups[index].$2[item];
                  final slug = course.slug.trim();
                  return MenuCourseCard(
                    key: HomeOwnedCoursesSection.tileKeyFor(course.id),
                    courseId: course.id,
                    title: course.title,
                    eyebrow: course.family != null
                        ? courseStageLabel(course.groupPosition)
                        : course.teacher?.displayName,
                    coverUrl: courseCoverResolvedUrl(course.cover),
                    actionLabel: 'Öppna',
                    horizontal: horizontal,
                    width: width,
                    onTap: slug.isEmpty
                        ? null
                        : () => context.pushNamed(
                            AppRoute.course,
                            pathParameters: {'slug': slug},
                          ),
                  );
                },
          ),
        ],
      ],
    );
  }
}

class _OwnedCourseTile extends StatelessWidget {
  const _OwnedCourseTile({super.key, required this.course});

  static const double cardWidth = 236;
  static const double cardHeight = 296;
  static const double _imageHeight = 132;
  static const double _bodyPadding = 12;
  static const double _stageSlotHeight = 16;
  static const double _stageTitleGap = 4;
  static const double _titleRowHeight = 44;
  static const double _ctaSlotHeight = 40;

  final CourseSummary course;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final radius = BorderRadius.circular(18);
    final slug = course.slug.trim();
    final coverUrl = courseCoverResolvedUrl(course.cover)?.trim();
    final stageLabel =
        course.family?.name.trim() ?? course.teacher?.displayName?.trim() ?? '';

    void openCourse() {
      if (slug.isEmpty) return;
      context.pushNamed(AppRoute.course, pathParameters: {'slug': slug});
    }

    final card = Material(
      color: Colors.transparent,
      borderRadius: radius,
      child: InkWell(
        onTap: slug.isEmpty ? null : openCourse,
        borderRadius: radius,
        child: ClipRRect(
          borderRadius: radius,
          child: EffectsBackdropFilter(
            sigmaX: 12,
            sigmaY: 12,
            child: DecoratedBox(
              decoration: BoxDecoration(
                color: Colors.white.withValues(alpha: 0.18),
                borderRadius: radius,
                border: Border.all(color: Colors.white.withValues(alpha: 0.16)),
              ),
              child: SizedBox(
                height: cardHeight,
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    SizedBox(
                      height: _imageHeight,
                      width: double.infinity,
                      child: ClipRRect(
                        borderRadius: const BorderRadius.vertical(
                          top: Radius.circular(18),
                        ),
                        child: LayoutBuilder(
                          builder: (context, constraints) {
                            if (SafeMedia.enabled) {
                              SafeMedia.markThumbnails();
                            }
                            return DecoratedBox(
                              decoration: BoxDecoration(
                                color: Colors.white.withValues(alpha: 0.18),
                              ),
                              child: coverUrl == null || coverUrl.isEmpty
                                  ? const SizedBox.expand()
                                  : Image.network(
                                      coverUrl,
                                      fit: BoxFit.cover,
                                      filterQuality: SafeMedia.filterQuality(
                                        full: FilterQuality.high,
                                      ),
                                      cacheWidth: SafeMedia.cacheDimension(
                                        context,
                                        constraints.maxWidth,
                                        max: 800,
                                      ),
                                      cacheHeight: SafeMedia.cacheDimension(
                                        context,
                                        constraints.maxHeight,
                                        max: 800,
                                      ),
                                      gaplessPlayback: true,
                                      errorBuilder:
                                          (context, error, stackTrace) =>
                                              const SizedBox.expand(),
                                    ),
                            );
                          },
                        ),
                      ),
                    ),
                    Expanded(
                      child: Padding(
                        padding: const EdgeInsets.all(_bodyPadding),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            SizedBox(
                              height: _stageSlotHeight,
                              child: Align(
                                alignment: Alignment.centerLeft,
                                child: Text(
                                  stageLabel,
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                  style: theme.textTheme.labelSmall?.copyWith(
                                    color: DesignTokens.bodyTextColor
                                        .withValues(alpha: 0.72),
                                    fontWeight: FontWeight.w700,
                                  ),
                                ),
                              ),
                            ),
                            const SizedBox(height: _stageTitleGap),
                            SizedBox(
                              height: _titleRowHeight,
                              child: Text(
                                course.title,
                                maxLines: 2,
                                overflow: TextOverflow.ellipsis,
                                style: theme.textTheme.titleMedium?.copyWith(
                                  color: DesignTokens.bodyTextColor,
                                  fontWeight: FontWeight.w800,
                                  height: 1.22,
                                ),
                              ),
                            ),
                            const Spacer(),
                            SizedBox(
                              height: _ctaSlotHeight,
                              child: Align(
                                alignment: Alignment.centerRight,
                                child: GradientButton(
                                  onPressed: slug.isEmpty ? null : openCourse,
                                  gradient: kBrandBluePurpleGradient,
                                  padding: const EdgeInsets.symmetric(
                                    horizontal: 14,
                                    vertical: 8,
                                  ),
                                  borderRadius: BorderRadius.circular(12),
                                  child: const Text(
                                    'Öppna',
                                    style: TextStyle(
                                      fontWeight: FontWeight.w800,
                                    ),
                                  ),
                                ),
                              ),
                            ),
                          ],
                        ),
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );

    return CourseOwnedBadgeOverlay(
      isOwned: true,
      courseId: course.id,
      badgeSize: 20,
      child: card,
    );
  }
}
