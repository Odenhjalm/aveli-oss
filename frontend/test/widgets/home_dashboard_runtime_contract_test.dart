import 'package:aveli/features/pro/member/pro_decision_notices.dart';
import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';
import 'dart:ui' show PointerDeviceKind;

import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:aveli/core/bootstrap/auth_boot_page.dart';
import 'package:aveli/core/bootstrap/boot_log.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/data/models/profile.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/features/community/application/community_providers.dart';
import 'package:aveli/features/community/data/notifications_repository.dart';
import 'package:aveli/features/courses/application/course_providers.dart';
import 'package:aveli/features/courses/data/courses_repository.dart';
import 'package:aveli/features/discovery/application/discovery_providers.dart';
import 'package:aveli/features/discovery/data/discovery_repository.dart';
import 'package:aveli/features/home/application/home_audio_controller.dart';
import 'package:aveli/features/home/application/home_audio_session_controller.dart';
import 'package:aveli/features/home/application/home_entry_view_provider.dart';
import 'package:aveli/features/home/application/home_player_startup_metrics.dart';
import 'package:aveli/features/home/data/home_audio_repository.dart';
import 'package:aveli/features/home/data/home_entry_view_repository.dart';
import 'package:aveli/features/home/presentation/home_dashboard_page.dart';
import 'package:aveli/features/home/presentation/widgets/home_audio_section.dart';
import 'package:aveli/features/home/widgets/home_classrooms_section.dart';
import 'package:aveli/features/home/widgets/home_event_constellation_section.dart';
import 'package:aveli/features/home/widgets/ongoing_courses_strip.dart';
import 'package:aveli/features/invitations/presentation/live_lesson_invitation.dart';
import 'package:aveli/features/offers/navigation/special_offer_navigation.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';
import 'package:aveli/shared/media/runtime/ambient_media_runtime_controller.dart';
import 'package:aveli/shared/media/runtime/ambient_media_shell_host.dart';
import 'package:aveli/shared/utils/backend_assets.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/shared/widgets/courses_showcase_section.dart';
import 'package:aveli/shared/widgets/glass_card.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';
import 'package:aveli/shared/widgets/inline_audio_player.dart';
import 'package:aveli/features/payments/data/teacher_session_providers.dart';
import 'package:aveli/features/payments/data/teacher_session_repository.dart';

import '../helpers/backend_asset_resolver_stub.dart';
import '../helpers/discovery_feed_test_utils.dart';
import '../helpers/fake_home_audio_engine.dart';

class _EmptySessionCalendar extends Fake implements TeacherSessionRepository {
  @override
  Future<Map<String, dynamic>> companyCalendar() async => {
    'visible': true,
    'checkout_open': false,
    'available': [],
    'available_windows': [],
  };
}

class _FakeAuthController extends AuthController {
  _FakeAuthController(AuthState initial)
    : super(_StubAuthRepository(), AuthHttpObserver()) {
    state = initial;
  }

  @override
  Future<void> loadSession({bool hydrateProfile = true}) async {}
}

class _StubAuthRepository implements AuthRepository {
  @override
  Future<Profile> login({required String email, required String password}) =>
      throw UnimplementedError();

  @override
  Future<Profile> register({required String email, required String password}) =>
      throw UnimplementedError();

  @override
  Future<void> continueInvitation({
    required String token,
    bool Function()? shouldAcceptSession,
  }) async {}

  @override
  Future<List<PendingInvitation>> getPendingInvitations() async => [];

  @override
  Future<void> acceptPendingInvitation({
    required String invitationId,
    bool Function()? shouldAcceptSession,
  }) async {}

  @override
  Future<void> requestInvitationPasswordReset({
    required String email,
    required String invitationToken,
  }) async {}

  @override
  Future<String?> resetPasswordWithContinuation({
    required String token,
    required String newPassword,
  }) async => null;

  @override
  Future<void> activateInvitation({
    required String token,
    required String password,
    bool Function()? shouldAcceptSession,
  }) async {}

  @override
  Future<void> sendVerificationEmail(String email) async {}

  @override
  Future<void> verifyEmail(String token) async {}

  @override
  Future<void> requestPasswordReset(String email) async {}

  @override
  Future<void> resetPassword({
    required String newPassword,
    required String token,
  }) async {}

  @override
  Future<Profile> getCurrentProfile() => throw UnimplementedError();

  @override
  Future<Profile> createProfile({required String displayName, String? bio, String? profileNoticeTextVersion}) =>
      throw UnimplementedError();

  @override
  Future<void> completeWelcome() async {}

  @override
  Future<void> redeemReferral({required String code}) async {}

  @override
  Future<void> redeemInvitation({required String code}) async {}

  @override
  Future<InvitationEntryResponse> getInvitationEntryState(String token) async {
    return const InvitationEntryResponse(
      valid: false,
      expired: false,
      redeemed: false,
      requiresAuth: false,
      email: '',
      teacherDisplayName: '',
      hasMembership: false,
      hasCourseAccess: false,
    );
  }

  @override
  Future<void> logout() async {}

  @override
  Future<String?> currentToken() async => null;
}

final _testProfile = Profile(
  id: 'user-1',
  email: 'demo-99223fb@example.invalid',
  createdAt: DateTime(2024, 1, 1),
  updatedAt: DateTime(2024, 1, 1),
);

const _testRenderInputs = AppRenderInputs(
  brand: BrandRenderInputs(
    logo: BrandLogoRenderInput(resolvedUrl: 'https://assets.test/logo.png'),
  ),
  ui: UiRenderInputs(
    backgrounds: UiBackgroundRenderInputs(
      defaultBackground: UiBackgroundRenderInput(
        resolvedUrl: 'https://assets.test/home-background.jpg',
      ),
      lesson: UiBackgroundRenderInput(
        resolvedUrl: 'https://assets.test/lesson-background.jpg',
      ),
      observatory: UiBackgroundRenderInput(
        resolvedUrl: 'https://assets.test/observatory-background.jpg',
      ),
    ),
  ),
);

Future<ProviderContainer> _pumpDashboard(
  WidgetTester tester, {
  required HomeAudioRepository homeAudioRepository,
  required FakeHomeAudioEngineFactory engineFactory,
  NotificationsReadModel notificationsReadModel = const NotificationsReadModel(
    showNotificationsBar: false,
    notifications: [],
  ),
  List<CourseSummary> courses = const <CourseSummary>[],
  List<HomeEntryOngoingCourse> ongoingCourses =
      const <HomeEntryOngoingCourse>[],
  HomeEntryCelestialTimeline celestialTimeline =
      HomeEntryCelestialTimeline.empty,
  HomeEntryContinueLearning? continueLearning,
  HomeEntryViewPayload? invitedHome,
  EntryState? entryState,
  Future<List<CourseSummary>> Function(Ref ref)? coursesProviderBuilder,
  Future<DiscoveryFeed> Function(Ref ref)? discoveryFeedProviderBuilder,
  Future<HomeEntryViewPayload> Function(Ref ref)? homeEntryViewProviderBuilder,
  Future<NotificationsReadModel> Function(Ref ref)?
  notificationsProviderBuilder,
  AuthState? authState,
  _FakeAuthController? authController,
  ValueChanged<GoRouter>? onRouterCreated,
  HomeEntryViewRefreshClock? refreshClock,
  AppConfig appConfig = const AppConfig(
    apiBaseUrl: 'https://api.test',
    subscriptionsEnabled: false,
  ),
  bool settleAfterInitialPumps = true,
}) async {
  final router = GoRouter(
    initialLocation: '/',
    routes: [
      GoRoute(
        path: '/',
        name: AppRoute.home,
        builder: (context, state) => const HomeDashboardPage(),
      ),
      GoRoute(
        path: RoutePath.checkoutMembership,
        builder: (_, _) => const Text('Medlemskassan'),
      ),
      GoRoute(
        path: '/login',
        name: AppRoute.login,
        builder: (context, state) => const SizedBox.shrink(),
      ),
      GoRoute(
        path: '/lesson/:id',
        name: AppRoute.lesson,
        builder: (context, state) => Text(
          'Lesson ${state.pathParameters['id']}',
          key: const ValueKey('lesson-route'),
        ),
      ),
      GoRoute(
        path: '/offers/:id',
        name: AppRoute.specialOffer,
        builder: (context, state) {
          final extra = state.extra;
          final routeArgs = extra is SpecialOfferRouteArgs ? extra : null;
          final authorityContext = routeArgs?.authorityContext;
          return Column(
            children: [
              Text(
                'Offer ${state.pathParameters['id']}',
                key: const ValueKey('offer-route'),
              ),
              if (authorityContext != null)
                Text(
                  [
                    authorityContext.eligibilityId,
                    authorityContext.sourceAuthority,
                    authorityContext.courseGroupId,
                    authorityContext.premiumOfferFamilyBindingId,
                    authorityContext.specialOfferId,
                  ].join('|'),
                  key: const ValueKey('offer-authority-context'),
                ),
            ],
          );
        },
      ),
      GoRoute(
        path: RoutePath.course,
        name: AppRoute.course,
        builder: (context, state) => Text(
          'Course ${state.pathParameters['slug']}',
          key: const ValueKey('course-route'),
        ),
      ),
      GoRoute(
        path: RoutePath.courseIntroRedirect,
        name: AppRoute.courseIntroRedirect,
        builder: (context, state) =>
            const Text('Intro Redirect', key: ValueKey('intro-route')),
      ),
      GoRoute(
        path: RoutePath.classroom,
        name: AppRoute.classroom,
        builder: (context, state) => Text(
          'Classroom ${state.pathParameters['classroomId']}',
          key: const ValueKey('classroom-route'),
        ),
      ),
    ],
  );
  onRouterCreated?.call(router);

  final container = ProviderContainer(
    overrides: [
      authControllerProvider.overrideWith(
        (ref) =>
            authController ??
            _FakeAuthController(
              authState ??
                  AuthState(
                    profile: _testProfile,
                    entryState: entryState ?? _entryState(),
                  ),
            ),
      ),
      appConfigProvider.overrideWithValue(appConfig),
      backendAssetResolverProvider.overrideWith(
        (ref) => TestBackendAssetResolver(),
      ),
      appRenderInputsProvider.overrideWith((ref) async => _testRenderInputs),
      coursesProvider.overrideWith(
        coursesProviderBuilder ?? (ref) async => courses,
      ),
      bookingEntryOpenProvider.overrideWith((ref) async => false),
      teacherSessionRepositoryProvider.overrideWithValue(_EmptySessionCalendar()),
      myCoursesProvider.overrideWith((ref) async => const <CourseSummary>[]),
      discoveryFeedProvider(DiscoveryFeedSurface.home).overrideWith(
        discoveryFeedProviderBuilder ??
            (ref) async =>
                discoveryFeedForCourses(DiscoveryFeedSurface.home, courses),
      ),
      if (refreshClock != null)
        homeEntryViewRefreshClockProvider.overrideWithValue(refreshClock),
      homeEntryViewProvider.overrideWith(
        homeEntryViewProviderBuilder ??
            (ref) async => HomeEntryViewPayload(
              continueLearning: continueLearning ?? _continueLearningNone(),
              celestialTimeline: celestialTimeline,
              ongoingCourses: ongoingCourses,
            ),
      ),
      if (invitedHome != null)
        invitedHomeProvider.overrideWith((ref) async => invitedHome),
      proDecisionNoticesProvider.overrideWith((ref) async => const []),
      notificationsProvider.overrideWith(
        notificationsProviderBuilder ?? (ref) async => notificationsReadModel,
      ),
      homeAudioRepositoryProvider.overrideWithValue(homeAudioRepository),
      homeAudioEngineFactoryProvider.overrideWithValue(engineFactory.create),
      ambientMediaRuntimeAuthGateProvider.overrideWithValue(true),
      ambientMediaShellRenderBuilderProvider.overrideWithValue(
        (context, state) => const HomeAudioSection(),
      ),
    ],
  );

  await tester.pumpWidget(
    UncontrolledProviderScope(
      container: container,
      child: MaterialApp.router(routerConfig: router),
    ),
  );
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 50));
  if (settleAfterInitialPumps) {
    for (var i = 0; i < 6; i += 1) {
      await tester.pump(const Duration(milliseconds: 100));
    }
  }
  return container;
}

ProviderSubscription<bool> _installDeferredPushProbe(
  ProviderContainer container,
) {
  return container.listen<bool>(
    homePlayerStartupMetricsProvider.select(
      (state) => state.shouldRenderDashboardPayloads,
    ),
    (previous, next) {
      if (!next) {
        return;
      }
      BootLog.event(
        'boot.push_registration_start',
        const <String, Object?>{
          'firebase_ready': false,
          'deferred_after_home_ready': true,
          'status': 'started',
          'outcome': 'start',
        },
        phase: BootPhase.deferredServices,
        owner: 'push_device_registrar',
        outcome: 'start',
      );
    },
  );
}

int _bootEventSequence(List<Map<String, Object?>> events, String eventName) {
  final event = events.firstWhere(
    (event) => event['event_name'] == eventName,
    orElse: () => fail('missing boot event $eventName'),
  );
  return event['sequence'] as int;
}

int _bootEventCount(List<Map<String, Object?>> events, String eventName) {
  return events.where((event) => event['event_name'] == eventName).length;
}

class _HomeEntryViewLifecycleProbe {
  int fetchCount = 0;
  int providerCreationCount = 0;
  int providerCompletionCount = 0;
  int creationsBeforeDashboardRelease = 0;
  int completionsBeforeDashboardRelease = 0;

  Future<HomeEntryViewPayload> fetch(Ref ref) async {
    providerCreationCount += 1;
    fetchCount += 1;
    final providerCall = providerCreationCount;
    if (!ref
        .read(homePlayerStartupMetricsProvider)
        .shouldRenderDashboardPayloads) {
      creationsBeforeDashboardRelease += 1;
    }

    final payload = _homeEntryViewPayloadForProviderCall(providerCall);
    providerCompletionCount += 1;
    if (!ref
        .read(homePlayerStartupMetricsProvider)
        .shouldRenderDashboardPayloads) {
      completionsBeforeDashboardRelease += 1;
    }
    return payload;
  }
}

class _TransientHomeEntryViewOwner extends ConsumerWidget {
  const _TransientHomeEntryViewOwner({required this.surface});

  final String surface;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final entryView = ref.watch(homeEntryViewProvider);
    return Text(
      '$surface:${entryView.hasValue ? 'loaded' : 'loading'}',
      key: ValueKey<String>('transient-home-entry-owner-$surface'),
    );
  }
}

