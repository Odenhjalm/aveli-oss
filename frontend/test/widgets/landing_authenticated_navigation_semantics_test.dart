import 'package:aveli/features/pro/member/pro_decision_notices.dart';
import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:aveli/core/bootstrap/boot_log.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/env/env_state.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_media_policy.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/data/models/profile.dart';
import 'package:aveli/data/models/service.dart';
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
import 'package:aveli/features/landing/application/landing_providers.dart'
    as landing;
import 'package:aveli/features/landing/presentation/landing_page.dart';
import 'package:aveli/l10n/app_localizations.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';
import 'package:aveli/shared/media/runtime/ambient_media_runtime_controller.dart';
import 'package:aveli/shared/media/runtime/ambient_media_shell_host.dart';
import 'package:aveli/shared/utils/backend_assets.dart';
import 'package:aveli/shared/audio/home_audio_engine.dart';

import '../helpers/backend_asset_resolver_stub.dart';

const _transparentPng = <int>[
  0x89,
  0x50,
  0x4E,
  0x47,
  0x0D,
  0x0A,
  0x1A,
  0x0A,
  0x00,
  0x00,
  0x00,
  0x0D,
  0x49,
  0x48,
  0x44,
  0x52,
  0x00,
  0x00,
  0x00,
  0x01,
  0x00,
  0x00,
  0x00,
  0x01,
  0x08,
  0x06,
  0x00,
  0x00,
  0x00,
  0x1F,
  0x15,
  0xC4,
  0x89,
  0x00,
  0x00,
  0x00,
  0x0A,
  0x49,
  0x44,
  0x41,
  0x54,
  0x78,
  0x9C,
  0x63,
  0x00,
  0x01,
  0x00,
  0x00,
  0x05,
  0x00,
  0x01,
  0x0D,
  0x0A,
  0x2D,
  0xB4,
  0x00,
  0x00,
  0x00,
  0x00,
  0x49,
  0x45,
  0x4E,
  0x44,
  0xAE,
  0x42,
  0x60,
  0x82,
];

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

const _testHomeplayerLogo = HomePlayerLogoSet(
  closed: HomePlayerLogoAsset(
    assetKey: 'homeplayer_logo_closed',
    resolvedUrl: 'https://assets.test/homeplayer_logo_closed.png',
  ),
  open: HomePlayerLogoAsset(
    assetKey: 'homeplayer_logo_open',
    resolvedUrl: 'https://assets.test/homeplayer_logo_open.png',
  ),
);

final _testProfile = Profile(
  id: 'user-1',
  email: 'demo-b4c9a28@example.invalid',
  createdAt: DateTime.utc(2024, 1, 1),
  updatedAt: DateTime.utc(2024, 1, 1),
  displayName: 'Test User',
);

const _completedEntryState = EntryState(
  canEnterApp: true,
  onboardingState: EntryOnboardingState.completed,
  onboardingCompleted: true,
  membershipActive: true,
  needsOnboarding: false,
  needsPayment: false,
  role: 'teacher',
);

class _FakeAuthController extends AuthController {
  _FakeAuthController() : super(_StubAuthRepository(), AuthHttpObserver()) {
    state = AuthState(
      profile: _testProfile,
      entryState: _completedEntryState,
      hasStoredToken: true,
    );
  }

  @override
  Future<void> loadSession({bool hydrateProfile = true}) async {}
}

class _StubAuthRepository implements AuthRepository {
  @override
  Future<void> login({required String email, required String password}) async {}

  @override
  Future<void> register({
    required String email,
    required String password,
  }) async {}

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
  Future<void> requestPasswordReset(String email) async {}

  @override
  Future<void> sendVerificationEmail(String email) async {}

  @override
  Future<void> verifyEmail(String token) async {}

  @override
  Future<void> resetPassword({
    required String token,
    required String newPassword,
  }) async {}

  @override
  Future<Profile> getCurrentProfile() async => _testProfile;

  @override
  Future<Profile> createProfile({required String displayName, String? bio, String? profileNoticeTextVersion}) {
    throw UnsupportedError('Not used in navigation semantic tests');
  }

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
  Future<void> completeWelcome() async {}

  @override
  Future<void> logout() async {}

  @override
  Future<String?> currentToken() async => 'token';
}

class _CountingHomeAudioRepository implements HomeAudioRepository {
  int fetchCount = 0;

  @override
  Future<HomeAudioFeedPayload> fetchHomeAudio({int limit = 30}) {
    return fetchHomeAudioWithMetadata(
      limit: limit,
    ).then((read) => read.payload);
  }

