import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:uuid/uuid.dart';

import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/release/learner_release_ui_policy.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/gift_cards/data/gift_card_api.dart';
import 'package:aveli/features/gift_cards/presentation/gift_card_presentation.dart';
import 'package:aveli/features/gift_cards/presentation/gift_ribbon_painting.dart';
import 'package:aveli/features/discovery/data/discovery_repository.dart';

final giftClockProvider = Provider<DateTime Function()>((ref) => DateTime.now);

bool isAdventGiftCampaign(DateTime now) {
  final utc = now.toUtc();
  return !utc.isBefore(DateTime.utc(2026, 11, 28, 23)) &&
      utc.isBefore(DateTime.utc(2026, 12, 31, 23));
}

bool isGiftCampaignMonth(DateTime now) =>
    isAdventGiftCampaign(now) ||
    now.toUtc().add(const Duration(hours: 1)).month == DateTime.december;

String giftPurchaseLocation(
  GiftProduct product, {
  String? requestId,
  bool trio = false,
}) => Uri(
  path: RoutePath.giftCardPurchase,
  queryParameters: {
    if (trio) 'quantity': '3',
    'kind': product.kind.wireName,
    'product_id': product.productId,
    'request_id': requestId ?? const Uuid().v4(),
  },
).toString();

class GiftPurchaseButton extends ConsumerStatefulWidget {
  const GiftPurchaseButton({
    super.key,
    required this.kind,
    required this.productId,
    required this.purchaseActionAvailable,
    this.busy = false,
    this.packagePreview,
    this.maxWidth = 360,
    this.alignment = Alignment.center,
  });

  final GiftProductKind kind;
  final String productId;
  final bool purchaseActionAvailable;
  final bool busy;
  final SpecialOfferPackageView? packagePreview;
  final double maxWidth;
  final Alignment alignment;

  @override
  ConsumerState<GiftPurchaseButton> createState() => _GiftPurchaseButtonState();
}

class _GiftPurchaseButtonState extends ConsumerState<GiftPurchaseButton>
    with WidgetsBindingObserver {
  Timer? _clock;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _clock = Timer.periodic(const Duration(seconds: 30), (_) {
      if (mounted) setState(() {});
    });
  }

  @override
  void dispose() {
    _clock?.cancel();
    WidgetsBinding.instance.removeObserver(this);
    super.dispose();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed && mounted) {
      ref.invalidate(
        giftQuoteProvider((kind: widget.kind, productId: widget.productId)),
      );
      setState(() {});
    }
  }

  @override
  Widget build(BuildContext context) {
    if (!widget.purchaseActionAvailable ||
        !isGiftCampaignMonth(ref.watch(giftClockProvider)()) ||
        !ref.watch(appConfigProvider).stripePurchaseInitiationEnabled ||
        ref.watch(learnerReleaseUiPolicyProvider).hideCheckout) {
      return const SizedBox.shrink();
    }
    final product = (kind: widget.kind, productId: widget.productId);
    final quote = ref.watch(giftQuoteProvider(product)).asData?.value;
    if (quote == null || !quote.available) return const SizedBox.shrink();
    final trio =
        widget.kind == GiftProductKind.specialOffer &&
        quote.trioTermsHash != null;
    final button = GiftRibbonButton(
      label: trio ? 'Köp tre presentkort för två' : 'Köp som presentkort',
      onPressed: widget.busy
          ? null
          : () => context.push(giftPurchaseLocation(product, trio: trio)),
    );
    return Padding(
      padding: const EdgeInsets.only(top: 12),
      child: Align(
        alignment: widget.alignment,
        child: ConstrainedBox(
          constraints: BoxConstraints(maxWidth: widget.maxWidth),
          child: trio && widget.packagePreview != null
              ? Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    GiftCardPresentation.offer(
                      quote: quote,
                      kind: widget.kind,
                      trio: true,
                      package: widget.packagePreview,
                    ),
                    const SizedBox(height: 10),
                    button,
                  ],
                )
              : button,
        ),
      ),
    );
  }
}

class GiftRibbonButton extends StatelessWidget {
  const GiftRibbonButton({
    super.key,
    required this.onPressed,
    this.label = 'Köp som presentkort',
  });
  final VoidCallback? onPressed;
  final String label;

  @override
  Widget build(BuildContext context) {
    return DecoratedBox(
      decoration: BoxDecoration(
        borderRadius: BorderRadius.circular(14),
        gradient: const LinearGradient(
          colors: [Color(0xFFB32638), Color(0xFF86152A)],
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
        ),
        boxShadow: [
          BoxShadow(
            color: const Color(0xFF86152A).withValues(alpha: 0.20),
            blurRadius: 14,
            offset: const Offset(0, 4),
          ),
        ],
      ),
      child: CustomPaint(
        painter: const _GiftRibbonPainter(),
        child: FilledButton(
          onPressed: onPressed,
          style: FilledButton.styleFrom(
            backgroundColor: Colors.transparent,
            disabledBackgroundColor: Colors.white.withValues(alpha: 0.12),
            foregroundColor: const Color(0xFFFFF8E8),
            disabledForegroundColor: const Color(
              0xFFFFF8E8,
            ).withValues(alpha: 0.55),
            shadowColor: Colors.transparent,
            minimumSize: const Size(double.infinity, 56),
            padding: const EdgeInsets.fromLTRB(68, 15, 18, 15),
            shape: RoundedRectangleBorder(
              borderRadius: BorderRadius.circular(14),
            ),
            textStyle: Theme.of(context).textTheme.labelLarge?.copyWith(
              fontWeight: FontWeight.w800,
              fontSize: 15,
              height: 1.3,
            ),
          ),
          child: Text(label, textAlign: TextAlign.center),
        ),
      ),
    );
  }
}

class _GiftRibbonPainter extends CustomPainter {
  const _GiftRibbonPainter();

  @override
  void paint(Canvas canvas, Size size) {
    canvas.save();
    canvas.clipRRect(
      RRect.fromRectAndRadius(Offset.zero & size, const Radius.circular(14)),
    );
    final mid = size.height / 2;
    const knot = 36.5;
    paintSatinBand(
      canvas,
      Rect.fromLTWH(knot - 4.5, 0, 9, size.height),
      GiftRibbonSatin.gold,
    );
    paintSatinBand(
      canvas,
      Rect.fromLTWH(0, mid - 4.5, knot, 9),
      GiftRibbonSatin.gold,
    );
    paintGiftBow(canvas, Offset(knot, mid - 2), 21, GiftRibbonSatin.gold);
    canvas.restore();
  }

  @override
  bool shouldRepaint(covariant _GiftRibbonPainter oldDelegate) => false;
}
