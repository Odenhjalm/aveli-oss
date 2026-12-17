import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/data/models/profile.dart';
import 'package:aveli/data/repositories/profile_repository.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/features/media/application/media_providers.dart';
import 'package:aveli/features/media/data/media_pipeline_repository.dart';
import 'package:aveli/features/media/data/profile_avatar_repository.dart';
import 'package:aveli/features/onboarding/data/welcome_page_projection.dart';
import 'package:aveli/features/onboarding/data/profile_notice.dart';
import 'package:aveli/features/onboarding/data/onboarding_diagnostics.dart';
import '../support/onboarding_recovery_text_fixture.dart';
import 'package:aveli/features/onboarding/onboarding_profile_page.dart';
import 'package:aveli/features/onboarding/welcome_page.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';

const _onboardingEntryState = EntryState(
  canEnterApp: false,
  onboardingState: 'incomplete',
  onboardingCompleted: false,
  membershipActive: true,
  needsOnboarding: true,
  needsPayment: false,
  role: 'learner',
  onboardingUi: recoveryTextFixture,
);

const _notice = ProfileNotice(
  textVersion: 'notice-fixture-pre',
  title: 'Profile information',
  body: 'Synthetic information supplied by the backend.',
);

final _pendingLogo = Completer<BrandLogoRenderInput>().future;
final _pendingBackground = Completer<UiBackgroundRenderInput>().future;

Profile _profile({String? displayName, String? bio}) {
  return Profile(
    id: 'user-1',
    email: 'demo-b4c9a28@example.invalid',
    createdAt: DateTime.utc(2024, 1, 1),
    updatedAt: DateTime.utc(2024, 1, 1),
    displayName: displayName,
    bio: bio,
  );
}

const _welcomeProjection = WelcomePageProjection(
  schemaVersion: welcomePageV2ProjectionVersion,
  text: WelcomePageText(
    header: 'Nu är du redo att börja din resa i Aveli.',
    supporting:
        'Välj en introduktionskurs när du vill, eller fortsätt direkt in i appen.',
    membershipValueCards: <WelcomePageTextCard>[
      WelcomePageTextCard(
        title: 'Medlemskapets rytm',
        body: 'Nya introduktionskurser publiceras regelbundet.',
      ),
    ],
    continueCta: 'Jag förstår hur Aveli fungerar',
  ),
  introCourses: WelcomeIntroCoursesProjection(
    state: 'empty',
    items: <WelcomeIntroCourseCard>[],
  ),
  specialOffer: null,
  metadata: WelcomePageMetadata(
    projectionVersion: welcomePageV2ProjectionVersion,
  ),
);

class _FakeProfileRepository implements ProfileRepository {
  _FakeProfileRepository(this.profile);

  Profile profile;
  int updateCalls = 0;
  String? savedDisplayName;
  String? savedBio;

  @override
  Future<Profile?> getMe() async => profile;

  @override
  Future<Profile> updateMe({String? displayName, String? bio}) async {
    updateCalls += 1;
    savedDisplayName = displayName;
    savedBio = bio;
    profile = profile.copyWith(displayName: displayName, bio: bio);
    return profile;
  }
}

class _FakeAuthController extends AuthController {
  _FakeAuthController(this.profileRepository)
    : super(_FakeAuthRepository(), AuthHttpObserver()) {
    state = AuthState(
      profile: profileRepository.profile,
      entryState: _onboardingEntryState,
      hasStoredToken: true,
    );
  }

  final _FakeProfileRepository profileRepository;
  int createProfileCalls = 0;
  int loadSessionCalls = 0;
  int refreshProfileProjectionCalls = 0;
  int completeWelcomeCalls = 0;
  String? savedDisplayName;
  String? savedBio;
  String? savedReferralCode;
  String? savedInvitationCode;
  String? savedNoticeTextVersion;
  Object? saveFailure;

  void awaitInitialProfile() {
    state = state.copyWith(clearProfile: true);
  }

