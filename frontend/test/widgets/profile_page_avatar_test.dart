import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/routing/app_router.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/core/routing/route_session.dart';
import 'package:aveli/data/models/profile.dart';
import 'package:aveli/data/repositories/profile_repository.dart';
import 'package:aveli/features/assessments/application/assessment_presentation_provider.dart';
import 'package:aveli/features/profile/application/badges_providers.dart';
import 'package:aveli/features/profile/application/notification_preferences_providers.dart';
import 'package:aveli/features/profile/data/badge_models.dart';
import 'package:aveli/features/profile/data/badges_api.dart';
import 'package:aveli/features/profile/data/notification_preferences_api.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/features/community/presentation/profile_page.dart';
import 'package:aveli/features/courses/application/course_providers.dart'
    as courses_front;
import 'package:aveli/features/media/application/profile_avatar_upload_controller.dart';
import 'package:aveli/features/media/application/media_providers.dart';
import 'package:aveli/features/media/data/media_pipeline_repository.dart';
import 'package:aveli/features/media/data/profile_avatar_repository.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';
import 'package:aveli/features/payments/data/teacher_session_providers.dart';

import '../features/profile/badge_test_fixtures.dart';

const _entryState = EntryState(
  canEnterApp: true,
  onboardingState: 'completed',
  onboardingCompleted: true,
  membershipActive: true,
  needsOnboarding: false,
  needsPayment: false,
  role: 'learner',
);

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

final _avatarBytes = base64Decode(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNgYAAAAAMAASsJTYQAAAAASUVORK5CYII=',
);
const _avatarPicker = ValueKey('profile-avatar-picker');
const _subscriptionManagementPage = ValueKey('subscription-management-page');
const _homeFallbackPage = ValueKey('home-fallback-page');

Profile _profile({String? avatarMediaId, String? photoUrl}) {
  return Profile(
    id: 'user-1',
    email: 'demo-b4c9a28@example.invalid',
    createdAt: DateTime.utc(2024, 1, 1),
    updatedAt: DateTime.utc(2024, 1, 1),
    displayName: 'Aveli User',
    bio: 'Bio',
    avatarMediaId: avatarMediaId,
    photoUrl: photoUrl,
  );
}

class _FakeProfileRepository implements ProfileRepository {
  _FakeProfileRepository(this.profile);

  Profile profile;
  int updateCalls = 0;

  @override
  Future<Profile?> getMe() async => profile;

  @override
  Future<Profile> updateMe({String? displayName, String? bio}) async {
    updateCalls += 1;
    profile = profile.copyWith(displayName: displayName, bio: bio);
    return profile;
  }
}

class _FakeAuthController extends AuthController {
  _FakeAuthController(this.profileRepository)
    : super(_FakeAuthRepository(), AuthHttpObserver()) {
    state = AuthState(
      profile: profileRepository.profile,
      entryState: _entryState,
      hasStoredToken: true,
    );
  }

  final _FakeProfileRepository profileRepository;
  int loadSessionCalls = 0;
  int refreshProfileProjectionCalls = 0;

  @override
  Future<void> loadSession({bool hydrateProfile = true}) async {
    loadSessionCalls += 1;
    state = state.copyWith(profile: profileRepository.profile);
  }

  @override
  void refreshProfileProjection(Profile profile) {
    refreshProfileProjectionCalls += 1;
    state = state.copyWith(profile: profile);
  }
}

class _FakeAuthRepository implements AuthRepository {
  @override
  Future<Profile> login({required String email, required String password}) {
    throw UnsupportedError('Not used by this test');
  }

  @override
  Future<Profile> register({required String email, required String password}) {
    throw UnsupportedError('Not used by this test');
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
    throw UnsupportedError('Not used by this test');
  }

  @override
  Future<void> sendVerificationEmail(String email) {
    throw UnsupportedError('Not used by this test');
  }

  @override
  Future<void> verifyEmail(String token) {
    throw UnsupportedError('Not used by this test');
  }

  @override
  Future<void> requestPasswordReset(String email) {
    throw UnsupportedError('Not used by this test');
  }

  @override
  Future<void> resetPassword({
    required String newPassword,
    required String token,
  }) {
    throw UnsupportedError('Not used by this test');
  }

