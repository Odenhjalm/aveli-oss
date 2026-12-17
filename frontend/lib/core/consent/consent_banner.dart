import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/core/consent/consent_banner_copy.dart';
import 'package:aveli/core/consent/consent_service.dart';
import 'package:aveli/core/routing/app_router.dart';
import 'package:aveli/core/routing/route_paths.dart';

class ConsentBanner extends ConsumerStatefulWidget {
  const ConsentBanner({super.key});

  @override
  ConsumerState<ConsentBanner> createState() => _ConsentBannerState();
}

class _ConsentBannerState extends ConsumerState<ConsentBanner> {
  @override
  void initState() {
    super.initState();
    scheduleMicrotask(() {
      if (!mounted) return;
      unawaited(ref.read(consentServiceProvider.notifier).hydrate());
    });
  }

  @override
  Widget build(BuildContext context) {
    ref.watch(consentServiceProvider);
    final service = ref.read(consentServiceProvider.notifier);
    if (!service.shouldShowBanner) {
      return const SizedBox.shrink(
        key: ValueKey<String>('consent-banner-absent'),
      );
    }

    final textTheme = Theme.of(context).textTheme;
    return SafeArea(
      child: Align(
        alignment: Alignment.bottomCenter,
        child: Padding(
          padding: const EdgeInsets.fromLTRB(16, 0, 16, 12),
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 560),
            child: Card(
              key: const ValueKey<String>('consent-banner'),
              child: Padding(
                padding: const EdgeInsets.all(16),
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Flexible(
                      child: SingleChildScrollView(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              consentBannerTitle,
                              style: textTheme.titleMedium?.copyWith(
                                fontWeight: FontWeight.w700,
                              ),
                            ),
                            const SizedBox(height: 8),
                            Text(
                              consentBannerBody,
                              style: textTheme.bodyMedium,
                            ),
                          ],
                        ),
                      ),
                    ),
                    const SizedBox(height: 12),
                    IntrinsicHeight(
                      child: Row(
                        crossAxisAlignment: CrossAxisAlignment.stretch,
                        children: [
                          Expanded(
                            child: OutlinedButton(
                              key: const ValueKey<String>(
                                'consent-banner-decline',
                              ),
                              onPressed: () => unawaited(
                                ref
                                    .read(consentServiceProvider.notifier)
                                    .declineMarketing(),
                              ),
                              child: const Text('Avvisa'),
                            ),
                          ),
                          const SizedBox(width: 12),
                          Expanded(
                            child: OutlinedButton(
                              key: const ValueKey<String>(
                                'consent-banner-accept',
                              ),
                              onPressed: () => unawaited(
                                ref
                                    .read(consentServiceProvider.notifier)
                                    .grantMarketing(),
                              ),
                              child: const Text('Acceptera'),
                            ),
                          ),
                        ],
                      ),
                    ),
                    Align(
                      alignment: Alignment.centerLeft,
                      child: TextButton(
                        key: const ValueKey<String>('consent-banner-privacy'),
                        onPressed: () =>
                            ref.read(appRouterProvider).push(RoutePath.privacy),
                        child: const Text('Integritetspolicy'),
                      ),
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}
