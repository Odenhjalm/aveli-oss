import 'package:flutter/material.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/domain/models/user_access.dart';
import 'package:aveli/shared/utils/l10n.dart';

enum AppChromeNavItem {
  home,
  courseCatalog,
  aveliJourney,
  booking,
  teacherHome,
  teacherCommunication,
  studio,
  mediaControl,
  settings,
  profile,
}

extension AppChromeNavItemAuthority on AppChromeNavItem {
  IconData get icon => switch (this) {
    AppChromeNavItem.home => Icons.home_outlined,
    AppChromeNavItem.courseCatalog => Icons.library_books_outlined,
    AppChromeNavItem.aveliJourney => Icons.auto_stories_outlined,
    AppChromeNavItem.booking => Icons.event_available_outlined,
    AppChromeNavItem.teacherHome => Icons.school_outlined,
    AppChromeNavItem.teacherCommunication => Icons.forum_outlined,
    AppChromeNavItem.studio => Icons.edit_outlined,
    AppChromeNavItem.mediaControl => Icons.perm_media_outlined,
    AppChromeNavItem.settings => Icons.settings_outlined,
    AppChromeNavItem.profile => Icons.person_outline,
  };

  String get routeName => switch (this) {
    AppChromeNavItem.home => AppRoute.home,
    AppChromeNavItem.courseCatalog => AppRoute.courseCatalog,
    AppChromeNavItem.aveliJourney => AppRoute.journey,
    AppChromeNavItem.booking => AppRoute.booking,
    AppChromeNavItem.teacherHome => AppRoute.teacherHome,
    AppChromeNavItem.teacherCommunication => AppRoute.teacherCommunication,
    AppChromeNavItem.studio => AppRoute.studio,
    AppChromeNavItem.mediaControl => AppRoute.adminMedia,
    AppChromeNavItem.settings => AppRoute.settings,
    AppChromeNavItem.profile => AppRoute.profile,
  };

  String get routePath => switch (this) {
    AppChromeNavItem.home => RoutePath.home,
    AppChromeNavItem.courseCatalog => RoutePath.courseCatalog,
    AppChromeNavItem.aveliJourney => RoutePath.journey,
    AppChromeNavItem.booking => RoutePath.booking,
    AppChromeNavItem.teacherHome => RoutePath.teacherHome,
    AppChromeNavItem.teacherCommunication => RoutePath.teacherCommunication,
    AppChromeNavItem.studio => RoutePath.studio,
    AppChromeNavItem.mediaControl => RoutePath.adminMedia,
    AppChromeNavItem.settings => RoutePath.settings,
    AppChromeNavItem.profile => RoutePath.profile,
  };

  String? get visibleLabel => switch (this) {
    AppChromeNavItem.home => null,
    AppChromeNavItem.courseCatalog => 'Alla kurser',
    AppChromeNavItem.aveliJourney => 'Aveli Journey',
    AppChromeNavItem.booking => null,
    AppChromeNavItem.teacherHome => null,
    AppChromeNavItem.teacherCommunication => null,
    AppChromeNavItem.studio => null,
    AppChromeNavItem.mediaControl => null,
    AppChromeNavItem.settings => null,
    AppChromeNavItem.profile => null,
  };

  String tooltip(BuildContext context) => switch (this) {
    AppChromeNavItem.home => context.l10n.navHomeTooltip,
    AppChromeNavItem.courseCatalog => context.l10n.navCourseCatalogTooltip,
    AppChromeNavItem.aveliJourney => context.l10n.navAveliJourneyTooltip,
    AppChromeNavItem.booking => 'Bokningar',
    AppChromeNavItem.teacherHome => context.l10n.navTeacherHomeTooltip,
    AppChromeNavItem.teacherCommunication => 'Kommunikation',
    AppChromeNavItem.studio => context.l10n.navStudioTooltip,
    AppChromeNavItem.mediaControl => context.l10n.navMediaControlTooltip,
    AppChromeNavItem.settings => context.l10n.settingsTitle,
    AppChromeNavItem.profile => context.l10n.navProfileTooltip,
  };

  bool isVisibleFor(UserAccessState access, {bool bookingOpen = false}) =>
      switch (this) {
    AppChromeNavItem.courseCatalog => !access.canEnterApp,
    AppChromeNavItem.booking => access.canEnterApp && bookingOpen,
    AppChromeNavItem.home ||
    AppChromeNavItem.aveliJourney ||
    AppChromeNavItem.profile => access.canEnterApp,
    AppChromeNavItem.teacherHome || AppChromeNavItem.teacherCommunication =>
      access.canEnterApp && access.isTeacher,
    AppChromeNavItem.studio =>
      access.canEnterApp && (access.isTeacher || access.isAdmin),
    AppChromeNavItem.settings =>
      access.canEnterApp &&
          (access.isTeacher ||
              (access.entryState?.membershipActive == true &&
                  access.entryState?.membershipTier == 'pro')),
    AppChromeNavItem.mediaControl => access.canEnterApp && access.isAdmin,
  };
}

abstract final class AppChromeNavigation {
  static const List<AppChromeNavItem> publicPrimaryActions = [
    AppChromeNavItem.courseCatalog,
  ];

  static const List<AppChromeNavItem> authenticatedPrimaryActions = [
    AppChromeNavItem.home,
    AppChromeNavItem.aveliJourney,
    AppChromeNavItem.booking,
    AppChromeNavItem.studio,
    AppChromeNavItem.settings,
    AppChromeNavItem.profile,
  ];

  static const List<AppChromeNavItem> homeDashboardActions = [
    AppChromeNavItem.home,
    AppChromeNavItem.aveliJourney,
    AppChromeNavItem.booking,
    AppChromeNavItem.studio,
    AppChromeNavItem.mediaControl,
    AppChromeNavItem.settings,
    AppChromeNavItem.profile,
  ];

  static List<AppChromeNavItem> visibleActions(
    Iterable<AppChromeNavItem> items,
    UserAccessState access, {
    bool bookingOpen = false,
  }) {
    return [
      for (final item in items)
        if (item.isVisibleFor(access, bookingOpen: bookingOpen)) item,
    ];
  }
}

class AppChromeNavIconButton extends StatelessWidget {
  const AppChromeNavIconButton({super.key, required this.item, this.color});

  final AppChromeNavItem item;
  final Color? color;

  @override
  Widget build(BuildContext context) {
    return IconButton(
      tooltip: item.tooltip(context),
      icon: Icon(item.icon, color: color),
      onPressed: () {
        if (item == AppChromeNavItem.settings) {
          context.pushNamed(item.routeName);
        } else {
          context.goNamed(item.routeName);
        }
      },
    );
  }
}
