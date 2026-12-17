import 'package:aveli/features/gift_cards/presentation/gift_delivery_panel.dart';
import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/courses/application/course_providers.dart';
import 'package:aveli/features/discovery/application/discovery_providers.dart';
import 'package:aveli/features/gift_cards/presentation/gift_card_presentation.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/core/release/learner_release_ui_policy.dart';
import 'package:aveli/core/routing/auth_redirect.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/core/routing/route_session.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/features/gift_cards/application/pending_signup_gift.dart';
import 'package:aveli/features/gift_cards/data/gift_card_api.dart';
import 'package:aveli/features/gift_cards/presentation/gift_purchase_button.dart';
import 'package:aveli/features/gift_cards/presentation/gift_ribbon_painting.dart';
import 'package:aveli/shared/navigation/hosted_checkout_redirect.dart';
import 'package:aveli/shared/navigation/account_entry_return.dart';
import 'package:aveli/shared/navigation/main_menu_destination.dart';
import 'package:aveli/core/bootstrap/safe_media.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';

export 'gift_card_presentation.dart'
    show GiftCardPresentation, giftExpiry, giftPrice;

final giftHostedCheckoutRedirectProvider =
    Provider<Future<void> Function(String)>((ref) => redirectToHostedCheckout);

String giftOrderLocation(String orderId) =>
    '/presentkort/order/${Uri.encodeComponent(orderId)}';

String giftRedemptionDestination(GiftRedemption receipt, EntryState entry) {
  final target = receipt.courseSlug == null
      ? MainMenuDestination.owned.location
      : '/course/${Uri.encodeComponent(receipt.courseSlug!)}';
  if (entry.canEnterApp) return target;
  final next = entryStateRouteTarget(entry);
  return AccountEntryReturn.fromUri(
        Uri.parse(target),
      )?.throughEntryStep(next) ??
      next;
}

String giftRedemptionMessage(GiftRedemption receipt) {
  if (!receipt.isPackage) {
    return 'Du har precis löst in presentkortet med kursen ”${receipt.title}”. '
        'Kursen finns nu på ditt konto.';
  }
  final months = receipt.includedMembershipMonths;
  final membership = months > 0 ? ' och $months månaders medlemskap' : '';
  return 'Du har precis löst in presentkortet med paketet ”${receipt.title}”. '
      'Paketets kurser$membership finns nu på ditt konto.';
}

void invalidateGiftAccess(WidgetRef ref) {
  ref.invalidate(myCoursesProvider);
  ref.invalidate(courseEntryViewProvider);
  ref.invalidate(courseStateProvider);
  ref.invalidate(specialOfferPackageViewProvider);
}

String giftStatusLabel(GiftOrderStatus status) => switch (status) {
  GiftOrderStatus.pending => 'Inväntar betalningsbekräftelse',
  GiftOrderStatus.issued => 'Redo att ges bort',
  GiftOrderStatus.redeemed => 'Inlöst',
  GiftOrderStatus.failed => 'Betalningen slutfördes inte',
  GiftOrderStatus.refunded => 'Återbetalat',
  GiftOrderStatus.review => 'Köpet kontrolleras',
  GiftOrderStatus.expired => 'Giltighetstiden har gått ut',
};

bool _giftPurchasesAllowed(WidgetRef ref) =>
    ref.read(appConfigProvider).stripePurchaseInitiationEnabled &&
    !ref.read(learnerReleaseUiPolicyProvider).hideCheckout;

class DecemberGiftPackagesPage extends ConsumerWidget {
  const DecemberGiftPackagesPage({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final available =
        _giftPurchasesAllowed(ref) &&
        isAdventGiftCampaign(ref.watch(giftClockProvider)());
    return GiftPageShell(
      title: 'Decembers specialerbjudanden',
      maxWidth: 1040,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          if (!available)
            const Text('Decembererbjudandet är avslutat.')
          else
            ref
                .watch(decemberGiftPackagesProvider)
                .when(
                  loading: () =>
                      const Center(child: CircularProgressIndicator()),
                  error: (error, _) => _ErrorRetry(
                    message: 'Paketen kunde inte hämtas.',
                    onRetry: () => ref.invalidate(decemberGiftPackagesProvider),
                  ),
                  data: (packages) => Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      if (packages.isEmpty)
                        const Text(
                          'Just nu finns inga utbildningspaket att ge bort.',
                        )
                      else
                        const Text(
                          'Välj en utbildning att ge bort till tre personer. Priset gäller alla tre presentkorten.',
                          textAlign: TextAlign.center,
                        ),
                      const SizedBox(height: 20),
                      _GiftPackageGrid(packages: packages),
                    ],
                  ),
                ),
          const SizedBox(height: 8),
          TextButton(
            onPressed: () => context.push(RoutePath.courseCatalog),
            child: const Text('Utforska enskilda kurser'),
          ),
        ],
      ),
    );
  }
}

class _GiftPackageGrid extends StatelessWidget {
  const _GiftPackageGrid({required this.packages});
  final List<DecemberGiftPackage> packages;

