import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/release/learner_release_ui_policy.dart';
import 'package:aveli/shared/theme/design_tokens.dart';
import 'package:aveli/shared/theme/ui_consts.dart';

@immutable
class PaymentMethodMark {
  const PaymentMethodMark({
    required this.id,
    required this.name,
    required this.assetName,
    required this.width,
  });

  final String id;

  final String name;

  final String assetName;

  final double width;

  static const double height = 26;
}

class PaymentMethodMarks extends ConsumerWidget {
  const PaymentMethodMarks({
    super.key,
    required this.purchaseActionAvailable,
    this.maxWidth,
    this.alignment = Alignment.center,
    this.topSpacing = 8,
  });

  final bool purchaseActionAvailable;

  final double? maxWidth;

  final Alignment alignment;

  final double topSpacing;

  static const ValueKey<String> trayKey = ValueKey<String>(
    'payment-method-marks',
  );
  static const ValueKey<String> captionKey = ValueKey<String>(
    'payment-method-marks-caption',
  );
  static const String semanticsLabel =
      'Betala med kort (Mastercard eller Visa), Klarna eller PayPal.';
  static const String klarnaCaption =
      'Klarna visas i kassan vid köp från Sverige.';

  static const List<PaymentMethodMark> marks = <PaymentMethodMark>[
    PaymentMethodMark(
      id: 'mastercard',
      name: 'Mastercard',
      assetName: '',
      width: 41,
    ),
    PaymentMethodMark(
      id: 'visa',
      name: 'Visa',
      assetName: '',
      width: 77,
    ),
    PaymentMethodMark(
      id: 'klarna',
      name: 'Klarna',
      assetName: '',
      width: 60,
    ),
    PaymentMethodMark(
      id: 'paypal',
      name: 'PayPal',
      assetName: '',
      width: 22,
    ),
  ];

  static ValueKey<String> markKey(String id) =>
      ValueKey<String>('payment-mark-$id');

  static bool isVisible({
    required bool purchaseActionAvailable,
    required AppConfig config,
    required LearnerReleaseUiPolicy releasePolicy,
  }) {
    return purchaseActionAvailable &&
        config.stripePurchaseInitiationEnabled &&
        !releasePolicy.hideCheckout;
  }

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    if (!purchaseActionAvailable) return const SizedBox.shrink();
    final config = ref.watch(appConfigProvider);
    final releasePolicy = ref.watch(learnerReleaseUiPolicyProvider);
    if (!isVisible(
      purchaseActionAvailable: purchaseActionAvailable,
      config: config,
      releasePolicy: releasePolicy,
    )) {
      return const SizedBox.shrink();
    }

    final textTheme = Theme.of(context).textTheme;
    final crossAxisAlignment = alignment.x < 0
        ? CrossAxisAlignment.start
        : alignment.x > 0
        ? CrossAxisAlignment.end
        : CrossAxisAlignment.center;
    final textAlign = alignment.x < 0
        ? TextAlign.start
        : alignment.x > 0
        ? TextAlign.end
        : TextAlign.center;

    Widget content = Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: crossAxisAlignment,
      children: [
        Semantics(
          container: true,
          label: semanticsLabel,
          child: DecoratedBox(
            key: trayKey,
            decoration: const BoxDecoration(
              color: Colors.white,
              borderRadius: br12,
              border: Border.fromBorderSide(
                BorderSide(color: Color(0x14000000)),
              ),
            ),
            child: Padding(
              padding: const EdgeInsets.all(11),
              child: Wrap(
                spacing: 10,
                runSpacing: 8,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  for (final mark in marks)
                    SizedBox(
                      key: markKey(mark.id),
                      width: mark.width,
                      height: PaymentMethodMark.height,
                      child: FittedBox(child: Text(mark.name)),
                    ),
                ],
              ),
            ),
          ),
        ),
        gap4,
        Text(
          klarnaCaption,
          key: captionKey,
          textAlign: textAlign,
          style: textTheme.bodySmall?.copyWith(
            color: DesignTokens.mutedTextColor,
          ),
        ),
      ],
    );
    content = Padding(
      padding: EdgeInsets.only(top: topSpacing),
      child: content,
    );
    final width = maxWidth;
    if (width != null) {
      content = ConstrainedBox(
        constraints: BoxConstraints(maxWidth: width),
        child: content,
      );
    }
    return Align(alignment: alignment, child: content);
  }
}
