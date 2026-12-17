import 'package:flutter/widgets.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/routing/auth_redirect.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/shared/navigation/main_menu_destination.dart';

class AccountEntryReturn {
  const AccountEntryReturn._(this.location);

  final String location;

  static AccountEntryReturn? fromUri(Uri? uri) {
    if (uri == null) return null;
    final course = publicCourseOverview(uri);
    if (course != null) return AccountEntryReturn._(course);
    final menu = MainMenuDestination.fromAppUri(uri);
    return menu?.requiresAppAccess == true
        ? AccountEntryReturn._(menu!.location)
        : null;
  }

  static AccountEntryReturn? pending(BuildContext context) {
    if (GoRouter.maybeOf(context) == null) return null;
    final redirect = readAuthRedirect(GoRouterState.of(context).uri);
    return fromUri(redirect == null ? null : Uri.tryParse(redirect));
  }

  String throughEntryStep(String next) {
    if (next == RoutePath.home) return location;
    final uri = Uri.parse(next);
    return uri
        .replace(
          queryParameters: {...uri.queryParameters, 'redirect': location},
        )
        .toString();
  }
}