void main() {
  late HttpOverrides? previousHttpOverrides;

  setUpAll(() {
    previousHttpOverrides = HttpOverrides.current;
    HttpOverrides.global = _TestImageHttpOverrides();
  });

  tearDownAll(() {
    HttpOverrides.global = previousHttpOverrides;
  });

  test(
    'home dashboard does not instantiate the ambient player visual owner',
    () {
      final source = File(
        'lib/features/home/presentation/home_dashboard_page.dart',
      ).readAsStringSync();

      expect(source, isNot(contains('HomeAudioSection')));
      expect(source, isNot(contains('AmbientMediaShellHost')));
      expect(source, isNot(contains('ref.watch(authControllerProvider)')));
      expect(source, isNot(contains('ref.watch(userAccessProvider)')));
      expect(source, contains('authControllerProvider.select'));
    },
  );

  for (final tier in ['free_member', 'member', 'pro', 'unavailable']) {
    testWidgets('Home subscription action follows the effective tier $tier', (
      tester,
    ) async {
      final harness = await _Harness.create();
      final container = await _pumpDashboard(
        tester,
        homeAudioRepository: HomeAudioRepository(harness.client),
        engineFactory: FakeHomeAudioEngineFactory(),
        entryState: EntryState.fromJson({
          ..._entryState().toJson(),
          'membership_tier': tier,
          'membership': {
            'is_active': true,
            'lifecycle_state': 'active',
            'can_purchase': true,
          },
        }),
      );
      addTearDown(container.dispose);
      final action = find.text('Bli prenumerant');
      if (tier == 'free_member') {
        await tester.ensureVisible(action);
        await tester.tap(action);
        await tester.pumpAndSettle();
        expect(find.text('Medlemskassan'), findsOneWidget);
      } else {
        expect(action, findsNothing);
      }
    });
  }

  testWidgets('home dashboard renders minimalist learner home player shell', (
    tester,
  ) async {
    final harness = await _Harness.create();
    final repository = HomeAudioRepository(harness.client);
    final engineFactory = FakeHomeAudioEngineFactory();

    final container = await _pumpDashboard(
      tester,
      homeAudioRepository: repository,
      engineFactory: engineFactory,
    );
    addTearDown(container.dispose);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));

    expect(harness.adapter.requestsFor('/home/audio'), hasLength(1));
    expect(engineFactory.createCount, 1);
    expect(find.byType(AmbientMediaShellHost), findsOneWidget);
    expect(find.byType(HomeAudioSection), findsOneWidget);
    expect(find.byKey(const ValueKey('home-audio-logo')), findsOneWidget);
    _expectHomeAudioLogoUrl(
      tester,
      'https://storage.test/storage/v1/object/public/public-media/home-player/logos/v1/homeplayer_logo_closed.png',
    );
    expect(
      find.byKey(const ValueKey('home-audio-track-list-toggle')),
      findsOneWidget,
    );
    expect(find.byType(InlineAudioPlayerView), findsOneWidget);
    expect(
      find.byKey(const ValueKey('home-player-play-button')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey('home-player-position-slider')),
      findsOneWidget,
    );
    expect(
      find.byKey(const ValueKey('home-player-volume-slider')),
      findsOneWidget,
    );
    expect(find.text('Ljud i Home-spelaren'), findsNothing);
    expect(find.text('Redo att spela'), findsNothing);
    expect(find.text('Ljudet bearbetas.'), findsNothing);
    expect(find.text('Kvällsmeditation'), findsNothing);
    expect(find.text('Morgonandning'), findsNothing);
    expect(find.text('Andning del 1'), findsNothing);
    expect(find.text('Utforska kurser'), findsOneWidget);
    expect(
      find.byKey(const ValueKey('notifications-header-strip')),
      findsNothing,
    );
    expect(find.text('Gemensam vägg'), findsNothing);
    expect(find.text('Tjänster'), findsNothing);

    expect(
      engineFactory.single.loadedUrls,
      orderedEquals(['https://cdn.test/audio/evening.mp3']),
    );
    expect(container.read(homeAudioSessionControllerProvider).currentIndex, 0);

    await tester.tap(find.byKey(const ValueKey('home-audio-logo')));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 250));

    expect(find.byKey(const ValueKey('home-audio-track-list')), findsOneWidget);
    expect(find.byKey(const ValueKey('home-audio-logo')), findsOneWidget);
    _expectHomeAudioLogoUrl(
      tester,
      'https://storage.test/storage/v1/object/public/public-media/home-player/logos/v1/homeplayer_logo_open.png',
    );
    expect(find.byKey(const ValueKey('home-audio-track-0')), findsOneWidget);
    expect(find.byKey(const ValueKey('home-audio-track-1')), findsOneWidget);
    expect(find.text('Kvällsmeditation'), findsOneWidget);
    expect(find.text('Morgonandning'), findsOneWidget);
    expect(find.text('Andning del 1'), findsNothing);
    final logoRect = tester.getRect(
      find.byKey(const ValueKey('home-audio-logo')),
    );
    final listRect = tester.getRect(
      find.byKey(const ValueKey('home-audio-track-list')),
    );
    expect(listRect.left, greaterThan(logoRect.right));

    final volumeSliderFinder = find.byKey(
      const ValueKey('home-player-volume-slider'),
    );
    final volumeSlider = tester.widget<Slider>(volumeSliderFinder);
    volumeSlider.onChanged!(0.35);
    await tester.pump();

    expect(
      container.read(homeAudioSessionControllerProvider).volume,
      closeTo(0.35, 0.0001),
    );
    expect(engineFactory.single.volumeHistory.last, closeTo(0.35, 0.0001));

    await tester.tap(find.byKey(const ValueKey('home-player-play-button')));
    await tester.pump();

    expect(
      container.read(homeAudioSessionControllerProvider).isPlaying,
      isTrue,
    );
    expect(engineFactory.single.playCalls, 1);

    await tester.tap(find.byKey(const ValueKey('home-audio-track-1')));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 250));

    final updatedState = container.read(homeAudioSessionControllerProvider);
    expect(updatedState.currentIndex, 1);
    expect(updatedState.isPlaying, isTrue);
    expect(engineFactory.createCount, 1);
    expect(
      engineFactory.single.loadedUrls.last,
      'https://cdn.test/audio/morning.mp3',
    );
    expect(engineFactory.single.playCalls, greaterThanOrEqualTo(2));
    expect(updatedState.volume, closeTo(0.35, 0.0001));
    final updatedVolumeSlider = tester.widget<Slider>(volumeSliderFinder);
    expect(updatedVolumeSlider.value, closeTo(0.35, 0.0001));

    await tester.tap(
      find.byKey(const ValueKey('home-audio-track-list-toggle')),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 250));

    expect(
      find.byKey(const ValueKey('home-audio-track-list-hidden')),
      findsOneWidget,
    );
    expect(find.text('Kvällsmeditation'), findsNothing);
    expect(find.text('Morgonandning'), findsNothing);
    expect(engineFactory.createCount, 1);
  });

  testWidgets(
    'home dashboard renders event constellation before courses without notifications',
    (tester) async {
      final harness = await _Harness.create();
      final repository = HomeAudioRepository(harness.client);
      final engineFactory = FakeHomeAudioEngineFactory();

      final container = await _pumpDashboard(
        tester,
        homeAudioRepository: repository,
        engineFactory: engineFactory,
        notificationsReadModel: const NotificationsReadModel(
          showNotificationsBar: true,
          notifications: [
            NotificationHeaderItem(
              id: 'notification-1',
              title: 'Ny lektion är på väg',
              subtitle: 'Backend projection',
              ctaLabel: null,
              ctaUrl: null,
            ),
          ],
        ),
        celestialTimeline: _celestialTimeline(),
        continueLearning: _continueLearningAvailable(
          courseId: 'course-1',
          lessonId: 'lesson-1',
        ),
      );
      addTearDown(container.dispose);
      await tester.pump(const Duration(milliseconds: 250));

      final sectionFinder = find.byKey(
        const ValueKey('home-event-constellation-section'),
      );
      final lessonOrbFinder = find.byKey(
        const ValueKey(
          'home-event-constellation-orb-next_lesson_release:course-1:lesson-2',
        ),
      );

      expect(
        find.byKey(const ValueKey('notifications-header-strip')),
        findsNothing,
      );
      expect(
        find.byKey(const ValueKey('home-notifications-layer')),
        findsNothing,
      );
      expect(sectionFinder, findsOneWidget);
      expect(lessonOrbFinder, findsOneWidget);
      expect(
        find.byKey(
          const ValueKey(
            'home-event-constellation-orb-next_lesson_release:course-1:empty-day',
          ),
        ),
        findsNothing,
      );
      expect(find.text('Utforska kurser'), findsOneWidget);

      final sectionRect = tester.getRect(sectionFinder);
      final headingRect = tester.getRect(find.text('Utforska kurser'));

      expect(sectionRect.bottom, lessThan(headingRect.top));

      await tester.tap(lessonOrbFinder);
      await _pumpConstellationInteraction(tester);

      expect(
        find.byKey(const ValueKey('home-event-constellation-card')),
        findsOneWidget,
      );
      final card = tester.widget<DecoratedBox>(
        find.byKey(const ValueKey('home-event-constellation-card')),
      );
      final decoration = card.decoration as BoxDecoration;
      expect(decoration.color, Colors.white.withValues(alpha: 0.74));
      expect(decoration.borderRadius, BorderRadius.circular(20));
      expect(
        find.byKey(const ValueKey('home-event-constellation-current-lesson')),
        findsOneWidget,
      );
      expect(find.text('Canonical Lesson'), findsOneWidget);
      expect(find.text('Lesson 2'), findsOneWidget);
      expect(find.text('Moon Course'), findsOneWidget);
      expect(find.text('Datum'), findsOneWidget);
      expect(find.text('Relativt'), findsOneWidget);
      expect(find.textContaining('08:00'), findsNothing);
      expect(
        find.byKey(const ValueKey('home-event-constellation-open-lesson')),
        findsNothing,
      );
      expect(find.byKey(const ValueKey('lesson-route')), findsNothing);
    },
  );

  testWidgets(
    'home dashboard omits event constellation when backend has no events',
    (tester) async {
      final harness = await _Harness.create();
      final repository = HomeAudioRepository(harness.client);
      final engineFactory = FakeHomeAudioEngineFactory();

      final container = await _pumpDashboard(
        tester,
        homeAudioRepository: repository,
        engineFactory: engineFactory,
      );
      addTearDown(container.dispose);
      await tester.pump(const Duration(milliseconds: 250));

      expect(
        find.byKey(const ValueKey('home-event-constellation-section')),
        findsNothing,
      );
      expect(find.text('Utforska kurser'), findsOneWidget);
    },
  );

  testWidgets(
    'home dashboard renders one event constellation without empty markers',
    (tester) async {
      final harness = await _Harness.create();
      final repository = HomeAudioRepository(harness.client);
      final engineFactory = FakeHomeAudioEngineFactory();

      final container = await _pumpDashboard(
        tester,
        homeAudioRepository: repository,
        engineFactory: engineFactory,
        celestialTimeline: _celestialTimeline(eventCount: 1),
      );
      addTearDown(container.dispose);
      await tester.pump(const Duration(milliseconds: 250));

      expect(
        find.byKey(const ValueKey('home-event-constellation-section')),
        findsOneWidget,
      );
      expect(
        find.byKey(
          const ValueKey(
            'home-event-constellation-orb-next_lesson_release:course-1:lesson-2',
          ),
        ),
        findsOneWidget,
      );
      expect(
        find.byWidgetPredicate(
          (widget) =>
              widget.key is ValueKey<String> &&
              (widget.key! as ValueKey<String>).value.startsWith(
                'home-event-constellation-orb-',
              ),
        ),
        findsOneWidget,
      );
      expect(
        find.byKey(
          const ValueKey(
            'home-event-constellation-orb-next_lesson_release:course-1:empty-day',
          ),
        ),
        findsNothing,
      );
    },
  );

  testWidgets('event constellation switches the selected orb card', (
    tester,
  ) async {
    final harness = await _Harness.create();
    final repository = HomeAudioRepository(harness.client);
    final engineFactory = FakeHomeAudioEngineFactory();

    final container = await _pumpDashboard(
      tester,
      homeAudioRepository: repository,
      engineFactory: engineFactory,
      celestialTimeline: _celestialTimeline(eventCount: 3),
    );
    addTearDown(container.dispose);
    await tester.pump(const Duration(milliseconds: 250));

    await tester.tap(
      find.byKey(
        const ValueKey(
          'home-event-constellation-orb-next_lesson_release:course-1:lesson-2',
        ),
      ),
    );
    await _pumpConstellationInteraction(tester);

    expect(
      find.byKey(const ValueKey('home-event-constellation-card')),
      findsOneWidget,
    );
    expect(find.text('Lesson 2'), findsOneWidget);

    await tester.tap(
      find.byKey(
        const ValueKey(
          'home-event-constellation-orb-next_lesson_release:course-1:lesson-3',
        ),
      ),
    );
    await _pumpConstellationInteraction(tester);

    expect(
      find.byKey(const ValueKey('home-event-constellation-card')),
      findsOneWidget,
    );
    expect(find.text('Lesson 2'), findsNothing);
    expect(find.text('Lesson 3'), findsOneWidget);
  });

  testWidgets('event constellation toggles the selected orb card off', (
    tester,
  ) async {
    final harness = await _Harness.create();
    final repository = HomeAudioRepository(harness.client);
    final engineFactory = FakeHomeAudioEngineFactory();

    final container = await _pumpDashboard(
      tester,
      homeAudioRepository: repository,
      engineFactory: engineFactory,
      celestialTimeline: _celestialTimeline(eventCount: 1),
    );
    addTearDown(container.dispose);
    await tester.pump(const Duration(milliseconds: 250));

    final constellationFinder = find.byKey(
      const ValueKey('home-event-constellation-section'),
    );
    final orbFinder = find.byKey(
      const ValueKey(
        'home-event-constellation-orb-next_lesson_release:course-1:lesson-2',
      ),
    );

    expect(constellationFinder, findsOneWidget);
    expect(
      find.byKey(const ValueKey('home-event-constellation-card')),
      findsNothing,
    );

    await tester.tap(orbFinder);
    await _pumpConstellationInteraction(tester);

    expect(
      find.byKey(const ValueKey('home-event-constellation-card')),
      findsOneWidget,
    );
    expect(find.text('Lesson 2'), findsOneWidget);

    await tester.tap(orbFinder);
    await _pumpConstellationInteraction(tester);

    expect(constellationFinder, findsOneWidget);
    expect(
      find.byKey(const ValueKey('home-event-constellation-card')),
      findsNothing,
    );
  });

  testWidgets(
    'event constellation dismisses the floating card from outside tap',
    (tester) async {
      final harness = await _Harness.create();
      final repository = HomeAudioRepository(harness.client);
      final engineFactory = FakeHomeAudioEngineFactory();

      final container = await _pumpDashboard(
        tester,
        homeAudioRepository: repository,
        engineFactory: engineFactory,
        celestialTimeline: _celestialTimeline(eventCount: 1),
      );
      addTearDown(container.dispose);
      await tester.pump(const Duration(milliseconds: 250));

      await tester.tap(
        find.byKey(
          const ValueKey(
            'home-event-constellation-orb-next_lesson_release:course-1:lesson-2',
          ),
        ),
      );
      await _pumpConstellationInteraction(tester);
      expect(
        find.byKey(const ValueKey('home-event-constellation-card')),
        findsOneWidget,
      );

      await _tapOutsideConstellationCard(tester);

      expect(
        find.byKey(const ValueKey('home-event-constellation-card')),
        findsNothing,
      );
    },
  );

  testWidgets(
    'event constellation dismisses the floating card from outside constellation tap',
    (tester) async {
      final harness = await _Harness.create();
      final repository = HomeAudioRepository(harness.client);
      final engineFactory = FakeHomeAudioEngineFactory();

      final container = await _pumpDashboard(
        tester,
        homeAudioRepository: repository,
        engineFactory: engineFactory,
        celestialTimeline: _celestialTimeline(eventCount: 1),
      );
      addTearDown(container.dispose);
      await tester.pump(const Duration(milliseconds: 250));

      await tester.tap(
        find.byKey(
          const ValueKey(
            'home-event-constellation-orb-next_lesson_release:course-1:lesson-2',
          ),
        ),
      );
      await _pumpConstellationInteraction(tester);
      expect(
        find.byKey(const ValueKey('home-event-constellation-card')),
        findsOneWidget,
      );

      await _tapOutsideConstellationRegion(tester);

      expect(
        find.byKey(const ValueKey('home-event-constellation-section')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey('home-event-constellation-card')),
        findsNothing,
      );
    },
  );

  testWidgets('event constellation routes from available lesson card CTA', (
    tester,
  ) async {
    final harness = await _Harness.create();
    final repository = HomeAudioRepository(harness.client);
    final engineFactory = FakeHomeAudioEngineFactory();

    final container = await _pumpDashboard(
      tester,
      homeAudioRepository: repository,
      engineFactory: engineFactory,
      celestialTimeline: _celestialTimeline(
        eventCount: 1,
        firstEventState: 'current',
      ),
    );
    addTearDown(container.dispose);
    await tester.pump(const Duration(milliseconds: 250));

    await tester.tap(
      find.byKey(
        const ValueKey(
          'home-event-constellation-orb-next_lesson_release:course-1:lesson-2',
        ),
      ),
    );
    await _pumpConstellationInteraction(tester);

    expect(find.text('Redo nu'), findsWidgets);
    expect(
      find.byKey(const ValueKey('home-event-constellation-open-lesson')),
      findsOneWidget,
    );

    await tester.tap(
      find.byKey(const ValueKey('home-event-constellation-open-lesson')),
    );
    await _pumpConstellationInteraction(tester);

    expect(find.byKey(const ValueKey('lesson-route')), findsOneWidget);
    expect(find.text('Lesson lesson-2'), findsOneWidget);
  });

  testWidgets(
    'today upcoming Live gathering pulses and routes its primary CTA directly',
    (tester) async {
      final harness = await _Harness.create();
      final repository = HomeAudioRepository(harness.client);
      final engineFactory = FakeHomeAudioEngineFactory();

      final container = await _pumpDashboard(
        tester,
        homeAudioRepository: repository,
        engineFactory: engineFactory,
        celestialTimeline: _liveGatheringTimeline(state: 'upcoming'),
      );
      addTearDown(container.dispose);
      await tester.pump(const Duration(milliseconds: 250));

      final sectionFinder = find.byKey(
        const ValueKey('home-event-constellation-section'),
      );
      final hitFinder = find.byKey(
        const ValueKey('home-event-constellation-hit-live-gathering-1'),
      );
      final orbFinder = find.byKey(
        const ValueKey('home-event-constellation-orb-live-gathering-1'),
      );
      final sectionSizeBefore = tester.getSize(sectionFinder);
      final hitSizeBefore = tester.getSize(hitFinder);
      final orbSizeBefore = tester.getSize(orbFinder);
      final scaleBefore = tester
          .widget<CelestialEventOrb>(find.byType(CelestialEventOrb))
          .visualSpec
          .state
          .primaryScale;

      expect(
        tester
            .widget<CelestialEventOrb>(find.byType(CelestialEventOrb))
            .visualSpec
            .animation
            .scaleAmplitude,
        closeTo(0.06, 0.001),
      );

      await tester.pump(const Duration(milliseconds: 3500));

      final scaleAfter = tester
          .widget<CelestialEventOrb>(find.byType(CelestialEventOrb))
          .visualSpec
          .state
          .primaryScale;
      expect((scaleAfter - scaleBefore).abs(), greaterThan(0.001));
      expect(tester.getSize(sectionFinder), sectionSizeBefore);
      expect(tester.getSize(hitFinder), hitSizeBefore);
      expect(tester.getSize(orbFinder), orbSizeBefore);

      await tester.tap(orbFinder);
      await _pumpConstellationInteraction(tester);

      final ctaFinder = find.byKey(
        const ValueKey('home-event-constellation-open-live-classroom'),
      );
      expect(ctaFinder, findsOneWidget);
      expect(find.text('Gå till klassrummet'), findsOneWidget);
      expect(tester.widget(ctaFinder), isA<GradientButton>());
      expect(
        tester
            .widget<Text>(
              find.descendant(
                of: ctaFinder,
                matching: find.text('Gå till klassrummet'),
              ),
            )
            .style
            ?.color,
        Colors.white,
      );

      final bookingFinder = find.byKey(
        const ValueKey('home-event-constellation-teacher-booking'),
      );
      expect(bookingFinder, findsOneWidget);
      expect(
        tester.widget<Text>(bookingFinder).textSpan?.toPlainText(),
        'Elsa Lind har bokat en samling',
      );
      expect(
        tester
            .widget<Text>(
              find.byKey(const ValueKey('home-event-constellation-countdown')),
            )
            .data,
        'idag kl 23:59',
      );

      await tester.tap(ctaFinder);
      await tester.pumpAndSettle();

      expect(find.byKey(const ValueKey('classroom-route')), findsOneWidget);
      expect(find.text('Classroom classroom-live-1'), findsOneWidget);
      final router = GoRouter.of(
        tester.element(find.byKey(const ValueKey('classroom-route'))),
      );
      final browserLocation = router.routeInformationParser
          .restoreRouteInformation(router.routerDelegate.currentConfiguration)!
          .uri;
      expect(
        browserLocation.path,
        kIsWeb ? '/classrooms/classroom-live-1' : '/',
      );
      expect(router.canPop(), !kIsWeb);
    },
  );

  testWidgets(
    'a Live gathering later this week names its weekday and clock time',
    (tester) async {
      final harness = await _Harness.create();
      final repository = HomeAudioRepository(harness.client);
      final engineFactory = FakeHomeAudioEngineFactory();

      final container = await _pumpDashboard(
        tester,
        homeAudioRepository: repository,
        engineFactory: engineFactory,
        celestialTimeline: _liveGatheringTimeline(
          state: 'upcoming',
          dayOffset: 2,
        ),
      );
      addTearDown(container.dispose);
      await tester.pump(const Duration(milliseconds: 250));

      await tester.tap(
        find.byKey(
          const ValueKey('home-event-constellation-orb-live-gathering-1'),
        ),
      );
      await _pumpConstellationInteraction(tester);

      final now = DateTime.now().toLocal();
      final target = DateTime(now.year, now.month, now.day + 2, 23, 59);
      const weekdayNames = <int, String>{
        DateTime.monday: 'm\u00e5ndag',
        DateTime.tuesday: 'tisdag',
        DateTime.wednesday: 'onsdag',
        DateTime.thursday: 'torsdag',
        DateTime.friday: 'fredag',
        DateTime.saturday: 'l\u00f6rdag',
        DateTime.sunday: 's\u00f6ndag',
      };

      expect(
        tester
            .widget<Text>(
              find.byKey(const ValueKey('home-event-constellation-countdown')),
            )
            .data,
        '${weekdayNames[target.weekday]} kl 23:59',
      );
    },
  );

  testWidgets(
    'a Live gathering without a teacher name omits the booking line',
    (tester) async {
      final harness = await _Harness.create();
      final repository = HomeAudioRepository(harness.client);
      final engineFactory = FakeHomeAudioEngineFactory();

      final container = await _pumpDashboard(
        tester,
        homeAudioRepository: repository,
        engineFactory: engineFactory,
        celestialTimeline: _liveGatheringTimeline(
          state: 'upcoming',
          teacherDisplayName: null,
        ),
      );
      addTearDown(container.dispose);
      await tester.pump(const Duration(milliseconds: 250));

      await tester.tap(
        find.byKey(
          const ValueKey('home-event-constellation-orb-live-gathering-1'),
        ),
      );
      await _pumpConstellationInteraction(tester);

      expect(
        find.byKey(const ValueKey('home-event-constellation-card')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey('home-event-constellation-teacher-booking')),
        findsNothing,
      );
    },
  );

  const longGatheringDescription =
      'Vi samlas i klassrummet för en guidad stund med frågor och samtal. '
      'Ta gärna med anteckningar och funderingar från veckans övningar. '
      'Vi börjar med en kort genomgång, fortsätter med gemensam reflektion '
      'och avslutar med tid för dina frågor. Du kan delta från mobil eller '
      'dator och komma tillbaka till innehållet efteråt.';
  for (final (width, textScale) in <(double, double)>[
    (390, 1),
    (1200, 1),
    (390, 2),
    (1200, 2),
  ]) {
    testWidgets(
      'Celestial details wrap at ${width.toInt()}pt and ${textScale}x text scale',
      (tester) async {
        final view = tester.view;
        view.physicalSize = Size(width, 900);
        view.devicePixelRatio = 1;
        addTearDown(() {
          view.resetPhysicalSize();
          view.resetDevicePixelRatio();
        });
        final openedEventIds = <String>[];

        Widget buildSection(String description) => MaterialApp(
          builder: (context, child) => MediaQuery(
            data: MediaQuery.of(context).copyWith(
              disableAnimations: true,
              textScaler: TextScaler.linear(textScale),
            ),
            child: child!,
          ),
          home: Scaffold(
            body: SingleChildScrollView(
              child: HomeEventConstellationSection(
                timeline: _liveGatheringTimeline(
                  state: 'current',
                  description: description,
                ),
                onOpenEvent: (event) => openedEventIds.add(event.eventId),
              ),
            ),
          ),
        );

        await tester.pumpWidget(buildSection('Samlas i klassrummet.'));
        await tester.tap(
          find.byKey(
            const ValueKey('home-event-constellation-orb-live-gathering-1'),
          ),
        );
        await _pumpConstellationInteraction(tester);
        final cardFinder = find.byKey(
          const ValueKey('home-event-constellation-card'),
        );
        final shortCardHeight = tester.getSize(cardFinder).height;
        final shortSectionHeight = tester
            .getSize(find.byType(HomeEventConstellationSection))
            .height;
        expect(tester.takeException(), isNull);

        await tester.pumpWidget(buildSection(longGatheringDescription));
        await _pumpConstellationInteraction(tester);
        expect(cardFinder, findsOneWidget);
        final cardRect = tester.getRect(cardFinder);
        expect(cardRect.height, greaterThan(shortCardHeight));
        expect(
          tester.getSize(find.byType(HomeEventConstellationSection)).height,
          greaterThan(shortSectionHeight),
        );
        expect(cardRect.left, greaterThanOrEqualTo(0));
        expect(cardRect.right, lessThanOrEqualTo(width));

        final descriptionFinder = find.byKey(
          const ValueKey('home-event-constellation-description'),
        );
        final descriptionText = tester.widget<Text>(descriptionFinder);
        expect(descriptionText.data, longGatheringDescription);
        expect(descriptionText.maxLines, isNull);
        expect(descriptionText.overflow, isNot(TextOverflow.ellipsis));
        final renderedDescription = tester.renderObject<RenderParagraph>(
          descriptionFinder,
        );
        expect(renderedDescription.didExceedMaxLines, isFalse);
        final descriptionRect = tester.getRect(descriptionFinder);
        expect(descriptionRect.height, greaterThan(24 * textScale));
        expect(descriptionRect.top, greaterThanOrEqualTo(cardRect.top));
        expect(descriptionRect.bottom, lessThanOrEqualTo(cardRect.bottom));

        final detailsLabel = find.text('Detaljer');
        expect(
          tester.renderObject<RenderParagraph>(detailsLabel).didExceedMaxLines,
          isFalse,
        );
        final actionFinder = find.byKey(
          const ValueKey('home-event-constellation-open-live-classroom'),
        );
        expect(actionFinder, findsOneWidget);
        await tester.ensureVisible(actionFinder);
        await tester.pump();
        final actionRect = tester.getRect(actionFinder);
        expect(
          actionRect.bottom,
          lessThanOrEqualTo(tester.view.physicalSize.height),
        );
        expect(actionRect.top, greaterThanOrEqualTo(0));
        await tester.tap(actionFinder);
        expect(openedEventIds, <String>['live-gathering-1']);
        expect(tester.takeException(), isNull);
      },
    );
  }

  test('signed-in guest reads invited Home without full app entry', () async {
    final harness = await _Harness.create();
    var reads = 0;
    harness.client.raw.httpClientAdapter = _RecordingAdapter((options) {
      expect(options.path, '/classrooms/live-invitations/mine');
      expect(options.queryParameters['home'], true);
      reads++;
      return _jsonResponse(statusCode: 200, body: {
        'continue_learning': {
          'status': 'none',
          'cta': {'type': 'unavailable', 'label': 'Börja', 'enabled': false},
        },
        'ongoing_courses': [],
      });
    });
    final container = ProviderContainer(overrides: [
      apiClientProvider.overrideWithValue(harness.client),
      authControllerProvider.overrideWith((ref) => _FakeAuthController(
        AuthState(
          hasStoredToken: true,
          sessionUserId: _testProfile.id,
          entryState: EntryState.fromJson({
            ..._entryState().toJson(),
            'can_enter_app': false,
            'has_live_lesson_invitation': true,
          }),
        ),
      )),
    ]);
    addTearDown(container.dispose);
    final data = await container.read(invitedHomeProvider.future);
    expect(data.continueLearning.status, 'none');
    expect(reads, 1);
  });

  for (final guest in [false, true]) {
    for (final fromOrb in [true, false]) {
      testWidgets(
        'issued invitation opens the teacher-selected room from '
        '${fromOrb ? "orb" : "classrooms"} for ${guest ? "guest" : "member"}',
        (tester) async {
          const room = '89b67954-e304-53c0-8b89-138ae3d2027b';
          const lesson = 'd4891c6c-d3d6-5063-8637-4fa622af4e63';
          final harness = await _Harness.create();
          final home = HomeEntryViewPayload(
            continueLearning: HomeEntryContinueLearning.none,
            ongoingCourses: const [],
            celestialTimeline: _liveGatheringTimeline(
              state: 'upcoming',
              dayOffset: 4,
              classroomId: room,
              route: '/classrooms/$room',
              invitedLessonId: lesson,
            ),
            classrooms: [
              HomeEntryClassroom.fromJson({
                'classroom_id': room,
                'course_group_id': 'course-group',
                'title': 'Charlottas klassrum',
                'visibility': 'visible',
                'order_index': 0,
                'authorized_course_count': 0,
                'notification_indicator': {'state': 'none', 'count': 0},
                'action': {
                  'type': 'open_classroom',
                  'classroom_id': room,
                  'route': '/classrooms/$room',
                  'invited_lesson_id': lesson,
                },
              }),
            ],
          );
          var ordinaryReads = 0;
          final container = await _pumpDashboard(
            tester,
            homeAudioRepository: HomeAudioRepository(harness.client),
            engineFactory: FakeHomeAudioEngineFactory(),
            entryState: EntryState.fromJson({
              ..._entryState().toJson(),
              'can_enter_app': !guest,
              'has_live_lesson_invitation': true,
            }),
            invitedHome: home,
            homeEntryViewProviderBuilder: (ref) async {
              ordinaryReads++;
              return home;
            },
          );
          addTearDown(container.dispose);
          await tester.pump(const Duration(milliseconds: 250));
          expect(find.byType(InvitedLessonCards), findsNothing);
          expect(ordinaryReads, guest ? 0 : greaterThan(0));
          if (fromOrb) {
            final orb = find.byKey(
              const ValueKey('home-event-constellation-orb-live-gathering-1'),
            );
            await tester.ensureVisible(orb);
            await tester.tap(orb);
            await _pumpConstellationInteraction(tester);
          }
          final target = find.byKey(
            ValueKey(
              fromOrb
                  ? 'home-event-constellation-open-live-classroom'
                  : 'home-classroom-card-$room',
            ),
          );
          await tester.ensureVisible(target);
          await tester.tap(target);
          await tester.pumpAndSettle();
          final state = GoRouterState.of(
            tester.element(find.byKey(const ValueKey('classroom-route'))),
          );
          expect(state.uri.toString(), '/classrooms/$room?live_lesson=$lesson');
        },
      );
    }
  }

  testWidgets('today current Live gathering also pulses', (tester) async {
    final harness = await _Harness.create();
    final repository = HomeAudioRepository(harness.client);
    final engineFactory = FakeHomeAudioEngineFactory();

    final container = await _pumpDashboard(
      tester,
      homeAudioRepository: repository,
      engineFactory: engineFactory,
      celestialTimeline: _liveGatheringTimeline(state: 'current'),
    );
    addTearDown(container.dispose);
    await tester.pump(const Duration(milliseconds: 250));

    final orb = tester.widget<CelestialEventOrb>(
      find.byType(CelestialEventOrb),
    );
    expect(orb.visualSpec.animation.scaleAmplitude, closeTo(0.06, 0.001));
  });

  for (final stateAndDay in <(String, int)>[('past', 0), ('upcoming', 1)]) {
    testWidgets(
      '${stateAndDay.$1} Live gathering at day offset ${stateAndDay.$2} does not pulse or expose CTA',
      (tester) async {
        final harness = await _Harness.create();
        final repository = HomeAudioRepository(harness.client);
        final engineFactory = FakeHomeAudioEngineFactory();

        final container = await _pumpDashboard(
          tester,
          homeAudioRepository: repository,
          engineFactory: engineFactory,
          celestialTimeline: _liveGatheringTimeline(
            state: stateAndDay.$1,
            dayOffset: stateAndDay.$2,
          ),
        );
        addTearDown(container.dispose);
        await tester.pump(const Duration(milliseconds: 250));

        final orb = tester.widget<CelestialEventOrb>(
          find.byType(CelestialEventOrb),
        );
        expect(orb.visualSpec.animation.scaleAmplitude, 0.0);

        await tester.tap(
          find.byKey(
            const ValueKey('home-event-constellation-orb-live-gathering-1'),
          ),
        );
        await _pumpConstellationInteraction(tester);

        expect(
          find.byKey(
            const ValueKey('home-event-constellation-open-live-classroom'),
          ),
          findsNothing,
        );
      },
    );
  }

  testWidgets('Live Classroom CTA fails closed for a mismatched target route', (
    tester,
  ) async {
    final harness = await _Harness.create();
    final repository = HomeAudioRepository(harness.client);
    final engineFactory = FakeHomeAudioEngineFactory();

    final container = await _pumpDashboard(
      tester,
      homeAudioRepository: repository,
      engineFactory: engineFactory,
      celestialTimeline: _liveGatheringTimeline(
        state: 'upcoming',
        route: '/classrooms/classroom-other',
      ),
    );
    addTearDown(container.dispose);
    await tester.pump(const Duration(milliseconds: 250));

    await tester.tap(
      find.byKey(
        const ValueKey('home-event-constellation-orb-live-gathering-1'),
      ),
    );
    await _pumpConstellationInteraction(tester);

    expect(find.text('Gå till klassrummet'), findsNothing);
    expect(
      find.byKey(
        const ValueKey('home-event-constellation-open-live-classroom'),
      ),
      findsNothing,
    );
    expect(find.byKey(const ValueKey('classroom-route')), findsNothing);
  });

  test('event constellation colors orbs from backend style tokens only', () {
    final greenLayout = CelestialTimelineProjection.layout(
      timeline: _specialOfferTimeline(styleToken: 'constellation.green'),
      width: 390,
    );
    expect(greenLayout.projections.single.color, const Color(0xFF49C980));

    final turquoiseLayout = CelestialTimelineProjection.layout(
      timeline: _specialOfferTimeline(
        kind: 'next_lesson_release',
        title: 'Special Offer',
        styleToken: 'constellation.turquoise_reserved',
      ),
      width: 390,
    );
    expect(turquoiseLayout.projections.single.color, const Color(0xFF63C7D6));
  });

  testWidgets(
    'event constellation renders special offer card from backend event text',
    (tester) async {
      final harness = await _Harness.create();
      final repository = HomeAudioRepository(harness.client);
      final engineFactory = FakeHomeAudioEngineFactory();

      final container = await _pumpDashboard(
        tester,
        homeAudioRepository: repository,
        engineFactory: engineFactory,
        celestialTimeline: _specialOfferTimeline(actionEnabled: false),
      );
      addTearDown(container.dispose);
      await tester.pump(const Duration(milliseconds: 250));

      await tester.tap(
        find.byKey(
          const ValueKey(
            'home-event-constellation-orb-special_offer:eligibility-1',
          ),
        ),
      );
      await _pumpConstellationInteraction(tester);

      expect(find.text('Backend offer title'), findsOneWidget);
      expect(find.text('Backend offer subtitle'), findsOneWidget);
      expect(find.text('Backend offer description'), findsOneWidget);
      expect(
        find.byKey(const ValueKey('home-event-constellation-countdown')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey('home-event-constellation-next-lesson')),
        findsNothing,
      );
      expect(find.text('N\u00e4sta'), findsNothing);
      expect(find.text('Kurs'), findsNothing);
      expect(
        find.byKey(const ValueKey('home-event-constellation-open-action')),
        findsNothing,
      );
    },
  );

  testWidgets(
    'event constellation renders countdown only from backend countdown object',
    (tester) async {
      final harness = await _Harness.create();
      final repository = HomeAudioRepository(harness.client);
      final engineFactory = FakeHomeAudioEngineFactory();

      final container = await _pumpDashboard(
        tester,
        homeAudioRepository: repository,
        engineFactory: engineFactory,
        celestialTimeline: _specialOfferTimeline(
          includeCountdown: false,
          actionEnabled: false,
        ),
      );
      addTearDown(container.dispose);
      await tester.pump(const Duration(milliseconds: 250));

      await tester.tap(
        find.byKey(
          const ValueKey(
            'home-event-constellation-orb-special_offer:eligibility-1',
          ),
        ),
      );
      await _pumpConstellationInteraction(tester);

      expect(find.text('Backend offer title'), findsOneWidget);
      expect(
        find.byKey(const ValueKey('home-event-constellation-countdown')),
        findsNothing,
      );
      expect(
        find.byKey(
          const ValueKey(
            'home-event-constellation-card-status-special_offer:eligibility-1',
          ),
        ),
        findsNothing,
      );
    },
  );

  testWidgets(
    'event constellation routes open special offer only from backend target',
    (tester) async {
      final harness = await _Harness.create();
      final repository = HomeAudioRepository(harness.client);
      final engineFactory = FakeHomeAudioEngineFactory();

      final container = await _pumpDashboard(
        tester,
        homeAudioRepository: repository,
        engineFactory: engineFactory,
        celestialTimeline: _specialOfferTimeline(),
      );
      addTearDown(container.dispose);
      await tester.pump(const Duration(milliseconds: 250));

      await tester.tap(
        find.byKey(
          const ValueKey(
            'home-event-constellation-orb-special_offer:eligibility-1',
          ),
        ),
      );
      await _pumpConstellationInteraction(tester);

      final offerCtaFinder = find.byKey(
        const ValueKey('home-event-constellation-open-action'),
      );
      expect(offerCtaFinder, findsOneWidget);
      expect(tester.widget(offerCtaFinder), isA<GradientButton>());
      expect(
        tester
            .widget<Text>(
              find.descendant(of: offerCtaFinder, matching: find.byType(Text)),
            )
            .style
            ?.color,
        Colors.white,
      );
      expect(
        tester
            .widget<Icon>(
              find.descendant(of: offerCtaFinder, matching: find.byType(Icon)),
            )
            .color,
        Colors.white,
      );
      await tester.tap(offerCtaFinder);
      await _pumpConstellationInteraction(tester);

      expect(find.byKey(const ValueKey('offer-route')), findsOneWidget);
      expect(find.text('Offer offer-1'), findsOneWidget);
      expect(
        find.text(
          'eligibility-1|intro_transition_milestone|family-1|binding-1|offer-1',
        ),
        findsOneWidget,
      );
      expect(find.byKey(const ValueKey('lesson-route')), findsNothing);
    },
  );

  testWidgets(
    'event constellation routes open intro selection only from backend route',
    (tester) async {
      final harness = await _Harness.create();
      final repository = HomeAudioRepository(harness.client);
      final engineFactory = FakeHomeAudioEngineFactory();

      final container = await _pumpDashboard(
        tester,
        homeAudioRepository: repository,
        engineFactory: engineFactory,
        celestialTimeline: _introSelectionTimeline(),
      );
      addTearDown(container.dispose);
      await tester.pump(const Duration(milliseconds: 250));

      await tester.tap(
        find.byKey(
          const ValueKey(
            'home-event-constellation-orb-intro_selection_available',
          ),
        ),
      );
      await _pumpConstellationInteraction(tester);

      expect(find.text('V\u00e4lj en introduktionskurs'), findsWidgets);
      expect(
        find.byKey(const ValueKey('home-event-constellation-open-action')),
        findsOneWidget,
      );
      await tester.tap(
        find.byKey(const ValueKey('home-event-constellation-open-action')),
      );
      await _pumpConstellationInteraction(tester);

      expect(find.byKey(const ValueKey('intro-route')), findsOneWidget);
      expect(find.text('Intro Redirect'), findsOneWidget);
      expect(find.byKey(const ValueKey('offer-route')), findsNothing);
      expect(find.byKey(const ValueKey('lesson-route')), findsNothing);
    },
  );

  testWidgets('event constellation routes explore recommendation to the box', (
    tester,
  ) async {
    final harness = await _Harness.create();
    final repository = HomeAudioRepository(harness.client);
    final engineFactory = FakeHomeAudioEngineFactory();

    final container = await _pumpDashboard(
      tester,
      homeAudioRepository: repository,
      engineFactory: engineFactory,
      celestialTimeline: _introExploreTimeline(),
    );
    addTearDown(container.dispose);
    await tester.pump(const Duration(milliseconds: 250));

    await tester.tap(
      find.byKey(
        const ValueKey(
          'home-event-constellation-orb-intro_explore_recommendation',
        ),
      ),
    );
    await _pumpConstellationInteraction(tester);

    expect(find.text('Utforska vidare'), findsWidgets);
    expect(find.text('Intuition i vardagen'), findsNothing);
    expect(
      find.byKey(const ValueKey('home-event-constellation-open-action')),
      findsOneWidget,
    );
    await tester.tap(
      find.byKey(const ValueKey('home-event-constellation-open-action')),
    );
    await _pumpConstellationInteraction(tester);

    expect(find.byKey(const ValueKey('intro-route')), findsOneWidget);
    expect(find.text('Intro Redirect'), findsOneWidget);
    expect(find.byKey(const ValueKey('course-route')), findsNothing);
    expect(find.byKey(const ValueKey('offer-route')), findsNothing);
    expect(find.byKey(const ValueKey('lesson-route')), findsNothing);
  });

  testWidgets(
    'event constellation ignores intro selection without exact route',
    (tester) async {
      final harness = await _Harness.create();
      final repository = HomeAudioRepository(harness.client);
      final engineFactory = FakeHomeAudioEngineFactory();

      final container = await _pumpDashboard(
        tester,
        homeAudioRepository: repository,
        engineFactory: engineFactory,
        celestialTimeline: _introSelectionTimeline(route: '/wrong-route'),
      );
      addTearDown(container.dispose);
      await tester.pump(const Duration(milliseconds: 250));

      await tester.tap(
        find.byKey(
          const ValueKey(
            'home-event-constellation-orb-intro_selection_available',
          ),
        ),
      );
      await _pumpConstellationInteraction(tester);

      expect(find.text('V\u00e4lj en introduktionskurs'), findsWidgets);
      expect(
        find.byKey(const ValueKey('home-event-constellation-open-action')),
        findsNothing,
      );
      expect(find.byKey(const ValueKey('intro-route')), findsNothing);
      expect(find.byKey(const ValueKey('offer-route')), findsNothing);
      expect(find.byKey(const ValueKey('lesson-route')), findsNothing);
    },
  );

  testWidgets('event constellation renders green and purple orbs together', (
    tester,
  ) async {
    final harness = await _Harness.create();
    final repository = HomeAudioRepository(harness.client);
    final engineFactory = FakeHomeAudioEngineFactory();

    final container = await _pumpDashboard(
      tester,
      homeAudioRepository: repository,
      engineFactory: engineFactory,
      celestialTimeline: _introSelectionAndSpecialOfferTimeline(),
    );
    addTearDown(container.dispose);
    await tester.pump(const Duration(milliseconds: 250));

    expect(
      find.byKey(
        const ValueKey(
          'home-event-constellation-orb-intro_selection_available',
        ),
      ),
      findsOneWidget,
    );
    expect(
      find.byKey(
        const ValueKey(
          'home-event-constellation-orb-special_offer:eligibility-1',
        ),
      ),
      findsOneWidget,
    );

    await tester.tap(
      find.byKey(
        const ValueKey(
          'home-event-constellation-orb-intro_selection_available',
        ),
      ),
    );
    await _pumpConstellationInteraction(tester);
    expect(find.text('V\u00e4lj en introduktionskurs'), findsWidgets);
    expect(
      find.byKey(
        const ValueKey(
          'home-event-constellation-orb-special_offer:eligibility-1',
        ),
      ),
      findsOneWidget,
    );
  });

  testWidgets('event constellation ignores disabled special offer action', (
    tester,
  ) async {
    final harness = await _Harness.create();
    final repository = HomeAudioRepository(harness.client);
    final engineFactory = FakeHomeAudioEngineFactory();

    final container = await _pumpDashboard(
      tester,
      homeAudioRepository: repository,
      engineFactory: engineFactory,
      celestialTimeline: _specialOfferTimeline(actionEnabled: false),
    );
    addTearDown(container.dispose);
    await tester.pump(const Duration(milliseconds: 250));

    await tester.tap(
      find.byKey(
        const ValueKey(
          'home-event-constellation-orb-special_offer:eligibility-1',
        ),
      ),
    );
    await _pumpConstellationInteraction(tester);

    expect(find.text('Backend offer title'), findsOneWidget);
    expect(
      find.byKey(const ValueKey('home-event-constellation-open-action')),
      findsNothing,
    );
    expect(find.byKey(const ValueKey('offer-route')), findsNothing);
  });

  testWidgets(
    'event constellation disables special offer action without authority target',
    (tester) async {
      final harness = await _Harness.create();
      final repository = HomeAudioRepository(harness.client);
      final engineFactory = FakeHomeAudioEngineFactory();

      final container = await _pumpDashboard(
        tester,
        homeAudioRepository: repository,
        engineFactory: engineFactory,
        celestialTimeline: _specialOfferTimeline(includeAuthorityTarget: false),
      );
      addTearDown(container.dispose);
      await tester.pump(const Duration(milliseconds: 250));

      await tester.tap(
        find.byKey(
          const ValueKey(
            'home-event-constellation-orb-special_offer:eligibility-1',
          ),
        ),
      );
      await _pumpConstellationInteraction(tester);

      expect(find.text('Backend offer title'), findsOneWidget);
      expect(
        find.byKey(const ValueKey('home-event-constellation-open-action')),
        findsNothing,
      );
      expect(find.byKey(const ValueKey('offer-route')), findsNothing);
    },
  );

  testWidgets('event constellation leaves unsupported actions inert', (
    tester,
  ) async {
    final harness = await _Harness.create();
    final repository = HomeAudioRepository(harness.client);
    final engineFactory = FakeHomeAudioEngineFactory();

    final container = await _pumpDashboard(
      tester,
      homeAudioRepository: repository,
      engineFactory: engineFactory,
      celestialTimeline: _specialOfferTimeline(
        category: 'community_event',
        actionType: 'open_community_event',
        styleToken: 'constellation.unsupported',
      ),
    );
    addTearDown(container.dispose);
    await tester.pump(const Duration(milliseconds: 250));

    await tester.tap(
      find.byKey(
        const ValueKey(
          'home-event-constellation-orb-special_offer:eligibility-1',
        ),
      ),
    );
    await _pumpConstellationInteraction(tester);

    expect(find.text('Backend offer title'), findsOneWidget);
    expect(
      find.byKey(const ValueKey('home-event-constellation-open-action')),
      findsNothing,
    );
    expect(find.byKey(const ValueKey('offer-route')), findsNothing);
    expect(find.byKey(const ValueKey('lesson-route')), findsNothing);
  });

  testWidgets('event constellation desktop hover does not open the card', (
    tester,
  ) async {
    final view = tester.view;
    view.physicalSize = const Size(1200, 900);
    view.devicePixelRatio = 1.0;
    addTearDown(() {
      view.resetPhysicalSize();
      view.resetDevicePixelRatio();
    });

    final harness = await _Harness.create();
    final repository = HomeAudioRepository(harness.client);
    final engineFactory = FakeHomeAudioEngineFactory();

    final container = await _pumpDashboard(
      tester,
      homeAudioRepository: repository,
      engineFactory: engineFactory,
      celestialTimeline: _celestialTimeline(eventCount: 1),
    );
    addTearDown(container.dispose);
    await tester.pump(const Duration(milliseconds: 250));

    final orbFinder = find.byKey(
      const ValueKey(
        'home-event-constellation-orb-next_lesson_release:course-1:lesson-2',
      ),
    );
    final mouse = await tester.createGesture(kind: PointerDeviceKind.mouse);
    await mouse.addPointer(location: tester.getCenter(orbFinder));
    await _pumpConstellationInteraction(tester);

    expect(
      find.byKey(const ValueKey('home-event-constellation-card')),
      findsNothing,
    );

    await tester.tap(orbFinder);
    await _pumpConstellationInteraction(tester);

    expect(
      find.byKey(const ValueKey('home-event-constellation-card')),
      findsOneWidget,
    );
    await mouse.removePointer();
  });

  for (final width in <double>[390, 768, 1200]) {
    for (final eventCount in <int>[1, 3, 7, 13, 21]) {
      testWidgets(
        'event constellation remains content-bounded with $eventCount events at ${width.toInt()}',
        (tester) async {
          final view = tester.view;
          view.physicalSize = Size(width, 900);
          view.devicePixelRatio = 1.0;
          addTearDown(() {
            view.resetPhysicalSize();
            view.resetDevicePixelRatio();
          });

          final harness = await _Harness.create();
          final repository = HomeAudioRepository(harness.client);
          final engineFactory = FakeHomeAudioEngineFactory();

          final container = await _pumpDashboard(
            tester,
            homeAudioRepository: repository,
            engineFactory: engineFactory,
            celestialTimeline: _celestialTimeline(eventCount: eventCount),
          );
          addTearDown(container.dispose);
          await tester.pump(const Duration(milliseconds: 250));

          final sectionFinder = find.byKey(
            const ValueKey('home-event-constellation-section'),
          );
          expect(sectionFinder, findsOneWidget);
          final sectionRect = tester.getRect(sectionFinder);
          final compact = sectionRect.width < 430;
          final edgePadding = compact ? 24.0 : 38.0;
          final usableWidth = sectionRect.width - edgePadding * 2;
          final independentCapacity = (usableWidth / 56).floor() + 1;
          final expectedMinHeight = eventCount <= 3
              ? 72.0
              : eventCount <= independentCapacity
              ? 96.0
              : 120.0;
          final expectedMaxHeight = eventCount <= 3
              ? 96.0
              : eventCount <= independentCapacity
              ? 120.0
              : width < 430
              ? 136.0
              : 148.0;

          expect(sectionRect.left, greaterThanOrEqualTo(0));
          expect(sectionRect.right, lessThanOrEqualTo(width));
          expect(sectionRect.height, greaterThanOrEqualTo(expectedMinHeight));
          expect(sectionRect.height, lessThanOrEqualTo(expectedMaxHeight));
          expect(
            find.byWidgetPredicate(
              (widget) =>
                  widget.key is ValueKey<String> &&
                  (widget.key! as ValueKey<String>).value.startsWith(
                    'home-event-constellation-orb-',
                  ),
            ),
            findsNWidgets(eventCount),
          );
        },
      );
    }
  }

  for (final width in <double>[390, 768, 1200]) {
    testWidgets('event constellation card renders at ${width.toInt()} width', (
      tester,
    ) async {
      final view = tester.view;
      view.physicalSize = Size(width, 900);
      view.devicePixelRatio = 1.0;
      addTearDown(() {
        view.resetPhysicalSize();
        view.resetDevicePixelRatio();
      });

      final harness = await _Harness.create();
      final repository = HomeAudioRepository(harness.client);
      final engineFactory = FakeHomeAudioEngineFactory();

      final container = await _pumpDashboard(
        tester,
        homeAudioRepository: repository,
        engineFactory: engineFactory,
        celestialTimeline: _celestialTimeline(eventCount: 1),
      );
      addTearDown(container.dispose);
      await tester.pump(const Duration(milliseconds: 250));
      final sectionFinder = find.byKey(
        const ValueKey('home-event-constellation-section'),
      );
      final sectionHeightBefore = tester.getRect(sectionFinder).height;

      await tester.tap(
        find.byKey(
          const ValueKey(
            'home-event-constellation-orb-next_lesson_release:course-1:lesson-2',
          ),
        ),
      );
      await _pumpConstellationInteraction(tester);

      final cardFinder = find.byKey(
        const ValueKey('home-event-constellation-card'),
      );
      expect(cardFinder, findsOneWidget);
      final sectionRect = tester.getRect(sectionFinder);
      expect(sectionRect.height, sectionHeightBefore);
      final cardRect = tester.getRect(cardFinder);
      expect(cardRect.left, greaterThanOrEqualTo(0));
      expect(cardRect.right, lessThanOrEqualTo(width));
      expect(cardRect.top, greaterThanOrEqualTo(sectionRect.bottom));
      expect(
        cardRect.bottom,
        lessThan(tester.getRect(find.text('Utforska kurser')).top),
      );
    });
  }

  testWidgets(
    'event constellation keeps tap targets stable while visual orbs shrink in dense mode',
    (tester) async {
      final view = tester.view;
      view.physicalSize = const Size(390, 900);
      view.devicePixelRatio = 1.0;
      addTearDown(() {
        view.resetPhysicalSize();
        view.resetDevicePixelRatio();
      });

      final sparseHarness = await _Harness.create();
      final sparseRepository = HomeAudioRepository(sparseHarness.client);
      final sparseEngineFactory = FakeHomeAudioEngineFactory();
      final sparseContainer = await _pumpDashboard(
        tester,
        homeAudioRepository: sparseRepository,
        engineFactory: sparseEngineFactory,
        celestialTimeline: _celestialTimeline(eventCount: 1),
      );
      var sparseContainerDisposed = false;
      addTearDown(() {
        if (!sparseContainerDisposed) sparseContainer.dispose();
      });
      await tester.pump(const Duration(milliseconds: 250));

      final firstOrbKey = 'next_lesson_release:course-1:lesson-2';
      final sparseVisualSize = tester.getSize(
        find.byKey(
          ValueKey<String>('home-event-constellation-orb-$firstOrbKey'),
        ),
      );
      final sparseHitSize = tester.getSize(
        find.byKey(
          ValueKey<String>('home-event-constellation-hit-$firstOrbKey'),
        ),
      );

      sparseContainer.dispose();
      sparseContainerDisposed = true;
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pump();

      final denseHarness = await _Harness.create();
      final denseRepository = HomeAudioRepository(denseHarness.client);
      final denseEngineFactory = FakeHomeAudioEngineFactory();
      final denseContainer = await _pumpDashboard(
        tester,
        homeAudioRepository: denseRepository,
        engineFactory: denseEngineFactory,
        celestialTimeline: _celestialTimeline(eventCount: 13),
      );
      var denseContainerDisposed = false;
      addTearDown(() {
        if (!denseContainerDisposed) denseContainer.dispose();
      });
      await tester.pump(const Duration(milliseconds: 250));

      final denseVisualSize = tester.getSize(
        find.byKey(
          ValueKey<String>('home-event-constellation-orb-$firstOrbKey'),
        ),
      );
      final denseHitSize = tester.getSize(
        find.byKey(
          ValueKey<String>('home-event-constellation-hit-$firstOrbKey'),
        ),
      );

      expect(sparseHitSize, const Size.square(56));
      expect(denseHitSize, const Size.square(56));
      expect(denseVisualSize.width, lessThan(sparseVisualSize.width));
      expect(denseVisualSize.height, lessThan(sparseVisualSize.height));

      denseContainer.dispose();
      denseContainerDisposed = true;
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pump();
    },
  );

  testWidgets(
    'home player mounts for app-entry user before profile and dashboard payloads',
    (tester) async {
      final audioCompleter = Completer<ResponseBody>();
      var notificationsLoadCount = 0;
      var homeEntryLoadCount = 0;
      var discoveryLoadCount = 0;
      final harness = await _Harness.createWithHomeAudioHandler(
        (_) => audioCompleter.future,
      );
      final engineFactory = FakeHomeAudioEngineFactory();

      final container = await _pumpDashboard(
        tester,
        homeAudioRepository: HomeAudioRepository(harness.client),
        engineFactory: engineFactory,
        authState: AuthState(entryState: _entryState(), hasStoredToken: true),
        settleAfterInitialPumps: false,
        notificationsProviderBuilder: (ref) async {
          notificationsLoadCount += 1;
          return const NotificationsReadModel(
            showNotificationsBar: false,
            notifications: [],
          );
        },
        homeEntryViewProviderBuilder: (ref) async {
          homeEntryLoadCount += 1;
          return HomeEntryViewPayload(
            continueLearning: _continueLearningNone(),
            ongoingCourses: const [],
          );
        },
        discoveryFeedProviderBuilder: (ref) async {
          discoveryLoadCount += 1;
          return discoveryFeedForCourses(DiscoveryFeedSurface.home, [
            _showcaseCourse(1),
          ]);
        },
      );
      addTearDown(container.dispose);

      expect(find.byType(AuthBootPage), findsNothing);
      expect(find.byType(AmbientMediaShellHost), findsOneWidget);
      expect(find.byType(HomeAudioSection), findsOneWidget);
      expect(engineFactory.createCount, 0);
      expect(
        find.byKey(const ValueKey('home-audio-pending-surface')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey('home-audio-pending-progress')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey('home-audio-pending-title')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey('home-audio-player-view')),
        findsNothing,
      );
      expect(harness.adapter.requestsFor('/home/audio'), hasLength(1));
      expect(notificationsLoadCount, 0);
      expect(homeEntryLoadCount, 1);
      expect(discoveryLoadCount, 1);
      expect(
        container.read(ambientMediaRuntimeStateProvider).canRender,
        isTrue,
      );
      expect(
        container
            .read(homePlayerStartupMetricsProvider)
            .shouldRenderDashboardPayloads,
        isFalse,
      );

      audioCompleter.complete(
        _jsonResponse(
          statusCode: 200,
          body: _simpleHomeAudioBody([
            _simpleHomeAudioItem(
              title: 'Fast Start',
              mediaId: 'media-fast-start',
              resolvedUrl: 'https://cdn.test/audio/fast-start.mp3',
              createdAt: '2026-04-22T10:00:00Z',
            ),
          ]),
        ),
      );
      for (var i = 0; i < 6; i += 1) {
        await tester.pump(const Duration(milliseconds: 50));
      }

      expect(
        find.byKey(const ValueKey('home-audio-player-view')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey('home-player-play-button')),
        findsOneWidget,
      );
      final metrics = container.read(homePlayerStartupMetricsProvider);
      expect(metrics.isPlayerVisible, isTrue);
      expect(metrics.firstReadyMediaId, 'media-fast-start');
      expect(metrics.readyQueueCount, 1);
      expect(metrics.elapsedFromDashboardMountMs, isNotNull);
      expect(metrics.elapsedFromAudioSectionMountMs, isNotNull);
      expect(engineFactory.createCount, 1);
      expect(
        engineFactory.single.loadedUrls,
        orderedEquals(['https://cdn.test/audio/fast-start.mp3']),
      );
      expect(notificationsLoadCount, 0);
      expect(homeEntryLoadCount, 1);
      expect(discoveryLoadCount, 1);
    },
  );

  test('ready player before home mount does not release dashboard', () {
    BootLog.resetForTesting();
    final container = ProviderContainer();
    addTearDown(container.dispose);

    container
        .read(homePlayerStartupMetricsProvider.notifier)
        .requestDashboardReleaseReevaluation(
          const HomeDashboardReleaseObservation(
            hasCurrentEntry: true,
            currentEntryMediaId: 'media-before-home',
            readyQueueCount: 1,
            hasAudioRequestError: false,
            hasAudioSnapshot: true,
            audioSnapshotHasReadyItems: true,
          ),
        );

    final metrics = container.read(homePlayerStartupMetricsProvider);
    expect(metrics.isPlayerVisible, isFalse);
    expect(metrics.shouldRenderDashboardPayloads, isFalse);

    final events = BootLog.eventsSnapshot();
    expect(_bootEventCount(events, 'boot.first_player_visible'), 0);
    expect(_bootEventCount(events, 'boot.dashboard_release'), 0);
  });

  test(
    'dashboard release precedes deferred eligibility for ready player branch',
    () {
      BootLog.resetForTesting();
      final container = ProviderContainer();
      addTearDown(container.dispose);
      final subscription = _installDeferredPushProbe(container);
      addTearDown(subscription.close);

      final notifier = container.read(
        homePlayerStartupMetricsProvider.notifier,
      );
      notifier.startHomeDashboardMount(
        mountedAt: DateTime.utc(2026, 6, 1, 12),
        guardResult: 'can_enter_app',
        canEnterApp: true,
        surfaceClass: 'home',
        visibleAfterGuard: true,
      );
      notifier.markHomeAudioSectionMounted(
        mountedAt: DateTime.utc(2026, 6, 1, 12, 0, 1),
      );
      notifier.requestDashboardReleaseReevaluation(
        const HomeDashboardReleaseObservation(
          hasCurrentEntry: true,
          currentEntryMediaId: 'media-fast-start',
          readyQueueCount: 1,
          hasAudioRequestError: false,
          hasAudioSnapshot: true,
          audioSnapshotHasReadyItems: true,
        ),
      );
      notifier.requestDashboardReleaseReevaluation(
        const HomeDashboardReleaseObservation(
          hasCurrentEntry: true,
          currentEntryMediaId: 'media-fast-start',
          readyQueueCount: 1,
          hasAudioRequestError: false,
          hasAudioSnapshot: true,
          audioSnapshotHasReadyItems: true,
        ),
      );

      final metrics = container.read(homePlayerStartupMetricsProvider);
      expect(metrics.isPlayerVisible, isTrue);
      expect(metrics.shouldRenderDashboardPayloads, isTrue);
      expect(metrics.dashboardReleaseReason, 'first_player_visible');

      final events = BootLog.eventsSnapshot();
      expect(_bootEventCount(events, 'boot.home_mount'), 1);
      expect(_bootEventCount(events, 'boot.first_player_visible'), 1);
      expect(_bootEventCount(events, 'boot.dashboard_release'), 1);
      expect(
        _bootEventSequence(events, 'boot.home_mount'),
        lessThan(_bootEventSequence(events, 'boot.first_player_visible')),
      );
      expect(
        _bootEventSequence(events, 'boot.first_player_visible'),
        lessThan(_bootEventSequence(events, 'boot.dashboard_release')),
      );
      expect(
        _bootEventSequence(events, 'boot.dashboard_release'),
        lessThan(_bootEventSequence(events, 'boot.push_registration_start')),
      );
    },
  );

  test(
    'dashboard release precedes deferred eligibility for terminal audio branch',
    () {
      BootLog.resetForTesting();
      final container = ProviderContainer();
      addTearDown(container.dispose);
      final subscription = _installDeferredPushProbe(container);
      addTearDown(subscription.close);

      final notifier = container.read(
        homePlayerStartupMetricsProvider.notifier,
      );
      notifier.requestDashboardReleaseReevaluation(
        const HomeDashboardReleaseObservation(
          hasCurrentEntry: false,
          currentEntryMediaId: null,
          readyQueueCount: 0,
          hasAudioRequestError: false,
          hasAudioSnapshot: true,
          audioSnapshotHasReadyItems: false,
        ),
      );
      expect(
        container
            .read(homePlayerStartupMetricsProvider)
            .shouldRenderDashboardPayloads,
        isFalse,
      );
      expect(
        _bootEventCount(BootLog.eventsSnapshot(), 'boot.dashboard_release'),
        0,
      );

      notifier.startHomeDashboardMount(
        mountedAt: DateTime.utc(2026, 6, 1, 12),
        guardResult: 'can_enter_app',
        canEnterApp: true,
        surfaceClass: 'home',
        visibleAfterGuard: true,
      );
      container
          .read(homePlayerStartupMetricsProvider.notifier)
          .requestDashboardReleaseReevaluation(
            const HomeDashboardReleaseObservation(
              hasCurrentEntry: false,
              currentEntryMediaId: null,
              readyQueueCount: 0,
              hasAudioRequestError: false,
              hasAudioSnapshot: true,
              audioSnapshotHasReadyItems: false,
            ),
          );
      container
          .read(homePlayerStartupMetricsProvider.notifier)
          .requestDashboardReleaseReevaluation(
            const HomeDashboardReleaseObservation(
              hasCurrentEntry: false,
              currentEntryMediaId: null,
              readyQueueCount: 0,
              hasAudioRequestError: false,
              hasAudioSnapshot: true,
              audioSnapshotHasReadyItems: false,
            ),
          );

      final metrics = container.read(homePlayerStartupMetricsProvider);
      expect(metrics.isPlayerVisible, isFalse);
      expect(metrics.shouldRenderDashboardPayloads, isTrue);
      expect(metrics.dashboardReleaseReason, 'audio_no_ready_items');

      final events = BootLog.eventsSnapshot();
      expect(_bootEventCount(events, 'boot.home_mount'), 1);
      expect(_bootEventCount(events, 'boot.dashboard_release'), 1);
      expect(
        _bootEventSequence(events, 'boot.home_mount'),
        lessThan(_bootEventSequence(events, 'boot.dashboard_release')),
      );
      expect(
        _bootEventSequence(events, 'boot.dashboard_release'),
        lessThan(_bootEventSequence(events, 'boot.push_registration_start')),
      );
    },
  );

  test(
    'dashboard release precedes deferred eligibility for audio error branch',
    () {
      BootLog.resetForTesting();
      final container = ProviderContainer();
      addTearDown(container.dispose);
      final subscription = _installDeferredPushProbe(container);
      addTearDown(subscription.close);

      final notifier = container.read(
        homePlayerStartupMetricsProvider.notifier,
      );
      notifier.requestDashboardReleaseReevaluation(
        const HomeDashboardReleaseObservation(
          hasCurrentEntry: false,
          currentEntryMediaId: null,
          readyQueueCount: 0,
          hasAudioRequestError: true,
          hasAudioSnapshot: false,
          audioSnapshotHasReadyItems: false,
        ),
      );
      expect(
        container
            .read(homePlayerStartupMetricsProvider)
            .shouldRenderDashboardPayloads,
        isFalse,
      );
      expect(
        _bootEventCount(BootLog.eventsSnapshot(), 'boot.dashboard_release'),
        0,
      );

      notifier.startHomeDashboardMount(
        mountedAt: DateTime.utc(2026, 6, 1, 12),
        guardResult: 'can_enter_app',
        canEnterApp: true,
        surfaceClass: 'home',
        visibleAfterGuard: true,
      );
      notifier.requestDashboardReleaseReevaluation(
        const HomeDashboardReleaseObservation(
          hasCurrentEntry: false,
          currentEntryMediaId: null,
          readyQueueCount: 0,
          hasAudioRequestError: true,
          hasAudioSnapshot: false,
          audioSnapshotHasReadyItems: false,
        ),
      );
      notifier.requestDashboardReleaseReevaluation(
        const HomeDashboardReleaseObservation(
          hasCurrentEntry: false,
          currentEntryMediaId: null,
          readyQueueCount: 0,
          hasAudioRequestError: true,
          hasAudioSnapshot: false,
          audioSnapshotHasReadyItems: false,
        ),
      );

      final metrics = container.read(homePlayerStartupMetricsProvider);
      expect(metrics.isPlayerVisible, isFalse);
      expect(metrics.shouldRenderDashboardPayloads, isTrue);
      expect(metrics.dashboardReleaseReason, 'audio_error');

      final events = BootLog.eventsSnapshot();
      expect(_bootEventCount(events, 'boot.home_mount'), 1);
      expect(_bootEventCount(events, 'boot.first_player_visible'), 0);
      expect(_bootEventCount(events, 'boot.dashboard_release'), 1);
      expect(
        _bootEventSequence(events, 'boot.home_mount'),
        lessThan(_bootEventSequence(events, 'boot.dashboard_release')),
      );
      expect(
        _bootEventSequence(events, 'boot.dashboard_release'),
        lessThan(_bootEventSequence(events, 'boot.push_registration_start')),
      );
    },
  );

  testWidgets(
    'journey home releases an already ready ambient player after home mount',
    (tester) async {
      BootLog.resetForTesting();
      var notificationsLoadCount = 0;
      var homeEntryLoadCount = 0;
      var discoveryLoadCount = 0;
      final releaseStates = <bool>[];
      final harness = await _Harness.createWithHomeAudioHandler(
        (_) => _jsonResponse(
          statusCode: 200,
          body: _simpleHomeAudioBody([
            _simpleHomeAudioItem(
              title: 'Journey Ready',
              mediaId: 'media-journey-ready',
              resolvedUrl: 'https://cdn.test/audio/journey-ready.mp3',
              createdAt: '2026-04-22T10:00:00Z',
            ),
          ]),
        ),
      );
      final engineFactory = FakeHomeAudioEngineFactory();
      final router = GoRouter(
        initialLocation: '/journey',
        routes: [
          GoRoute(
            path: '/journey',
            name: AppRoute.journey,
            builder: (context, state) => AppScaffold(
              title: 'Journey',
              useBasePage: false,
              body: const Center(child: Text('journey-route')),
            ),
          ),
          GoRoute(
            path: '/',
            name: AppRoute.home,
            builder: (context, state) => const HomeDashboardPage(),
          ),
          GoRoute(
            path: '/lesson/:id',
            name: AppRoute.lesson,
            builder: (context, state) => Text(
              'Lesson ${state.pathParameters['id']}',
              key: const ValueKey('lesson-route'),
            ),
          ),
        ],
      );
      addTearDown(router.dispose);

      final container = ProviderContainer(
        overrides: [
          authControllerProvider.overrideWith(
            (ref) => _FakeAuthController(
              AuthState(profile: _testProfile, entryState: _entryState()),
            ),
          ),
          appConfigProvider.overrideWithValue(
            const AppConfig(
              apiBaseUrl: 'https://api.test',
              subscriptionsEnabled: false,
            ),
          ),
          backendAssetResolverProvider.overrideWith(
            (ref) => TestBackendAssetResolver(),
          ),
          appRenderInputsProvider.overrideWith(
            (ref) async => _testRenderInputs,
          ),
          coursesProvider.overrideWith((ref) async => [_showcaseCourse(1)]),
          bookingEntryOpenProvider.overrideWith((ref) async => false),
          teacherSessionRepositoryProvider.overrideWithValue(_EmptySessionCalendar()),
          myCoursesProvider.overrideWith(
            (ref) async => const <CourseSummary>[],
          ),
          discoveryFeedProvider(DiscoveryFeedSurface.home).overrideWith((
            ref,
          ) async {
            discoveryLoadCount += 1;
            return discoveryFeedForCourses(DiscoveryFeedSurface.home, [
              _showcaseCourse(1),
            ]);
          }),
          homeEntryViewProvider.overrideWith((ref) async {
            homeEntryLoadCount += 1;
            return HomeEntryViewPayload(
              continueLearning: _continueLearningAvailable(
                courseId: 'canonical-course',
                lessonId: 'canonical-lesson',
              ),
              ongoingCourses: const [],
            );
          }),
          proDecisionNoticesProvider.overrideWith((ref) async => const []),
          notificationsProvider.overrideWith((ref) async {
            notificationsLoadCount += 1;
            return const NotificationsReadModel(
              showNotificationsBar: false,
              notifications: [],
            );
          }),
          homeAudioRepositoryProvider.overrideWithValue(
            HomeAudioRepository(harness.client),
          ),
          homeAudioEngineFactoryProvider.overrideWithValue(
            engineFactory.create,
          ),
          ambientMediaRuntimeAuthGateProvider.overrideWithValue(true),
          ambientMediaShellRenderBuilderProvider.overrideWithValue(
            (context, state) => const HomeAudioSection(),
          ),
        ],
      );
      addTearDown(container.dispose);
      final releaseSub = container.listen<bool>(
        homePlayerStartupMetricsProvider.select(
          (state) => state.shouldRenderDashboardPayloads,
        ),
        (previous, next) => releaseStates.add(next),
        fireImmediately: true,
      );
      addTearDown(releaseSub.close);

      await tester.pumpWidget(
        UncontrolledProviderScope(
          container: container,
          child: MaterialApp.router(routerConfig: router),
        ),
      );
      for (var i = 0; i < 8; i += 1) {
        await tester.pump(const Duration(milliseconds: 50));
      }

      expect(find.text('journey-route'), findsOneWidget);
      expect(
        find.byKey(const ValueKey('home-audio-player-view')),
        findsOneWidget,
      );
      expect(harness.adapter.requestsFor('/home/audio'), hasLength(1));
      expect(engineFactory.createCount, 1);
      expect(notificationsLoadCount, 0);
      expect(homeEntryLoadCount, 0);
      expect(discoveryLoadCount, 0);
      expect(
        container
            .read(homePlayerStartupMetricsProvider)
            .shouldRenderDashboardPayloads,
        isFalse,
      );
      var events = BootLog.eventsSnapshot();
      expect(_bootEventCount(events, 'boot.home_mount'), 0);
      expect(_bootEventCount(events, 'boot.first_player_visible'), 0);
      expect(_bootEventCount(events, 'boot.dashboard_release'), 0);

      router.goNamed(AppRoute.home);
      await tester.pump();
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 100));

      final metrics = container.read(homePlayerStartupMetricsProvider);
      expect(metrics.isPlayerVisible, isTrue);
      expect(metrics.shouldRenderDashboardPayloads, isTrue);
      expect(metrics.dashboardReleaseReason, 'first_player_visible');
      expect(metrics.firstReadyMediaId, 'media-journey-ready');
      expect(releaseStates, orderedEquals([false, true]));

      await tester.pump(const Duration(milliseconds: 400));
      expect(
        find.byKey(const ValueKey('home-audio-player-view')),
        findsOneWidget,
      );
      expect(find.byKey(const ValueKey('home-audio-track-list')), findsNothing);
      expect(
        find.byKey(const ValueKey('home-audio-track-list-hidden')),
        findsOneWidget,
      );
      expect(harness.adapter.requestsFor('/home/audio'), hasLength(1));
      expect(engineFactory.createCount, 1);

      events = BootLog.eventsSnapshot();
      expect(_bootEventCount(events, 'boot.home_mount'), 1);
      expect(_bootEventCount(events, 'boot.first_player_visible'), 1);
      expect(_bootEventCount(events, 'boot.dashboard_release'), 1);
      expect(
        _bootEventSequence(events, 'boot.home_mount'),
        lessThan(_bootEventSequence(events, 'boot.first_player_visible')),
      );
      expect(
        _bootEventSequence(events, 'boot.first_player_visible'),
        lessThan(_bootEventSequence(events, 'boot.dashboard_release')),
      );
      expect(notificationsLoadCount, 0);
      expect(homeEntryLoadCount, 1);
      expect(discoveryLoadCount, 1);
      expect(find.text('Utforska kurser'), findsOneWidget);
    },
  );

  testWidgets(
    'profile hydration after home mount does not release payloads or refetch audio',
    (tester) async {
      final audioCompleter = Completer<ResponseBody>();
      var notificationsLoadCount = 0;
      var homeEntryLoadCount = 0;
      var discoveryLoadCount = 0;
      final harness = await _Harness.createWithHomeAudioHandler(
        (_) => audioCompleter.future,
      );
      final engineFactory = FakeHomeAudioEngineFactory();
      final authController = _FakeAuthController(
        AuthState(entryState: _entryState(), hasStoredToken: true),
      );

      final container = await _pumpDashboard(
        tester,
        homeAudioRepository: HomeAudioRepository(harness.client),
        engineFactory: engineFactory,
        authController: authController,
        settleAfterInitialPumps: false,
        notificationsProviderBuilder: (ref) async {
          notificationsLoadCount += 1;
          return const NotificationsReadModel(
            showNotificationsBar: false,
            notifications: [],
          );
        },
        homeEntryViewProviderBuilder: (ref) async {
          homeEntryLoadCount += 1;
          return HomeEntryViewPayload(
            continueLearning: _continueLearningNone(),
            ongoingCourses: const [],
          );
        },
        discoveryFeedProviderBuilder: (ref) async {
          discoveryLoadCount += 1;
          return discoveryFeedForCourses(DiscoveryFeedSurface.home, [
            _showcaseCourse(1),
          ]);
        },
      );
      addTearDown(container.dispose);

      expect(find.byType(AuthBootPage), findsNothing);
      expect(
        find.byKey(const ValueKey('home-audio-pending-surface')),
        findsOneWidget,
      );
      expect(harness.adapter.requestsFor('/home/audio'), hasLength(1));
      expect(notificationsLoadCount, 0);
      expect(homeEntryLoadCount, 1);
      expect(discoveryLoadCount, 1);

      authController.refreshProfileProjection(
        _testProfile.copyWith(displayName: 'Hydrated User'),
      );
      await tester.pump();

      expect(find.byType(AuthBootPage), findsNothing);
      expect(
        find.byKey(const ValueKey('home-audio-pending-surface')),
        findsOneWidget,
      );
      expect(harness.adapter.requestsFor('/home/audio'), hasLength(1));
      expect(notificationsLoadCount, 0);
      expect(homeEntryLoadCount, 1);
      expect(discoveryLoadCount, 1);
      expect(
        container
            .read(homePlayerStartupMetricsProvider)
            .shouldRenderDashboardPayloads,
        isFalse,
      );

      audioCompleter.complete(
        _jsonResponse(
          statusCode: 200,
          body: _simpleHomeAudioBody([
            _simpleHomeAudioItem(
              title: 'Fast Start',
              mediaId: 'media-fast-start',
              resolvedUrl: 'https://cdn.test/audio/fast-start.mp3',
              createdAt: '2026-04-22T10:00:00Z',
            ),
          ]),
        ),
      );
      for (var i = 0; i < 6; i += 1) {
        await tester.pump(const Duration(milliseconds: 50));
      }

      expect(
        find.byKey(const ValueKey('home-audio-player-view')),
        findsOneWidget,
      );
      expect(harness.adapter.requestsFor('/home/audio'), hasLength(1));
      expect(notificationsLoadCount, 0);
      expect(homeEntryLoadCount, 1);
      expect(discoveryLoadCount, 1);
    },
  );

  testWidgets(
    'home entry lifecycle: cold Home startup fetches once through dashboard release',
    (tester) async {
      final audioCompleter = Completer<ResponseBody>();
      final probe = _HomeEntryViewLifecycleProbe();
      final harness = await _Harness.createWithHomeAudioHandler(
        (_) => audioCompleter.future,
      );
      final engineFactory = FakeHomeAudioEngineFactory();

      final container = await _pumpDashboard(
        tester,
        homeAudioRepository: HomeAudioRepository(harness.client),
        engineFactory: engineFactory,
        settleAfterInitialPumps: false,
        homeEntryViewProviderBuilder: probe.fetch,
      );
      addTearDown(container.dispose);

      _expectHomeEntryLifecycleCounts(
        probe,
        fetches: 1,
        providerCreations: 1,
        providerCompletions: 1,
        reason: 'clean Home before dashboard release',
      );
      expect(probe.creationsBeforeDashboardRelease, 1);
      expect(probe.completionsBeforeDashboardRelease, 1);
      expect(
        container
            .read(homePlayerStartupMetricsProvider)
            .shouldRenderDashboardPayloads,
        isFalse,
      );
      expect(
        find.byKey(
          const ValueKey<String>(
            'home-event-constellation-hit-provider-fetch-1',
          ),
        ),
        findsOneWidget,
      );

      _completeReadyHomeAudio(audioCompleter);
      await _pumpHomeStartupFrames(tester);

      expect(
        container
            .read(homePlayerStartupMetricsProvider)
            .shouldRenderDashboardPayloads,
        isTrue,
      );
      _expectHomeEntryLifecycleCounts(
        probe,
        fetches: 1,
        providerCreations: 1,
        providerCompletions: 1,
        reason: 'clean Home after dashboard release',
      );
      expect(probe.creationsBeforeDashboardRelease, 1);
      expect(probe.completionsBeforeDashboardRelease, 1);
      _expectHomeEntryPayloadRenderedFromProviderCall(1);
    },
  );

  testWidgets(
    'home entry lifecycle: transient pre-release owner does not create a second Home provider after dashboard release',
    (tester) async {
      final audioCompleter = Completer<ResponseBody>();
      final probe = _HomeEntryViewLifecycleProbe();
      final harness = await _Harness.createWithHomeAudioHandler(
        (_) => audioCompleter.future,
      );
      final engineFactory = FakeHomeAudioEngineFactory();

      final container = await _pumpDashboard(
        tester,
        homeAudioRepository: HomeAudioRepository(harness.client),
        engineFactory: engineFactory,
        settleAfterInitialPumps: false,
        homeEntryViewProviderBuilder: probe.fetch,
      );
      addTearDown(container.dispose);

      final preReleaseOwner = container
          .listen<AsyncValue<HomeEntryViewPayload>>(
            homeEntryViewProvider,
            (previous, next) {},
            fireImmediately: true,
          );
      await tester.pump();
      await tester.pump();

      expect(
        container
            .read(homePlayerStartupMetricsProvider)
            .shouldRenderDashboardPayloads,
        isFalse,
      );
      _expectHomeEntryLifecycleCounts(
        probe,
        fetches: 1,
        providerCreations: 1,
        providerCompletions: 1,
        reason: 'transient owner before dashboard release',
      );
      expect(probe.creationsBeforeDashboardRelease, 1);
      expect(probe.completionsBeforeDashboardRelease, 1);
      expect(
        find.byKey(
          const ValueKey<String>(
            'home-event-constellation-hit-provider-fetch-1',
          ),
        ),
        findsOneWidget,
      );

      preReleaseOwner.close();
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 1));

      _completeReadyHomeAudio(audioCompleter);
      await _pumpHomeStartupFrames(tester);

      expect(
        container
            .read(homePlayerStartupMetricsProvider)
            .shouldRenderDashboardPayloads,
        isTrue,
      );
      _expectHomeEntryLifecycleCounts(
        probe,
        fetches: 1,
        providerCreations: 1,
        providerCompletions: 1,
        reason: 'Home dashboard owner after release',
      );
      expect(probe.creationsBeforeDashboardRelease, 1);
      expect(probe.completionsBeforeDashboardRelease, 1);
      _expectHomeEntryPayloadRenderedFromProviderCall(1);
      _expectHomeEntryPayloadNotRenderedFromProviderCall(2);
    },
  );

  testWidgets(
    'home entry lifecycle: immediate Studio to Home navigation reuses the pre-release provider',
    (tester) async {
      final probe = _HomeEntryViewLifecycleProbe();
      final harness = await _Harness.createWithHomeAudioHandler(
        (_) => _jsonResponse(
          statusCode: 200,
          body: _simpleHomeAudioBody([
            _simpleHomeAudioItem(
              title: 'Studio Ready',
              mediaId: 'media-studio-ready',
              resolvedUrl: 'https://cdn.test/audio/studio-ready.mp3',
              createdAt: '2026-04-22T10:00:00Z',
            ),
          ]),
        ),
      );
      final engineFactory = FakeHomeAudioEngineFactory();
      final router = _homeEntryLifecycleRouter(initialLocation: '/studio');
      addTearDown(router.dispose);

      final container = _homeEntryLifecycleContainer(
        probe: probe,
        harness: harness,
        engineFactory: engineFactory,
      );
      addTearDown(container.dispose);

      await tester.pumpWidget(
        UncontrolledProviderScope(
          container: container,
          child: MaterialApp.router(routerConfig: router),
        ),
      );
      await _pumpHomeStartupFrames(tester);

      expect(find.text('studio:loaded'), findsOneWidget);
      expect(
        container
            .read(homePlayerStartupMetricsProvider)
            .shouldRenderDashboardPayloads,
        isFalse,
      );
      _expectHomeEntryLifecycleCounts(
        probe,
        fetches: 1,
        providerCreations: 1,
        providerCompletions: 1,
        reason: 'Studio owner before Home navigation',
      );

      router.goNamed(AppRoute.home);
      await _pumpHomeStartupFrames(tester);

      expect(
        container
            .read(homePlayerStartupMetricsProvider)
            .shouldRenderDashboardPayloads,
        isTrue,
      );
      _expectHomeEntryLifecycleCounts(
        probe,
        fetches: 1,
        providerCreations: 1,
        providerCompletions: 1,
        reason: 'Home owner after Studio navigation',
      );
      expect(probe.creationsBeforeDashboardRelease, 1);
      expect(probe.completionsBeforeDashboardRelease, 1);
      _expectHomeEntryPayloadRenderedFromProviderCall(1);
    },
  );

  testWidgets(
    'home entry lifecycle: app resume on Home creates one additional provider',
    (tester) async {
      final probe = _HomeEntryViewLifecycleProbe();
      final harness = await _Harness.createWithHomeAudioHandler(
        (_) => _jsonResponse(
          statusCode: 200,
          body: _simpleHomeAudioBody([
            _simpleHomeAudioItem(
              title: 'Resume Ready',
              mediaId: 'media-resume-ready',
              resolvedUrl: 'https://cdn.test/audio/resume-ready.mp3',
              createdAt: '2026-04-22T10:00:00Z',
            ),
          ]),
        ),
      );
      final engineFactory = FakeHomeAudioEngineFactory();

      final clock = _TestClock(DateTime.utc(2026, 8, 25, 12));
      final container = await _pumpDashboard(
        tester,
        homeAudioRepository: HomeAudioRepository(harness.client),
        engineFactory: engineFactory,
        homeEntryViewProviderBuilder: probe.fetch,
        refreshClock: clock.call,
      );
      addTearDown(container.dispose);
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));

      _expectHomeEntryLifecycleCounts(
        probe,
        fetches: 1,
        providerCreations: 1,
        providerCompletions: 1,
        reason: 'Home before app resume',
      );
      _expectHomeEntryPayloadRenderedFromProviderCall(1);

      clock.advance(const Duration(seconds: 31));

      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
      await tester.pump();
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await _pumpHomeStartupFrames(tester);

      _expectHomeEntryLifecycleCounts(
        probe,
        fetches: 2,
        providerCreations: 2,
        providerCompletions: 2,
        reason: 'Home after app resume',
      );
      _expectHomeEntryPayloadRenderedFromProviderCall(2);
    },
  );

  testWidgets(
    'home entry lifecycle: pull refresh still refetches after dashboard release',
    (tester) async {
      final probe = _HomeEntryViewLifecycleProbe();
      final harness = await _Harness.createWithHomeAudioHandler(
        (_) => _jsonResponse(
          statusCode: 200,
          body: _simpleHomeAudioBody([
            _simpleHomeAudioItem(
              title: 'Refresh Ready',
              mediaId: 'media-refresh-ready',
              resolvedUrl: 'https://cdn.test/audio/refresh-ready.mp3',
              createdAt: '2026-04-22T10:00:00Z',
            ),
          ]),
        ),
      );
      final engineFactory = FakeHomeAudioEngineFactory();

      final container = await _pumpDashboard(
        tester,
        homeAudioRepository: HomeAudioRepository(harness.client),
        engineFactory: engineFactory,
        homeEntryViewProviderBuilder: probe.fetch,
      );
      addTearDown(container.dispose);
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));

      expect(
        container
            .read(homePlayerStartupMetricsProvider)
            .shouldRenderDashboardPayloads,
        isTrue,
      );
      expect(find.text('Boka Session'), findsOneWidget);
      _expectHomeEntryLifecycleCounts(
        probe,
        fetches: 1,
        providerCreations: 1,
        providerCompletions: 1,
        reason: 'Home before pull refresh',
      );
      _expectHomeEntryPayloadRenderedFromProviderCall(1);

      final refreshIndicator = tester.widget<RefreshIndicator>(
        find.byType(RefreshIndicator),
      );
      await tester.runAsync(refreshIndicator.onRefresh);
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));

      _expectHomeEntryLifecycleCounts(
        probe,
        fetches: 2,
        providerCreations: 2,
        providerCompletions: 2,
        reason: 'Home after pull refresh',
      );
      _expectHomeEntryPayloadRenderedFromProviderCall(2);
    },
  );

  testWidgets(
    'S13 · a pull BEFORE dashboard release refetches exactly once per pull',
    (tester) async {
      final probe = _HomeEntryViewLifecycleProbe();
      final audioCompleter = Completer<ResponseBody>();
      var audioCalls = 0;
      final harness = await _Harness.createWithHomeAudioHandler((_) {
        audioCalls += 1;
        if (audioCalls == 1) return audioCompleter.future;
        return Future<ResponseBody>.value(
          _jsonResponse(
            statusCode: 200,
            body: _simpleHomeAudioBody([
              _simpleHomeAudioItem(
                title: 'Pull Ready',
                mediaId: 'media-pull-ready',
                resolvedUrl: 'https://cdn.test/audio/pull-ready.mp3',
                createdAt: '2026-04-22T10:00:00Z',
              ),
            ]),
          ),
        );
      });
      final engineFactory = FakeHomeAudioEngineFactory();

      final container = await _pumpDashboard(
        tester,
        homeAudioRepository: HomeAudioRepository(harness.client),
        engineFactory: engineFactory,
        homeEntryViewProviderBuilder: probe.fetch,
      );
      addTearDown(container.dispose);
      await _pumpHomeStartupFrames(tester);

      expect(
        container
            .read(homePlayerStartupMetricsProvider)
            .shouldRenderDashboardPayloads,
        isFalse,
        reason: 'the pull under test must happen BEFORE release',
      );
      _expectHomeEntryLifecycleCounts(
        probe,
        fetches: 1,
        providerCreations: 1,
        providerCompletions: 1,
        reason: 'cold boot, before the pre-release pull',
      );

      final refreshIndicator = tester.widget<RefreshIndicator>(
        find.byType(RefreshIndicator),
      );
      await tester.runAsync(refreshIndicator.onRefresh);
      await _pumpHomeStartupFrames(tester);

      _expectHomeEntryLifecycleCounts(
        probe,
        fetches: 2,
        providerCreations: 2,
        providerCompletions: 2,
        reason: 'after ONE pre-release pull',
      );

      expect(audioCalls, 2);
      _completeReadyHomeAudio(audioCompleter);
      await _pumpHomeStartupFrames(tester);
    },
  );

  testWidgets(
    'home dashboard releases after audio resolves with no ready item',
    (tester) async {
      var homeEntryLoadCount = 0;
      final harness = await _Harness.createWithHomeAudioHandler(
        (_) => _jsonResponse(
          statusCode: 200,
          body: _simpleHomeAudioBody(const <Map<String, Object?>>[]),
        ),
      );
      final engineFactory = FakeHomeAudioEngineFactory();

      final container = await _pumpDashboard(
        tester,
        homeAudioRepository: HomeAudioRepository(harness.client),
        engineFactory: engineFactory,
        homeEntryViewProviderBuilder: (ref) async {
          homeEntryLoadCount += 1;
          return HomeEntryViewPayload(
            continueLearning: _continueLearningNone(),
            ongoingCourses: const [],
          );
        },
      );
      addTearDown(container.dispose);
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));

      final metrics = container.read(homePlayerStartupMetricsProvider);
      expect(metrics.isPlayerVisible, isFalse);
      expect(metrics.shouldRenderDashboardPayloads, isTrue);
      expect(metrics.dashboardReleaseReason, 'audio_no_ready_items');
      expect(engineFactory.createCount, 0);
      expect(homeEntryLoadCount, 1);
      expect(harness.adapter.requestsFor('/home/audio'), hasLength(1));
      expect(find.byKey(const ValueKey('home-audio-section')), findsOneWidget);
      expect(
        find.byKey(const ValueKey('home-audio-player-view')),
        findsNothing,
      );
      expect(find.text('Utforska kurser'), findsOneWidget);
    },
  );

  testWidgets('home dashboard releases after initial audio request fails', (
    tester,
  ) async {
    var homeEntryLoadCount = 0;
    final harness = await _Harness.createWithHomeAudioHandler(
      (_) => _jsonResponse(
        statusCode: 500,
        body: const {'detail': 'home audio failed'},
      ),
    );
    final engineFactory = FakeHomeAudioEngineFactory();

    final container = await _pumpDashboard(
      tester,
      homeAudioRepository: HomeAudioRepository(harness.client),
      engineFactory: engineFactory,
      homeEntryViewProviderBuilder: (ref) async {
        homeEntryLoadCount += 1;
        return HomeEntryViewPayload(
          continueLearning: _continueLearningNone(),
          ongoingCourses: const [],
        );
      },
    );
    addTearDown(container.dispose);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));

    final metrics = container.read(homePlayerStartupMetricsProvider);
    expect(metrics.isPlayerVisible, isFalse);
    expect(metrics.shouldRenderDashboardPayloads, isTrue);
    expect(metrics.dashboardReleaseReason, 'audio_error');
    expect(engineFactory.createCount, 0);
    expect(homeEntryLoadCount, 1);
    expect(harness.adapter.requestsFor('/home/audio'), hasLength(1));
    expect(find.byKey(const ValueKey('home-audio-error')), findsOneWidget);
    expect(find.text('Utforska kurser'), findsOneWidget);
  });

  testWidgets(
    'continue learning card shares the centered Home showcase frame',
    (tester) async {
      final view = tester.view;
      view.physicalSize = const Size(1200, 900);
      view.devicePixelRatio = 1.0;
      addTearDown(() {
        view.resetPhysicalSize();
        view.resetDevicePixelRatio();
      });

      final harness = await _Harness.create();
      final repository = HomeAudioRepository(harness.client);
      final engineFactory = FakeHomeAudioEngineFactory();

      final container = await _pumpDashboard(
        tester,
        homeAudioRepository: repository,
        engineFactory: engineFactory,
        courses: [
          for (var index = 1; index <= 6; index++) _showcaseCourse(index),
        ],
        continueLearning: _continueLearningAvailable(
          courseId: 'canonical-course',
          lessonId: 'canonical-lesson',
        ),
      );
      addTearDown(container.dispose);
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));

      final continueFinder = find.byKey(
        const ValueKey('home-continue-learning-card'),
      );
      expect(continueFinder, findsOneWidget);
      expect(
        find.ancestor(
          of: continueFinder,
          matching: find.byType(CoursesShowcaseSection),
        ),
        findsOneWidget,
      );

      final showcaseCard = find.ancestor(
        of: find.text('Showcase Course 1'),
        matching: find.byType(GlassCard),
      );
      expect(showcaseCard, findsOneWidget);

      final headingRect = tester.getRect(find.text('Utforska kurser'));
      final continueRect = tester.getRect(continueFinder);
      final seeAllRect = tester.getRect(find.text('Visa alla'));
      final cardFrameRect = tester.getRect(showcaseCard);

      expect(continueRect.top, greaterThan(headingRect.bottom));
      expect(seeAllRect.top, greaterThan(continueRect.bottom));
      expect(continueRect.center.dx, closeTo(cardFrameRect.center.dx, 1));
      expect(continueRect.width, lessThanOrEqualTo(430));
      expect(cardFrameRect.width, greaterThan(continueRect.width));
    },
  );

  testWidgets(
    'continue learning card remains bounded in the Home mobile frame',
    (tester) async {
      final view = tester.view;
      view.physicalSize = const Size(390, 844);
      view.devicePixelRatio = 1.0;
      addTearDown(() {
        view.resetPhysicalSize();
        view.resetDevicePixelRatio();
      });

      final harness = await _Harness.create();
      final repository = HomeAudioRepository(harness.client);
      final engineFactory = FakeHomeAudioEngineFactory();

      final container = await _pumpDashboard(
        tester,
        homeAudioRepository: repository,
        engineFactory: engineFactory,
        courses: [
          for (var index = 1; index <= 2; index++) _showcaseCourse(index),
        ],
        continueLearning: _continueLearningAvailable(
          courseId: 'canonical-mobile-course',
          lessonId: 'canonical-mobile-lesson',
        ),
      );
      addTearDown(container.dispose);
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));

      final continueRect = tester.getRect(
        find.byKey(const ValueKey('home-continue-learning-card')),
      );
      final seeAllRect = tester.getRect(find.text('Visa alla'));

      expect(continueRect.left, greaterThanOrEqualTo(0));
      expect(continueRect.right, lessThanOrEqualTo(390));
      expect(seeAllRect.top, greaterThan(continueRect.bottom));
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('continue learning available navigates from backend CTA action', (
    tester,
  ) async {
    final harness = await _Harness.create();
    final repository = HomeAudioRepository(harness.client);
    final engineFactory = FakeHomeAudioEngineFactory();

    final container = await _pumpDashboard(
      tester,
      homeAudioRepository: repository,
      engineFactory: engineFactory,
      courses: const <CourseSummary>[],
      ongoingCourses: [
        _ongoingCourse(
          courseId: 'ongoing-course',
          title: 'Ongoing Course',
          lessonId: 'ongoing-next-lesson',
        ),
      ],
      continueLearning: _continueLearningAvailable(
        courseId: 'canonical-course',
        lessonId: 'canonical-last-lesson',
      ),
    );
    addTearDown(container.dispose);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));

    expect(
      find.byKey(const ValueKey('home-continue-learning-card')),
      findsOneWidget,
    );
    expect(find.textContaining('Canonical Course'), findsOneWidget);

    await tester.tap(
      find.byKey(const ValueKey('home-continue-learning-button')),
    );
    await tester.pumpAndSettle();

    expect(find.byKey(const ValueKey('lesson-route')), findsOneWidget);
    expect(find.text('Lesson canonical-last-lesson'), findsOneWidget);
    expect(find.text('Lesson ongoing-next-lesson'), findsNothing);
  });

  testWidgets(
    'recovery-visible continue learning opens backend recovery action',
    (tester) async {
      final harness = await _Harness.create();
      final repository = HomeAudioRepository(harness.client);
      final engineFactory = FakeHomeAudioEngineFactory();

      final container = await _pumpDashboard(
        tester,
        homeAudioRepository: repository,
        engineFactory: engineFactory,
        courses: const <CourseSummary>[],
        ongoingCourses: [
          _ongoingCourse(
            courseId: 'ongoing-course',
            title: 'Ongoing Course',
            lessonId: 'ongoing-next-lesson',
          ),
        ],
        continueLearning: _continueLearningRecovery(
          courseId: 'canonical-course',
          lessonId: 'blocked-last-lesson',
          recoveryLessonId: 'recovery-safe-lesson',
        ),
      );
      addTearDown(container.dispose);
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));

      expect(
        find.byKey(const ValueKey('home-continue-learning-card')),
        findsOneWidget,
      );
      expect(find.textContaining('Canonical Course'), findsOneWidget);

      await tester.tap(
        find.byKey(const ValueKey('home-continue-learning-button')),
      );
      await tester.pumpAndSettle();

      expect(find.byKey(const ValueKey('lesson-route')), findsOneWidget);
      expect(find.text('Lesson recovery-safe-lesson'), findsOneWidget);
      expect(find.text('Lesson blocked-last-lesson'), findsNothing);
      expect(find.text('Lesson ongoing-next-lesson'), findsNothing);
    },
  );

  testWidgets(
    'returning from lesson refreshes backend continue learning projection',
    (tester) async {
      final harness = await _Harness.create();
      final repository = HomeAudioRepository(harness.client);
      final engineFactory = FakeHomeAudioEngineFactory();
      late GoRouter router;
      var fetchCount = 0;
      var backendContinueLearning = _continueLearningAvailable(
        courseId: 'canonical-course',
        lessonId: 'canonical-first-opened-lesson',
      );

      final container = await _pumpDashboard(
        tester,
        homeAudioRepository: repository,
        engineFactory: engineFactory,
        ongoingCourses: [
          _ongoingCourse(
            courseId: 'ongoing-stale-course',
            title: 'Ongoing Stale Course',
            lessonId: 'ongoing-first-lesson',
          ),
        ],
        homeEntryViewProviderBuilder: (ref) async {
          fetchCount += 1;
          return HomeEntryViewPayload(
            continueLearning: backendContinueLearning,
            ongoingCourses: [
              _ongoingCourse(
                courseId: 'ongoing-stale-course',
                title: 'Ongoing Stale Course',
                lessonId: 'ongoing-first-lesson',
              ),
            ],
          );
        },
        onRouterCreated: (value) {
          router = value;
        },
      );
      addTearDown(container.dispose);
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));

      expect(fetchCount, 1);

      await tester.tap(
        find.byKey(const ValueKey('home-continue-learning-button')),
      );
      await tester.pumpAndSettle();

      expect(find.byKey(const ValueKey('lesson-route')), findsOneWidget);
      expect(find.text('Lesson canonical-first-opened-lesson'), findsOneWidget);

      backendContinueLearning = _continueLearningAvailable(
        courseId: 'canonical-course',
        lessonId: 'canonical-last-opened-lesson',
      );
      router.pop();
      await tester.pumpAndSettle();

      expect(fetchCount, greaterThanOrEqualTo(2));

      await tester.tap(
        find.byKey(const ValueKey('home-continue-learning-button')),
      );
      await tester.pumpAndSettle();

      expect(find.text('Lesson canonical-last-opened-lesson'), findsOneWidget);
      expect(find.text('Lesson canonical-first-opened-lesson'), findsNothing);
      expect(find.text('Lesson ongoing-first-lesson'), findsNothing);
    },
  );

  testWidgets(
    'continue learning none does not infer an ongoing-course lesson',
    (tester) async {
      final harness = await _Harness.create();
      final repository = HomeAudioRepository(harness.client);
      final engineFactory = FakeHomeAudioEngineFactory();

      final container = await _pumpDashboard(
        tester,
        homeAudioRepository: repository,
        engineFactory: engineFactory,
        ongoingCourses: [
          _ongoingCourse(
            courseId: 'ongoing-none-course',
            title: 'Ongoing None Course',
            lessonId: 'ongoing-none-next',
          ),
        ],
        continueLearning: _continueLearningNone(),
      );
      addTearDown(container.dispose);
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));

      expect(
        find.byKey(const ValueKey('home-continue-learning-card')),
        findsNothing,
      );
      expect(
        find.byKey(const ValueKey('home-ongoing-courses-strip')),
        findsNothing,
      );
      expect(find.byKey(const ValueKey('lesson-route')), findsNothing);
    },
  );

  testWidgets('An empty learning history renders the server start action', (
    tester,
  ) async {
    final harness = await _Harness.create();
    final repository = HomeAudioRepository(harness.client);
    final engineFactory = FakeHomeAudioEngineFactory();

    final container = await _pumpDashboard(
      tester,
      homeAudioRepository: repository,
      engineFactory: engineFactory,
      ongoingCourses: [
        _ongoingCourse(
          courseId: 'ongoing-start-course',
          title: 'Ongoing Start Course',
          lessonId: 'ongoing-start-next',
        ),
      ],
      continueLearning: _continueLearningNoneStart(
        lessonId: 'backend-start-lesson',
      ),
    );
    addTearDown(container.dispose);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));

    expect(
      find.byKey(const ValueKey('home-continue-learning-card')),
      findsOneWidget,
    );
    expect(find.text('Börja →'), findsOneWidget);

    await tester.tap(
      find.byKey(const ValueKey('home-continue-learning-button')),
    );
    await tester.pumpAndSettle();

    expect(find.byKey(const ValueKey('lesson-route')), findsOneWidget);
    expect(find.text('Lesson backend-start-lesson'), findsOneWidget);
    expect(find.text('Lesson ongoing-start-next'), findsNothing);
  });

  testWidgets(
    'continue learning unavailable does not infer an ongoing lesson',
    (tester) async {
      final harness = await _Harness.create();
      final repository = HomeAudioRepository(harness.client);
      final engineFactory = FakeHomeAudioEngineFactory();

      final container = await _pumpDashboard(
        tester,
        homeAudioRepository: repository,
        engineFactory: engineFactory,
        ongoingCourses: [
          _ongoingCourse(
            courseId: 'ongoing-unavailable-course',
            title: 'Ongoing Unavailable Course',
            lessonId: 'ongoing-unavailable-next',
          ),
        ],
        continueLearning: _continueLearningUnavailable(),
      );
      addTearDown(container.dispose);
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));

      expect(
        find.byKey(const ValueKey('home-continue-learning-card')),
        findsNothing,
      );
      expect(
        find.byKey(const ValueKey('home-ongoing-courses-strip')),
        findsNothing,
      );
      expect(find.byKey(const ValueKey('lesson-route')), findsNothing);
    },
  );

  testWidgets('continue learning missing action renders orientation only', (
    tester,
  ) async {
    final harness = await _Harness.create();
    final repository = HomeAudioRepository(harness.client);
    final engineFactory = FakeHomeAudioEngineFactory();

    final container = await _pumpDashboard(
      tester,
      homeAudioRepository: repository,
      engineFactory: engineFactory,
      continueLearning: _continueLearningAvailable(
        courseId: 'canonical-missing-action-course',
        lessonId: 'canonical-missing-action-lesson',
        includeAction: false,
      ),
    );
    addTearDown(container.dispose);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));

    expect(
      find.byKey(const ValueKey('home-continue-learning-card')),
      findsOneWidget,
    );

    await tester.tap(
      find.byKey(const ValueKey('home-continue-learning-button')),
    );
    await tester.pumpAndSettle();

    expect(find.byKey(const ValueKey('lesson-route')), findsNothing);
  });

  testWidgets('ongoing course strip keeps its existing CTA behavior', (
    tester,
  ) async {
    String? openedLessonId;

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: OngoingCoursesStrip(
            courses: [
              _ongoingCourse(
                courseId: 'ongoing-behavior-course',
                title: 'Ongoing Behavior Course',
                lessonId: 'ongoing-behavior-lesson',
              ),
            ],
            onOpenLesson: (lessonId) {
              openedLessonId = lessonId;
            },
          ),
        ),
      ),
    );

    await tester.tap(
      find.byKey(const ValueKey('home-ongoing-course-ongoing-behavior-course')),
    );

    expect(openedLessonId, 'ongoing-behavior-lesson');
  });

  test(
    'continue learning Home frontend does not introduce frontend authority',
    () {
      final source = [
        File(
          'lib/features/home/application/home_entry_view_provider.dart',
        ).readAsStringSync(),
        File(
          'lib/features/home/presentation/home_dashboard_page.dart',
        ).readAsStringSync(),
        File(
          'lib/features/home/widgets/continue_learning_card.dart',
        ).readAsStringSync(),
      ].join('\n');

      for (final forbidden in [
        'localStorage',
        'SharedPreferences',
        'routeHistory',
        'RouteHistory',
        'current_unlock_position',
        'lesson.position',
        'lesson_completions',
        'provider cache',
      ]) {
        expect(source, isNot(contains(forbidden)));
      }
    },
  );

  testWidgets('home course area uses explicit scroll owners by axis', (
    tester,
  ) async {
    final view = tester.view;
    view.physicalSize = const Size(1200, 900);
    view.devicePixelRatio = 1.0;
    addTearDown(() {
      view.resetPhysicalSize();
      view.resetDevicePixelRatio();
    });

    final harness = await _Harness.create();
    final repository = HomeAudioRepository(harness.client);
    final engineFactory = FakeHomeAudioEngineFactory();

    final container = await _pumpDashboard(
      tester,
      homeAudioRepository: repository,
      engineFactory: engineFactory,
      courses: [
        for (var index = 1; index <= 7; index++) _showcaseCourse(index),
      ],
    );
    addTearDown(container.dispose);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));

    final vertical = tester.widget<CustomScrollView>(
      find.byKey(
        const PageStorageKey<String>('home-dashboard-vertical-scroll'),
      ),
    );
    expect(vertical.primary, isFalse);
    expect(vertical.scrollDirection, Axis.vertical);
    expect(vertical.physics, isA<AlwaysScrollableScrollPhysics>());

    final horizontal = tester.widget<SingleChildScrollView>(
      find.byKey(const ValueKey('courses-showcase-horizontal-pages')),
    );
    expect(horizontal.primary, isFalse);
    expect(horizontal.scrollDirection, Axis.horizontal);
    expect(horizontal.physics, isA<ClampingScrollPhysics>());
    expect(find.byKey(const ValueKey('home-audio-logo')), findsOneWidget);
  });

  testWidgets('typed discovery refresh keeps loaded Home discovery sections', (
    tester,
  ) async {
    final harness = await _Harness.create();
    final repository = HomeAudioRepository(harness.client);
    final engineFactory = FakeHomeAudioEngineFactory();
    final refreshCompleter = Completer<DiscoveryFeed>();
    var discoveryLoadCount = 0;

    final container = await _pumpDashboard(
      tester,
      homeAudioRepository: repository,
      engineFactory: engineFactory,
      discoveryFeedProviderBuilder: (ref) {
        discoveryLoadCount += 1;
        if (discoveryLoadCount == 1) {
          return Future.value(
            discoveryFeedForCourses(DiscoveryFeedSurface.home, [
              _showcaseCourse(1),
            ]),
          );
        }
        return refreshCompleter.future;
      },
    );
    addTearDown(container.dispose);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));

    expect(find.text('Showcase Course 1'), findsOneWidget);

    final refreshFuture = container.refresh(
      discoveryFeedProvider(DiscoveryFeedSurface.home).future,
    );
    await tester.pump();

    expect(find.text('Showcase Course 1'), findsOneWidget);
    expect(find.byType(CircularProgressIndicator), findsNothing);

    refreshCompleter.complete(
      discoveryFeedForCourses(DiscoveryFeedSurface.home, [_showcaseCourse(2)]),
    );
    await tester.runAsync(() => refreshFuture);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));

    expect(find.text('Showcase Course 1'), findsNothing);
    expect(find.text('Showcase Course 2'), findsOneWidget);
  });

  testWidgets('Home Discovery renders global feed with stored teacher token', (
    tester,
  ) async {
    final harness = await _Harness.create();
    final repository = HomeAudioRepository(harness.client);
    final engineFactory = FakeHomeAudioEngineFactory();

    final container = await _pumpDashboard(
      tester,
      homeAudioRepository: repository,
      engineFactory: engineFactory,
      authState: AuthState(
        profile: _testProfile,
        entryState: const EntryState(
          canEnterApp: true,
          onboardingState: EntryOnboardingState.completed,
          onboardingCompleted: true,
          membershipActive: false,
          needsOnboarding: false,
          needsPayment: false,
          role: 'teacher',
        ),
        hasStoredToken: true,
      ),
      discoveryFeedProviderBuilder: (ref) async => discoveryFeedForCourses(
        DiscoveryFeedSurface.home,
        [_showcaseCourse(1)],
      ),
    );
    addTearDown(container.dispose);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));

    expect(find.text('Showcase Course 1'), findsOneWidget);
    expect(find.text('Inga kurser ännu.'), findsNothing);
  });

  testWidgets('free learner iOS Home hides special offer package cards', (
    tester,
  ) async {
    final harness = await _Harness.create();
    final repository = HomeAudioRepository(harness.client);
    final engineFactory = FakeHomeAudioEngineFactory();

    final container = await _pumpDashboard(
      tester,
      homeAudioRepository: repository,
      engineFactory: engineFactory,
      appConfig: const AppConfig(
        apiBaseUrl: 'https://api.test',
        subscriptionsEnabled: false,
        releasePosture: 'free_learner',
        iosRuntime: true,
      ),
      discoveryFeedProviderBuilder: (ref) async =>
          discoveryFeedForItems(DiscoveryFeedSurface.home, [
            discoveryCourseItem(
              DiscoveryFeedSurface.home,
              _showcaseCourse(1),
              position: 0,
            ),
            discoverySpecialOfferItem(
              DiscoveryFeedSurface.home,
              id: 'vit-magi',
              productTitle: 'Vit Magi',
              formattedPrice: '2500 kr',
              position: 1,
            ),
          ]),
    );
    addTearDown(container.dispose);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));

    expect(find.text('Showcase Course 1'), findsOneWidget);
    expect(
      find.byKey(const ValueKey<String>('special-offer-card:vit-magi')),
      findsNothing,
    );
    expect(find.text('Vit Magi'), findsNothing);
    expect(find.text('2500 kr'), findsNothing);
    expect(find.text('Visa erbjudandet'), findsNothing);
  });

  testWidgets('home player track list scrolls within a constrained area', (
    tester,
  ) async {
    final items = List<Map<String, Object?>>.generate(18, (index) {
      return _simpleHomeAudioItem(
        title: 'Track ${index + 1}',
        mediaId: 'media-${index + 1}',
        resolvedUrl: 'https://cdn.test/audio/track-${index + 1}.mp3',
        createdAt: '2026-04-22T10:${index.toString().padLeft(2, '0')}:00Z',
      );
    });
    final harness = await _Harness.createWithHomeAudioHandler(
      (_) => _jsonResponse(statusCode: 200, body: _simpleHomeAudioBody(items)),
    );
    final repository = HomeAudioRepository(harness.client);
    final engineFactory = FakeHomeAudioEngineFactory();

    final container = await _pumpDashboard(
      tester,
      homeAudioRepository: repository,
      engineFactory: engineFactory,
    );
    addTearDown(container.dispose);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));

    await tester.tap(find.byKey(const ValueKey('home-audio-logo')));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 250));

    final listFinder = find.byKey(const ValueKey('home-audio-track-list'));
    final scrollFinder = find.byKey(
      const ValueKey('home-audio-track-list-scroll'),
    );
    expect(listFinder, findsOneWidget);
    expect(scrollFinder, findsOneWidget);
    expect(tester.getRect(listFinder).height, lessThanOrEqualTo(250));
    expect(
      find.descendant(of: listFinder, matching: find.byType(Scrollable)),
      findsOneWidget,
    );

    await tester.dragUntilVisible(
      find.byKey(const ValueKey('home-audio-track-17')),
      scrollFinder,
      const Offset(0, -120),
      maxIteration: 12,
    );

    expect(find.byKey(const ValueKey('home-audio-track-17')), findsOneWidget);
  });

  testWidgets('home dashboard does not load or render notification surface', (
    tester,
  ) async {
    var notificationsLoadCount = 0;
    final harness = await _Harness.create();
    final repository = HomeAudioRepository(harness.client);
    final engineFactory = FakeHomeAudioEngineFactory();

    final container = await _pumpDashboard(
      tester,
      homeAudioRepository: repository,
      engineFactory: engineFactory,
      notificationsProviderBuilder: (ref) async {
        notificationsLoadCount += 1;
        return const NotificationsReadModel(
          showNotificationsBar: true,
          notifications: [
            NotificationHeaderItem(
              id: 'notification-1',
              title: 'Backend title',
              subtitle: 'Backend subtitle',
              ctaLabel: 'Backend CTA',
              ctaUrl: '/lesson/backend-lesson',
            ),
          ],
        );
      },
    );
    addTearDown(container.dispose);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));

    expect(notificationsLoadCount, 0);
    expect(
      find.byKey(const ValueKey('notifications-header-strip')),
      findsNothing,
    );
    expect(
      find.byKey(const ValueKey('home-notifications-layer')),
      findsNothing,
    );
    expect(find.text('Backend title'), findsNothing);
    expect(find.text('Backend subtitle'), findsNothing);
    expect(find.text('Backend CTA'), findsNothing);
    expect(find.byKey(const ValueKey('lesson-route')), findsNothing);
    expect(find.text('Utforska kurser'), findsOneWidget);
  });

  for (final width in <double>[390, 768, 1200]) {
    testWidgets(
      'home notification surface remains retired at ${width.toInt()} width',
      (tester) async {
        final view = tester.view;
        view.physicalSize = Size(width, width == 1200 ? 800 : 844);
        view.devicePixelRatio = 1.0;
        addTearDown(() {
          view.resetPhysicalSize();
          view.resetDevicePixelRatio();
        });

        final harness = await _Harness.create();
        final container = await _pumpDashboard(
          tester,
          homeAudioRepository: HomeAudioRepository(harness.client),
          engineFactory: FakeHomeAudioEngineFactory(),
          entryState: _entryState(role: width == 390 ? 'admin' : 'student'),
          notificationsReadModel: NotificationsReadModel(
            showNotificationsBar: true,
            notifications: [
              NotificationHeaderItem(
                id: 'notification-${width.toInt()}',
                title: 'Backend notification ${width.toInt()}',
                subtitle: 'Backend subtitle',
                ctaLabel: 'Backend CTA',
                ctaUrl: '/lesson/backend-lesson',
              ),
            ],
          ),
        );
        addTearDown(container.dispose);
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 300));

        expect(
          find.byKey(const ValueKey('notifications-header-strip')),
          findsNothing,
        );
        expect(
          find.byKey(const ValueKey('home-notifications-layer')),
          findsNothing,
        );
        expect(
          find.text('Backend notification ${width.toInt()}'),
          findsNothing,
        );
        expect(find.text('Backend CTA'), findsNothing);
        expect(find.text('Utforska kurser'), findsOneWidget);
        expect(tester.takeException(), isNull);
      },
    );
  }

  testWidgets(
    'provider refresh stages a new candidate while the dashboard keeps rendering the frozen session list',
    (tester) async {
      var homeAudioStatus = 200;
      var homeAudioBody = _simpleHomeAudioBody([
        _simpleHomeAudioItem(
          title: 'Active One',
          mediaId: 'media-1',
          resolvedUrl: 'https://cdn.test/audio/active-one.mp3',
          createdAt: '2026-04-22T11:00:00Z',
        ),
        _simpleHomeAudioItem(
          title: 'Active Two',
          mediaId: 'media-2',
          resolvedUrl: 'https://cdn.test/audio/active-two.mp3',
          createdAt: '2026-04-22T10:00:00Z',
        ),
      ]);

      final harness = await _Harness.createWithHomeAudioHandler(
        (_) => _jsonResponse(statusCode: homeAudioStatus, body: homeAudioBody),
      );
      final repository = HomeAudioRepository(harness.client);
      final engineFactory = FakeHomeAudioEngineFactory();

      final container = await _pumpDashboard(
        tester,
        homeAudioRepository: repository,
        engineFactory: engineFactory,
      );
      addTearDown(container.dispose);
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));

      await tester.tap(find.byKey(const ValueKey('home-player-play-button')));
      await tester.pump();

      await tester.tap(
        find.byKey(const ValueKey('home-audio-track-list-toggle')),
      );
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 250));

      expect(find.text('Active One'), findsOneWidget);
      expect(find.text('Active Two'), findsOneWidget);

      homeAudioBody = _simpleHomeAudioBody([
        _simpleHomeAudioItem(
          title: 'Refresh Lead',
          mediaId: 'media-9',
          resolvedUrl: 'https://cdn.test/audio/refresh-lead.mp3',
          createdAt: '2026-04-22T12:00:00Z',
        ),
        _simpleHomeAudioItem(
          title: 'Refresh Tail',
          mediaId: 'media-10',
          resolvedUrl: 'https://cdn.test/audio/refresh-tail.mp3',
          createdAt: '2026-04-22T11:30:00Z',
        ),
      ]);

      await tester.runAsync(
        () => container.read(homeAudioProvider.notifier).refresh(),
      );
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));

      final state = container.read(homeAudioSessionControllerProvider);
      expect(state.isPlaying, isTrue);
      expect(state.currentIndex, 0);
      expect(
        state.queue.map((entry) => entry.title),
        orderedEquals(['Active One', 'Active Two']),
      );
      expect(state.hasStagedSnapshot, isTrue);
      expect(
        state.stagedQueue.map((entry) => entry.title),
        orderedEquals(['Refresh Lead', 'Refresh Tail']),
      );
      expect(find.text('Active One'), findsOneWidget);
      expect(find.text('Active Two'), findsOneWidget);
      expect(find.text('Refresh Lead'), findsNothing);
      expect(find.text('Refresh Tail'), findsNothing);
      expect(engineFactory.createCount, 1);
      expect(
        engineFactory.single.loadedUrls,
        orderedEquals(['https://cdn.test/audio/active-one.mp3']),
      );
    },
  );

  testWidgets(
    'provider refresh failure during an active session does not interrupt the dashboard player',
    (tester) async {
      var homeAudioStatus = 200;
      var homeAudioBody = _simpleHomeAudioBody([
        _simpleHomeAudioItem(
          title: 'Stable One',
          mediaId: 'media-1',
          resolvedUrl: 'https://cdn.test/audio/stable-one.mp3',
          createdAt: '2026-04-22T11:00:00Z',
        ),
        _simpleHomeAudioItem(
          title: 'Stable Two',
          mediaId: 'media-2',
          resolvedUrl: 'https://cdn.test/audio/stable-two.mp3',
          createdAt: '2026-04-22T10:00:00Z',
        ),
      ]);

      final harness = await _Harness.createWithHomeAudioHandler(
        (_) => _jsonResponse(statusCode: homeAudioStatus, body: homeAudioBody),
      );
      final repository = HomeAudioRepository(harness.client);
      final engineFactory = FakeHomeAudioEngineFactory();

      final container = await _pumpDashboard(
        tester,
        homeAudioRepository: repository,
        engineFactory: engineFactory,
      );
      addTearDown(container.dispose);
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));

      await tester.tap(find.byKey(const ValueKey('home-player-play-button')));
      await tester.pump();

      homeAudioStatus = 500;
      homeAudioBody = {'detail': 'refresh failed'};

      await tester.runAsync(
        () => container.read(homeAudioProvider.notifier).refresh(),
      );
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 300));

      final state = container.read(homeAudioSessionControllerProvider);
      expect(container.read(homeAudioProvider).hasError, isTrue);
      expect(state.isPlaying, isTrue);
      expect(state.currentIndex, 0);
      expect(
        state.queue.map((entry) => entry.title),
        orderedEquals(['Stable One', 'Stable Two']),
      );
      expect(find.byType(InlineAudioPlayerView), findsOneWidget);
      expect(find.byKey(const ValueKey('home-audio-error')), findsNothing);
      expect(engineFactory.createCount, 1);
      expect(
        engineFactory.single.loadedUrls,
        orderedEquals(['https://cdn.test/audio/stable-one.mp3']),
      );
    },
  );

  group('entry-view refresh governance', () {
    testWidgets('D4a · resume during an in-flight refresh starts nothing', (
      tester,
    ) async {
      final probe = _GatedHomeEntryViewProbe();
      final clock = _TestClock(DateTime.utc(2026, 8, 25, 12));
      late GoRouter router;
      final container = await _pumpDashboardForRefreshGovernance(
        tester,
        probe: probe,
        clock: clock,
        onRouterCreated: (value) => router = value,
      );
      addTearDown(container.dispose);

      probe.completeNext();
      await _pumpHomeStartupFrames(tester);
      expect(probe.fetchCount, 1, reason: 'the cold fetch settled');

      clock.advance(const Duration(minutes: 5));
      _leaveAndReturnHome(router);
      await tester.pump();
      expect(probe.fetchCount, 2, reason: 'a refresh is now in flight');

      final inFlightCount = probe.fetchCount;
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
      await tester.pump();
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await tester.pump();

      expect(
        probe.fetchCount,
        inFlightCount,
        reason: 'a resume must not orphan and restart an in-flight refresh',
      );

      probe.completeNext();
      await _pumpHomeStartupFrames(tester);
    });

    testWidgets(
      'D4b · resume with data younger than the floor starts nothing',
      (tester) async {
        final probe = _GatedHomeEntryViewProbe();
        final clock = _TestClock(DateTime.utc(2026, 8, 25, 12));
        final container = await _pumpDashboardForRefreshGovernance(
          tester,
          probe: probe,
          clock: clock,
        );
        addTearDown(container.dispose);

        probe.completeNext();
        await _pumpHomeStartupFrames(tester);
        expect(probe.fetchCount, 1);

        clock.advance(const Duration(seconds: 29));
        tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
        await tester.pump();
        tester.binding.handleAppLifecycleStateChanged(
          AppLifecycleState.resumed,
        );
        await _pumpHomeStartupFrames(tester);

        expect(
          probe.fetchCount,
          1,
          reason: 'inside the 30 s focus floor a resume must not refetch',
        );
      },
    );

    testWidgets('D4c · resume with data older than the floor fetches once', (
      tester,
    ) async {
      final probe = _GatedHomeEntryViewProbe();
      final clock = _TestClock(DateTime.utc(2026, 8, 25, 12));
      final container = await _pumpDashboardForRefreshGovernance(
        tester,
        probe: probe,
        clock: clock,
      );
      addTearDown(container.dispose);

      probe.completeNext();
      await _pumpHomeStartupFrames(tester);
      expect(probe.fetchCount, 1);

      clock.advance(const Duration(seconds: 31));
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
      await tester.pump();
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await tester.pump();

      expect(
        probe.fetchCount,
        2,
        reason: 'past the floor a resume refetches exactly once',
      );

      probe.completeNext();
      await _pumpHomeStartupFrames(tester);
      expect(probe.fetchCount, 2, reason: 'exactly one, not a loop');
    });

    testWidgets('D4d · Home arrival during an in-flight refresh starts nothing', (
      tester,
    ) async {
      final probe = _GatedHomeEntryViewProbe();
      final clock = _TestClock(DateTime.utc(2026, 8, 25, 12));
      late GoRouter router;
      final container = await _pumpDashboardForRefreshGovernance(
        tester,
        probe: probe,
        clock: clock,
        onRouterCreated: (value) => router = value,
      );
      addTearDown(container.dispose);

      probe.completeNext();
      await _pumpHomeStartupFrames(tester);
      expect(probe.fetchCount, 1);

      _leaveAndReturnHome(router);
      await tester.pump();
      expect(probe.fetchCount, 2, reason: 'a refresh is now in flight');

      _leaveAndReturnHome(router);
      await tester.pump();

      expect(
        probe.fetchCount,
        2,
        reason: 'route arrival must not restart an in-flight refresh either',
      );

      probe.completeNext();
      await _pumpHomeStartupFrames(tester);
    });

    testWidgets(
      'D5 · one entry-view per pull, and a focus right after it adds none',
      (tester) async {
        final probe = _GatedHomeEntryViewProbe();
        final clock = _TestClock(DateTime.utc(2026, 8, 25, 12));
        final container = await _pumpDashboardForRefreshGovernance(
          tester,
          probe: probe,
          clock: clock,
        );
        addTearDown(container.dispose);

        probe.completeNext();
        await _pumpHomeStartupFrames(tester);
        expect(probe.fetchCount, 1);

        final refreshIndicator = tester.widget<RefreshIndicator>(
          find.byType(RefreshIndicator),
        );
        final pull = refreshIndicator.onRefresh();
        await tester.pump();

        expect(
          probe.fetchCount,
          2,
          reason: 'exactly one /home/entry-view for the pull itself',
        );

        tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
        await tester.pump();
        tester.binding.handleAppLifecycleStateChanged(
          AppLifecycleState.resumed,
        );
        await tester.pump();

        expect(
          probe.fetchCount,
          2,
          reason: 'a focus during the pull must not add a request',
        );

        probe.completeNext();
        await _pumpHomeStartupFrames(tester);
        await tester.runAsync(() => pull);
      },
    );

    testWidgets('D4e · Home arrival after settle still invalidates, no floor', (
      tester,
    ) async {
      final probe = _GatedHomeEntryViewProbe();
      final clock = _TestClock(DateTime.utc(2026, 8, 25, 12));
      late GoRouter router;
      final container = await _pumpDashboardForRefreshGovernance(
        tester,
        probe: probe,
        clock: clock,
        onRouterCreated: (value) => router = value,
      );
      addTearDown(container.dispose);

      probe.completeNext();
      await _pumpHomeStartupFrames(tester);
      expect(probe.fetchCount, 1);

      _leaveAndReturnHome(router);
      await tester.pump();

      expect(
        probe.fetchCount,
        2,
        reason: 'route arrival after settle invalidates exactly as before',
      );

      probe.completeNext();
      await _pumpHomeStartupFrames(tester);
    });
  });

  group('home player queue resilience', () {
    testWidgets(
      'B5a · a payload with nothing playable renders a message and a retry',
      (tester) async {
        var audioCalls = 0;
        final harness = await _Harness.createWithHomeAudioHandler((_) {
          audioCalls += 1;
          return _jsonResponse(
            statusCode: 200,
            body: _simpleHomeAudioBody([
              _unsignedHomeAudioItem(
                title: 'Unsigned One',
                mediaId: 'media-unsigned-one',
                createdAt: '2026-04-22T10:00:00Z',
              ),
            ]),
          );
        });
        final engineFactory = FakeHomeAudioEngineFactory();

        final container = await _pumpDashboard(
          tester,
          homeAudioRepository: HomeAudioRepository(harness.client),
          engineFactory: engineFactory,
        );
        addTearDown(container.dispose);
        await _pumpHomeStartupFrames(tester);

        expect(container.read(homeAudioProvider).valueOrNull, isNotNull);
        expect(
          container.read(homeAudioSessionControllerProvider).queue,
          isEmpty,
        );
        expect(
          find.byKey(const ValueKey('home-audio-empty-surface')),
          findsOneWidget,
        );
        expect(
          find.text('Hemspelaren har inget att spela just nu'),
          findsOneWidget,
        );
        expect(
          find.byKey(const ValueKey('home-audio-player-view')),
          findsNothing,
        );

        final callsBeforeTap = audioCalls;
        await tester.tap(
          find.byKey(const ValueKey('home-audio-empty-retry-button')),
        );
        await _pumpHomeStartupFrames(tester);

        expect(
          audioCalls,
          greaterThan(callsBeforeTap),
          reason: 'the retry affordance must actually refetch /home/audio',
        );
      },
    );

    testWidgets(
      'B5b · the empty-snapshot self-heal runs at most once per mount',
      (tester) async {
        var audioCalls = 0;
        final harness = await _Harness.createWithHomeAudioHandler((_) {
          audioCalls += 1;
          if (audioCalls == 1) {
            return _jsonResponse(
              statusCode: 200,
              body: _simpleHomeAudioBody([
                _unsignedHomeAudioItem(
                  title: 'Unsigned One',
                  mediaId: 'media-unsigned-one',
                  createdAt: '2026-04-22T10:00:00Z',
                ),
              ]),
            );
          }
          return _jsonResponse(
            statusCode: 200,
            body: _simpleHomeAudioBody([
              _simpleHomeAudioItem(
                title: 'Healed One',
                mediaId: 'media-healed-one',
                resolvedUrl: 'https://cdn.test/audio/healed-one.mp3',
                createdAt: '2026-04-22T10:00:00Z',
              ),
            ]),
          );
        });
        final engineFactory = FakeHomeAudioEngineFactory();

        final container = await _pumpDashboard(
          tester,
          homeAudioRepository: HomeAudioRepository(harness.client),
          engineFactory: engineFactory,
        );
        addTearDown(container.dispose);
        await _pumpHomeStartupFrames(tester);
        await _pumpHomeStartupFrames(tester);

        expect(
          audioCalls,
          2,
          reason: 'exactly one self-heal refetch on top of the boot fetch',
        );
        expect(
          container.read(homeAudioSessionControllerProvider).queue,
          hasLength(1),
        );
        expect(
          find.byKey(const ValueKey('home-audio-player-view')),
          findsOneWidget,
        );

        await _pumpHomeStartupFrames(tester);
        expect(audioCalls, 2);
      },
    );

    testWidgets('B5b · no self-heal when the boot payload is healthy', (
      tester,
    ) async {
      var audioCalls = 0;
      final harness = await _Harness.createWithHomeAudioHandler((_) {
        audioCalls += 1;
        return _jsonResponse(
          statusCode: 200,
          body: _simpleHomeAudioBody([
            _simpleHomeAudioItem(
              title: 'Healthy One',
              mediaId: 'media-healthy-one',
              resolvedUrl: 'https://cdn.test/audio/healthy-one.mp3',
              createdAt: '2026-04-22T10:00:00Z',
            ),
          ]),
        );
      });
      final engineFactory = FakeHomeAudioEngineFactory();

      final container = await _pumpDashboard(
        tester,
        homeAudioRepository: HomeAudioRepository(harness.client),
        engineFactory: engineFactory,
      );
      addTearDown(container.dispose);
      await _pumpHomeStartupFrames(tester);
      await _pumpHomeStartupFrames(tester);

      expect(audioCalls, 1);
      expect(
        find.byKey(const ValueKey('home-audio-empty-surface')),
        findsNothing,
      );
    });

    testWidgets(
      'B5c · a playback error shows text plus retry, and recovers once per epoch',
      (tester) async {
        var audioCalls = 0;
        final harness = await _Harness.createWithHomeAudioHandler((_) {
          audioCalls += 1;
          return _jsonResponse(
            statusCode: 200,
            body: _simpleHomeAudioBody([
              _simpleHomeAudioItem(
                title: 'Aged One',
                mediaId: 'media-aged-one',
                resolvedUrl: 'https://cdn.test/audio/aged-one.mp3',
                createdAt: '2026-04-22T10:00:00Z',
              ),
            ]),
          );
        });
        final engineFactory = FakeHomeAudioEngineFactory();

        final container = await _pumpDashboard(
          tester,
          homeAudioRepository: HomeAudioRepository(harness.client),
          engineFactory: engineFactory,
        );
        addTearDown(container.dispose);
        await _pumpHomeStartupFrames(tester);

        expect(
          find.byKey(const ValueKey('home-audio-player-view')),
          findsOneWidget,
        );
        final callsBeforeError = audioCalls;

        engineFactory.single.emitError('MEDIA_ERR_SRC_NOT_SUPPORTED');
        await _pumpHomeStartupFrames(tester);

        expect(find.byKey(const ValueKey('home-player-error')), findsOneWidget);
        expect(find.text('Kunde inte spela upp'), findsOneWidget);
        expect(
          find.byKey(const ValueKey('home-player-error-retry-button')),
          findsOneWidget,
        );

        expect(
          audioCalls,
          callsBeforeError + 1,
          reason: 'one silent refetch on the first error of an epoch',
        );

        engineFactory.single.emitError('MEDIA_ERR_SRC_NOT_SUPPORTED');
        await _pumpHomeStartupFrames(tester);
        expect(
          audioCalls,
          callsBeforeError + 1,
          reason:
              'the epoch budget is spent; the second error must not refetch',
        );
      },
    );

    testWidgets(
      'After a playback error background recovery replaces the queue and prepares a fresh URL',
      (tester) async {
        var audioCalls = 0;
        final harness = await _Harness.createWithHomeAudioHandler((_) {
          audioCalls += 1;
          return _jsonResponse(
            statusCode: 200,
            body: _simpleHomeAudioBody([
              _simpleHomeAudioItem(
                title: 'Signerat spår',
                mediaId: 'media-resign-one',
                resolvedUrl: audioCalls == 1
                    ? 'https://cdn.test/audio/stale-signature.mp3'
                    : 'https://cdn.test/audio/fresh-signature.mp3',
                createdAt: '2026-04-22T10:00:00Z',
              ),
            ]),
          );
        });
        final engineFactory = FakeHomeAudioEngineFactory();

        final container = await _pumpDashboard(
          tester,
          homeAudioRepository: HomeAudioRepository(harness.client),
          engineFactory: engineFactory,
        );
        addTearDown(container.dispose);
        await _pumpHomeStartupFrames(tester);

        final sessionNotifier = container.read(
          homeAudioSessionControllerProvider.notifier,
        );
        await sessionNotifier.play();
        expect(
          container.read(homeAudioSessionControllerProvider).playbackWanted,
          isTrue,
        );

        engineFactory.single.emitError('MEDIA_ERR_SRC_NOT_SUPPORTED');
        await _pumpHomeStartupFrames(tester);
        await _pumpHomeStartupFrames(tester);

        final session = container.read(homeAudioSessionControllerProvider);
        expect(
          session.queue.single.resolvedUrl,
          'https://cdn.test/audio/fresh-signature.mp3',
          reason: 'Recovery must replace the queue to prevent a retry from playing the stale URL',
        );
        expect(session.stagedQueue, isEmpty);
        expect(session.hasStagedSnapshot, isFalse);
        expect(session.errorMessage, isNull);
        expect(session.playbackWanted, isFalse, reason: 'A gesture is required');
        expect(session.isPlaying, isFalse, reason: 'Playback must not resume automatically');
        expect(
          engineFactory.single.loadedUrls.last,
          'https://cdn.test/audio/fresh-signature.mp3',
        );
        expect(
          find.byKey(const ValueKey('home-audio-player-view')),
          findsOneWidget,
          reason: 'The player must be ready with an enabled play button',
        );

        final playCallsBefore = engineFactory.single.playCalls;
        await sessionNotifier.play();
        expect(engineFactory.single.playCalls, playCallsBefore + 1);
      },
    );

    testWidgets(
      'Policy recovery restores the queue after the shell misses a disposal event',
      (tester) async {
        final harness = await _Harness.createWithHomeAudioHandler(
          (_) => _jsonResponse(
            statusCode: 200,
            body: _simpleHomeAudioBody([
              _simpleHomeAudioItem(
                title: 'Beständigt spår',
                mediaId: 'media-r4-one',
                resolvedUrl: 'https://cdn.test/audio/r4-one.mp3',
                createdAt: '2026-04-22T10:00:00Z',
              ),
            ]),
          ),
        );
        final engineFactory = FakeHomeAudioEngineFactory();

        final container = await _pumpDashboard(
          tester,
          homeAudioRepository: HomeAudioRepository(harness.client),
          engineFactory: engineFactory,
        );
        addTearDown(container.dispose);
        await _pumpHomeStartupFrames(tester);
        expect(
          container.read(homeAudioSessionControllerProvider).queue,
          hasLength(1),
        );

        final runtimeController = container.read(
          ambientMediaRuntimeControllerProvider.notifier,
        );
        final routePolicyBefore = container
            .read(ambientMediaRuntimeControllerProvider)
            .routePolicy;

        runtimeController.applyUnknownRoutePolicy();
        await tester.pump();
        expect(
          container.read(ambientMediaRuntimeStateProvider).shouldDispose,
          isTrue,
        );
        await container
            .read(homeAudioSessionControllerProvider.notifier)
            .resetSession(adoptStaged: false);
        container.invalidate(homeAudioSessionControllerProvider);
        await tester.pump();
        expect(
          container.read(homeAudioSessionControllerProvider).queue,
          isEmpty,
          reason: 'Unmounted while the runtime is disposing',
        );

        runtimeController.applyRoutePolicy(routePolicyBefore);
        await _pumpHomeStartupFrames(tester);

        expect(
          container.read(homeAudioSessionControllerProvider).queue,
          hasLength(1),
          reason: 'A visible section with ready items must restore the queue regardless of teardown order',
        );
        expect(
          find.byKey(const ValueKey('home-audio-player-view')),
          findsOneWidget,
        );
      },
    );
  });
}

