import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/core/release/learner_release_ui_policy.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/features/courses/navigation/course_navigation.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/data/models/text_bundle.dart';
import 'package:aveli/features/assessments/presentation/course_assessment_rows.dart';
import 'package:aveli/features/courses/application/course_providers.dart';
import 'package:aveli/features/courses/data/courses_repository.dart';
import 'package:aveli/features/courses/data/lesson_view_surface.dart';
import 'package:aveli/features/gift_cards/data/gift_card_api.dart';
import 'package:aveli/features/gift_cards/presentation/gift_purchase_button.dart';
import 'package:aveli/features/paywall/application/checkout_flow.dart';
import 'package:aveli/features/paywall/data/checkout_api.dart';
import 'package:aveli/shared/navigation/hosted_checkout_redirect.dart';
import 'package:aveli/shared/theme/design_tokens.dart';
import 'package:aveli/shared/theme/ui_consts.dart';
import 'package:aveli/shared/utils/snack.dart';
import 'package:aveli/shared/widgets/ambient_closure_emblem.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/shared/widgets/glass_card.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';
import 'package:aveli/shared/widgets/payment_method_marks.dart';

const _courseEntryClosureEmblemKey = ValueKey<String>(
  'course_entry_closure_emblem',
);
const double _courseEntryCtaMaxWidth = 320;

class CoursePage extends ConsumerStatefulWidget {
  const CoursePage({super.key, required this.slug, this.invitationCode});

  final String slug;
  final String? invitationCode;

  @override
  ConsumerState<CoursePage> createState() => _CoursePageState();
}

class _CoursePageState extends ConsumerState<CoursePage> {
  bool _ctaInFlight = false;
  ({PendingCourseReceipt receipt, String slug, AuthSessionScope identity})?
  _pendingPurchase;