  @override
  Future<void> createProfile({
    required String displayName,
    String? bio,
    String? referralCode,
    String? invitationCode,
    String? profileNoticeTextVersion,
  }) async {
    createProfileCalls += 1;
    if (saveFailure != null) throw saveFailure!;
    savedDisplayName = displayName;
    savedBio = bio;
    savedReferralCode = referralCode;
    savedInvitationCode = invitationCode;
    savedNoticeTextVersion = profileNoticeTextVersion;
    profileRepository.profile = profileRepository.profile.copyWith(
      displayName: displayName,
      bio: bio,
    );
    state = state.copyWith(profile: profileRepository.profile);
  }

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

  @override
  Future<void> completeWelcome() async {
    completeWelcomeCalls += 1;
  }
}

class _FakeAuthRepository implements AuthRepository {
  @override
  Future<Profile> login({required String email, required String password}) {
    throw UnsupportedError('Not implemented in this test');
  }

  @override
  Future<Profile> register({required String email, required String password}) {
    throw UnsupportedError('Not implemented in this test');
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
    throw UnsupportedError('Not implemented in this test');
  }

  @override
  Future<void> sendVerificationEmail(String email) {
    throw UnsupportedError('Not implemented in this test');
  }

  @override
  Future<void> verifyEmail(String token) {
    throw UnsupportedError('Not implemented in this test');
  }

  @override
  Future<void> requestPasswordReset(String email) {
    throw UnsupportedError('Not implemented in this test');
  }

  @override
  Future<void> resetPassword({
    required String newPassword,
    required String token,
  }) {
    throw UnsupportedError('Not implemented in this test');
  }

  @override
  Future<Profile> getCurrentProfile() {
    throw UnsupportedError('Not implemented in this test');
  }

  @override
  Future<Profile> createProfile({
    required String displayName,
    String? bio,
    String? profileNoticeTextVersion,
  }) {
    throw UnsupportedError('Not implemented in this test');
  }

  @override
  Future<Profile> completeWelcome() {
    throw UnsupportedError('Not implemented in this test');
  }

  @override
  Future<void> redeemReferral({required String code}) {
    throw UnsupportedError('Not implemented in this test');
  }

  @override
  Future<void> redeemInvitation({required String code}) {
    throw UnsupportedError('Not implemented in this test');
  }

  @override
  Future<InvitationEntryResponse> getInvitationEntryState(String token) {
    throw UnsupportedError('Not implemented in this test');
  }

  @override
  Future<void> logout() async {}

  @override
  Future<String?> currentToken() async => 'token';
}

class _FakeProfileAvatarRepository implements ProfileAvatarRepository {
  final calls = <String>[];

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
  }

  @override
  Future<MediaStatus> completeUpload({required String mediaAssetId}) async {
    calls.add('complete:$mediaAssetId');
    return MediaStatus(mediaId: mediaAssetId, state: 'uploaded');
  }

  @override
  Future<MediaStatus> fetchStatus({required String mediaAssetId}) async {
    calls.add('status:$mediaAssetId');
    return MediaStatus(mediaId: mediaAssetId, state: 'ready');
  }

  @override
  Future<Profile> attachAvatar({required String mediaAssetId}) async {
    calls.add('attach:$mediaAssetId');
    return _profile(displayName: 'Aveli User').copyWith(
      avatarMediaId: mediaAssetId,
      photoUrl: '/api/runtime-media/avatar/$mediaAssetId',
    );
  }
}

GoRouter _router({String? referralCode, String? invitationCode}) {
  final queryParameters = <String, String>{
    if (referralCode != null) 'referral_code': referralCode,
    if (invitationCode != null) 'invitation_code': invitationCode,
  };
  return GoRouter(
    initialLocation: queryParameters.isEmpty
        ? RoutePath.createProfile
        : Uri(
            path: RoutePath.createProfile,
            queryParameters: queryParameters,
          ).toString(),
    routes: [
      GoRoute(
        path: RoutePath.createProfile,
        name: AppRoute.createProfile,
        builder: (context, state) => OnboardingProfilePage(
          referralCode: state.uri.queryParameters['referral_code'],
          invitationCode: state.uri.queryParameters['invitation_code'],
        ),
      ),
      GoRoute(
        path: RoutePath.home,
        name: AppRoute.home,
        builder: (context, state) => const Text('welcome-ready'),
      ),
    ],
  );
}

