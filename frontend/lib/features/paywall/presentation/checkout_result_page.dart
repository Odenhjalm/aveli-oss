import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/core/routing/auth_redirect.dart';
import 'package:aveli/core/consent/consent_service.dart';
import 'package:aveli/features/paywall/application/checkout_flow.dart';
import 'package:aveli/features/paywall/data/checkout_api.dart';
import 'package:aveli/shared/theme/ui_consts.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';

const double _checkoutResultCtaMaxWidth = 320;

class CheckoutResultPage extends ConsumerWidget {
  const CheckoutResultPage({super.key, required this.success});
  final bool success;
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final uri = GoRouterState.of(context).uri;
    if (!hasConsistentReceiptReferences(uri)) {
      return const AppScaffold(
        title: 'Köpet kunde inte verifieras',
        body: Center(
          child: Text(
            'Köplänken innehåller motstridiga uppgifter. Öppna dina köp från Aveli.',
          ),
        ),
      );
    }
    final identity = ref.watch(authSessionScopeProvider);
    return _CheckoutResult(
      key: ValueKey((uri, success, identity)),
      uri: uri,
      success: success,
      identity: identity,
    );
  }
}

class _CheckoutResult extends ConsumerStatefulWidget {
  const _CheckoutResult({
    super.key,
    required this.uri,
    required this.success,
    required this.identity,
  });
  final Uri uri;
  final bool success;
  final AuthSessionScope identity;
  @override
  ConsumerState<_CheckoutResult> createState() => _CheckoutResultPageState();
}