Future<void> _pumpConstellationInteraction(WidgetTester tester) async {
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 260));
}

Future<void> _tapOutsideConstellationCard(WidgetTester tester) async {
  final sectionRect = tester.getRect(
    find.byKey(const ValueKey('home-event-constellation-section')),
  );
  final cardRect = tester.getRect(
    find.byKey(const ValueKey('home-event-constellation-card')),
  );
  final protectedCardRect = cardRect.inflate(8);
  final candidates = <Offset>[
    sectionRect.topLeft + const Offset(18, 18),
    sectionRect.topRight + const Offset(-18, 18),
    sectionRect.bottomLeft + const Offset(18, -18),
    sectionRect.bottomRight + const Offset(-18, -18),
  ];
  final tapPoint = candidates.firstWhere(
    (point) => !protectedCardRect.contains(point),
    orElse: () => sectionRect.bottomCenter - const Offset(0, 12),
  );
  await tester.tapAt(tapPoint);
  await _pumpConstellationInteraction(tester);
}

Future<void> _tapOutsideConstellationRegion(WidgetTester tester) async {
  final sectionRect = tester.getRect(
    find.byKey(const ValueKey('home-event-constellation-section')),
  );
  final cardRect = tester.getRect(
    find.byKey(const ValueKey('home-event-constellation-card')),
  );
  final headingRect = tester.getRect(find.text('Utforska kurser'));
  final tapPoint = headingRect.center;

  expect(sectionRect.contains(tapPoint), isFalse);
  expect(cardRect.inflate(8).contains(tapPoint), isFalse);

  await tester.tapAt(tapPoint);
  await _pumpConstellationInteraction(tester);
}

