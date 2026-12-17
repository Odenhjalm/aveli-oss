import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/core/release/learner_release_ui_policy.dart';
import 'package:aveli/features/payments/presentation/membership_tier_election_offers.dart';
import 'package:aveli/shared/theme/design_tokens.dart';
import 'package:aveli/shared/theme/ui_consts.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';
import 'package:aveli/shared/widgets/semantic_text.dart';

class MembershipTierElectionCards extends ConsumerWidget {
  const MembershipTierElectionCards({
    super.key,
    required this.saving,
    required this.onChoose,
  });

  final bool saving;
  final ValueChanged<String> onChoose;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final hidePaid = ref
        .watch(learnerReleaseUiPolicyProvider)
        .hideSubscriptionEconomy;
    final free = _TierCard(
      key: const ValueKey('tier-card-free'),
      name: 'Nyfiken',
      price: const _PriceHeadline('0 kr'),
      priceDetails: const [Text('utan slutdatum')],
      benefits: const [
        'En introkurs i taget, med alla kursens lektioner',
        'Klassrummet som din introkurs öppnar',
        'Läs klassrummets permanenta samtal',
        'Delta i en live-lektion, en gång, och skriv i dess tillfälliga chatt',
      ],
      actionLabel: 'Börja som Nyfiken',
      actionKey: const ValueKey('tier-choice-free'),
      onPressed: saving ? null : () => onChoose('free'),
      accent: kBrandTurquoise,
    );
    if (hidePaid) return free;
    final prices = ref.watch(membershipTierElectionOffersProvider);
    final paid = _TierCard(
      key: const ValueKey('tier-card-paid'),
      name: 'Medlem',
      price: prices.when(
        data: (offer) => _PriceHeadline(offer.headline),
        loading: () => const Text('Hämtar medlemspris…'),
        error: (_, _) => const Text('Priset kunde inte hämtas just nu.'),
      ),
      priceDetails: prices.when(
        data: (offer) => [for (final line in offer.details) Text(line)],
        loading: () => const [],
        error: (_, _) => [
          TextButton(
            onPressed: saving
                ? null
                : () => ref.invalidate(membershipTierElectionOffersProvider),
            child: const Text('Hämta priset igen'),
          ),
        ],
      ),
      introduction: 'Allt i Nyfiken, och dessutom',
      benefits: const [
        'Alla live-lektioner',
        'Skriv i klassrummets permanenta samtal',
        'Ladda ner lärarens kursmaterial',
      ],
      actionLabel: 'Bli medlem',
      actionKey: const ValueKey('tier-choice-paid'),
      onPressed: saving ? null : () => onChoose('paid'),
      accent: kBrandAzure,
    );
    return LayoutBuilder(
      builder: (context, constraints) {
        if (constraints.maxWidth < 552) {
          return Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [free, const SizedBox(height: 20), paid],
          );
        }
        return IntrinsicHeight(
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Expanded(child: free),
              const SizedBox(width: 20),
              Expanded(child: paid),
            ],
          ),
        );
      },
    );
  }
}

class _TierCard extends StatelessWidget {
  const _TierCard({
    super.key,
    required this.name,
    required this.price,
    required this.priceDetails,
    required this.benefits,
    required this.actionLabel,
    required this.actionKey,
    required this.onPressed,
    required this.accent,
    this.introduction,
  });

  final String name;
  final Widget price;
  final List<Widget> priceDetails;
  final String? introduction;
  final List<String> benefits;
  final String actionLabel;
  final Key actionKey;
  final VoidCallback? onPressed;
  final Color accent;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Container(
      padding: const EdgeInsets.all(24),
      decoration: BoxDecoration(
        color: Colors.white,
        borderRadius: BorderRadius.circular(24),
        border: Border.all(color: accent.withValues(alpha: 0.45)),
        boxShadow: const [
          BoxShadow(
            color: Color(0x14000000),
            blurRadius: 24,
            offset: Offset(0, 8),
          ),
        ],
      ),
      child: IntrinsicHeight(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          mainAxisSize: MainAxisSize.min,
          children: [
            SectionHeading(
              name,
              baseStyle: theme.textTheme.headlineSmall,
              maxLines: null,
              overflow: null,
            ),
            const SizedBox(height: 16),
            price,
            const SizedBox(height: 4),
            ...priceDetails,
            const SizedBox(height: 24),
            if (introduction != null) ...[
              Text(
                introduction!,
                style: theme.textTheme.bodyMedium?.copyWith(
                  fontWeight: FontWeight.w700,
                ),
              ),
              const SizedBox(height: 16),
            ],
            for (final benefit in benefits) ...[
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Icon(Icons.check_rounded, size: 20, color: accent),
                  const SizedBox(width: 10),
                  Expanded(
                    child: Text(
                      benefit,
                      style: theme.textTheme.bodyMedium?.copyWith(height: 1.5),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 14),
            ],
            const SizedBox(height: 10),
            const Spacer(),
            SizedBox(
              width: double.infinity,
              child: GradientButton(
                key: actionKey,
                gradient: LinearGradient(
                  colors: [
                    Color.alphaBlend(const Color(0x73000000), accent),
                    Color.alphaBlend(const Color(0x73000000), accent),
                  ],
                ),
                onPressed: onPressed,
                child: SizedBox(
                  width: double.infinity,
                  child: Text(
                    actionLabel,
                    textAlign: TextAlign.center,
                    style: const TextStyle(
                      color: DesignTokens.buttonForegroundColor,
                      fontWeight: FontWeight.w700,
                    ),
                  ),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}

class _PriceHeadline extends StatelessWidget {
  const _PriceHeadline(this.text);
  final String text;

  @override
  Widget build(BuildContext context) => Text(
    text,
    style: Theme.of(
      context,
    ).textTheme.headlineSmall?.copyWith(fontWeight: FontWeight.w800),
  );
}
