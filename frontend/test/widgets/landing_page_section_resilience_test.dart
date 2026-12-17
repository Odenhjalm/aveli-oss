import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:aveli/core/consent/consent_service.dart';
import 'package:aveli/core/consent/consent_storage.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/env/env_state.dart';
import 'package:aveli/core/release/learner_release_ui_policy.dart';
import 'package:aveli/data/models/profile.dart';
import 'package:aveli/features/courses/data/courses_repository.dart';
import 'package:aveli/features/discovery/application/discovery_providers.dart';
import 'package:aveli/features/discovery/data/discovery_repository.dart';
import 'package:aveli/features/landing/application/landing_providers.dart'
    as landing;
import 'package:aveli/features/landing/presentation/landing_page.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';
import 'package:aveli/shared/utils/backend_assets.dart';

import '../helpers/backend_asset_resolver_stub.dart';
import '../helpers/discovery_feed_test_utils.dart';

class _FakeAuthRepository implements AuthRepository {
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
  Future<Profile> getCurrentProfile() {
    throw UnsupportedError('No profile available for landing page test');
  }

  @override
  Future<Profile> createProfile({required String displayName, String? bio, String? profileNoticeTextVersion}) {
    throw UnsupportedError('Not used in landing page test');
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
  Future<String?> currentToken() async => null;
}

class _FakeAuthController extends AuthController {
  _FakeAuthController(AuthState initialState)
    : super(_FakeAuthRepository(), AuthHttpObserver()) {
    state = initialState;
  }

  @override
  Future<void> loadSession({bool hydrateProfile = true}) async {}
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

Future<void> _pumpPublicLanding(
  WidgetTester tester, {
  LearnerReleaseUiPolicy releasePolicy = LearnerReleaseUiPolicy.inactive,
  List<Override> extraOverrides = const [],
}) async {
  await tester.binding.setSurfaceSize(const Size(1280, 2600));
  addTearDown(() => tester.binding.setSurfaceSize(null));

  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        envInfoProvider.overrideWith((ref) => envInfoOk),
        appConfigProvider.overrideWithValue(
          const AppConfig(
            apiBaseUrl: 'http://localhost',
            subscriptionsEnabled: false,
          ),
        ),
        learnerReleaseUiPolicyProvider.overrideWithValue(releasePolicy),
        backendAssetResolverProvider.overrideWith(
          (ref) => TestBackendAssetResolver(),
        ),
        appRenderInputsProvider.overrideWith((ref) async => _testRenderInputs),
        authControllerProvider.overrideWith(
          (ref) => _FakeAuthController(const AuthState()),
        ),
        landing.popularCoursesProvider.overrideWith(
          (ref) async => const landing.LandingSection<CourseSummary>(items: []),
        ),
        landing.introShowcaseCoursesProvider.overrideWith(
          (ref) async => const landing.LandingSection<CourseSummary>(items: []),
        ),
        discoveryFeedProvider(DiscoveryFeedSurface.landingIntro).overrideWith(
          (ref) async => DiscoveryFeed.empty(DiscoveryFeedSurface.landingIntro),
        ),
        landing.introCoursesProvider.overrideWith(
          (ref) async => const landing.LandingSection<CourseSummary>(items: []),
        ),
        landing.teachersProvider.overrideWith(
          (ref) async =>
              const landing.LandingSection<landing.LandingTeacher>(items: []),
        ),
        ...extraOverrides,
      ],
      child: const MaterialApp(home: LandingPage()),
    ),
  );

  await tester.pump();
  await tester.pump(const Duration(milliseconds: 200));
  await tester.scrollUntilVisible(
    find.byKey(const ValueKey<String>('landing-free-entry-section')),
    400,
    scrollable: find.byType(Scrollable).first,
  );
  await tester.pump();
}

class _RevokeCountingPixelBridge implements MetaPixelBridge {
  final List<String> loads = <String>[];
  int revokes = 0;

  @override
  void load(String pixelId) => loads.add(pixelId);

  @override
  MetaPixelDispatch track(
    String eventName,
    Map<String, Object?> params, {
    String? eventId,
  }) => MetaPixelDispatch.sent;

  @override
  void flush() {}

