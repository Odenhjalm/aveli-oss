import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/features/courses/navigation/course_navigation.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/bootstrap/safe_media.dart';
import 'package:aveli/core/release/learner_release_ui_policy.dart';
import 'package:aveli/features/courses/application/course_providers.dart';
import 'package:aveli/features/courses/data/courses_repository.dart';
import 'package:aveli/features/discovery/application/discovery_providers.dart';
import 'package:aveli/features/discovery/data/discovery_repository.dart';
import 'package:aveli/features/media/application/media_providers.dart';
import 'package:aveli/features/media/data/media_repository.dart';
import 'package:aveli/features/offers/navigation/special_offer_navigation.dart';
import 'package:aveli/shared/theme/design_tokens.dart';
import 'package:aveli/shared/utils/course_cover_contract.dart';
import 'package:aveli/shared/utils/money.dart';
import 'package:aveli/shared/utils/slug_validator.dart';
import 'package:aveli/shared/widgets/card_text.dart';
import 'package:aveli/shared/widgets/course_intro_badge.dart';
import 'package:aveli/shared/widgets/course_owned_badge.dart';
import 'package:aveli/shared/widgets/effects_backdrop_filter.dart';
import 'package:aveli/shared/widgets/glass_card.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';
import 'package:aveli/shared/widgets/hero_badge.dart';
import 'package:aveli/shared/widgets/horizontal_scroll_hint.dart';
import 'package:aveli/shared/widgets/semantic_text.dart';

enum CoursesShowcaseLayout { vertical }

enum LandingShowcaseSource { popular, intro }

class CoursesShowcaseDesktop {
  const CoursesShowcaseDesktop({required this.columns, required this.rows})
    : assert(columns > 0),
      assert(rows > 0);

  final int columns;
  final int rows;

  int get maxItems => columns * rows;
}

class CoursesShowcaseSection extends ConsumerWidget {
  const CoursesShowcaseSection({
    super.key,
    required this.title,
    this.layout = CoursesShowcaseLayout.vertical,
    this.desktop,
    this.includeOuterChrome = true,
    this.showHeroBadge = true,
    this.useLandingContractsOnly = false,
    this.landingSource = LandingShowcaseSource.popular,
    this.discoverySurface,
    this.hideWhenEmpty = false,
    this.showSeeAll = false,
    this.centerScaledContent = false,
    this.headerAccessory,
    this.ctaGradient,
    this.tileScale = 1.0,
    this.tileTextColor,
    this.introBadgeVariant = CourseIntroBadgeVariant.badge,
    this.gridCrossAxisSpacing = 12,
    this.gridMainAxisSpacing = 12,
  }) : assert(tileScale > 0),
       assert(tileScale <= 1.0),
       assert(gridCrossAxisSpacing >= 0),
       assert(gridMainAxisSpacing >= 0);

  final String title;
  final CoursesShowcaseLayout layout;
  final CoursesShowcaseDesktop? desktop;
  final bool includeOuterChrome;
  final bool showHeroBadge;
  final bool useLandingContractsOnly;
  final LandingShowcaseSource landingSource;
  final DiscoveryFeedSurface? discoverySurface;
  final bool hideWhenEmpty;
  final bool showSeeAll;
  final bool centerScaledContent;
  final Widget? headerAccessory;
  final Gradient? ctaGradient;
  final double tileScale;
  final Color? tileTextColor;
  final CourseIntroBadgeVariant introBadgeVariant;
  final double gridCrossAxisSpacing;
  final double gridMainAxisSpacing;

  static const EdgeInsets _glassCardPadding = EdgeInsets.all(16);
  static const EdgeInsets _compactGlassCardPadding = EdgeInsets.fromLTRB(
    16,
    10,
    16,
    16,
  );

