import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/shared/navigation/account_entry_return.dart';
import 'package:aveli/features/acquisition/data/acquisition_repository.dart';
import 'package:aveli/features/onboarding/data/welcome_page_projection.dart';
import 'package:aveli/shared/theme/ui_consts.dart';
import 'package:aveli/shared/utils/backend_assets.dart';
import 'package:aveli/shared/utils/course_cover_assets.dart';
import 'package:aveli/shared/utils/course_cover_contract.dart';
import 'package:aveli/shared/widgets/effects_backdrop_filter.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';
import 'welcome_overlay_request.dart';

const Key _welcomeLoadingKey = ValueKey<String>('welcome-page-loading-state');
const Key _welcomeErrorKey = ValueKey<String>('welcome-page-error-state');
const Key _introCarouselKey = ValueKey<String>('welcome-page-intro-carousel');
const Key _introEmptyKey = ValueKey<String>('welcome-page-intro-empty');
const Key _specialOfferKey = ValueKey<String>('welcome-page-special-offer');
const Color _welcomeCreamGlass = Color(0x8CFFF8EE);

class HomeWelcomeHost extends ConsumerWidget {
  const HomeWelcomeHost({required this.child, super.key});
  final Widget child;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final auth = ref.watch(authControllerProvider);
    final userId = auth.sessionUserId ?? auth.profile?.id;
    final showWelcome =
        userId != null &&
        auth.entryState?.canEnterApp == true &&
        ref.watch(welcomeOverlayRequestProvider(userId));
    void close() {
      if (userId != null) {
        ref.read(welcomeOverlayRequestProvider(userId).notifier).state = false;
      }
    }

    Future<void> continueIntoApp() async {
      final session = ref.read(authControllerProvider).sessionScope;
      final router = GoRouter.of(context);
      close();
      try {
        final continuation = await ref
            .read(acquisitionRepositoryProvider)
            .resolveNext();
        if (!context.mounted ||
            ref.read(authControllerProvider).sessionScope != session ||
            router.routeInformationProvider.value.uri.path != RoutePath.home) {
          return;
        }
        final target = _internalDestination(continuation.destinationPath);
        if (target != null && target != RoutePath.home) router.go(target);
      } catch (_) {
      }
    }

    return Stack(
      fit: StackFit.expand,
      children: [
        child,
        if (showWelcome)
          SafeArea(
            child: Align(
              alignment: Alignment.center,
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: WelcomePage(onClose: close, onContinue: continueIntoApp),
              ),
            ),
          ),
      ],
    );
  }
}

String? _internalDestination(String? value) {
  final uri = Uri.tryParse(value?.trim() ?? '');
  if (uri == null ||
      uri.hasScheme ||
      uri.hasAuthority ||
      !uri.path.startsWith('/') ||
      uri.path.startsWith('//') ||
      uri.path.contains(r'\')) {
    return null;
  }
  return uri.toString();
}

class WelcomePage extends ConsumerWidget {
  const WelcomePage({super.key, this.onClose, this.onContinue});
  final VoidCallback? onClose;
  final VoidCallback? onContinue;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final projectionAsync = ref.watch(welcomePageProjectionProvider);
    void close() {
      if (onClose != null) {
        onClose!();
      } else {
        final returnTarget = AccountEntryReturn.pending(context);
        context.go(returnTarget?.location ?? RoutePath.home);
      }
    }

    void openAction(WelcomePageAction action) {
      final destination = _internalDestination(action.destinationPath);
      if (!action.enabled || destination == null) return;
      final router = GoRouter.of(context);
      close();
      router.push(destination);
    }

    return ConstrainedBox(
      constraints: BoxConstraints(
        maxWidth: 560,
        maxHeight: MediaQuery.sizeOf(context).height * .82,
      ),
      child: Material(
        key: const ValueKey('welcome-overlay'),
        elevation: 6,
        color: Colors.transparent,
        surfaceTintColor: Colors.transparent,
        shadowColor: Colors.black.withValues(alpha: 0.14),
        borderRadius: BorderRadius.circular(20),
        clipBehavior: Clip.antiAlias,
        child: EffectsBackdropFilter(
          sigmaX: 12,
          sigmaY: 12,
          child: DecoratedBox(
            decoration: BoxDecoration(
              color: Colors.white.withValues(alpha: 0.28),
              borderRadius: BorderRadius.circular(20),
              border: Border.all(color: Colors.white.withValues(alpha: 0.45)),
            ),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                Padding(
                  padding: const EdgeInsets.fromLTRB(16, 12, 8, 12),
                  child: Row(
                    children: [
                      Expanded(
                        child: projectionAsync.valueOrNull != null
                            ? Center(
                                child: GradientButton(
                                  onPressed: onContinue ?? close,
                                  child: Text(
                                    projectionAsync
                                        .valueOrNull!
                                        .text
                                        .continueCta,
                                  ),
                                ),
                              )
                            : const SizedBox.shrink(),
                      ),
                      IconButton(
                        key: const ValueKey('welcome-close'),
                        tooltip: MaterialLocalizations.of(
                          context,
                        ).closeButtonTooltip,
                        onPressed: close,
                        icon: const Icon(Icons.close),
                      ),
                    ],
                  ),
                ),
                Flexible(
                  child: SingleChildScrollView(
                    padding: const EdgeInsets.fromLTRB(16, 0, 16, 20),
                    child: projectionAsync.when(
                      loading: () => const _WelcomeLoadingState(),
                      error: (_, _) => const _WelcomeErrorState(),
                      data: (projection) => _WelcomeProjectionContent(
                        projection: projection,
                        onAction: openAction,
                      ),
                    ),
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _WelcomeLoadingState extends StatelessWidget {
  const _WelcomeLoadingState();

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return DecoratedBox(
      key: _welcomeLoadingKey,
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: Colors.white.withValues(alpha: 0.45)),
        color: _welcomeCreamGlass,
      ),
      child: Padding(
        padding: const EdgeInsets.all(24),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            const SizedBox(
              width: 28,
              height: 28,
              child: CircularProgressIndicator(strokeWidth: 2),
            ),
            const SizedBox(height: 16),
            Text(
              'Laddar välkomstsidan.',
              textAlign: TextAlign.center,
              style: theme.textTheme.bodyMedium,
            ),
          ],
        ),
      ),
    );
  }
}

class _WelcomeErrorState extends StatelessWidget {
  const _WelcomeErrorState();

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return DecoratedBox(
      key: _welcomeErrorKey,
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(8),
        border: Border.all(
          color: theme.colorScheme.error.withValues(alpha: 0.4),
        ),
        color: theme.colorScheme.errorContainer.withValues(alpha: 0.24),
      ),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Text(
          'Kunde inte hämta välkomstinnehållet just nu.',
          textAlign: TextAlign.center,
          style: theme.textTheme.bodyMedium,
        ),
      ),
    );
  }
}