  @override
  Widget build(BuildContext context) {
    final config = ref.watch(appConfigProvider);
    final auth = ref.watch(authControllerProvider);
    final asyncView = ref.watch(
      auth.isAuthenticated
          ? courseEntryViewProvider(widget.slug)
          : publicCourseEntryViewProvider(widget.slug),
    );
    final releasePolicy = ref.watch(learnerReleaseUiPolicyProvider);
    final identity = ref.watch(authSessionScopeProvider);
    final pending = _pendingPurchase;
    final myReceipt =
        identity.isAuthenticated &&
            pending?.identity == identity &&
            pending?.slug == widget.slug
        ? pending?.receipt
        : null;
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
          child: Text(
            _courseLoadErrorMessage(error),
            textAlign: TextAlign.center,
          ),
        ),
      ),
      data: (view) => _CourseContent(
        view: view,
        releasePolicy: releasePolicy,
        ctaBusy: _ctaInFlight,
        pendingReceipt: !view.access.isEnrolled ? myReceipt : null,
        onAuthenticate:
            !identity.isAuthenticated &&
                _canAuthenticateForCourse(view.cta, config, releasePolicy)
            ? () => openCourseLogin(context, view.course.slug)
            : null,
        onViewReceipt: () {
          if (myReceipt == null ||
              ref.read(authSessionScopeProvider) != identity ||
              _pendingPurchase?.slug != widget.slug ||
              _pendingPurchase?.receipt.orderId != myReceipt.orderId) {
            return;
          }
          context.go(
            Uri(
              path: RoutePath.checkoutReturn,
              queryParameters: {'purchase_order_id': myReceipt.orderId},
            ).toString(),
          );
        },
        onPrimaryCta:
            view.cta.enabled &&
                view.cta.action != null &&
                !_isIosStripeCheckoutAction(config, view.cta) &&
                !releasePolicy.isCommerceAction(
                  type: view.cta.type,
                  actionType: view.cta.actionType,
                  textId: view.cta.textId,
                  action: view.cta.action,
                )
            ? () => _handlePrimaryCta(view)
            : null,
        onSecondaryCta: () => _handleSecondaryCta(view),
        onOpenLesson: (lessonId) => _openLesson(lessonId, view),
      ),
    );
  }

  void _handleSecondaryCta(CourseEntryViewData view) {
    final secondary = view.cta.secondary;
    if (_ctaInFlight || secondary == null || !secondary.enabled) return;
    final releasePolicy = LearnerReleaseUiPolicy.fromConfig(
      ref.read(appConfigProvider),
    );
    if (releasePolicy.isCommerceAction(
      actionType: secondary.actionType,
      textId: secondary.textId,
      action: secondary.action,
    )) {
      return;
    }
    if (secondary.actionType == 'open_intro_selection' && mounted) {
      context.pushNamed(AppRoute.courseIntroRedirect);
    }
  }

  Future<void> _handlePrimaryCta(CourseEntryViewData view) async {
    if (_ctaInFlight || !view.cta.enabled) {
      return;
    }
    final releasePolicy = LearnerReleaseUiPolicy.fromConfig(
      ref.read(appConfigProvider),
    );
    if (releasePolicy.isCommerceAction(
      type: view.cta.type,
      actionType: view.cta.actionType,
      textId: view.cta.textId,
      action: view.cta.action,
    )) {
      return;
    }
    switch (view.cta.actionType) {
      case 'lesson':
        final lessonId = _stringActionValue(view.cta.action, 'lesson_id');
        if (lessonId != null) {
          _openLesson(lessonId, view);
        }
        return;
      case 'enroll':
        await _enroll(view);
        return;
      case 'checkout':
        await _startCheckout(view);
        return;
      case 'open_intro_selection':
        if (!mounted || !context.mounted) return;
        context.pushNamed(AppRoute.courseIntroRedirect);
        return;
    }

    final message = view.cta.reasonText;
    if (message != null && message.isNotEmpty && mounted && context.mounted) {
      showSnack(context, message);
    }
  }

  Future<void> _enroll(CourseEntryViewData view) async {
    setState(() => _ctaInFlight = true);
    try {
      await ref.read(coursesRepositoryProvider).enrollCourse(view.course.id);
      ref.invalidate(courseEntryViewProvider(widget.slug));
      ref.invalidate(publicCourseEntryViewProvider(widget.slug));
      ref.invalidate(myCoursesProvider);
      if (!mounted || !context.mounted) return;
      showSnack(context, 'Du \u00e4r nu anm\u00e4ld till kursen.');
    } catch (error, stackTrace) {
      if (!mounted || !context.mounted) return;
      final failure = AppFailure.from(error, stackTrace);
      showSnack(context, failure.message);
    } finally {
      if (mounted) {
        setState(() => _ctaInFlight = false);
      }
    }
  }

  Future<void> _startCheckout(CourseEntryViewData view) async {
    final config = ref.read(appConfigProvider);
    if (config.isIosOrientedRuntime) {
      if (!mounted || !context.mounted) return;
      showSnack(context, 'Kursköp hanteras inte i iOS-appen.');
      return;
    }
    if (!config.purchasesEnabled) {
      if (!mounted || !context.mounted) return;
      showSnack(context, 'Betalningar är inte tillgängliga i betaversionen.');
      return;
    }
    final identity = ref.read(authSessionScopeProvider);
    final requestedSlug = widget.slug;
    setState(() => _ctaInFlight = true);
    try {
      final launch = await ref
          .read(checkoutApiProvider)
          .createCourseCheckout(slug: view.course.slug);
      if (!mounted ||
          widget.slug != requestedSlug ||
          ref.read(authSessionScopeProvider) != identity) {
        return;
      }
      ref.read(checkoutContextProvider.notifier).state = CheckoutContext(
        type: CheckoutItemType.course,
        courseSlug: view.course.slug,
        courseTitle: view.course.title,
        returnPath: _currentRoute(),
      );
      ref
          .read(checkoutRedirectStateProvider.notifier)
          .state = CheckoutRedirectState(
        status: CheckoutRedirectStatus.processing,
        sessionId: launch.sessionId,
        orderId: launch.orderId,
      );
      if (!mounted || !context.mounted) return;
      await redirectToHostedCheckout(launch.url);
    } on PendingCourseReceipt catch (receipt) {
      if (!mounted ||
          widget.slug != requestedSlug ||
          ref.read(authSessionScopeProvider) != identity) {
        return;
      }
      if (identity.isAuthenticated) {
        setState(
          () => _pendingPurchase = (
            receipt: receipt,
            slug: requestedSlug,
            identity: identity,
          ),
        );
      } else {
        showSnack(context, receipt.message);
      }
    } catch (error, stackTrace) {
      if (!mounted ||
          !context.mounted ||
          widget.slug != requestedSlug ||
          ref.read(authSessionScopeProvider) != identity) {
        return;
      }
      final failure = AppFailure.from(error, stackTrace);
      if (failure.code == 'course_checkout_already_owned') {
        ref.invalidate(courseEntryViewProvider(widget.slug));
        ref.invalidate(publicCourseEntryViewProvider(widget.slug));
        ref.invalidate(myCoursesProvider);
      }
      showSnack(context, failure.message);
    } finally {
      if (mounted) {
        setState(() => _ctaInFlight = false);
      }
    }
  }

  void _openLesson(String lessonId, CourseEntryViewData view) {
    if (!mounted || !context.mounted) return;
    final config = ref.read(appConfigProvider);
    if (view.course.premium &&
        !view.access.isEnrolled &&
        !config.premiumContentEnabled) {
      showSnack(
        context,
        config.isFreeLearnerIosRelease
            ? 'Lektionsinnehållet är inte tillgängligt i appen just nu.'
            : 'Premiuminnehåll är inte tillgängligt i betaversionen.',
      );
      return;
    }
    context.pushNamed(AppRoute.lesson, pathParameters: {'id': lessonId});
  }

  String _currentRoute() {
    try {
      return GoRouterState.of(context).uri.toString();
    } catch (_) {
      return '/';
    }
  }
}

