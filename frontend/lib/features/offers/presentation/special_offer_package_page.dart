import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/core/bootstrap/safe_media.dart';
import 'package:aveli/core/routing/auth_redirect.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/acquisition/data/acquisition_repository.dart';
import 'package:aveli/features/discovery/application/discovery_providers.dart';
import 'package:aveli/features/discovery/data/discovery_repository.dart';
import 'package:aveli/features/gift_cards/data/gift_card_api.dart';
import 'package:aveli/features/gift_cards/presentation/gift_purchase_button.dart';
import 'package:aveli/features/offers/navigation/special_offer_navigation.dart';
import 'package:aveli/features/offers/presentation/special_offer_price_breakdown.dart';
import 'package:aveli/features/offers/presentation/special_offer_value_summary.dart';
import 'package:aveli/features/offers/presentation/special_offer_video_hero.dart';
import 'package:aveli/shared/theme/design_tokens.dart';
import 'package:aveli/shared/theme/ui_consts.dart';
import 'package:aveli/shared/utils/snack.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/shared/widgets/glass_card.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';
import 'package:aveli/shared/widgets/payment_method_marks.dart';
import 'package:aveli/widgets/app_logo.dart';
import 'package:aveli/widgets/base_page.dart';

const double _packageCtaButtonMaxWidth = 360;

class SpecialOfferPackagePage extends ConsumerWidget {
  const SpecialOfferPackagePage({
    super.key,
    required this.specialOfferId,
    this.authorityContext,
    this.returnedOrderId,
  });

  final String specialOfferId;
  final SpecialOfferAuthorityContext? authorityContext;
  final String? returnedOrderId;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final asyncView = ref.watch(
      specialOfferPackageViewProvider(specialOfferId),
    );
    return asyncView.when(
      loading: () => const AppScaffold(
        title: '',
        logoSize: 0,
        body: Center(child: CircularProgressIndicator()),
      ),
      error: (error, _) => AppScaffold(
        title: '',
        logoSize: 0,
        body: Center(
          child: Padding(
            padding: const EdgeInsets.all(24),
            child: Text(
              _packageLoadErrorMessage(error),
              textAlign: TextAlign.center,
            ),
          ),
        ),
      ),
      data: (view) => _SpecialOfferPackageContent(
        key: ValueKey((view.item.id, authorityContext)),
        view: view,
        authorityContext: authorityContext,
        returnedOrderId: returnedOrderId,
      ),
    );
  }

  @override
  void debugFillProperties(DiagnosticPropertiesBuilder properties) {
    super.debugFillProperties(properties);
    properties.add(StringProperty('specialOfferId', specialOfferId));
    properties.add(
      DiagnosticsProperty<SpecialOfferAuthorityContext>(
        'authorityContext',
        authorityContext,
        defaultValue: null,
      ),
    );
  }
}

class _SpecialOfferPackageContent extends ConsumerStatefulWidget {
  const _SpecialOfferPackageContent({
    super.key,
    required this.view,
    required this.authorityContext,
    this.returnedOrderId,
  });

  final SpecialOfferPackageView view;
  final SpecialOfferAuthorityContext? authorityContext;
  final String? returnedOrderId;

  @override
  ConsumerState<_SpecialOfferPackageContent> createState() =>
      _SpecialOfferPackageContentState();
}