class _WelcomeProjectionContent extends StatelessWidget {
  const _WelcomeProjectionContent({
    required this.projection,
    required this.onAction,
  });

  final ValueChanged<WelcomePageAction> onAction;

  final WelcomePageProjection projection;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      mainAxisSize: MainAxisSize.min,
      children: [
        Text(
          projection.text.header,
          textAlign: TextAlign.center,
          style: theme.textTheme.headlineSmall?.copyWith(
            fontWeight: FontWeight.w700,
          ),
        ),
        gap16,
        Text(
          projection.text.supporting,
          textAlign: TextAlign.center,
          style: theme.textTheme.bodyMedium,
        ),
        gap16,
        _IntroCourseCarousel(
          introCourses: projection.introCourses,
          onAction: onAction,
        ),
        if (projection.specialOffer case final offer?) ...[
          gap16,
          _SpecialOfferCard(offer: offer, onAction: onAction),
        ],
      ],
    );
  }
}

class _IntroCourseCarousel extends ConsumerWidget {
  const _IntroCourseCarousel({
    required this.introCourses,
    required this.onAction,
  });

  final ValueChanged<WelcomePageAction> onAction;

  final WelcomeIntroCoursesProjection introCourses;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final items = introCourses.items;
    if (items.isEmpty) {
      final theme = Theme.of(context);
      return DecoratedBox(
        key: _introEmptyKey,
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(8),
          border: Border.all(color: Colors.white.withValues(alpha: 0.45)),
          color: _welcomeCreamGlass,
        ),
        child: Padding(
          padding: const EdgeInsets.all(16),
          child: Text(
            'Introduktionskurser visas här när de är tillgängliga.',
            textAlign: TextAlign.center,
            style: theme.textTheme.bodySmall,
          ),
        ),
      );
    }

    final assets = ref.watch(backendAssetResolverProvider);
    return SizedBox(
      key: _introCarouselKey,
      height: 130 + MediaQuery.textScalerOf(context).scale(112),
      child: ListView.separated(
        scrollDirection: Axis.horizontal,
        physics: const BouncingScrollPhysics(),
        itemCount: items.length,
        separatorBuilder: (_, _) => const SizedBox(width: 12),
        itemBuilder: (context, index) {
          return _IntroCourseCard(
            course: items[index],
            assets: assets,
            onAction: onAction,
          );
        },
      ),
    );
  }
}

class _IntroCourseCard extends StatelessWidget {
  const _IntroCourseCard({
    required this.course,
    required this.assets,
    required this.onAction,
  });

  final ValueChanged<WelcomePageAction> onAction;

