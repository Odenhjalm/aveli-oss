import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:aveli/features/paywall/application/membership_upgrade_offers.dart';

class MembershipUpgradeOffer extends ConsumerWidget {
  const MembershipUpgradeOffer({
    super.key, required this.benefit, required this.onViewMembership,
  });
  final String benefit;
  final VoidCallback onViewMembership;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return Card(child: Padding(
      padding: const EdgeInsets.all(16),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Text('Fortsätt med ett betalt medlemskap',
          style: Theme.of(context).textTheme.titleMedium),
        const SizedBox(height: 8),
        Text(benefit),
        const SizedBox(height: 12),
        const MembershipUpgradePrices(),
        const SizedBox(height: 12),
        FilledButton(onPressed: onViewMembership, child: const Text('Se medlemskap')),
      ]),
    ));
  }
}

class MembershipUpgradePrices extends ConsumerWidget {
  const MembershipUpgradePrices({super.key});
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return ref.watch(membershipUpgradeOffersProvider).when(
          loading: () => const Text('Hämtar medlemskap och pris…'),
          error: (error, stack) => Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text('Priset kunde inte hämtas just nu.'),
              TextButton(
                onPressed: () => ref.invalidate(membershipUpgradeOffersProvider),
                child: const Text('Hämta priset igen'),
              ),
            ],
          ),
          data: (values) => Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [for (final offer in values) ...[
              Text(offer.name), Text(offer.price), const SizedBox(height: 8),
            ]],
          ),
        );
  }
}