class _SpecialOfferPackageContentState
    extends ConsumerState<_SpecialOfferPackageContent> {
  bool _checkoutInFlight = false;

  Future<void> _startCta() async {
    final offer = widget.view.item;
    if (_checkoutInFlight || !offer.cta.enabled) return;
    if (_isAcquisitionCheckoutCta(offer.cta)) {
      await _startAcquisitionCheckout(offer);
      return;
    }
    final actionType = _actionString(offer.cta.action, 'type');
    if (offer.cta.type == 'continue_package' ||
        actionType == 'continue_package') {
      final destination = _safeInternalPath(
        _actionString(offer.cta.action, 'destination_path'),
      );
      if (destination != null) {
        context.go(destination);
      }
    }
  }

  Future<void> _startAcquisitionCheckout(
    DiscoverySpecialOfferItem offer,
  ) async {
    final authorityContext = widget.authorityContext;
    if (authorityContext != null &&
        authorityContext.specialOfferId != offer.id) {
      showSnack(context, 'Erbjudandet kunde inte verifieras.');
      return;
    }
    final config = ref.read(appConfigProvider);
    if (config.isIosOrientedRuntime) {
      showSnack(context, 'Paketköp hanteras inte i iOS-appen.');
      return;
    }
    if (!config.purchasesEnabled) {
      showSnack(context, 'Betalningar är inte tillgängliga i betaversionen.');
      return;
    }
    setState(() => _checkoutInFlight = true);
    try {
      final uri = _currentUri();
      final publicOfferPath = Uri(path: uri.path).toString();
      final destinationPath =
          _safeInternalPath(
            _actionString(offer.cta.action, 'destination_path'),
          ) ??
          publicOfferPath;
      final launch = await ref
          .read(acquisitionRepositoryProvider)
          .createIntent(
            offerId: offer.id,
            packageId: _actionString(offer.cta.action, 'package_id'),
            offerLinkToken: uri.queryParameters['offer_link'],
            originatingPath: publicOfferPath,
            destinationPath: destinationPath,
          );
      if (!mounted || ModalRoute.isCurrentOf(context) != true) return;
      final checkoutPath = Uri(
        path: RoutePath.checkoutSpecialOfferAcquisition,
        queryParameters: {
          'special_offer_id': offer.id,
          'acquisition_intent_id': launch.id,
          'acquisition_intent_token': launch.token,
          if (offer.priceQuote != null)
            'expected_quote_id': offer.priceQuote!.quoteId,
          if (authorityContext != null) ...authorityContext.toBackendPayload(),
        },
      ).toString();
      final authState = ref.read(authControllerProvider);
      if (authState.hasStoredToken) {
        context.go(checkoutPath);
        return;
      }
      context.goNamed(
        AppRoute.signup,
        queryParameters: authRedirectParameters(checkoutPath),
      );
    } catch (error, stackTrace) {
      if (!mounted || ModalRoute.isCurrentOf(context) != true) return;
      final failure = AppFailure.from(error, stackTrace);
      showSnack(context, failure.message);
    } finally {
      if (mounted) {
        setState(() => _checkoutInFlight = false);
      }
    }
  }

  Uri _currentUri() {
    try {
      return GoRouterState.of(context).uri;
    } catch (_) {
      return Uri(path: RoutePath.specialOfferWithId(widget.view.item.id));
    }
  }

  @override
  Widget build(BuildContext context) {
    final view = widget.view;
    final offer = view.item;
    final quote = offer.priceQuote;
    final priceText = quote?.allCoursesOwned == true
        ? null
        : _normalizedPackagePrice(
            quote?.formattedPayablePrice ?? offer.formattedPrice,
          );
    final screenWidth = MediaQuery.sizeOf(context).width;
    final terminalLogoSize = math.min(
      screenWidth >= 900 ? 160.0 : 140.0,
      math.max(96.0, (screenWidth - 64) / 2.4),
    );
    return AppScaffold(
      key: const ValueKey<String>('special-offer-package-page'),
      title: offer.productTitle,
      logoSize: 0,
      maxContentWidth: 1120,
      contentPadding: const EdgeInsets.fromLTRB(16, 12, 16, 0),
      body: ListView(
        padding: const EdgeInsets.fromLTRB(16, 18, 16, 0),
        children: [
          if (widget.returnedOrderId != null) ...[
            const Text(
              'Du har kommit tillbaka från kassan. Kontrollera köpstatus innan du försöker igen.',
            ),
            TextButton(
              onPressed: () => context.go(
                Uri(
                  path: '/checkout/return',
                  queryParameters: {
                    'special_offer_order_id': widget.returnedOrderId!,
                  },
                ).toString(),
              ),
              child: const Text('Kontrollera mitt köp'),
            ),
          ],
          _PackageHero(offer: offer),
          const SizedBox(height: 16),
          _ReferenceImageStrip(courses: offer.includedCourses),
          const SizedBox(height: 16),
          _PackageSummaryCard(
            view: view,
            priceText: priceText,
            purchaseButton: _PackageCtaPanel(
              offer: offer,
              priceText: priceText,
              onPressed: _startCta,
              checkoutInFlight: _checkoutInFlight,
              compact: true,
              giftPreview: view,
            ),
          ),
          const SizedBox(height: 16),
          _IncludedCoursesSection(
            courses: offer.includedCourses,
            structureCourses: view.courses,
            structureVisibility: view.structureVisibility,
          ),
          const SizedBox(height: 16),
          _PackageCtaPanel(
            offer: offer,
            priceText: priceText,
            onPressed: _startCta,
            checkoutInFlight: _checkoutInFlight,
          ),
          Padding(
            key: const ValueKey<String>('special-offer-terminal-logo'),
            padding: const EdgeInsets.only(top: 20),
            child: Center(
              child: AppLogo(size: terminalLogoSize, applyTopSafeArea: false),
            ),
          ),
          const Column(
            key: ValueKey<String>('special-offer-legal-footer'),
            mainAxisSize: MainAxisSize.min,
            children: [
              LegalLinks(includeBottomSafePadding: false),
              CookieSettingsLink(),
            ],
          ),
          SizedBox(
            key: const ValueKey<String>(
              'special-offer-bottom-safe-area-spacer',
            ),
            height: math.max(16.0, MediaQuery.paddingOf(context).bottom),
          ),
        ],
      ),
    );
  }
}

String? _normalizedPackagePrice(String? value) {
  final normalized = value?.trim();
  if (normalized == null || normalized.isEmpty) return null;
  return normalized;
}

String? _formatPackageDuration(int? totalDurationSeconds) {
  if (totalDurationSeconds == null || totalDurationSeconds <= 0) return null;
  final minutes = (totalDurationSeconds / 60).ceil();
  if (minutes < 60) return 'ca $minutes min';
  final hours = minutes ~/ 60;
  final remainingMinutes = minutes % 60;
  if (remainingMinutes == 0) return 'ca $hours tim';
  return 'ca $hours tim $remainingMinutes min';
}

class _PackageHero extends StatelessWidget {
  const _PackageHero({required this.offer});

  final DiscoverySpecialOfferItem offer;

