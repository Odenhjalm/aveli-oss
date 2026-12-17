import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/features/gift_cards/presentation/gift_purchase_button.dart';

import 'package:aveli/features/courses/navigation/course_navigation.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/core/bootstrap/safe_media.dart';
import 'package:aveli/core/release/learner_release_ui_policy.dart';
import 'package:aveli/features/courses/application/course_providers.dart';
import 'package:aveli/features/courses/data/courses_repository.dart';
import 'package:aveli/features/discovery/application/discovery_providers.dart';
import 'package:aveli/features/discovery/data/discovery_repository.dart';
import 'package:aveli/features/media/application/media_providers.dart';
import 'package:aveli/features/media/data/media_repository.dart';
import 'package:aveli/features/offers/navigation/special_offer_navigation.dart';
import 'package:aveli/features/courses/presentation/course_journey_layout.dart';
import 'package:aveli/shared/theme/design_tokens.dart';
import 'package:aveli/shared/theme/ui_consts.dart';
import 'package:aveli/shared/utils/course_cover_contract.dart';
import 'package:aveli/shared/utils/course_stage_label.dart';
import 'package:aveli/shared/utils/money.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/shared/widgets/top_nav_action_buttons.dart';
import 'package:aveli/shared/widgets/card_text.dart';
import 'package:aveli/shared/widgets/effects_backdrop_filter.dart';
import 'package:aveli/shared/widgets/glass_card.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';
import 'package:aveli/shared/widgets/course_intro_badge.dart';
import 'package:aveli/shared/widgets/course_owned_badge.dart';
import 'package:aveli/shared/widgets/horizontal_scroll_hint.dart';
import 'package:aveli/shared/widgets/learner_room_container.dart';
import 'package:aveli/shared/widgets/menu_course_card.dart';
import 'package:aveli/shared/widgets/semantic_text.dart';
import 'package:aveli/shared/widgets/menu_section_status.dart';

enum CourseCatalogPageMode { catalog, publicJourney }

class CourseCatalogPage extends ConsumerWidget {
  const CourseCatalogPage({
    super.key,
    this.mode = CourseCatalogPageMode.catalog,
    this.initialSection,
  });

  const CourseCatalogPage.publicJourney({super.key, this.initialSection})
    : mode = CourseCatalogPageMode.publicJourney;

  final CourseCatalogPageMode mode;
  final String? initialSection;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final mediaRepository = ref.watch(mediaRepositoryProvider);
    final isPublicJourney = mode == CourseCatalogPageMode.publicJourney;

    final sectionTitle = switch (initialSection) {
      'intro' => 'Introkurserna',
      'education' => 'Utbildningar',
      'offers' => 'Erbjudanden i Aveli',
      _ => null,
    };

    return AppScaffold(
      title: sectionTitle != null
          ? ''
          : (isPublicJourney ? 'Aveli Journey' : 'Alla kurser'),
      showHomeAction: false,
      logoSize: 0,
      maxContentWidth: 1200,
      contentPadding: const EdgeInsets.fromLTRB(16, 12, 16, 0),
      actions: const [TopNavActionButtons()],
      scrollViewKey: PageStorageKey<String>(
        sectionTitle != null
            ? 'journey-section-$initialSection'
            : isPublicJourney
            ? 'public-journey-scroll'
            : 'course-catalog-vertical-scroll',
      ),
      scrollPhysics: const AlwaysScrollableScrollPhysics(
        parent: ClampingScrollPhysics(),
      ),
      sliverBody: SliverSafeArea(
        top: false, // BrandHeader owns the top safe area.
        bottom: false,
        sliver: sectionTitle != null
            ? _FocusedJourneySection(
                section: initialSection!,
                title: sectionTitle,
                mediaRepository: mediaRepository,
              )
            : isPublicJourney
            ? _PublicJourneyFeed(mediaRepository: mediaRepository)
            : _CourseCatalogFeed(mediaRepository: mediaRepository),
      ),
    );
  }
}

class _FocusedJourneySection extends ConsumerWidget {
  const _FocusedJourneySection({
    required this.section,
    required this.title,
    required this.mediaRepository,
  });

  final String section;
  final String title;
  final MediaRepository mediaRepository;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final offers = section == 'offers';
    if (offers &&
        ref
            .watch(learnerReleaseUiPolicyProvider)
            .hideSpecialOfferAcquisitionSurfaces) {
      return _JourneyStatus(
        child: MenuSectionStatus(
          title: title,
          message:
              'Erbjudanden är inte tillgängliga i den här versionen av appen.',
        ),
      );
    }
    final provider = offers
        ? courseCatalogFeaturedPackagesProvider
        : discoveryFeedProvider(DiscoveryFeedSurface.aveliJourney);
    final feed = ref.watch(provider);
    final data = feed.valueOrNull;
    if (data == null) {
      return _JourneyStatus(
        child: MenuSectionStatus(
          title: title,
          message: feed.hasError ? 'Innehållet kunde inte hämtas.' : null,
          onRetry: feed.hasError ? () => ref.invalidate(provider) : null,
        ),
      );
    }

    final Widget content;
    if (offers) {
      final packages = data.items
          .whereType<DiscoverySpecialOfferItem>()
          .toList();
      content = packages.isEmpty
          ? MenuSectionStatus(
              title: title,
              message: 'Det finns inga aktuella erbjudanden.',
            )
          : _FocusedOffersSection(title: title, packages: packages);
    } else {
      final published = _coursesFromJourneyFeed(
        data,
      ).where((course) => course.slug.trim().isNotEmpty);
      if (section == 'intro') {
        final courses = published
            .where((course) => course.isIntroCourse)
            .toList();
        content = courses.isEmpty
            ? MenuSectionStatus(
                title: title,
                message: 'Det finns inga publicerade introkurser ännu.',
              )
            : _FocusedIntroSection(title: title, courses: courses);
      } else {
        final families = buildCourseJourneyFamilies(
          published,
        ).where((family) => family.progressionCourses.isNotEmpty).toList();
        content = families.isEmpty
            ? MenuSectionStatus(
                title: title,
                message: 'Det finns inga publicerade utbildningar ännu.',
              )
            : _ActJourneySection(
                families: families,
                mediaRepository: mediaRepository,
                heading: title,
                focused: true,
              );
      }
    }
    return SliverToBoxAdapter(
      child: Padding(
        padding: EdgeInsets.only(bottom: 24 + _journeyBottomInset(context)),
        child: content,
      ),
    );
  }
}