bool _isIosStripeCheckoutAction(AppConfig config, CourseEntryCtaData cta) {
  if (!config.isIosOrientedRuntime) return false;
  return cta.actionType == 'checkout';
}

bool _canAuthenticateForCourse(
  CourseEntryCtaData cta,
  AppConfig config,
  LearnerReleaseUiPolicy policy,
) {
  if (cta.enabled || cta.reasonCode != 'auth_required') return false;
  return switch (cta.authentication?.intent) {
    CourseAuthenticationIntent.enroll => true,
    CourseAuthenticationIntent.purchase =>
      config.stripePurchaseInitiationEnabled &&
          !policy.isCommerceAction(actionType: 'checkout'),
    null => false,
  };
}

String? _stringActionValue(Map<String, Object?>? action, String key) {
  final value = action?[key];
  return value is String && value.isNotEmpty ? value : null;
}

String _courseLoadErrorMessage(Object error) {
  final failure = AppFailure.from(error);
  switch (failure.kind) {
    case AppFailureKind.notFound:
      return 'Kursen kunde inte hittas.';
    case AppFailureKind.unauthorized:
      return 'Du har inte \u00e5tkomst till den h\u00e4r kursen.';
    case AppFailureKind.network:
    case AppFailureKind.timeout:
      return 'Kursen kunde inte laddas. Kontrollera uppkopplingen och f\u00f6rs\u00f6k igen.';
    case AppFailureKind.server:
    case AppFailureKind.validation:
    case AppFailureKind.configuration:
    case AppFailureKind.unexpected:
      return 'Kursen kunde inte laddas.';
  }
}

class _CourseContent extends StatelessWidget {
  const _CourseContent({
    required this.view,
    required this.releasePolicy,
    required this.ctaBusy,
    required this.pendingReceipt,
    required this.onViewReceipt,
    required this.onPrimaryCta,
    required this.onAuthenticate,
    required this.onSecondaryCta,
    required this.onOpenLesson,
  });

  final CourseEntryViewData view;
  final VoidCallback? onAuthenticate;
  final LearnerReleaseUiPolicy releasePolicy;
  final bool ctaBusy;
  final PendingCourseReceipt? pendingReceipt;
  final VoidCallback onViewReceipt;
  final VoidCallback? onPrimaryCta;
  final VoidCallback onSecondaryCta;
  final ValueChanged<String> onOpenLesson;