  @override
  Widget build(BuildContext context) {
    final imageUrl = offer.image?.resolvedUrl.trim();
    final liveFacts =
        offer.valueSummary != null &&
        offer.image?.compositorVersion == 'landscape_luxury_hybrid_v1' &&
        offer.image?.outputWidth == 1600 &&
        offer.image?.outputHeight == 1000;
    const artworkHeightFraction = 912 / 1000;
    return ClipRRect(
      key: const ValueKey<String>('special-offer-package-hero'),
      borderRadius: BorderRadius.circular(26),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          AspectRatio(
            key: const ValueKey('special-offer-hero-artwork'),
            aspectRatio: liveFacts ? 1.6 / artworkHeightFraction : 1.6,
            child: _withOfferVideo(offer, Stack(
              fit: StackFit.expand,
              children: [
                DecoratedBox(
                  decoration: BoxDecoration(
                    gradient: LinearGradient(
                      begin: Alignment.topLeft,
                      end: Alignment.bottomRight,
                      colors: [
                        const Color(0xFF142536),
                        const Color(0xFF6F5578).withValues(alpha: 0.86),
                      ],
                    ),
                  ),
                ),
                if (imageUrl != null && imageUrl.isNotEmpty)
                  LayoutBuilder(
                    builder: (context, constraints) {
                      final cacheWidth = SafeMedia.cacheDimension(
                        context,
                        constraints.maxWidth,
                        max: 1600,
                      );
                      final cacheHeight = SafeMedia.cacheDimension(
                        context,
                        liveFacts
                            ? constraints.maxWidth / 1.6
                            : constraints.maxHeight,
                        max: 1000,
                      );
                      final image = Image.network(
                        imageUrl,
                        key: const ValueKey<String>(
                          'special-offer-package-hero-image',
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
                      if (!liveFacts) return image;
                      final fullHeight = constraints.maxWidth / 1.6;
                      return ClipRect(
                        key: const ValueKey('special-offer-legacy-facts-crop'),
                        child: OverflowBox(
                          alignment: Alignment.topCenter,
                          minHeight: fullHeight,
                          maxHeight: fullHeight,
                          child: image,
                        ),
                      );
                    },
                  ),
              ],
            )),
          ),
          if (liveFacts)
            ColoredBox(
              key: const ValueKey('special-offer-live-image-facts'),
              color: const Color(0xFFFFF9EA),
              child: Padding(
                padding: const EdgeInsets.symmetric(
                  horizontal: 20,
                  vertical: 12,
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      offer.educationFacts?.educationText ??
                          offer.valueSummary!.packagePriceText,
                      style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                        color: const Color(0xFF332214),
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                    if (offer.valueSummary!.savingText case final saving?) ...[
                      const SizedBox(height: 4),
                      Text(
                        saving,
                        style: Theme.of(context).textTheme.bodyMedium?.copyWith(
                          color: const Color(0xFF332214),
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                    ],
                  ],
                ),
              ),
            ),
        ],
      ),
    );
  }
}

class _ReferenceImageStrip extends StatelessWidget {
  const _ReferenceImageStrip({required this.courses});

  final List<DiscoveryIncludedCoursePreview> courses;

  @override
  Widget build(BuildContext context) {
    final visible = courses.take(3).toList(growable: false);
    if (visible.isEmpty) return const SizedBox.shrink();
    return SizedBox(
      key: const ValueKey<String>('special-offer-reference-strip'),
      height: 128,
      child: Row(
        children: [
          for (var index = 0; index < visible.length; index += 1) ...[
            if (index > 0) const SizedBox(width: 10),
            Expanded(
              child: _ReferenceImageTile(course: visible[index], index: index),
            ),
          ],
        ],
      ),
    );
  }
}

class _ReferenceImageTile extends StatelessWidget {
  const _ReferenceImageTile({required this.course, required this.index});

  final DiscoveryIncludedCoursePreview course;
  final int index;

  @override
  Widget build(BuildContext context) {
    final imageUrl = course.cover?.resolvedUrl?.trim();
    return ClipRRect(
      key: ValueKey<String>('special-offer-reference-image-$index'),
      borderRadius: BorderRadius.circular(18),
      child: Stack(
        fit: StackFit.expand,
        children: [
          ColoredBox(color: Colors.white.withValues(alpha: 0.22)),
          if (imageUrl != null && imageUrl.isNotEmpty)
            Image.network(
              imageUrl,
              fit: BoxFit.cover,
              errorBuilder: (context, error, stackTrace) =>
                  const SizedBox.shrink(),
            ),
          DecoratedBox(
            decoration: BoxDecoration(
              gradient: LinearGradient(
                begin: Alignment.topCenter,
                end: Alignment.bottomCenter,
                colors: [
                  Colors.transparent,
                  const Color(0xFF111827).withValues(alpha: 0.58),
                ],
              ),
            ),
          ),
          Positioned(
            left: 10,
            right: 10,
            bottom: 10,
            child: Text(
              course.title,
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
              style: Theme.of(context).textTheme.labelMedium
                  ?.copyWith(color: Colors.white, fontWeight: FontWeight.w800),
            ),
          ),
        ],
      ),
    );
  }
}

class _PackageSummaryCard extends StatelessWidget {
  const _PackageSummaryCard({
    required this.view,
    required this.priceText,
    required this.purchaseButton,
  });

