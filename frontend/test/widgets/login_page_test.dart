import 'dart:async';
import 'dart:convert';

import 'package:dio/dio.dart';
// ignore_for_file: deprecated_member_use_from_same_package

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
import 'package:mocktail/mocktail.dart';

import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/data/models/profile.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/features/auth/presentation/login_page.dart';
import 'package:aveli/gate.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';
import 'package:aveli/shared/utils/backend_assets.dart';

import '../helpers/backend_asset_resolver_stub.dart';

class _MockAuthRepository extends Mock implements AuthRepository {}

class _TestAuthController extends AuthController {
  _TestAuthController(AuthRepository repo)
    : super(
        repo,
        AuthHttpObserver(),
        loadEntryState: () async => const EntryState(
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

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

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

  testWidgets('LoginPage shows the standard error message after failed sign-in', (
    tester,
  ) async {
    final repo = _MockAuthRepository();
    final error = DioException(
      requestOptions: RequestOptions(path: '/auth/login'),
      response: Response(
        requestOptions: RequestOptions(path: '/auth/login'),
        statusCode: 401,
        data: const {
          'status': 'error',
          'error_code': 'invalid_credentials',
          'message': 'Fel e-postadress eller losenord.',
        },
      ),
      type: DioExceptionType.badResponse,
    );

    when(
      () => repo.login(
        email: any(named: 'email'),
        password: any(named: 'password'),
      ),
    ).thenThrow(error);
    when(() => repo.currentToken()).thenAnswer((_) async => null);

    final controller = _TestAuthController(repo);

    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          ..._appShellOverrides(),
          authControllerProvider.overrideWith((ref) => controller),
        ],
        child: const MaterialApp(home: LoginPage()),
      ),
    );

    await tester.enterText(
      find.byType(TextFormField).at(0),
      'demo-b4c9a28@example.invalid',
    );
    await tester.enterText(find.byType(TextFormField).at(1), 'wrong-pass');

    await tester.tap(find.widgetWithText(FilledButton, 'Logga in'));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));

    expect(
      find.descendant(
        of: find.byKey(const ValueKey('login-error')),
        matching: find.text('Fel e-postadress eller losenord.'),
      ),
      findsOneWidget,
    );
    expect(gate.allowed, isFalse);
  });

  testWidgets('successful login redirects to home', (tester) async {
    final repo = _MockAuthRepository();
    final profile = Profile(
      id: 'user-1',
      email: 'demo-b4c9a28@example.invalid',
      createdAt: DateTime.utc(2024, 1, 1),
      updatedAt: DateTime.utc(2024, 1, 2),
    );

    when(
      () => repo.login(
        email: any(named: 'email'),
        password: any(named: 'password'),
      ),
    ).thenAnswer((_) async => profile);
    when(() => repo.currentToken()).thenAnswer((_) async => null);
    when(() => repo.getCurrentProfile()).thenAnswer((_) async => profile);

    final controller = _TestAuthController(repo);
    final router = GoRouter(
      initialLocation: RoutePath.login,
      routes: [
        GoRoute(
          path: RoutePath.login,
          name: AppRoute.login,
          builder: (context, _) => const LoginPage(),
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

    await tester.enterText(
      find.byType(TextFormField).at(0),
      'demo-b4c9a28@example.invalid',
    );
    await tester.enterText(find.byType(TextFormField).at(1), 'correct-pass');

    await tester.tap(find.widgetWithText(FilledButton, 'Logga in'));
    await tester.pump();
    await tester.pumpAndSettle();

    expect(find.text('home'), findsOneWidget);
    expect(router.routeInformationProvider.value.uri.path, RoutePath.home);
  });

  testWidgets('successful login preserves invite redirect route', (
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
      () => repo.login(
        email: any(named: 'email'),
        password: any(named: 'password'),
      ),
    ).thenAnswer((_) async {});
    when(() => repo.currentToken()).thenAnswer((_) async => null);
    when(() => repo.getCurrentProfile()).thenAnswer((_) async => profile);

    final controller = _TestAuthController(repo);
    final router = GoRouter(
      initialLocation: Uri(
        path: RoutePath.login,
        queryParameters: {'redirect': invitePath},
      ).toString(),
      routes: [
        GoRoute(
          path: RoutePath.login,
          name: AppRoute.login,
          builder: (context, state) =>
              LoginPage(redirectPath: state.uri.queryParameters['redirect']),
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

    await tester.tap(find.widgetWithText(FilledButton, 'Logga in'));
    await tester.pump();
    await tester.pumpAndSettle();

    expect(router.routeInformationProvider.value.uri.path, invitePath);
    expect(find.text('invite'), findsOneWidget);
    expect(find.text('create-profile'), findsNothing);
    verifyNever(() => repo.redeemInvitation(code: any(named: 'code')));
  });

  testWidgets('successful login never honours a membership checkout redirect', (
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
      () => repo.login(
        email: any(named: 'email'),
        password: any(named: 'password'),
      ),
    ).thenAnswer((_) async {});
    when(() => repo.currentToken()).thenAnswer((_) async => null);
    when(() => repo.getCurrentProfile()).thenAnswer((_) async => profile);

    final controller = _TestAuthController(repo);
    final router = GoRouter(
      initialLocation: Uri(
        path: RoutePath.login,
        queryParameters: {'redirect': RoutePath.checkoutMembership},
      ).toString(),
      routes: [
        GoRoute(
          path: RoutePath.login,
          name: AppRoute.login,
          builder: (context, state) =>
              LoginPage(redirectPath: state.uri.queryParameters['redirect']),
        ),
        GoRoute(
          path: RoutePath.home,
          name: AppRoute.home,
          builder: (context, _) => const Text('home'),
        ),
        GoRoute(
          path: RoutePath.checkoutMembership,
          name: AppRoute.checkoutMembership,
          builder: (context, _) => const Text('checkout'),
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

    await tester.tap(find.widgetWithText(FilledButton, 'Logga in'));
    await tester.pump();
    await tester.pumpAndSettle();

    expect(router.routeInformationProvider.value.uri.path, RoutePath.home);
    expect(find.text('home'), findsOneWidget);
    expect(find.text('checkout'), findsNothing);
  });
}