  @override
  Future<HomeAudioFeedRead> fetchHomeAudioWithMetadata({int limit = 30}) async {
    fetchCount += 1;
    return const HomeAudioFeedRead(
      payload: HomeAudioFeedPayload(homeplayerLogo: _testHomeplayerLogo),
      statusCode: 200,
      backendRequestId: 'backend-home-audio-test',
      backendDurationMs: 1,
      dioRoundTripMs: 1,
      payloadBytes: 2,
      contentLengthBytes: 2,
      transferSizeBytes: 2,
      transferSizeSource: 'test',
    );
  }
}

class _CountingHomeEntryViewProbe {
  int fetchCount = 0;

  Future<HomeEntryViewPayload> fetch(Ref ref) async {
    fetchCount += 1;
    return HomeEntryViewPayload.empty;
  }
}

class _LandingNavigationHarness {
  const _LandingNavigationHarness({
    required this.router,
    required this.container,
    required this.audioRepository,
    required this.entryViewProbe,
  });

  final GoRouter router;
  final ProviderContainer container;
  final _CountingHomeAudioRepository audioRepository;
  final _CountingHomeEntryViewProbe entryViewProbe;
}

GoRouter _landingToHomeRouter({required String initialLocation}) {
  return GoRouter(
    initialLocation: initialLocation,
    routes: [
      GoRoute(
        path: RoutePath.landingRoot,
        name: AppRoute.landingRoot,
        builder: (context, state) => const LandingPage(),
      ),
      GoRoute(
        path: RoutePath.landing,
        name: AppRoute.landing,
        builder: (context, state) => const LandingPage(),
      ),
      GoRoute(
        path: RoutePath.home,
        name: AppRoute.home,
        builder: (context, state) => const HomeDashboardPage(),
      ),
      GoRoute(
        path: RoutePath.profile,
        name: AppRoute.profile,
        builder: (context, state) => const SizedBox(key: ValueKey('profile')),
      ),
      GoRoute(
        path: RoutePath.login,
        name: AppRoute.login,
        builder: (context, state) => const SizedBox(key: ValueKey('login')),
      ),
      GoRoute(
        path: RoutePath.signup,
        name: AppRoute.signup,
        builder: (context, state) => const SizedBox(key: ValueKey('signup')),
      ),
    ],
  );
}

Future<_LandingNavigationHarness> _pumpLandingNavigationHarness(
  WidgetTester tester, {
  required String initialLocation,
}) async {
  final router = _landingToHomeRouter(initialLocation: initialLocation);
  final audioRepository = _CountingHomeAudioRepository();
  final entryViewProbe = _CountingHomeEntryViewProbe();
  final container = ProviderContainer(
    overrides: [
      envInfoProvider.overrideWith((ref) => envInfoOk),
      authControllerProvider.overrideWith((ref) => _FakeAuthController()),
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
      coursesProvider.overrideWith((ref) async => const <CourseSummary>[]),
      myCoursesProvider.overrideWith((ref) async => const <CourseSummary>[]),
      discoveryFeedProvider(DiscoveryFeedSurface.home).overrideWith(
        (ref) async => DiscoveryFeed.empty(DiscoveryFeedSurface.home),
      ),
      communityServicesProvider.overrideWith((ref) async => const <Service>[]),
      proDecisionNoticesProvider.overrideWith((ref) async => const []),
      notificationsProvider.overrideWith(
        (ref) async => const NotificationsReadModel(
          showNotificationsBar: false,
          notifications: [],
        ),
      ),
      landing.popularCoursesProvider.overrideWith(
        (ref) async => const landing.LandingSection<CourseSummary>(items: []),
      ),
      landing.introCoursesProvider.overrideWith(
        (ref) async => const landing.LandingSection<CourseSummary>(items: []),
      ),
      landing.introShowcaseCoursesProvider.overrideWith(
        (ref) async => const landing.LandingSection<CourseSummary>(items: []),
      ),
      landing.teachersProvider.overrideWith(
        (ref) async =>
            const landing.LandingSection<landing.LandingTeacher>(items: []),
      ),
      homeAudioRepositoryProvider.overrideWithValue(audioRepository),
      homeEntryViewProvider.overrideWith(entryViewProbe.fetch),
      homeAudioEngineFactoryProvider.overrideWithValue(_unexpectedAudioEngine),
      ambientMediaRuntimeAuthGateProvider.overrideWithValue(true),
      ambientMediaShellRenderBuilderProvider.overrideWithValue(
        (context, state) => const HomeAudioSection(),
      ),
    ],
  );
  addTearDown(container.dispose);

  await tester.pumpWidget(
    UncontrolledProviderScope(
      container: container,
      child: MaterialApp.router(
        localizationsDelegates: AppLocalizations.localizationsDelegates,
        supportedLocales: AppLocalizations.supportedLocales,
        routerConfig: router,
      ),
    ),
  );
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 50));

  return _LandingNavigationHarness(
    router: router,
    container: container,
    audioRepository: audioRepository,
    entryViewProbe: entryViewProbe,
  );
}