  @override
  Future<Profile> getCurrentProfile() {
    throw UnsupportedError('Not used by this test');
  }

  @override
  Future<Profile> createProfile({required String displayName, String? bio, String? profileNoticeTextVersion}) {
    throw UnsupportedError('Not used by this test');
  }

  @override
  Future<Profile> completeWelcome() {
    throw UnsupportedError('Not used by this test');
  }

  @override
  Future<void> redeemReferral({required String code}) {
    throw UnsupportedError('Not used by this test');
  }

  @override
  Future<void> redeemInvitation({required String code}) {
    throw UnsupportedError('Not used by this test');
  }

  @override
  Future<InvitationEntryResponse> getInvitationEntryState(String token) {
    throw UnsupportedError('Not used by this test');
  }

  @override
  Future<void> logout() async {}

  @override
  Future<String?> currentToken() async => 'token';
}

class _FakeProfileAvatarRepository implements ProfileAvatarRepository {
  _FakeProfileAvatarRepository(this.profileRepository);

  final _FakeProfileRepository profileRepository;
  final calls = <String>[];
  Completer<void>? uploadGate;
  bool failOnComplete = false;
  List<String> statusStates = <String>['ready'];
  int _statusIndex = 0;

  @override
  Future<MediaUploadTarget> initUpload({
    required String filename,
    required String mimeType,
    required int sizeBytes,
  }) async {
    calls.add('init:$filename:$mimeType:$sizeBytes');
    return MediaUploadTarget(
      mediaId: 'media-1',
      uploadSessionId: 'session-1',
      uploadEndpoint: '/api/media-assets/media-1/upload-bytes',
      expiresAt: DateTime.utc(2024, 1, 1, 1),
    );
  }

  @override
  Future<void> uploadBytes({
    required MediaUploadTarget target,
    required Uint8List bytes,
    required String contentType,
    ProgressCallback? onSendProgress,
    CancelToken? cancelToken,
  }) async {
    calls.add('upload:${target.uploadEndpoint}:$contentType:${bytes.length}');
    onSendProgress?.call(bytes.length, bytes.length);
    await uploadGate?.future;
  }

  @override
  Future<MediaStatus> completeUpload({required String mediaAssetId}) async {
    calls.add('complete:$mediaAssetId');
    if (failOnComplete) {
      throw StateError('technical upload failure');
    }
    return MediaStatus(mediaId: mediaAssetId, state: 'uploaded');
  }

  @override
  Future<MediaStatus> fetchStatus({required String mediaAssetId}) async {
    calls.add('status:$mediaAssetId');
    final state =
        statusStates[_statusIndex < statusStates.length
            ? _statusIndex
            : statusStates.length - 1];
    _statusIndex += 1;
    return MediaStatus(mediaId: mediaAssetId, state: state);
  }

  @override
  Future<Profile> attachAvatar({required String mediaAssetId}) async {
    calls.add('attach:$mediaAssetId');
    profileRepository.profile = profileRepository.profile.copyWith(
      avatarMediaId: mediaAssetId,
      photoUrl: '/api/runtime-media/avatar/$mediaAssetId',
    );
    return profileRepository.profile;
  }
}

final _profileNavigationRouterProvider = Provider<GoRouter>((ref) {
  final notifier = ref.watch(appRouterNotifierProvider);
  final router = GoRouter(
    initialLocation: RoutePath.profile,
    refreshListenable: notifier,
    redirect: (context, state) => notifier.handleRedirect(state),
    routes: [
      GoRoute(
        path: RoutePath.landingRoot,
        name: AppRoute.landingRoot,
        builder: (context, _) => const SizedBox.shrink(),
      ),
      GoRoute(
        path: RoutePath.home,
        name: AppRoute.home,
        builder: (context, _) => const SizedBox(key: _homeFallbackPage),
      ),
      GoRoute(
        path: RoutePath.profile,
        name: AppRoute.profile,
        builder: (context, _) => const ProfilePage(),
      ),
      GoRoute(
        path: RoutePath.profileSubscription,
        name: AppRoute.profileSubscription,
        builder: (context, _) =>
            const SizedBox(key: _subscriptionManagementPage),
      ),
      GoRoute(
        path: RoutePath.courseCatalog,
        name: AppRoute.courseCatalog,
        builder: (context, _) => const SizedBox.shrink(),
      ),
      GoRoute(
        path: RoutePath.forgotPassword,
        name: AppRoute.forgotPassword,
        builder: (context, _) => const SizedBox.shrink(),
      ),
      GoRoute(
        path: RoutePath.studio,
        name: AppRoute.studio,
        builder: (context, _) => const SizedBox.shrink(),
      ),
    ],
  );
  ref.onDispose(router.dispose);
  return router;
});