  final SpecialOfferPackageView view;
  final String? priceText;
  final Widget purchaseButton;

  @override
  Widget build(BuildContext context) {
    final offer = view.item;
    final theme = Theme.of(context);
    final teacher = offer.teacher;
    final teacherName = teacher?.displayName?.trim();
    final teacherBio = teacher?.shortBio?.trim();
    final teacherImageUrl = teacher?.profileImageUrl?.trim();
    final teacherProfilePath = teacher?.profilePath?.trim();
    final durationLabel = _formatPackageDuration(view.totalDurationSeconds);
    return GlassCard(
      padding: const EdgeInsets.all(20),
      opacity: 0.18,
      borderRadius: BorderRadius.circular(24),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            offer.productTitle,
            style: theme.textTheme.headlineSmall?.copyWith(
              fontWeight: FontWeight.w900,
            ),
          ),
          if (teacherName != null && teacherName.isNotEmpty) ...[
            const SizedBox(height: 12),
            _OfferTeacherTrustRow(
              name: teacherName,
              bio: teacherBio,
              imageUrl: teacherImageUrl,
              profilePath: teacherProfilePath,
            ),
          ],
          if (priceText != null) ...[
            const SizedBox(height: 8),
            if (offer.valueSummary != null)
              SpecialOfferValueSummary(summary: offer.valueSummary!)
            else
              Text(
                priceText!,
                key: const ValueKey<String>(
                  'special-offer-package-summary-price',
                ),
                style: theme.textTheme.titleLarge?.copyWith(
                  color: DesignTokens.bodyTextColor,
                  fontWeight: FontWeight.w900,
                ),
              ),
          ],
          const SizedBox(height: 12),
          if (priceText != null &&
              offer.valueSummary == null &&
              offer.priceComparisonText != null) ...[
            Text(offer.priceComparisonText!, style: theme.textTheme.bodyMedium),
            const SizedBox(height: 12),
          ],
          if (priceText != null &&
              offer.valueSummary != null &&
              offer.priceQuote != null &&
              offer.priceQuote!.payableAmountCents !=
                  offer.priceQuote!.packageAmountCents) ...[
            SpecialOfferPriceBreakdown(quote: offer.priceQuote!),
            const SizedBox(height: 12),
          ],
          purchaseButton,
          if (offer.educationFacts != null) ...[
            const SizedBox(height: 12),
            Text(
              offer.educationFacts!.educationText,
              key: const ValueKey('education-membership-terms'),
              style: theme.textTheme.titleMedium,
            ),
            const SizedBox(height: 8),
            Text(offer.educationFacts!.existingMemberText),
            Text(offer.educationFacts!.newMemberText),
          ],
          const SizedBox(height: 12),
          Text(offer.packageDescription, style: theme.textTheme.bodyLarge),
          const SizedBox(height: 14),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              _PackageMetricChip(
                icon: Icons.layers_rounded,
                label: '${offer.includedCourseCount} kurser',
              ),
              _PackageMetricChip(
                icon: Icons.menu_book_rounded,
                label: '${view.includedLessonCount} lektioner',
              ),
              _PackageMetricChip(
                icon: Icons.edit_note_rounded,
                label: '${view.includedExerciseCount} övningar',
              ),
              if (durationLabel != null)
                _PackageMetricChip(
                  icon: Icons.schedule_rounded,
                  label: durationLabel,
                ),
              _PackageMetricChip(
                icon: Icons.verified_rounded,
                label: view.item.readiness.readyForDiscovery
                    ? 'Aktuell'
                    : 'Ej aktuell',
              ),
            ],
          ),
        ],
      ),
    );
  }
}

class _OfferTeacherTrustRow extends StatelessWidget {
  const _OfferTeacherTrustRow({
    required this.name,
    required this.bio,
    required this.imageUrl,
    required this.profilePath,
  });

  final String name;
  final String? bio;
  final String? imageUrl;
  final String? profilePath;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final normalizedImage = imageUrl?.trim();
    final normalizedProfilePath = profilePath?.trim();
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        ClipOval(
          child: SizedBox.square(
            dimension: 46,
            child: normalizedImage == null || normalizedImage.isEmpty
                ? const ColoredBox(
                    color: Color(0x3323C7DD),
                    child: Icon(Icons.person_rounded),
                  )
                : Image.network(
                    normalizedImage,
                    fit: BoxFit.cover,
                    errorBuilder: (context, error, stackTrace) =>
                        const ColoredBox(
                          color: Color(0x3323C7DD),
                          child: Icon(Icons.person_rounded),
                        ),
                  ),
          ),
        ),
        const SizedBox(width: 10),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                name,
                style: theme.textTheme.titleSmall?.copyWith(
                  color: DesignTokens.infoAccentTextColor,
                  fontWeight: FontWeight.w900,
                ),
              ),
              if (bio != null && bio!.isNotEmpty) ...[
                const SizedBox(height: 3),
                Text(
                  bio!,
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  style: theme.textTheme.bodySmall,
                ),
              ],
              if (normalizedProfilePath != null &&
                  normalizedProfilePath.isNotEmpty) ...[
                const SizedBox(height: 6),
                TextButton.icon(
                  onPressed: () => context.push(normalizedProfilePath),
                  icon: const Icon(Icons.person_search_rounded, size: 17),
                  label: const Text('Visa lärarprofil'),
                  style: TextButton.styleFrom(
                    padding: EdgeInsets.zero,
                    minimumSize: const Size(0, 36),
                    tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                  ),
                ),
              ],
            ],
          ),
        ),
      ],
    );
  }
}