  @override
  Widget build(BuildContext context) {
    final course = view.course;
    final description = course.description;
    final t = Theme.of(context).textTheme;
    final cs = Theme.of(context).colorScheme;
    final cover = course.cover;
    final priceLabel = releasePolicy.hidePrices || view.access.isEnrolled
        ? null
        : _backendPriceLabel(view);
    final suppressCommerceCta = releasePolicy.isCommerceAction(
      type: view.cta.type,
      actionType: view.cta.actionType,
      textId: view.cta.textId,
      action: view.cta.action,
    );
    final ctaText = suppressCommerceCta
        ? null
        : _resolveCatalogText(
            onAuthenticate != null
                ? view.cta.authentication!.textId
                : view.cta.textId,
            view.textBundles,
          );
    final ctaReason = suppressCommerceCta ? null : view.cta.reasonText;
    final showPrimaryButton = !suppressCommerceCta;
    final secondary = view.cta.secondary;
    final secondaryText =
        secondary == null ||
            releasePolicy.isCommerceAction(
              actionType: secondary.actionType,
              textId: secondary.textId,
              action: secondary.action,
            )
        ? null
        : _resolveCatalogText(secondary.textId, view.textBundles);
    final title = course.title.isEmpty
        ? _resolveCatalogText(
                'course_lesson.course.title_fallback',
                view.textBundles,
              ) ??
              ''
        : course.title;
    final dripReleaseNotice = view.access.isInDrip
        ? _resolveCatalogText(
            'course_lesson.course.drip_release_notice',
            view.textBundles,
          )
        : null;

    return AppScaffold(
      title: title,
      logoSize: 0,
      body: ListView(
        children: [
          if (cover != null && cover.url.isNotEmpty)
            Column(
              children: [
                Padding(
                  padding: const EdgeInsets.fromLTRB(16, 16, 16, 0),
                  child: Center(
                    child: ConstrainedBox(
                      constraints: const BoxConstraints(maxWidth: 720),
                      child: Image.network(
                        cover.url,
                        fit: BoxFit.contain,
                        semanticLabel: cover.alt,
                      ),
                    ),
                  ),
                ),
                const SizedBox(height: 16),
              ],
            ),
          GlassCard(
            padding: const EdgeInsets.all(20),
            opacity: 0.18,
            borderRadius: BorderRadius.circular(26),
            borderColor: Colors.white.withValues(alpha: 0.18),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  title,
                  style: t.headlineMedium?.copyWith(
                    fontWeight: FontWeight.w800,
                  ),
                ),
                if (description != null && description.isNotEmpty) ...[
                  const SizedBox(height: 12),
                  Text(description, style: t.bodyLarge),
                ],
                if (view.courseEnd != null) ...[
                  const SizedBox(height: 16),
                  Text(
                    view.courseEnd!.heading,
                    style: t.titleLarge?.copyWith(fontWeight: FontWeight.w800),
                  ),
                  const SizedBox(height: 8),
                  Text(view.courseEnd!.body, style: t.bodyLarge),
                ],
                if (priceLabel != null) ...[
                  const SizedBox(height: 16),
                  Align(
                    alignment: Alignment.center,
                    child: ConstrainedBox(
                      constraints: const BoxConstraints(
                        maxWidth: _courseEntryCtaMaxWidth,
                      ),
                      child: Text(
                        priceLabel,
                        key: const ValueKey<String>('course-entry-price'),
                        textAlign: TextAlign.center,
                        style: t.titleLarge?.copyWith(
                          color: DesignTokens.bodyTextColor,
                          fontWeight: FontWeight.w900,
                        ),
                      ),
                    ),
                  ),
                ],
                if (pendingReceipt != null) ...[
                  const SizedBox(height: 16),
                  Text(pendingReceipt!.message, textAlign: TextAlign.center),
                  const SizedBox(height: 8),
                  Align(
                    child: FilledButton(
                      onPressed: onViewReceipt,
                      child: const Text('Kontrollera mitt köp'),
                    ),
                  ),
                ],
                if (showPrimaryButton && pendingReceipt == null) ...[
                  SizedBox(height: priceLabel == null ? 16 : 8),
                  Align(
                    alignment: Alignment.center,
                    child: ConstrainedBox(
                      constraints: const BoxConstraints(
                        maxWidth: _courseEntryCtaMaxWidth,
                      ),
                      child: GradientButton(
                        onPressed: ctaBusy || ctaText == null
                            ? null
                            : onAuthenticate ?? onPrimaryCta,
                        gradient: kBrandBluePurpleGradient,
                        padding: const EdgeInsets.symmetric(
                          horizontal: 14,
                          vertical: 10,
                        ),
                        borderRadius: BorderRadius.circular(12),
                        child: ctaBusy
                            ? const SizedBox(
                                height: 18,
                                width: 18,
                                child: CircularProgressIndicator(
                                  strokeWidth: 2,
                                ),
                              )
                            : ctaText == null
                            ? const SizedBox.shrink()
                            : Text(
                                ctaText,
                                style: const TextStyle(
                                  fontWeight: FontWeight.w800,
                                ),
                              ),
                      ),
                    ),
                  ),
                  PaymentMethodMarks(
                    purchaseActionAvailable:
                        view.cta.actionType == 'checkout' &&
                        pendingReceipt == null &&
                        onPrimaryCta != null &&
                        ctaText != null,
                    maxWidth: _courseEntryCtaMaxWidth,
                  ),
                  GiftPurchaseButton(
                    kind: GiftProductKind.course,
                    productId: course.slug,
                    purchaseActionAvailable: view.access.isEnrolled ||
                        (view.cta.actionType == 'checkout' && (onPrimaryCta != null || onAuthenticate != null) && ctaText != null),
                    busy: ctaBusy,
                    maxWidth: _courseEntryCtaMaxWidth,
                  ),
                ],
                if (secondary != null && secondaryText != null) ...[
                  const SizedBox(height: 8),
                  Align(
                    alignment: Alignment.center,
                    child: ConstrainedBox(
                      constraints: const BoxConstraints(
                        maxWidth: _courseEntryCtaMaxWidth,
                      ),
                      child: TextButton(
                        onPressed:
                            !ctaBusy &&
                                secondary.enabled &&
                                secondary.actionType == 'open_intro_selection'
                            ? onSecondaryCta
                            : null,
                        child: Text(secondaryText, textAlign: TextAlign.center),
                      ),
                    ),
                  ),
                ],
                if (ctaReason != null && ctaReason.isNotEmpty) ...[
                  const SizedBox(height: 8),
                  Text(
                    ctaReason,
                    style: t.bodySmall?.copyWith(
                      color: cs.onSurfaceVariant,
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                ],
                if (dripReleaseNotice != null) ...[
                  const SizedBox(height: 8),
                  _CourseStatusLine(
                    icon: Icons.schedule_rounded,
                    text: dripReleaseNotice,
                    style: t.bodySmall,
                  ),
                ],
              ],
            ),
          ),
          const SizedBox(height: 16),
          if (course.teacherIdentity != null) ...[
            _CourseTeacherTrustCard(teacher: course.teacherIdentity!),
            const SizedBox(height: 16),
          ],
          if (view.lessons.isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(bottom: 12),
              child: GlassCard(
                padding: const EdgeInsets.all(12),
                opacity: 0.16,
                borderRadius: BorderRadius.circular(22),
                borderColor: Colors.white.withValues(alpha: 0.16),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    for (final entryLesson in view.lessons) ...[
                      _EntryLessonTile(
                        entryLesson: entryLesson,
                        hideCommerceText: releasePolicy.hideCheckout,
                        onOpenLesson: onOpenLesson,
                      ),
                      CourseSubtestRowSlot(
                        courseId: course.id,
                        assessmentRowsAvailable: view.assessmentRowsAvailable,
                        lessonId: entryLesson.id,
                        lessonPosition: entryLesson.position,
                      ),
                    ],
                    CourseDiplomaGateRowSlot(
                      courseId: course.id,
                      assessmentRowsAvailable: view.assessmentRowsAvailable,
                      errorText: _resolveCatalogText(
                        'course_lesson.assessment.load_failed',
                        view.textBundles,
                      ),
                      retryText: _resolveCatalogText(
                        'course_lesson.assessment.retry',
                        view.textBundles,
                      ),
                    ),
                  ],
                ),
              ),
            ),
          const AmbientClosureEmblem(key: _courseEntryClosureEmblemKey),
        ],
      ),
    );
  }
}