GoRouter _homeEntryLifecycleRouter({required String initialLocation}) {
  return GoRouter(
    initialLocation: initialLocation,
    routes: [
      GoRoute(
        path: '/studio',
        name: AppRoute.studio,
        builder: (context, state) => const AppScaffold(
          title: 'Studio',
          body: Center(child: _TransientHomeEntryViewOwner(surface: 'studio')),
        ),
      ),
      GoRoute(
        path: '/',
        name: AppRoute.home,
        builder: (context, state) => const HomeDashboardPage(),
      ),
      GoRoute(
        path: '/lesson/:id',
        name: AppRoute.lesson,
        builder: (context, state) => Text(
          'Lesson ${state.pathParameters['id']}',
          key: const ValueKey('lesson-route'),
        ),
      ),
      GoRoute(
        path: RoutePath.course,
        name: AppRoute.course,
        builder: (context, state) => Text(
          'Course ${state.pathParameters['slug']}',
          key: const ValueKey('course-route'),
        ),
      ),
      GoRoute(
        path: RoutePath.courseIntroRedirect,
        name: AppRoute.courseIntroRedirect,
        builder: (context, state) =>
            const Text('Intro Redirect', key: ValueKey('intro-route')),
      ),
      GoRoute(
        path: RoutePath.classroom,
        name: AppRoute.classroom,
        builder: (context, state) => Text(
          'Classroom ${state.pathParameters['classroomId']}',
          key: const ValueKey('classroom-route'),
        ),
      ),
    ],
  );
}