class _PackageMetricChip extends StatelessWidget {
  const _PackageMetricChip({required this.icon, required this.label});

  final IconData icon;
  final String label;

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    return DecoratedBox(
      decoration: BoxDecoration(
        color: cs.surfaceContainerHighest.withValues(alpha: 0.48),
        borderRadius: BorderRadius.circular(999),
        border: Border.all(color: cs.outlineVariant.withValues(alpha: 0.5)),
      ),
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 7),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(icon, size: 16, color: cs.primary),
            const SizedBox(width: 6),
            Text(
              label,
              style: Theme.of(context).textTheme.labelMedium
                  ?.copyWith(fontWeight: FontWeight.w800),
            ),
          ],
        ),
      ),
    );
  }
}

class _IncludedCoursesSection extends StatelessWidget {
  const _IncludedCoursesSection({
    required this.courses,
    required this.structureCourses,
    required this.structureVisibility,
  });

  final List<DiscoveryIncludedCoursePreview> courses;
  final List<SpecialOfferPackageStructureCourse> structureCourses;
  final SpecialOfferPackageStructureVisibility structureVisibility;

  @override
  Widget build(BuildContext context) {
    return Column(
      key: const ValueKey<String>('special-offer-included-courses'),
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          'Ingår i paketet',
          style: Theme.of(context).textTheme.titleLarge
              ?.copyWith(fontWeight: FontWeight.w900),
        ),
        const SizedBox(height: 10),
        for (var index = 0; index < courses.length; index += 1) ...[
          if (index > 0) const SizedBox(height: 10),
          _IncludedCourseCard(
            course: courses[index],
            structureCourse: _structureCourseFor(index),
            structureVisibility: structureVisibility,
            index: index,
          ),
        ],
      ],
    );
  }

  SpecialOfferPackageStructureCourse? _structureCourseFor(int index) {
    final expectedPosition = courses[index].position;
    for (final structureCourse in structureCourses) {
      if (structureCourse.coursePosition == expectedPosition) {
        return structureCourse;
      }
    }
    if (index < structureCourses.length) {
      return structureCourses[index];
    }
    return null;
  }
}

class _IncludedCourseCard extends StatelessWidget {
  const _IncludedCourseCard({
    required this.course,
    required this.structureCourse,
    required this.structureVisibility,
    required this.index,
  });

  final DiscoveryIncludedCoursePreview course;
  final SpecialOfferPackageStructureCourse? structureCourse;
  final SpecialOfferPackageStructureVisibility structureVisibility;
  final int index;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final cs = theme.colorScheme;
    final description = course.description.trim();
    final structure = structureCourse;
    return DecoratedBox(
      key: ValueKey<String>('special-offer-course-card-$index'),
      decoration: BoxDecoration(
        color: cs.surfaceContainerHighest.withValues(alpha: 0.36),
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: cs.outlineVariant.withValues(alpha: 0.48)),
      ),
      child: Padding(
        padding: const EdgeInsets.all(12),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            _IncludedCourseImage(course: course),
            const SizedBox(width: 12),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    course.title,
                    style: theme.textTheme.titleMedium?.copyWith(
                      fontWeight: FontWeight.w900,
                    ),
                  ),
                  if (description.isNotEmpty) ...[
                    const SizedBox(height: 5),
                    Text(
                      description,
                      maxLines: 3,
                      overflow: TextOverflow.ellipsis,
                      style: theme.textTheme.bodyMedium,
                    ),
                  ],
                  const SizedBox(height: 10),
                  Wrap(
                    spacing: 8,
                    runSpacing: 8,
                    children: [
                      _PackageMetricChip(
                        icon: Icons.menu_book_rounded,
                        label: '${course.lessonCount} lektioner',
                      ),
                      _PackageMetricChip(
                        icon: Icons.edit_note_rounded,
                        label: '${course.exerciseCount} övningar',
                      ),
                    ],
                  ),
                  if (structure != null && structure.lessons.isNotEmpty) ...[
                    const SizedBox(height: 12),
                    _PackageCourseStructure(
                      structureVisibility: structureVisibility,
                      course: structure,
                      index: index,
                    ),
                  ],
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _PackageCourseStructure extends StatelessWidget {
  const _PackageCourseStructure({
    required this.structureVisibility,
    required this.course,
    required this.index,
  });

  final SpecialOfferPackageStructureVisibility structureVisibility;
  final SpecialOfferPackageStructureCourse course;
  final int index;

  @override
  Widget build(BuildContext context) {
    switch (structureVisibility) {
      case SpecialOfferPackageStructureVisibility.publicGeneric:
      case SpecialOfferPackageStructureVisibility.publicNamed:
      case SpecialOfferPackageStructureVisibility.memberNamed:
        return Column(
          key: ValueKey<String>('special-offer-course-structure-$index'),
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            for (
              var lessonIndex = 0;
              lessonIndex < course.lessons.length;
              lessonIndex += 1
            )
              _PackageLessonStructureBlock(
                lesson: course.lessons[lessonIndex],
                courseTitle: course.courseTitle,
                courseIndex: index,
                lessonIndex: lessonIndex,
              ),
          ],
        );
    }
  }
}