  static const _gap = 16.0;

  @override
  Widget build(BuildContext context) => LayoutBuilder(
    builder: (context, constraints) {
      final columns = constraints.maxWidth >= 940
          ? 3
          : constraints.maxWidth >= 600
          ? 2
          : 1;
      final width = (constraints.maxWidth - _gap * (columns - 1)) / columns;
      return Wrap(
        spacing: _gap,
        runSpacing: _gap,
        alignment: WrapAlignment.center,
        children: [
          for (final package in packages)
            SizedBox(
              width: width,
              child: _GiftPackageCard(
                package: package,
                width: width,
                alignTitles: columns > 1,
              ),
            ),
        ],
      );
    },
  );
}

class _GiftPackageCard extends ConsumerWidget {
  const _GiftPackageCard({
    required this.package,
    required this.width,
    required this.alignTitles,
  });
  final DecemberGiftPackage package;
  final double width;

  final bool alignTitles;

  static const _titleSize = 20.0;
  static const _titleHeight = 1.22;
  static const _imageAspectRatio = 1.6;
  static const _artworkFraction = 912 / 1000;
  static const _ribbon = 14.0;
  static const _ink = Color(0xFF4B2530);
  static const _red = Color(0xFF8A1B30);
  static const _candle = Color(0xFFFFF8E8);

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final radius = BorderRadius.circular(18);
    final image = ref
        .watch(specialOfferPackageViewProvider(package.id))
        .valueOrNull
        ?.item
        .image;
    final stated = image?.aspectRatio;
    final full = stated != null && stated.isFinite && stated > 0
        ? stated
        : _imageAspectRatio;
    final hasFactStrip =
        image == null ||
        (image.compositorVersion == 'landscape_luxury_hybrid_v1' &&
            image.outputWidth == 1600 &&
            image.outputHeight == 1000);
    final url = image?.resolvedUrl.trim() ?? '';
    void open() => context.push(
      giftPurchaseLocation((
        kind: GiftProductKind.specialOffer,
        productId: package.id,
      ), trio: true),
    );
    if (SafeMedia.enabled) SafeMedia.markThumbnails();