class _CourseTeacherTrustCard extends StatelessWidget {
  const _CourseTeacherTrustCard({required this.teacher});

  final CourseEntryTeacherIdentityData teacher;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final cs = theme.colorScheme;
    final imageUrl = teacher.profileImageUrl?.trim();
    return GlassCard(
      padding: const EdgeInsets.all(16),
      opacity: 0.16,
      borderRadius: BorderRadius.circular(22),
      borderColor: Colors.white.withValues(alpha: 0.16),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          ClipOval(
            child: SizedBox.square(
              dimension: 56,
              child: imageUrl == null || imageUrl.isEmpty
                  ? ColoredBox(
                      color: cs.primaryContainer.withValues(alpha: 0.44),
                      child: Icon(Icons.person_rounded, color: cs.primary),
                    )
                  : Image.network(
                      imageUrl,
                      fit: BoxFit.cover,
                      errorBuilder: (context, error, stackTrace) => ColoredBox(
                        color: cs.primaryContainer.withValues(alpha: 0.44),
                        child: Icon(Icons.person_rounded, color: cs.primary),
                      ),
                    ),
            ),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  teacher.displayName,
                  style: theme.textTheme.titleMedium?.copyWith(
                    fontWeight: FontWeight.w900,
                  ),
                ),
                if (teacher.shortBio.trim().isNotEmpty) ...[
                  const SizedBox(height: 5),
                  Text(
                    teacher.shortBio,
                    maxLines: 3,
                    overflow: TextOverflow.ellipsis,
                    style: theme.textTheme.bodyMedium,
                  ),
                ],
                const SizedBox(height: 8),
                TextButton.icon(
                  onPressed: () => context.push(teacher.profilePath),
                  icon: const Icon(Icons.person_search_rounded, size: 18),
                  label: const Text('Visa lärarprofil'),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _EntryLessonTile extends StatelessWidget {
  const _EntryLessonTile({
    required this.entryLesson,
    required this.hideCommerceText,
    required this.onOpenLesson,
  });

  final CourseEntryLessonShellData entryLesson;
  final bool hideCommerceText;
  final ValueChanged<String> onOpenLesson;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final cs = theme.colorScheme;
    final locked = entryLesson.availability.state == 'locked';
    final availabilityStatusLines = _lessonStatusLines(
      entryLesson,
      hideCommerceText,
    );

    return Opacity(
      opacity: locked ? 0.58 : 1,
      child: ListTile(
        leading: Icon(
          locked
              ? Icons.lock_outline_rounded
              : Icons.play_circle_outline_rounded,
          color: locked ? cs.onSurfaceVariant : cs.primary,
        ),
        title: Text(
          entryLesson.lessonTitle,
          style: locked
              ? theme.textTheme.titleMedium?.copyWith(
                  color: cs.onSurfaceVariant,
                )
              : null,
        ),
        subtitle: availabilityStatusLines.isEmpty
            ? null
            : Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  if (availabilityStatusLines.isNotEmpty) ...[
                    for (final line in availabilityStatusLines)
                      Text(
                        line,
                        style: theme.textTheme.bodySmall?.copyWith(
                          fontWeight: FontWeight.w600,
                          color: locked ? cs.onSurfaceVariant : cs.onSurface,
                        ),
                      ),
                  ],
                ],
              ),
        onTap: () {
          if (entryLesson.availability.canOpen) {
            onOpenLesson(entryLesson.id);
            return;
          }
          final message = availabilityStatusLines.join('\n').trim();
          if (message.isNotEmpty) {
            showSnack(context, message);
          }
        },
      ),
    );
  }
}

