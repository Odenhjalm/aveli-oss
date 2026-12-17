import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/core/release/learner_release_ui_policy.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/features/auth/application/user_access_provider.dart';
import 'package:aveli/features/courses/application/course_providers.dart';
import 'package:aveli/features/gift_cards/data/gift_card_api.dart';
import 'package:aveli/features/gift_cards/presentation/gift_purchase_button.dart';
import 'package:aveli/features/paywall/application/checkout_flow.dart';
import 'package:aveli/features/paywall/data/checkout_api.dart';
import 'package:aveli/shared/navigation/hosted_checkout_redirect.dart';
import 'package:aveli/shared/utils/money.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';

const double _paywallCtaButtonMaxWidth = 320;

class PaywallPrompt extends ConsumerWidget {
  const PaywallPrompt({super.key, required this.courseId});

  final String courseId;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final releasePolicy = ref.watch(learnerReleaseUiPolicyProvider);
    final config = ref.watch(appConfigProvider);
    if (releasePolicy.hideCheckout || config.isIosOrientedRuntime) {
      return const _FreeLearnerLockedState();
    }
    final summary = ref.watch(courseByIdProvider(courseId));
    final access = ref.watch(userAccessProvider);
    final isAuthenticated = access.isAuthenticated;

    return summary.when(
      data: (course) => _PaywallBody(
        courseId: courseId,
        courseTitle: course?.title,
        coursePrice: course?.priceCents,
        courseIsPurchasable: course?.purchasable,
        courseSlug: course?.slug,
        isAuthenticated: isAuthenticated,
      ),
      loading: () => const Center(child: CircularProgressIndicator()),
      error: (error, _) => _PaywallBody(
        courseId: courseId,
        courseTitle: _friendlyTitle(error),
        isAuthenticated: isAuthenticated,
      ),
    );
  }

  String? _friendlyTitle(Object error) {
    if (error is AppFailure && error.message.isNotEmpty) {
      return error.message;
    }
    return null;
  }
}

class _PaywallBody extends ConsumerStatefulWidget {
  const _PaywallBody({
    required this.courseId,
    this.courseTitle,
    this.coursePrice,
    this.courseIsPurchasable,
    this.courseSlug,
    required this.isAuthenticated,
  });

  final String courseId;
  final String? courseTitle;
  final int? coursePrice;
  final bool? courseIsPurchasable;
  final String? courseSlug;
  final bool isAuthenticated;

  @override
  ConsumerState<_PaywallBody> createState() => _PaywallBodyState();
}

class _PaywallBodyState extends ConsumerState<_PaywallBody> {
  bool _startingCheckout = false;