ProviderContainer _homeEntryLifecycleContainer({
  required _HomeEntryViewLifecycleProbe probe,
  required _Harness harness,
  required FakeHomeAudioEngineFactory engineFactory,
}) {
  return ProviderContainer(
    overrides: [
      authControllerProvider.overrideWith(
        (ref) => _FakeAuthController(
          AuthState(profile: _testProfile, entryState: _entryState()),
        ),
      ),
      appConfigProvider.overrideWithValue(
        const AppConfig(
          apiBaseUrl: 'https://api.test',
          subscriptionsEnabled: false,
        ),
      ),
      backendAssetResolverProvider.overrideWith(
        (ref) => TestBackendAssetResolver(),
      ),
      appRenderInputsProvider.overrideWith((ref) async => _testRenderInputs),
      coursesProvider.overrideWith((ref) async => [_showcaseCourse(1)]),
      bookingEntryOpenProvider.overrideWith((ref) async => false),
      teacherSessionRepositoryProvider.overrideWithValue(_EmptySessionCalendar()),
      myCoursesProvider.overrideWith((ref) async => const <CourseSummary>[]),
      discoveryFeedProvider(DiscoveryFeedSurface.home).overrideWith((
        ref,
      ) async {
        return discoveryFeedForCourses(DiscoveryFeedSurface.home, [
          _showcaseCourse(1),
        ]);
      }),
      homeEntryViewProvider.overrideWith(probe.fetch),
      proDecisionNoticesProvider.overrideWith((ref) async => const []),
      notificationsProvider.overrideWith(
        (ref) async => const NotificationsReadModel(
          showNotificationsBar: false,
          notifications: [],
        ),
      ),
      homeAudioRepositoryProvider.overrideWithValue(
        HomeAudioRepository(harness.client),
      ),
      homeAudioEngineFactoryProvider.overrideWithValue(engineFactory.create),
      ambientMediaRuntimeAuthGateProvider.overrideWithValue(true),
      ambientMediaShellRenderBuilderProvider.overrideWithValue(
        (context, state) => const HomeAudioSection(),
      ),
    ],
  );
}