HomeAudioEngine _unexpectedAudioEngine() {
  throw StateError('No-ready Home audio must not initialize an audio engine.');
}

int _bootEventCount(List<Map<String, Object?>> events, String name) {
  return events.where((event) => event['event_name'] == name).length;
}

Future<void> _settleHomeRelease(WidgetTester tester) async {
  for (var i = 0; i < 8; i += 1) {
    await tester.pump(const Duration(milliseconds: 50));
  }
}

void main() {
  late HttpOverrides? previousHttpOverrides;
  final transparentData = ByteData.view(
    Uint8List.fromList(_transparentPng).buffer,
  );

  setUpAll(() {
    previousHttpOverrides = HttpOverrides.current;
    HttpOverrides.global = _TestImageHttpOverrides();
    final binding = TestWidgetsFlutterBinding.ensureInitialized();
    binding.defaultBinaryMessenger.setMockMessageHandler('flutter/assets', (
      message,
    ) async {
      final key = const StringCodec().decodeMessage(message) ?? '';
      if (key == 'AssetManifest.json') {
        return ByteData.view(Uint8List.fromList(utf8.encode('{}')).buffer);
      }
      if (key == 'AssetManifest.bin') {
        return const StandardMessageCodec().encodeMessage(<String, dynamic>{});
      }
      if (key == 'FontManifest.json') {
        return ByteData.view(Uint8List.fromList(utf8.encode('[]')).buffer);
      }
      if (key == 'NOTICES' || key == 'LICENSES') {
        return ByteData.view(Uint8List.fromList(utf8.encode('')).buffer);
      }
      return transparentData;
    });
  });

  tearDownAll(() {
    TestWidgetsFlutterBinding.instance.defaultBinaryMessenger
        .setMockMessageHandler('flutter/assets', null);
    HttpOverrides.global = previousHttpOverrides;
  });

  for (final scenario in const [
    (label: 'root Landing route', initialLocation: RoutePath.landingRoot),
    (label: 'hash Landing route', initialLocation: RoutePath.landing),
  ]) {
    testWidgets('authenticated ${scenario.label} Hem commits canonical Home', (
      tester,
    ) async {
      BootLog.resetForTesting();
      final view = tester.view;
      view.physicalSize = const Size(1200, 800);
      view.devicePixelRatio = 1;
      addTearDown(() {
        view.resetPhysicalSize();
        view.resetDevicePixelRatio();
      });

      final harness = await _pumpLandingNavigationHarness(
        tester,
        initialLocation: scenario.initialLocation,
      );

      expect(
        harness.router.routeInformationProvider.value.uri.path,
        scenario.initialLocation,
      );
      expect(find.byType(LandingPage), findsOneWidget);
      expect(find.byType(HomeDashboardPage), findsNothing);
      expect(harness.router.canPop(), isFalse);

      await tester.tap(find.widgetWithText(TextButton, 'Hem'));
      await tester.pump();
      await _settleHomeRelease(tester);

      expect(
        harness.router.routeInformationProvider.value.uri.path,
        RoutePath.home,
      );
      expect(harness.router.canPop(), isFalse);
      expect(find.byType(HomeDashboardPage), findsOneWidget);

      final runtime = harness.container.read(ambientMediaRuntimeStateProvider);
      expect(
        runtime.routePolicy.policyClass,
        RouteMediaPolicyClass.learnerPreserveRender,
      );

      final metrics = harness.container.read(homePlayerStartupMetricsProvider);
      expect(metrics.hasHomeDashboardMounted, isTrue);
      expect(metrics.shouldRenderDashboardPayloads, isTrue);
      expect(metrics.dashboardReleasedAt, isNotNull);
      expect(metrics.dashboardReleaseReason, 'audio_no_ready_items');

      final events = BootLog.eventsSnapshot();
      expect(_bootEventCount(events, 'boot.home_mount'), 1);
      expect(_bootEventCount(events, 'boot.dashboard_release'), 1);
      expect(harness.audioRepository.fetchCount, 1);
      expect(harness.entryViewProbe.fetchCount, 1);
    });
  }
}

class _TestImageHttpOverrides extends HttpOverrides {
  @override
  HttpClient createHttpClient(SecurityContext? context) => _TestHttpClient();
}

class _TestHttpClient implements HttpClient {
  @override
  bool autoUncompress = true;

  @override
  Duration idleTimeout = const Duration(seconds: 15);

  @override
  Duration? connectionTimeout;

  @override
  int? maxConnectionsPerHost;

  @override
  String? userAgent;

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
  int get contentLength => _transparentPng.length;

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
    return Stream<List<int>>.value(_transparentPng).listen(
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
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}