    return Container(
      key: ValueKey<String>('gift-package-card:${package.id}'),
      decoration: BoxDecoration(
        gradient: const LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: [Color(0xFFFFFAEE), Color(0xFFFFF3DC)],
        ),
        borderRadius: radius,
        border: Border.all(color: const Color(0xFFE4CAA0)),
        boxShadow: [
          BoxShadow(
            color: const Color(0xFF5D2132).withValues(alpha: 0.18),
            blurRadius: 24,
            offset: const Offset(0, 10),
          ),
        ],
      ),
      clipBehavior: Clip.antiAlias,
      child: Material(
        type: MaterialType.transparency,
        child: InkWell(
          onTap: open,
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            mainAxisSize: MainAxisSize.min,
            children: [
              ClipRect(
                key: ValueKey<String>('gift-package-artwork:${package.id}'),
                child: Align(
                  alignment: Alignment.topCenter,
                  heightFactor: hasFactStrip ? _artworkFraction : 1,
                  child: AspectRatio(
                    aspectRatio: full,
                    child: ColoredBox(
                      color: const Color(0xFFF3E2C4),
                      child: url.isEmpty
                          ? const Icon(
                              Icons.auto_awesome_rounded,
                              color: Color(0xFFC9A55C),
                            )
                          : Image.network(
                              url,
                              key: ValueKey<String>(
                                'gift-package-image:${package.id}',
                              ),
                              fit: BoxFit.contain,
                              filterQuality: SafeMedia.filterQuality(
                                full: FilterQuality.high,
                              ),
                              cacheWidth: SafeMedia.cacheDimension(
                                context,
                                width,
                                max: 1200,
                              ),
                              gaplessPlayback: true,
                              errorBuilder: (context, error, stackTrace) =>
                                  const SizedBox.shrink(),
                            ),
                    ),
                  ),
                ),
              ),
              const ExcludeSemantics(
                child: SizedBox(
                  height: _ribbon,
                  child: CustomPaint(painter: _PackageRibbonPainter()),
                ),
              ),
              Padding(
                padding: const EdgeInsets.fromLTRB(18, 16, 18, 18),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Padding(
                      padding: const EdgeInsets.only(right: 78),
                      child: Align(
                        alignment: Alignment.centerLeft,
                        child: FittedBox(
                          fit: BoxFit.scaleDown,
                          alignment: Alignment.centerLeft,
                          child: DecoratedBox(
                            decoration: BoxDecoration(
                              gradient: const LinearGradient(
                                colors: [Color(0xFFB32638), Color(0xFF86152A)],
                              ),
                              borderRadius: BorderRadius.circular(999),
                            ),
                            child: const Padding(
                              padding: EdgeInsets.symmetric(
                                horizontal: 12,
                                vertical: 4,
                              ),
                              child: Text(
                                'TRE FÖR TVÅ',
                                semanticsLabel: 'Tre för två',
                                style: TextStyle(
                                  fontSize: 11.5,
                                  letterSpacing: 1.2,
                                  fontWeight: FontWeight.w700,
                                  color: _candle,
                                ),
                              ),
                            ),
                          ),
                        ),
                      ),
                    ),
                    const SizedBox(height: 12),
                    ConstrainedBox(
                      constraints: BoxConstraints(
                        minHeight: alignTitles
                            ? MediaQuery.textScalerOf(
                                    context,
                                  ).scale(_titleSize) *
                                  _titleHeight *
                                  2
                            : 0,
                      ),
                      child: Text(
                        package.title,
                        maxLines: 3,
                        overflow: TextOverflow.ellipsis,
                        style: const TextStyle(
                          fontFamily: 'PlayfairDisplay',
                          fontFeatures: [FontFeature.liningFigures()],
                          color: _ink,
                          fontSize: _titleSize,
                          fontWeight: FontWeight.w500,
                          height: _titleHeight,
                        ),
                      ),
                    ),
                    const SizedBox(height: 10),
                    Text(
                      '${giftPrice(package.trioCents)} för tre',
                      style: const TextStyle(
                        fontFamily: 'PlayfairDisplay',
                        fontFeatures: [FontFeature.liningFigures()],
                        color: _red,
                        fontSize: 19,
                        fontWeight: FontWeight.w600,
                        height: 1.25,
                      ),
                    ),
                    const SizedBox(height: 2),
                    Text(
                      '${package.months} månaders medlemskap per person',
                      style: TextStyle(
                        color: _ink.withValues(alpha: 0.82),
                        fontSize: 14,
                        height: 1.4,
                      ),
                    ),
                    const SizedBox(height: 16),
                    DecoratedBox(
                      decoration: BoxDecoration(
                        borderRadius: BorderRadius.circular(14),
                        gradient: const LinearGradient(
                          colors: [Color(0xFFB32638), Color(0xFF86152A)],
                          begin: Alignment.topLeft,
                          end: Alignment.bottomRight,
                        ),
                        boxShadow: [
                          BoxShadow(
                            color: const Color(
                              0xFF86152A,
                            ).withValues(alpha: 0.20),
                            blurRadius: 12,
                            offset: const Offset(0, 4),
                          ),
                        ],
                      ),
                      child: FilledButton.icon(
                        onPressed: open,
                        style: FilledButton.styleFrom(
                          backgroundColor: Colors.transparent,
                          foregroundColor: _candle,
                          shadowColor: Colors.transparent,
                          minimumSize: const Size(double.infinity, 48),
                          shape: RoundedRectangleBorder(
                            borderRadius: BorderRadius.circular(14),
                          ),
                          textStyle: Theme.of(context).textTheme.labelLarge
                              ?.copyWith(
                                fontWeight: FontWeight.w700,
                                fontSize: 15,
                              ),
                        ),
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
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _PackageRibbonPainter extends CustomPainter {
  const _PackageRibbonPainter();

  @override
  void paint(Canvas canvas, Size size) {
    final shade = Rect.fromLTWH(0, size.height, size.width, 8);
    canvas.drawRect(
      shade,
      Paint()
        ..shader = const LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: [Color(0x2E5D2132), Color(0x005D2132)],
        ).createShader(shade),
    );
    paintSatinBand(canvas, Offset.zero & size, GiftRibbonSatin.gold);
    paintGiftBow(
      canvas,
      Offset(size.width - 50, size.height / 2),
      34,
      GiftRibbonSatin.gold,
    );
  }

  @override
  bool shouldRepaint(_PackageRibbonPainter oldDelegate) => false;
}

class GiftPurchasePage extends ConsumerWidget {
  const GiftPurchasePage({
    super.key,
    this.trio = false,
    required this.product,
    required this.requestId,
  });
  final bool trio;
  final GiftProduct product;
  final String requestId;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final identity = ref.watch(giftIdentityProvider);
    return _GiftPurchase(
      key: ValueKey((product, requestId, identity, trio)),
      trio: trio,
      product: product,
      requestId: requestId,
      identity: identity,
    );
  }
}

class _GiftPurchase extends ConsumerStatefulWidget {
  const _GiftPurchase({
    super.key,
    this.trio = false,
    required this.product,
    required this.requestId,
    required this.identity,
  });
  final bool trio;
  final GiftProduct product;
  final String requestId;
  final GiftIdentity identity;

  @override
  ConsumerState<_GiftPurchase> createState() => _GiftPurchaseState();
}

class _GiftPurchaseState extends ConsumerState<_GiftPurchase> {
  bool _busy = false;
  AppFailure? _failure;
  GiftCheckoutLaunch? _launch;
  GiftQuote? _acceptedQuote;
  bool get _current =>
      mounted && ref.read(giftIdentityProvider) == widget.identity;
  String get _location => giftPurchaseLocation(
    widget.product,
    requestId: widget.requestId,
    trio: widget.trio,
  );

  Future<void> _buy(GiftQuote quote) async {
    if (_busy || !_giftPurchasesAllowed(ref) || !quote.available) return;
    if (!isGiftIdentityAuthenticated(widget.identity)) {
      context.go(
        Uri(
          path: RoutePath.login,
          queryParameters: authRedirectParameters(_location),
        ).toString(),
      );
      return;
    }
    setState(() {
      _busy = true;
      _failure = null;
    });
    _acceptedQuote ??= quote;
    try {
      final launch =
          _launch ??
          await ref
              .read(giftCardApiProvider)
              .checkout(
                product: widget.product,
                termsHash: widget.trio
                    ? _acceptedQuote!.trioTermsHash!
                    : _acceptedQuote!.termsHash!,
                requestId: widget.requestId,
              );
      if (!mounted || !_current) return;
      _launch = launch;
      if (launch.checkoutUrl == null) {
        context.go(giftOrderLocation(launch.orderId));
      } else {
        await ref.read(giftHostedCheckoutRedirectProvider)(launch.checkoutUrl!);
      }
    } catch (error, stackTrace) {
      if (_current) {
        setState(() => _failure = AppFailure.from(error, stackTrace));
      }
    } finally {
      if (_current) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    if (!_giftPurchasesAllowed(ref)) {
      return const GiftPageShell(
        title: 'Presentkort',
        child: Text('Presentkort kan inte köpas i den här appversionen.'),
      );
    }
    final quote = ref.watch(giftQuoteProvider(widget.product));
    return GiftPageShell(
      title: 'Ge bort en utbildning',
      child: quote.when(
        loading: () => const Center(child: CircularProgressIndicator()),
        error: (error, stackTrace) => _ErrorRetry(
          message: AppFailure.from(error, stackTrace).message,
          onRetry: () => ref.invalidate(giftQuoteProvider(widget.product)),
        ),
        data: (value) {
          final shown = _acceptedQuote ?? value;
          if (!value.available && _acceptedQuote == null) {
            return const Text(
              'Presentkortsförsäljningen är stängd just nu. Köpta presentkort kan lösas in under sin giltighetstid.',
            );
          }
          if (widget.trio && shown.trioTermsHash == null) {
            return const Text(
              'Erbjudandet med tre presentkort för två är avslutat.',
            );
          }
          final amount = widget.trio
              ? shown.trioAmountCents!
              : shown.amountCents!;
          final package = widget.product.kind == GiftProductKind.specialOffer
              ? ref
                    .watch(
                      specialOfferPackageViewProvider(widget.product.productId),
                    )
                    .asData
                    ?.value
              : null;
          final signedIn = isGiftIdentityAuthenticated(widget.identity);
          final termsChanged = _failure?.code == 'gift_card_terms_changed';
          return Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              if (widget.product.kind == GiftProductKind.specialOffer &&
                  shown.trioTermsHash != null)
                TextButton(
                  onPressed: () => context.push(RoutePath.giftPackages),
                  child: const Text('Se alla decembers specialerbjudanden'),
                ),
              if (shown.trioTermsHash != null && _acceptedQuote == null) ...[
                SegmentedButton<bool>(
                  segments: const [
                    ButtonSegment(value: false, label: Text('Ett presentkort')),
                    ButtonSegment(value: true, label: Text('Tre för två')),
                  ],
                  selected: {widget.trio},
                  onSelectionChanged: (choice) => context.replace(
                    giftPurchaseLocation(widget.product, trio: choice.single),
                  ),
                ),
                const SizedBox(height: 16),
              ],
              GiftCardPresentation.offer(
                quote: shown,
                kind: widget.product.kind,
                trio: widget.trio,
                package: package,
              ),
              const SizedBox(height: 24),
              Text(
                widget.trio
                    ? 'Vi mejlar dig tre koder. Skicka dem till dina vänner eller skriv en kod i varje julkort. Du hittar också koderna under Mina presentkort.'
                    : 'Vi mejlar dig koden. Du hittar den också under Mina presentkort. Mejla den till mottagaren eller skriv den i ett julkort.',
              ),
              const SizedBox(height: 10),
              const Text(
                'Varje presentkort gäller i 12 månader från köpet. Mottagaren löser in sin kod på sitt eget Aveli-konto.',
              ),
              const SizedBox(height: 24),
              if (_failure != null) ...[
                Semantics(
                  liveRegion: true,
                  child: Text(
                    _failure!.message,
                    style: TextStyle(
                      color: Theme.of(context).colorScheme.error,
                    ),
                  ),
                ),
                const SizedBox(height: 12),
              ],
              if (termsChanged)
                OutlinedButton(
                  onPressed: () => context.go(
                    giftPurchaseLocation(widget.product, trio: widget.trio),
                  ),
                  child: const Text('Hämta aktuellt pris'),
                )
              else
                GiftRibbonButton(
                  onPressed: _busy ? null : () => _buy(shown),
                  label: _busy
                      ? 'Öppnar kassan…'
                      : !signedIn
                      ? 'Logga in och fortsätt'
                      : _launch != null
                      ? 'Öppna samma kassa'
                      : _acceptedQuote != null
                      ? 'Fortsätt samma köp'
                      : 'Till kassan · ${giftPrice(amount)}',
                ),
              if (!signedIn)
                TextButton(
                  onPressed: _busy
                      ? null
                      : () => context.go(
                          Uri(
                            path: RoutePath.signup,
                            queryParameters: authRedirectParameters(_location),
                          ).toString(),
                        ),
                  child: const Text('Ny hos Aveli? Skapa konto'),
                ),
              if (_launch != null)
                TextButton(
                  onPressed: () =>
                      context.go(giftOrderLocation(_launch!.orderId)),
                  child: const Text('Kontrollera det här köpet'),
                ),
              TextButton(
                onPressed: () => context.push(RoutePath.giftCards),
                child: const Text('Mina presentkort'),
              ),
            ],
          );
        },
      ),
    );
  }
}

class GiftOrderPage extends ConsumerWidget {
  const GiftOrderPage({super.key, required this.orderId});
  final String orderId;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final identity = ref.watch(giftIdentityProvider);
    if (!isGiftIdentityAuthenticated(identity)) {
      return GiftPageShell(
        title: 'Ditt presentkort',
        child: _SignInPanel(
          destination: giftOrderLocation(orderId),
          message:
              'Logga in på kontot som köpte presentkortet för att se koden.',
        ),
      );
    }
    return _GiftOrder(
      key: ValueKey((orderId, identity)),
      orderId: orderId,
      identity: identity,
    );
  }
}

class _GiftOrder extends ConsumerStatefulWidget {
  const _GiftOrder({super.key, required this.orderId, required this.identity});
  final String orderId;
  final GiftIdentity identity;
  @override
  ConsumerState<_GiftOrder> createState() => _GiftOrderState();
}

class _GiftOrderState extends ConsumerState<_GiftOrder>
    with WidgetsBindingObserver {
  GiftOrder? _order;
  AppFailure? _failure;
  bool _busy = false;
  Timer? _poll;
  int _pollCount = 0;
  bool get _current =>
      mounted && ref.read(giftIdentityProvider) == widget.identity;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    unawaited(_refresh());
  }

  @override
  void dispose() {
    _poll?.cancel();
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed) unawaited(_refresh());
  }

  Future<void> _refresh() async {
    if (_busy || !_current) return;
    _poll?.cancel();
    setState(() {
      _busy = true;
      _failure = null;
      _order = null;
    });
    try {
      final order = await ref.read(giftCardApiProvider).order(widget.orderId);
      if (!mounted || !_current) return;
      setState(() => _order = order);
      if (order.status == GiftOrderStatus.pending && _pollCount++ < 15) {
        _poll = Timer(const Duration(seconds: 3), _refresh);
      } else if (order.status == GiftOrderStatus.issued &&
          order.expiresAt != null) {
        final remaining = order.expiresAt!.difference(DateTime.now().toUtc());
        _poll = Timer(
          remaining.isNegative ? const Duration(seconds: 1) : remaining,
          _refresh,
        );
      }
    } catch (error, stackTrace) {
      if (_current) {
        setState(() => _failure = AppFailure.from(error, stackTrace));
      }
    } finally {
      if (_current) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    final order = _order;
    final redemptionUrl = environmentBoundFrontendRouteUri(
      frontendBaseUrl: ref.watch(appConfigProvider).frontendBaseUrl,
      routePath: RoutePath.giftCardRedeem,
    );
    return GiftPageShell(
      title: (order?.cards.length ?? 0) > 1
          ? 'Dina presentkort'
          : 'Ditt presentkort',
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          if (_busy) const Center(child: CircularProgressIndicator()),
          if (_failure != null)
            _ErrorRetry(message: _failure!.message, onRetry: _refresh),
          if (order != null) ...[
            Semantics(
              liveRegion: true,
              child: Text(
                giftStatusLabel(order.status),
                textAlign: TextAlign.center,
                style: Theme.of(context).textTheme.titleMedium,
              ),
            ),
            const SizedBox(height: 16),
            GiftCardPresentation(
              title: order.title,
              subtitle: order.cards.length > 1
                  ? 'Tre presentkort att ge bort'
                  : 'Ett presentkort att ge bort',
              price: giftPrice(order.amountCents),
              code: order.cards.isEmpty ? order.code : null,
              expiresAt: order.expiresAt,
            ),
            const SizedBox(height: 18),
            if (order.buyerEmailState != null)
              Text(switch (order.buyerEmailState) {
                'sent' => 'Vi har mejlat dina presentkortsuppgifter till dig.',
                'queued' =>
                  'Ditt mejl med presentkortsuppgifterna ligger i kö.',
                _ =>
                  'Mejlet kunde inte skickas. Du hittar dina presentkort här.',
              }),
            for (final card in order.cards)
              GiftDeliveryPanel(
                key: ValueKey((widget.orderId, card.number)),
                card: card,
                orderId: widget.orderId,
                title: order.title,
                redemptionUrl: redemptionUrl,
              ),
            if (order.cards.isEmpty &&
                order.status == GiftOrderStatus.issued) ...[
              FilledButton.icon(
                onPressed: () async {
                  await Clipboard.setData(ClipboardData(text: order.code!));
                  if (context.mounted && _current) {
                    ScaffoldMessenger.of(context).showSnackBar(
                      const SnackBar(
                        content: Text('Presentkortskoden har kopierats.'),
                      ),
                    );
                  }
                },
                icon: const Icon(Icons.copy_rounded),
                label: const Text('Kopiera presentkortskoden'),
              ),
              if (redemptionUrl != null)
                OutlinedButton.icon(
                  onPressed: () async {
                    final text =
                        'Ett presentkort på ${order.title} hos Aveli!\n\nKod: ${order.code}\n${order.expiresAt == null ? '' : 'Giltigt till ${giftExpiry(order.expiresAt!)}.\n'}Lös in presentkortet på ditt eget konto: $redemptionUrl';
                    await Clipboard.setData(ClipboardData(text: text));
                    if (context.mounted && _current) {
                      ScaffoldMessenger.of(context).showSnackBar(
                        const SnackBar(
                          content: Text(
                            'Presentkortet med kod och länk har kopierats.',
                          ),
                        ),
                      );
                    }
                  },
                  icon: const Icon(Icons.card_giftcard_outlined),
                  label: const Text('Kopiera gåva med inlösningslänk'),
                ),
              const SizedBox(height: 12),
              const Text(
                'Ge koden till mottagaren och be personen öppna Aveli → Profil → Lös in presentkort. Koden är personlig för gåvan och kan lösas in en gång.',
              ),
            ] else if (order.status == GiftOrderStatus.pending)
              const Text(
                'Vi väntar på betalningsbekräftelsen. Ingen kod visas innan betalningen är verifierad. Kontrollera det här köpet igen innan du startar ett nytt.',
              ),
            if (order.status == GiftOrderStatus.review)
              const Text(
                'Köpet behöver kontrolleras innan presentkortet kan användas. Kontakta Avelis support och ange köpreferensen nedan.',
              ),
            if (order.status == GiftOrderStatus.redeemed)
              const Text(
                'Presentkortet har redan lösts in. Koden kan inte användas igen.',
              ),
            if (order.status == GiftOrderStatus.expired)
              const Text(
                'Presentkortets giltighetstid har gått ut. Kontakta support om du behöver hjälp.',
              ),
            if (order.status == GiftOrderStatus.refunded)
              const Text(
                'Köpet är återbetalat och koden kan inte längre användas.',
              ),
          ],
          const SizedBox(height: 18),
          SelectableText(
            'Köpreferens: ${widget.orderId}',
            style: Theme.of(context).textTheme.bodySmall,
          ),
          TextButton(
            onPressed: _busy
                ? null
                : () {
                    _pollCount = 0;
                    unawaited(_refresh());
                  },
            child: const Text('Uppdatera köpstatus'),
          ),
          TextButton(
            onPressed: () => context.go(RoutePath.giftCards),
            child: const Text('Mina presentkort'),
          ),
        ],
      ),
    );
  }
}