class _PackageLessonStructureBlock extends StatelessWidget {
  const _PackageLessonStructureBlock({
    required this.lesson,
    required this.courseTitle,
    required this.courseIndex,
    required this.lessonIndex,
  });

  final SpecialOfferPackageStructureLesson lesson;
  final String courseTitle;
  final int courseIndex;
  final int lessonIndex;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final cs = theme.colorScheme;
    final displayPosition = lesson.position > 0
        ? lesson.position
        : lessonIndex + 1;
    return Padding(
      padding: EdgeInsets.only(top: lessonIndex == 0 ? 0 : 6),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            key: ValueKey<String>(
              'special-offer-lesson-row-$courseIndex-$lessonIndex',
            ),
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.center,
            children: [
              CircleAvatar(
                key: ValueKey<String>(
                  'special-offer-lesson-position-badge-$courseIndex-$lessonIndex',
                ),
                radius: 14,
                backgroundColor: cs.surfaceContainerHighest,
                foregroundColor: cs.onSurface,
                child: Text(
                  '$displayPosition',
                  style: theme.textTheme.labelSmall,
                ),
              ),
              const SizedBox(width: 8),
              Flexible(
                child: InkWell(
                  borderRadius: BorderRadius.circular(12),
                  onTap: () => showDialog<void>(
                    context: context,
                    barrierColor: Colors.black.withValues(alpha: 0.2),
                    builder: (dialogContext) => Dialog(
                      key: ValueKey<String>(
                        'special-offer-lesson-preview-$courseIndex-$lessonIndex',
                      ),
                      backgroundColor: Colors.transparent,
                      surfaceTintColor: Colors.transparent,
                      elevation: 0,
                      insetPadding: const EdgeInsets.all(24),
                      child: ConstrainedBox(
                        constraints: const BoxConstraints(maxWidth: 720),
                        child: GlassCard(
                          padding: const EdgeInsets.all(24),
                          opacity: 0.68,
                          sigmaX: 16,
                          sigmaY: 16,
                          borderRadius: BorderRadius.circular(28),
                          borderColor: Colors.white.withValues(alpha: 0.45),
                          child: Column(
                            mainAxisSize: MainAxisSize.min,
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Semantics(
                                namesRoute: true,
                                child: Text(
                                  lesson.label,
                                  style: theme.textTheme.titleLarge,
                                ),
                              ),
                              const SizedBox(height: 16),
                              Flexible(
                                child: SingleChildScrollView(
                                  child: Column(
                                    mainAxisSize: MainAxisSize.min,
                                    crossAxisAlignment:
                                        CrossAxisAlignment.start,
                                    children: [
                                      Text('Kurs: $courseTitle'),
                                      if (lesson.previewDescription
                                              ?.trim()
                                              .isNotEmpty ??
                                          false) ...[
                                        const SizedBox(height: 12),
                                        const Text('Om lektionen'),
                                        const SizedBox(height: 4),
                                        Text(lesson.previewDescription!),
                                      ],
                                      if (lesson.exercises.isNotEmpty) ...[
                                        const SizedBox(height: 12),
                                        const Text('Övningar i lektionen:'),
                                        for (final exercise in lesson.exercises)
                                          Text('• ${exercise.label}'),
                                      ],
                                      const SizedBox(height: 12),
                                      const Text(
                                        'Det här är en förhandsvisning. Själva lektionen öppnas i kursen.',
                                      ),
                                    ],
                                  ),
                                ),
                              ),
                              const SizedBox(height: 16),
                              Align(
                                alignment: Alignment.centerRight,
                                child: TextButton(
                                  onPressed: () =>
                                      Navigator.of(dialogContext).pop(),
                                  child: const Text('Stäng'),
                                ),
                              ),
                            ],
                          ),
                        ),
                      ),
                    ),
                  ),
                  child: DecoratedBox(
                    key: ValueKey<String>(
                      'special-offer-lesson-structure-$courseIndex-$lessonIndex',
                    ),
                    decoration: BoxDecoration(
                      color: cs.surface.withValues(alpha: 0.42),
                      borderRadius: BorderRadius.circular(12),
                      border: Border.all(
                        color: cs.outlineVariant.withValues(alpha: 0.42),
                      ),
                    ),
                    child: Padding(
                      padding: const EdgeInsets.symmetric(
                        horizontal: 9,
                        vertical: 7,
                      ),
                      child: Text(
                        lesson.label,
                        style: theme.textTheme.bodyMedium,
                      ),
                    ),
                  ),
                ),
              ),
            ],
          ),
          if (lesson.exercises.isNotEmpty) ...[
            const SizedBox(height: 4),
            Padding(
              padding: const EdgeInsets.only(left: 44),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  for (
                    var exerciseIndex = 0;
                    exerciseIndex < lesson.exercises.length;
                    exerciseIndex += 1
                  )
                    _PackageExerciseStructureBlock(
                      label: lesson.exercises[exerciseIndex].label,
                      courseIndex: courseIndex,
                      lessonIndex: lessonIndex,
                      exerciseIndex: exerciseIndex,
                    ),
                ],
              ),
            ),
          ],
        ],
      ),
    );
  }
}