class _CourseCatalogFeed extends ConsumerWidget {
  const _CourseCatalogFeed({required this.mediaRepository});

  final MediaRepository mediaRepository;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final coursesAsync = ref.watch(coursesProvider);
    return coursesAsync.when(
      loading: () => const _JourneyStatus(
        child: Center(child: CircularProgressIndicator()),
      ),
      error: (error, _) => _JourneyStatus(child: _ErrorState(error: error)),
      data: (courses) =>
          _JourneyPage(courses: courses, mediaRepository: mediaRepository),
    );
  }
}

class _PublicJourneyFeed extends ConsumerWidget {
  const _PublicJourneyFeed({required this.mediaRepository});

  final MediaRepository mediaRepository;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final feedAsync = ref.watch(
      discoveryFeedProvider(DiscoveryFeedSurface.aveliJourney),
    );
    return feedAsync.when(
      loading: () => const _JourneyStatus(
        child: Center(child: CircularProgressIndicator()),
      ),
      error: (error, _) => _JourneyStatus(child: _ErrorState(error: error)),
      data: (feed) => _JourneyPage(
        courses: _coursesFromJourneyFeed(feed),
        mediaRepository: mediaRepository,
      ),
    );
  }
}

List<CourseSummary> _coursesFromJourneyFeed(DiscoveryFeed feed) {
  final seenCourseIds = <String>{};
  return feed.items
      .whereType<DiscoveryCourseItem>()
      .map((item) => item.course)
      .where((course) => seenCourseIds.add(course.id))
      .toList(growable: false);
}

class _JourneyPage extends ConsumerWidget {
  const _JourneyPage({required this.courses, required this.mediaRepository});

  final List<CourseSummary> courses;
  final MediaRepository mediaRepository;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final releasePolicy = ref.watch(learnerReleaseUiPolicyProvider);
    final resolvedFeaturedPackages =
        releasePolicy.hideSpecialOfferAcquisitionSurfaces
        ? const <DiscoverySpecialOfferItem>[]
        : _courseCatalogFeaturedPackages(ref);
    final published = courses
        .where((course) => course.slug.trim().isNotEmpty)
        .toList(growable: false);

    if (published.isEmpty) {
      final theme = Theme.of(context);
      return _JourneyStatus(
        child: Center(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Icon(
                Icons.menu_book_outlined,
                size: 56,
                color: theme.colorScheme.onSurface,
              ),
              const SizedBox(height: 12),
              Text(
                'Inga publicerade kurser ännu.',
                style: theme.textTheme.titleMedium?.copyWith(
                  fontWeight: FontWeight.w600,
                ),
                textAlign: TextAlign.center,
              ),
              const SizedBox(height: 8),
              Text(
                'Kom tillbaka snart så fyller vi på med mer.',
                style: theme.textTheme.bodyMedium,
                textAlign: TextAlign.center,
              ),
            ],
          ),
        ),
      );
    }

    final introCourses = published
        .where((course) => course.isIntroCourse)
        .toList(growable: false);
    final journeyFamilies = buildCourseJourneyFamilies(published);
    final progressionFamilies = journeyFamilies
        .where((family) => family.progressionCourses.isNotEmpty)
        .toList(growable: false);

    return SliverToBoxAdapter(
      child: LearnerRoomContainerGate(
        child: Padding(
          padding: EdgeInsets.fromLTRB(
            0,
            12,
            0,
            28 + _journeyBottomInset(context),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              if (!releasePolicy.hideCheckout &&
                  ref.watch(appConfigProvider).stripePurchaseInitiationEnabled &&
                  isAdventGiftCampaign(ref.watch(giftClockProvider)()))
                Align(
                  alignment: Alignment.centerLeft,
                  child: TextButton.icon(
                    onPressed: () => context.push(RoutePath.giftPackages),
                    icon: const Icon(Icons.card_giftcard),
                    label: const Text('Se alla decembers specialerbjudanden'),
                  ),
                ),
              _CatalogTopPlacementBand(
                introCourses: introCourses,
                featuredPackages: resolvedFeaturedPackages,
                mediaRepository: mediaRepository,
              ),
              const SizedBox(height: 22),
              _ActJourneySection(
                families: progressionFamilies,
                mediaRepository: mediaRepository,
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _JourneyStatus extends StatelessWidget {
  const _JourneyStatus({required this.child});

  final Widget child;

  @override
  Widget build(BuildContext context) {
    return SliverLayoutBuilder(
      builder: (context, constraints) => SliverToBoxAdapter(
        child: LearnerRoomContainerGate(
          child: ConstrainedBox(
            constraints: BoxConstraints(
              minHeight:
                  (constraints.viewportMainAxisExtent -
                          constraints.precedingScrollExtent)
                      .clamp(0, double.infinity),
            ),
            child: Padding(
              padding: EdgeInsets.only(bottom: _journeyBottomInset(context)),
              child: child,
            ),
          ),
        ),
      ),
    );
  }
}

double _journeyBottomInset(BuildContext context) =>
    16 + MediaQuery.paddingOf(context).bottom;

List<DiscoverySpecialOfferItem> _courseCatalogFeaturedPackages(WidgetRef ref) {
  final featuredPackagesAsync = ref.watch(
    courseCatalogFeaturedPackagesProvider,
  );
  return featuredPackagesAsync.valueOrNull?.items
          .whereType<DiscoverySpecialOfferItem>()
          .toList(growable: false) ??
      const <DiscoverySpecialOfferItem>[];
}

class _ErrorState extends StatelessWidget {
  const _ErrorState({required this.error});

  final Object? error;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final detailMessage = _courseCatalogErrorDetail(error);
    return Center(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(Icons.error_outline, size: 48, color: theme.colorScheme.error),
          const SizedBox(height: 12),
          Text(
            _courseCatalogErrorTitle(error),
            style: theme.textTheme.titleMedium?.copyWith(
              fontWeight: FontWeight.w600,
            ),
            textAlign: TextAlign.center,
          ),
          const SizedBox(height: 8),
          Text(
            detailMessage,
            style: theme.textTheme.bodySmall?.copyWith(
              fontWeight: FontWeight.w600,
            ),
            textAlign: TextAlign.center,
          ),
        ],
      ),
    );
  }
}

String _courseCatalogErrorTitle(Object? error) {
  if (error == null) {
    return 'Kunde inte hämta kurser just nu.';
  }
  final failure = error is AppFailure ? error : null;
  if (failure == null || failure.kind == AppFailureKind.unexpected) {
    return 'Kurslistan kunde inte visas just nu.';
  }
  return 'Kunde inte hämta kurser just nu.';
}

String _courseCatalogErrorDetail(Object? error) {
  if (error == null) {
    return 'Försök igen om en stund.';
  }
  final failure = AppFailure.from(error);
  switch (failure.kind) {
    case AppFailureKind.network:
    case AppFailureKind.timeout:
      return 'Kontrollera uppkopplingen och försök igen.';
    case AppFailureKind.unauthorized:
      return 'Logga in igen och försök en gång till.';
    case AppFailureKind.notFound:
    case AppFailureKind.server:
    case AppFailureKind.validation:
    case AppFailureKind.configuration:
    case AppFailureKind.unexpected:
      return 'Försök igen om en stund.';
  }
}

class _CatalogTopPlacementBand extends StatelessWidget {
  const _CatalogTopPlacementBand({
    required this.introCourses,
    required this.featuredPackages,
    required this.mediaRepository,
  });

  static const _wideBreakpoint = 900.0;
  static const _introFlex = 7;
  static const _packageFlex = 3;
  static const _widePlacementHeight = 344.0;

  final List<CourseSummary> introCourses;
  final List<DiscoverySpecialOfferItem> featuredPackages;
  final MediaRepository mediaRepository;

  @override
  Widget build(BuildContext context) {
    final hasIntro = introCourses.isNotEmpty;
    final hasPackages = featuredPackages.isNotEmpty;
    if (!hasIntro && !hasPackages) {
      return const SizedBox.shrink();
    }

    final introSection = hasIntro
        ? _ActIntroSection(
            courses: introCourses,
            mediaRepository: mediaRepository,
          )
        : const SizedBox.shrink();

    return LayoutBuilder(
      key: const ValueKey<String>('course-catalog-top-placement-band'),
      builder: (context, constraints) {
        final wide = constraints.maxWidth >= _wideBreakpoint;
        final packageSection = hasPackages
            ? _CourseCatalogFeaturedPackagesSection(
                packages: featuredPackages,
                showHeading: !wide,
              )
            : const SizedBox.shrink();
        if (wide && hasIntro && hasPackages) {
          final singlePackage = featuredPackages.length == 1;
          return SizedBox(
            height: singlePackage ? _widePlacementHeight : null,
            child: Row(
              crossAxisAlignment: singlePackage
                  ? CrossAxisAlignment.stretch
                  : CrossAxisAlignment.start,
              children: [
                Expanded(flex: _introFlex, child: introSection),
                const SizedBox(width: 18),
                Expanded(flex: _packageFlex, child: packageSection),
              ],
            ),
          );
        }

        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            if (hasIntro) introSection,
            if (hasIntro && hasPackages) const SizedBox(height: 18),
            if (hasPackages) packageSection,
          ],
        );
      },
    );
  }
}

