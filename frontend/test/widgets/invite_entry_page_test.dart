import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:dio/dio.dart';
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
import 'package:aveli/features/invitations/presentation/invite_entry_page.dart';
import 'package:aveli/features/invitations/presentation/pending_invitations_page.dart';
import 'package:aveli/features/invitations/presentation/live_lesson_invitation.dart';
import 'package:aveli/features/profile/presentation/my_subscription_page.dart';
import 'package:aveli/features/auth/presentation/new_password_page.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/gate.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';
import 'package:aveli/shared/utils/backend_assets.dart';

import '../features/widget_screenshots/iphone_widget_screenshot_test_helpers.dart';
import '../helpers/backend_asset_resolver_stub.dart';

class _MockAuthRepository extends Mock implements AuthRepository {}

class _InviteAuthController extends AuthController {
  _InviteAuthController(
    AuthRepository repo, {
    EntryState entry = _completedEntry,
    AuthState? initialState,
    Future<EntryState> Function()? readEntryState,
  }) : super(
         repo,
         AuthHttpObserver(),
         loadEntryState: readEntryState ?? () async => entry,
       ) {
    state = initialState ?? const AuthState(hasStoredToken: false);
  }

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

  testWidgets(
    'backend create_password action renders locked invitation identity',
    (tester) async {
      final repo = _MockAuthRepository();
      when(() => repo.getInvitationEntryState('INV123')).thenAnswer(
        (_) async => const InvitationEntryResponse(
          valid: true,
          expired: false,
          redeemed: false,
          requiresAuth: true,
          email: 'demo-2d985f6@example.invalid',
          teacherDisplayName: 'Aveli Teacher',
          hasMembership: true,
          hasCourseAccess: true,
          nextAction: InvitationEntryAction.createPassword,
        ),
      );
      final controller = _InviteAuthController(repo);
      final router = GoRouter(
        initialLocation: RoutePath.inviteWithToken('INV123'),
        routes: [
          GoRoute(
            path: RoutePath.invite,
            name: AppRoute.invite,
            builder: (context, state) =>
                InviteEntryPage(token: state.pathParameters['token']!),
          ),
          GoRoute(
            path: RoutePath.home,
            name: AppRoute.home,
            builder: (context, _) => const Text('home'),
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
            authRepositoryProvider.overrideWith((ref) => repo),
            authControllerProvider.overrideWith((ref) => controller),
          ],
          child: MaterialApp.router(routerConfig: router),
        ),
      );
      await tester.pump();
      await tester.pump();

      expect(find.text('demo-2d985f6@example.invalid'), findsOneWidget);
      expect(
        find.text('Du har blivit inbjuden av Aveli Teacher'),
        findsOneWidget,
      );
      expect(find.text('Skapa lösenord'), findsOneWidget);
      expect(find.text('Skapa konto'), findsNothing);
      expect(find.text('Logga in'), findsNothing);
      expect(find.byType(TextFormField), findsOneWidget);
      expect(
        find.byWidgetPredicate(
          (widget) => widget is TextField && widget.obscureText,
          description: 'locked invite password field',
        ),
        findsOneWidget,
      );
      expect(find.text('home'), findsNothing);
    },
  );

  for (final entry in iphoneScreenshotViewports.entries) {
    final width = entry.key;
    final size = entry.value;

    testWidgets('invite screen compact snapshot $width', (tester) async {
      setIphoneViewport(tester, size);
      addTearDown(() => resetIphoneViewport(tester));

      final repo = _MockAuthRepository();
      when(() => repo.getInvitationEntryState('INV123')).thenAnswer(
        (_) async => const InvitationEntryResponse(
          valid: true,
          expired: false,
          redeemed: false,
          requiresAuth: true,
          email: 'demo-2d985f6@example.invalid',
          teacherDisplayName: 'Aveli Teacher',
          hasMembership: true,
          hasCourseAccess: true,
          nextAction: InvitationEntryAction.createPassword,
        ),
      );
      final controller = _InviteAuthController(repo);
      final router = GoRouter(
        initialLocation: RoutePath.inviteWithToken('INV123'),
        routes: [
          GoRoute(
            path: RoutePath.invite,
            name: AppRoute.invite,
            builder: (context, state) =>
                InviteEntryPage(token: state.pathParameters['token']!),
          ),
          GoRoute(
            path: RoutePath.home,
            name: AppRoute.home,
            builder: (context, _) => const Text('home'),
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
            authRepositoryProvider.overrideWith((ref) => repo),
            authControllerProvider.overrideWith((ref) => controller),
          ],
          child: MaterialApp.router(routerConfig: router),
        ),
      );
      await tester.pump();
      await tester.pump();

      expectNoUnexpectedFlutterErrors(
        tester,
        context: 'invite compact $width has no overflow',
      );
      await expectReachable(
        tester,
        find.widgetWithText(FilledButton, 'Fortsätt'),
        reason: 'invite compact $width CTA reachable',
      );
    });
  }