Future<GoRouter> _pumpProfilePage(
  WidgetTester tester,
  _FakeProfileRepository profileRepository,
  _FakeAuthController authController, {
  String? referralCode,
  String? invitationCode,
  List<Override> overrides = const <Override>[],
}) async {
  final router = _router(
    referralCode: referralCode,
    invitationCode: invitationCode,
  );
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        ..._appShellOverrides(),
        authControllerProvider.overrideWith((ref) => authController),
        ...overrides,
      ],
      child: MaterialApp.router(routerConfig: router),
    ),
  );
  await tester.pump();
  return router;
}

Future<void> _tapContinue(WidgetTester tester) async {
  await tester.pump();
  final button = find.widgetWithText(FilledButton, 'Fortsätt');
  tester.widget<FilledButton>(button).onPressed?.call();
  await tester.pump();
}

List<Override> _appShellOverrides() {
  return [
    onboardingDiagnosticSenderProvider.overrideWithValue((_) async {}),
    profileNoticeProvider.overrideWith((ref) async => _notice),
    appConfigProvider.overrideWithValue(
      const AppConfig(
        apiBaseUrl: 'http://localhost:8080',
        subscriptionsEnabled: true,
      ),
    ),
    brandLogoRenderInputProvider.overrideWith((ref) => _pendingLogo),
    uiBackgroundRenderInputProvider.overrideWith(
      (ref, key) => _pendingBackground,
    ),
  ];
}

