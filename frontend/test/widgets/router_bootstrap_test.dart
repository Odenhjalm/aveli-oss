import 'package:aveli/features/pro/member/pro_decision_notices.dart';
import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:aveli/core/bootstrap/boot_log.dart';
import 'package:aveli/core/bootstrap/firebase_bootstrap.dart';
import 'package:aveli/core/env/env_state.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/notifications/push_device_registrar.dart';
import 'package:aveli/data/models/profile.dart';
import 'package:aveli/data/models/service.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/features/community/data/notifications_repository.dart';
import 'package:aveli/features/auth/presentation/login_page.dart';
import 'package:aveli/features/community/application/community_providers.dart';
import 'package:aveli/features/community/presentation/profile_page.dart';
import 'package:aveli/features/courses/application/course_providers.dart'
    as courses_front;
import 'package:aveli/features/courses/data/courses_repository.dart';
import 'package:aveli/features/discovery/application/discovery_providers.dart';
import 'package:aveli/features/discovery/data/discovery_repository.dart';
import 'package:aveli/features/home/application/home_audio_controller.dart';
import 'package:aveli/features/home/application/home_audio_session_controller.dart';
import 'package:aveli/features/home/application/home_entry_view_provider.dart';
import 'package:aveli/features/home/data/home_audio_repository.dart';
import 'package:aveli/features/home/data/home_entry_view_repository.dart';
import 'package:aveli/features/home/presentation/home_dashboard_page.dart';
import 'package:aveli/features/home/presentation/widgets/home_audio_section.dart';
import 'package:aveli/features/landing/application/landing_providers.dart'
    as landing;
import 'package:aveli/features/onboarding/onboarding_profile_page.dart';
import 'package:aveli/features/onboarding/data/onboarding_diagnostics.dart';
import 'package:aveli/features/onboarding/data/profile_notice.dart';
import 'package:aveli/features/payments/presentation/subscribe_screen.dart';
import 'package:aveli/features/profile/application/badges_providers.dart';
import 'package:aveli/features/profile/data/badge_models.dart';
import 'package:aveli/features/profile/data/badges_api.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';
import 'package:aveli/shared/media/runtime/ambient_media_runtime_controller.dart';
import 'package:aveli/shared/media/runtime/ambient_media_shell_host.dart';
import 'package:aveli/shared/utils/resolved_media_contract.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/main.dart';
import 'package:aveli/shared/utils/backend_assets.dart';
import '../helpers/backend_asset_resolver_stub.dart';
import '../helpers/fake_home_audio_engine.dart';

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

class _EmptyProfileBadgesApi implements BadgesApi {
  @override
  Future<CredentialBadgesProjection?> fetch() async => null;

  @override
  Future<CredentialVisibilityDecisionResult> decide(
    CredentialVisibilityDecisionRequest request,
  ) =>
      throw StateError('The routing fixture has no badge visibility decision.');
}

const _testRenderInputs = AppRenderInputs(
  brand: BrandRenderInputs(
    logo: BrandLogoRenderInput(resolvedUrl: 'https://assets.test/logo.png'),
  ),
  ui: UiRenderInputs(
    backgrounds: UiBackgroundRenderInputs(
      defaultBackground: UiBackgroundRenderInput(
        resolvedUrl: 'https://assets.test/background.jpg',
      ),
      lesson: UiBackgroundRenderInput(
        resolvedUrl: 'https://assets.test/lesson.jpg',
      ),
      observatory: UiBackgroundRenderInput(
        resolvedUrl: 'https://assets.test/observatory.jpg',
      ),
    ),
  ),
);

class _FakeAuthController extends AuthController {
  _FakeAuthController(AuthState initialState)
    : super(
        _FakeAuthRepository(
          profile: initialState.profile,
          token: initialState.profile != null || initialState.hasStoredToken
              ? 'token'
              : null,
        ),
        AuthHttpObserver(),
      ) {
    state = initialState;
  }