  Future<void> _startCourseCheckout() async {
    if (_startingCheckout) return;
    if (ref.read(learnerReleaseUiPolicyProvider).hideCheckout) return;
    final slug = widget.courseSlug;
    if (slug == null || slug.isEmpty) return;
    final returnPath = _currentLocation(context);
    setState(() => _startingCheckout = true);
    try {
      final api = ref.read(checkoutApiProvider);
      final launch = await api.createCourseCheckout(slug: slug);
      ref.read(checkoutContextProvider.notifier).state = CheckoutContext(
        type: CheckoutItemType.course,
        courseSlug: slug,
        courseTitle: widget.courseTitle,
        returnPath: returnPath,
      );
      ref
          .read(checkoutRedirectStateProvider.notifier)
          .state = CheckoutRedirectState(
        status: CheckoutRedirectStatus.processing,
        sessionId: launch.sessionId,
        orderId: launch.orderId,
      );
      if (!mounted) return;
      await redirectToHostedCheckout(launch.url);
    } catch (error, stackTrace) {
      if (!mounted) return;
      final failure = AppFailure.from(error, stackTrace);
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text(failure.message)));
    } finally {
      if (mounted) {
        setState(() => _startingCheckout = false);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final priceLabel =
        widget.coursePrice != null && widget.courseIsPurchasable == true
        ? formatCoursePriceFromOre(
            amountOre: widget.coursePrice!,
            debugContext: widget.courseSlug == null
                ? 'PaywallPrompt'
                : 'slug=${widget.courseSlug}',
          )
        : null;
    final title = _runtimeText(widget.courseTitle);

    return Center(
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 460),
        child: Card(
          margin: const EdgeInsets.symmetric(horizontal: 20),
          child: Padding(
            padding: const EdgeInsets.all(24),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                if (title != null) ...[
                  Text(
                    title,
                    style: theme.textTheme.headlineSmall?.copyWith(
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                  const SizedBox(height: 8),
                ],
                Text(
                  'Den här delen av kursen kräver full åtkomst. '
                  'Köp kursen eller logga in för att fortsätta.',
                  style: theme.textTheme.bodyMedium,
                ),
                if (priceLabel != null) ...[
                  const SizedBox(height: 6),
                  Text(
                    'Pris: $priceLabel',
                    style: theme.textTheme.bodyMedium?.copyWith(
                      color: theme.colorScheme.primary,
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                ],
                const SizedBox(height: 18),
                Align(
                  alignment: Alignment.center,
                  child: ConstrainedBox(
                    constraints: const BoxConstraints(
                      maxWidth: _paywallCtaButtonMaxWidth,
                    ),
                    child: GradientButton(
                      onPressed:
                          widget.isAuthenticated &&
                              widget.courseSlug != null &&
                              widget.courseIsPurchasable == true &&
                              !_startingCheckout
                          ? _startCourseCheckout
                          : null,
                      child: _startingCheckout
                          ? const SizedBox(
                              width: 18,
                              height: 18,
                              child: CircularProgressIndicator(strokeWidth: 2),
                            )
                          : const Text('Köp kursen'),
                    ),
                  ),
                ),
                if (widget.courseSlug != null)
                  GiftPurchaseButton(
                    kind: GiftProductKind.course,
                    productId: widget.courseSlug!,
                    purchaseActionAvailable: widget.courseIsPurchasable == true,
                    busy: _startingCheckout,
                    maxWidth: _paywallCtaButtonMaxWidth,
                  ),
                if (!widget.isAuthenticated) ...[
                  const SizedBox(height: 12),
                  Row(
                    children: [
                      Expanded(
                        child: OutlinedButton(
                          onPressed: () {
                            final location = _currentLocation(context);
                            context.goNamed(
                              AppRoute.login,
                              queryParameters: {'redirect': location},
                            );
                          },
                          child: const Text('Logga in'),
                        ),
                      ),
                    ],
                  ),
                ] else if (widget.courseSlug != null) ...[
                  const SizedBox(height: 12),
                  Row(
                    children: [
                      Expanded(
                        child: OutlinedButton(
                          onPressed: () {
                            context.goNamed(
                              AppRoute.course,
                              pathParameters: {'slug': widget.courseSlug!},
                            );
                          },
                          child: const Text('Öppna kursöversikten'),
                        ),
                      ),
                    ],
                  ),
                ],
                const SizedBox(height: 12),
                Text(
                  'Efter betalningen uppdaterar appen din session. Åtkomst låses upp först när köpet har bekräftats.',
                  style: theme.textTheme.bodySmall,
                ),
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class _FreeLearnerLockedState extends StatelessWidget {
  const _FreeLearnerLockedState();

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Center(
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 460),
        child: Card(
          margin: const EdgeInsets.symmetric(horizontal: 20),
          child: Padding(
            padding: const EdgeInsets.all(24),
            child: Text(
              'Den här delen är inte tillgänglig i appen just nu.',
              style: theme.textTheme.bodyMedium,
              textAlign: TextAlign.center,
            ),
          ),
        ),
      ),
    );
  }
}

String _currentLocation(BuildContext context) {
  try {
    return GoRouterState.of(context).uri.toString();
  } catch (_) {
    return '/';
  }
}

String? _runtimeText(Object? value) {
  if (value is! String) return null;
  final text = value.trim();
  return text.isEmpty ? null : text;
}
