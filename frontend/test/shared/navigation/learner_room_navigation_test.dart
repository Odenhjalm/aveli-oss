import 'dart:io';

import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/iphone_ready_route_classification.dart';
import 'package:aveli/shared/navigation/learner_room_navigation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('learner room swipe navigation contract', () {
    test('room order equals the exact initial eight-route list', () {
      expect(learnerRoomSwipeRouteOrder, const <String>[
        AppRoute.home,
        AppRoute.courseCatalog,
        AppRoute.journey,
        AppRoute.community,
        AppRoute.profile,
        AppRoute.settings,
        AppRoute.booking,
        AppRoute.tarot,
      ]);
    });

    test('every ordered route is classified learnerRoom', () {
      for (final routeName in learnerRoomSwipeRouteOrder) {
        expect(
          classificationForRouteName(routeName)?.category,
          IPhoneReadyRouteCategory.learnerRoom,
          reason: '$routeName must remain a learnerRoom route.',
        );
      }
    });

    test(
      'messages is learnerRoom but intentionally absent from room order',
      () {
        expect(
          classificationForRouteName(AppRoute.messages)?.category,
          IPhoneReadyRouteCategory.learnerRoom,
        );
        expect(learnerRoomSwipeRouteOrder, isNot(contains(AppRoute.messages)));
      },
    );

    test('non learnerRoom categories never appear in room order', () {
      for (final classification in iPhoneReadyRouteClassifications) {
        if (classification.category == IPhoneReadyRouteCategory.learnerRoom) {
          continue;
        }
        expect(
          learnerRoomSwipeRouteOrder,
          isNot(contains(classification.routeName)),
          reason:
              '${classification.routeName} in ${classification.category.name} '
              'must not be swipe navigable.',
        );
      }
    });

    test('previous and next helpers do not wrap around', () {
      expect(learnerRoomSwipeIndexOf(AppRoute.home), 0);
      expect(previousLearnerRoomRouteName(AppRoute.home), isNull);
      expect(nextLearnerRoomRouteName(AppRoute.home), AppRoute.courseCatalog);

      expect(
        previousLearnerRoomRouteName(AppRoute.journey),
        AppRoute.courseCatalog,
      );
      expect(nextLearnerRoomRouteName(AppRoute.journey), AppRoute.community);

      expect(previousLearnerRoomRouteName(AppRoute.tarot), AppRoute.booking);
      expect(nextLearnerRoomRouteName(AppRoute.tarot), isNull);

      expect(learnerRoomSwipeIndexOf(AppRoute.messages), -1);
      expect(previousLearnerRoomRouteName(AppRoute.messages), isNull);
      expect(nextLearnerRoomRouteName(AppRoute.messages), isNull);
    });

    test(
      'feature flag provider follows AppConfig and fails closed by default',
      () {
        final disabledContainer = ProviderContainer(
          overrides: [
            appConfigProvider.overrideWithValue(
              const AppConfig(apiBaseUrl: '', subscriptionsEnabled: false),
            ),
          ],
        );
        addTearDown(disabledContainer.dispose);
        expect(
          disabledContainer.read(learnerRoomSwipeNavigationEnabledProvider),
          isFalse,
        );

        final enabledContainer = ProviderContainer(
          overrides: [
            appConfigProvider.overrideWithValue(
              const AppConfig(
                apiBaseUrl: '',
                subscriptionsEnabled: false,
                iphoneReadySwipeNavigationEnabled: true,
              ),
            ),
          ],
        );
        addTearDown(enabledContainer.dispose);
        expect(
          enabledContainer.read(learnerRoomSwipeNavigationEnabledProvider),
          isTrue,
        );
      },
    );

    test('source uses no route stack or shell-route authority', () {
      final source = File(
        'lib/shared/widgets/learner_room_swipe_navigation.dart',
      ).readAsStringSync();

      expect(source, contains('.goNamed('));
      expect(source, isNot(contains('pushNamed')));
      expect(source, isNot(contains('Navigator.of')));
      expect(source, isNot(contains('PageView')));
      expect(source, isNot(contains('ShellRoute')));
    });
  });
}