class _ProfileNavigationHarness extends ConsumerWidget {
  const _ProfileNavigationHarness();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    return MaterialApp.router(
      routerConfig: ref.watch(_profileNavigationRouterProvider),
    );
  }
}

Future<void> _pumpProfilePage(
  WidgetTester tester, {
  required _FakeProfileRepository profileRepository,
  required _FakeAuthController authController,
  required _FakeProfileAvatarRepository avatarRepository,
  ProfileAvatarPicker? picker,
  AppConfig appConfig = const AppConfig(
    apiBaseUrl: 'http://127.0.0.1:8080',
    subscriptionsEnabled: false,
  ),
  int avatarReadyPollAttempts = profileAvatarReadyPollAttempts,
  Duration avatarReadyPollInterval = profileAvatarReadyPollInterval,
}) async {
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        authControllerProvider.overrideWith((ref) => authController),
        profileRepositoryProvider.overrideWithValue(profileRepository),
        profileAvatarPickerProvider.overrideWithValue(
          picker ??
              () async => ProfileAvatarUploadFile(
                name: 'avatar.png',
                mimeType: 'image/png',
                bytes: _avatarBytes,
              ),
        ),
        profileAvatarRepositoryProvider.overrideWithValue(avatarRepository),
        profileAvatarUploadControllerProvider.overrideWithValue(
          ProfileAvatarUploadController(
            repository: avatarRepository,
            readyPollAttempts: avatarReadyPollAttempts,
            readyPollInterval: avatarReadyPollInterval,
          ),
        ),
        bookingEntryOpenProvider.overrideWith((ref) async => false),
        courses_front.myCoursesProvider.overrideWith((ref) async => const []),
        appRenderInputsProvider.overrideWith((ref) async => _testRenderInputs),
        badgesApiProvider.overrideWithValue(_StubBadgesApi()),
        assessmentPresentationTextsProvider.overrideWith(
          (ref) async => badgeNeutralFixture(),
        ),
        notificationPreferencesApiProvider.overrideWithValue(
          _StubNotificationPreferencesApi(),
        ),
        appConfigProvider.overrideWithValue(appConfig),
      ],
      child: const MaterialApp(home: ProfilePage()),
    ),
  );
  await tester.pump();
}

class _StubBadgesApi implements BadgesApi {
  @override
  Future<CredentialBadgesProjection?> fetch() async => null;

  @override
  Future<CredentialVisibilityDecisionResult> decide(
    CredentialVisibilityDecisionRequest request,
  ) async {
    throw StateError('not under test');
  }
}

class _StubNotificationPreferencesApi implements NotificationPreferencesApi {
  @override
  Future<NotificationPreferencesSurface> fetch() async =>
      const NotificationPreferencesSurface(items: [], textBundles: []);

  @override
  Future<NotificationPreferenceRecord> setChannel({
    required String type,
    required NotificationChannel channel,
    required bool enabled,
  }) async {
    throw StateError('not under test');
  }
}

