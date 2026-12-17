import 'dart:io';

import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/data/models/profile.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/domain/models/user_access.dart';
import 'package:aveli/core/release/learner_release_ui_policy.dart';
import 'package:aveli/features/auth/application/user_access_provider.dart';
import 'package:aveli/features/payments/data/teacher_session_providers.dart';
import 'package:aveli/shared/navigation/app_chrome_navigation.dart';
import 'package:aveli/shared/widgets/top_nav_action_buttons.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

const _studentEntry = EntryState(
  canEnterApp: true,
  onboardingState: EntryOnboardingState.completed,
  onboardingCompleted: true,
  membershipActive: true,
  needsOnboarding: false,
  needsPayment: false,
  role: 'student',
);

const _preEntry = EntryState(
  canEnterApp: false,
  onboardingState: EntryOnboardingState.completed,
  onboardingCompleted: true,
  membershipActive: false,
  needsOnboarding: false,
  needsPayment: true,
  role: 'student',
);

Profile _profile() {
  return Profile(
    id: 'user-1',
    email: 'demo-5d948c5@example.invalid',
    createdAt: DateTime(2024, 1, 1),
    updatedAt: DateTime(2024, 1, 1),
  );
}

UserAccessState _access(EntryState? entryState) {
  final profile = entryState == null ? null : _profile();
  return UserAccessState(
    profile: profile,
    effectiveProfile: entryState?.canEnterApp == true ? profile : null,
    entryState: entryState,
  );
}

Future<void> _pumpTopNav(
  WidgetTester tester,
  UserAccessState access, {
  LearnerReleaseUiPolicy releasePolicy = LearnerReleaseUiPolicy.inactive,
  bool bookingOpen = false,
}) async {
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        userAccessProvider.overrideWithValue(access),
        learnerReleaseUiPolicyProvider.overrideWithValue(releasePolicy),
        bookingEntryOpenProvider.overrideWith((ref) async => bookingOpen),
      ],
      child: const MaterialApp(home: Scaffold(body: TopNavActionButtons())),
    ),
  );
}