class _CourseCatalogFeaturedPackagesSection extends StatelessWidget {
  const _CourseCatalogFeaturedPackagesSection({
    required this.packages,
    required this.showHeading,
  });

  final List<DiscoverySpecialOfferItem> packages;
  final bool showHeading;

  @override
  Widget build(BuildContext context) {
    if (packages.isEmpty) {
      return const SizedBox.shrink();
    }
    final theme = Theme.of(context);
    return LayoutBuilder(
      builder: (context, constraints) {
        final boundedHeight =
            constraints.hasBoundedHeight && constraints.maxHeight.isFinite
            ? constraints.maxHeight
            : null;
        if (!showHeading && packages.length == 1) {
          return SizedBox(
            key: const ValueKey<String>('course-catalog-featured-packages'),
            width: double.infinity,
            height: boundedHeight,
            child: _CourseCatalogFeaturedPackageCard(offer: packages.single),
          );
        }

        return Column(
          key: const ValueKey<String>('course-catalog-featured-packages'),
          crossAxisAlignment: CrossAxisAlignment.stretch,
          mainAxisSize: MainAxisSize.min,
          children: [
            if (showHeading) ...[
              SectionHeading(
                'Specialerbjudande',
                baseStyle: theme.textTheme.titleLarge,
                fontWeight: FontWeight.w800,
              ),
              const SizedBox(height: 10),
            ],
            for (var index = 0; index < packages.length; index += 1) ...[
              _CourseCatalogFeaturedPackageCard(offer: packages[index]),
              if (index != packages.length - 1) const SizedBox(height: 12),
            ],
          ],
        );
      },
    );
  }
}

class _CourseCatalogFeaturedPackageCard extends StatelessWidget {
  const _CourseCatalogFeaturedPackageCard({required this.offer});

  static const _boundedImageHeight = 156.0;
  static const _naturalImageHeight = 148.0;
  static const _bodyPadding = 12.0;
  static const _descriptionTextFontSize = 13.0;
  static const _descriptionTextHeight = 1.24;

  final DiscoverySpecialOfferItem offer;

  @override
  Widget build(BuildContext context) {
    final radius = BorderRadius.circular(18);
    final imageUrl = offer.image?.resolvedUrl.trim();
    final description =
        offer.educationFacts?.educationText ?? offer.packageDescription.trim();
    final formattedPrice = offer.formattedPrice?.trim();

    void openOffer() {
      openSpecialOfferFromCard(context, specialOfferId: offer.id);
    }

    return Material(
      key: ValueKey<String>('course-catalog-featured-package:${offer.id}'),
      color: Colors.transparent,
      borderRadius: radius,
      child: LayoutBuilder(
        builder: (context, constraints) {
          final tightHeight =
              constraints.hasBoundedHeight && constraints.maxHeight.isFinite;
          final imageHeight = tightHeight
              ? _boundedImageHeight
              : _naturalImageHeight;

          return InkWell(
            onTap: openOffer,
            borderRadius: radius,
            child: ClipRRect(
              borderRadius: radius,
              child: EffectsBackdropFilter(
                sigmaX: 18,
                sigmaY: 18,
                child: tightHeight
                    ? SizedBox.expand(
                        child: _CourseCatalogFeaturedPackageFrame(
                          radius: radius,
                          child: _CourseCatalogFeaturedPackageContent(
                            offerId: offer.id,
                            imageUrl: imageUrl,
                            imageHeight: imageHeight,
                            productTitle: offer.productTitle,
                            formattedPrice: formattedPrice,
                            description: description,
                            bounded: true,
                            ctaEnabled: offer.readiness.readyForDiscovery,
                            onOpen: openOffer,
                          ),
                        ),
                      )
                    : _CourseCatalogFeaturedPackageFrame(
                        radius: radius,
                        child: _CourseCatalogFeaturedPackageContent(
                          offerId: offer.id,
                          imageUrl: imageUrl,
                          imageHeight: imageHeight,
                          productTitle: offer.productTitle,
                          formattedPrice: formattedPrice,
                          description: description,
                          bounded: false,
                          ctaEnabled: offer.readiness.readyForDiscovery,
                          onOpen: openOffer,
                        ),
                      ),
              ),
            ),
          );
        },
      ),
    );
  }
}