class _PackageExerciseStructureBlock extends StatelessWidget {
  const _PackageExerciseStructureBlock({
    required this.label,
    required this.courseIndex,
    required this.lessonIndex,
    required this.exerciseIndex,
  });

  final String label;
  final int courseIndex;
  final int lessonIndex;
  final int exerciseIndex;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final cs = theme.colorScheme;
    return Padding(
      padding: const EdgeInsets.only(top: 3),
      child: DecoratedBox(
        key: ValueKey<String>(
          'special-offer-exercise-structure-$courseIndex-$lessonIndex-$exerciseIndex',
        ),
        decoration: BoxDecoration(
          color: cs.primaryContainer.withValues(alpha: 0.24),
          borderRadius: BorderRadius.circular(9),
          border: Border.all(color: cs.primary.withValues(alpha: 0.14)),
        ),
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
          child: Text(label, style: theme.textTheme.bodySmall),
        ),
      ),
    );
  }
}

class _IncludedCourseImage extends StatelessWidget {
  const _IncludedCourseImage({required this.course});

  final DiscoveryIncludedCoursePreview course;

  @override
  Widget build(BuildContext context) {
    final imageUrl = course.cover?.resolvedUrl?.trim();
    return ClipRRect(
      borderRadius: BorderRadius.circular(14),
      child: SizedBox.square(
        dimension: 74,
        child: ColoredBox(
          color: Colors.white.withValues(alpha: 0.22),
          child: imageUrl == null || imageUrl.isEmpty
              ? Icon(
                  Icons.layers_rounded,
                  color: Theme.of(context).colorScheme.primary,
                )
              : Image.network(
                  imageUrl,
                  fit: BoxFit.cover,
                  errorBuilder: (context, error, stackTrace) =>
                      const SizedBox.shrink(),
                ),
        ),
      ),
    );
  }
}

class _PackageCtaPanel extends StatelessWidget {
  const _PackageCtaPanel({
    required this.offer,
    required this.priceText,
    required this.onPressed,
    required this.checkoutInFlight,
    this.compact = false,
    this.giftPreview,
  });

  final DiscoverySpecialOfferItem offer;
  final String? priceText;
  final VoidCallback onPressed;
  final bool checkoutInFlight;
  final bool compact;
  final SpecialOfferPackageView? giftPreview;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final ctaEnabled = offer.cta.enabled;
    final ctaType = offer.cta.type;
    final unavailable = !ctaEnabled;
    if (compact) {
      return Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Align(
            alignment: Alignment.centerLeft,
            child: ConstrainedBox(
              constraints: const BoxConstraints(
                maxWidth: _packageCtaButtonMaxWidth,
              ),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  GradientButton.icon(
                    key: const ValueKey<String>('special-offer-upper-cta'),
                    onPressed: unavailable || checkoutInFlight
                        ? null
                        : onPressed,
                    gradient: kBrandBluePurpleGradient,
                    icon: Icon(_ctaIcon(offer.cta)),
                    label: Text(_packageCtaLabel(offer.cta)),
                  ),
                  PaymentMethodMarks(
                    purchaseActionAvailable:
                        ctaEnabled && _isAcquisitionCheckoutCta(offer.cta),
                    maxWidth: _packageCtaButtonMaxWidth,
                    alignment: Alignment.centerLeft,
                  ),
                ],
              ),
            ),
          ),
          GiftPurchaseButton(
            kind: GiftProductKind.specialOffer,
            productId: offer.id,
            purchaseActionAvailable:
                ctaEnabled &&
                (_isAcquisitionCheckoutCta(offer.cta) ||
                    offer.cta.type == 'continue_package'),
            busy: checkoutInFlight,
            maxWidth: 480,
            packagePreview: giftPreview,
            alignment: Alignment.centerLeft,
          ),
        ],
      );
    }
    return GlassCard(
      key: ValueKey<String>(
        unavailable
            ? 'special-offer-cta-unavailable'
            : 'special-offer-cta-$ctaType',
      ),
      padding: const EdgeInsets.all(18),
      opacity: 0.18,
      borderRadius: BorderRadius.circular(24),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            _packageCtaTitle(offer.cta),
            style: theme.textTheme.titleMedium?.copyWith(
              fontWeight: FontWeight.w900,
            ),
          ),
          const SizedBox(height: 6),
          Text(_packageCtaBody(offer.cta), style: theme.textTheme.bodyMedium),
          if (priceText != null) ...[
            const SizedBox(height: 10),
            if (offer.priceQuote != null)
              SpecialOfferPriceBreakdown(
                quote: offer.priceQuote!,
                priceKey: const ValueKey<String>(
                  'special-offer-package-cta-price',
                ),
              )
            else
              Text(
                priceText!,
                key: const ValueKey<String>('special-offer-package-cta-price'),
                style: theme.textTheme.titleMedium?.copyWith(
                  color: DesignTokens.bodyTextColor,
                  fontWeight: FontWeight.w900,
                ),
              ),
          ],
          const SizedBox(height: 12),
          Align(
            alignment: Alignment.center,
            child: ConstrainedBox(
              constraints: const BoxConstraints(
                maxWidth: _packageCtaButtonMaxWidth,
              ),
              child: GradientButton.icon(
                onPressed: unavailable || checkoutInFlight ? null : onPressed,
                gradient: kBrandBluePurpleGradient,
                padding: const EdgeInsets.symmetric(
                  horizontal: 14,
                  vertical: 10,
                ),
                borderRadius: BorderRadius.circular(12),
                icon: Icon(_ctaIcon(offer.cta)),
                label: Text(
                  _packageCtaLabel(offer.cta),
                  style: const TextStyle(fontWeight: FontWeight.w800),
                ),
              ),
            ),
          ),
          PaymentMethodMarks(
            purchaseActionAvailable:
                ctaEnabled && _isAcquisitionCheckoutCta(offer.cta),
            maxWidth: _packageCtaButtonMaxWidth,
          ),
          GiftPurchaseButton(
            kind: GiftProductKind.specialOffer,
            productId: offer.id,
            purchaseActionAvailable:
                ctaEnabled &&
                (_isAcquisitionCheckoutCta(offer.cta) ||
                    offer.cta.type == 'continue_package'),
            busy: checkoutInFlight,
            maxWidth: _packageCtaButtonMaxWidth,
          ),
        ],
      ),
    );
  }

  IconData _ctaIcon(DiscoveryCtaData cta) {
    if (checkoutInFlight) return Icons.hourglass_top_rounded;
    if (!cta.enabled) return Icons.lock_outline_rounded;
    if (cta.type == 'start_journey' || cta.type == 'become_member') {
      return Icons.auto_stories_outlined;
    }
    if (cta.type == 'continue_package') return Icons.play_arrow_rounded;
    return Icons.shopping_bag_outlined;
  }
}

