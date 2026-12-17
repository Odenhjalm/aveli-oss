import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/auth_redirect.dart';
import 'package:aveli/core/routing/hash_url_hygiene.dart';
import 'package:aveli/shared/navigation/main_menu_destination.dart';

class GoRouterBackButton extends ConsumerWidget {
  const GoRouterBackButton({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return IconButton(
      icon: const Icon(Icons.arrow_back_rounded),
      tooltip: MaterialLocalizations.of(context).backButtonTooltip,
      onPressed: () {
        final router = GoRouter.of(context);
        if (router.canPop()) {
          router.pop();
          return;
        }
        final location = router.routerDelegate.currentConfiguration;
        if (kIsWeb && location.extra == webHistoryEntry) {
          backInBrowserHistory();
          return;
        }
        final destination = MainMenuDestination.fromAppUri(location.uri);
        context.goNamed(
          (destination != null && !destination.requiresAppAccess) ||
                  publicCourseOverview(location.uri) != null
              ? AppRoute.landingRoot
              : AppRoute.home,
        );
      },
    );
  }
}
