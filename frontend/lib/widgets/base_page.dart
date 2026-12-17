import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:url_launcher/url_launcher.dart';

import 'package:aveli/core/consent/consent_service.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/shared/theme/design_tokens.dart';
import 'app_logo.dart';

class BasePage extends StatelessWidget {
  const BasePage({super.key, required this.child, this.logoSize = 150});

  final Widget child;
  final double logoSize;

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final hasBoundedHeight = constraints.maxHeight.isFinite;
        final body = hasBoundedHeight
            ? Expanded(child: child)
            : Flexible(fit: FlexFit.loose, child: child);
        final showLogo = logoSize > 0;
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            if (showLogo) AppLogo(size: logoSize),
            body,
          ],
        );
      },
    );
  }
}

class LegalLinks extends ConsumerWidget {
  const LegalLinks({super.key, this.includeBottomSafePadding = true});

  final bool includeBottomSafePadding;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final frontendBaseUrl = ref.watch(
      appConfigProvider.select((config) => config.frontendBaseUrl),
    );
    final termsUri = environmentBoundFrontendRouteUri(
      frontendBaseUrl: frontendBaseUrl,
      routePath: RoutePath.terms,
    );
    final privacyUri = environmentBoundFrontendRouteUri(
      frontendBaseUrl: frontendBaseUrl,
      routePath: RoutePath.privacy,
    );
    final dataDeletionUri = environmentBoundFrontendRouteUri(
      frontendBaseUrl: frontendBaseUrl,
      routePath: RoutePath.dataDeletion,
    );
    final bottomPadding = includeBottomSafePadding
        ? _bottomNavPadding(context)
        : 0.0;
    return Padding(
      padding: EdgeInsets.fromLTRB(16, 12, 16, 16 + bottomPadding),
      child: Wrap(
        alignment: WrapAlignment.center,
        spacing: 12,
        runSpacing: 4,
        children: [
          _LegalLinkButton(label: 'Terms of Service', uri: termsUri),
          _LegalLinkButton(label: 'Privacy Policy', uri: privacyUri),
          _LegalLinkButton(label: 'Data Deletion', uri: dataDeletionUri),
        ],
      ),
    );
  }
}

class _LegalLinkButton extends StatelessWidget {
  const _LegalLinkButton({required this.label, required this.uri});

  final String label;
  final Uri? uri;

  @override
  Widget build(BuildContext context) {
    final target = uri;
    return TextButton(
      onPressed: target == null
          ? null
          : () async {
              await launchUrl(target, mode: LaunchMode.externalApplication);
            },
      style: TextButton.styleFrom(
        foregroundColor: DesignTokens.infoAccentTextColor,
      ),
      child: Text(label),
    );
  }
}

class CookieSettingsLink extends ConsumerWidget {
  const CookieSettingsLink({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    ref.watch(consentServiceProvider);
    final service = ref.read(consentServiceProvider.notifier);
    if (!service.pixelConfigured) return const SizedBox.shrink();
    return Padding(
      padding: const EdgeInsets.only(bottom: 8),
      child: TextButton(
        key: const ValueKey<String>('cookie-settings-link'),
        onPressed: () => unawaited(service.reopenChoice()),
        style: TextButton.styleFrom(
          foregroundColor: DesignTokens.infoAccentTextColor,
        ),
        child: const Text('Cookieinställningar'),
      ),
    );
  }
}

double _bottomNavPadding(BuildContext context) {
  final scaffold = Scaffold.maybeOf(context);
  final bottomNav = scaffold?.widget.bottomNavigationBar;
  if (scaffold == null || bottomNav == null || !scaffold.widget.extendBody) {
    return 0;
  }

  if (bottomNav is NavigationBar) {
    return bottomNav.height ?? NavigationBarTheme.of(context).height ?? 80;
  }

  if (bottomNav is BottomNavigationBar) {
    return kBottomNavigationBarHeight;
  }

  if (bottomNav is PreferredSizeWidget) {
    return bottomNav.preferredSize.height;
  }

  return kBottomNavigationBarHeight;
}