  final WelcomeIntroCourseCard course;
  final BackendAssetResolver assets;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final coverProvider = CourseCoverAssets.resolve(
      assets: assets,
      slug: course.slug,
      coverUrl: courseCoverResolvedUrl(course.cover),
    );
    return SizedBox(
      key: ValueKey<String>('welcome-page-intro-card-${course.courseId}'),
      width: 204,
      child: InkWell(
        onTap:
            course.cta.enabled &&
                _internalDestination(course.cta.destinationPath) != null
            ? () => onAction(course.cta)
            : null,
        borderRadius: BorderRadius.circular(8),
        child: DecoratedBox(
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(8),
            border: Border.all(color: Colors.white.withValues(alpha: 0.45)),
            color: _welcomeCreamGlass,
          ),
          child: ClipRRect(
            borderRadius: BorderRadius.circular(8),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                SizedBox(
                  height: 82,
                  child: _ProjectionImage(
                    imageProvider: coverProvider,
                    fallbackIcon: Icons.auto_stories_outlined,
                  ),
                ),
                Padding(
                  padding: const EdgeInsets.all(12),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      _IntroBadge(label: course.badgeLabel),
                      const SizedBox(height: 8),
                      Text(
                        course.title,
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                        style: theme.textTheme.titleSmall?.copyWith(
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                      const SizedBox(height: 6),
                      Text(
                        course.description,
                        maxLines: 3,
                        overflow: TextOverflow.ellipsis,
                        style: theme.textTheme.bodySmall,
                      ),
                    ],
                  ),
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _IntroBadge extends StatelessWidget {
  const _IntroBadge({required this.label});

  final String label;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return DecoratedBox(
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(999),
        color: theme.colorScheme.primaryContainer.withValues(alpha: 0.72),
      ),
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
        child: Text(
          label,
          maxLines: 1,
          overflow: TextOverflow.ellipsis,
          style: theme.textTheme.labelSmall?.copyWith(
            color: theme.colorScheme.onPrimaryContainer,
            fontWeight: FontWeight.w700,
          ),
        ),
      ),
    );
  }
}

class _SpecialOfferCard extends StatelessWidget {
  const _SpecialOfferCard({required this.offer, required this.onAction});

  final ValueChanged<WelcomePageAction> onAction;

  final WelcomeSpecialOfferCard offer;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final image = offer.image;
    final imageProvider = image != null && image.resolvedUrl.trim().isNotEmpty
        ? NetworkImage(image.resolvedUrl.trim())
        : null;

    return InkWell(
      onTap:
          offer.cta.enabled &&
              _internalDestination(offer.cta.destinationPath) != null
          ? () => onAction(offer.cta)
          : null,
      child: DecoratedBox(
        key: _specialOfferKey,
        decoration: BoxDecoration(
          borderRadius: BorderRadius.circular(8),
          border: Border.all(color: Colors.white.withValues(alpha: 0.45)),
          color: _welcomeCreamGlass,
        ),
        child: ClipRRect(
          borderRadius: BorderRadius.circular(8),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              if (imageProvider != null)
                SizedBox(
                  height: 118,
                  child: _ProjectionImage(
                    imageProvider: imageProvider,
                    fallbackIcon: Icons.school_outlined,
                  ),
                ),
              Padding(
                padding: const EdgeInsets.all(16),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      offer.title,
                      style: theme.textTheme.titleMedium?.copyWith(
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                    const SizedBox(height: 8),
                    Text(
                      offer.description,
                      maxLines: 3,
                      overflow: TextOverflow.ellipsis,
                      style: theme.textTheme.bodySmall,
                    ),
                    if (offer.formattedPrice case final price?) ...[
                      const SizedBox(height: 12),
                      Text(
                        price,
                        style: theme.textTheme.titleSmall?.copyWith(
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                    ],
                    const SizedBox(height: 12),
                    Align(
                      alignment: Alignment.centerRight,
                      child: OutlinedButton(
                        onPressed:
                            offer.cta.enabled &&
                                _internalDestination(
                                      offer.cta.destinationPath,
                                    ) !=
                                    null
                            ? () => onAction(offer.cta)
                            : null,
                        child: Text(offer.cta.label),
                      ),
                    ),
                  ],
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _ProjectionImage extends StatelessWidget {
  const _ProjectionImage({
    required this.imageProvider,
    required this.fallbackIcon,
  });

  final ImageProvider<Object>? imageProvider;
  final IconData fallbackIcon;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final fallback = DecoratedBox(
      decoration: BoxDecoration(
        color: theme.colorScheme.surfaceContainerHighest.withValues(
          alpha: 0.62,
        ),
      ),
      child: Center(
        child: Icon(
          fallbackIcon,
          color: theme.colorScheme.onSurfaceVariant.withValues(alpha: 0.72),
        ),
      ),
    );
    final provider = imageProvider;
    if (provider == null) return fallback;
    return Image(
      image: provider,
      fit: BoxFit.cover,
      errorBuilder: (_, _, _) => fallback,
    );
  }
}