  static double _resolveCardsContainerWidth({
    required double maxWidth,
    required double cardPaddingHorizontal,
    required CoursesShowcaseDesktop? desktop,
    required double tileScale,
    required double gridCrossAxisSpacing,
  }) {
    if (!maxWidth.isFinite) return maxWidth;
    if (maxWidth <= 0) return 0;

    if (tileScale == 1.0) return maxWidth;

    final innerMaxWidth = (maxWidth - cardPaddingHorizontal).clamp(
      0.0,
      maxWidth,
    );
    final cross = innerMaxWidth >= 900
        ? (desktop?.columns ?? 3)
        : (innerMaxWidth >= 600 ? 2 : 1);

    final availableWidth = innerMaxWidth - gridCrossAxisSpacing * (cross - 1);
    final scaledWidth =
        tileScale * availableWidth + gridCrossAxisSpacing * (cross - 1);
    return (scaledWidth + cardPaddingHorizontal).clamp(0.0, maxWidth);
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final theme = Theme.of(context);
    final t = theme.textTheme;
    final mediaRepository = ref.watch(mediaRepositoryProvider);
    final releasePolicy = ref.watch(learnerReleaseUiPolicyProvider);
    final ownedCourseIds = ref.watch(ownedCourseIdsProvider);

    final resolvedSurface =
        discoverySurface ??
        (useLandingContractsOnly
            ? switch (landingSource) {
                LandingShowcaseSource.popular =>
                  DiscoveryFeedSurface.landingPopular,
                LandingShowcaseSource.intro =>
                  DiscoveryFeedSurface.landingIntro,
              }
            : DiscoveryFeedSurface.home);
    final discoveryAsync = ref.watch(discoveryFeedProvider(resolvedSurface));
    final loading = discoveryAsync.isLoading && !discoveryAsync.hasValue;
    final visible =
        discoveryAsync.valueOrNull?.items
            .where(
              (item) =>
                  item is! UnknownDiscoveryItem &&
                  !(releasePolicy.hideSpecialOfferAcquisitionSurfaces &&
                      item is DiscoverySpecialOfferItem),
            )
            .toList(growable: false) ??
        const <DiscoveryItem>[];

    final sectionTextColor = tileTextColor;
    final cardsVisible = !loading && visible.isNotEmpty;
    final effectiveTileScale = cardsVisible ? tileScale : 1.0;
    if (hideWhenEmpty && !loading && visible.isEmpty) {
      return const SizedBox.shrink();
    }

    final subtitle = sectionTextColor == null
        ? MetaText('Se vad andra gillar just nu.', baseStyle: t.bodyLarge)
        : Text(
            'Se vad andra gillar just nu.',
            style: (t.bodyLarge ?? t.bodyMedium ?? const TextStyle()).copyWith(
              color: sectionTextColor,
            ),
          );

    final content = Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (showHeroBadge) ...[
          const Center(
            child: HeroBadge(
              text: 'Sveriges ledande plattform för andlig utveckling',
            ),
          ),
          const SizedBox(height: 12),
        ],
        const SizedBox(height: 14),
        _ScaledShowcaseFrame(
          enabled: centerScaledContent,
          tileScale: effectiveTileScale,
          cardPaddingHorizontal: _glassCardPadding.horizontal,
          desktop: desktop,
          gridCrossAxisSpacing: gridCrossAxisSpacing,
          child: sectionTextColor == null
              ? SectionHeading(
                  title,
                  baseStyle: t.headlineSmall,
                  fontWeight: FontWeight.w800,
                )
              : Text(
                  title,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: (t.headlineSmall ?? const TextStyle()).copyWith(
                    color: sectionTextColor,
                    fontWeight: FontWeight.w800,
                  ),
                ),
        ),
        const SizedBox(height: 4),
        if (headerAccessory != null) ...[
          _ScaledShowcaseFrame(
            enabled: centerScaledContent,
            tileScale: effectiveTileScale,
            cardPaddingHorizontal: _glassCardPadding.horizontal,
            desktop: desktop,
            gridCrossAxisSpacing: gridCrossAxisSpacing,
            child: Align(alignment: Alignment.center, child: headerAccessory),
          ),
          const SizedBox(height: 8),
        ],
        if (showSeeAll)
          LayoutBuilder(
            builder: (context, constraints) {
              final scaledWidth = _resolveCardsContainerWidth(
                maxWidth: constraints.maxWidth,
                cardPaddingHorizontal: _glassCardPadding.horizontal,
                desktop: desktop,
                tileScale: effectiveTileScale,
                gridCrossAxisSpacing: gridCrossAxisSpacing,
              );
              final alignScaledFrame =
                  centerScaledContent &&
                  effectiveTileScale < 1.0 &&
                  constraints.maxWidth.isFinite;

              return Align(
                alignment: alignScaledFrame
                    ? Alignment.center
                    : Alignment.centerLeft,
                child: SizedBox(
                  width: scaledWidth,
                  child: Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      Flexible(child: subtitle),
                      TextButton(
                        onPressed: () =>
                            context.pushNamed(AppRoute.courseCatalog),
                        style: TextButton.styleFrom(
                          foregroundColor: DesignTokens.infoAccentTextColor,
                          padding: EdgeInsets.zero,
                          minimumSize: Size.zero,
                          tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                        ),
                        child: const Text('Visa alla'),
                      ),
                    ],
                  ),
                ),
              );
            },
          )
        else
          _ScaledShowcaseFrame(
            enabled: centerScaledContent,
            tileScale: effectiveTileScale,
            cardPaddingHorizontal: _glassCardPadding.horizontal,
            desktop: desktop,
            gridCrossAxisSpacing: gridCrossAxisSpacing,
            child: subtitle,
          ),
        const SizedBox(height: 16),
        _ScaledShowcaseFrame(
          enabled: centerScaledContent,
          tileScale: effectiveTileScale,
          cardPaddingHorizontal: _glassCardPadding.horizontal,
          desktop: desktop,
          gridCrossAxisSpacing: gridCrossAxisSpacing,
          child: LayoutBuilder(
            builder: (context, constraints) {
              final glassCardPadding =
                  constraints.maxWidth.isFinite && constraints.maxWidth < 600
                  ? _compactGlassCardPadding
                  : _glassCardPadding;

              return GlassCard(
                padding: glassCardPadding,
                child: loading
                    ? const SizedBox(
                        height: 180,
                        child: Center(child: CircularProgressIndicator()),
                      )
                    : visible.isEmpty
                    ? sectionTextColor == null
                          ? const Padding(
                              padding: EdgeInsets.all(12),
                              child: MetaText('Inga kurser ännu.'),
                            )
                          : Padding(
                              padding: const EdgeInsets.all(12),
                              child: Text(
                                'Inga kurser ännu.',
                                style: (t.bodyMedium ?? const TextStyle())
                                    .copyWith(color: sectionTextColor),
                              ),
                            )
                    : _buildLayout(
                        context,
                        visible,
                        mediaRepository: mediaRepository,
                        layout: layout,
                        desktop: desktop,
                        ctaGradient: ctaGradient,
                        tileScale:
                            centerScaledContent && effectiveTileScale < 1.0
                            ? 1.0
                            : tileScale,
                        tileTextColor: tileTextColor,
                        introBadgeVariant: introBadgeVariant,
                        gridCrossAxisSpacing: gridCrossAxisSpacing,
                        gridMainAxisSpacing: gridMainAxisSpacing,
                        hidePrices: releasePolicy.hidePrices,
                        ownedCourseIds: ownedCourseIds,
                      ),
              );
            },
          ),
        ),
      ],
    );

    if (!includeOuterChrome) {
      return content;
    }

    return Container(
      decoration: const BoxDecoration(color: Colors.transparent),
      child: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 1100),
          child: Padding(
            padding: const EdgeInsets.fromLTRB(20, 18, 20, 20),
            child: content,
          ),
        ),
      ),
    );
  }

  static Widget _buildLayout(
    BuildContext context,
    List<DiscoveryItem> items, {
    required MediaRepository mediaRepository,
    required CoursesShowcaseLayout layout,
    CoursesShowcaseDesktop? desktop,
    Gradient? ctaGradient,
    required double tileScale,
    Color? tileTextColor,
    required CourseIntroBadgeVariant introBadgeVariant,
    required double gridCrossAxisSpacing,
    required double gridMainAxisSpacing,
    required bool hidePrices,
    required Set<String> ownedCourseIds,
  }) {
    switch (layout) {
      case CoursesShowcaseLayout.vertical:
        return LayoutBuilder(
          builder: (context, c) {
            final w = c.maxWidth;
            final cross = w >= 900
                ? (desktop?.columns ?? 3)
                : (w >= 600 ? 2 : 1);
            final crossAxisSpacing = gridCrossAxisSpacing;
            final mainAxisSpacing = gridMainAxisSpacing;
            final availableWidth = w - crossAxisSpacing * (cross - 1);

            final pageSize = desktop?.maxItems ?? 0;
            final shouldPageHorizontally =
                pageSize > 0 && items.length > pageSize;

            final gridDelegate = SliverGridDelegateWithFixedCrossAxisCount(
              crossAxisCount: cross,
              crossAxisSpacing: crossAxisSpacing,
              mainAxisSpacing: mainAxisSpacing,
              mainAxisExtent: _CourseTileGlass.cardHeight,
            );

            Widget grid;
            if (shouldPageHorizontally) {
              grid = _HorizontalPagedCourseGrid(
                items: items,
                pageSize: pageSize,
                gridDelegate: gridDelegate,
                mediaRepository: mediaRepository,
                ctaGradient: ctaGradient,
                textColor: tileTextColor,
                introBadgeVariant: introBadgeVariant,
                hidePrices: hidePrices,
                ownedCourseIds: ownedCourseIds,
              );
            } else {
              grid = GridView.builder(
                primary: false,
                padding: EdgeInsets.zero,
                shrinkWrap: true,
                physics: const NeverScrollableScrollPhysics(),
                itemCount: items.length,
                gridDelegate: gridDelegate,
                itemBuilder: (_, i) => _DiscoveryTileGlass(
                  item: items[i],
                  index: i,
                  mediaRepository: mediaRepository,
                  ctaGradient: ctaGradient,
                  textColor: tileTextColor,
                  introBadgeVariant: introBadgeVariant,
                  hidePrices: hidePrices,
                  ownedCourseIds: ownedCourseIds,
                ),
              );
            }

            if (tileScale == 1.0 || cross == 0) return grid;

            final scaledWidth =
                tileScale * availableWidth + crossAxisSpacing * (cross - 1);
            return SizedBox(width: scaledWidth, child: grid);
          },
        );
    }
  }
}