  testWidgets('existing account authenticates inside its invitation', (
    tester,
  ) async {
    final repo = _MockAuthRepository();
    when(() => repo.getInvitationEntryState('INV123')).thenAnswer(
      (_) async =>
          _entry(InvitationEntryAction.authenticate, resetAllowed: true),
    );
    when(
      () => repo.activateInvitation(
        token: 'INV123',
        password: 'existing-password',
        shouldAcceptSession: any(named: 'shouldAcceptSession'),
      ),
    ).thenAnswer((_) async {});
    final router = await _pumpRecovery(tester, repo, entry: _welcomeEntry);

    expect(find.text('Skapa lösenord'), findsNothing);
    expect(find.text('Logga in för att fortsätta'), findsOneWidget);
    expect(find.text('Glömt lösenordet?'), findsOneWidget);
    expect(find.byType(TextFormField), findsOneWidget);
    await tester.enterText(find.byType(TextFormField), 'existing-password');
    await tester.ensureVisible(find.text('Logga in och fortsätt'));
    await tester.tap(find.text('Logga in och fortsätt'));
    await tester.pump();
    await tester.pump();

    expect(router.routeInformationProvider.value.uri.path, RoutePath.home);
    verify(() => repo.completeWelcome()).called(1);
    verify(
      () => repo.activateInvitation(
        token: 'INV123',
        password: 'existing-password',
        shouldAcceptSession: any(named: 'shouldAcceptSession'),
      ),
    ).called(1);
    verifyNever(
      () => repo.login(
        email: any(named: 'email'),
        password: any(named: 'password'),
      ),
    );
    verifyNever(
      () => repo.register(
        email: any(named: 'email'),
        password: any(named: 'password'),
      ),
    );
  });

  for (final redeemed in [false, true]) {
    testWidgets(
      'matching signed-in account explicitly continues, redeemed=$redeemed',
      (tester) async {
        final repo = _MockAuthRepository();
        when(() => repo.getInvitationEntryState('INV123')).thenAnswer(
          (_) async => _entry(
            InvitationEntryAction.continueInvitation,
            redeemed: redeemed,
          ),
        );
        when(
          () => repo.continueInvitation(
            token: 'INV123',
            shouldAcceptSession: any(named: 'shouldAcceptSession'),
          ),
        ).thenAnswer((_) async {});
        final router = await _pumpRecovery(tester, repo);

        expect(find.byType(TextFormField), findsNothing);
        verifyNever(
          () => repo.continueInvitation(
            token: 'INV123',
            shouldAcceptSession: any(named: 'shouldAcceptSession'),
          ),
        );
        await tester.ensureVisible(find.text('Fortsätt'));
        await tester.tap(find.text('Fortsätt'));
        await tester.pump();
        await tester.pump();

        verify(
          () => repo.continueInvitation(
            token: 'INV123',
            shouldAcceptSession: any(named: 'shouldAcceptSession'),
          ),
        ).called(1);
        expect(router.routeInformationProvider.value.uri.path, RoutePath.home);
      },
    );
  }

  testWidgets(
    'wrong account requires explicit logout and keeps invitation URL',
    (tester) async {
      final repo = _MockAuthRepository();
      var loggedOut = false;
      when(() => repo.getInvitationEntryState('INV123')).thenAnswer(
        (_) async => _entry(
          loggedOut
              ? InvitationEntryAction.authenticate
              : InvitationEntryAction.accountMismatch,
        ),
      );
      when(() => repo.logout()).thenAnswer((_) async {
        loggedOut = true;
      });
      final router = await _pumpRecovery(tester, repo);

      expect(find.text('Du är inloggad på ett annat konto'), findsOneWidget);
      expect(find.byType(TextFormField), findsNothing);
      verifyNever(() => repo.logout());
      await tester.ensureVisible(find.text('Logga ut och byt konto'));
      await tester.tap(find.text('Logga ut och byt konto'));
      await tester.pump();
      await tester.pump();

      verify(() => repo.logout()).called(1);
      expect(router.routeInformationProvider.value.uri.path, '/invite/INV123');
      expect(find.text('Logga in för att fortsätta'), findsOneWidget);
      verifyNever(
        () => repo.continueInvitation(
          token: any(named: 'token'),
          shouldAcceptSession: any(named: 'shouldAcceptSession'),
        ),
      );
    },
  );