String? _backendPriceLabel(CourseEntryViewData view) {
  final pricingPrice = view.pricing?.formattedPrice;
  if (pricingPrice != null && pricingPrice.isNotEmpty) {
    return pricingPrice;
  }
  final coursePrice = view.course.formattedPrice;
  return coursePrice != null && coursePrice.isNotEmpty ? coursePrice : null;
}

String? _resolveCatalogText(String textId, List<TextBundle> textBundles) {
  try {
    return resolveText(textId, textBundles);
  } catch (_) {
    return null;
  }
}

List<String> _lessonStatusLines(
  CourseEntryLessonShellData entryLesson,
  bool hideCommerceText,
) {
  if (entryLesson.availability.state == 'locked') {
    final releaseLines = _lessonReleaseStatusLines(
      entryLesson.availability.lessonRelease,
      hideCommerce: hideCommerceText,
    );
    if (releaseLines.isNotEmpty) {
      return releaseLines;
    }
  }
  final statusLabel = _lessonStatusLabel(
    entryLesson.availability,
    hideCommerceText,
  );
  return statusLabel == null ? const <String>[] : <String>[statusLabel];
}

String? _lessonStatusLabel(
  CourseEntryLessonAvailabilityData availability,
  bool hideCommerceText,
) {
  final reasonText = availability.reasonText?.trim();
  if (reasonText != null &&
      hideCommerceText &&
      _containsCommerceCopy(reasonText)) {
    return null;
  }
  return reasonText == null || reasonText.isEmpty ? null : reasonText;
}

