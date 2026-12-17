import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:ui' as ui;

// ignore_for_file: deprecated_member_use_from_same_package

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:mocktail/mocktail.dart';

import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/consent/consent_service.dart';
import 'package:aveli/core/consent/consent_storage.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/app_router.dart';
import 'package:aveli/core/routing/auth_redirect.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/data/models/profile.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/features/auth/presentation/signup_page.dart';
import 'package:aveli/features/gift_cards/application/pending_signup_gift.dart';
import 'package:aveli/features/gift_cards/presentation/gift_card_pages.dart';
import 'package:aveli/gate.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';
import 'package:aveli/shared/utils/backend_assets.dart';

import '../helpers/backend_asset_resolver_stub.dart';

class _MockAuthRepository extends Mock implements AuthRepository {}

class _RecordedTrack {
  _RecordedTrack(this.eventName, this.params, this.eventId);

  final String eventName;
  final Map<String, Object?> params;
  final String? eventId;
}

class _CountingBridge implements MetaPixelBridge {
  final List<String> loads = <String>[];
  final List<_RecordedTrack> tracks = <_RecordedTrack>[];
  int revokes = 0;

  @override
  void load(String pixelId) => loads.add(pixelId);

  MetaPixelDispatch dispatch = MetaPixelDispatch.sent;

  int flushes = 0;

  final List<_RecordedTrack> attempts = <_RecordedTrack>[];

  @override
  MetaPixelDispatch track(
    String eventName,
    Map<String, Object?> params, {
    String? eventId,
  }) {
    final recorded = _RecordedTrack(eventName, Map.of(params), eventId);
    attempts.add(recorded);
    if (dispatch == MetaPixelDispatch.sent) tracks.add(recorded);
    return dispatch;
  }

  @override
  void flush() => flushes++;

  @override
  bool get isLoaded => loads.isNotEmpty;

  Map<String, String?>? clickIdsValue;

  @override
  Map<String, String?>? clickIds() => clickIdsValue;

  @override
  void revoke() => revokes++;
}

class _MemoryConsentStorage extends ConsentStorage {
  _MemoryConsentStorage();

  final Map<String, String> choices = <String, String>{};
  final Map<String, String> versions = <String, String>{};
  final Map<String, String> registrationEventIds = <String, String>{};
  final Map<String, String> pendingDecisions = <String, String>{};
  bool pendingWithdrawal = false;

  @override
  Future<String?> readPendingDecision({required String accountId}) async =>
      pendingDecisions[accountId];

  @override
  Future<void> writePendingDecision({
    required String accountId,
    required String value,
  }) async {
    pendingDecisions[accountId] = value;
  }

  @override
  Future<void> clearPendingDecision({required String accountId}) async {
    pendingDecisions.remove(accountId);
  }

  @override
  Future<bool> readPendingWithdrawal() async => pendingWithdrawal;

  @override
  Future<void> writePendingWithdrawal(bool pending) async {
    pendingWithdrawal = pending;
  }

  static String _scope(String? accountId) =>
      (accountId == null || accountId.isEmpty) ? '' : accountId;

  @override
  Future<String?> readChoice({String? accountId}) async =>
      choices[_scope(accountId)];

  @override
  Future<String?> readVersion({String? accountId}) async =>
      versions[_scope(accountId)];

  @override
  Future<void> writeChoice({
    required String choice,
    required int version,
    String? accountId,
  }) async {
    choices[_scope(accountId)] = choice;
    versions[_scope(accountId)] = '$version';
  }

  @override
  Future<void> clearChoice({String? accountId}) async {
    choices.remove(_scope(accountId));
    versions.remove(_scope(accountId));
  }

  @override
  Future<Set<String>> readTrackedOrders() async => <String>{};

  @override
  Future<void> writeTrackedOrders(Set<String> orderIds) async {}

  @override
  Future<String?> readRegistrationEventId({required String accountId}) async =>
      registrationEventIds[accountId];

  @override
  Future<void> writeRegistrationEventId({
    required String accountId,
    required String eventId,
  }) async {
    registrationEventIds[accountId] = eventId;
  }
}

String _fakeAccessTokenFor(String userId) {
  String segment(Map<String, Object?> claims) =>
      base64Url.encode(utf8.encode(jsonEncode(claims))).replaceAll('=', '');
  return '${segment(<String, Object?>{'alg': 'none', 'typ': 'JWT'})}'
      '.${segment(<String, Object?>{'sub': userId})}'
      '.not-a-signature';
}