  testWidgets(
    'reset request keeps invitation and is sent only after explicit press',
    (tester) async {
      final repo = _MockAuthRepository();
      when(() => repo.getInvitationEntryState('INV123')).thenAnswer(
        (_) async =>
            _entry(InvitationEntryAction.authenticate, resetAllowed: true),
      );
      when(
        () => repo.requestInvitationPasswordReset(
          email: 'demo-2d985f6@example.invalid',
          invitationToken: 'INV123',
        ),
      ).thenAnswer((_) async {});
      final router = await _pumpRecovery(tester, repo);

      verifyNever(
        () => repo.requestInvitationPasswordReset(
          email: any(named: 'email'),
          invitationToken: any(named: 'invitationToken'),
        ),
      );
      await tester.ensureVisible(find.text('Glömt lösenordet?'));
      await tester.tap(find.text('Glömt lösenordet?'));
      await tester.pump();
      await tester.pump();

      expect(router.routeInformationProvider.value.uri.path, '/invite/INV123');
      expect(
        find.textContaining('kommer du tillbaka till din inbjudan'),
        findsOneWidget,
      );
      verify(
        () => repo.requestInvitationPasswordReset(
          email: 'demo-2d985f6@example.invalid',
          invitationToken: 'INV123',
        ),
      ).called(1);
    },
  );

  testWidgets('reset button follows backend permission', (tester) async {
    final repo = _MockAuthRepository();
    when(
      () => repo.getInvitationEntryState('INV123'),
    ).thenAnswer((_) async => _entry(InvitationEntryAction.authenticate));
    await _pumpRecovery(tester, repo);
    expect(find.text('Glömt lösenordet?'), findsNothing);
  });

  for (final action in [
    InvitationEntryAction.expired,
    InvitationEntryAction.unavailable,
  ]) {
    testWidgets(
      '$action cannot expose an authentication or acceptance action',
      (tester) async {
        final repo = _MockAuthRepository();
        when(
          () => repo.getInvitationEntryState('INV123'),
        ).thenAnswer((_) async => _entry(action));
        final router = await _pumpRecovery(tester, repo);
        expect(find.byType(TextFormField), findsNothing);
        expect(find.text('Fortsätt'), findsNothing);
        expect(find.text('Logga in och fortsätt'), findsNothing);
        expect(find.text('Glömt lösenordet?'), findsNothing);
        expect(
          router.routeInformationProvider.value.uri.path,
          '/invite/INV123',
        );
      },
    );
  }

  testWidgets(
    'temporary entry failure can retry without calling invitation invalid',
    (tester) async {
      final repo = _MockAuthRepository();
      var calls = 0;
      when(() => repo.getInvitationEntryState('INV123')).thenAnswer((_) async {
        if (calls++ == 0) {
          throw ServerFailure(message: 'Tillfälligt serverfel.');
        }
        return _entry(InvitationEntryAction.authenticate);
      });
      await _pumpRecovery(tester, repo);
      expect(find.text('Ogiltig inbjudan'), findsNothing);
      await tester.ensureVisible(find.text('Försök igen'));
      await tester.tap(find.text('Försök igen'));
      await tester.pump();
      await tester.pump();
      expect(find.text('Logga in för att fortsätta'), findsOneWidget);
    },
  );

