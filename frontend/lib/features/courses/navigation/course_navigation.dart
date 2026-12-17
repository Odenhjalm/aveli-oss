import 'package:flutter/foundation.dart';
import 'package:flutter/widgets.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/auth_redirect.dart';
import 'package:aveli/core/routing/hash_url_hygiene.dart';

void openCourseOverview(BuildContext context, String slug) {
  _open(context, _courseLocation(context, slug));
}

void openCourseLogin(BuildContext context, String slug) {
  final course = _courseLocation(context, slug);
  _open(
    context,
    context.namedLocation(
      AppRoute.login,
      queryParameters: authRedirectParameters(course),
    ),
  );
}

String _courseLocation(BuildContext context, String slug) =>
    context.namedLocation(AppRoute.course, pathParameters: {'slug': slug});

void _open(BuildContext context, String location) {
  if (kIsWeb) {
    context.go(location, extra: webHistoryEntry);
  } else {
    context.push<void>(location);
  }
}
