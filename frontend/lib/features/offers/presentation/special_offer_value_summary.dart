import 'package:flutter/material.dart';

import 'package:aveli/features/discovery/data/discovery_repository.dart';
import 'package:aveli/shared/theme/design_tokens.dart';

class SpecialOfferValueSummary extends StatelessWidget {
  const SpecialOfferValueSummary({super.key, required this.summary});

  final SpecialOfferValueSummaryData summary;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Text(
          summary.packagePriceText,
          key: const ValueKey('special-offer-value-price'),
          style: theme.textTheme.titleLarge?.copyWith(
            color: DesignTokens.bodyTextColor,
            fontWeight: FontWeight.w900,
          ),
        ),
        const SizedBox(height: 8),
        Text(
          summary.calculationText,
          key: const ValueKey('special-offer-value-calculation'),
          style: theme.textTheme.bodySmall?.copyWith(
            color: DesignTokens.bodyTextColor,
            fontSize: 13,
            height: 1.55,
            fontStyle: FontStyle.italic,
          ),
        ),
        if (summary.savingText case final saving?) ...[
          const SizedBox(height: 10),
          Text(
            saving,
            key: const ValueKey('special-offer-value-saving'),
            style: theme.textTheme.titleMedium?.copyWith(
              color: DesignTokens.bodyTextColor,
              fontWeight: FontWeight.w800,
            ),
          ),
        ],
      ],
    );
  }
}