  testWidgets('invalid password remains on invitation with recovery choices', (
    tester,
  ) async {
    final repo = _MockAuthRepository();
    when(() => repo.getInvitationEntryState('INV123')).thenAnswer(
      (_) async =>
          _entry(InvitationEntryAction.authenticate, resetAllowed: true),
    );
    when(
      () => repo.activateInvitation(
        token: 'INV123',
        password: 'wrong-password',
        shouldAcceptSession: any(named: 'shouldAcceptSession'),
      ),
    ).thenThrow(
      ValidationFailure(
        message: 'Invalid password',
        code: 'INVITATION_INVALID_PASSWORD',
      ),
    );
    final router = await _pumpRecovery(tester, repo);
    await tester.enterText(find.byType(TextFormField), 'wrong-password');
    await tester.ensureVisible(find.text('Logga in och fortsätt'));
    await tester.tap(find.text('Logga in och fortsätt'));
    await tester.pump();
    await tester.pump();
    expect(router.routeInformationProvider.value.uri.path, '/invite/INV123');
    expect(find.textContaining('Lösenordet stämmer inte'), findsOneWidget);
    expect(find.text('Glömt lösenordet?'), findsOneWidget);
    verifyNever(() => repo.logout());
  });

  testWidgets(
    'password reset returns to backend invitation without redeeming it',
    (tester) async {
      final repo = _MockAuthRepository();
      when(
        () => repo.resetPasswordWithContinuation(
          token: 'reset-fixture',
          newPassword: 'changed-password',
        ),
      ).thenAnswer((_) async => '/invite/INV123');
      when(
        () => repo.getInvitationEntryState('INV123'),
      ).thenAnswer((_) async => _entry(InvitationEntryAction.authenticate));
      final router = await _pumpRecovery(
        tester,
        repo,
        initialLocation: '/reset-password?token=reset-fixture',
      );
      await tester.enterText(
        find.byType(TextFormField).at(0),
        'changed-password',
      );
      await tester.enterText(
        find.byType(TextFormField).at(1),
        'changed-password',
      );
      await tester.ensureVisible(find.text('Spara nytt lösenord'));
      await tester.tap(find.text('Spara nytt lösenord'));
      await tester.pump();
      await tester.pump();
      expect(router.routeInformationProvider.value.uri.path, '/invite/INV123');
      expect(find.text('Logga in för att fortsätta'), findsOneWidget);
      verifyNever(
        () => repo.continueInvitation(
          token: any(named: 'token'),
          shouldAcceptSession: any(named: 'shouldAcceptSession'),
        ),
      );
    },
  );

  testWidgets(
    'expired reset retains its route and explains invitation recovery',
    (tester) async {
      final repo = _MockAuthRepository();
      when(
        () => repo.resetPasswordWithContinuation(
          token: 'expired-reset-fixture',
          newPassword: 'changed-password',
        ),
      ).thenThrow(
        ValidationFailure(message: 'Återställningslänken har gått ut.'),
      );
      final router = await _pumpRecovery(
        tester,
        repo,
        initialLocation: '/reset-password?token=expired-reset-fixture',
      );
      await tester.enterText(
        find.byType(TextFormField).at(0),
        'changed-password',
      );
      await tester.enterText(
        find.byType(TextFormField).at(1),
        'changed-password',
      );
      await tester.ensureVisible(find.text('Spara nytt lösenord'));
      await tester.tap(find.text('Spara nytt lösenord'));
      await tester.pump();
      await tester.pump();
      expect(
        router.routeInformationProvider.value.uri.path,
        RoutePath.resetPassword,
      );
      expect(find.textContaining('ursprungliga inbjudan'), findsOneWidget);
      verifyNever(() => repo.getInvitationEntryState(any()));
    },
  );

  testWidgets(
    'pending invitation list accepts explicitly then follows entry state',
    (tester) async {
      final repo = _MockAuthRepository();
      when(() => repo.getPendingInvitations()).thenAnswer(
        (_) async => const [
          PendingInvitation(
            id: 'invitation-id',
            teacherDisplayName: 'Aveli Teacher',
            hasMembership: true,
            courseTitles: ['Introduktionskurs'],
            membershipDurationValue: 30,
            membershipDurationUnit: 'days',
          ),
        ],
      );
      when(
        () => repo.acceptPendingInvitation(
          invitationId: 'invitation-id',
          shouldAcceptSession: any(named: 'shouldAcceptSession'),
        ),
      ).thenAnswer((_) async {});
      final router = await _pumpRecovery(
        tester,
        repo,
        initialLocation: RoutePath.invitations,
        entry: _welcomeEntry,
      );
      expect(find.text('Inbjudan från Aveli Teacher'), findsOneWidget);
      expect(find.text('Introduktionskurs'), findsOneWidget);
      verifyNever(
        () => repo.acceptPendingInvitation(
          invitationId: any(named: 'invitationId'),
          shouldAcceptSession: any(named: 'shouldAcceptSession'),
        ),
      );
      await tester.ensureVisible(find.text('Acceptera inbjudan'));
      await tester.tap(find.text('Acceptera inbjudan'));
      await tester.pump();
      await tester.pump();
      verify(
        () => repo.acceptPendingInvitation(
          invitationId: 'invitation-id',
          shouldAcceptSession: any(named: 'shouldAcceptSession'),
        ),
      ).called(1);
      expect(router.routeInformationProvider.value.uri.path, RoutePath.home);
      verify(() => repo.completeWelcome()).called(1);
    },
  );