  @override
  Future<void> loadSession({bool hydrateProfile = true}) async {}
}

class _FakeAuthRepository implements AuthRepository {
  _FakeAuthRepository({this.profile, this.token});

  final Profile? profile;
  final String? token;

  @override
  Future<Profile> login({required String email, required String password}) {
    throw UnsupportedError('Not implemented in tests');
  }

  @override
  Future<Profile> register({required String email, required String password}) {
    throw UnsupportedError('Not implemented in tests');
  }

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
  }) {
    throw UnsupportedError('Not implemented in tests');
  }

  @override
  Future<void> sendVerificationEmail(String email) {
    throw UnsupportedError('Not implemented in tests');
  }

  @override
  Future<void> verifyEmail(String token) {
    throw UnsupportedError('Not implemented in tests');
  }

  @override
  Future<void> requestPasswordReset(String email) {
    throw UnsupportedError('Not implemented in tests');
  }

  @override
  Future<void> resetPassword({
    required String newPassword,
    required String token,
  }) {
    throw UnsupportedError('Not implemented in tests');
  }

  @override
  Future<Profile> getCurrentProfile() async {
    if (profile == null) {
      throw UnsupportedError('No profile available for test');
    }
    return profile!;
  }

  @override
  Future<Profile> createProfile({
    required String displayName,
    String? bio,
    String? profileNoticeTextVersion,
  }) => throw UnsupportedError('Not implemented in tests');

  @override
  Future<Profile> completeWelcome() =>
      throw UnsupportedError('Not implemented in tests');

  @override
  Future<void> redeemReferral({required String code}) =>
      throw UnsupportedError('Not implemented in tests');

  @override
  Future<void> redeemInvitation({required String code}) =>
      throw UnsupportedError('Not implemented in tests');

  @override
  Future<InvitationEntryResponse> getInvitationEntryState(String token) =>
      throw UnsupportedError('Not implemented in tests');

  @override
  Future<void> logout() async {}

  @override
  Future<String?> currentToken() async => token;
}

class _RecordingPushDeviceRegistrar extends PushDeviceRegistrar {
  _RecordingPushDeviceRegistrar()
    : super(
        _UnusedNotificationsRepository(),
        const FirebaseBootstrapState.skipped(),
      );

  int registerStarts = 0;
  bool _started = false;

  @override
  Future<void> registerCurrentDevice() async {
    if (_started) return;
    _started = true;
    registerStarts += 1;
  }
}

class _UnusedNotificationsRepository implements NotificationsRepository {
  @override
  Future<void> deactivateDevice(String id) {
    throw UnsupportedError('Not used in tests');
  }

  @override
  Future<NotificationHeaderItem> markRead(String id) {
    throw UnsupportedError('Not used in tests');
  }

  @override
  Future<NotificationsReadModel> myNotifications() {
    throw UnsupportedError('Not used in tests');
  }

  @override
  Future<List<ProDecisionNotice>> proDecisions() {
    throw UnsupportedError('Not used in tests');
  }

  @override
  Future<DeviceRegistration> registerDevice({
    required String pushToken,
    required String platform,
  }) {
    throw UnsupportedError('Not used in tests');
  }
}

class _PendingHomeAudioRepository implements HomeAudioRepository {
  _PendingHomeAudioRepository(this._pending);

  final Future<HomeAudioFeedPayload> _pending;
  int fetchCount = 0;

  @override
  Future<HomeAudioFeedPayload> fetchHomeAudio({int limit = 30}) {
    return fetchHomeAudioWithMetadata(
      limit: limit,
    ).then((read) => read.payload);
  }