class GiftCardsPage extends ConsumerWidget {
  const GiftCardsPage({super.key});
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final identity = ref.watch(giftIdentityProvider);
    if (!isGiftIdentityAuthenticated(identity)) {
      return const GiftPageShell(
        title: 'Mina presentkort',
        child: _SignInPanel(
          destination: RoutePath.giftCards,
          message: 'Logga in för att se dina köpta presentkort.',
        ),
      );
    }
    return _GiftCards(key: ValueKey(identity), identity: identity);
  }
}

class _GiftCards extends ConsumerStatefulWidget {
  const _GiftCards({super.key, required this.identity});
  final GiftIdentity identity;
  @override
  ConsumerState<_GiftCards> createState() => _GiftCardsState();
}

class _GiftCardsState extends ConsumerState<_GiftCards> {
  List<GiftOrderSummary>? _orders;
  AppFailure? _failure;
  bool _busy = false;
  bool _hasMore = false;
  bool get _current =>
      mounted && ref.read(giftIdentityProvider) == widget.identity;

  @override
  void initState() {
    super.initState();
    unawaited(_refresh());
  }

  Future<void> _refresh({bool more = false}) async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _failure = null;
    });
    try {
      final orders = await ref
          .read(giftCardApiProvider)
          .orders(before: more ? _orders!.last.orderId : null);
      if (_current) {
        setState(() {
          _orders = more ? [...?_orders, ...orders] : orders;
          _hasMore = orders.length == 50;
        });
      }
    } catch (error, stackTrace) {
      if (_current) {
        setState(() => _failure = AppFailure.from(error, stackTrace));
      }
    } finally {
      if (_current) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => GiftPageShell(
    title: 'Mina presentkort',
    child: Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        const Text(
          'Välj ett köp för att se dina koder eller mejla ett presentkort.',
        ),
        const SizedBox(height: 20),
        if (_busy) const Center(child: CircularProgressIndicator()),
        if (_failure != null)
          _ErrorRetry(message: _failure!.message, onRetry: _refresh),
        if (_orders?.isEmpty == true)
          const Text(
            'Du har inga köpta presentkort ännu. När försäljningen är öppen hittar du presentkort på kurs- och paketsidorna.',
          ),
        for (final order in _orders ?? <GiftOrderSummary>[])
          Card(
            child: ListTile(
              leading: const Icon(
                Icons.card_giftcard_rounded,
                color: Color(0xFF9A2034),
              ),
              title: Text(order.title),
              subtitle: Text(giftStatusLabel(order.status)),
              trailing: const Icon(Icons.chevron_right),
              onTap: () => context.push(giftOrderLocation(order.orderId)),
            ),
          ),
        if (_hasMore)
          TextButton(
            onPressed: _busy ? null : () => _refresh(more: true),
            child: const Text('Visa äldre köp'),
          ),
        const SizedBox(height: 16),
        OutlinedButton(
          onPressed: () => context.push(RoutePath.giftCardRedeem),
          child: const Text('Jag har fått ett presentkort'),
        ),
        TextButton(
          onPressed: _busy ? null : _refresh,
          child: const Text('Uppdatera listan'),
        ),
      ],
    ),
  );
}

