import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/features/paywall/application/membership_upgrade_offers.dart';

class LiveLessonUpgradeOffer extends ConsumerWidget {
  const LiveLessonUpgradeOffer({super.key, required this.onViewMembership});

  static const title = 'Du har använt din gratislektion';
  static const subscribeLabel = 'Bli prenumerant';

  final VoidCallback? onViewMembership;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return AlertDialog(
      scrollable: true,
      title: const Text(title),
      content: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const Text('Med en prenumeration kan du delta i fler livelektioner.'),
          if (onViewMembership != null) ...[
            const SizedBox(height: 12),
            ref
                .watch(membershipUpgradeOffersProvider)
                .when(
                  loading: () => const Text('Hämtar månadspriset…'),
                  error: (_, _) => _retryPrice(ref),
                  data: (offers) {
                    final monthly = offers
                        .where((o) => o.checkoutInterval == 'month')
                        .firstOrNull;
                    if (monthly == null) return _retryPrice(ref);
                    return Text(
                      '${monthly.name}\n${monthly.price}',
                      style: Theme.of(context).textTheme.titleMedium,
                    );
                  },
                ),
          ],
        ],
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.pop(context),
          child: const Text('Stäng'),
        ),
        if (onViewMembership != null)
          FilledButton(
            onPressed: onViewMembership,
            child: const Text(subscribeLabel),
          ),
      ],
    );
  }

  Widget _retryPrice(WidgetRef ref) => TextButton(
    onPressed: () => ref.invalidate(membershipUpgradeOffersProvider),
    child: const Text('Månadspriset kunde inte hämtas. Försök igen'),
  );
}