class _CourseCatalogFeaturedPackageFrame extends StatelessWidget {
  const _CourseCatalogFeaturedPackageFrame({
    required this.radius,
    required this.child,
  });

  final BorderRadius radius;
  final Widget child;

  @override
  Widget build(BuildContext context) {
    return Stack(
      fit: StackFit.loose,
      children: [
        Positioned.fill(
          child: DecoratedBox(
            decoration: BoxDecoration(
              borderRadius: radius,
              gradient: LinearGradient(
                begin: Alignment.topLeft,
                end: Alignment.bottomRight,
                colors: [
                  kBrandTurquoise.withValues(alpha: 0.62),
                  kBrandLilac.withValues(alpha: 0.5),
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
        ),
        child,
        Positioned.fill(
          child: IgnorePointer(
            child: DecoratedBox(
              decoration: BoxDecoration(
                borderRadius: radius,
                border: Border.all(color: Colors.white.withValues(alpha: 0.18)),
              ),
            ),
          ),
        ),
      ],
    );
  }
}

class _CourseCatalogFeaturedPackageContent extends StatelessWidget {
  const _CourseCatalogFeaturedPackageContent({
    required this.offerId,
    required this.imageUrl,
    required this.imageHeight,
    required this.productTitle,
    required this.formattedPrice,
    required this.description,
    required this.bounded,
    required this.ctaEnabled,
    required this.onOpen,
  });

  final String offerId;
  final String? imageUrl;
  final double imageHeight;
  final String productTitle;
  final String? formattedPrice;
  final String description;
  final bool bounded;
  final bool ctaEnabled;
  final VoidCallback onOpen;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final body = Padding(
      padding: const EdgeInsets.all(
        _CourseCatalogFeaturedPackageCard._bodyPadding,
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: bounded ? MainAxisSize.max : MainAxisSize.min,
        children: [
          Text(
            productTitle,
            maxLines: 2,
            overflow: TextOverflow.ellipsis,
            style: theme.textTheme.titleMedium?.copyWith(
              color: DesignTokens.bodyTextColor,
              fontWeight: FontWeight.w900,
              height: 1.16,
            ),
          ),
          if (formattedPrice != null && formattedPrice!.isNotEmpty) ...[
            const SizedBox(height: 5),
            Text(
              formattedPrice!,
              key: ValueKey<String>(
                'course-catalog-featured-package-price:$offerId',
              ),
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: theme.textTheme.bodyMedium?.copyWith(
                color: DesignTokens.bodyTextColor.withValues(alpha: 0.76),
                fontWeight: FontWeight.w800,
              ),
            ),
          ],
          const SizedBox(height: 6),
          if (bounded)
            Expanded(
              child: Align(
                alignment: Alignment.topLeft,
                child: CourseDescriptionText(
                  description,
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  baseStyle: theme.textTheme.bodyMedium?.copyWith(
                    fontSize: _CourseCatalogFeaturedPackageCard
                        ._descriptionTextFontSize,
                    height: _CourseCatalogFeaturedPackageCard
                        ._descriptionTextHeight,
                  ),
                ),
              ),
            )
          else
            CourseDescriptionText(
              description,
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
              baseStyle: theme.textTheme.bodyMedium?.copyWith(
                fontSize:
                    _CourseCatalogFeaturedPackageCard._descriptionTextFontSize,
                height:
                    _CourseCatalogFeaturedPackageCard._descriptionTextHeight,
              ),
            ),
          const SizedBox(height: 10),
          SizedBox(
            width: double.infinity,
            child: GradientButton.icon(
              onPressed: ctaEnabled ? onOpen : null,
              gradient: kBrandPrimaryGradient,
              icon: const Icon(Icons.arrow_forward_rounded),
              label: const Text(
                'Visa erbjudandet',
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
              ),
            ),
          ),
        ],
      ),
    );

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: bounded ? MainAxisSize.max : MainAxisSize.min,
      children: [
        _CourseCatalogFeaturedPackageImage(
          offerId: offerId,
          imageUrl: imageUrl,
          height: imageHeight,
        ),
        if (bounded) Expanded(child: body) else body,
      ],
    );
  }
}

class _CourseCatalogFeaturedPackageImage extends StatelessWidget {
  const _CourseCatalogFeaturedPackageImage({
    required this.offerId,
    required this.imageUrl,
    required this.height,
  });

  final String offerId;
  final String? imageUrl;
  final double height;

  @override
  Widget build(BuildContext context) {
    return ClipRRect(
      key: ValueKey<String>(
        'course-catalog-featured-package-image-frame:$offerId',
      ),
      borderRadius: const BorderRadius.vertical(top: Radius.circular(18)),
      child: SizedBox(
        height: height,
        width: double.infinity,
        child: DecoratedBox(
          decoration: BoxDecoration(
            color: Colors.white.withValues(alpha: 0.14),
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
              final resolvedImageUrl = imageUrl?.trim();
              if (resolvedImageUrl == null || resolvedImageUrl.isEmpty) {
                return Icon(
                  Icons.auto_awesome_rounded,
                  color: Colors.white.withValues(alpha: 0.72),
                );
              }
              return Image.network(
                resolvedImageUrl,
                key: ValueKey<String>(
                  'course-catalog-featured-package-image:$offerId',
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
    );
  }
}

class _ActIntroSection extends StatelessWidget {
  const _ActIntroSection({
    required this.courses,
    required this.mediaRepository,
  });

  final List<CourseSummary> courses;
  final MediaRepository mediaRepository;

  @override
  Widget build(BuildContext context) {
    if (courses.isEmpty) {
      return const SizedBox.shrink();
    }
    final theme = Theme.of(context);
    return SizedBox(
      key: const ValueKey<String>('course-catalog-intro-section'),
      width: double.infinity,
      child: GlassCard(
        padding: const EdgeInsets.fromLTRB(16, 20, 16, 22),
        opacity: 0.1,
        sigmaX: 10,
        sigmaY: 10,
        borderColor: Colors.white.withValues(alpha: 0.16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            SectionHeading(
              'Börja här',
              baseStyle: theme.textTheme.titleLarge,
              fontWeight: FontWeight.w800,
            ),
            const SizedBox(height: 4),
            MetaText(
              'Känn efter i din egen takt',
              baseStyle: theme.textTheme.bodyMedium,
            ),
            const SizedBox(height: 16),
            LayoutBuilder(
              builder: (context, constraints) {
                const spacing = 10.0;
                final width = constraints.maxWidth;
                final visibleTileCount = width >= 720 ? 4 : 3;
                final tileWidth =
                    (width - (spacing * (visibleTileCount - 1))) /
                    visibleTileCount;

                return HorizontalScrollHint(
                  child: SizedBox(
                    height: _IntroMiniCourseCard.cardHeight,
                    child: ListView.separated(
                      key: const ValueKey('journey-intro-horizontal-scroll'),
                      primary: false,
                      scrollDirection: Axis.horizontal,
                      physics: const ClampingScrollPhysics(),
                      keyboardDismissBehavior:
                          ScrollViewKeyboardDismissBehavior.onDrag,
                      itemCount: courses.length,
                      separatorBuilder: (context, index) =>
                          const SizedBox(width: spacing),
                      itemBuilder: (context, index) => SizedBox(
                        width: tileWidth,
                        height: _IntroMiniCourseCard.cardHeight,
                        child: _IntroMiniCourseCard(
                          course: courses[index],
                          mediaRepository: mediaRepository,
                        ),
                      ),
                    ),
                  ),
                );
              },
            ),
          ],
        ),
      ),
    );
  }
}

class _ActJourneySection extends StatelessWidget {
  const _ActJourneySection({
    required this.families,
    required this.mediaRepository,
    this.heading = 'Din resa',
    this.focused = false,
  });

  final List<CourseJourneyFamily> families;
  final MediaRepository mediaRepository;
  final String heading;

  final bool focused;
  static const _familyRowGap = 16.0;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        if (focused)
          MenuSectionHeading(heading)
        else ...[
          SectionHeading(
            heading,
            baseStyle: theme.textTheme.headlineSmall,
            fontWeight: FontWeight.w800,
          ),
          const SizedBox(height: 10),
        ],
        if (families.isEmpty)
          Padding(
            padding: const EdgeInsets.only(top: 12, bottom: 10),
            child: Text(
              'Fler kurser kommer snart.',
              style: theme.textTheme.bodySmall?.copyWith(
                color: DesignTokens.bodyTextColor.withValues(alpha: 0.72),
                fontWeight: FontWeight.w600,
              ),
            ),
          )
        else
          Column(
            crossAxisAlignment: focused
                ? CrossAxisAlignment.stretch
                : CrossAxisAlignment.center,
            children: [
              for (var index = 0; index < families.length; index++) ...[
                _JourneyFamilyBand(
                  family: families[index],
                  mediaRepository: mediaRepository,
                  focused: focused,
                ),
                if (index != families.length - 1)
                  const SizedBox(height: _familyRowGap),
              ],
            ],
          ),
      ],
    );
  }
}

String _journeyFamilyTitle(CourseJourneyFamily family) {
  return family.family.name.trim();
}

String _journeyFamilySummary(CourseJourneyFamily family) {
  final progressionCourses = family.progressionCourses;
  if (progressionCourses.isEmpty) {
    return 'Den här familjen har ännu inga fortsättningskurser.';
  }
  final firstPosition = progressionCourses.first.groupPosition;
  final lastPosition = progressionCourses.last.groupPosition;
  final positionsLabel = firstPosition == lastPosition
      ? courseStageLabel(firstPosition)
      : 'Steg $firstPosition–$lastPosition';
  final familyName = family.family.name.trim();
  return '$positionsLabel i $familyName.';
}

class _JourneyFamilyBand extends StatelessWidget {
  const _JourneyFamilyBand({
    required this.family,
    required this.mediaRepository,
    this.focused = false,
  });

  final CourseJourneyFamily family;
  final MediaRepository mediaRepository;
  final bool focused;
  static const _slotGap = 12.0;
  static const _arrowWidth = 24.0;

  static const _twoCardRailWidth =
      _JourneyCourseCard.cardWidth * 2 + _slotGap * 2 + _arrowWidth;
  static const _stackedCardMaxWidth = 420.0;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final arrowColor = theme.colorScheme.onSurface.withValues(alpha: 0.55);

    return GlassCard(
      key: ValueKey('journey-family-row:${family.courseGroupId}'),
      opacity: 0.06,
      sigmaX: 10,
      sigmaY: 10,
      padding: const EdgeInsets.fromLTRB(14, 14, 14, 14),
      borderColor: Colors.white.withValues(alpha: 0.1),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            _journeyFamilyTitle(family),
            style: theme.textTheme.titleMedium?.copyWith(
              color: DesignTokens.bodyTextColor,
              fontWeight: FontWeight.w800,
            ),
          ),
          const SizedBox(height: 4),
          Text(
            _journeyFamilySummary(family),
            style: theme.textTheme.bodySmall?.copyWith(
              color: DesignTokens.bodyTextColor.withValues(alpha: 0.72),
              fontWeight: FontWeight.w600,
            ),
          ),
          const SizedBox(height: 12),
          if (focused)
            LayoutBuilder(
              builder: (context, constraints) =>
                  constraints.maxWidth < _twoCardRailWidth
                  ? _stackedSteps(arrowColor)
                  : SizedBox(width: double.infinity, child: _rail(arrowColor)),
            )
          else
            _rail(arrowColor),
        ],
      ),
    );
  }

  Widget _stackedSteps(Color arrowColor) {
    final progressionCourses = family.progressionCourses;
    return Column(
      key: ValueKey('journey-family-stacked:${family.courseGroupId}'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        for (var index = 0; index < progressionCourses.length; index++) ...[
          ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: _stackedCardMaxWidth),
            child: _JourneyCourseSlot(
              courseGroupId: family.courseGroupId,
              course: progressionCourses[index],
              mediaRepository: mediaRepository,
            ),
          ),
          if (index != progressionCourses.length - 1)
            ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: _stackedCardMaxWidth),
              child: SizedBox(
                height: _arrowWidth + _slotGap,
                child: Center(
                  child: Icon(Icons.arrow_downward_rounded, color: arrowColor),
                ),
              ),
            ),
        ],
      ],
    );
  }

  Widget _rail(Color arrowColor) {
    final progressionCourses = family.progressionCourses;
    return HorizontalScrollHint(
      child: SingleChildScrollView(
        key: ValueKey(
          'journey-family-horizontal-scroll:${family.courseGroupId}',
        ),
        primary: false,
        scrollDirection: Axis.horizontal,
        physics: const ClampingScrollPhysics(),
        clipBehavior: Clip.none,
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            for (var index = 0; index < progressionCourses.length; index++) ...[
              SizedBox(
                width: _JourneyCourseCard.cardWidth,
                child: _JourneyCourseSlot(
                  courseGroupId: family.courseGroupId,
                  course: progressionCourses[index],
                  mediaRepository: mediaRepository,
                ),
              ),
              if (index != progressionCourses.length - 1) ...[
                const SizedBox(width: _slotGap),
                SizedBox(
                  width: _arrowWidth,
                  child: Center(
                    child: Icon(Icons.arrow_forward_rounded, color: arrowColor),
                  ),
                ),
                const SizedBox(width: _slotGap),
              ],
            ],
          ],
        ),
      ),
    );
  }
}