  for (final pending in [false, true]) {
    testWidgets(
      'checkout reconciliation preserves ${pending ? 'pending' : 'direct'} invitation and permits explicit retry',
      (tester) async {
        const initialEntry = EntryState(
          canEnterApp: false,
          onboardingState: 'completed',
          onboardingCompleted: true,
          membershipActive: false,
          needsOnboarding: false,
          needsPayment: true,
          pendingInvitationCount: 1,
          role: 'learner',
        );
        final repo = _MockAuthRepository();
        when(() => repo.getInvitationEntryState('INV123')).thenAnswer(
          (_) async => _entry(InvitationEntryAction.continueInvitation),
        );
        when(() => repo.getPendingInvitations()).thenAnswer(
          (_) async => const [
            PendingInvitation(
              id: 'invitation-id',
              teacherDisplayName: 'Aveli Teacher',
              hasMembership: true,
              courseTitles: ['Introduktionskurs'],
            ),
          ],
        );
        var attempts = 0;
        Future<void> activate() async {
          attempts += 1;
          if (attempts == 1) {
            final request = RequestOptions(
              path: pending
                  ? '/auth/invitations/invitation-id/accept'
                  : '/auth/invitations/activate',
            );
            throw DioException(
              requestOptions: request,
              type: DioExceptionType.badResponse,
              response: Response(
                requestOptions: request,
                statusCode: 409,
                data: {
                  'detail': {
                    'code': 'INVITATION_CHECKOUT_RECONCILIATION_REQUIRED',
                  },
                },
              ),
            );
          }
        }

        when(
          () => repo.continueInvitation(
            token: 'INV123',
            shouldAcceptSession: any(named: 'shouldAcceptSession'),
          ),
        ).thenAnswer((_) => activate());
        when(
          () => repo.acceptPendingInvitation(
            invitationId: 'invitation-id',
            shouldAcceptSession: any(named: 'shouldAcceptSession'),
          ),
        ).thenAnswer((_) => activate());
        final location = pending ? RoutePath.invitations : '/invite/INV123';
        final router = await _pumpRecovery(
          tester,
          repo,
          initialLocation: location,
          initialState: const AuthState(
            entryState: initialEntry,
            hasStoredToken: true,
            sessionUserId: 'learner-id',
            sessionGeneration: 7,
          ),
        );
        final button = find.text(pending ? 'Acceptera inbjudan' : 'Fortsätt');
        await tester.ensureVisible(button);
        await tester.tap(button);
        await tester.pump();
        await tester.pump();
        expect(attempts, 1);
        expect(router.routeInformationProvider.value.uri.path, location);
        expect(
          find.textContaining('En påbörjad betalning behöver kontrolleras'),
          findsOneWidget,
        );
        expect(
          find.textContaining('Slutför inte en ny betalning'),
          findsOneWidget,
        );
        expect(find.textContaining('Kontakta Avelis support'), findsOneWidget);
        expect(find.text('Visa mitt medlemskap'), findsNothing);
        final page = find.byType(
          pending ? PendingInvitationsPage : InviteEntryPage,
        );
        final container = ProviderScope.containerOf(tester.element(page));
        final retained = container.read(authControllerProvider);
        expect(retained.sessionUserId, 'learner-id');
        expect(retained.hasStoredToken, isTrue);
        expect(retained.entryState?.pendingInvitationCount, 1);
        await tester.ensureVisible(button);
        await tester.tap(button);
        await tester.pump();
        await tester.pump();
        expect(attempts, 2);
        expect(router.routeInformationProvider.value.uri.path, RoutePath.home);
      },
    );
  }