void _completeReadyHomeAudio(Completer<ResponseBody> completer) {
  completer.complete(
    _jsonResponse(
      statusCode: 200,
      body: _simpleHomeAudioBody([
        _simpleHomeAudioItem(
          title: 'Lifecycle Ready',
          mediaId: 'media-lifecycle-ready',
          resolvedUrl: 'https://cdn.test/audio/lifecycle-ready.mp3',
          createdAt: '2026-04-22T10:00:00Z',
        ),
      ]),
    ),
  );
}

class _TestClock {
  _TestClock(this._now);

  DateTime _now;

  DateTime call() => _now;

  void advance(Duration by) {
    _now = _now.add(by);
  }
}

class _GatedHomeEntryViewProbe {
  int fetchCount = 0;
  final List<Completer<HomeEntryViewPayload>> _pending =
      <Completer<HomeEntryViewPayload>>[];

  Future<HomeEntryViewPayload> fetch(Ref ref) {
    fetchCount += 1;
    final completer = Completer<HomeEntryViewPayload>();
    _pending.add(completer);
    return completer.future;
  }

  void completeNext() {
    final completer = _pending.firstWhere(
      (candidate) => !candidate.isCompleted,
      orElse: () => fail('no in-flight home entry-view fetch to complete'),
    );
    completer.complete(
      HomeEntryViewPayload(
        continueLearning: _continueLearningNone(),
        ongoingCourses: const <HomeEntryOngoingCourse>[],
      ),
    );
  }
}

