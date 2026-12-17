import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/discovery/application/discovery_providers.dart';
import 'package:aveli/features/discovery/data/discovery_repository.dart';
import 'package:aveli/features/offers/navigation/special_offer_navigation.dart';
import 'package:aveli/features/offers/presentation/special_offer_price_breakdown.dart';
import 'package:aveli/features/paywall/application/checkout_flow.dart';
import 'package:aveli/features/paywall/data/checkout_api.dart';
import 'package:aveli/shared/navigation/hosted_checkout_redirect.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';

typedef AcquisitionHostedCheckoutRedirect = Future<void> Function(String url);

final specialOfferAcquisitionHostedCheckoutRedirectProvider =
    Provider<AcquisitionHostedCheckoutRedirect>(
      (ref) => redirectToHostedCheckout,
    );

class SpecialOfferAcquisitionCheckoutPage extends ConsumerStatefulWidget {
  const SpecialOfferAcquisitionCheckoutPage({
    super.key,
    required this.specialOfferId,
    this.acquisitionIntentId,
    this.acquisitionIntentToken,
    this.expectedQuoteId,
    this.authorityContext,
    this.incompleteAuthorityContext = false,
  });

  final String? specialOfferId;
  final String? acquisitionIntentId;
  final String? acquisitionIntentToken;
  final String? expectedQuoteId;
  final SpecialOfferAuthorityContext? authorityContext;
  final bool incompleteAuthorityContext;

  @override
  ConsumerState<SpecialOfferAcquisitionCheckoutPage> createState() =>
      _SpecialOfferAcquisitionCheckoutPageState();
}

