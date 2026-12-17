import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/core/consent/consent_banner_copy.dart';
import 'package:aveli/core/consent/consent_service.dart';
import 'package:aveli/shared/widgets/glass_card.dart';

class ConsentSettingsSection extends ConsumerWidget {
  const ConsentSettingsSection({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final snapshot = ref.watch(consentServiceProvider);
    final service = ref.read(consentServiceProvider.notifier);
    if (!service.pixelConfigured || !snapshot.hydrated) {
      return const SizedBox.shrink(
        key: ValueKey<String>('profile-consent-settings-absent'),
      );
    }

    final t = Theme.of(context).textTheme;
    final granted = snapshot.choice == MarketingConsentChoice.granted;
    return GlassCard(
      key: const ValueKey<String>('profile-consent-settings'),
      padding: const EdgeInsets.all(16),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: [
          Text(
            'Cookies och spårning',
            style: t.titleMedium?.copyWith(fontWeight: FontWeight.w700),
          ),
          const SizedBox(height: 8),
          Text(
            consentBannerTitle,
            key: const ValueKey<String>('profile-consent-title'),
            style: t.bodyMedium?.copyWith(fontWeight: FontWeight.w600),
          ),
          const SizedBox(height: 4),
          Text(
            consentBannerBody,
            key: const ValueKey<String>('profile-consent-body'),
            style: t.bodyMedium,
          ),
          SwitchListTile.adaptive(
            key: const ValueKey<String>('profile-consent-toggle'),
            dense: true,
            contentPadding: EdgeInsets.zero,
            title: Text(
              granted ? 'Annonsmätning: på' : 'Annonsmätning: av',
              style: t.bodyMedium,
            ),
            value: granted,
            onChanged: (enabled) => unawaited(
              enabled ? service.grantMarketing() : service.declineMarketing(),
            ),
          ),
        ],
      ),
    );
  }
}