  testWidgets(
    'refused pending invitation can open membership without starting checkout',
    (tester) async {
      const entry = EntryState(
        canEnterApp: false,
        onboardingState: 'incomplete',
        onboardingCompleted: false,
        membershipActive: false,
        needsOnboarding: true,
        needsPayment: true,
        pendingInvitationCount: 1,
        role: 'learner',
        membership: EntryMembership(
          isActive: false,
          lifecycleState: EntryMembershipLifecycleState.none,
          futureBillingState: EntryMembershipFutureBillingState.none,
          canPurchase: true,
        ),
      );
      final repo = _MockAuthRepository();
      when(() => repo.getPendingInvitations()).thenAnswer(
        (_) async => const [
          PendingInvitation(
            id: 'invitation-id',
            teacherDisplayName: 'Aveli Teacher',
            hasMembership: true,
            courseTitles: ['Introduktionskurs'],
          ),
        ],
      );
      when(
        () => repo.acceptPendingInvitation(
          invitationId: 'invitation-id',
          shouldAcceptSession: any(named: 'shouldAcceptSession'),
        ),
      ).thenThrow(ValidationFailure(message: 'Inbjudan kunde inte aktiveras.'));
      final router = await _pumpRecovery(
        tester,
        repo,
        initialLocation: RoutePath.invitations,
        entry: entry,
      );
      expect(find.text('Visa mitt medlemskap'), findsNothing);
      await tester.ensureVisible(find.text('Acceptera inbjudan'));
      await tester.tap(find.text('Acceptera inbjudan'));
      await tester.pump();
      await tester.pump();
      expect(
        router.routeInformationProvider.value.uri.path,
        RoutePath.invitations,
      );
      expect(find.text('Inbjudan kunde inte aktiveras.'), findsOneWidget);
      await tester.ensureVisible(find.text('Visa mitt medlemskap'));
      await tester.tap(find.text('Visa mitt medlemskap'));
      await tester.pump();
      await tester.pump();
      expect(
        router.routeInformationProvider.value.uri.path,
        RoutePath.profileSubscription,
      );
      expect(
        RoutePath.hasInvitationMembershipChoice(
          router.routeInformationProvider.value.uri,
        ),
        isTrue,
      );
      expect(find.text('Mitt medlemskap'), findsOneWidget);
      expect(entry.pendingInvitationCount, 1);
      expect(entry.canEnterApp, isFalse);
      await tester.ensureVisible(find.text('Teckna medlemskap'));
      await tester.tap(find.text('Teckna medlemskap'));
      await tester.pump();
      expect(
        router.routeInformationProvider.value.uri.path,
        RoutePath.checkoutMembership,
      );
      expect(
        RoutePath.hasInvitationMembershipChoice(
          router.routeInformationProvider.value.uri,
        ),
        isTrue,
      );
      verify(
        () => repo.acceptPendingInvitation(
          invitationId: 'invitation-id',
          shouldAcceptSession: any(named: 'shouldAcceptSession'),
        ),
      ).called(1);
    },
  );

  test(
    'invite activation repository submits token/password only and stores tokens',
    () {
      final authRepository = _readFrontendFile('lib/api/auth_repository.dart');
      final apiPaths = _readFrontendFile('lib/api/api_paths.dart');
      final method =
          _memberSource(authRepository, '_submitInvitationActivation({') +
          _memberSource(authRepository, 'Future<void> _saveInvitationSession(');

      expect(apiPaths, contains("authInvitationsActivate"));
      expect(apiPaths, contains("'/auth/invitations/activate'"));
      expect(method, contains('authInvitationsActivate'));
      expect(method, contains('token'));
      expect(method, contains('password'));
      expect(method, isNot(contains('email')));
      expect(method, contains('saveTokens'));
      expect(method, contains('kApiHandleForbiddenLocallyExtraKey'));
      expect(method, isNot(contains('skipAuth: true')));
      expect(method, isNot(contains('RoutePath.home')));
      expect(method, isNot(contains('redirect')));
    },
  );

  test(
    'invite activation controller refreshes entry state after activation',
    () {
      final authController = _readFrontendFile(
        'lib/core/auth/auth_controller.dart',
      );
      final method = _memberSource(
        authController,
        '_completeInvitationActivation({',
      );

      expect(method, contains('await activate('));
      expect(method, contains('_fetchEntryState'));
      expect(method, isNot(contains('redeemInvitationToken')));
      expect(method, isNot(contains('redeemInvitationCode')));
      expect(method, isNot(contains('RoutePath.home')));
    },
  );