Future<GoRouter> _pumpProfileNavigationHarness(
  WidgetTester tester, {
  required _FakeProfileRepository profileRepository,
  required _FakeAuthController authController,
  required _FakeProfileAvatarRepository avatarRepository,
}) async {
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        routeSessionSnapshotProvider.overrideWithValue(
          const RouteSessionSnapshot(
            entryState: _entryState,
            isEntryStateLoading: false,
          ),
        ),
        authControllerProvider.overrideWith((ref) => authController),
        profileRepositoryProvider.overrideWithValue(profileRepository),
        profileAvatarPickerProvider.overrideWithValue(
          () async => ProfileAvatarUploadFile(
            name: 'avatar.png',
            mimeType: 'image/png',
            bytes: _avatarBytes,
          ),
        ),
        profileAvatarRepositoryProvider.overrideWithValue(avatarRepository),
        bookingEntryOpenProvider.overrideWith((ref) async => false),
        courses_front.myCoursesProvider.overrideWith((ref) async => const []),
        appRenderInputsProvider.overrideWith((ref) async => _testRenderInputs),
        badgesApiProvider.overrideWithValue(_StubBadgesApi()),
        assessmentPresentationTextsProvider.overrideWith(
          (ref) async => badgeNeutralFixture(),
        ),
        notificationPreferencesApiProvider.overrideWithValue(
          _StubNotificationPreferencesApi(),
        ),
        appConfigProvider.overrideWithValue(
          const AppConfig(
            apiBaseUrl: 'http://127.0.0.1:8080',
            subscriptionsEnabled: false,
          ),
        ),
      ],
      child: const _ProfileNavigationHarness(),
    ),
  );
  await tester.pump();

  final container = ProviderScope.containerOf(
    tester.element(find.byType(_ProfileNavigationHarness)),
  );
  return container.read(_profileNavigationRouterProvider);
}

