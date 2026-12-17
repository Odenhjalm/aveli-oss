import 'package:flutter/widgets.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/routing/app_router.dart';
import 'package:aveli/data/models/profile.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/features/courses/application/course_providers.dart';
import 'package:aveli/features/courses/data/courses_repository.dart';
import 'package:aveli/features/discovery/application/discovery_providers.dart';
import 'package:aveli/features/discovery/data/discovery_repository.dart';
import 'package:aveli/features/home/application/home_entry_view_provider.dart';
import 'package:aveli/features/home/data/home_entry_view_repository.dart';
import 'package:aveli/main.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';

import '../test/helpers/app_shell_test_overrides.dart';
import '../test/helpers/discovery_feed_test_utils.dart';

final _profile = Profile(
  id: 'menu-fixture',
  email: 'demo-768a09f@example.invalid',
  displayName: 'Menytest',
  createdAt: DateTime.utc(2026),
  updatedAt: DateTime.utc(2026),
);
const _entry = EntryState(
  canEnterApp: true,
  onboardingState: EntryOnboardingState.completed,
  onboardingCompleted: true,
  membershipActive: true,
  needsOnboarding: false,
  needsPayment: false,
  role: 'student',
);

class _LocalIdentity implements AuthRepository {
  bool loggedIn = false;
  @override
  Future<void> login({required String email, required String password}) async {
    if (email != 'demo-768a09f@example.invalid' || password != 'lokal-fixture') {
      throw StateError('Ogiltigt testkonto');
    }
    loggedIn = true;
  }

  @override
  Future<String?> currentToken() async =>
      loggedIn ? 'test.eyJzdWIiOiJtZW51LWZpeHR1cmUifQ.local' : null;
  @override
  Future<Profile> getCurrentProfile() async => _profile;
  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

CourseSummary _course(
  String slug,
  String title,
  int position, {
  bool intro = false,
}) => CourseSummary(
  id: slug,
  slug: slug,
  title: title,
  description: '',
  teacher: null,
  groupPosition: position,
  courseGroupId: 'meny-familj',
  family: const CourseFamilyData(
    id: 'meny-familj',
    name: 'Menytestets utbildningsväg',
  ),
  coverMediaId: null,
  cover: null,
  priceCents: null,
  dripEnabled: false,
  dripIntervalDays: null,
  requiredEnrollmentSource: intro ? 'intro' : 'purchase',
  enrollable: intro,
  purchasable: !intro,
);

void main() {
  final binding = WidgetsFlutterBinding.ensureInitialized();
  if (!binding.semanticsEnabled) binding.ensureSemantics();
  const art = String.fromEnvironment(
    'AVELI_MENU_QA_ART',
    defaultValue: 'http://127.0.0.1:53679/qa-media',
  );
  final courses = [
    _course('meny-intro', 'Menytestets introkurs', 0, intro: true),
    _course('meny-del', 'Menytestets kursdel', 1),
  ];
  const surface = DiscoveryFeedSurface.courseCatalog;
  final identity = _LocalIdentity();
  final scope = ProviderContainer(
    overrides: [
      appConfigProvider.overrideWithValue(
        const AppConfig(
          apiBaseUrl: 'http://127.0.0.1:53679',
          publicContentBaseUrl: 'http://127.0.0.1:53679',
          subscriptionsEnabled: false,
        ),
      ),
      authControllerProvider.overrideWith(
        (ref) => AuthController(
          identity,
          AuthHttpObserver(),
          loadEntryState: () async => _entry,
        ),
      ),
      if (art.isEmpty)
        ...appShellRenderInputOverrides()
      else ...[
        brandLogoRenderInputProvider.overrideWith(
          (ref) async =>
              const BrandLogoRenderInput(resolvedUrl: '$art/aveli-logo.webp'),
        ),
        uiBackgroundRenderInputProvider.overrideWith(
          (ref, key) async => const UiBackgroundRenderInput(
            resolvedUrl: '$art/aveli-bakgrund.jpg',
          ),
        ),
      ],
      coursesProvider.overrideWith((ref) async => courses),
      myCoursesProvider.overrideWith((ref) async => [courses.last]),
      discoveryFeedProvider.overrideWith(
        (ref, type) async => discoveryFeedForCourses(type, courses),
      ),
      courseCatalogFeaturedPackagesProvider.overrideWith(
        (ref) async => discoveryFeedForItems(surface, [
          discoverySpecialOfferItem(
            surface,
            productTitle: 'Menytestets paketerbjudande',
            imageUrl: null,
            position: 0,
          ),
        ]),
      ),
      homeEntryViewProvider.overrideWith(
        (ref) async => const HomeEntryViewPayload(
          continueLearning: HomeEntryContinueLearning.none,
          ongoingCourses: [],
          classrooms: [
            HomeEntryClassroom(
              classroomId: 'meny-rum',
              courseGroupId: 'meny-familj',
              title: 'Menytestets klassrum',
              visibility: 'visible',
              orderIndex: 0,
              authorizedCourseCount: 1,
              notificationIndicator: HomeEntryClassroomNotificationIndicator(
                state: 'none',
                count: 0,
                reasonCode: null,
              ),
              action: HomeEntryClassroomAction(
                type: 'open_classroom',
                classroomId: 'meny-rum',
                route: '/classrooms/meny-rum',
              ),
            ),
          ],
        ),
      ),
    ],
  );
  final router = scope.read(appRouterProvider);
  router.routerDelegate.addListener(() {
    if (router.routerDelegate.currentConfiguration.matches.isNotEmpty) {
      debugPrint('MENU_RUNTIME_ROUTE ${router.state.uri}');
    }
  });
  runApp(UncontrolledProviderScope(container: scope, child: const AveliApp()));
}
