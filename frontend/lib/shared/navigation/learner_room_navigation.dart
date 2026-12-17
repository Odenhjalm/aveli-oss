import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/routing/app_routes.dart';

const learnerRoomSwipeRouteOrder = <String>[
  AppRoute.home,
  AppRoute.courseCatalog,
  AppRoute.journey,
  AppRoute.community,
  AppRoute.profile,
  AppRoute.settings,
  AppRoute.booking,
  AppRoute.tarot,
];

final learnerRoomSwipeNavigationEnabledProvider = Provider<bool>((ref) {
  return ref.watch(
    appConfigProvider.select(
      (config) => config.iphoneReadySwipeNavigationEnabled,
    ),
  );
});

int learnerRoomSwipeIndexOf(String routeName) {
  return learnerRoomSwipeRouteOrder.indexOf(routeName);
}

String? previousLearnerRoomRouteName(String routeName) {
  final index = learnerRoomSwipeIndexOf(routeName);
  if (index <= 0) {
    return null;
  }
  return learnerRoomSwipeRouteOrder[index - 1];
}

String? nextLearnerRoomRouteName(String routeName) {
  final index = learnerRoomSwipeIndexOf(routeName);
  if (index < 0 || index >= learnerRoomSwipeRouteOrder.length - 1) {
    return null;
  }
  return learnerRoomSwipeRouteOrder[index + 1];
}