class _SpecialOfferAcquisitionCheckoutPageState
    extends ConsumerState<SpecialOfferAcquisitionCheckoutPage> {
  var _started = false;
  AppFailure? _failure;
  String? _expectedQuoteId;
  DiscoverySpecialOfferItem? _updatedOffer;
  CheckoutLaunch? _launch;
  ({String? userId, int generation, bool hasStoredToken})? _checkoutIdentity;
  bool _quoteRefreshFailed = false;

  ({String? userId, int generation, bool hasStoredToken}) get _currentIdentity {
    final auth = ref.read(authControllerProvider);
    return (
      userId: auth.sessionUserId,
      generation: auth.sessionGeneration,
      hasStoredToken: auth.hasStoredToken,
    );
  }

  bool get _canRetryCheckout =>
      _checkoutIdentity == _currentIdentity &&
      (_launch != null ||
          const {
            AppFailureKind.network,
            AppFailureKind.timeout,
            AppFailureKind.server,
          }.contains(_failure?.kind));

  void _showFailure(AppFailure failure) {
    setState(() {
      _started = false;
      _failure = failure;
    });
  }

  bool _verifyCheckoutIdentity() {
    if (_checkoutIdentity == _currentIdentity) return true;
    _showFailure(
      UnauthorizedFailure(
        message:
            'Inloggningen har ändrats. Öppna erbjudandet igen för att fortsätta.',
      ),
    );
    return false;
  }

  @override
  void initState() {
    super.initState();
    _expectedQuoteId = widget.expectedQuoteId;
    WidgetsBinding.instance.addPostFrameCallback((_) => _startCheckout());
  }

  Future<void> _startCheckout() async {
    if (_started) return;
    setState(() {
      _started = true;
      _failure = null;
    });
    if (widget.incompleteAuthorityContext) {
      _showFailure(
        ValidationFailure(
          message: 'Erbjudandets behörighet kunde inte verifieras.',
          code: 'special_offer_authority_context_required',
        ),
      );
      return;
    }
    final offerId = widget.specialOfferId?.trim();
    if (offerId == null || offerId.isEmpty) {
      _showFailure(UnexpectedFailure(message: 'Paketet kunde inte startas.'));
      return;
    }
    final acquisitionIntentId = widget.acquisitionIntentId?.trim();
    final acquisitionIntentToken = widget.acquisitionIntentToken?.trim();
    if (acquisitionIntentId == null ||
        acquisitionIntentId.isEmpty ||
        acquisitionIntentToken == null ||
        acquisitionIntentToken.isEmpty) {
      _showFailure(
        ValidationFailure(
          message: 'Köpets avsikt kunde inte verifieras. Öppna paketet igen.',
          code: 'acquisition_intent_required',
        ),
      );
      return;
    }
    final config = ref.read(appConfigProvider);
    if (config.isIosOrientedRuntime) {
      _showFailure(
        ValidationFailure(message: 'Paketköp hanteras inte i iOS-appen.'),
      );
      return;
    }
    _checkoutIdentity ??= _currentIdentity;
    if (!_verifyCheckoutIdentity()) return;
    try {
      final launch =
          _launch ??
          await ref
              .read(checkoutApiProvider)
              .createSpecialOfferAcquisitionCheckout(
                specialOfferId: offerId,
                acquisitionIntentId: acquisitionIntentId,
                acquisitionIntentToken: acquisitionIntentToken,
                authorityContext: widget.authorityContext,
                expectedQuoteId: _expectedQuoteId,
              );
      if (!mounted) return;
      if (!_verifyCheckoutIdentity()) return;
      _launch = launch;
      if (launch.kind == 'completed' || launch.kind == 'pending') {
        context.go(launch.resultPath!);
        return;
      }
      ref.read(checkoutContextProvider.notifier).state = CheckoutContext(
        type: CheckoutItemType.specialOffer,
        specialOfferId: offerId,
      );
      ref
          .read(checkoutRedirectStateProvider.notifier)
          .state = CheckoutRedirectState(
        status: CheckoutRedirectStatus.processing,
        sessionId: launch.sessionId,
        orderId: launch.orderId,
      );
      await ref
          .read(specialOfferAcquisitionHostedCheckoutRedirectProvider)
          .call(launch.url);
    } catch (error, stackTrace) {
      if (!mounted) return;
      if (!_verifyCheckoutIdentity()) return;
      final failure = AppFailure.from(error, stackTrace);
      if (failure.code == 'special_offer_quote_changed' ||
          failure.code == 'offer_terms_changed' ||
          failure.code == 'all_courses_owned' ||
          failure.code == 'special_offer_already_owned') {
        await _loadUpdatedQuote(offerId);
        return;
      }
      _showFailure(failure);
    }
  }

  Future<void> _loadUpdatedQuote(String offerId) async {
    if (!_verifyCheckoutIdentity()) return;
    setState(() {
      _started = true;
      _failure = null;
      _quoteRefreshFailed = false;
    });
    try {
      final view = await ref.refresh(
        specialOfferPackageViewProvider(offerId).future,
      );
      if (!mounted) return;
      if (!_verifyCheckoutIdentity()) return;
      final quote = view.item.priceQuote;
      if (quote == null) {
        throw const FormatException('Paketpriset kunde inte verifieras.');
      }
      setState(() {
        _updatedOffer = view.item;
        _expectedQuoteId = quote.quoteId;
        _started = false;
        _failure = null;
      });
    } catch (error, stackTrace) {
      if (mounted) {
        setState(() {
          _started = false;
          _updatedOffer = null;
          _failure = AppFailure.from(error, stackTrace);
          _quoteRefreshFailed = true;
        });
      }
    }
  }

  Widget _failureDetails(AppFailure failure, {bool showRetry = true}) {
    final offerId = widget.specialOfferId?.trim();
    return Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        Text(failure.message, textAlign: TextAlign.center),
        if (showRetry && _quoteRefreshFailed && offerId?.isNotEmpty == true)
          FilledButton(
            onPressed: _started ? null : () => _loadUpdatedQuote(offerId!),
            child: const Text('Hämta aktuellt pris'),
          )
        else if (showRetry && _canRetryCheckout)
          FilledButton(
            onPressed: _started ? null : _startCheckout,
            child: Text(
              _launch == null
                  ? 'Försök igen med samma köp'
                  : 'Öppna samma kassa',
            ),
          ),
        if (_launch?.resultPath != null &&
            _checkoutIdentity == _currentIdentity)
          OutlinedButton(
            onPressed: () {
              if (_verifyCheckoutIdentity()) {
                context.go(_launch!.resultPath!);
              }
            },
            child: const Text('Kontrollera mitt köp'),
          ),
        if (offerId?.isNotEmpty == true)
          TextButton(
            onPressed: () => context.go(RoutePath.specialOfferWithId(offerId!)),
            child: const Text('Tillbaka till erbjudandet'),
          ),
      ],
    );
  }

  void _continueOwnedPackage(DiscoverySpecialOfferItem offer) {
    if (!_verifyCheckoutIdentity()) return;
    final target = offer.cta.action?['destination_path'];
    final uri = target is String ? Uri.tryParse(target) : null;
    final path =
        uri != null &&
            !uri.hasScheme &&
            !uri.hasAuthority &&
            uri.path.startsWith('/') &&
            !uri.path.startsWith('//')
        ? uri.toString()
        : '/offers/${Uri.encodeComponent(offer.id)}';
    context.go(path);
  }

  @override
  Widget build(BuildContext context) {
    final failure = _failure;
    final updatedOffer = _updatedOffer;
    return AppScaffold(
      title: 'Erbjudande',
      useBasePage: false,
      neutralBackground: true,
      body: Center(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: updatedOffer != null
              ? ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 480),
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      if (!updatedOffer.priceQuote!.allCoursesOwned)
                        const Text(
                          'Priset eller villkoren skiljer sig från det du såg. '
                          'Kontrollera dem innan du fortsätter.',
                        ),
                      if (updatedOffer.cta.action?['description']
                          case final String description) ...[
                        const SizedBox(height: 8),
                        Text(description),
                      ],
                      const SizedBox(height: 16),
                      if (!updatedOffer.priceQuote!.allCoursesOwned)
                        SpecialOfferPriceBreakdown(
                          quote: updatedOffer.priceQuote!,
                        ),
                      const SizedBox(height: 16),
                      FilledButton(
                        onPressed:
                            _started ||
                                !updatedOffer.cta.enabled ||
                                (failure != null && !_canRetryCheckout)
                            ? null
                            : updatedOffer.priceQuote!.allCoursesOwned
                            ? () => _continueOwnedPackage(updatedOffer)
                            : _startCheckout,
                        child: Text(
                          updatedOffer.priceQuote!.allCoursesOwned
                              ? 'Du äger redan alla kurser'
                              : 'Fortsätt till betalning',
                        ),
                      ),
                      if (failure != null)
                        _failureDetails(failure, showRetry: false),
                      if (_started && failure == null) ...[
                        const SizedBox(height: 16),
                        const Center(child: CircularProgressIndicator()),
                      ],
                    ],
                  ),
                )
              : failure == null
              ? const CircularProgressIndicator()
              : _failureDetails(failure),
        ),
      ),
    );
  }
}