class GiftRedeemPage extends ConsumerWidget {
  const GiftRedeemPage({super.key});
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final identity = ref.watch(giftIdentityProvider);
    if (!isGiftIdentityAuthenticated(identity)) {
      return const GiftPageShell(
        title: 'Lös in ditt presentkort',
        child: _SignInPanel(
          destination: RoutePath.giftCardRedeem,
          message:
              'Logga in eller skapa ett konto för att lösa in presentkortet på ditt eget konto.',
        ),
      );
    }
    return _GiftRedeem(key: ValueKey(identity), identity: identity);
  }
}

class _GiftRedeem extends ConsumerStatefulWidget {
  const _GiftRedeem({super.key, required this.identity});
  final GiftIdentity identity;
  @override
  ConsumerState<_GiftRedeem> createState() => _GiftRedeemState();
}

class _GiftRedeemState extends ConsumerState<_GiftRedeem> {
  final _code = TextEditingController();
  final _form = GlobalKey<FormState>();
  bool _busy = false;
  AppFailure? _failure;
  GiftRedemption? _receipt;
  bool _entryRefreshFailed = false;
  bool _entryRefreshing = false;
  EntryState? _entry;
  bool get _current =>
      mounted && ref.read(giftIdentityProvider) == widget.identity;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) => _prefillSignupGift());
  }

  void _prefillSignupGift() {
    if (!_current || widget.identity.userId == null) return;
    final code = ref
        .read(pendingSignupGiftProvider.notifier)
        .takeFor(
          widget.identity.userId!,
          sessionGeneration: widget.identity.generation,
        );
    if (code != null && _code.text.isEmpty && _receipt == null && !_busy) {
      _code.text = code;
    }
  }

  @override
  void dispose() {
    _code.dispose();
    super.dispose();
  }

  Future<void> _redeem() async {
    if (_busy || _form.currentState?.validate() != true) return;
    setState(() {
      _busy = true;
      _failure = null;
    });
    try {
      final receipt = await ref.read(giftCardApiProvider).redeem(_code.text);
      if (!mounted || !_current) return;
      setState(() {
        _receipt = receipt;
        _code.clear();
      });
      invalidateGiftAccess(ref);
      unawaited(_refreshAccess());
    } catch (error, stackTrace) {
      if (_current) {
        setState(() => _failure = AppFailure.from(error, stackTrace));
      }
    } finally {
      if (_current) setState(() => _busy = false);
    }
  }

  Future<void> _refreshAccess() async {
    if (!_current || _entryRefreshing) return;
    setState(() => _entryRefreshing = true);
    try {
      final entry = await ref
          .read(authControllerProvider.notifier)
          .refreshEntryState();
      if (_current) {
        setState(() {
          _entry = entry;
          _entryRefreshFailed = entry == null;
        });
      }
    } catch (_) {
      if (_current) setState(() => _entryRefreshFailed = true);
    } finally {
      if (_current) setState(() => _entryRefreshing = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    ref.listen(pendingSignupGiftProvider, (_, next) {
      if (next != null) {
        WidgetsBinding.instance.addPostFrameCallback(
          (_) => _prefillSignupGift(),
        );
      }
    });
    final receipt = _receipt;
    return GiftPageShell(
      title: receipt == null
          ? 'Lös in ditt presentkort'
          : 'Din gåva är aktiverad',
      child: receipt != null
          ? Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                GiftCardPresentation(
                  title: receipt.title,
                  subtitle: 'Välkommen till din nästa upplevelse',
                ),
                const SizedBox(height: 24),
                Semantics(
                  liveRegion: true,
                  child: Text(
                    giftRedemptionMessage(receipt),
                    key: const ValueKey('gift-redemption-message'),
                  ),
                ),
                if (_entryRefreshFailed) ...[
                  const SizedBox(height: 12),
                  const Text(
                    'Gåvan är inlöst. Vi kunde inte uppdatera kursvyn just nu.',
                  ),
                  TextButton(
                    onPressed: _entryRefreshing ? null : _refreshAccess,
                    child: const Text('Uppdatera min åtkomst'),
                  ),
                ],
                const SizedBox(height: 16),
                if (_entry?.needsOnboarding == true)
                  const Text(
                    'Slutför kontots introduktion för att öppna din gåva. Den är redan inlöst och sparad på ditt konto.',
                  ),
                FilledButton(
                  onPressed: _entryRefreshing || _entry == null
                      ? null
                      : () => context.go(
                          giftRedemptionDestination(receipt, _entry!),
                        ),
                  child: Text(
                    _entryRefreshing
                        ? 'Uppdaterar åtkomst…'
                        : _entry?.canEnterApp == true
                        ? 'Öppna min gåva'
                        : 'Fortsätt till min gåva',
                  ),
                ),
              ],
            )
          : Form(
              key: _form,
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  const Icon(
                    Icons.card_giftcard_rounded,
                    size: 52,
                    color: Color(0xFF9A2034),
                  ),
                  const SizedBox(height: 16),
                  const Text(
                    'Ange koden du har fått. När du löser in presentkortet aktiveras gåvan på det konto du är inloggad på. Koden kan användas en gång.',
                  ),
                  const SizedBox(height: 24),
                  TextFormField(
                    controller: _code,
                    enabled: !_busy,
                    autocorrect: false,
                    enableSuggestions: false,
                    maxLength: 100,
                    textInputAction: TextInputAction.done,
                    decoration: const InputDecoration(
                      labelText: 'Presentkortskod',
                      hintText: 'Klistra in din kod',
                      border: OutlineInputBorder(),
                      counterText: '',
                    ),
                    validator: (value) => value == null || value.trim().isEmpty
                        ? 'Ange din presentkortskod.'
                        : null,
                    onFieldSubmitted: (_) => _redeem(),
                  ),
                  const SizedBox(height: 16),
                  if (_failure != null)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 16),
                      child: Semantics(
                        liveRegion: true,
                        child: Text(
                          _failure!.message,
                          style: TextStyle(
                            color: Theme.of(context).colorScheme.error,
                          ),
                        ),
                      ),
                    ),
                  FilledButton.icon(
                    onPressed: _busy ? null : _redeem,
                    icon: Icon(
                      _busy
                          ? Icons.hourglass_top_rounded
                          : Icons.card_giftcard_rounded,
                    ),
                    label: Text(_busy ? 'Löser in…' : 'Lös in presentkortet'),
                  ),
                  const SizedBox(height: 12),
                  const Text(
                    'Presentkort kan lösas in året runt under sin giltighetstid.',
                  ),
                ],
              ),
            ),
    );
  }
}