void _invokeAvatarPicker(WidgetTester tester) {
  final picker = tester.widget<InkWell>(find.byKey(_avatarPicker));
  expect(picker.onTap, isNotNull);
  picker.onTap!.call();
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

  testWidgets(
    'profile exposes subscription management without account deletion',
    (tester) async {
      final profileRepository = _FakeProfileRepository(_profile());
      final authController = _FakeAuthController(profileRepository);
      final avatarRepository = _FakeProfileAvatarRepository(profileRepository);

      await _pumpProfilePage(
        tester,
        profileRepository: profileRepository,
        authController: authController,
        avatarRepository: avatarRepository,
      );

      expect(find.text('Hantera abonnemang'), findsOneWidget);
      expect(find.text('Ta bort konto'), findsNothing);
    },
  );

  testWidgets(
    'free learner iOS profile keeps basics and legal links without economy surfaces',
    (tester) async {
      final profileRepository = _FakeProfileRepository(_profile());
      final authController = _FakeAuthController(profileRepository);
      final avatarRepository = _FakeProfileAvatarRepository(profileRepository);

      await _pumpProfilePage(
        tester,
        profileRepository: profileRepository,
        authController: authController,
        avatarRepository: avatarRepository,
        appConfig: const AppConfig(
          apiBaseUrl: 'http://127.0.0.1:8080',
          subscriptionsEnabled: false,
          releasePosture: 'free_learner',
          iosRuntime: true,
          accountDeletionFrontendEnabled: true,
        ),
      );

      expect(find.text('Din profil'), findsOneWidget);
      expect(find.text('demo-b4c9a28@example.invalid'), findsOneWidget);
      expect(find.text('Terms of Service'), findsOneWidget);
      expect(find.text('Privacy Policy'), findsOneWidget);
      expect(find.text('Data Deletion'), findsOneWidget);
      expect(find.text('Ta bort konto'), findsOneWidget);
      expect(find.text('Hantera abonnemang'), findsNothing);
      expect(find.textContaining('medlemskap'), findsNothing);
      expect(find.textContaining('betal'), findsNothing);
      expect(find.textContaining('Aveli-Pro'), findsNothing);
      expect(find.textContaining('Mina tjänster'), findsNothing);
      expect(find.textContaining('sälja tjänster'), findsNothing);
      expect(find.textContaining('potentiella kunder'), findsNothing);
      expect(find.textContaining('Studio'), findsNothing);
    },
  );

  testWidgets(
    'profile subscription card opens management route without home fallback',
    (tester) async {
      final profileRepository = _FakeProfileRepository(_profile());
      final authController = _FakeAuthController(profileRepository);
      final avatarRepository = _FakeProfileAvatarRepository(profileRepository);

      final router = await _pumpProfileNavigationHarness(
        tester,
        profileRepository: profileRepository,
        authController: authController,
        avatarRepository: avatarRepository,
      );

      await tester.ensureVisible(find.text('Hantera abonnemang'));
      await tester.pumpAndSettle();
      await tester.tap(find.text('Hantera abonnemang'));
      await tester.pumpAndSettle();

      expect(
        router.routeInformationProvider.value.uri.path,
        RoutePath.profileSubscription,
      );
      expect(find.byKey(_subscriptionManagementPage), findsOneWidget);
      expect(find.byKey(_homeFallbackPage), findsNothing);
    },
  );

  testWidgets('profile save refreshes projection without session bootstrap', (
    tester,
  ) async {
    final profileRepository = _FakeProfileRepository(_profile());
    final authController = _FakeAuthController(profileRepository);
    final avatarRepository = _FakeProfileAvatarRepository(profileRepository);

    await _pumpProfilePage(
      tester,
      profileRepository: profileRepository,
      authController: authController,
      avatarRepository: avatarRepository,
    );

    await tester.tap(find.byIcon(Icons.edit_outlined));
    await tester.pump();
    await tester.enterText(find.byType(TextField).first, 'Updated User');
    await tester.enterText(find.byType(TextField).at(1), 'Updated bio');
    final saveButton = find.text('Spara');
    await tester.ensureVisible(saveButton);
    await tester.tap(saveButton);
    await tester.pumpAndSettle();

    expect(profileRepository.updateCalls, 1);
    expect(authController.refreshProfileProjectionCalls, 1);
    expect(authController.loadSessionCalls, 0);
    expect(authController.state.entryState, _entryState);
    expect(authController.state.profile?.displayName, 'Updated User');
    expect(authController.state.profile?.bio, 'Updated bio');
    expect(find.text('Updated User'), findsOneWidget);
    expect(find.text('Profilen uppdaterad.'), findsOneWidget);
  });

  testWidgets('profile avatar tap uses shared canonical upload chain', (
    tester,
  ) async {
    final profileRepository = _FakeProfileRepository(_profile());
    final authController = _FakeAuthController(profileRepository);
    final avatarRepository = _FakeProfileAvatarRepository(profileRepository);

    await _pumpProfilePage(
      tester,
      profileRepository: profileRepository,
      authController: authController,
      avatarRepository: avatarRepository,
    );

    _invokeAvatarPicker(tester);
    await tester.pumpAndSettle();

    expect(avatarRepository.calls, [
      'init:avatar.png:image/png:${_avatarBytes.length}',
      'upload:/api/media-assets/media-1/upload-bytes:image/png:${_avatarBytes.length}',
      'complete:media-1',
      'status:media-1',
      'attach:media-1',
    ]);
    expect(authController.refreshProfileProjectionCalls, 1);
    expect(authController.loadSessionCalls, 0);
    expect(profileRepository.updateCalls, 0);
    expect(find.text('Profilbilden är sparad.'), findsWidgets);
    expect(find.byTooltip('Byt profilbild'), findsOneWidget);
  });

  testWidgets('profile avatar busy state blocks repeated interaction', (
    tester,
  ) async {
    final profileRepository = _FakeProfileRepository(_profile());
    final authController = _FakeAuthController(profileRepository);
    final avatarRepository = _FakeProfileAvatarRepository(profileRepository)
      ..uploadGate = Completer<void>();
    var pickerCalls = 0;

    await _pumpProfilePage(
      tester,
      profileRepository: profileRepository,
      authController: authController,
      avatarRepository: avatarRepository,
      picker: () async {
        pickerCalls += 1;
        return ProfileAvatarUploadFile(
          name: 'avatar.png',
          mimeType: 'image/png',
          bytes: _avatarBytes,
        );
      },
    );

    _invokeAvatarPicker(tester);
    for (var i = 0; i < 10; i += 1) {
      await tester.pump();
      if (avatarRepository.calls.any((call) => call.startsWith('upload:'))) {
        break;
      }
    }
    await tester.pump();

    expect(find.text('Laddar upp profilbild...'), findsOneWidget);
    expect(tester.widget<InkWell>(find.byKey(_avatarPicker)).onTap, isNull);

    expect(pickerCalls, 1);
    expect(
      avatarRepository.calls.where((call) => call.startsWith('init:')),
      hasLength(1),
    );

    avatarRepository.uploadGate!.complete();
    await tester.pumpAndSettle();

    expect(authController.refreshProfileProjectionCalls, 1);
    expect(authController.loadSessionCalls, 0);
  });

  testWidgets(
    'profile avatar processing timeout remains pending after upload success',
    (tester) async {
      final profileRepository = _FakeProfileRepository(_profile());
      final authController = _FakeAuthController(profileRepository);
      final avatarRepository = _FakeProfileAvatarRepository(profileRepository)
        ..statusStates = <String>['uploaded', 'processing'];

      await _pumpProfilePage(
        tester,
        profileRepository: profileRepository,
        authController: authController,
        avatarRepository: avatarRepository,
        avatarReadyPollAttempts: 2,
        avatarReadyPollInterval: Duration.zero,
      );

      _invokeAvatarPicker(tester);
      await tester.pumpAndSettle();

      expect(avatarRepository.calls, [
        'init:avatar.png:image/png:${_avatarBytes.length}',
        'upload:/api/media-assets/media-1/upload-bytes:image/png:${_avatarBytes.length}',
        'complete:media-1',
        'status:media-1',
        'status:media-1',
      ]);
      expect(find.text(profileAvatarProcessingPendingStatus), findsWidgets);
      expect(find.text('Profilbilden kunde inte sparas.'), findsNothing);
      expect(find.text('Försök igen eller välj en annan bild.'), findsNothing);
      expect(
        find.text('Kunde inte spara profilbilden. Försök igen.'),
        findsNothing,
      );
      expect(authController.refreshProfileProjectionCalls, 0);
      expect(authController.loadSessionCalls, 0);
      expect(profileRepository.updateCalls, 0);
      expect(
        tester.widget<InkWell>(find.byKey(_avatarPicker)).onTap,
        isNotNull,
      );
    },
  );

  testWidgets('profile avatar media failure still shows Swedish retry copy', (
    tester,
  ) async {
    final profileRepository = _FakeProfileRepository(_profile());
    final authController = _FakeAuthController(profileRepository);
    final avatarRepository = _FakeProfileAvatarRepository(profileRepository)
      ..statusStates = <String>['failed'];

    await _pumpProfilePage(
      tester,
      profileRepository: profileRepository,
      authController: authController,
      avatarRepository: avatarRepository,
      avatarReadyPollAttempts: 2,
      avatarReadyPollInterval: Duration.zero,
    );

    _invokeAvatarPicker(tester);
    await tester.pumpAndSettle();

    expect(avatarRepository.calls, [
      'init:avatar.png:image/png:${_avatarBytes.length}',
      'upload:/api/media-assets/media-1/upload-bytes:image/png:${_avatarBytes.length}',
      'complete:media-1',
      'status:media-1',
    ]);
    expect(find.text('Profilbilden kunde inte sparas.'), findsOneWidget);
    expect(find.text('Försök igen eller välj en annan bild.'), findsOneWidget);
    expect(
      find.text('Kunde inte spara profilbilden. Försök igen.'),
      findsOneWidget,
    );
    expect(authController.refreshProfileProjectionCalls, 0);
    expect(authController.loadSessionCalls, 0);
    expect(profileRepository.updateCalls, 0);
  });

  testWidgets('profile avatar failure shows Swedish retry copy', (
    tester,
  ) async {
    final profileRepository = _FakeProfileRepository(_profile());
    final authController = _FakeAuthController(profileRepository);
    final avatarRepository = _FakeProfileAvatarRepository(profileRepository)
      ..failOnComplete = true;

    await _pumpProfilePage(
      tester,
      profileRepository: profileRepository,
      authController: authController,
      avatarRepository: avatarRepository,
    );

    _invokeAvatarPicker(tester);
    await tester.pumpAndSettle();

    expect(find.text('Profilbilden kunde inte sparas.'), findsOneWidget);
    expect(find.text('Försök igen eller välj en annan bild.'), findsOneWidget);
    expect(
      find.text('Kunde inte spara profilbilden. Försök igen.'),
      findsOneWidget,
    );
    expect(authController.refreshProfileProjectionCalls, 0);
    expect(authController.loadSessionCalls, 0);
    expect(profileRepository.updateCalls, 0);
  });
}

final Uint8List _transparentImageBytes = Uint8List.fromList(_avatarBytes);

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