  @override
  bool get isLoaded => loads.isNotEmpty;

  @override
  void revoke() => revokes++;

  @override
  Map<String, String?>? clickIds() => null;
}

class _DeviceConsentStorage extends ConsentStorage {
  String? choice;
  String? version;

  @override
  Future<String?> readChoice({String? accountId}) async => choice;

  @override
  Future<String?> readVersion({String? accountId}) async => version;

  @override
  Future<void> writeChoice({
    required String choice,
    required int version,
    String? accountId,
  }) async {
    this.choice = choice;
    this.version = '$version';
  }

  @override
  Future<void> clearChoice({String? accountId}) async {
    choice = null;
    version = null;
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

  testWidgets(
    'teachers render without the legacy services section on the public landing page',
    (tester) async {
      await tester.binding.setSurfaceSize(const Size(1280, 2200));
      addTearDown(() => tester.binding.setSurfaceSize(null));

      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            envInfoProvider.overrideWith((ref) => envInfoOk),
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
            authControllerProvider.overrideWith(
              (ref) => _FakeAuthController(const AuthState()),
            ),
            landing.popularCoursesProvider.overrideWith(
              (ref) async =>
                  const landing.LandingSection<CourseSummary>(items: []),
            ),
            landing.introShowcaseCoursesProvider.overrideWith(
              (ref) async =>
                  const landing.LandingSection<CourseSummary>(items: []),
            ),
            discoveryFeedProvider(
              DiscoveryFeedSurface.landingIntro,
            ).overrideWith(
              (ref) async =>
                  DiscoveryFeed.empty(DiscoveryFeedSurface.landingIntro),
            ),
            landing.introCoursesProvider.overrideWith(
              (ref) async =>
                  const landing.LandingSection<CourseSummary>(items: []),
            ),
            landing.teachersProvider.overrideWith(
              (ref) async =>
                  const landing.LandingSection<landing.LandingTeacher>(
                    items: [
                      landing.LandingTeacher(
                        id: '00240f2c-c420-59df-86b3-494b4303beae',
                        displayName: 'Lise-Lotte',
                        avatarUrl: null,
                        bio: 'Teacher bio',
                      ),
                    ],
                  ),
            ),
          ],
          child: const MaterialApp(home: LandingPage()),
        ),
      );

      await tester.pump();
      await tester.pump(const Duration(milliseconds: 200));
      await tester.scrollUntilVisible(
        find.text('Lise-Lotte'),
        400,
        scrollable: find.byType(Scrollable).first,
      );
      await tester.pump();