List<String> _lessonReleaseStatusLines(
  CourseAccessLessonReleaseProjection? release, {
  required bool hideCommerce,
}) {
  if (release == null ||
      !release.isLockedByDrip ||
      release.displayUnlockAt == null) {
    return const <String>[];
  }
  final lines = <String>[];
  final message = _commerceSafeRuntimeText(
    release.message,
    hideCommerce: hideCommerce,
  );
  if (message != null) {
    lines.add(message);
  }
  lines.add(_formatBackendDisplayUnlockAt(release.displayUnlockAt!));
  return List<String>.unmodifiable(lines);
}

String _formatBackendDisplayUnlockAt(DateTime displayUnlockAt) {
  final local = displayUnlockAt.toLocal();
  final year = local.year.toString().padLeft(4, '0');
  final month = local.month.toString().padLeft(2, '0');
  final day = local.day.toString().padLeft(2, '0');
  final hour = local.hour.toString().padLeft(2, '0');
  final minute = local.minute.toString().padLeft(2, '0');
  return '$year-$month-$day $hour:$minute';
}

String? _commerceSafeRuntimeText(String? text, {required bool hideCommerce}) {
  final trimmed = text?.trim();
  if (trimmed == null || trimmed.isEmpty) return null;
  if (hideCommerce && _containsCommerceCopy(trimmed)) return null;
  return trimmed;
}

bool _containsCommerceCopy(String text) {
  final lower = text.toLowerCase();
  return lower.contains('köp') ||
      lower.contains('pris') ||
      lower.contains('betal') ||
      lower.contains('abonnemang') ||
      lower.contains('prenumeration') ||
      lower.contains('medlemskap') ||
      lower.contains('checkout') ||
      lower.contains('purchase') ||
      lower.contains('payment') ||
      lower.contains('subscription');
}

class _CourseStatusLine extends StatelessWidget {
  const _CourseStatusLine({required this.icon, required this.text, this.style});

  final IconData icon;
  final String text;
  final TextStyle? style;

  @override
  Widget build(BuildContext context) {
    final cs = Theme.of(context).colorScheme;
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Icon(icon, size: 18, color: cs.onSurfaceVariant),
        const SizedBox(width: 8),
        Expanded(child: Text(text, style: style)),
      ],
    );
  }
}
