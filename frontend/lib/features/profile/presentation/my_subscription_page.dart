import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/features/payments/application/billing_providers.dart';
import 'package:aveli/features/payments/data/billing_api.dart';
import 'package:aveli/features/payments/presentation/seller_listing_choice.dart';
import 'package:aveli/shared/navigation/app_chrome_navigation.dart';
import 'package:aveli/shared/theme/ui_consts.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/shared/widgets/glass_card.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';

class MySubscriptionPage extends ConsumerStatefulWidget {
  const MySubscriptionPage({super.key});

  @override
  ConsumerState<MySubscriptionPage> createState() => _MySubscriptionPageState();
}

class _MySubscriptionPageState extends ConsumerState<MySubscriptionPage> {
  bool _canceling = false;

  bool get _busy => _canceling;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      unawaited(
        ref
            .read(authControllerProvider.notifier)
            .refreshEntryState()
            .catchError((_) => null),
      );
    });
  }

  Future<void> _confirmCancelSubscription(
    _SubscriptionCancelSurface surface,
  ) async {
    if (_busy) return;
    final theme = Theme.of(context);
    final shouldCancel = await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: Text(surface.confirmTitle),
        content: Text(surface.confirmBody),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(context).pop(false),
            child: const Text('Avbryt'),
          ),
          FilledButton(
            onPressed: () => Navigator.of(context).pop(true),
            style: FilledButton.styleFrom(
              foregroundColor: theme.colorScheme.onError,
              backgroundColor: theme.colorScheme.error,
            ),
            child: Text(surface.confirmCta),
          ),
        ],
      ),
    );
    if (shouldCancel != true || !mounted) return;
    await _cancelSubscription(surface);
  }

  Future<void> _cancelSubscription(_SubscriptionCancelSurface surface) async {
    if (_busy) return;
    setState(() => _canceling = true);

    var cancellationSubmitted = false;
    try {
      final api = ref.read(billingApiProvider);
      final result = await switch (surface.provider) {
        SubscriptionProviderKind.stripe => api.cancelSubscription(),
        SubscriptionProviderKind.storeKit => api.submitStoreKitCancelIntent(),
        SubscriptionProviderKind.googlePlay =>
          api.submitGooglePlayCancelIntent(),
        _ => Future<SubscriptionCancelResult>.value(
          const SubscriptionCancelResult(
            message: 'Medlemskapet kan inte avslutas automatiskt just nu.',
          ),
        ),
      };
      cancellationSubmitted = true;
      await ref.read(authControllerProvider.notifier).refreshEntryState();
      if (!mounted) return;
      ScaffoldMessenger.of(
        context,
      ).showSnackBar(SnackBar(content: Text(result.message)));
    } catch (error, stackTrace) {
      if (!mounted) return;
      final failure = AppFailure.from(error, stackTrace);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(
            cancellationSubmitted
                ? 'Avslutningen skickades, men medlemsstatusen kunde inte hämtas. Försök igen om en stund.'
                : failure.message,
          ),
        ),
      );
    } finally {
      if (mounted) {
        setState(() => _canceling = false);
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    final colorScheme = Theme.of(context).colorScheme;
    final entryState = ref.watch(authControllerProvider).entryState;
    final lifecycleSurface = _MembershipLifecycleSurface.fromEntryState(
      entryState,
    );
    final cancelSurface = lifecycleSurface.cancelSurface;

    return AppScaffold(
      title: 'Mitt medlemskap',
      showHomeAction: false,
      actions: const [AppChromeNavIconButton(item: AppChromeNavItem.home)],
      body: SingleChildScrollView(
        padding: const EdgeInsets.all(16),
        child: GlassCard(
          padding: const EdgeInsets.all(20),
          opacity: 0.2,
          borderRadius: BorderRadius.circular(20),
          borderColor: Colors.white.withValues(alpha: 0.18),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(
                'Medlemskap Aveli',
                style: t.titleLarge?.copyWith(fontWeight: FontWeight.w800),
              ),
              const SizedBox(height: 12),
              Text(
                'Här ser du medlemsstatus, betalning och hur länge åtkomsten gäller.',
                style: t.bodyMedium,
              ),
              const SizedBox(height: 20),
              Text(
                lifecycleSurface.title,
                style: t.titleMedium?.copyWith(fontWeight: FontWeight.w700),
              ),
              const SizedBox(height: 8),
              Text(lifecycleSurface.body, style: t.bodyMedium),
              const SellerVisibilityEntry(),
              if (lifecycleSurface.timingRows.isNotEmpty) ...[
                const SizedBox(height: 12),
                Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    for (final row in lifecycleSurface.timingRows)
                      Padding(
                        padding: const EdgeInsets.only(bottom: 4),
                        child: Text(
                          row,
                          style: t.bodyMedium?.copyWith(
                            fontWeight: FontWeight.w600,
                          ),
                        ),
                      ),
                  ],
                ),
              ],
              if (lifecycleSurface.showCheckoutAction) ...[
                const SizedBox(height: 20),
                GradientButton.icon(
                  onPressed: _busy
                      ? null
                      : () {
                          final location = lifecycleSurface.checkoutLocation;
                          context.go(
                            RoutePath.hasInvitationMembershipChoice(
                                  GoRouterState.of(context).uri,
                                )
                                ? RoutePath.withInvitationMembershipChoice(
                                    location,
                                  )
                                : location,
                          );
                        },
                  gradient: kBrandBluePurpleGradient,
                  padding: const EdgeInsets.symmetric(
                    horizontal: 14,
                    vertical: 10,
                  ),
                  borderRadius: BorderRadius.circular(12),
                  icon: const Icon(Icons.payment_rounded),
                  label: Text(
                    lifecycleSurface.checkoutCta,
                    style: const TextStyle(fontWeight: FontWeight.w800),
                  ),
                ),
              ],
              if (cancelSurface != null) ...[
                const SizedBox(height: 12),
                FilledButton.icon(
                  onPressed: cancelSurface.enabled && !_busy
                      ? () => _confirmCancelSubscription(cancelSurface)
                      : null,
                  style: cancelSurface.destructive
                      ? FilledButton.styleFrom(
                          foregroundColor: colorScheme.onError,
                          backgroundColor: colorScheme.error,
                          disabledForegroundColor: colorScheme.onSurface
                              .withValues(alpha: 0.38),
                        )
                      : null,
                  icon: _canceling
                      ? SizedBox(
                          width: 18,
                          height: 18,
                          child: CircularProgressIndicator(
                            strokeWidth: 2,
                            color: cancelSurface.destructive
                                ? colorScheme.onError
                                : colorScheme.onPrimary,
                          ),
                        )
                      : Icon(cancelSurface.icon),
                  label: Text(cancelSurface.cta),
                ),
              ],
              if (lifecycleSurface.supportText != null) ...[
                const SizedBox(height: 12),
                Text(
                  lifecycleSurface.supportText!,
                  style: t.bodySmall?.copyWith(
                    color: colorScheme.onSurface.withValues(alpha: 0.72),
                  ),
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }
}

enum SubscriptionProviderKind {
  stripe,
  storeKit,
  googlePlay,
  unsupported,
  none,
}

class _MembershipLifecycleSurface {
  const _MembershipLifecycleSurface({
    required this.title,
    required this.body,
    required this.showCheckoutAction,
    this.checkoutCta = 'Teckna medlemskap',
    this.checkoutLocation = RoutePath.checkoutMembership,
    this.timingRows = const [],
    this.cancelSurface,
    this.supportText,
  });

  final String title;
  final String body;
  final bool showCheckoutAction;
  final String checkoutCta;
  final String checkoutLocation;
  final List<String> timingRows;
  final _SubscriptionCancelSurface? cancelSurface;
  final String? supportText;

  factory _MembershipLifecycleSurface.fromEntryState(EntryState? entryState) {
    if (entryState == null) {
      return const _MembershipLifecycleSurface(
        title: 'Hämtar medlemsstatus',
        body: 'Hämtar medlemsstatus.',
        showCheckoutAction: false,
      );
    }

    final membership = entryState.membership;
    if (membership == null) {
      return const _MembershipLifecycleSurface(
        title: 'Medlemskapet kan inte visas',
        body: 'Medlemskapet kan inte visas just nu. Försök igen om en stund.',
        showCheckoutAction: false,
        supportText: 'Kontakta support om problemet kvarstår.',
      );
    }

    if (entryState.isFreeMembership) {
      return _MembershipLifecycleSurface(
        title: 'Medlemskap utan kostnad',
        body:
            'Medlemskapet kostar inget, har inget slutdatum och debiteras aldrig. Det finns ingen prenumeration att avsluta.',
        showCheckoutAction: membership.canPurchase,
        checkoutCta: 'Uppgradera medlemskapet',
      );
    }

    final lifecycleState = membership.lifecycleState;
    if (_hasPendingCancelConfirmation(membership)) {
      return _MembershipLifecycleSurface(
        title: 'Avslutning skickad',
        body: _pendingCancelBody(membership),
        showCheckoutAction: membership.canReactivate,
        checkoutCta: 'Återaktivera medlemskap',
        checkoutLocation: Uri(
          path: RoutePath.checkoutMembership,
          queryParameters: {'flow': 'reactivation'},
        ).toString(),
        timingRows: _pendingCancelTimingRows(membership),
        supportText: membership.canReactivate
            ? null
            : 'Du behöver inte göra något mer.',
      );
    }

    final cancelSurface = _SubscriptionCancelSurface.fromMembership(membership);
    return switch (lifecycleState) {
      EntryMembershipLifecycleState.active => _MembershipLifecycleSurface(
        title: 'Aktivt medlemskap',
        body: _activeMembershipBody(membership),
        showCheckoutAction: membership.canPurchase,
        checkoutCta: 'Uppgradera medlemskapet',
        timingRows: _activeTimingRows(membership),
        cancelSurface: cancelSurface,
        supportText: cancelSurface == null && !membership.canPurchase
            ? 'Det här medlemskapet kan inte avslutas automatiskt från appen.'
            : null,
      ),
      EntryMembershipLifecycleState.pastDue => _MembershipLifecycleSurface(
        title: 'Problem med betalningen',
        body:
            'Vi kunde inte genomföra den senaste betalningen. Uppdatera betalningen för att behålla åtkomsten.',
        showCheckoutAction: true,
        checkoutCta: 'Åtgärda betalning',
        timingRows: _activeUntilTimingRows(membership),
        cancelSurface: cancelSurface,
      ),
      EntryMembershipLifecycleState.canceledActiveUntilExpiry =>
        _MembershipLifecycleSurface(
          title: 'Medlemskapet avslutas',
          body: _canceledMembershipBody(membership),
          showCheckoutAction: membership.canReactivate,
          checkoutCta: 'Återaktivera medlemskap',
          checkoutLocation: Uri(
            path: RoutePath.checkoutMembership,
            queryParameters: {'flow': 'reactivation'},
          ).toString(),
          timingRows: _canceledTimingRows(membership),
        ),
      EntryMembershipLifecycleState.expired => _MembershipLifecycleSurface(
        title: 'Medlemskapet har avslutats',
        body:
            'Medlemskapet har avslutats. Ingen aktiv åtkomst. Teckna medlemskap för att få åtkomst igen.',
        showCheckoutAction: membership.canPurchase,
      ),
      EntryMembershipLifecycleState.none => _MembershipLifecycleSurface(
        title: 'Inget medlemskap',
        body:
            'Du har inget aktivt medlemskap. Teckna medlemskap för att få åtkomst till appen.',
        showCheckoutAction: membership.canPurchase,
      ),
      _ => const _MembershipLifecycleSurface(
        title: 'Medlemskapet kan inte visas',
        body: 'Medlemskapet kan inte visas just nu. Försök igen om en stund.',
        showCheckoutAction: false,
        supportText: 'Kontakta support om statusen inte uppdateras.',
      ),
    };
  }
}

class _SubscriptionCancelSurface {
  const _SubscriptionCancelSurface({
    required this.provider,
    required this.enabled,
    required this.title,
    required this.body,
    required this.cta,
    required this.confirmTitle,
    required this.confirmBody,
    required this.confirmCta,
    required this.icon,
    this.destructive = true,
  });

  final SubscriptionProviderKind provider;
  final bool enabled;
  final String title;
  final String body;
  final String cta;
  final String confirmTitle;
  final String confirmBody;
  final String confirmCta;
  final IconData icon;
  final bool destructive;

  static _SubscriptionCancelSurface? fromMembership(
    EntryMembership? membership,
  ) {
    final provider = _providerKindFor(membership);
    return switch (provider) {
      SubscriptionProviderKind.stripe => _SubscriptionCancelSurface(
        provider: SubscriptionProviderKind.stripe,
        enabled: true,
        title: 'Stoppa kommande förnyelser',
        body:
            'Avsluta medlemskapet vid periodens slut. Du behåller åtkomsten fram till dess.',
        cta: 'Avsluta vid periodens slut',
        confirmTitle: 'Avsluta medlemskapet?',
        confirmBody: _stripeCancelConfirmBody(membership),
        confirmCta: 'Avsluta vid periodens slut',
        icon: Icons.cancel_schedule_send_rounded,
      ),
      SubscriptionProviderKind.storeKit => const _SubscriptionCancelSurface(
        provider: SubscriptionProviderKind.storeKit,
        enabled: true,
        title: 'Hantera App Store-abonnemang',
        body:
            'Det här medlemskapet hanteras i App Store. Följ vägledningen för att avsluta där.',
        cta: 'Visa App Store-vägledning',
        confirmTitle: 'App Store hanterar abonnemanget',
        confirmBody:
            'Vill du öppna vägledningen för att avsluta medlemskapet i App Store? Aveli ändrar inte ditt Apple-konto.',
        confirmCta: 'Visa vägledning',
        icon: Icons.phone_iphone_rounded,
        destructive: false,
      ),
      SubscriptionProviderKind.googlePlay => const _SubscriptionCancelSurface(
        provider: SubscriptionProviderKind.googlePlay,
        enabled: true,
        title: 'Hantera Google Play-abonnemang',
        body:
            'Det här medlemskapet hanteras i Google Play. Följ vägledningen för att avsluta där.',
        cta: 'Visa Google Play-vägledning',
        confirmTitle: 'Google Play hanterar abonnemanget',
        confirmBody:
            'Vill du öppna vägledningen för att avsluta medlemskapet i Google Play? Aveli ändrar inte ditt Google-konto.',
        confirmCta: 'Visa vägledning',
        icon: Icons.android_rounded,
        destructive: false,
      ),
      SubscriptionProviderKind.none ||
      SubscriptionProviderKind.unsupported => null,
    };
  }

  static SubscriptionProviderKind _providerKindFor(
    EntryMembership? membership,
  ) {
    if (membership == null) {
      return SubscriptionProviderKind.none;
    }
    final lifecycleState = membership.lifecycleState;
    if (lifecycleState != EntryMembershipLifecycleState.active &&
        lifecycleState != EntryMembershipLifecycleState.pastDue) {
      return SubscriptionProviderKind.none;
    }
    final provider = (membership.provider ?? '').trim().toLowerCase();
    final source = (membership.source ?? '').trim().toLowerCase();
    final subscriptionId = (membership.providerSubscriptionId ?? '').trim();
    if (membership.canCancelAtPeriodEnd &&
        (subscriptionId.startsWith('sub_') ||
            (provider == 'stripe' && subscriptionId.isNotEmpty))) {
      return SubscriptionProviderKind.stripe;
    }
    if (provider == 'apple_iap' ||
        provider == 'storekit' ||
        provider == 'ios') {
      return SubscriptionProviderKind.storeKit;
    }
    if (provider == 'google_play_billing' ||
        provider == 'google_play' ||
        provider == 'android') {
      return SubscriptionProviderKind.googlePlay;
    }
    if (source == 'purchase') {
      return SubscriptionProviderKind.unsupported;
    }
    return SubscriptionProviderKind.unsupported;
  }
}

bool _hasPendingCancelConfirmation(EntryMembership membership) {
  return membership.cancelRequestState ==
          EntryMembershipCancelRequestState.pendingProviderConfirmation ||
      membership.futureBillingState ==
          EntryMembershipFutureBillingState.cancelPendingProviderConfirmation;
}

String _activeMembershipBody(EntryMembership membership) {
  if (membership.futureBillingState ==
      EntryMembershipFutureBillingState.renews) {
    return 'Ditt medlemskap är aktivt och förnyas automatiskt.';
  }
  if (membership.futureBillingState ==
      EntryMembershipFutureBillingState.unknown) {
    return 'Ditt medlemskap är aktivt. Vi kan inte visa nästa debitering just nu.';
  }
  return 'Ditt medlemskap är aktivt.';
}

String _pendingCancelBody(EntryMembership membership) {
  if (membership.futureBillingState ==
      EntryMembershipFutureBillingState.noMoreBilling) {
    return 'Avslutningen är mottagen. Ingen ytterligare debitering kommer att ske. Du har fortsatt åtkomst till medlemsperiodens slut. Statusen uppdateras automatiskt.';
  }
  return 'Avslutningen är mottagen. Du har fortsatt åtkomst till medlemsperiodens slut. Statusen uppdateras automatiskt.';
}

const _nyfikenContinuationSentence =
    'När den betalda perioden är slut får du välja att fortsätta som Nyfiken utan kostnad.';

String _stripeCancelConfirmBody(EntryMembership? membership) {
  final accessEndsAt = _accessEndsAt(membership);
  final until = accessEndsAt == null
      ? 'periodens slut'
      : _formatDate(accessEndsAt);
  return 'Du behåller åtkomsten till $until. Efter det förnyas medlemskapet inte igen och du debiteras inte mer. $_nyfikenContinuationSentence';
}

String _canceledMembershipBody(EntryMembership? membership) {
  final accessEndsAt = _accessEndsAt(membership);
  if (accessEndsAt == null) {
    return 'Ingen ytterligare debitering kommer att ske. $_nyfikenContinuationSentence';
  }
  return 'Ingen ytterligare debitering kommer att ske. Du har fortsatt åtkomst till ${_formatDate(accessEndsAt)}. $_nyfikenContinuationSentence';
}

List<String> _activeTimingRows(EntryMembership membership) {
  return [
    if (membership.lastRenewedAt != null)
      'Senast förnyad ${_formatDate(membership.lastRenewedAt!)}',
    ..._activeUntilTimingRows(membership),
    if (membership.nextBillingAt != null)
      'Nästa debitering ${membership.nextBillingDisplay ?? _formatDate(membership.nextBillingAt!)}',
  ];
}

List<String> _activeUntilTimingRows(EntryMembership membership) {
  final accessEndsAt = _accessEndsAt(membership);
  return [if (accessEndsAt != null) 'Aktiv till ${_formatDate(accessEndsAt)}'];
}

List<String> _pendingCancelTimingRows(EntryMembership membership) {
  final effectiveAt = membership.cancelEffectiveAt ?? _accessEndsAt(membership);
  return [
    if (effectiveAt != null) 'Medlemsperiod till ${_formatDate(effectiveAt)}',
  ];
}

List<String> _canceledTimingRows(EntryMembership membership) {
  final accessEndsAt = _accessEndsAt(membership);
  return [
    if (accessEndsAt != null)
      'Du har fortsatt åtkomst till ${_formatDate(accessEndsAt)}',
  ];
}

DateTime? _accessEndsAt(EntryMembership? membership) {
  return membership?.accessEndsAt ?? membership?.expiresAt;
}

String _formatDate(DateTime value) {
  final local = value.toLocal();
  final month = local.month.toString().padLeft(2, '0');
  final day = local.day.toString().padLeft(2, '0');
  return '${local.year}-$month-$day';
}