  test(
    'invite entry page does not contain generic auth or redeem-only branch',
    () {
      final page = _readFrontendFile(
        'lib/features/invitations/presentation/invite_entry_page.dart',
      );

      expect(page, contains('activateInvitation'));
      expect(page, contains('teacherDisplayName'));
      expect(page, contains('Du har blivit inbjuden av'));
      expect(page, isNot(contains('AppRoute.signup')));
      expect(page, isNot(contains('AppRoute.login')));
      expect(page, isNot(contains('redeemInvitationToken')));
      expect(page, isNot(contains('redeemInvitationCode')));
      expect(page, isNot(contains('RoutePath.home')));
    },
  );
}

String _readFrontendFile(String path) => File(path).readAsStringSync();

const _completedEntry = EntryState(
  canEnterApp: true,
  onboardingState: 'completed',
  onboardingCompleted: true,
  membershipActive: true,
  needsOnboarding: false,
  needsPayment: false,
  role: 'learner',
);
const _welcomeEntry = EntryState(
  canEnterApp: false,
  onboardingState: 'welcome_pending',
  onboardingCompleted: false,
  membershipActive: true,
  needsOnboarding: true,
  needsPayment: false,
  role: 'learner',
);

InvitationEntryResponse _entry(
  InvitationEntryAction action, {
  bool redeemed = false,
  bool resetAllowed = false,
}) => InvitationEntryResponse(
  valid: true,
  expired: false,
  redeemed: redeemed,
  requiresAuth: true,
  email: 'demo-2d985f6@example.invalid',
  teacherDisplayName: 'Aveli Teacher',
  hasMembership: true,
  hasCourseAccess: true,
  nextAction: action,
  passwordResetAllowed: resetAllowed,
);

Future<GoRouter> _pumpRecovery(
  WidgetTester tester,
  _MockAuthRepository repo, {
  EntryState entry = _completedEntry,
  String initialLocation = '/invite/INV123',
  AuthState? initialState,
}) async {
  var currentEntry = entry;
  when(() => repo.completeWelcome()).thenAnswer((_) async {
    currentEntry = _completedEntry;
  });
  when(() => repo.currentToken()).thenAnswer((_) async => 'fixture-session');
  final controller = _InviteAuthController(
    repo,
    entry: entry,
    initialState: initialState,
    readEntryState: () async => currentEntry,
  );
  final router = GoRouter(
    initialLocation: initialLocation,
    routes: [
      GoRoute(
        path: RoutePath.invite,
        name: AppRoute.invite,
        builder: (context, state) =>
            InviteEntryPage(token: state.pathParameters['token']!),
      ),
      GoRoute(
        path: RoutePath.invitations,
        name: AppRoute.invitations,
        builder: (context, state) => const PendingInvitationsPage(),
      ),
      GoRoute(
        path: RoutePath.resetPassword,
        name: AppRoute.resetPassword,
        builder: (context, state) =>
            NewPasswordPage(token: state.uri.queryParameters['token']),
      ),
      GoRoute(
        path: RoutePath.profileSubscription,
        name: AppRoute.profileSubscription,
        builder: (context, state) => const MySubscriptionPage(),
      ),
      for (final route in <(String, String)>[
        (RoutePath.home, AppRoute.home),
        (RoutePath.welcome, AppRoute.welcome),
        (RoutePath.login, AppRoute.login),
        (RoutePath.boot, AppRoute.boot),
        (RoutePath.createProfile, AppRoute.createProfile),
        (RoutePath.checkoutMembership, AppRoute.checkoutMembership),
      ])
        GoRoute(
          path: route.$1,
          name: route.$2,
          builder: (context, state) => Text(route.$1),
        ),
    ],
  );
  addTearDown(router.dispose);
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        ..._appShellOverrides(),
        invitedLessonsProvider.overrideWith((ref) async => const []),
        authRepositoryProvider.overrideWith((ref) => repo),
        authControllerProvider.overrideWith((ref) => controller),
      ],
      child: MaterialApp.router(routerConfig: router),
    ),
  );
  await tester.pump();
  await tester.pump();
  return router;
}

String _memberSource(String source, String memberName) {
  final start = source.indexOf(memberName);
  if (start == -1) return '';
  final nextMember = source.indexOf('\n  Future', start + memberName.length);
  if (nextMember == -1) {
    return source.substring(start);
  }
  return source.substring(start, nextMember);
}