String _packageCtaTitle(DiscoveryCtaData cta) {
  if (!cta.enabled) return 'Paketet visas publikt';
  return switch (cta.type) {
    'start_journey' => 'Börja din Aveli-resa',
    'become_member' => 'Fortsätt som medlem',
    'continue_package' => 'Fortsätt paketet',
    'buy_package' => 'Erbjudandet är redo för dig',
    _ => 'Paketet är redo',
  };
}

String _packageCtaBody(DiscoveryCtaData cta) {
  final description = _actionString(cta.action, 'description');
  if (description != null) return description;
  if (!cta.enabled) return 'Det här paketet kan visas men inte köpas just nu.';
  return switch (cta.type) {
    'start_journey' =>
      'Skapa medlemskap först, så tar Aveli dig tillbaka hit efter onboarding.',
    'become_member' =>
      'Bli medlem först, så tar Aveli dig tillbaka hit efter onboarding.',
    'continue_package' => 'Gå vidare till paketet.',
    'buy_package' =>
      'Du är redan medlem – fortsätt direkt till säker betalning.',
    _ => 'Fortsätt till nästa steg.',
  };
}

String _packageCtaLabel(DiscoveryCtaData cta) {
  final label = _actionString(cta.action, 'label');
  if (label != null) return label;
  if (!cta.enabled) return 'Ej tillgängligt';
  return switch (cta.type) {
    'start_journey' => 'Logga in och fortsätt',
    'become_member' => 'Bli medlem och fortsätt',
    'continue_package' => 'Fortsätt till paketet',
    'buy_package' => 'Köp erbjudandet nu',
    _ => 'Fortsätt',
  };
}

String? _actionString(Map<String, Object?>? action, String key) {
  final value = action?[key];
  if (value is! String) return null;
  final normalized = value.trim();
  if (normalized.isEmpty) return null;
  return normalized;
}

bool _isAcquisitionCheckoutCta(DiscoveryCtaData cta) {
  final actionType = _actionString(cta.action, 'type');
  return cta.type == 'buy_package' ||
      actionType == 'special_offer_checkout' ||
      cta.type == 'start_journey' ||
      cta.type == 'become_member' ||
      actionType == 'create_acquisition_intent';
}

String? _safeInternalPath(String? value) {
  final normalized = value?.trim();
  if (normalized == null || normalized.isEmpty) return null;
  if (!normalized.startsWith('/') || normalized.startsWith('//')) return null;
  if (normalized.contains('\\')) return null;
  final parsed = Uri.tryParse(normalized);
  if (parsed == null || parsed.hasScheme || parsed.hasAuthority) return null;
  return Uri(
    path: parsed.path,
    query: parsed.hasQuery ? parsed.query : null,
  ).toString();
}

String _packageLoadErrorMessage(Object error) {
  final failure = AppFailure.from(error);
  switch (failure.kind) {
    case AppFailureKind.notFound:
      return 'Paketet kunde inte hittas.';
    case AppFailureKind.unauthorized:
      return 'Du har inte åtkomst till det här paketet.';
    case AppFailureKind.network:
    case AppFailureKind.timeout:
      return 'Paketet kunde inte laddas. Kontrollera uppkopplingen och försök igen.';
    case AppFailureKind.server:
    case AppFailureKind.validation:
    case AppFailureKind.configuration:
    case AppFailureKind.unexpected:
      return 'Paketet kunde inte laddas.';
  }
}

Widget _withOfferVideo(DiscoverySpecialOfferItem offer, Widget artwork) {
  final video = offer.video;
  if (video == null) return artwork;
  return SpecialOfferVideoHero(
    video: video,
    title: offer.productTitle,
    poster: artwork,
  );
}