class _JourneyCourseSlot extends StatelessWidget {
  const _JourneyCourseSlot({
    required this.courseGroupId,
    required this.course,
    required this.mediaRepository,
  });

  final String courseGroupId;
  final CourseSummary course;
  final MediaRepository mediaRepository;

  @override
  Widget build(BuildContext context) {
    return SizedBox(
      key: ValueKey(
        'journey-course-slot:$courseGroupId:position${course.groupPosition}',
      ),
      height: _JourneyCourseCard.cardHeight,
      child: _JourneyCourseCard(
        course: course,
        mediaRepository: mediaRepository,
      ),
    );
  }
}

class _IntroMiniCourseCard extends ConsumerWidget {
  const _IntroMiniCourseCard({
    required this.course,
    required this.mediaRepository,
  });

  static const cardHeight = 232.0;
  static const _imageHeight = 108.0;
  static const _bodyHeight = cardHeight - _imageHeight;
  static const _bodyHorizontalPadding = 10.0;
  static const _bodyVerticalPadding = 10.0;
  static const _titleSlotHeight = 18.0;
  static const _titleDescriptionGap = 4.0;
  static const _descriptionSlotHeight = 36.0;
  static const _descriptionBadgeGap = 8.0;
  static const _badgeSlotHeight = 30.0;
  static const _descriptionTextFontSize = 11.8;
  static const _descriptionTextHeight = 1.25;
  static const _bodyBottomReserveHeight =
      _bodyHeight -
      (_bodyVerticalPadding * 2) -
      _titleSlotHeight -
      _titleDescriptionGap -
      _descriptionSlotHeight -
      _descriptionBadgeGap -
      _badgeSlotHeight;