  @override
  Future<HomeAudioFeedRead> fetchHomeAudioWithMetadata({int limit = 30}) {
    fetchCount += 1;
    return _pending.then(
      (payload) => HomeAudioFeedRead(
        payload: payload,
        statusCode: null,
        backendRequestId: null,
        backendDurationMs: null,
        dioRoundTripMs: 0,
        payloadBytes: null,
        contentLengthBytes: null,
        transferSizeBytes: null,
        transferSizeSource: 'unavailable',
      ),
    );
  }
}

const _testHomeplayerLogo = HomePlayerLogoSet(
  closed: HomePlayerLogoAsset(
    assetKey: 'homeplayer_logo_closed',
    resolvedUrl:
        'https://storage.test/storage/v1/object/public/public-media/home-player/logos/v1/homeplayer_logo_closed.png',
  ),
  open: HomePlayerLogoAsset(
    assetKey: 'homeplayer_logo_open',
    resolvedUrl:
        'https://storage.test/storage/v1/object/public/public-media/home-player/logos/v1/homeplayer_logo_open.png',
  ),
);

HomeAudioFeedPayload _readyHomeAudioPayload() {
  return HomeAudioFeedPayload(
    homeplayerLogo: _testHomeplayerLogo,
    items: [
      HomeAudioFeedItem(
        sourceType: HomeAudioSourceType.directUpload,
        title: 'Fast Start',
        teacherId: 'teacher-1',
        createdAt: DateTime.utc(2026, 4, 22, 10),
        media: const ResolvedMediaData(
          mediaId: 'media-fast-start',
          state: 'ready',
          resolvedUrl: 'https://cdn.test/audio/fast-start.mp3',
        ),
      ),
    ],
  );
}