Future<ProviderContainer> _pumpDashboardForRefreshGovernance(
  WidgetTester tester, {
  required _GatedHomeEntryViewProbe probe,
  required _TestClock clock,
  ValueChanged<GoRouter>? onRouterCreated,
}) async {
  final harness = await _Harness.createWithHomeAudioHandler(
    (_) => _jsonResponse(
      statusCode: 200,
      body: _simpleHomeAudioBody([
        _simpleHomeAudioItem(
          title: 'Governance Ready',
          mediaId: 'media-governance-ready',
          resolvedUrl: 'https://cdn.test/audio/governance-ready.mp3',
          createdAt: '2026-04-22T10:00:00Z',
        ),
      ]),
    ),
  );
  return _pumpDashboard(
    tester,
    homeAudioRepository: HomeAudioRepository(harness.client),
    engineFactory: FakeHomeAudioEngineFactory(),
    homeEntryViewProviderBuilder: probe.fetch,
    refreshClock: clock.call,
    onRouterCreated: onRouterCreated,
    settleAfterInitialPumps: false,
  );
}

void _leaveAndReturnHome(GoRouter router) {
  router.go('/login');
  router.go('/');
}

Future<void> _pumpHomeStartupFrames(WidgetTester tester) async {
  for (var i = 0; i < 8; i += 1) {
    await tester.pump(const Duration(milliseconds: 50));
  }
}

void _expectHomeEntryLifecycleCounts(
  _HomeEntryViewLifecycleProbe probe, {
  required int fetches,
  required int providerCreations,
  required int providerCompletions,
  required String reason,
}) {
  expect(probe.fetchCount, fetches, reason: '$reason fetch count');
  expect(
    probe.providerCreationCount,
    providerCreations,
    reason: '$reason provider creation count',
  );
  expect(
    probe.providerCompletionCount,
    providerCompletions,
    reason: '$reason provider completion count',
  );
}

void _expectHomeEntryPayloadRenderedFromProviderCall(int providerCall) {
  expect(
    find.byKey(
      ValueKey<String>(
        'home-event-constellation-hit-provider-fetch-$providerCall',
      ),
    ),
    findsOneWidget,
    reason: 'Timeline should render from provider call $providerCall.',
  );
  final classrooms = _testerWidget<HomeClassroomsSection>(
    find.byType(HomeClassroomsSection),
  ).classrooms;
  expect(
    classrooms.map((classroom) => classroom.classroomId),
    contains('provider-$providerCall'),
    reason: 'Classroom Summary should render from provider call $providerCall.',
  );
}

void _expectHomeEntryPayloadNotRenderedFromProviderCall(int providerCall) {
  expect(
    find.byKey(
      ValueKey<String>(
        'home-event-constellation-hit-provider-fetch-$providerCall',
      ),
    ),
    findsNothing,
    reason: 'Timeline should not render from provider call $providerCall.',
  );
  final classrooms = _testerWidget<HomeClassroomsSection>(
    find.byType(HomeClassroomsSection),
  ).classrooms;
  expect(
    classrooms.map((classroom) => classroom.classroomId),
    isNot(contains('provider-$providerCall')),
    reason:
        'Classroom Summary should not render from provider call $providerCall.',
  );
}

T _testerWidget<T extends Widget>(Finder finder) {
  return finder.evaluate().single.widget as T;
}

HomeEntryViewPayload _homeEntryViewPayloadForProviderCall(int providerCall) {
  return HomeEntryViewPayload(
    continueLearning: _continueLearningNone(),
    celestialTimeline: _homeEntryLifecycleTimeline(providerCall),
    ongoingCourses: const <HomeEntryOngoingCourse>[],
    classrooms: [_homeEntryLifecycleClassroom(providerCall)],
  );
}

HomeEntryCelestialTimeline _homeEntryLifecycleTimeline(int providerCall) {
  final start = DateTime.utc(2026, 6, 2, 8);
  return HomeEntryCelestialTimeline(
    windowStartAt: start,
    windowEndAt: start.add(const Duration(days: 30)),
    events: [
      HomeEntryCelestialEvent(
        eventId: 'provider-fetch-$providerCall',
        kind: 'next_lesson_release',
        title: 'Timeline from provider $providerCall',
        subtitle: 'Provider payload $providerCall',
        occursAt: start.add(Duration(days: providerCall)),
        state: 'current',
        isNext: true,
        courseId: 'provider-course-$providerCall',
        lessonId: 'provider-lesson-$providerCall',
        courseTitle: 'Provider Course',
        lessonTitle: 'Provider Lesson $providerCall',
      ),
    ],
  );
}

HomeEntryClassroom _homeEntryLifecycleClassroom(int providerCall) {
  return HomeEntryClassroom(
    classroomId: 'provider-$providerCall',
    courseGroupId: 'provider-family-$providerCall',
    title: 'Classroom from provider $providerCall',
    visibility: 'visible',
    orderIndex: 0,
    authorizedCourseCount: 1,
    notificationIndicator: const HomeEntryClassroomNotificationIndicator(
      state: 'none',
      count: 0,
      reasonCode: 'notification_indicator_none',
    ),
    action: HomeEntryClassroomAction(
      type: 'open_classroom',
      classroomId: 'provider-$providerCall',
      route: '/classrooms/provider-$providerCall',
    ),
  );
}

CourseSummary _showcaseCourse(int index) {
  return CourseSummary(
    id: 'showcase-course-$index',
    slug: 'showcase-course-$index',
    title: 'Showcase Course $index',
    description: 'Backend showcase description',
    teacher: const CourseTeacherData(
      userId: 'teacher-1',
      displayName: 'Aveli Teacher',
    ),
    groupPosition: index,
    courseGroupId: 'series:showcase-axis',
    family: const CourseFamilyData(
      id: 'series:showcase-axis',
      name: 'Showcase Axis',
    ),
    coverMediaId: null,
    cover: null,
    priceCents: 120000,
    dripEnabled: false,
    dripIntervalDays: null,
    requiredEnrollmentSource: 'purchase',
    enrollable: false,
    purchasable: true,
  );
}

HomeEntryOngoingCourse _ongoingCourse({
  required String courseId,
  required String title,
  required String lessonId,
}) {
  return HomeEntryOngoingCourse(
    courseId: courseId,
    slug: courseId,
    title: title,
    coverMedia: const HomeEntryCoverMedia(
      mediaId: null,
      state: 'ready',
      resolvedUrl: null,
    ),
    progress: const HomeEntryProgress(
      state: 'in_progress',
      completedLessonCount: 1,
      totalLessonCount: 4,
      availableLessonCount: 2,
      percent: 0.25,
      lastActivityAt: null,
    ),
    nextLesson: HomeEntryNextLesson(
      id: lessonId,
      lessonTitle: 'Nästa lektion',
      position: 2,
    ),
    cta: HomeEntryCta(
      type: 'continue',
      label: 'Fortsätt',
      enabled: true,
      action: HomeEntryCtaAction(type: 'lesson', lessonId: lessonId),
      reasonCode: null,
      reasonText: null,
    ),
    status: const HomeEntryStatus(eligibility: 'ongoing', reasonCode: null),
  );
}

HomeEntryCelestialTimeline _celestialTimeline({
  int eventCount = 3,
  String firstEventState = 'upcoming',
}) {
  final start = DateTime.utc(2026, 6, 2, 8);
  return HomeEntryCelestialTimeline(
    windowStartAt: start,
    windowEndAt: start.add(const Duration(days: 30)),
    events: [
      for (var index = 0; index < eventCount; index += 1)
        HomeEntryCelestialEvent(
          eventId:
              'next_lesson_release:course-1:${index == 0 ? 'lesson-2' : 'lesson-${index + 2}'}',
          kind: 'next_lesson_release',
          title: 'N\u00e4sta lektion',
          subtitle: 'Lesson ${index + 2} · Moon Course',
          occursAt: start.add(Duration(days: 2 + index * 4)),
          state: index == 0 ? firstEventState : 'upcoming',
          isNext: index == 0,
          action: HomeEntryCelestialAction(
            type: 'open_lesson',
            enabled: (index == 0 ? firstEventState : 'upcoming') != 'upcoming',
            labelTextId: null,
            label: '\u00d6ppna lektion',
            target: <String, dynamic>{
              'lesson_id': index == 0 ? 'lesson-2' : 'lesson-${index + 2}',
            },
          ),
          courseId: 'course-1',
          lessonId: index == 0 ? 'lesson-2' : 'lesson-${index + 2}',
          courseTitle: 'Moon Course',
          lessonTitle: 'Lesson ${index + 2}',
          unlockAt: start.add(Duration(days: 2 + index * 4)),
          displayUnlockAt: DateTime.utc(2026, 6, 4 + index * 4, 5, 30),
          eventType: 'next_lesson_release',
          eventTitle: 'N\u00e4sta lektion',
          eventDescription:
              'Din n\u00e4sta lektion, Lesson ${index + 2}, \u00f6ppnas i Moon Course.',
        ),
    ],
  );
}

HomeEntryCelestialTimeline _liveGatheringTimeline({
  required String state,
  int dayOffset = 0,
  bool actionEnabled = true,
  String? classroomId = 'classroom-live-1',
  String? route = '/classrooms/classroom-live-1',
  String? invitedLessonId,
  String? teacherDisplayName = 'Elsa Lind',
  String description = 'Samlas i klassrummet.',
}) {
  final now = DateTime.now().toLocal();
  final today = DateTime(now.year, now.month, now.day);
  final eventDay = DateTime(today.year, today.month, today.day + dayOffset);
  final occursAt = switch (state) {
    'current' => eventDay,
    'past' => eventDay,
    _ => DateTime(eventDay.year, eventDay.month, eventDay.day, 23, 59),
  };
  final endsAt = switch (state) {
    'current' => DateTime(eventDay.year, eventDay.month, eventDay.day + 1),
    'past' => eventDay.add(const Duration(minutes: 1)),
    _ => occursAt.add(const Duration(hours: 1)),
  };
  final countdown = switch (state) {
    'current' => HomeEntryCelestialCountdown(
      mode: 'until_ends',
      targetAt: endsAt.toUtc(),
      textId: 'home.live_event.countdown.until_ends',
    ),
    'upcoming' => HomeEntryCelestialCountdown(
      mode: 'until_occurs',
      targetAt: occursAt.toUtc(),
      textId: 'home.live_event.countdown.until_occurs',
    ),
    _ => HomeEntryCelestialCountdown.none,
  };

  return HomeEntryCelestialTimeline(
    projectionVersion: 'home_constellation_v2',
    generatedAt: now.toUtc(),
    windowStartAt: today.subtract(const Duration(days: 1)).toUtc(),
    windowEndAt: today.add(const Duration(days: 32)).toUtc(),
    densityPolicyVersion: 'density_v1',
    events: [
      HomeEntryCelestialEvent(
        eventId: 'live-gathering-1',
        category: 'live_event',
        kind: 'live_session',
        sourceAuthority: 'backend_gathering_authority',
        sourceId: invitedLessonId ?? 'gathering-1',
        title: 'Kvällens live-samling',
        subtitle: null,
        description: description,
        occursAt: occursAt.toUtc(),
        endsAt: endsAt.toUtc(),
        state: state,
        isNext: false,
        style: HomeEntryCelestialEventStyle(
          token: state == 'past'
              ? 'constellation.turquoise_reserved'
              : 'constellation.blue',
          semanticColor: state == 'past' ? 'turquoise_reserved' : 'blue',
        ),
        countdown: countdown,
        action: HomeEntryCelestialAction(
          type: 'open_live_event',
          enabled: actionEnabled,
          labelTextId: null,
          label: 'Gå till klassrummet',
          target: <String, dynamic>{
            'gathering_id': invitedLessonId ?? 'gathering-1',
            if (invitedLessonId != null) 'invited_lesson_id': invitedLessonId,
            if (state != 'past') ...{
              'join_presence_id': 'join_presence:gathering-1',
            },
            if (classroomId != null) 'classroom_id': classroomId,
            if (route != null) 'route': route,
          },
        ),
        payload: <String, dynamic>{
          'cross_classroom_gathering': <String, dynamic>{
            'gathering_id': 'gathering-1',
            if (teacherDisplayName != null)
              'teacher_display_name': teacherDisplayName,
            if (state != 'past')
              'join_presence_id': 'join_presence:gathering-1',
          },
        },
        legacyLessonRelease: false,
        courseId: null,
        lessonId: null,
      ),
    ],
  );
}