class _CheckoutResultPageState extends ConsumerState<_CheckoutResult> {
  bool _isRefreshing = true;
  String? _message;
  String? _title;
  PurchaseReceipt? _receipt;
  Timer? _timer;
  int _retryCount = 0;
  bool _manualCheckAvailable = true;
  bool _usePurchaseReceipt = false;
  bool get _current =>
      mounted && ref.read(authSessionScopeProvider) == widget.identity;
  String? get _session => _nonEmpty(widget.uri.queryParameters['session_id']);
  String? get _order =>
      _nonEmpty(widget.uri.queryParameters['purchase_order_id']) ??
      _nonEmpty(widget.uri.queryParameters['order_id']);

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (!mounted) return;
      unawaited(_refreshBootstrap());
    });
  }

  @override
  Widget build(BuildContext context) {
    final textTheme = Theme.of(context).textTheme;
    final sessionId = _session;
    final orderId = _order;
    return AppScaffold(
      title: '',
      disableBack: true,
      showHomeAction: false,
      useBasePage: false,
      contentPadding: EdgeInsets.zero,
      body: Center(
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 420),
          child: Padding(
            padding: p16,
            child: Card(
              child: Padding(
                padding: const EdgeInsets.all(24),
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    if (_isRefreshing) ...[
                      const Center(child: CircularProgressIndicator()),
                      gap24,
                      Text(
                        widget.success
                            ? 'Bekräftar din betalning...'
                            : 'Uppdaterar ditt konto...',
                        textAlign: TextAlign.center,
                        style: textTheme.bodyLarge,
                      ),
                    ] else ...[
                      Text(
                        _title ?? 'Ditt köp',
                        textAlign: TextAlign.center,
                        style: textTheme.headlineSmall?.copyWith(
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                      gap16,
                      Text(
                        _message ??
                            'Appen väntar på betalningsbekräftelse innan åtkomst uppdateras.',
                        textAlign: TextAlign.center,
                        style: textTheme.bodyMedium,
                      ),
                      if (sessionId != null || orderId != null) ...[
                        gap16,
                        if (sessionId != null)
                          Text(
                            'Betalningsreferens: $sessionId',
                            textAlign: TextAlign.center,
                            style: textTheme.bodySmall,
                          ),
                        if (orderId != null)
                          Text(
                            'Orderreferens: $orderId',
                            textAlign: TextAlign.center,
                            style: textTheme.bodySmall,
                          ),
                      ],
                      if (_receipt?.status != PurchaseReceiptStatus.fulfilled)
                        TextButton(
                          onPressed: () => context.go(RoutePath.home),
                          child: const Text('Till Aveli'),
                        ),
                      if (_receipt?.status == PurchaseReceiptStatus.fulfilled)
                        FilledButton(
                          onPressed: () {
                            final slug = _receipt!.courseSlug;
                            context.go(
                              slug == null
                                  ? RoutePath.journey
                                  : '/course/${Uri.encodeComponent(slug)}',
                            );
                          },
                          child: Text(
                            _receipt!.courseSlug == null
                                ? 'Öppna mina kurser'
                                : 'Öppna kursen',
                          ),
                        ),
                      gap24,
                      Align(
                        alignment: Alignment.center,
                        child: ConstrainedBox(
                          constraints: const BoxConstraints(
                            maxWidth: _checkoutResultCtaMaxWidth,
                          ),
                          child: GradientButton(
                            onPressed: !_manualCheckAvailable
                                ? null
                                : () {
                                    _retryCount = 0;
                                    _refreshBootstrap();
                                  },
                            gradient: kBrandBluePurpleGradient,
                            padding: const EdgeInsets.symmetric(
                              horizontal: 14,
                              vertical: 10,
                            ),
                            borderRadius: BorderRadius.circular(12),
                            child: const Text(
                              'Kontrollera igen',
                              style: TextStyle(fontWeight: FontWeight.w800),
                            ),
                          ),
                        ),
                      ),
                    ],
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }

  Future<void> _refreshBootstrap() async {
    if (!_current) return;
    _timer?.cancel();
    setState(() {
      _isRefreshing = true;
      _message = null;
      _receipt = null;
    });
    final api = ref.read(checkoutApiProvider);
    final sessionId = _session;
    final orderId = _order;
    try {
      if (_usePurchaseReceipt ||
          (sessionId == null && orderId != null) ||
          widget.uri.queryParameters.containsKey('purchase_order_id')) {
        await _readPurchase(api, sessionId, orderId);
        return;
      }
      if (!widget.success || sessionId == null) {
        _finish(
          widget.success
              ? 'Köpet kan inte verifieras här'
              : 'Du lämnade kassan',
          widget.success
              ? 'Betalningsreferensen saknas.'
              : 'Du kan kontrollera dina köp under Mina kurser.',
        );
        return;
      }
      if (!widget.identity.isAuthenticated) {
        await ref.read(authControllerProvider.notifier).loadSession();
        if (!_current) return;
      }
      final resolution = await api.resolveMembershipCheckout(
        sessionId: sessionId,
        orderId: orderId,
      );
      if (!_current) return;
      if (resolution.sessionId != sessionId ||
          (orderId != null && resolution.orderId != orderId)) {
        throw const FormatException('Fel betalningsreferens');
      }
      if (resolution.isPending) {
        _scheduleRetry(resolution.retryDelay);
        return;
      }
      final canceled = resolution.isCanceledLike;
      ref
          .read(checkoutRedirectStateProvider.notifier)
          .state = CheckoutRedirectState(
        status: canceled
            ? CheckoutRedirectStatus.canceled
            : CheckoutRedirectStatus.success,
        sessionId: sessionId,
        orderId: resolution.orderId,
      );
      if (!canceled) {
        unawaited(
          ref
              .read(consentServiceProvider.notifier)
              .trackPurchase(
                orderId: resolution.orderId,
                amountMinorUnits: resolution.amountTotalMinorUnits,
                currency: resolution.currency,
              ),
        );
        final auth = ref.read(authControllerProvider.notifier);
        if (widget.identity.isAuthenticated) {
          await auth.refreshEntryState();
        } else {
          await auth.loadSession();
        }
      }
      _finish(
        canceled ? 'Kassan är avslutad' : 'Betalningen är bekräftad',
        canceled
            ? 'Betalningen slutfördes inte.'
            : 'Ditt medlemskap har kontrollerats.',
      );
    } on CheckoutResolutionException catch (error) {
      if (!_current) return;
      if (error.isUnsupportedCheckoutType && !_usePurchaseReceipt) {
        _usePurchaseReceipt = true;
        await _refreshBootstrap();
      } else if (error.statusCode == 503 || error.statusCode == 429) {
        _scheduleRetry(error.retryAfter);
      } else {
        _finish('Köpet kunde inte verifieras', error.message);
      }
    } catch (error, stack) {
      if (_current) {
        _finish(
          'Köpet kunde inte verifieras',
          AppFailure.from(error, stack).message,
        );
      }
    }
  }

  Future<void> _readPurchase(
    CheckoutApi api,
    String? session,
    String? order,
  ) async {
    final receipt = await api.readPurchaseReceipt(
      orderId: order,
      sessionId: session,
    );
    if (!_current) return;
    _receipt = receipt;
    switch (receipt.status) {
      case PurchaseReceiptStatus.fulfilled:
        unawaited(
          ref
              .read(consentServiceProvider.notifier)
              .trackPurchase(
                orderId: receipt.orderId,
                amountMinorUnits: receipt.amountCents,
                currency: receipt.currency,
              ),
        );
        _finish('Betalningen är bekräftad', 'Dina kurser är tillgängliga.');
      case PurchaseReceiptStatus.pending:
        if (widget.success) {
          _scheduleRetry(null);
        } else {
          _finish('Du lämnade kassan', 'Köpet är ännu inte bekräftat.');
        }
      case PurchaseReceiptStatus.review:
        _finish(
          'Betalningen har mottagits',
          'Kursåtkomsten behöver kontrolleras. Betala inte igen. Kontakta support med orderreferensen.',
        );
      case PurchaseReceiptStatus.refunded:
        _finish('Köpet är återbetalat', 'Återbetalningen är registrerad.');
      case PurchaseReceiptStatus.failed:
      case PurchaseReceiptStatus.canceled:
        _finish(
          'Betalningen slutfördes inte',
          'Ingen leverans har bekräftats för denna order.',
        );
    }
  }

  void _finish(String title, String message) {
    if (!_current) return;
    setState(() {
      _title = title;
      _message = message;
      _isRefreshing = false;
    });
  }

  void _scheduleRetry(Duration? retryAfter) {
    const backoff = [2, 4, 8];
    if (_retryCount >= backoff.length ||
        (retryAfter != null && retryAfter > const Duration(seconds: 30))) {
      if (retryAfter != null && retryAfter > Duration.zero) {
        _manualCheckAvailable = false;
        _timer = Timer(retryAfter, () {
          if (_current) setState(() => _manualCheckAvailable = true);
        });
      }
      _finish(
        'Vi väntar på betalningsbekräftelse',
        'Kontrollera köpstatus igen senare. Du behöver inte göra ett nytt köp.',
      );
      return;
    }
    final base = Duration(seconds: backoff[_retryCount++]);
    final delay = retryAfter != null && retryAfter > base ? retryAfter : base;
    _timer = Timer(delay, () {
      if (_current) unawaited(_refreshBootstrap());
    });
  }

  String? _nonEmpty(String? value) {
    if (value == null || value.trim().isEmpty) return null;
    return value;
  }
}