class _TestAuthController extends AuthController {
  _TestAuthController(AuthRepository repo, {EntryState? entryState})
    : super(
        repo,
        AuthHttpObserver(),
        loadEntryState: () async =>
            entryState ??
            const EntryState(
              canEnterApp: true,
              onboardingState: EntryOnboardingState.completed,
              onboardingCompleted: true,
              membershipActive: true,
              needsOnboarding: false,
              needsPayment: false,
              role: 'learner',
            ),
      );

  @override
  Future<void> loadSession({bool hydrateProfile = true}) async {}
}

final _pendingLogo = Completer<BrandLogoRenderInput>().future;
final _pendingBackground = Completer<UiBackgroundRenderInput>().future;

List<Override> _appShellOverrides() {
  return [
    appConfigProvider.overrideWithValue(
      const AppConfig(
        apiBaseUrl: 'http://localhost',
        subscriptionsEnabled: false,
      ),
    ),
    brandLogoRenderInputProvider.overrideWith((ref) => _pendingLogo),
    uiBackgroundRenderInputProvider.overrideWith(
      (ref, key) => _pendingBackground,
    ),
    backendAssetResolverProvider.overrideWith(
      (ref) => TestBackendAssetResolver(),
    ),
  ];
}

Future<
  ({
    _MockAuthRepository repo,
    _TestAuthController controller,
    GoRouter router,
    ProviderContainer container,
  })
>
_giftSignup(
  WidgetTester tester, {
  Completer<void>? registration,
  bool fail = false,
  bool automaticRedirect = false,
  GlobalKey? boundary,
}) async {
  final repo = _MockAuthRepository();
  when(
    () => repo.register(
      email: any(named: 'email'),
      password: any(named: 'password'),
    ),
  ).thenAnswer((_) async {
    if (registration != null) await registration.future;
    if (fail) throw Exception('registration failed');
  });
  when(
    () => repo.currentToken(),
  ).thenAnswer((_) async => _fakeAccessTokenFor('gift-recipient'));
  when(() => repo.logout()).thenAnswer((_) async {});
  when(() => repo.getCurrentProfile()).thenAnswer(
    (_) async => Profile(
      id: 'gift-recipient',
      email: 'demo-af58d0c@example.invalid',
      createdAt: DateTime.utc(2026, 1, 1),
      updatedAt: DateTime.utc(2026, 1, 1),
    ),
  );
  final controller = _TestAuthController(
    repo,
    entryState: const EntryState(
      canEnterApp: false,
      onboardingState: EntryOnboardingState.incomplete,
      onboardingCompleted: false,
      membershipActive: false,
      needsOnboarding: true,
      needsPayment: true,
      role: 'learner',
    ),
  );
  final container = ProviderContainer(
    overrides: [
      ..._appShellOverrides(),
      authControllerProvider.overrideWith((ref) => controller),
    ],
  );
  final refresh = ValueNotifier(0);
  final subscription = container.listen<AuthState>(
    authControllerProvider,
    (_, _) => refresh.value++,
  );
  final appRouter = container.read(appRouterNotifierProvider);
  late final GoRouter router;
  router = GoRouter(
    initialLocation: RoutePath.signup,
    refreshListenable: automaticRedirect ? appRouter : refresh,
    redirect: (context, state) => automaticRedirect
        ? appRouter.handleRedirect(state, router: router)
        : null,
    routes: [
      GoRoute(
        path: RoutePath.signup,
        name: AppRoute.signup,
        builder: (context, state) =>
            SignupPage(redirectPath: readAuthRedirect(state.uri)),
      ),
      GoRoute(
        path: RoutePath.home,
        name: AppRoute.home,
        builder: (_, _) => const Text('home'),
      ),
      GoRoute(
        path: RoutePath.giftCardRedeem,
        name: AppRoute.giftCardRedeem,
        builder: (_, _) => const GiftRedeemPage(),
      ),
      for (final (name, path) in [
        (AppRoute.boot, RoutePath.boot),
        (AppRoute.login, RoutePath.login),
        (AppRoute.landingRoot, RoutePath.landingRoot),
        (AppRoute.checkoutMembership, RoutePath.checkoutMembership),
        (AppRoute.createProfile, RoutePath.createProfile),
      ])
        GoRoute(path: path, name: name, builder: (_, _) => Text(name)),
    ],
  );
  addTearDown(() async {
    await tester.pumpWidget(const SizedBox.shrink());
    router.dispose();
    subscription.close();
    refresh.dispose();
    container.dispose();
  });
  await tester.pumpWidget(
    UncontrolledProviderScope(
      container: container,
      child: RepaintBoundary(
        key: boundary,
        child: MaterialApp.router(
          debugShowCheckedModeBanner: false,
          theme: ThemeData(useMaterial3: true, fontFamily: 'NotoSans'),
          routerConfig: router,
        ),
      ),
    ),
  );
  await tester.pump();
  return (
    repo: repo,
    controller: controller,
    router: router,
    container: container,
  );
}