  final CourseSummary course;
  final MediaRepository mediaRepository;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final theme = Theme.of(context);
    final radius = BorderRadius.circular(16);
    final slug = course.slug.trim();
    final description = course.description?.trim() ?? '';
    final isOwned = ref.watch(
      ownedCourseIdsProvider.select((ids) => ids.contains(course.id)),
    );
    final courseCoverImageUrlFuture = Future<String?>.value(
      courseCoverResolvedUrl(course.cover),
    );

    final card = Material(
      color: Colors.transparent,
      borderRadius: radius,
      child: InkWell(
        onTap: slug.isEmpty ? null : () => openCourseOverview(context, slug),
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
                          top: Radius.circular(16),
                        ),
                        child: LayoutBuilder(
                          builder: (context, constraints) {
                            if (SafeMedia.enabled) {
                              SafeMedia.markThumbnails();
                            }
                            final cacheWidth = SafeMedia.cacheDimension(
                              context,
                              constraints.maxWidth,
                              max: 800,
                            );
                            final cacheHeight = SafeMedia.cacheDimension(
                              context,
                              constraints.maxHeight,
                              max: 800,
                            );
                            return DecoratedBox(
                              decoration: BoxDecoration(
                                color: Colors.white.withValues(alpha: 0.18),
                              ),
                              child: FutureBuilder<String?>(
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
                            );
                          },
                        ),
                      ),
                    ),
                    SizedBox(
                      height: _bodyHeight,
                      child: Padding(
                        padding: const EdgeInsets.fromLTRB(
                          _bodyHorizontalPadding,
                          _bodyVerticalPadding,
                          _bodyHorizontalPadding,
                          _bodyVerticalPadding,
                        ),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            SizedBox(
                              height: _titleSlotHeight,
                              child: Align(
                                alignment: Alignment.centerLeft,
                                child: Text(
                                  course.title,
                                  maxLines: 1,
                                  overflow: TextOverflow.ellipsis,
                                  style: theme.textTheme.bodyMedium?.copyWith(
                                    color: DesignTokens.bodyTextColor,
                                    fontWeight: FontWeight.w800,
                                    height: 1.18,
                                  ),
                                ),
                              ),
                            ),
                            const SizedBox(height: _titleDescriptionGap),
                            SizedBox(
                              height: _descriptionSlotHeight,
                              child: description.isEmpty
                                  ? const SizedBox.shrink()
                                  : CourseDescriptionText(
                                      description,
                                      maxLines: 2,
                                      overflow: TextOverflow.ellipsis,
                                      baseStyle: theme.textTheme.bodySmall
                                          ?.copyWith(
                                            fontSize: _descriptionTextFontSize,
                                            height: _descriptionTextHeight,
                                          ),
                                    ),
                            ),
                            const SizedBox(height: _descriptionBadgeGap),
                            const SizedBox(
                              height: _badgeSlotHeight,
                              child: Align(
                                alignment: Alignment.centerLeft,
                                child: CourseIntroBadge(label: 'Introduktion'),
                              ),
                            ),
                            const SizedBox(height: _bodyBottomReserveHeight),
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
      isOwned: isOwned,
      courseId: course.id,
      badgeSize: 18,
      child: card,
    );
  }
}