class _ScaledShowcaseFrame extends StatelessWidget {
  const _ScaledShowcaseFrame({
    required this.enabled,
    required this.tileScale,
    required this.cardPaddingHorizontal,
    required this.gridCrossAxisSpacing,
    required this.child,
    this.desktop,
  });

  final bool enabled;
  final double tileScale;
  final double cardPaddingHorizontal;
  final double gridCrossAxisSpacing;
  final CoursesShowcaseDesktop? desktop;
  final Widget child;

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final shouldCenter =
            enabled && tileScale < 1.0 && constraints.maxWidth.isFinite;
        if (!shouldCenter) return child;

        final frameWidth = CoursesShowcaseSection._resolveCardsContainerWidth(
          maxWidth: constraints.maxWidth,
          cardPaddingHorizontal: cardPaddingHorizontal,
          desktop: desktop,
          tileScale: tileScale,
          gridCrossAxisSpacing: gridCrossAxisSpacing,
        );

        return Align(
          alignment: Alignment.center,
          child: SizedBox(width: frameWidth, child: child),
        );
      },
    );
  }
}

class _HorizontalPagedCourseGrid extends StatelessWidget {
  const _HorizontalPagedCourseGrid({
    required this.items,
    required this.pageSize,
    required this.gridDelegate,
    required this.mediaRepository,
    this.ctaGradient,
    this.textColor,
    required this.introBadgeVariant,
    required this.hidePrices,
    required this.ownedCourseIds,
  });