Future<void> _fillSignup(WidgetTester tester) async {
  await tester.enterText(find.byType(TextFormField).at(0), 'demo-af58d0c@example.invalid');
  await tester.enterText(find.byType(TextFormField).at(1), 'correct-pass');
}

Future<void> _selectGift(WidgetTester tester, {String? code}) async {
  final checkbox = find.byKey(const ValueKey('signup-gift-checkbox'));
  await tester.ensureVisible(checkbox);
  await tester.tap(checkbox);
  await tester.pump();
  if (code != null) {
    await tester.enterText(
      find.byKey(const ValueKey('signup-gift-code')),
      code,
    );
  }
}

Future<void> _submitSignup(WidgetTester tester) async {
  final button = find.text('Skapa konto').last;
  await tester.ensureVisible(button);
  await tester.tap(button);
  await tester.pump();
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUpAll(() async {
    if (const String.fromEnvironment('GIFT_SCREENSHOT_DIR').isEmpty) return;
    for (final (name, paths) in [
      (
        'MaterialIcons',
        [
          '${Platform.environment['FLUTTER_ROOT']}/bin/cache/artifacts/material_fonts/MaterialIcons-Regular.otf',
        ],
      ),
    ]) {
      final loader = FontLoader(name);
      for (final path in paths) {
        loader.addFont(
          File(path).readAsBytes().then((bytes) => ByteData.view(bytes.buffer)),
        );
      }
      await loader.load();
    }
  });

  const transparentPixelBase64 =
      'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR42mNgAAIAAAUAAen63NgAAAAASUVORK5CYII=';
  final transparentPixel = Uint8List.fromList(
    base64Decode(transparentPixelBase64),
  );
  const codec = StandardMessageCodec();

  setUp(() {
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMessageHandler('flutter/assets', (message) async {
          final key = utf8.decode(message!.buffer.asUint8List());
          if (key == 'AssetManifest.bin') {
            return codec.encodeMessage(<String, dynamic>{});
          }
          if (key == 'AssetManifest.json') {
            final jsonBytes = utf8.encode('{}');
            return Uint8List.fromList(jsonBytes).buffer.asByteData();
          }
          return transparentPixel.buffer.asByteData();
        });
    gate.reset();
  });

  tearDown(() {
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMessageHandler('flutter/assets', null);
    gate.reset();
  });

  testWidgets('signup screen omits unavailable magic link alternatives', (
    tester,
  ) async {
    final repo = _MockAuthRepository();
    when(() => repo.currentToken()).thenAnswer((_) async => null);
    final controller = _TestAuthController(repo);
    final router = GoRouter(
      initialLocation: RoutePath.signup,
      routes: [
        GoRoute(
          path: RoutePath.signup,
          name: AppRoute.signup,
          builder: (context, _) => const SignupPage(),
        ),
      ],
    );

    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          ..._appShellOverrides(),
          authControllerProvider.overrideWith((ref) => controller),
        ],
        child: MaterialApp.router(routerConfig: router),
      ),
    );
    await tester.pump();

    expect(find.text('Skapa konto'), findsWidgets);
    expect(find.text('Alternativ'), findsNothing);
    expect(find.text('Skicka magisk länk (ej tillgängligt)'), findsNothing);
  });

  testWidgets('successful signup without redirect routes to home', (
    tester,
  ) async {
    final repo = _MockAuthRepository();
    final profile = Profile(
      id: 'user-1',
      email: 'demo-b4c9a28@example.invalid',
      createdAt: DateTime.utc(2024, 1, 1),
      updatedAt: DateTime.utc(2024, 1, 2),
    );

    when(
      () => repo.register(
        email: any(named: 'email'),
        password: any(named: 'password'),
      ),
    ).thenAnswer((_) async {});
    when(() => repo.currentToken()).thenAnswer((_) async => null);
    when(() => repo.getCurrentProfile()).thenAnswer((_) async => profile);

    final controller = _TestAuthController(repo);
    final router = GoRouter(
      initialLocation: RoutePath.signup,
      routes: [
        GoRoute(
          path: RoutePath.signup,
          name: AppRoute.signup,
          builder: (context, _) => const SignupPage(),
        ),
        GoRoute(
          path: RoutePath.home,
          name: AppRoute.home,
          builder: (context, _) => const Text('home'),
        ),
      ],
    );

    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          ..._appShellOverrides(),
          authControllerProvider.overrideWith((ref) => controller),
        ],
        child: MaterialApp.router(routerConfig: router),
      ),
    );

    expect(router.routeInformationProvider.value.uri.path, RoutePath.signup);

    await tester.enterText(
      find.byType(TextFormField).at(0),
      'demo-b4c9a28@example.invalid',
    );
    await tester.enterText(find.byType(TextFormField).at(1), 'correct-pass');

    final submitButtonText = find.text('Skapa konto').last;
    await tester.ensureVisible(submitButtonText);
    await tester.tap(submitButtonText);
    await tester.pump();
    await tester.pumpAndSettle();

    expect(controller.state.hasStoredToken, isTrue);
    expect(controller.state.canEnterApp, isTrue);
    expect(router.routeInformationProvider.value.uri.path, RoutePath.home);
    expect(find.text('home'), findsOneWidget);
  });

  testWidgets('successful signup preserves invite redirect route', (
    tester,
  ) async {
    final repo = _MockAuthRepository();
    final profile = Profile(
      id: 'user-1',
      email: 'demo-b4c9a28@example.invalid',
      createdAt: DateTime.utc(2024, 1, 1),
      updatedAt: DateTime.utc(2024, 1, 2),
    );
    final invitePath = RoutePath.inviteWithToken('INV123');

    when(
      () => repo.register(
        email: any(named: 'email'),
        password: any(named: 'password'),
      ),
    ).thenAnswer((_) async {});
    when(() => repo.currentToken()).thenAnswer((_) async => null);
    when(() => repo.getCurrentProfile()).thenAnswer((_) async => profile);

    final controller = _TestAuthController(repo);
    final router = GoRouter(
      initialLocation: Uri(
        path: RoutePath.signup,
        queryParameters: {'redirect': invitePath},
      ).toString(),
      routes: [
        GoRoute(
          path: RoutePath.signup,
          name: AppRoute.signup,
          builder: (context, state) =>
              SignupPage(redirectPath: state.uri.queryParameters['redirect']),
        ),
        GoRoute(
          path: RoutePath.login,
          name: AppRoute.login,
          builder: (context, _) => const Text('login'),
        ),
        GoRoute(
          path: RoutePath.invite,
          name: AppRoute.invite,
          builder: (context, _) => const Text('invite'),
        ),
        GoRoute(
          path: RoutePath.createProfile,
          name: AppRoute.createProfile,
          builder: (context, _) => const Text('create-profile'),
        ),
      ],
    );

    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          ..._appShellOverrides(),
          authControllerProvider.overrideWith((ref) => controller),
        ],
        child: MaterialApp.router(routerConfig: router),
      ),
    );

    await tester.enterText(
      find.byType(TextFormField).at(0),
      'demo-b4c9a28@example.invalid',
    );
    await tester.enterText(find.byType(TextFormField).at(1), 'correct-pass');

    final submitButtonText = find.text('Skapa konto').last;
    await tester.ensureVisible(submitButtonText);
    await tester.tap(submitButtonText);
    await tester.pump();
    await tester.pumpAndSettle();

    expect(router.routeInformationProvider.value.uri.path, invitePath);
    expect(find.text('invite'), findsOneWidget);
    expect(find.text('create-profile'), findsNothing);
    verifyNever(() => repo.redeemInvitation(code: any(named: 'code')));
  });

  testWidgets(
    'a completed signup fires exactly one fieldless CompleteRegistration',
    (tester) async {
      final repo = _MockAuthRepository();
      final profile = Profile(
        id: 'user-1',
        email: 'demo-b4c9a28@example.invalid',
        createdAt: DateTime.utc(2024, 1, 1),
        updatedAt: DateTime.utc(2024, 1, 2),
      );
      when(
        () => repo.register(
          email: any(named: 'email'),
          password: any(named: 'password'),
        ),
      ).thenAnswer((_) async {});
      when(
        () => repo.currentToken(),
      ).thenAnswer((_) async => _fakeAccessTokenFor('user-1'));
      when(() => repo.getCurrentProfile()).thenAnswer((_) async => profile);

      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage();
      final consent = ConsentService(
        bridge: bridge,
        storage: storage,
        pixelId: 'px-test',
      );
      await consent.hydrate();
      await consent.grantMarketing();

      final controller = _TestAuthController(repo);
      final router = GoRouter(
        initialLocation: RoutePath.signup,
        routes: [
          GoRoute(
            path: RoutePath.signup,
            name: AppRoute.signup,
            builder: (context, _) => const SignupPage(),
          ),
          GoRoute(
            path: RoutePath.home,
            name: AppRoute.home,
            builder: (context, _) => const Text('home'),
          ),
        ],
      );

      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            ..._appShellOverrides(),
            authControllerProvider.overrideWith((ref) => controller),
            consentServiceProvider.overrideWith((ref) => consent),
          ],
          child: MaterialApp.router(routerConfig: router),
        ),
      );

      await tester.enterText(
        find.byType(TextFormField).at(0),
        'demo-b4c9a28@example.invalid',
      );
      await tester.enterText(find.byType(TextFormField).at(1), 'correct-pass');
      final submitButtonText = find.text('Skapa konto').last;
      await tester.ensureVisible(submitButtonText);
      await tester.tap(submitButtonText);
      await tester.pump();
      await tester.pumpAndSettle();

      final registrations = bridge.tracks
          .where((track) => track.eventName == 'CompleteRegistration')
          .toList();
      expect(registrations, hasLength(1));
      expect(registrations.single.params, isEmpty);
      expect(registrations.single.eventId, isNotNull);
      expect(registrations.single.eventId, isNot('user-1'));
      expect(
        storage.registrationEventIds['user-1'],
        registrations.single.eventId,
      );
    },
  );

  testWidgets('a signup without marketing consent fires nothing', (
    tester,
  ) async {
    final repo = _MockAuthRepository();
    final profile = Profile(
      id: 'user-1',
      email: 'demo-b4c9a28@example.invalid',
      createdAt: DateTime.utc(2024, 1, 1),
      updatedAt: DateTime.utc(2024, 1, 2),
    );
    when(
      () => repo.register(
        email: any(named: 'email'),
        password: any(named: 'password'),
      ),
    ).thenAnswer((_) async {});
    when(
      () => repo.currentToken(),
    ).thenAnswer((_) async => _fakeAccessTokenFor('user-1'));
    when(() => repo.getCurrentProfile()).thenAnswer((_) async => profile);

    final bridge = _CountingBridge();
    final storage = _MemoryConsentStorage();
    final consent = ConsentService(
      bridge: bridge,
      storage: storage,
      pixelId: 'px-test',
    );
    await consent.hydrate();

    final controller = _TestAuthController(repo);
    final router = GoRouter(
      initialLocation: RoutePath.signup,
      routes: [
        GoRoute(
          path: RoutePath.signup,
          name: AppRoute.signup,
          builder: (context, _) => const SignupPage(),
        ),
        GoRoute(
          path: RoutePath.home,
          name: AppRoute.home,
          builder: (context, _) => const Text('home'),
        ),
      ],
    );

    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          ..._appShellOverrides(),
          authControllerProvider.overrideWith((ref) => controller),
          consentServiceProvider.overrideWith((ref) => consent),
        ],
        child: MaterialApp.router(routerConfig: router),
      ),
    );

    await tester.enterText(
      find.byType(TextFormField).at(0),
      'demo-b4c9a28@example.invalid',
    );
    await tester.enterText(find.byType(TextFormField).at(1), 'correct-pass');
    final submitButtonText = find.text('Skapa konto').last;
    await tester.ensureVisible(submitButtonText);
    await tester.tap(submitButtonText);
    await tester.pump();
    await tester.pumpAndSettle();

    expect(bridge.tracks, isEmpty);
    expect(bridge.loads, isEmpty);
    expect(storage.registrationEventIds, isEmpty);
  });

  testWidgets('Klar on the keyboard submits the form like the button', (
    tester,
  ) async {
    final repo = _MockAuthRepository();
    final profile = Profile(
      id: 'user-1',
      email: 'demo-b4c9a28@example.invalid',
      createdAt: DateTime.utc(2024, 1, 1),
      updatedAt: DateTime.utc(2024, 1, 2),
    );
    when(
      () => repo.register(
        email: any(named: 'email'),
        password: any(named: 'password'),
      ),
    ).thenAnswer((_) async {});
    when(
      () => repo.currentToken(),
    ).thenAnswer((_) async => _fakeAccessTokenFor('user-1'));
    when(() => repo.getCurrentProfile()).thenAnswer((_) async => profile);

    final consent = ConsentService(
      bridge: _CountingBridge(),
      storage: _MemoryConsentStorage(),
      pixelId: 'px-test',
    );
    await consent.hydrate();

    final controller = _TestAuthController(repo);
    final router = GoRouter(
      initialLocation: RoutePath.signup,
      routes: [
        GoRoute(
          path: RoutePath.signup,
          name: AppRoute.signup,
          builder: (context, _) => const SignupPage(),
        ),
        GoRoute(
          path: RoutePath.home,
          name: AppRoute.home,
          builder: (context, _) => const Text('home'),
        ),
      ],
    );

    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          ..._appShellOverrides(),
          authControllerProvider.overrideWith((ref) => controller),
          consentServiceProvider.overrideWith((ref) => consent),
        ],
        child: MaterialApp.router(routerConfig: router),
      ),
    );

    await tester.enterText(
      find.byType(TextFormField).at(0),
      'demo-b4c9a28@example.invalid',
    );
    await tester.enterText(find.byType(TextFormField).at(1), 'correct-pass');
    await tester.testTextInput.receiveAction(TextInputAction.done);
    await tester.pump();
    await tester.pumpAndSettle();

    verify(
      () => repo.register(email: 'demo-b4c9a28@example.invalid', password: 'correct-pass'),
    ).called(1);
    expect(find.text('home'), findsOneWidget);
  });
  testWidgets('gift checkbox reveals and clears the optional code field', (
    tester,
  ) async {
    await _giftSignup(tester);
    expect(find.text('Lämna in presentkort'), findsOneWidget);
    expect(find.byKey(const ValueKey('signup-gift-code')), findsNothing);
    await _selectGift(tester, code: 'DEMO-ABCD-EFGH-IJKL');
    expect(find.text('Presentkortskod'), findsOneWidget);
    await _selectGift(tester);
    expect(find.byKey(const ValueKey('signup-gift-code')), findsNothing);
    await _selectGift(tester);
    final field = tester.widget<TextFormField>(
      find.byKey(const ValueKey('signup-gift-code')),
    );
    expect(field.controller!.text, isEmpty);
  });

  testWidgets('selected empty gift blocks signup; unselected gift does not', (
    tester,
  ) async {
    final harness = await _giftSignup(tester);
    await _fillSignup(tester);
    await _selectGift(tester);
    await _submitSignup(tester);
    expect(find.text('Ange koden från ditt presentkort.'), findsOneWidget);
    verifyNever(
      () => harness.repo.register(
        email: any(named: 'email'),
        password: any(named: 'password'),
      ),
    );
    await _selectGift(tester);
    await _submitSignup(tester);
    await tester.pumpAndSettle();
    expect(
      harness.router.routeInformationProvider.value.uri.path,
      RoutePath.home,
    );
    expect(harness.container.read(pendingSignupGiftProvider), isNull);
  });

  testWidgets(
    'signup carries gift code through automatic auth redirect without URL or redemption',
    (tester) async {
      final harness = await _giftSignup(tester, automaticRedirect: true);
      const code = 'ABCD-EFGH-IJKL-MNOP-QRST-UVWX-YZ23-4567';
      await _fillSignup(tester);
      await _selectGift(tester, code: code);
      await _submitSignup(tester);
      await tester.pumpAndSettle();
      expect(
        harness.router.routeInformationProvider.value.uri.path,
        RoutePath.giftCardRedeem,
      );
      expect(
        harness.router.routeInformationProvider.value.uri.toString(),
        isNot(contains(code)),
      );
      expect(find.text(code), findsOneWidget);
      expect(find.text('Lös in presentkortet'), findsOneWidget);
      expect(find.text('Din gåva är aktiverad'), findsNothing);
      expect(harness.container.read(pendingSignupGiftProvider), isNull);
      verifyNever(
        () => harness.repo.redeemInvitation(code: any(named: 'code')),
      );
    },
  );

  testWidgets(
    'failed signup retains code for correction but never hands it off',
    (tester) async {
      final harness = await _giftSignup(
        tester,
        fail: true,
        automaticRedirect: true,
      );
      await _fillSignup(tester);
      await _selectGift(tester, code: 'DEMO-ABCD-EFGH-IJKL');
      await _submitSignup(tester);
      await tester.pumpAndSettle();
      expect(
        harness.router.routeInformationProvider.value.uri.path,
        RoutePath.signup,
      );
      expect(
        harness
            .router
            .routeInformationProvider
            .value
            .uri
            .queryParameters['redirect'],
        isNull,
      );
      expect(harness.container.read(pendingSignupGiftProvider), isNull);
      expect(find.text('DEMO-ABCD-EFGH-IJKL'), findsOneWidget);
      expect(find.text('Lös in presentkortet'), findsNothing);
    },
  );

  testWidgets(
    'leaving signup while registration is pending discards gift handoff',
    (tester) async {
      final completion = Completer<void>();
      final harness = await _giftSignup(tester, registration: completion);
      await _fillSignup(tester);
      await _selectGift(tester, code: 'DEMO-ABCD-EFGH-IJKL');
      await _submitSignup(tester);
      harness.router.go(RoutePath.home);
      await tester.pumpAndSettle();
      completion.complete();
      await tester.pumpAndSettle();
      expect(harness.controller.state.hasStoredToken, isTrue);
      expect(harness.container.read(pendingSignupGiftProvider), isNull);
      expect(
        harness.router.routeInformationProvider.value.uri.path,
        RoutePath.home,
      );
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'superseded registration never binds a gift to another auth operation',
    (tester) async {
      final completion = Completer<void>();
      final harness = await _giftSignup(tester, registration: completion);
      await _fillSignup(tester);
      await _selectGift(tester, code: 'DEMO-ABCD-EFGH-IJKL');
      await _submitSignup(tester);
      await harness.controller.logout();
      completion.complete();
      await tester.pumpAndSettle();
      expect(harness.container.read(pendingSignupGiftProvider), isNull);
      expect(
        harness.router.routeInformationProvider.value.uri.path,
        RoutePath.signup,
      );
      expect(harness.controller.state.hasStoredToken, isFalse);
    },
  );

  test('pending signup gift is one-use and bound to account and session', () {
    final pending = PendingSignupGiftController();
    addTearDown(pending.dispose);
    void store() => pending.store(
      code: 'SECRET',
      registeredUserId: 'a',
      sessionGeneration: 3,
    );
    store();
    expect(pending.takeFor('b', sessionGeneration: 3), isNull);
    expect(pending.state, isNull);
    store();
    expect(pending.takeFor('a', sessionGeneration: 4), isNull);
    store();
    pending.retainFor(userId: 'a', sessionGeneration: 3, hasToken: false);
    expect(pending.state, isNull);
    store();
    expect(pending.takeFor('a', sessionGeneration: 3), 'SECRET');
    expect(pending.takeFor('a', sessionGeneration: 3), isNull);
  });

  testWidgets('signup gift form preview', (tester) async {
    const output = String.fromEnvironment('GIFT_SCREENSHOT_DIR');
    if (output.isEmpty) return;
    tester.view.physicalSize = const Size(470, 850);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);
    final boundary = GlobalKey();
    await _giftSignup(tester, boundary: boundary);
    await _selectGift(tester, code: 'DEMO-ABCD-EFGH-IJKL');
    tester.testTextInput.hide();
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
    await tester.runAsync(() async {
      final render =
          boundary.currentContext!.findRenderObject() as RenderRepaintBoundary;
      final image = await render.toImage(pixelRatio: 2);
      final bytes = await image.toByteData(format: ui.ImageByteFormat.png);
      await Directory(output).create(recursive: true);
      await File(
        '$output/skapa-konto-presentkort.png',
      ).writeAsBytes(bytes!.buffer.asUint8List());
      image.dispose();
    });
  });
}