class _JourneyCourseCard extends ConsumerWidget {
  const _JourneyCourseCard({
    required this.course,
    required this.mediaRepository,
  });

  static const cardWidth = 320.0;
  static const cardHeight = 336.0;
  static const _imageHeight = 180.0;
  static const _bodyHeight = cardHeight - _imageHeight;
  static const _bodyHorizontalPadding = 14.0;
  static const _bodyVerticalPadding = 14.0;
  static const _stageSlotHeight = 18.0;
  static const _stageTitleGap = 6.0;
  static const _titleRowHeight = 46.0;
  static const _titleDescriptionGap = 4.0;
  static const _descriptionSlotHeight = 40.0;
  static const _descriptionTextFontSize = 13.0;
  static const _descriptionTextHeight = 1.25;
  static const _descriptionBottomReserveHeight =
      _bodyHeight -
      (_bodyVerticalPadding * 2) -
      _stageSlotHeight -
      _stageTitleGap -
      _titleRowHeight -
      _titleDescriptionGap -
      _descriptionSlotHeight;
  static const _controlSlotWidth = 92.0;
  static const _titleControlGap = 12.0;

  final CourseSummary course;
  final MediaRepository mediaRepository;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final theme = Theme.of(context);
    final releasePolicy = ref.watch(learnerReleaseUiPolicyProvider);
    final slug = course.slug.trim();
    final description = course.description?.trim() ?? '';
    final isIntroCourse = course.isIntroCourse;
    final courseCoverImageUrlFuture = Future<String?>.value(
      courseCoverResolvedUrl(course.cover),
    );

    final radius = BorderRadius.circular(18);
    final isOwned = ref.watch(
      ownedCourseIdsProvider.select((ids) => ids.contains(course.id)),
    );
    final priceLabel = isIntroCourse || releasePolicy.hidePrices || isOwned
        ? null
        : _coursePriceLabel(
            course,
            debugContext: slug.isEmpty ? 'CourseCatalogPage' : 'slug=$slug',
          );