      expect(find.text('Lise-Lotte'), findsOneWidget);
      expect(find.text('Tjänster'), findsNothing);
      expect(find.text('Logga in'), findsWidgets);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'visible landing showcase renders intro provider instead of popular courses',
    (tester) async {
      await tester.binding.setSurfaceSize(const Size(1280, 2200));
      addTearDown(() => tester.binding.setSurfaceSize(null));

      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            envInfoProvider.overrideWith((ref) => envInfoOk),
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
            authControllerProvider.overrideWith(
              (ref) => _FakeAuthController(const AuthState()),
            ),
            landing.popularCoursesProvider.overrideWith(
              (ref) async => throw StateError(
                'visible landing showcase must not use popular courses',
              ),
            ),
            landing.introShowcaseCoursesProvider.overrideWith(
              (ref) async => landing.LandingSection<CourseSummary>(
                items: [_course(id: 'intro', title: 'Visible Intro Course')],
              ),
            ),
            discoveryFeedProvider(
              DiscoveryFeedSurface.landingIntro,
            ).overrideWith(
              (ref) async => discoveryFeedForCourses(
                DiscoveryFeedSurface.landingIntro,
                [_course(id: 'intro', title: 'Visible Intro Course')],
              ),
            ),
            landing.introCoursesProvider.overrideWith(
              (ref) async =>
                  const landing.LandingSection<CourseSummary>(items: []),
            ),
            landing.teachersProvider.overrideWith(
              (ref) async =>
                  const landing.LandingSection<landing.LandingTeacher>(
                    items: [],
                  ),
            ),
          ],
          child: const MaterialApp(home: LandingPage()),
        ),
      );

      await tester.pump();
      await tester.pump(const Duration(milliseconds: 200));

      expect(find.text('Visible Intro Course'), findsOneWidget);
      expect(find.text('Popular Should Not Render'), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'Free entry is the only bottom banner in a standard release',
    (tester) async {
      await _pumpPublicLanding(tester);

      expect(
        find.text('Är du bara nyfiken eller vill du bli medlem direkt?'),
        findsOneWidget,
      );
      expect(
        find.text(
          'Börja gratis som Nyfiken — en introduktionskurs i taget och en '
          'live-lektion. Eller bli medlem direkt och få tillgång till allt.',
        ),
        findsOneWidget,
      );

      expect(
        find.text(
          'Med medlemskap får du tillgång till din första '
          'introduktionskurs och alla live-lektioner. '
          '130 kr i månaden utan provperiod.',
        ),
        findsNothing,
      );
      expect(find.text('Se introduktionskurser'), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'Free entry remains available when subscription options are hidden',
    (tester) async {
      await _pumpPublicLanding(
        tester,
        releasePolicy: const LearnerReleaseUiPolicy(
          freeLearnerIosRelease: true,
        ),
      );

      expect(find.text('Börja utan kostnad'), findsOneWidget);
      expect(
        find.text(
          'Börja gratis som Nyfiken — en introduktionskurs i taget och en '
          'live-lektion.',
        ),
        findsOneWidget,
      );
      expect(find.textContaining('bli medlem direkt'), findsNothing);

      expect(find.text('Medlemskap utan provperiod'), findsNothing);
      expect(find.textContaining('130 kr'), findsNothing);
      expect(find.textContaining('provperiod'), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('without a pixel ID the legal footer has no cookie link', (
    tester,
  ) async {
    await _pumpPublicLanding(tester);
    await tester.scrollUntilVisible(
      find.byKey(const ValueKey<String>('landing-legal-footer')),
      400,
      scrollable: find.byType(Scrollable).first,
    );

    expect(find.text('Privacy Policy'), findsOneWidget);
    expect(find.text('Cookieinställningar'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    "Cookie settings in the footer withdraw visitor consent and "
    'opens the banner again',
    (tester) async {
      final bridge = _RevokeCountingPixelBridge();
      final storage = _DeviceConsentStorage()
        ..choice = 'granted'
        ..version = '${ConsentService.consentVersion}';
      final service = ConsentService(
        bridge: bridge,
        storage: storage,
        pixelId: 'px-test',
      );
      await service.hydrate();
      expect(bridge.loads, ['px-test']);
      expect(service.shouldShowBanner, isFalse);

      await _pumpPublicLanding(
        tester,
        extraOverrides: [consentServiceProvider.overrideWith((ref) => service)],
      );
      final link = find.byKey(const ValueKey<String>('cookie-settings-link'));
      await tester.scrollUntilVisible(
        link,
        400,
        scrollable: find.byType(Scrollable).first,
      );
      expect(
        find.descendant(
          of: find.byKey(const ValueKey<String>('landing-legal-footer')),
          matching: find.text('Cookieinställningar'),
        ),
        findsOneWidget,
      );

      tester.widget<TextButton>(link).onPressed!();
      await tester.pump();

      expect(service.state.choice, MarketingConsentChoice.unset);
      expect(service.shouldShowBanner, isTrue);
      expect(bridge.revokes, 1);
      expect(storage.choice, isNull);
      expect(storage.version, isNull);
      expect(tester.takeException(), isNull);
    },
  );
}

CourseSummary _course({required String id, required String title}) {
  return CourseSummary(
    id: id,
    slug: id,
    title: title,
    description: 'Backend landing description',
    teacher: const CourseTeacherData(
      userId: 'teacher-1',
      displayName: 'Aveli Teacher',
    ),
    groupPosition: 0,
    courseGroupId: 'family-1',
    coverMediaId: null,
    cover: null,
    priceCents: null,
    dripEnabled: false,
    dripIntervalDays: null,
    requiredEnrollmentSource: 'intro',
    enrollable: true,
    purchasable: false,
  );
}

final Uint8List _transparentImageBytes = base64Decode(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR42mNgAAIAAAUAAen63NgAAAAASUVORK5CYII=',
);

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
