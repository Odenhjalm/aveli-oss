import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:url_launcher/url_launcher.dart';

import 'package:aveli/core/routing/auth_redirect.dart';
import 'package:aveli/core/routing/hash_url_hygiene.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/core/routing/route_session.dart';

enum MainMenuDestination {
  intro('Introkurserna', Icons.eco_outlined, RoutePath.journey, 'intro'),
  education(
    'Utbildningar',
    Icons.school_outlined,
    RoutePath.journey,
    'education',
  ),
  booking('Boka Session', Icons.event_available_outlined, RoutePath.booking),
  owned('Mina kurser', Icons.menu_book_outlined, RoutePath.home, 'my-courses'),
  offers(
    'Erbjudanden i Aveli',
    Icons.sell_outlined,
    RoutePath.journey,
    'offers',
  ),
  rooms('Klassrum', Icons.co_present_outlined, RoutePath.home, 'classrooms'),
  quality(
    'Kvalitetssäkring',
    Icons.verified_user_outlined,
    RoutePath.qualityAssurance,
  ),
  about('Om oss', Icons.people_outline, 'https://studio.example.invalid/about-2/'),
  contact('Kontakt', Icons.mail_outline, 'https://studio.example.invalid/contact/');

  const MainMenuDestination(this.label, this.icon, this.path, [this.section]);
  final String label;
  final IconData icon;
  final String path;
  final String? section;

  String get location => this == booking
      ? '$path?vy=bolag'
      : section == null ? path : '$path?section=$section';

  bool get isExternal => this == about || this == contact;
  bool get requiresAppAccess => this == owned || this == rooms;

  static MainMenuDestination? fromAppUri(Uri uri) {
    if (uri.hasScheme || uri.hasAuthority) return null;
    for (final item in values) {
      if (item.isExternal) continue;
      if (item == booking) {
        if (uri.toString() == item.location) return item;
        continue;
      }
      if (item.path == uri.path &&
          item.section == uri.queryParameters['section']) {
        return item;
      }
    }
    return null;
  }

  Future<void> open(BuildContext context, {String? to}) async {
    if (!isExternal) {
      if (to == null && fromAppUri(GoRouterState.of(context).uri) == this) {
        return;
      }
      final location = to ?? this.location;
      if (kIsWeb) {
        context.go(location, extra: webHistoryEntry);
      } else {
        var target = location;
        if (requiresAppAccess || this == booking) {
          final session = ProviderScope.containerOf(
            context,
            listen: false,
          ).read(routeSessionSnapshotProvider);
          if (!session.isEntryStateLoading && !session.hasEntryState) {
            target = Uri(
              path: RoutePath.login,
              queryParameters: authRedirectParameters(location),
            ).toString();
          }
        }
        await context.push<void>(target);
      }
      return;
    }
    try {
      final opened = await launchUrl(
        Uri.parse(location),
        mode: kIsWeb ? LaunchMode.platformDefault : LaunchMode.inAppBrowserView,
        webOnlyWindowName: '_blank',
      );
      if (opened) return;
    } on PlatformException {
    }
    if (!context.mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(content: Text('Det gick inte att öppna $label. Försök igen.')),
    );
  }
}