  final List<DiscoveryItem> items;
  final int pageSize;
  final SliverGridDelegateWithFixedCrossAxisCount gridDelegate;
  final MediaRepository mediaRepository;
  final Gradient? ctaGradient;
  final Color? textColor;
  final CourseIntroBadgeVariant introBadgeVariant;
  final bool hidePrices;
  final Set<String> ownedCourseIds;

  static const double _peekFraction = 0.07;

  Widget _tile(DiscoveryItem item, int index) {
    return _DiscoveryTileGlass(
      item: item,
      index: index,
      mediaRepository: mediaRepository,
      ctaGradient: ctaGradient,
      textColor: textColor,
      introBadgeVariant: introBadgeVariant,
      hidePrices: hidePrices,
      ownedCourseIds: ownedCourseIds,
    );
  }

  @override
  Widget build(BuildContext context) {
    final slots = items.cast<DiscoveryItem?>();
    final pages = (slots.length / pageSize).ceil().clamp(1, 9999);
    if (pages <= 1) {
      return GridView.builder(
        primary: false,
        shrinkWrap: true,
        physics: const NeverScrollableScrollPhysics(),
        itemCount: items.length,
        gridDelegate: gridDelegate,
        itemBuilder: (_, i) => _tile(items[i], i),
      );
    }

    final crossAxisCount = gridDelegate.crossAxisCount;
    final crossAxisSpacing = gridDelegate.crossAxisSpacing;

    return LayoutBuilder(
      builder: (context, constraints) {
        final pageWidth =
            constraints.maxWidth.isFinite && constraints.maxWidth > 0
            ? constraints.maxWidth
            : 0.0;
        final itemWidth = crossAxisCount <= 0 || pageWidth <= 0
            ? 0.0
            : (pageWidth - crossAxisSpacing * (crossAxisCount - 1)) /
                  crossAxisCount;
        final hintWidth = (itemWidth * _peekFraction)
            .clamp(16.0, 34.0)
            .toDouble();

        return HorizontalScrollHint(
          overlayWidth: 44 + hintWidth,
          child: ClipRect(
            child: SingleChildScrollView(
              key: const ValueKey('courses-showcase-horizontal-pages'),
              primary: false,
              scrollDirection: Axis.horizontal,
              physics: const ClampingScrollPhysics(),
              clipBehavior: Clip.none,
              child: Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  for (var pageIndex = 0; pageIndex < pages; pageIndex++)
                    SizedBox(
                      width: pageWidth,
                      child: GridView.builder(
                        primary: false,
                        padding: EdgeInsets.zero,
                        shrinkWrap: true,
                        physics: const NeverScrollableScrollPhysics(),
                        itemCount: pageSize,
                        gridDelegate: gridDelegate,
                        itemBuilder: (context, i) {
                          final globalIndex = pageIndex * pageSize + i;
                          if (globalIndex >= slots.length) {
                            return const SizedBox.shrink();
                          }
                          final item = slots[globalIndex];
                          if (item == null) return const SizedBox.shrink();
                          return _tile(item, globalIndex);
                        },
                      ),
                    ),
                ],
              ),
            ),
          ),
        );
      },
    );
  }
}