List<Override> _commonOverrides(AuthState authState) {
  return [
    onboardingDiagnosticSenderProvider.overrideWithValue((_) async {}),
    profileNoticeProvider.overrideWith(
      (ref) async => const ProfileNotice(
        textVersion: 'router-fixture',
        title: 'Profile information',
        body: 'Synthetic information supplied by the backend.',
      ),
    ),
    envInfoProvider.overrideWith((ref) => envInfoOk),
    authControllerProvider.overrideWith(
      (ref) => _FakeAuthController(authState),
    ),
    appConfigProvider.overrideWithValue(
      const AppConfig(
        apiBaseUrl: 'http://localhost',
        subscriptionsEnabled: false,
      ),
    ),
    backendAssetResolverProvider.overrideWith(
      (ref) => TestBackendAssetResolver(),
    ),
    appRenderInputsProvider.overrideWith((ref) async => _testRenderInputs),
    landing.popularCoursesProvider.overrideWith(
      (ref) =>
          Future.value(const landing.LandingSection<CourseSummary>(items: [])),
    ),
    discoveryFeedProvider(DiscoveryFeedSurface.home).overrideWith(
      (ref) async => DiscoveryFeed.empty(DiscoveryFeedSurface.home),
    ),
    communityServicesProvider.overrideWith(
      (ref) => Future.value(const <Service>[]),
    ),
  ];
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
    HttpOverrides.global = previousHttpOverrides;
  });

  testWidgets('unauthenticated users land on login first', (tester) async {
    await tester.pumpWidget(
      ProviderScope(
        overrides: _commonOverrides(const AuthState()),
        child: const AveliApp(),
      ),
    );

    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));

    expect(find.byType(LoginPage), findsOneWidget);
    expect(find.byType(HomeDashboardPage), findsNothing);
  });

  testWidgets('profile-only users land on login without backend entry truth', (
    tester,
  ) async {
    final profile = Profile(
      id: 'user-1',
      email: 'demo-b4c9a28@example.invalid',
      createdAt: DateTime.utc(2024, 1, 1),
      updatedAt: DateTime.utc(2024, 1, 1),
      displayName: 'Test User',
    );

    final authedState = AuthState(profile: profile, isLoading: false);

    await tester.pumpWidget(
      ProviderScope(
        overrides: _commonOverrides(authedState),
        child: const AveliApp(),
      ),
    );

    await tester.pump();
    expect(find.byType(LoginPage), findsOneWidget);
    await tester.pump(const Duration(milliseconds: 50));

    expect(find.byType(HomeDashboardPage), findsNothing);
    expect(find.byType(LoginPage), findsOneWidget);
  });

  testWidgets('backend entry truth routes completed users to home', (
    tester,
  ) async {
    BootLog.resetForTesting();
    const entryState = EntryState(
      canEnterApp: true,
      onboardingState: 'completed',
      onboardingCompleted: true,
      membershipActive: true,
      needsOnboarding: false,
      needsPayment: false,
      role: 'learner',
    );

    await tester.pumpWidget(
      ProviderScope(
        overrides: _commonOverrides(const AuthState(entryState: entryState)),
        child: const AveliApp(),
      ),
    );

    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));

    expect(find.byType(HomeDashboardPage), findsOneWidget);
    expect(find.byType(LoginPage), findsNothing);
    final events = BootLog.eventsSnapshot();
    final protectedComplete = events.firstWhere(
      (event) =>
          event['event_name'] ==
          'boot.router.protected_home_resolution_complete',
      orElse: () => fail('missing protected Home route resolution complete'),
    );
    final homeMount = events.firstWhere(
      (event) => event['event_name'] == 'boot.home_mount',
      orElse: () => fail('missing Home mount event'),
    );
    expect(
      protectedComplete['sequence'] as int,
      lessThan(homeMount['sequence'] as int),
    );
  });

  testWidgets('push registration waits while entry state is unresolved', (
    tester,
  ) async {
    final pushRegistrar = _RecordingPushDeviceRegistrar();

    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          ..._commonOverrides(
            const AuthState(hasStoredToken: true, isLoading: true),
          ),
          pushDeviceRegistrarProvider.overrideWithValue(pushRegistrar),
        ],
        child: const AveliApp(),
      ),
    );

    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));

    expect(pushRegistrar.registerStarts, 0);
    expect(find.byType(HomeDashboardPage), findsNothing);
  });

  testWidgets(
    'push registration waits for home audio readiness without refetching audio',
    (tester) async {
      const entryState = EntryState(
        canEnterApp: true,
        onboardingState: 'completed',
        onboardingCompleted: true,
        membershipActive: true,
        needsOnboarding: false,
        needsPayment: false,
        role: 'learner',
      );
      final pushRegistrar = _RecordingPushDeviceRegistrar();
      final audioCompleter = Completer<HomeAudioFeedPayload>();
      final audioRepository = _PendingHomeAudioRepository(
        audioCompleter.future,
      );
      final engineFactory = FakeHomeAudioEngineFactory();

      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            ..._commonOverrides(
              const AuthState(entryState: entryState, hasStoredToken: true),
            ),
            pushDeviceRegistrarProvider.overrideWithValue(pushRegistrar),
            homeAudioRepositoryProvider.overrideWithValue(audioRepository),
            homeAudioEngineFactoryProvider.overrideWithValue(
              engineFactory.create,
            ),
            homeEntryViewProvider.overrideWith(
              (ref) async => HomeEntryViewPayload.empty,
            ),
            proDecisionNoticesProvider.overrideWith((ref) async => const []),
            notificationsProvider.overrideWith(
              (ref) async => const NotificationsReadModel(
                showNotificationsBar: false,
                notifications: [],
              ),
            ),
            ambientMediaRuntimeAuthGateProvider.overrideWith((ref) {
              return ref.watch(authControllerProvider).canEnterApp;
            }),
            ambientMediaShellRenderBuilderProvider.overrideWithValue(
              (context, state) => const HomeAudioSection(),
            ),
          ],
          child: const AveliApp(),
        ),
      );

      await tester.pump();
      await tester.pump(const Duration(milliseconds: 50));

      expect(find.byType(HomeDashboardPage), findsOneWidget);
      expect(find.byType(HomeAudioSection), findsOneWidget);
      expect(
        find.byKey(const ValueKey('home-audio-pending-surface')),
        findsOneWidget,
      );
      expect(audioRepository.fetchCount, 1);
      expect(pushRegistrar.registerStarts, 0);
      expect(engineFactory.createCount, 0);

      audioCompleter.complete(_readyHomeAudioPayload());
      for (var i = 0; i < 6; i += 1) {
        await tester.pump(const Duration(milliseconds: 50));
      }

      expect(
        find.byKey(const ValueKey('home-audio-player-view')),
        findsOneWidget,
      );
      expect(audioRepository.fetchCount, 1);
      expect(pushRegistrar.registerStarts, 1);
      expect(engineFactory.createCount, 1);
    },
  );

  testWidgets(
    'profile projection refresh stays on profile route without bootstrap redirect',
    (tester) async {
      const entryState = EntryState(
        canEnterApp: true,
        onboardingState: 'completed',
        onboardingCompleted: true,
        membershipActive: true,
        needsOnboarding: false,
        needsPayment: false,
        role: 'learner',
      );
      final profile = Profile(
        id: 'user-1',
        email: 'demo-b4c9a28@example.invalid',
        createdAt: DateTime.utc(2024, 1, 1),
        updatedAt: DateTime.utc(2024, 1, 1),
        displayName: 'Original User',
      );
      final authController = _FakeAuthController(
        AuthState(
          entryState: entryState,
          profile: profile,
          hasStoredToken: true,
        ),
      );

      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            envInfoProvider.overrideWith((ref) => envInfoOk),
            authControllerProvider.overrideWith((ref) => authController),
            appConfigProvider.overrideWithValue(
              const AppConfig(
                apiBaseUrl: 'http://localhost',
                subscriptionsEnabled: false,
              ),
            ),
            backendAssetResolverProvider.overrideWith(
              (ref) => TestBackendAssetResolver(),
            ),
            appRenderInputsProvider.overrideWith(
              (ref) async => _testRenderInputs,
            ),
            landing.popularCoursesProvider.overrideWith(
              (ref) => Future.value(
                const landing.LandingSection<CourseSummary>(items: []),
              ),
            ),
            discoveryFeedProvider(DiscoveryFeedSurface.home).overrideWith(
              (ref) async => DiscoveryFeed.empty(DiscoveryFeedSurface.home),
            ),
            communityServicesProvider.overrideWith(
              (ref) => Future.value(const <Service>[]),
            ),
            courses_front.myCoursesProvider.overrideWith(
              (ref) async => const [],
            ),
            badgesApiProvider.overrideWithValue(_EmptyProfileBadgesApi()),
          ],
          child: const AveliApp(),
        ),
      );

      await tester.pump();
      await tester.pump(const Duration(milliseconds: 50));
      expect(find.byType(HomeDashboardPage), findsOneWidget);

      await tester.tap(find.byTooltip('Profil'));
      await tester.pumpAndSettle();
      expect(find.byType(ProfilePage), findsOneWidget);

      authController.refreshProfileProjection(
        profile.copyWith(displayName: 'Updated User'),
      );
      await tester.pumpAndSettle();

      expect(find.byType(ProfilePage), findsOneWidget);
      expect(find.byType(HomeDashboardPage), findsNothing);
      expect(find.text('Updated User'), findsOneWidget);
    },
  );

  testWidgets('backend entry truth routes payment-needed users to payment', (
    tester,
  ) async {
    const entryState = EntryState(
      canEnterApp: false,
      onboardingState: 'completed',
      onboardingCompleted: true,
      membershipActive: false,
      needsOnboarding: false,
      needsPayment: true,
      role: 'learner',
    );

    await tester.pumpWidget(
      ProviderScope(
        overrides: _commonOverrides(const AuthState(entryState: entryState)),
        child: const AveliApp(),
      ),
    );

    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));

    expect(find.byType(MembershipCheckoutScreen), findsOneWidget);
    expect(find.byType(HomeDashboardPage), findsNothing);
  });

  testWidgets(
    'backend entry truth routes onboarding-needed users to create profile',
    (tester) async {
      const entryState = EntryState(
        canEnterApp: false,
        onboardingState: 'incomplete',
        onboardingCompleted: false,
        membershipActive: true,
        needsOnboarding: true,
        needsPayment: false,
        role: 'learner',
      );

      await tester.pumpWidget(
        ProviderScope(
          overrides: _commonOverrides(const AuthState(entryState: entryState)),
          child: const AveliApp(),
        ),
      );

      await tester.pump();
      await tester.pump(const Duration(milliseconds: 50));

      expect(find.byType(OnboardingProfilePage), findsOneWidget);
      expect(find.byType(HomeDashboardPage), findsNothing);
    },
  );

  testWidgets(
    'backend entry truth prioritizes payment before onboarding for fresh users',
    (tester) async {
      const entryState = EntryState(
        canEnterApp: false,
        onboardingState: 'incomplete',
        onboardingCompleted: false,
        membershipActive: false,
        needsOnboarding: true,
        needsPayment: true,
        role: 'learner',
      );

      await tester.pumpWidget(
        ProviderScope(
          overrides: _commonOverrides(const AuthState(entryState: entryState)),
          child: const AveliApp(),
        ),
      );

      await tester.pump();
      await tester.pump(const Duration(milliseconds: 50));

      expect(find.byType(MembershipCheckoutScreen), findsOneWidget);
      expect(find.byType(OnboardingProfilePage), findsNothing);
      expect(find.byType(HomeDashboardPage), findsNothing);
    },
  );

  testWidgets(
    'backend entry truth routes onboarding-needed users with profile to create profile',
    (tester) async {
      const entryState = EntryState(
        canEnterApp: false,
        onboardingState: 'incomplete',
        onboardingCompleted: false,
        membershipActive: true,
        needsOnboarding: true,
        needsPayment: false,
        role: 'learner',
      );
      final profile = Profile(
        id: 'user-1',
        email: 'demo-b4c9a28@example.invalid',
        createdAt: DateTime.utc(2024, 1, 1),
        updatedAt: DateTime.utc(2024, 1, 1),
        displayName: 'Test User',
      );

      await tester.pumpWidget(
        ProviderScope(
          overrides: _commonOverrides(
            AuthState(entryState: entryState, profile: profile),
          ),
          child: const AveliApp(),
        ),
      );

      await tester.pump();
      await tester.pump(const Duration(milliseconds: 50));

      expect(find.byType(OnboardingProfilePage), findsOneWidget);
      expect(find.byType(HomeDashboardPage), findsNothing);
    },
  );

  testWidgets('AppScaffold shows a home action by default', (tester) async {
    final view = tester.view;
    view.physicalSize = const Size(1200, 800);
    view.devicePixelRatio = 1.0;
    addTearDown(() {
      view.resetPhysicalSize();
      view.resetDevicePixelRatio();
    });
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          appConfigProvider.overrideWithValue(
            const AppConfig(
              apiBaseUrl: 'http://localhost',
              subscriptionsEnabled: false,
            ),
          ),
          backendAssetResolverProvider.overrideWith(
            (ref) => TestBackendAssetResolver(),
          ),
          appRenderInputsProvider.overrideWith(
            (ref) async => _testRenderInputs,
          ),
        ],
        child: const MaterialApp(
          home: AppScaffold(
            title: 'Test',
            body: SizedBox.shrink(),
            neutralBackground: true,
            logoSize: 48,
          ),
        ),
      ),
    );

    expect(find.byIcon(Icons.home_outlined), findsOneWidget);
  });
}

final Uint8List _transparentImageBytes = Uint8List.fromList(_transparentPng);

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
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}