    final card = Material(
      color: Colors.transparent,
      borderRadius: radius,
      child: InkWell(
        onTap: slug.isEmpty ? null : () => openCourseOverview(context, slug),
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
                            return DecoratedBox(
                              decoration: BoxDecoration(
                                color: Colors.white.withValues(alpha: 0.18),
                              ),
                              child: FutureBuilder<String?>(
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
                            );
                          },
                        ),
                      ),
                    ),
                    SizedBox(
                      height: _bodyHeight,
                      child: Padding(
                        padding: const EdgeInsets.fromLTRB(
                          _bodyHorizontalPadding,
                          _bodyVerticalPadding,
                          _bodyHorizontalPadding,
                          _bodyVerticalPadding,
                        ),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            SizedBox(
                              height: _stageSlotHeight,
                              child: Align(
                                alignment: Alignment.centerLeft,
                                child: Text(
                                  courseStageLabel(course.groupPosition),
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
                              child: Row(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Expanded(
                                    child: Text(
                                      course.title,
                                      maxLines: 2,
                                      overflow: TextOverflow.ellipsis,
                                      style: theme.textTheme.titleMedium
                                          ?.copyWith(
                                            color: DesignTokens.bodyTextColor,
                                            fontWeight: FontWeight.w800,
                                            height: 1.22,
                                          ),
                                    ),
                                  ),
                                  if (isIntroCourse) ...[
                                    const SizedBox(width: _titleControlGap),
                                    const SizedBox(
                                      width: _controlSlotWidth,
                                      child: Align(
                                        alignment: Alignment.topRight,
                                        child: CourseIntroBadge(
                                          label: 'Introduktion',
                                        ),
                                      ),
                                    ),
                                  ] else if (priceLabel != null) ...[
                                    const SizedBox(width: _titleControlGap),
                                    SizedBox(
                                      width: _controlSlotWidth,
                                      child: Text(
                                        priceLabel,
                                        maxLines: 1,
                                        overflow: TextOverflow.ellipsis,
                                        textAlign: TextAlign.right,
                                        style: theme.textTheme.bodySmall
                                            ?.copyWith(
                                              color: DesignTokens.bodyTextColor
                                                  .withValues(alpha: 0.72),
                                              fontWeight: FontWeight.w700,
                                            ),
                                      ),
                                    ),
                                  ],
                                ],
                              ),
                            ),
                            const SizedBox(height: _titleDescriptionGap),
                            SizedBox(
                              height: _descriptionSlotHeight,
                              child: description.isEmpty
                                  ? const SizedBox.shrink()
                                  : CourseDescriptionText(
                                      description,
                                      maxLines: 2,
                                      overflow: TextOverflow.ellipsis,
                                      baseStyle: theme.textTheme.bodyMedium
                                          ?.copyWith(
                                            fontSize: _descriptionTextFontSize,
                                            height: _descriptionTextHeight,
                                          ),
                                    ),
                            ),
                            const SizedBox(
                              height: _descriptionBottomReserveHeight,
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
      isOwned: isOwned,
      courseId: course.id,
      child: card,
    );
  }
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

class _FocusedIntroSection extends StatelessWidget {
  const _FocusedIntroSection({required this.title, required this.courses});

  final String title;
  final List<CourseSummary> courses;

  @override
  Widget build(BuildContext context) {
    return Column(
      key: const ValueKey<String>('course-catalog-intro-section'),
      crossAxisAlignment: CrossAxisAlignment.stretch,
      mainAxisSize: MainAxisSize.min,
      children: [
        MenuSectionHeading(title, subtitle: 'Känn efter i din egen takt'),
        MenuCardGrid(
          itemCount: courses.length,
          itemBuilder:
              (context, index, {required horizontal, required width}) =>
                  _FocusedIntroCard(
                    course: courses[index],
                    horizontal: horizontal,
                    width: width,
                  ),
        ),
      ],
    );
  }
}

class _FocusedIntroCard extends ConsumerWidget {
  const _FocusedIntroCard({
    required this.course,
    required this.horizontal,
    required this.width,
  });

  final CourseSummary course;
  final bool horizontal;
  final double width;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final slug = course.slug.trim();
    final isOwned = ref.watch(
      ownedCourseIdsProvider.select((ids) => ids.contains(course.id)),
    );
    return MenuCourseCard(
      key: ValueKey<String>('journey-intro-card:${course.id}'),
      courseId: course.id,
      title: course.title,
      description: course.description,
      coverUrl: courseCoverResolvedUrl(course.cover),
      isOwned: isOwned,
      horizontal: horizontal,
      width: width,
      onTap: slug.isEmpty ? null : () => openCourseOverview(context, slug),
    );
  }
}

class _FocusedOffersSection extends StatelessWidget {
  const _FocusedOffersSection({required this.title, required this.packages});

  final String title;
  final List<DiscoverySpecialOfferItem> packages;

  @override
  Widget build(BuildContext context) {
    return Column(
      key: const ValueKey<String>('course-catalog-featured-packages'),
      crossAxisAlignment: CrossAxisAlignment.stretch,
      mainAxisSize: MainAxisSize.min,
      children: [
        MenuSectionHeading(title),
        for (var index = 0; index < packages.length; index += 1) ...[
          if (index > 0) const SizedBox(height: 16),
          _FocusedOfferCard(offer: packages[index]),
        ],
      ],
    );
  }
}

class _FocusedOfferCard extends StatelessWidget {
  const _FocusedOfferCard({required this.offer});

  static const _wideBreakpoint = 720.0;
  static const _fallbackAspectRatio = 16 / 9;
  static const _widePadding = 16.0;
  static const _narrowPadding = 12.0;
  static const _wideGap = 24.0;
  static const _imageFlex = 5;
  static const _bodyFlex = 6;

  final DiscoverySpecialOfferItem offer;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final radius = BorderRadius.circular(18);
    final statedRatio = offer.image?.aspectRatio;
    final aspectRatio =
        statedRatio != null && statedRatio.isFinite && statedRatio > 0
        ? statedRatio
        : _fallbackAspectRatio;
    final description =
        offer.educationFacts?.educationText ?? offer.packageDescription.trim();
    final formattedPrice = offer.formattedPrice?.trim();

    void openOffer() {
      openSpecialOfferFromCard(context, specialOfferId: offer.id);
    }

    return Material(
      key: ValueKey<String>('course-catalog-featured-package:${offer.id}'),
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
            child: _CourseCatalogFeaturedPackageFrame(
              radius: radius,
              child: LayoutBuilder(
                builder: (context, constraints) {
                  final wide = constraints.maxWidth >= _wideBreakpoint;
                  final imageWidth = wide
                      ? (constraints.maxWidth - _widePadding * 2 - _wideGap) *
                            _imageFlex /
                            (_imageFlex + _bodyFlex)
                      : constraints.maxWidth - _narrowPadding * 2;
                  final image = ClipRRect(
                    key: ValueKey<String>(
                      'course-catalog-featured-package-image-frame:${offer.id}',
                    ),
                    borderRadius: BorderRadius.circular(12),
                    child: AspectRatio(
                      aspectRatio: aspectRatio,
                      child: _image(context, imageWidth),
                    ),
                  );
                  final button = GradientButton.icon(
                    onPressed: offer.readiness.readyForDiscovery
                        ? openOffer
                        : null,
                    gradient: kBrandPrimaryGradient,
                    icon: const Icon(Icons.arrow_forward_rounded),
                    label: const Text(
                      'Visa erbjudandet',
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                    ),
                  );
                  final body = Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Text(
                        offer.productTitle,
                        maxLines: 3,
                        overflow: TextOverflow.ellipsis,
                        style:
                            (wide
                                    ? theme.textTheme.headlineSmall
                                    : theme.textTheme.titleLarge)
                                ?.copyWith(
                                  color: DesignTokens.bodyTextColor,
                                  fontWeight: FontWeight.w800,
                                  height: 1.16,
                                ),
                      ),
                      if (formattedPrice != null &&
                          formattedPrice.isNotEmpty) ...[
                        const SizedBox(height: 6),
                        Text(
                          formattedPrice,
                          key: ValueKey<String>(
                            'course-catalog-featured-package-price:${offer.id}',
                          ),
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                          style: theme.textTheme.titleMedium?.copyWith(
                            color: DesignTokens.bodyTextColor.withValues(
                              alpha: 0.76,
                            ),
                            fontWeight: FontWeight.w800,
                          ),
                        ),
                      ],
                      if (description.isNotEmpty) ...[
                        const SizedBox(height: 10),
                        CourseDescriptionText(
                          description,
                          maxLines: 8,
                          overflow: TextOverflow.ellipsis,
                          baseStyle: theme.textTheme.bodyMedium?.copyWith(
                            height: 1.4,
                          ),
                        ),
                      ],
                      const SizedBox(height: 16),
                      if (wide)
                        button
                      else
                        SizedBox(width: double.infinity, child: button),
                    ],
                  );
                  if (wide) {
                    return Padding(
                      padding: const EdgeInsets.all(_widePadding),
                      child: Row(
                        crossAxisAlignment: CrossAxisAlignment.center,
                        children: [
                          Expanded(flex: _imageFlex, child: image),
                          const SizedBox(width: _wideGap),
                          Expanded(flex: _bodyFlex, child: body),
                        ],
                      ),
                    );
                  }
                  return Padding(
                    padding: const EdgeInsets.all(_narrowPadding),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      mainAxisSize: MainAxisSize.min,
                      children: [image, const SizedBox(height: 14), body],
                    ),
                  );
                },
              ),
            ),
          ),
        ),
      ),
    );
  }

  Widget _image(BuildContext context, double logicalWidth) {
    if (SafeMedia.enabled) {
      SafeMedia.markThumbnails();
    }
    final url = offer.image?.resolvedUrl.trim() ?? '';
    return DecoratedBox(
      decoration: BoxDecoration(color: Colors.white.withValues(alpha: 0.14)),
      child: url.isEmpty
          ? Icon(
              Icons.auto_awesome_rounded,
              color: Colors.white.withValues(alpha: 0.72),
            )
          : Image.network(
              url,
              key: ValueKey<String>(
                'course-catalog-featured-package-image:${offer.id}',
              ),
              fit: BoxFit.contain,
              filterQuality: SafeMedia.filterQuality(full: FilterQuality.high),
              cacheWidth: SafeMedia.cacheDimension(
                context,
                logicalWidth,
                max: 1200,
              ),
              gaplessPlayback: true,
              errorBuilder: (context, error, stackTrace) =>
                  const SizedBox.shrink(),
            ),
    );
  }
}