class GiftPageShell extends StatelessWidget {
  const GiftPageShell({
    super.key,
    required this.title,
    required this.child,
    this.maxWidth = 520,
  });
  final String title;
  final Widget child;

  final double maxWidth;
  @override
  Widget build(BuildContext context) => AppScaffold(
    title: 'Presentkort',
    useBasePage: false,
    maxContentWidth: maxWidth + 120,
    body: SingleChildScrollView(
      child: Center(
        child: ConstrainedBox(
          constraints: BoxConstraints(maxWidth: maxWidth),
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 24),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Semantics(
                  header: true,
                  child: Text(
                    title,
                    textAlign: TextAlign.center,
                    style: Theme.of(context).textTheme.headlineMedium?.copyWith(
                      fontFamily: 'PlayfairDisplay',
                      fontWeight: FontWeight.w600,
                    ),
                  ),
                ),
                const SizedBox(height: 26),
                child,
              ],
            ),
          ),
        ),
      ),
    ),
  );
}

class _SignInPanel extends StatelessWidget {
  const _SignInPanel({required this.destination, required this.message});
  final String destination;
  final String message;
  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.stretch,
    children: [
      Text(message),
      const SizedBox(height: 20),
      FilledButton(
        onPressed: () => context.go(
          Uri(
            path: RoutePath.login,
            queryParameters: authRedirectParameters(destination),
          ).toString(),
        ),
        child: const Text('Logga in'),
      ),
      TextButton(
        onPressed: () => context.go(
          Uri(
            path: RoutePath.signup,
            queryParameters: authRedirectParameters(destination),
          ).toString(),
        ),
        child: const Text('Skapa konto'),
      ),
    ],
  );
}

class _ErrorRetry extends StatelessWidget {
  const _ErrorRetry({required this.message, required this.onRetry});
  final String message;
  final VoidCallback onRetry;
  @override
  Widget build(BuildContext context) => Column(
    children: [
      Semantics(liveRegion: true, child: Text(message)),
      const SizedBox(height: 12),
      OutlinedButton(onPressed: onRetry, child: const Text('Försök igen')),
    ],
  );
}