class _DiscoveryTileGlass extends StatelessWidget {
  const _DiscoveryTileGlass({
    required this.item,
    required this.index,
    required this.mediaRepository,
    this.ctaGradient,
    this.textColor,
    required this.introBadgeVariant,
    required this.hidePrices,
    required this.ownedCourseIds,
  });

  final DiscoveryItem item;
  final int index;
  final MediaRepository mediaRepository;
  final Gradient? ctaGradient;
  final Color? textColor;
  final CourseIntroBadgeVariant introBadgeVariant;
  final bool hidePrices;
  final Set<String> ownedCourseIds;

  @override
  Widget build(BuildContext context) {
    return switch (item) {
      final DiscoveryCourseItem courseItem => _CourseTileGlass(
        course: courseItem.course,
        index: index,
        mediaRepository: mediaRepository,
        ctaGradient: ctaGradient,
        textColor: textColor,
        introBadgeVariant: introBadgeVariant,
        hidePrices: hidePrices,
        isOwned: ownedCourseIds.contains(courseItem.course.id),
      ),
      final DiscoverySpecialOfferItem offer => _SpecialOfferTileGlass(
        offer: offer,
        ctaGradient: ctaGradient,
        textColor: textColor,
      ),
      _ => const SizedBox.shrink(),
    };
  }
}

class _CourseTileGlass extends StatelessWidget {
  static const cardHeight = 440.0;
  static const _imageHeight = 190.0;
  static const _bodyHeight = cardHeight - _imageHeight;
  static const _bodyPadding = 12.0;
  static const _titleRowHeight = 44.0;
  static const _ctaSlotHeight = 48.0;
  static const _controlSlotWidth = 92.0;
  static const _titleControlGap = 10.0;
  static const _bodyInnerHeight = _bodyHeight - (_bodyPadding * 2);
  static const _titleDescriptionGap = 4.0;
  static const _descriptionCtaGap = 14.0;
  static const _descriptionTextFontSize = 13.0;
  static const _descriptionTextHeight = 1.25;

  final CourseSummary course;
  final int index;
  final MediaRepository mediaRepository;
  final Gradient? ctaGradient;
  final Color? textColor;
  final CourseIntroBadgeVariant introBadgeVariant;
  final bool hidePrices;

  final bool isOwned;
  const _CourseTileGlass({
    required this.course,
    required this.index,
    required this.mediaRepository,
    this.ctaGradient,
    this.textColor,
    required this.introBadgeVariant,
    required this.hidePrices,
    required this.isOwned,
  });