void main() {
  testWidgets('save failure stays visible, keeps input and permits retry', (
    tester,
  ) async {
    final profiles = _FakeProfileRepository(_profile());
    final controller = _FakeAuthController(profiles)
      ..saveFailure = StateError('private raw failure');
    final events = <Map<String, dynamic>>[];
    await _pumpProfilePage(
      tester,
      profiles,
      controller,
      overrides: [
        onboardingDiagnosticSenderProvider.overrideWithValue(
          (event) async => events.add(event),
        ),
      ],
    );
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField).first, 'Bevarat namn');
    await _tapContinue(tester);
    await tester.pumpAndSettle();
    expect(find.text(recoveryTextFixture.saveFailed), findsOneWidget);
    expect(find.textContaining('private raw failure'), findsNothing);
    expect(
      tester.widget<TextField>(find.byType(TextField).first).controller!.text,
      'Bevarat namn',
    );
    expect(events.any((e) => e['event'] == 'submit_failed'), isTrue);
    controller.saveFailure = null;
    await _tapContinue(tester);
    await tester.pumpAndSettle();
    expect(controller.savedDisplayName, 'Bevarat namn');
    expect(events.any((e) => e['event'] == 'submit_succeeded'), isTrue);
    expect(events.toString(), isNot(contains('Bevarat namn')));
  });

  testWidgets('late first profile preserves both fields already edited', (
    tester,
  ) async {
    final profiles = _FakeProfileRepository(_profile());
    final controller = _FakeAuthController(profiles)..awaitInitialProfile();
    await _pumpProfilePage(tester, profiles, controller);
    await tester.pumpAndSettle();
    await tester.enterText(find.byType(TextField).first, 'Mitt namn');
    await tester.enterText(find.byType(TextField).at(1), 'Min presentation');
    controller.refreshProfileProjection(_profile());
    await tester.pump();
    expect(
      tester.widget<TextField>(find.byType(TextField).first).controller!.text,
      'Mitt namn',
    );
    expect(
      tester.widget<TextField>(find.byType(TextField).at(1)).controller!.text,
      'Min presentation',
    );
    await _tapContinue(tester);
    expect(controller.savedDisplayName, 'Mitt namn');
    expect(controller.savedBio, 'Min presentation');
  });

  testWidgets(
    'late profile preserves intentional empty field and fills untouched field',
    (tester) async {
      final profiles = _FakeProfileRepository(_profile());
      final controller = _FakeAuthController(profiles)..awaitInitialProfile();
      await _pumpProfilePage(tester, profiles, controller);
      await tester.pumpAndSettle();
      await tester.enterText(
        find.byType(TextField).first,
        'Raderas av användaren',
      );
      await tester.enterText(find.byType(TextField).first, '');
      controller.refreshProfileProjection(
        _profile(displayName: 'Gammalt namn', bio: 'Sparad bio'),
      );
      await tester.pump();
      expect(
        tester.widget<TextField>(find.byType(TextField).first).controller!.text,
        '',
      );
      expect(
        tester.widget<TextField>(find.byType(TextField).at(1)).controller!.text,
        'Sparad bio',
      );
    },
  );

  testWidgets(
    'late profile fills untouched name without replacing edited bio',
    (tester) async {
      final profiles = _FakeProfileRepository(_profile());
      final controller = _FakeAuthController(profiles)..awaitInitialProfile();
      await _pumpProfilePage(tester, profiles, controller);
      await tester.pumpAndSettle();
      await tester.enterText(find.byType(TextField).at(1), 'Ny presentation');
      controller.refreshProfileProjection(
        _profile(displayName: 'Sparat namn', bio: 'Gammal bio'),
      );
      await tester.pump();
      expect(
        tester.widget<TextField>(find.byType(TextField).first).controller!.text,
        'Sparat namn',
      );
      expect(
        tester.widget<TextField>(find.byType(TextField).at(1)).controller!.text,
        'Ny presentation',
      );
    },
  );

  testWidgets(
    'profile information is displayed and its exact identity accompanies save',
    (tester) async {
      final profiles = _FakeProfileRepository(_profile(displayName: 'Aveli'));
      final controller = _FakeAuthController(profiles);
      await _pumpProfilePage(tester, profiles, controller);
      await tester.pumpAndSettle();
      expect(find.text(_notice.title), findsOneWidget);
      expect(find.text(_notice.body), findsOneWidget);
      await _tapContinue(tester);
      expect(controller.savedNoticeTextVersion, _notice.textVersion);
      expect(controller.createProfileCalls, 1);
    },
  );

  testWidgets(
    'a pending or failed notice cannot fabricate presentation evidence',
    (tester) async {
      final profiles = _FakeProfileRepository(_profile(displayName: 'Aveli'));
      final controller = _FakeAuthController(profiles);
      final pending = Completer<ProfileNotice>();
      await _pumpProfilePage(
        tester,
        profiles,
        controller,
        overrides: [
          profileNoticeProvider.overrideWith((ref) => pending.future),
        ],
      );
      await _tapContinue(tester);
      expect(controller.createProfileCalls, 0);
      pending.completeError(StateError('synthetic unavailable'));
      await tester.pumpAndSettle();
      await _tapContinue(tester);
      expect(controller.createProfileCalls, 0);
      expect(controller.savedNoticeTextVersion, isNull);
      expect(find.byIcon(Icons.refresh), findsOneWidget);
      expect(find.text(recoveryTextFixture.noticeFailed), findsOneWidget);
      expect(find.text(recoveryTextFixture.retry), findsOneWidget);
      expect(find.textContaining('synthetic unavailable'), findsNothing);
    },
  );

  testWidgets('onboarding avatar picker uploads and attaches optional avatar', (
    tester,
  ) async {
    final profileRepository = _FakeProfileRepository(_profile());
    final authController = _FakeAuthController(profileRepository);
    final avatarRepository = _FakeProfileAvatarRepository();
    final avatarBytes = base64Decode(
      'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNgYAAAAAMAASsJTYQAAAAASUVORK5CYII=',
    );
    await _pumpProfilePage(
      tester,
      profileRepository,
      authController,
      overrides: [
        onboardingAvatarPickerProvider.overrideWithValue(
          () async => OnboardingAvatarFile(
            name: 'avatar.png',
            mimeType: 'image/png',
            bytes: avatarBytes,
          ),
        ),
        profileAvatarRepositoryProvider.overrideWithValue(avatarRepository),
      ],
    );

    await tester.tap(find.bySemanticsLabel('Välj profilbild'));
    await tester.pumpAndSettle();

    expect(avatarRepository.calls, [
      'init:avatar.png:image/png:${avatarBytes.length}',
      'upload:/api/media-assets/media-1/upload-bytes:image/png:${avatarBytes.length}',
      'complete:media-1',
      'status:media-1',
      'attach:media-1',
    ]);
    expect(find.text('Profilbilden är sparad'), findsOneWidget);
    expect(find.text('Profilbilden är sparad.'), findsOneWidget);

    expect(authController.refreshProfileProjectionCalls, 1);
    expect(authController.loadSessionCalls, 0);
    expect(
      authController.state.profile?.photoUrl,
      '/api/runtime-media/avatar/media-1',
    );

    final button = tester.widget<FilledButton>(
      find.widgetWithText(FilledButton, 'Fortsätt'),
    );
    expect(button.onPressed, isNull);
  });

  testWidgets(
    'onboarding profile shows optional avatar picker and keeps name required',
    (tester) async {
      final profileRepository = _FakeProfileRepository(_profile());
      final authController = _FakeAuthController(profileRepository);
      await _pumpProfilePage(tester, profileRepository, authController);

      expect(find.text('Lägg till profilbild'), findsOneWidget);
      expect(
        find.text('Tryck på cirkeln för att välja en bild från din enhet.'),
        findsOneWidget,
      );
      expect(find.text('Namn'), findsOneWidget);

      var button = tester.widget<FilledButton>(
        find.widgetWithText(FilledButton, 'Fortsätt'),
      );
      expect(button.onPressed, isNull);

      await tester.enterText(find.byType(TextField).first, '  Aveli User  ');
      await tester.pump();

      button = tester.widget<FilledButton>(
        find.widgetWithText(FilledButton, 'Fortsätt'),
      );
      expect(button.onPressed, isNotNull);
    },
  );

  testWidgets('onboarding profile blocks empty display name', (tester) async {
    final profileRepository = _FakeProfileRepository(_profile());
    final authController = _FakeAuthController(profileRepository);
    final router = await _pumpProfilePage(
      tester,
      profileRepository,
      authController,
    );

    final button = tester.widget<FilledButton>(
      find.widgetWithText(FilledButton, 'Fortsätt'),
    );

    expect(button.onPressed, isNull);
    expect(authController.createProfileCalls, 0);
    expect(authController.loadSessionCalls, 0);
    expect(
      router.routeInformationProvider.value.uri.path,
      RoutePath.createProfile,
    );
  });

  testWidgets('onboarding profile allows empty bio and no profile image', (
    tester,
  ) async {
    final profileRepository = _FakeProfileRepository(_profile());
    final authController = _FakeAuthController(profileRepository);
    final router = await _pumpProfilePage(
      tester,
      profileRepository,
      authController,
    );

    await tester.enterText(find.byType(TextField).first, '  Aveli User  ');
    await _tapContinue(tester);
    await tester.pumpAndSettle();

    expect(authController.createProfileCalls, 1);
    expect(authController.savedDisplayName, 'Aveli User');
    expect(authController.savedBio, '');
    expect(profileRepository.updateCalls, 0);
    expect(authController.loadSessionCalls, 0);
    expect(authController.completeWelcomeCalls, 0);
    expect(router.routeInformationProvider.value.uri.path, RoutePath.home);
  });

  testWidgets('onboarding profile redeems referral code after profile save', (
    tester,
  ) async {
    final profileRepository = _FakeProfileRepository(_profile());
    final authController = _FakeAuthController(profileRepository);
    await _pumpProfilePage(
      tester,
      profileRepository,
      authController,
      referralCode: 'REF123',
    );

    expect(
      find.text('Din referenskod kopplas när profilen sparas.'),
      findsOneWidget,
    );

    await tester.enterText(find.byType(TextField).first, '  Aveli User  ');
    await _tapContinue(tester);
    await tester.pumpAndSettle();

    expect(authController.createProfileCalls, 1);
    expect(authController.savedReferralCode, 'REF123');
    expect(profileRepository.updateCalls, 0);
  });

  for (final (requested, expected) in [
    ('/home?section=classrooms', '/home?section=classrooms'),
    ('https://example.com/home?section=classrooms', '/home'),
  ]) {
    testWidgets('saving the profile resolves the menu return $requested', (
      tester,
    ) async {
      final profiles = _FakeProfileRepository(_profile());
      final router = await _pumpProfilePage(
        tester,
        profiles,
        _FakeAuthController(profiles),
      );
      router.go(
        Uri(
          path: RoutePath.createProfile,
          queryParameters: {'redirect': requested},
        ).toString(),
      );
      await tester.pumpAndSettle();
      await tester.enterText(find.byType(TextField).first, 'Aveli User');
      await _tapContinue(tester);
      await tester.pumpAndSettle();
      expect(router.routeInformationProvider.value.uri.toString(), expected);
    });
  }

  testWidgets('onboarding profile ignores legacy invitation code', (
    tester,
  ) async {
    final profileRepository = _FakeProfileRepository(_profile());
    final authController = _FakeAuthController(profileRepository);
    final router = await _pumpProfilePage(
      tester,
      profileRepository,
      authController,
      invitationCode: 'INV123',
    );

    expect(find.textContaining('Din inbjudan kopplas'), findsNothing);

    await tester.enterText(find.byType(TextField).first, '  Aveli User  ');
    await _tapContinue(tester);
    await tester.pumpAndSettle();

    expect(authController.createProfileCalls, 1);
    expect(authController.savedInvitationCode, isNull);
    expect(authController.savedReferralCode, isNull);
    expect(router.routeInformationProvider.value.uri.path, RoutePath.home);
    expect(
      router.routeInformationProvider.value.uri.queryParameters,
      isNot(containsPair('invitation_code', 'INV123')),
    );
  });

  testWidgets('welcome step has exact CTA and no profile input fields', (
    tester,
  ) async {
    final profileRepository = _FakeProfileRepository(
      _profile(displayName: 'Aveli User'),
    );
    final authController = _FakeAuthController(profileRepository);

    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          ..._appShellOverrides(),
          authControllerProvider.overrideWith((ref) => authController),
          welcomePageProjectionProvider.overrideWith(
            (ref) async => _welcomeProjection,
          ),
        ],
        child: const MaterialApp(home: WelcomePage()),
      ),
    );
    await tester.pump();

    expect(find.text('Jag förstår hur Aveli fungerar'), findsOneWidget);
    expect(find.byType(TextField), findsNothing);
    expect(
      find.text('Nu är du redo att börja din resa i Aveli.'),
      findsOneWidget,
    );
  });

  testWidgets('welcome dismissal does not mutate profile or onboarding', (
    tester,
  ) async {
    final profileRepository = _FakeProfileRepository(
      _profile(displayName: 'Aveli User'),
    );
    final authController = _FakeAuthController(profileRepository);

    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          ..._appShellOverrides(),
          authControllerProvider.overrideWith((ref) => authController),
          profileRepositoryProvider.overrideWithValue(profileRepository),
          welcomePageProjectionProvider.overrideWith(
            (ref) async => _welcomeProjection,
          ),
        ],
        child: MaterialApp(home: WelcomePage(onClose: () {})),
      ),
    );
    await tester.pump();

    final cta = find.widgetWithText(
      GradientButton,
      'Jag förstår hur Aveli fungerar',
    );
    tester.widget<GradientButton>(cta).onPressed?.call();
    await tester.pump();

    expect(authController.completeWelcomeCalls, 0);
    expect(profileRepository.updateCalls, 0);
    expect(find.byType(TextField), findsNothing);
  });
}