HomeEntryCelestialTimeline _specialOfferTimeline({
  String eventId = 'special_offer:eligibility-1',
  String category = 'special_offer',
  String kind = 'intro_completion_special_offer',
  String title = 'Backend offer title',
  String styleToken = 'constellation.green',
  bool includeCountdown = true,
  bool actionEnabled = true,
  String actionType = 'open_special_offer',
  String? specialOfferId = 'offer-1',
  bool includeAuthorityTarget = true,
}) {
  final start = DateTime.utc(2026, 6, 2, 8);
  final countdownTarget = DateTime.utc(2099, 6, 12, 12);
  return HomeEntryCelestialTimeline(
    projectionVersion: 'home_constellation_v2',
    generatedAt: DateTime.utc(2026, 6, 5, 12),
    windowStartAt: start,
    windowEndAt: start.add(const Duration(days: 30)),
    densityPolicyVersion: 'density_v1',
    events: [
      HomeEntryCelestialEvent(
        eventId: eventId,
        category: category,
        kind: kind,
        sourceAuthority: 'intro_transition_milestone',
        sourceId: 'eligibility-1',
        title: title,
        subtitle: 'Backend offer subtitle',
        description: 'Backend offer description',
        occursAt: start.add(const Duration(days: 3)),
        endsAt: countdownTarget,
        state: 'current',
        isNext: true,
        style: HomeEntryCelestialEventStyle(
          token: styleToken,
          semanticColor: 'backend-owned',
        ),
        countdown: includeCountdown
            ? HomeEntryCelestialCountdown(
                mode: 'until_ends',
                targetAt: countdownTarget,
                textId: 'countdown.special_offer.ends',
              )
            : HomeEntryCelestialCountdown.none,
        action: HomeEntryCelestialAction(
          type: actionType,
          enabled: actionEnabled,
          labelTextId: 'cta.special_offer.open',
          label: 'Visa erbjudandet',
          target: <String, dynamic>{
            if (includeAuthorityTarget) ...<String, dynamic>{
              'eligibility_id': 'eligibility-1',
              'source_authority': 'intro_transition_milestone',
              'course_group_id': 'family-1',
              'premium_offer_family_binding_id': 'binding-1',
            },
            if (specialOfferId != null) 'special_offer_id': specialOfferId,
          },
        ),
        payload: const <String, dynamic>{'display_priority': 10},
        legacyLessonRelease: false,
        courseId: null,
        lessonId: null,
      ),
    ],
  );
}

HomeEntryCelestialTimeline _introSelectionTimeline({
  String route = RoutePath.courseIntroRedirect,
  bool actionEnabled = true,
}) {
  final start = DateTime.utc(2026, 6, 2, 8);
  return HomeEntryCelestialTimeline(
    projectionVersion: 'home_constellation_v2',
    generatedAt: DateTime.utc(2026, 6, 5, 12),
    windowStartAt: start,
    windowEndAt: start.add(const Duration(days: 30)),
    densityPolicyVersion: 'density_v1',
    events: [
      HomeEntryCelestialEvent(
        eventId: 'intro_selection_available',
        category: 'lesson_release',
        kind: 'intro_selection_available',
        sourceAuthority: 'intro_selection_state',
        sourceId: 'current_user',
        title: 'V\u00e4lj en introduktionskurs',
        subtitle: null,
        description:
            'I katalogen ser du alla som \u00e4r \u00f6ppna f\u00f6r dig.',
        occursAt: DateTime.utc(2026, 6, 5, 12),
        state: 'current',
        isNext: false,
        style: const HomeEntryCelestialEventStyle(
          token: 'constellation.purple',
          semanticColor: 'purple',
        ),
        countdown: HomeEntryCelestialCountdown.none,
        action: HomeEntryCelestialAction(
          type: 'open_intro_selection',
          enabled: actionEnabled,
          labelTextId: null,
          label: 'V\u00e4lj en introduktionskurs',
          target: <String, dynamic>{'route': route},
        ),
        payload: const <String, dynamic>{
          'intro_selection': {
            'selection_locked': false,
            'eligible_course_count': 1,
          },
        },
        legacyLessonRelease: false,
        courseId: null,
        lessonId: null,
      ),
    ],
  );
}

HomeEntryCelestialTimeline _introExploreTimeline({bool actionEnabled = true}) {
  final start = DateTime.utc(2026, 6, 2, 8);
  return HomeEntryCelestialTimeline(
    projectionVersion: 'home_constellation_v2',
    generatedAt: DateTime.utc(2026, 6, 5, 12),
    windowStartAt: start,
    windowEndAt: start.add(const Duration(days: 30)),
    densityPolicyVersion: 'density_v2',
    events: [
      HomeEntryCelestialEvent(
        eventId: 'intro_explore_recommendation',
        category: 'lesson_release',
        kind: 'intro_explore_recommendation',
        sourceAuthority: 'intro_selection_state',
        sourceId: 'intro_selection_state:explore',
        title: 'Utforska vidare',
        subtitle: null,
        description: 'Det finns fler introduktionskurser att utforska.',
        occursAt: DateTime.utc(2026, 6, 5, 12),
        state: 'current',
        isNext: false,
        style: const HomeEntryCelestialEventStyle(
          token: 'constellation.purple',
          semanticColor: 'purple',
        ),
        countdown: HomeEntryCelestialCountdown.none,
        action: HomeEntryCelestialAction(
          type: 'open_intro_selection',
          enabled: actionEnabled,
          labelTextId:
              'home.intro_explore_recommendation.cta.open_intro_selection',
          label: 'Välj nästa introduktionskurs',
          target: const <String, dynamic>{'route': '/course-intro-redirect'},
        ),
        payload: const <String, dynamic>{
          'path': 'explore',
          'policy_version': 'intro_exploration_recommendation.v2',
          'eligible_course_count': 2,
          'selectable_course_count': 2,
        },
        legacyLessonRelease: false,
        courseId: null,
        lessonId: null,
        courseTitle: null,
        lessonTitle: null,
      ),
    ],
  );
}

HomeEntryCelestialTimeline _introSelectionAndSpecialOfferTimeline() {
  final introTimeline = _introSelectionTimeline();
  final offerTimeline = _specialOfferTimeline();
  return HomeEntryCelestialTimeline(
    projectionVersion: 'home_constellation_v2',
    generatedAt: DateTime.utc(2026, 6, 5, 12),
    windowStartAt: offerTimeline.windowStartAt,
    windowEndAt: offerTimeline.windowEndAt,
    densityPolicyVersion: 'density_v1',
    events: [introTimeline.events.single, offerTimeline.events.single],
  );
}

HomeEntryContinueLearning _continueLearningAvailable({
  required String courseId,
  required String lessonId,
  String? actionLessonId,
  bool includeAction = true,
}) {
  return HomeEntryContinueLearning(
    status: 'available',
    target: HomeEntryContinueLearningTarget(
      courseId: courseId,
      lessonId: lessonId,
      courseTitle: 'Canonical Course',
      lessonTitle: 'Canonical Lesson',
    ),
    resumeState: const HomeEntryContinueLearningResumeState(
      kind: 'lesson_open',
      version: 'continue_learning_v1',
    ),
    cta: HomeEntryCta(
      type: 'continue',
      label: 'Fortsätt',
      enabled: true,
      action: includeAction
          ? HomeEntryCtaAction(
              type: 'lesson',
              lessonId: actionLessonId ?? lessonId,
            )
          : null,
      reasonCode: null,
      reasonText: null,
    ),
    reasonCode: null,
    reasonText: null,
  );
}

HomeEntryContinueLearning _continueLearningRecovery({
  required String courseId,
  required String lessonId,
  required String recoveryLessonId,
}) {
  return HomeEntryContinueLearning(
    status: 'recovery_available',
    target: HomeEntryContinueLearningTarget(
      courseId: courseId,
      lessonId: lessonId,
      courseTitle: 'Canonical Course',
      lessonTitle: 'Canonical Lesson',
    ),
    resumeState: const HomeEntryContinueLearningResumeState(
      kind: 'progression_recovery',
      version: 'continue_learning_v1',
    ),
    cta: const HomeEntryCta(
      type: 'unavailable',
      label: 'Fortsätt',
      enabled: false,
      action: null,
      reasonCode: 'completion_order_blocked',
      reasonText: null,
    ),
    recoveryTarget: HomeEntryContinueLearningTarget(
      courseId: courseId,
      lessonId: recoveryLessonId,
      courseTitle: 'Canonical Course',
      lessonTitle: 'Recovery Lesson',
    ),
    recoveryAction: HomeEntryCta(
      type: 'continue',
      label: 'Fortsätt',
      enabled: true,
      action: HomeEntryCtaAction(type: 'lesson', lessonId: recoveryLessonId),
      reasonCode: null,
      reasonText: null,
    ),
    reasonCode: 'completion_order_blocked',
    reasonText: null,
  );
}

HomeEntryContinueLearning _continueLearningNone() {
  return HomeEntryContinueLearning.none;
}

HomeEntryContinueLearning _continueLearningNoneStart({
  required String lessonId,
}) {
  return HomeEntryContinueLearning(
    status: 'none',
    target: null,
    resumeState: null,
    cta: HomeEntryCta(
      type: 'continue',
      label: 'Börja',
      enabled: true,
      action: HomeEntryCtaAction(type: 'lesson', lessonId: lessonId),
      reasonCode: null,
      reasonText: null,
    ),
    reasonCode: null,
    reasonText: null,
  );
}

HomeEntryContinueLearning _continueLearningUnavailable() {
  return const HomeEntryContinueLearning(
    status: 'unavailable',
    target: null,
    resumeState: null,
    cta: HomeEntryCta(
      type: 'unavailable',
      label: 'Fortsätt',
      enabled: false,
      action: null,
      reasonCode: 'target_unavailable',
      reasonText: null,
    ),
    reasonCode: 'target_unavailable',
    reasonText: null,
  );
}

EntryState _entryState({String role = 'learner'}) {
  return EntryState(
    canEnterApp: true,
    onboardingState: EntryOnboardingState.completed,
    onboardingCompleted: true,
    membershipActive: true,
    needsOnboarding: false,
    needsPayment: false,
    role: role,
  );
}

class _Harness {
  _Harness({required this.client, required this.adapter});

  final ApiClient client;
  final _RecordingAdapter adapter;

  static Future<_Harness> createWithHomeAudioHandler(
    FutureOr<ResponseBody> Function(RequestOptions options) homeAudioHandler,
  ) async {
    final storage = _MemoryFlutterSecureStorage();
    final tokens = TokenStorage(storage: storage);
    await tokens.saveTokens(
      accessToken: _jwtWithExpSeconds(4102444800),
      refreshToken: 'rt-1',
    );

    final client = ApiClient(
      baseUrl: 'http://127.0.0.1:1',
      tokenStorage: tokens,
    );
    final adapter = _RecordingAdapter((options) {
      if (options.path == '/home/audio' &&
          options.method.toUpperCase() == 'GET') {
        return homeAudioHandler(options);
      }
      return _jsonResponse(statusCode: 500, body: {'detail': 'unexpected'});
    });
    client.raw.httpClientAdapter = adapter;
    return _Harness(client: client, adapter: adapter);
  }

  static Future<_Harness> create() async {
    final storage = _MemoryFlutterSecureStorage();
    final tokens = TokenStorage(storage: storage);
    await tokens.saveTokens(
      accessToken: _jwtWithExpSeconds(4102444800),
      refreshToken: 'rt-1',
    );

    final client = ApiClient(
      baseUrl: 'http://127.0.0.1:1',
      tokenStorage: tokens,
    );
    final adapter = _RecordingAdapter((options) {
      if (options.path == '/home/audio' &&
          options.method.toUpperCase() == 'GET') {
        return _jsonResponse(
          statusCode: 200,
          body: {
            'items': [
              {
                'source_type': 'direct_upload',
                'title': 'Kvällsmeditation',
                'lesson_title': null,
                'course_id': null,
                'course_title': null,
                'course_slug': null,
                'teacher_id': 'teacher-1',
                'teacher_name': 'Aveli Teacher',
                'created_at': '2026-04-21T10:00:00Z',
                'media': {
                  'media_id': 'media-1',
                  'state': 'ready',
                  'resolved_url': 'https://cdn.test/audio/evening.mp3',
                },
              },
              {
                'source_type': 'course_link',
                'title': 'Morgonandning',
                'lesson_title': 'Lektion 2',
                'course_id': 'course-2',
                'course_title': 'Andning',
                'course_slug': 'andning',
                'teacher_id': 'teacher-2',
                'teacher_name': 'Aveli Course Teacher',
                'created_at': '2026-04-21T09:30:00Z',
                'media': {
                  'media_id': 'media-3',
                  'state': 'ready',
                  'resolved_url': 'https://cdn.test/audio/morning.mp3',
                },
              },
              {
                'source_type': 'course_link',
                'title': 'Andning del 1',
                'lesson_title': 'Lektion 1',
                'course_id': 'course-1',
                'course_title': 'Andning',
                'course_slug': 'andning',
                'teacher_id': 'teacher-2',
                'teacher_name': 'Aveli Course Teacher',
                'created_at': '2026-04-21T09:00:00Z',
                'media': {
                  'media_id': 'media-2',
                  'state': 'processing',
                  'resolved_url': null,
                },
              },
            ],
            'homeplayer_logo': _homeplayerLogoPayload(),
            'text_bundle': {
              'home.audio.section_title': {
                'surface_id': 'TXT-SURF-076',
                'text_id': 'home.audio.section_title',
                'authority_class': 'contract_text',
                'canonical_owner': 'backend_text_catalog',
                'source_contract':
                    'docs/catalog-contract.md',
                'backend_namespace': 'backend_text_catalog.home',
                'api_surface': '/home/audio',
                'delivery_surface': '/home/audio',
                'render_surface':
                    'frontend/lib/features/home/presentation/widgets/home_audio_section.dart',
                'language': 'sv',
                'interpolation_keys': const [],
                'forbidden_render_fields': const [],
                'value': 'Ljud i Home-spelaren',
              },
              'home.audio.section_description': {
                'surface_id': 'TXT-SURF-076',
                'text_id': 'home.audio.section_description',
                'authority_class': 'contract_text',
                'canonical_owner': 'backend_text_catalog',
                'source_contract':
                    'docs/catalog-contract.md',
                'backend_namespace': 'backend_text_catalog.home',
                'api_surface': '/home/audio',
                'delivery_surface': '/home/audio',
                'render_surface':
                    'frontend/lib/features/home/presentation/widgets/home_audio_section.dart',
                'language': 'sv',
                'interpolation_keys': const [],
                'forbidden_render_fields': const [],
                'value':
                    'Dina uppladdningar och kurslänkar visas här när de är tillgängliga.',
              },
              'home.audio.direct_upload_label': {
                'surface_id': 'TXT-SURF-076',
                'text_id': 'home.audio.direct_upload_label',
                'authority_class': 'contract_text',
                'canonical_owner': 'backend_text_catalog',
                'source_contract':
                    'docs/catalog-contract.md',
                'backend_namespace': 'backend_text_catalog.home',
                'api_surface': '/home/audio',
                'delivery_surface': '/home/audio',
                'render_surface':
                    'frontend/lib/features/home/presentation/widgets/home_audio_section.dart',
                'language': 'sv',
                'interpolation_keys': const [],
                'forbidden_render_fields': const [],
                'value': 'Ditt ljud',
              },
              'home.audio.course_link_label': {
                'surface_id': 'TXT-SURF-076',
                'text_id': 'home.audio.course_link_label',
                'authority_class': 'contract_text',
                'canonical_owner': 'backend_text_catalog',
                'source_contract':
                    'docs/catalog-contract.md',
                'backend_namespace': 'backend_text_catalog.home',
                'api_surface': '/home/audio',
                'delivery_surface': '/home/audio',
                'render_surface':
                    'frontend/lib/features/home/presentation/widgets/home_audio_section.dart',
                'language': 'sv',
                'interpolation_keys': const [],
                'forbidden_render_fields': const [],
                'value': 'Från kurs',
              },
              'home.audio.processing_status': {
                'surface_id': 'TXT-SURF-076',
                'text_id': 'home.audio.processing_status',
                'authority_class': 'backend_status_text',
                'canonical_owner': 'backend_text_catalog',
                'source_contract':
                    'docs/catalog-contract.md',
                'backend_namespace': 'backend_text_catalog.home',
                'api_surface': '/home/audio',
                'delivery_surface': '/home/audio',
                'render_surface':
                    'frontend/lib/features/home/presentation/widgets/home_audio_section.dart',
                'language': 'sv',
                'interpolation_keys': const [],
                'forbidden_render_fields': const [],
                'value': 'Ljudet bearbetas.',
              },
              'home.audio.ready_status': {
                'surface_id': 'TXT-SURF-076',
                'text_id': 'home.audio.ready_status',
                'authority_class': 'backend_status_text',
                'canonical_owner': 'backend_text_catalog',
                'source_contract':
                    'docs/catalog-contract.md',
                'backend_namespace': 'backend_text_catalog.home',
                'api_surface': '/home/audio',
                'delivery_surface': '/home/audio',
                'render_surface':
                    'frontend/lib/features/home/presentation/widgets/home_audio_section.dart',
                'language': 'sv',
                'interpolation_keys': const [],
                'forbidden_render_fields': const [],
                'value': 'Redo att spela',
              },
              'home.audio.retry_action': {
                'surface_id': 'TXT-SURF-076',
                'text_id': 'home.audio.retry_action',
                'authority_class': 'contract_text',
                'canonical_owner': 'backend_text_catalog',
                'source_contract':
                    'docs/catalog-contract.md',
                'backend_namespace': 'backend_text_catalog.home',
                'api_surface': '/home/audio',
                'delivery_surface': '/home/audio',
                'render_surface':
                    'frontend/lib/features/home/presentation/widgets/home_audio_section.dart',
                'language': 'sv',
                'interpolation_keys': const [],
                'forbidden_render_fields': const [],
                'value': 'Försök igen',
              },
            },
          },
        );
      }
      return _jsonResponse(statusCode: 500, body: {'detail': 'unexpected'});
    });
    client.raw.httpClientAdapter = adapter;
    return _Harness(client: client, adapter: adapter);
  }
}

Map<String, Object?> _simpleHomeAudioBody(List<Map<String, Object?>> items) {
  return {
    'items': items,
    'homeplayer_logo': _homeplayerLogoPayload(),
    'text_bundle': const <String, Object?>{},
  };
}

Map<String, Object?> _homeplayerLogoPayload() {
  return const {
    'closed': {
      'asset_key': 'homeplayer_logo_closed',
      'resolved_url':
          'https://storage.test/storage/v1/object/public/public-media/home-player/logos/v1/homeplayer_logo_closed.png',
    },
    'open': {
      'asset_key': 'homeplayer_logo_open',
      'resolved_url':
          'https://storage.test/storage/v1/object/public/public-media/home-player/logos/v1/homeplayer_logo_open.png',
    },
  };
}

void _expectHomeAudioLogoUrl(WidgetTester tester, String expectedUrl) {
  final image = tester.widget<Image>(
    find.descendant(
      of: find.byKey(const ValueKey('home-audio-logo')),
      matching: find.byType(Image),
    ),
  );
  expect(image.image, isA<NetworkImage>());
  expect((image.image as NetworkImage).url, expectedUrl);
}

Map<String, Object?> _simpleHomeAudioItem({
  required String title,
  required String mediaId,
  required String resolvedUrl,
  required String createdAt,
}) {
  return {
    'source_type': 'direct_upload',
    'title': title,
    'lesson_title': null,
    'course_id': null,
    'course_title': null,
    'course_slug': null,
    'teacher_id': 'teacher-1',
    'teacher_name': 'Aveli Teacher',
    'created_at': createdAt,
    'media': {
      'media_id': mediaId,
      'state': 'ready',
      'resolved_url': resolvedUrl,
    },
  };
}

Map<String, Object?> _unsignedHomeAudioItem({
  required String title,
  required String mediaId,
  required String createdAt,
}) {
  return {
    'source_type': 'direct_upload',
    'title': title,
    'lesson_title': null,
    'course_id': null,
    'course_title': null,
    'course_slug': null,
    'teacher_id': 'teacher-1',
    'teacher_name': 'Aveli Teacher',
    'created_at': createdAt,
    'media': {'media_id': mediaId, 'state': 'ready', 'resolved_url': null},
  };
}

ResponseBody _jsonResponse({
  required int statusCode,
  required Map<String, Object?> body,
}) {
  return ResponseBody.fromString(
    json.encode(body),
    statusCode,
    headers: {
      Headers.contentTypeHeader: [Headers.jsonContentType],
    },
  );
}

String _jwtWithExpSeconds(int expSeconds) {
  final header = base64Url.encode(utf8.encode(json.encode({'alg': 'HS256'})));
  final payload = base64Url.encode(
    utf8.encode(json.encode({'exp': expSeconds})),
  );
  return '$header.$payload.signature';
}

class _RecordingAdapter implements HttpClientAdapter {
  _RecordingAdapter(this._handler);

  final FutureOr<ResponseBody> Function(RequestOptions options) _handler;
  final List<_RecordedRequest> _requests = <_RecordedRequest>[];

  List<_RecordedRequest> requestsFor(String path) => _requests
      .where((request) => request.path == path)
      .toList(growable: false);

  @override
  void close({bool force = false}) {}

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    _requests.add(
      _RecordedRequest(
        path: options.path,
        method: options.method.toUpperCase(),
        data: options.data,
      ),
    );
    return await _handler(options);
  }
}

class _RecordedRequest {
  const _RecordedRequest({
    required this.path,
    required this.method,
    required this.data,
  });

  final String path;
  final String method;
  final Object? data;
}

class _MemoryFlutterSecureStorage extends FlutterSecureStorage {
  final Map<String, String> _values = <String, String>{};

  @override
  Future<void> delete({
    required String key,
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    WindowsOptions? wOptions,
    MacOsOptions? mOptions,
  }) async {
    _values.remove(key);
  }

  @override
  Future<void> deleteAll({
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    WindowsOptions? wOptions,
    MacOsOptions? mOptions,
  }) async {
    _values.clear();
  }

  @override
  Future<Map<String, String>> readAll({
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    WindowsOptions? wOptions,
    MacOsOptions? mOptions,
  }) async {
    return Map<String, String>.from(_values);
  }

  @override
  Future<String?> read({
    required String key,
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    WindowsOptions? wOptions,
    MacOsOptions? mOptions,
  }) async {
    return _values[key];
  }

  @override
  Future<void> write({
    required String key,
    required String? value,
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    WindowsOptions? wOptions,
    MacOsOptions? mOptions,
  }) async {
    if (value == null) {
      _values.remove(key);
      return;
    }
    _values[key] = value;
  }
}

final Uint8List _transparentImageBytes = base64Decode(
  'R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==',
);

final _transparentImageContentType = ContentType('image', 'gif');

class _TestImageHttpOverrides extends HttpOverrides {
  @override
  HttpClient createHttpClient(SecurityContext? context) =>
      _TestImageHttpClient();
}

class _TestImageHttpClient implements HttpClient {
  @override
  bool autoUncompress = true;

  @override
  Future<HttpClientRequest> getUrl(Uri url) async => _TestHttpClientRequest();

  @override
  void close({bool force = false}) {}

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _TestHttpClientRequest implements HttpClientRequest {
  @override
  Future<HttpClientResponse> close() async => _TestHttpClientResponse();

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _TestHttpClientResponse extends Stream<List<int>>
    implements HttpClientResponse {
  @override
  int get statusCode => HttpStatus.ok;

  @override
  int get contentLength => _transparentImageBytes.length;

  @override
  bool get persistentConnection => false;

  @override
  String get reasonPhrase => 'OK';

  @override
  HttpHeaders get headers => _TestHttpHeaders();

  @override
  X509Certificate? get certificate => null;

  @override
  HttpClientResponseCompressionState get compressionState =>
      HttpClientResponseCompressionState.notCompressed;

  @override
  List<Cookie> get cookies => const [];

  @override
  Future<Socket> detachSocket() => throw UnimplementedError();

  @override
  StreamSubscription<List<int>> listen(
    void Function(List<int> event)? onData, {
    Function? onError,
    void Function()? onDone,
    bool? cancelOnError,
  }) {
    return Stream<List<int>>.value(_transparentImageBytes).listen(
      onData,
      onError: onError,
      onDone: onDone,
      cancelOnError: cancelOnError,
    );
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _TestHttpHeaders implements HttpHeaders {
  @override
  ContentType? get contentType => _transparentImageContentType;

  @override
  List<String>? operator [](String name) {
    if (name.toLowerCase() == HttpHeaders.contentTypeHeader) {
      return [_transparentImageContentType.toString()];
    }
    return null;
  }

  @override
  String? value(String name) => this[name]?.single;

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}