  @override
  Widget build(BuildContext context) {
    final title = course.title;
    final desc = course.description?.trim() ?? '';
    final slug = course.slug;
    final isIntroCourse = course.isIntroCourse;
    final courseCoverImageUrlFuture = Future<String?>.value(
      courseCoverResolvedUrl(course.cover),
    );
    final priceLabel = isIntroCourse || hidePrices || isOwned
        ? null
        : _coursePriceLabel(
            course,
            debugContext: slug.isEmpty
                ? 'CoursesShowcaseSection'
                : 'slug=$slug',
          );

    final theme = Theme.of(context);
    final baseColor = theme.brightness == Brightness.dark
        ? Colors.white.withValues(alpha: 0.03)
        : Colors.white.withValues(alpha: 0.18);
    final titleStyle = theme.textTheme.titleMedium?.copyWith(
      color: textColor ?? DesignTokens.bodyTextColor,
      fontWeight: FontWeight.w800,
      height: 1.22,
    );
    final descriptionStyle = theme.textTheme.bodyMedium?.copyWith(
      fontSize: _descriptionTextFontSize,
      height: _descriptionTextHeight,
    );
    final descriptionAvailableHeight =
        _bodyInnerHeight -
        _titleRowHeight -
        _titleDescriptionGap -
        _descriptionCtaGap -
        _ctaSlotHeight;
    final descriptionLineHeight =
        MediaQuery.textScalerOf(context).scale(_descriptionTextFontSize) *
        _descriptionTextHeight;
    final computedMaxLines =
        (descriptionAvailableHeight / descriptionLineHeight)
            .floor()
            .clamp(3, 5)
            .toInt();

    void openCourse() {
      if (!isValidSlug(slug)) {
        debugPrint('[GRID_BLOCKED] Invalid slug: $slug');
        return;
      }
      openCourseOverview(context, slug);
    }

    final card = Material(
      color: Colors.transparent,
      child: InkWell(
        onTap: openCourse,
        borderRadius: BorderRadius.circular(20),
        child: ClipRRect(
          borderRadius: BorderRadius.circular(20),
          child: EffectsBackdropFilter(
            sigmaX: 18,
            sigmaY: 18,
            child: SizedBox(
              height: cardHeight,
              child: Stack(
                fit: StackFit.expand,
                children: [
                  DecoratedBox(
                    decoration: BoxDecoration(
                      borderRadius: BorderRadius.circular(20),
                      gradient: LinearGradient(
                        begin: Alignment.topLeft,
                        end: Alignment.bottomRight,
                        colors: [baseColor, baseColor.withValues(alpha: 0.32)],
                      ),
                      boxShadow: [
                        BoxShadow(
                          color: const Color(
                            0xFF000000,
                          ).withValues(alpha: 0.06),
                          blurRadius: 14,
                          offset: const Offset(0, 6),
                        ),
                      ],
                    ),
                  ),
                  Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      SizedBox(
                        height: _imageHeight,
                        width: double.infinity,
                        child: DecoratedBox(
                          decoration: BoxDecoration(
                            borderRadius: BorderRadius.circular(20),
                            color: Colors.white.withValues(alpha: 0.18),
                          ),
                          child: LayoutBuilder(
                            builder: (context, constraints) {
                              if (SafeMedia.enabled) {
                                SafeMedia.markThumbnails();
                              }
                              final cacheWidth = SafeMedia.cacheDimension(
                                context,
                                constraints.maxWidth,
                                max: 1200,
                              );
                              final cacheHeight = SafeMedia.cacheDimension(
                                context,
                                constraints.maxHeight,
                                max: 900,
                              );

                              return Stack(
                                fit: StackFit.expand,
                                children: [
                                  Container(
                                    color: Colors.white.withValues(alpha: 0.32),
                                  ),
                                  FutureBuilder<String?>(
                                    future: courseCoverImageUrlFuture,
                                    builder: (context, snapshot) {
                                      final courseCoverImageUrl = snapshot.data;
                                      if (courseCoverImageUrl == null ||
                                          courseCoverImageUrl.isEmpty) {
                                        return const SizedBox.shrink();
                                      }
                                      return Image.network(
                                        courseCoverImageUrl,
                                        fit: BoxFit.cover,
                                        filterQuality: SafeMedia.filterQuality(
                                          full: FilterQuality.high,
                                        ),
                                        cacheWidth: cacheWidth,
                                        cacheHeight: cacheHeight,
                                        gaplessPlayback: true,
                                        errorBuilder:
                                            (context, error, stackTrace) =>
                                                const SizedBox.shrink(),
                                      );
                                    },
                                  ),
                                ],
                              );
                            },
                          ),
                        ),
                      ),
                      SizedBox(
                        height: _bodyHeight,
                        child: Padding(
                          padding: const EdgeInsets.all(_bodyPadding),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              SizedBox(
                                height: _titleRowHeight,
                                child: LayoutBuilder(
                                  builder: (context, constraints) {
                                    final hasControl =
                                        isIntroCourse || priceLabel != null;
                                    final titleWidth = hasControl
                                        ? (constraints.maxWidth -
                                                  _titleControlGap -
                                                  _controlSlotWidth)
                                              .clamp(0.0, constraints.maxWidth)
                                        : constraints.maxWidth;
                                    return Row(
                                      crossAxisAlignment:
                                          CrossAxisAlignment.start,
                                      children: [
                                        SizedBox(
                                          width: titleWidth,
                                          child: Text(
                                            title,
                                            maxLines: 2,
                                            overflow: TextOverflow.ellipsis,
                                            style: titleStyle,
                                          ),
                                        ),
                                        if (isIntroCourse) ...[
                                          const SizedBox(
                                            width: _titleControlGap,
                                          ),
                                          SizedBox(
                                            width: _controlSlotWidth,
                                            child: Align(
                                              alignment: Alignment.topRight,
                                              child: CourseIntroBadge(
                                                variant: introBadgeVariant,
                                                textColor:
                                                    introBadgeVariant ==
                                                        CourseIntroBadgeVariant
                                                            .link
                                                    ? textColor
                                                    : null,
                                              ),
                                            ),
                                          ),
                                        ] else if (priceLabel != null) ...[
                                          const SizedBox(
                                            width: _titleControlGap,
                                          ),
                                          SizedBox(
                                            width: _controlSlotWidth,
                                            child: Text(
                                              priceLabel,
                                              maxLines: 1,
                                              overflow: TextOverflow.ellipsis,
                                              textAlign: TextAlign.right,
                                              style: theme.textTheme.bodySmall
                                                  ?.copyWith(
                                                    color:
                                                        (textColor ??
                                                                DesignTokens
                                                                    .bodyTextColor)
                                                            .withValues(
                                                              alpha: 0.72,
                                                            ),
                                                    fontWeight: FontWeight.w700,
                                                  ),
                                            ),
                                          ),
                                        ],
                                      ],
                                    );
                                  },
                                ),
                              ),
                              const SizedBox(height: _titleDescriptionGap),
                              Expanded(
                                child: desc.isEmpty
                                    ? const SizedBox.shrink()
                                    : CourseDescriptionText(
                                        desc,
                                        maxLines: computedMaxLines,
                                        overflow: TextOverflow.ellipsis,
                                        baseStyle: descriptionStyle,
                                        color: textColor,
                                      ),
                              ),
                              const SizedBox(height: _descriptionCtaGap),
                              SizedBox(
                                height: _ctaSlotHeight,
                                child: Align(
                                  alignment: Alignment.centerRight,
                                  child: GradientButton(
                                    onPressed: openCourse,
                                    gradient: ctaGradient,
                                    padding: const EdgeInsets.symmetric(
                                      horizontal: 14,
                                      vertical: 10,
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
                  IgnorePointer(
                    child: DecoratedBox(
                      decoration: BoxDecoration(
                        borderRadius: BorderRadius.circular(20),
                        border: Border.all(
                          color: Colors.white.withValues(alpha: 0.12),
                        ),
                      ),
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );

    return CourseOwnedBadgeOverlay(
      isOwned: isOwned,
      courseId: course.id,
      child: card,
    );
  }
}

class _SpecialOfferTileGlass extends StatelessWidget {
  const _SpecialOfferTileGlass({
    required this.offer,
    this.ctaGradient,
    this.textColor,
  });

  static const cardHeight = _CourseTileGlass.cardHeight;
  static const _imageHeight = _CourseTileGlass._imageHeight;
  static const _bodyHeight = cardHeight - _imageHeight;
  static const _bodyPadding = 12.0;
  static const _bodyInnerHeight = _bodyHeight - (_bodyPadding * 2);
  static const _eyebrowHeight = 20.0;
  static const _titleSlotHeight = 48.0;
  static const _ctaSlotHeight = 48.0;
  static const _descriptionTextFontSize = 13.0;
  static const _descriptionTextHeight = 1.25;

  final DiscoverySpecialOfferItem offer;
  final Gradient? ctaGradient;
  final Color? textColor;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final titleColor = textColor ?? DesignTokens.bodyTextColor;
    final imageUrl = offer.image?.resolvedUrl.trim();
    final description =
        offer.educationFacts?.educationText ?? offer.packageDescription.trim();
    final teacherName = offer.teacher?.displayName?.trim();
    final courseCount = offer.includedCourseCount;
    final radius = BorderRadius.circular(20);
    void openOffer() {
      openSpecialOfferFromCard(context, specialOfferId: offer.id);
    }

    final descriptionAvailableHeight =
        _bodyInnerHeight -
        _eyebrowHeight -
        8 -
        _titleSlotHeight -
        8 -
        18 -
        14 -
        _ctaSlotHeight;
    final descriptionLineHeight =
        MediaQuery.textScalerOf(context).scale(_descriptionTextFontSize) *
        _descriptionTextHeight;
    final descriptionMaxLines =
        (descriptionAvailableHeight / descriptionLineHeight)
            .floor()
            .clamp(2, 4)
            .toInt();

    return Material(
      key: ValueKey<String>('special-offer-card:${offer.id}'),
      color: Colors.transparent,
      borderRadius: radius,
      child: InkWell(
        onTap: openOffer,
        borderRadius: radius,
        child: ClipRRect(
          borderRadius: radius,
          child: EffectsBackdropFilter(
            sigmaX: 18,
            sigmaY: 18,
            child: SizedBox(
              height: cardHeight,
              child: Stack(
                fit: StackFit.expand,
                children: [
                  DecoratedBox(
                    decoration: BoxDecoration(
                      borderRadius: radius,
                      gradient: LinearGradient(
                        begin: Alignment.topLeft,
                        end: Alignment.bottomRight,
                        colors: [
                          const Color(0xFF0E2840).withValues(alpha: 0.78),
                          const Color(0xFF6B4AA8).withValues(alpha: 0.52),
                          Colors.white.withValues(alpha: 0.18),
                        ],
                      ),
                      boxShadow: [
                        BoxShadow(
                          color: const Color(0xFF111827).withValues(alpha: 0.1),
                          blurRadius: 18,
                          offset: const Offset(0, 8),
                        ),
                      ],
                    ),
                  ),
                  Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      SizedBox(
                        height: _imageHeight,
                        width: double.infinity,
                        child: DecoratedBox(
                          decoration: BoxDecoration(
                            borderRadius: radius,
                            color: const Color(
                              0xFF101828,
                            ).withValues(alpha: 0.32),
                          ),
                          child: LayoutBuilder(
                            builder: (context, constraints) {
                              if (SafeMedia.enabled) {
                                SafeMedia.markThumbnails();
                              }
                              final cacheWidth = SafeMedia.cacheDimension(
                                context,
                                constraints.maxWidth,
                                max: 1200,
                              );
                              final cacheHeight = SafeMedia.cacheDimension(
                                context,
                                constraints.maxHeight,
                                max: 900,
                              );
                              if (imageUrl == null || imageUrl.isEmpty) {
                                return const SizedBox.shrink();
                              }
                              return Image.network(
                                imageUrl,
                                key: ValueKey<String>(
                                  'special-offer-card-image:${offer.id}',
                                ),
                                fit: BoxFit.contain,
                                filterQuality: SafeMedia.filterQuality(
                                  full: FilterQuality.high,
                                ),
                                cacheWidth: cacheWidth,
                                cacheHeight: cacheHeight,
                                gaplessPlayback: true,
                                errorBuilder: (context, error, stackTrace) =>
                                    const SizedBox.shrink(),
                              );
                            },
                          ),
                        ),
                      ),
                      SizedBox(
                        height: _bodyHeight,
                        child: Padding(
                          padding: const EdgeInsets.all(_bodyPadding),
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              SizedBox(
                                height: _eyebrowHeight,
                                child: Text(
                                  offer.productTagline ?? 'Kurerat paket',
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                  style: theme.textTheme.labelMedium?.copyWith(
                                    color: titleColor.withValues(alpha: 0.76),
                                    fontWeight: FontWeight.w800,
                                  ),
                                ),
                              ),
                              const SizedBox(height: 8),
                              SizedBox(
                                height: _titleSlotHeight,
                                child: Text(
                                  offer.productTitle,
                                  maxLines: 2,
                                  overflow: TextOverflow.ellipsis,
                                  style: theme.textTheme.titleMedium?.copyWith(
                                    color: titleColor,
                                    fontWeight: FontWeight.w900,
                                    height: 1.16,
                                  ),
                                ),
                              ),
                              const SizedBox(height: 8),
                              SizedBox(
                                height: 18,
                                child: Text(
                                  teacherName == null
                                      ? '$courseCount kurser'
                                      : '$courseCount kurser - $teacherName',
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                  style: theme.textTheme.bodySmall?.copyWith(
                                    color: titleColor.withValues(alpha: 0.72),
                                    fontWeight: FontWeight.w700,
                                  ),
                                ),
                              ),
                              const SizedBox(height: 6),
                              Expanded(
                                child: CourseDescriptionText(
                                  description,
                                  maxLines: descriptionMaxLines,
                                  overflow: TextOverflow.ellipsis,
                                  baseStyle: theme.textTheme.bodyMedium
                                      ?.copyWith(
                                        fontSize: _descriptionTextFontSize,
                                        height: _descriptionTextHeight,
                                      ),
                                  color: textColor,
                                ),
                              ),
                              const SizedBox(height: 14),
                              SizedBox(
                                height: _ctaSlotHeight,
                                child: Align(
                                  alignment: Alignment.centerRight,
                                  child: GradientButton.icon(
                                    onPressed: openOffer,
                                    gradient: ctaGradient,
                                    padding: const EdgeInsets.symmetric(
                                      horizontal: 14,
                                      vertical: 10,
                                    ),
                                    borderRadius: BorderRadius.circular(12),
                                    icon: const Icon(
                                      Icons.auto_awesome_rounded,
                                      size: 17,
                                    ),
                                    label: Text(
                                      _specialOfferCtaLabel(offer.cta),
                                      maxLines: 1,
                                      overflow: TextOverflow.ellipsis,
                                      style: const TextStyle(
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
                  IgnorePointer(
                    child: DecoratedBox(
                      decoration: BoxDecoration(
                        borderRadius: radius,
                        border: Border.all(
                          color: Colors.white.withValues(alpha: 0.18),
                        ),
                      ),
                    ),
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

String _specialOfferCtaLabel(DiscoveryCtaData cta) {
  return switch (cta.type) {
    'view_package' => 'Visa erbjudandet',
    _ => 'Ej tillgängligt',
  };
}

String? _coursePriceLabel(
  CourseSummary course, {
  required String debugContext,
}) {
  return switch (course.priceCents) {
    final int amountOre => formatCoursePriceFromOre(
      amountOre: amountOre,
      debugContext: debugContext,
    ),
    _ => null,
  };
}