void main() {
  group('the way in to the booking page', () {
    test('is the booking route, under the page\'s own name', () {
      expect(AppChromeNavItem.booking.routeName, AppRoute.booking);
      expect(AppChromeNavItem.booking.routePath, RoutePath.booking);
      expect(AppChromeNavItem.booking.icon, Icons.event_available_outlined);
      expect(AppChromeNavItem.booking.visibleLabel, isNull);
    });

    test('is shown only to a member inside the app, and only when the surface answers', () {
      for (final actions in [
        AppChromeNavigation.homeDashboardActions,
        AppChromeNavigation.authenticatedPrimaryActions,
      ]) {
        final open = AppChromeNavigation.visibleActions(
          actions,
          _access(_studentEntry),
          bookingOpen: true,
        );
        expect(
          open.indexOf(AppChromeNavItem.booking),
          open.indexOf(AppChromeNavItem.aveliJourney) + 1,
        );
        expect(
          AppChromeNavigation.visibleActions(actions, _access(_studentEntry)),
          isNot(contains(AppChromeNavItem.booking)),
        );
        expect(
          AppChromeNavigation.visibleActions(
            actions,
            _access(_preEntry),
            bookingOpen: true,
          ),
          isNot(contains(AppChromeNavItem.booking)),
        );
      }
      expect(
        AppChromeNavigation.publicPrimaryActions,
        isNot(contains(AppChromeNavItem.booking)),
      );
    });

    testWidgets('the icon appears when the booking surface answers', (
      tester,
    ) async {
      await _pumpTopNav(tester, _access(_studentEntry), bookingOpen: true);
      await tester.pump();
      expect(find.byTooltip('Bokningar'), findsOneWidget);
      expect(find.byIcon(Icons.event_available_outlined), findsOneWidget);
    });

    testWidgets('no icon while the booking surface is dark', (tester) async {
      await _pumpTopNav(tester, _access(_studentEntry));
      await tester.pump();
      expect(find.byTooltip('Bokningar'), findsNothing);
      expect(find.byIcon(Icons.event_available_outlined), findsNothing);
    });

    testWidgets('a visitor outside the app is never asked about', (
      tester,
    ) async {
      var asked = 0;
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            userAccessProvider.overrideWithValue(_access(_preEntry)),
            learnerReleaseUiPolicyProvider.overrideWithValue(
              LearnerReleaseUiPolicy.inactive,
            ),
            bookingEntryOpenProvider.overrideWith((ref) async {
              asked++;
              return true;
            }),
          ],
          child: const MaterialApp(home: Scaffold(body: TopNavActionButtons())),
        ),
      );
      await tester.pump();
      expect(asked, 0);
      expect(find.byTooltip('Bokningar'), findsNothing);
    });
  });

  group('app chrome navigation authority', () {
    test('keeps Home icon-only and owned by the /home route', () {
      expect(AppChromeNavItem.home.routeName, AppRoute.home);
      expect(AppChromeNavItem.home.routePath, RoutePath.home);
      expect(AppChromeNavItem.home.icon, Icons.home_outlined);
      expect(AppChromeNavItem.home.visibleLabel, isNull);
    });

    test('keeps course and Journey identities off the house icon', () {
      expect(AppChromeNavItem.courseCatalog.routeName, AppRoute.courseCatalog);
      expect(AppChromeNavItem.courseCatalog.routePath, RoutePath.courseCatalog);
      expect(AppChromeNavItem.courseCatalog.visibleLabel, 'Alla kurser');
      expect(AppChromeNavItem.courseCatalog.icon, isNot(Icons.home_outlined));
      expect(AppChromeNavItem.courseCatalog.icon, isNot(Icons.home));

      expect(AppChromeNavItem.aveliJourney.routeName, AppRoute.journey);
      expect(AppChromeNavItem.aveliJourney.routePath, RoutePath.journey);
      expect(AppChromeNavItem.aveliJourney.visibleLabel, 'Aveli Journey');
      expect(AppChromeNavItem.aveliJourney.icon, Icons.auto_stories_outlined);
    });

    test('keeps course catalog out of authenticated primary chrome', () {
      expect(
        AppChromeNavigation.publicPrimaryActions,
        contains(AppChromeNavItem.courseCatalog),
      );
      expect(
        AppChromeNavigation.authenticatedPrimaryActions,
        isNot(contains(AppChromeNavItem.courseCatalog)),
      );
    });

    test('communication central stays routable but outside primary chrome', () {
      expect(
        AppChromeNavItem.teacherCommunication.routeName,
        AppRoute.teacherCommunication,
      );
      expect(
        AppChromeNavItem.teacherCommunication.routePath,
        RoutePath.teacherCommunication,
      );
      expect(AppChromeNavItem.teacherCommunication.icon, Icons.forum_outlined);
      expect(AppChromeNavItem.teacherCommunication.visibleLabel, isNull);
      expect(
        AppChromeNavigation.authenticatedPrimaryActions,
        isNot(contains(AppChromeNavItem.teacherCommunication)),
      );
      expect(
        AppChromeNavItem.teacherCommunication.isVisibleFor(
          _access(_studentEntry),
        ),
        isFalse,
      );
    });

    test(
      'teacher navigation exposes Studio without teacher-only legacy buttons',
      () {
        final teacherHomeActions = AppChromeNavigation.visibleActions(
          AppChromeNavigation.homeDashboardActions,
          _access(_teacherEntry),
        );
        final learnerHomeActions = AppChromeNavigation.visibleActions(
          AppChromeNavigation.homeDashboardActions,
          _access(_studentEntry),
        );

        expect(teacherHomeActions, contains(AppChromeNavItem.studio));
        expect(
          teacherHomeActions,
          isNot(contains(AppChromeNavItem.teacherCommunication)),
        );
        expect(
          AppChromeNavigation.authenticatedPrimaryActions,
          isNot(contains(AppChromeNavItem.teacherHome)),
        );
        expect(learnerHomeActions, isNot(contains(AppChromeNavItem.studio)));
      },
    );

    testWidgets('shows Studio and hides Communication for teachers', (
      tester,
    ) async {
      await _pumpTopNav(tester, _access(_teacherEntry));

      expect(find.byTooltip('Inställningar'), findsOneWidget);
      expect(find.byTooltip('Studio'), findsOneWidget);
      expect(find.byIcon(Icons.edit_outlined), findsOneWidget);
      expect(find.byTooltip('Kommunikation'), findsNothing);
      expect(find.byIcon(Icons.forum_outlined), findsNothing);
      expect(find.byTooltip('Lärarhem'), findsNothing);
      expect(find.byIcon(Icons.school_outlined), findsNothing);
    });

    testWidgets('keeps Studio visible for teachers in restricted release UI', (
      tester,
    ) async {
      await _pumpTopNav(
        tester,
        _access(_teacherEntry),
        releasePolicy: const LearnerReleaseUiPolicy(
          freeLearnerIosRelease: true,
        ),
      );

      expect(find.byTooltip('Studio'), findsOneWidget);
      expect(find.byIcon(Icons.edit_outlined), findsOneWidget);
      expect(find.byTooltip('Kommunikation'), findsNothing);
    });

    test(
      'settings shortcut follows current teacher role or active Pro tier',
      () {
        const gear = AppChromeNavItem.settings;
        expect(gear.routeName, AppRoute.settings);
        expect(gear.routePath, RoutePath.settings);
        for (final (role, tier, active, entered, visible) in [
          ('teacher', null, false, true, true),
          ('student', 'pro', true, true, true),
          ('student', 'member', true, true, false),
          ('student', 'free_member', true, true, false),
          ('student', 'unavailable', true, true, false),
          ('admin', null, true, true, false),
          ('student', 'pro', false, true, false),
          ('teacher', 'pro', true, false, false),
        ]) {
          final access = _access(
            EntryState.fromJson({
              ..._studentEntry.toJson(),
              'role': role,
              'membership_tier': tier,
              'membership_active': active,
              'can_enter_app': entered,
            }),
          );
          for (final items in [
            AppChromeNavigation.authenticatedPrimaryActions,
            AppChromeNavigation.homeDashboardActions,
          ]) {
            expect(
              AppChromeNavigation.visibleActions(items, access).contains(gear),
              visible,
            );
          }
        }
      },
    );

    test('gates Journey by canEnterApp instead of profile presence', () {
      final preEntryWithProfile = _access(_preEntry);
      final appEntered = _access(_studentEntry);

      expect(
        AppChromeNavItem.aveliJourney.isVisibleFor(preEntryWithProfile),
        isFalse,
      );
      expect(AppChromeNavItem.aveliJourney.isVisibleFor(appEntered), isTrue);
      expect(AppChromeNavItem.courseCatalog.isVisibleFor(appEntered), isFalse);
    });

    test('legacy MVP runtime cannot expose visible English Home', () {
      final source = File('lib/mvp/mvp_app.dart').readAsStringSync();

      expect(source, isNot(contains("label: 'Home'")));
      expect(source, isNot(contains('"Home"')));
      expect(source, contains('NavigationDestinationLabelBehavior.alwaysHide'));
    });
  });

  group('TopNavActionButtons', () {
    testWidgets('does not expose app-entered navigation publicly', (
      tester,
    ) async {
      await _pumpTopNav(tester, _access(null));

      expect(find.byTooltip('Alla kurser'), findsOneWidget);
      expect(find.byTooltip('Aveli Journey'), findsNothing);
      expect(find.byTooltip('Hem'), findsNothing);
      expect(find.byIcon(Icons.home_outlined), findsNothing);
    });

    testWidgets('shows Home and Journey after app entry', (tester) async {
      await _pumpTopNav(tester, _access(_studentEntry));

      expect(find.byTooltip('Inställningar'), findsNothing);
      expect(find.byTooltip('Hem'), findsOneWidget);
      expect(find.byTooltip('Alla kurser'), findsNothing);
      expect(find.byTooltip('Aveli Journey'), findsOneWidget);
      expect(find.byIcon(Icons.home_outlined), findsOneWidget);
      expect(find.byIcon(Icons.auto_stories_outlined), findsOneWidget);
      expect(find.byIcon(Icons.library_books_outlined), findsNothing);
      expect(find.text('Home'), findsNothing);
    });
  });
}

const _teacherEntry = EntryState(
  canEnterApp: true,
  onboardingState: EntryOnboardingState.completed,
  onboardingCompleted: true,
  membershipActive: true,
  needsOnboarding: false,
  needsPayment: false,
  role: 'teacher',
);
