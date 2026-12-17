// ignore_for_file: deprecated_member_use_from_same_package

import 'dart:async';
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:mocktail/mocktail.dart';

import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:aveli/data/models/profile.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/gate.dart';

class _MockAuthRepository extends Mock implements AuthRepository {}

void main() {
  group('AuthController', () {
    late _MockAuthRepository repo;
    late AuthController controller;
    late AuthHttpObserver observer;

    final profile = Profile(
      id: 'user-1',
      email: 'demo-b4c9a28@example.invalid',
      createdAt: DateTime.utc(2024, 1, 1),
      updatedAt: DateTime.utc(2024, 1, 1),
      displayName: 'Test User',
    );
    const entryState = EntryState(
      canEnterApp: true,
      onboardingState: 'completed',
      onboardingCompleted: true,
      membershipActive: true,
      needsOnboarding: false,
      needsPayment: false,
      role: 'learner',
    );

    setUp(() {
      repo = _MockAuthRepository();
      observer = AuthHttpObserver();
      when(() => repo.currentToken()).thenAnswer((_) async => null);
      controller = AuthController(repo, observer);
      gate.reset();
    });

    tearDown(() {
      observer.dispose();
    });

    test('loadSession hydrates profile when a token exists', () async {
      controller.dispose();
      controller = AuthController(
        repo,
        observer,
        loadEntryState: () async => entryState,
      );
      when(() => repo.currentToken()).thenAnswer((_) async => 'token');
      when(() => repo.getCurrentProfile()).thenAnswer((_) async => profile);

      await controller.loadSession();
      await Future<void>.delayed(Duration.zero);

      expect(controller.state.profile, equals(profile));
      expect(controller.state.hasStoredToken, isTrue);
      expect(controller.state.isLoading, isFalse);
      expect(gate.allowed, isFalse);
      verify(() => repo.getCurrentProfile()).called(1);
      verifyNever(() => repo.logout());
    });

    test('loadSession stores backend-owned entry state', () async {
      var entryStateLoads = 0;
      controller.dispose();
      controller = AuthController(
        repo,
        observer,
        loadEntryState: () async {
          entryStateLoads += 1;
          return entryState;
        },
      );
      when(() => repo.currentToken()).thenAnswer((_) async => 'token');
      when(() => repo.getCurrentProfile()).thenAnswer((_) async => profile);

      await controller.loadSession();
      await Future<void>.delayed(Duration.zero);

      expect(controller.state.profile, equals(profile));
      expect(controller.state.entryState, equals(entryState));
      expect(controller.state.isAuthenticated, isTrue);
      expect(entryStateLoads, 1);
    });

    test('profile without backend entry state is not app-entry', () {
      final state = AuthState(profile: profile, hasStoredToken: true);

      expect(state.isAuthenticated, isFalse);
    });

    test(
      'invitation refusal preserves the current identity and entry authority',
      () async {
        controller.dispose();
        controller = AuthController(
          repo,
          observer,
          loadEntryState: () async => entryState,
        );
        when(
          () => repo.currentToken(),
        ).thenAnswer((_) async => _jwtForSubject('existing-user'));
        await controller.loadSession(hydrateProfile: false);
        final before = controller.state;
        when(
          () => repo.continueInvitation(
            token: 'INV123',
            shouldAcceptSession: any(named: 'shouldAcceptSession'),
          ),
        ).thenThrow(
          UnauthorizedFailure(
            message: 'Inbjudan gäller ett annat konto.',
            code: 'INVITATION_EMAIL_MISMATCH',
          ),
        );

        await expectLater(
          controller.continueInvitation(token: 'INV123'),
          throwsA(isA<UnauthorizedFailure>()),
        );
        expect(controller.state.entryState, same(before.entryState));
        expect(controller.state.sessionUserId, before.sessionUserId);
        expect(controller.state.sessionGeneration, before.sessionGeneration);
        expect(controller.state.hasStoredToken, isTrue);
        verifyNever(() => repo.logout());
      },
    );

    test(
      'invitation continuation refreshes backend entry without generic login',
      () async {
        var entryReads = 0;
        controller.dispose();
        controller = AuthController(
          repo,
          observer,
          loadEntryState: () async {
            entryReads += 1;
            return entryState;
          },
        );
        when(
          () => repo.continueInvitation(
            token: 'INV123',
            shouldAcceptSession: any(named: 'shouldAcceptSession'),
          ),
        ).thenAnswer((_) async {});
        await controller.continueInvitation(token: 'INV123');
        expect(entryReads, 1);
        expect(controller.state.entryState, same(entryState));
        verifyNever(
          () => repo.login(
            email: any(named: 'email'),
            password: any(named: 'password'),
          ),
        );
      },
    );

    test(
      'refreshProfileProjection updates profile only and preserves entry state',
      () {
        final updatedProfile = profile.copyWith(
          displayName: 'Updated User',
          photoUrl: '/api/runtime-media/avatar/media-1',
          avatarMediaId: 'media-1',
        );
        controller.state = AuthState(
          profile: profile,
          entryState: entryState,
          hasStoredToken: true,
          isLoading: true,
          error: 'old error',
        );

        controller.refreshProfileProjection(updatedProfile);

        expect(controller.state.profile, equals(updatedProfile));
        expect(controller.state.entryState, equals(entryState));
        expect(controller.state.isLoading, isTrue);
        expect(controller.state.hasStoredToken, isTrue);
        expect(controller.state.error, isNull);
      },
    );

    test('loadSession clears auth state when no token exists', () async {
      when(() => repo.currentToken()).thenAnswer((_) async => null);

      await controller.loadSession();

      expect(controller.state, const AuthState());
      expect(gate.allowed, isFalse);
      verifyNever(() => repo.getCurrentProfile());
      verifyNever(() => repo.logout());
    });

    test(
      'sessionExpired applies the backend-authorized reauthentication state',
      () async {
        controller.state = AuthState(
          profile: profile,
          hasStoredToken: true,
          isLoading: false,
        );
        gate.allow();

        observer.emit(AuthHttpEvent.sessionExpired);
        await Future<void>.delayed(Duration.zero);

        expect(
          controller.state.recoveryStatus,
          AuthRecoveryStatus.reauthenticationRequired,
        );
        expect(gate.allowed, isFalse);
        verifyNever(() => repo.logout());
      },
    );

    test(
      'clearAfterAccountDeletion clears local auth through dedicated path',
      () async {
        when(() => repo.logout()).thenAnswer((_) async {});
        controller.state = AuthState(
          profile: profile,
          entryState: entryState,
          hasStoredToken: true,
        );
        gate.allow();

        await controller.clearAfterAccountDeletion();

        expect(controller.state, const AuthState());
        expect(gate.allowed, isFalse);
        verify(() => repo.logout()).called(1);
      },
    );

    test('completeWelcome replaces state with the refreshed profile', () async {
      controller.dispose();
      controller = AuthController(
        repo,
        observer,
        loadEntryState: () async => entryState,
      );
      when(() => repo.completeWelcome()).thenAnswer((_) async {});
      when(() => repo.getCurrentProfile()).thenAnswer((_) async => profile);

      await controller.completeWelcome();
      await Future<void>.delayed(Duration.zero);

      expect(controller.state.profile, equals(profile));
      expect(controller.state.entryState, equals(entryState));
      expect(controller.state.hasStoredToken, isTrue);
      expect(controller.state.isLoading, isFalse);
      expect(gate.allowed, isFalse);
      verify(() => repo.completeWelcome()).called(1);
      verify(() => repo.getCurrentProfile()).called(1);
    });

    test(
      'createProfile stores onboarding-created profile and entry state',
      () async {
        final createdProfile = profile.copyWith(
          displayName: 'Aveli User',
          bio: 'Kort bio',
        );
        final welcomeUsers = <String>[];
        controller.dispose();
        controller = AuthController(
          repo,
          observer,
          loadEntryState: () async => entryState,
          requestWelcome: welcomeUsers.add,
        );
        when(
          () => repo.createProfile(displayName: 'Aveli User', bio: 'Kort bio'),
        ).thenAnswer((_) async => createdProfile);

        await controller.createProfile(
          displayName: 'Aveli User',
          bio: 'Kort bio',
        );

        expect(welcomeUsers, [createdProfile.id]);
        verifyNever(() => repo.completeWelcome());
        expect(controller.state.profile, equals(createdProfile));
        expect(controller.state.entryState, equals(entryState));
        expect(controller.state.hasStoredToken, isTrue);
        expect(controller.state.isLoading, isFalse);
        expect(gate.allowed, isFalse);
        verify(
          () => repo.createProfile(displayName: 'Aveli User', bio: 'Kort bio'),
        ).called(1);
        verifyNever(() => repo.getCurrentProfile());
      },
    );

    test('legacy saved profiles complete then re-read payment gates', () async {
      const pending = EntryState(
        canEnterApp: false,
        onboardingState: EntryOnboardingState.welcomePending,
        onboardingCompleted: false,
        membershipActive: false,
        needsOnboarding: true,
        needsPayment: true,
        role: 'learner',
      );
      const after = EntryState(
        canEnterApp: false,
        onboardingState: EntryOnboardingState.completed,
        onboardingCompleted: true,
        membershipActive: false,
        needsOnboarding: false,
        needsPayment: true,
        role: 'learner',
      );
      var reads = 0;
      controller.dispose();
      controller = AuthController(
        repo,
        observer,
        loadEntryState: () async => ++reads == 1 ? pending : after,
      );
      when(() => repo.currentToken()).thenAnswer((_) async => 'token');
      when(() => repo.completeWelcome()).thenAnswer((_) async {});
      when(() => repo.getCurrentProfile()).thenAnswer((_) async => profile);
      await controller.loadSession();
      expect(controller.state.entryState?.onboardingCompleted, isTrue);
      expect(controller.state.entryState?.needsPayment, isTrue);
      expect(controller.state.entryState?.canEnterApp, isFalse);
      expect(reads, 2);
      verify(() => repo.completeWelcome()).called(1);
    });

    test(
      'createProfile redeems referral code before loading entry state',
      () async {
        final createdProfile = profile.copyWith(displayName: 'Aveli User');
        var entryStateLoads = 0;
        controller.dispose();
        controller = AuthController(
          repo,
          observer,
          loadEntryState: () async {
            entryStateLoads += 1;
            return entryState;
          },
        );
        when(
          () => repo.createProfile(displayName: 'Aveli User', bio: null),
        ).thenAnswer((_) async => createdProfile);
        when(
          () => repo.redeemReferral(code: 'REF123'),
        ).thenAnswer((_) async {});

        await controller.createProfile(
          displayName: 'Aveli User',
          referralCode: ' REF123 ',
        );

        expect(controller.state.profile, equals(createdProfile));
        expect(controller.state.entryState, equals(entryState));
        expect(entryStateLoads, 1);
        verify(
          () => repo.createProfile(displayName: 'Aveli User', bio: null),
        ).called(1);
        verify(() => repo.redeemReferral(code: 'REF123')).called(1);
      },
    );

    test(
      'createProfile does not redeem invitation codes outside activation flow',
      () async {
        final createdProfile = profile.copyWith(displayName: 'Aveli User');
        var entryStateLoads = 0;
        controller.dispose();
        controller = AuthController(
          repo,
          observer,
          loadEntryState: () async {
            entryStateLoads += 1;
            return entryState;
          },
        );
        when(
          () => repo.createProfile(displayName: 'Aveli User', bio: null),
        ).thenAnswer((_) async => createdProfile);
        when(
          () => repo.redeemInvitation(code: 'INV123'),
        ).thenAnswer((_) async {});
        when(
          () => repo.redeemReferral(code: 'REF123'),
        ).thenAnswer((_) async {});

        await controller.createProfile(
          displayName: 'Aveli User',
          referralCode: ' REF123 ',
          invitationCode: ' INV123 ',
        );

        expect(controller.state.profile, equals(createdProfile));
        expect(controller.state.entryState, equals(entryState));
        expect(entryStateLoads, 1);
        verify(
          () => repo.createProfile(displayName: 'Aveli User', bio: null),
        ).called(1);
        verifyNever(() => repo.redeemInvitation(code: any(named: 'code')));
        verify(() => repo.redeemReferral(code: 'REF123')).called(1);
      },
    );

    test(
      'login does not redeem invitation codes outside activation flow',
      () async {
        final calls = <String>[];
        controller.dispose();
        controller = AuthController(
          repo,
          observer,
          loadEntryState: () async {
            calls.add('entry');
            return entryState;
          },
        );
        when(
          () => repo.login(email: 'demo-b4c9a28@example.invalid', password: 'secret'),
        ).thenAnswer((_) async {
          calls.add('login');
        });
        when(() => repo.redeemInvitation(code: 'INV123')).thenAnswer((_) async {
          calls.add('invitation');
        });
        when(() => repo.getCurrentProfile()).thenAnswer((_) async => profile);

        await controller.login(
          'demo-b4c9a28@example.invalid',
          'secret',
          invitationCode: ' INV123 ',
        );
        await Future<void>.delayed(Duration.zero);

        expect(calls, ['login', 'entry']);
        expect(controller.state.entryState, equals(entryState));
        verifyNever(() => repo.redeemInvitation(code: any(named: 'code')));
      },
    );

    test(
      'register does not redeem invitation codes outside activation flow',
      () async {
        final calls = <String>[];
        controller.dispose();
        controller = AuthController(
          repo,
          observer,
          loadEntryState: () async {
            calls.add('entry');
            return entryState;
          },
        );
        when(
          () => repo.register(email: 'demo-b4c9a28@example.invalid', password: 'secret'),
        ).thenAnswer((_) async {
          calls.add('register');
        });
        when(() => repo.redeemInvitation(code: 'INV123')).thenAnswer((_) async {
          calls.add('invitation');
        });
        when(() => repo.getCurrentProfile()).thenAnswer((_) async => profile);

        await controller.register(
          'demo-b4c9a28@example.invalid',
          'secret',
          invitationCode: ' INV123 ',
        );
        await Future<void>.delayed(Duration.zero);

        expect(calls, ['register', 'entry']);
        expect(controller.state.entryState, equals(entryState));
        verifyNever(() => repo.redeemInvitation(code: any(named: 'code')));
      },
    );

    test(
      'delayed profile hydration cannot overwrite a newer teacher session',
      () async {
        final profileA = profile.copyWith(
          id: 'teacher-a',
          email: 'demo-a8e6edd@example.invalid',
          displayName: 'Teacher A',
        );
        final profileB = profile.copyWith(
          id: 'teacher-b',
          email: 'demo-c241474@example.invalid',
          displayName: 'Teacher B',
        );
        final teacherAProfile = Completer<Profile>();
        var tokenReads = 0;
        var profileReads = 0;
        controller.dispose();
        controller = AuthController(
          repo,
          observer,
          loadEntryState: () async => entryState,
        );
        when(
          () => repo.login(
            email: any(named: 'email'),
            password: 'secret',
          ),
        ).thenAnswer((_) async {});
        when(() => repo.logout()).thenAnswer((_) async {});
        when(() => repo.currentToken()).thenAnswer((_) async {
          tokenReads += 1;
          return tokenReads == 1
              ? _jwtForSubject('teacher-a')
              : _jwtForSubject('teacher-b');
        });
        when(() => repo.getCurrentProfile()).thenAnswer((_) {
          profileReads += 1;
          return profileReads == 1
              ? teacherAProfile.future
              : Future<Profile>.value(profileB);
        });

        await controller.login('demo-a8e6edd@example.invalid', 'secret');
        expect(controller.state.sessionScope.cacheKey, 'teacher-a#1');
        expect(controller.state.profile, isNull);

        await controller.logout();
        await controller.login('demo-c241474@example.invalid', 'secret');
        await Future<void>.delayed(Duration.zero);

        expect(controller.state.sessionScope.cacheKey, 'teacher-b#2');
        expect(controller.state.profile?.id, 'teacher-b');

        teacherAProfile.complete(profileA);
        await Future<void>.delayed(Duration.zero);

        expect(controller.state.sessionScope.cacheKey, 'teacher-b#2');
        expect(controller.state.profile?.id, 'teacher-b');
      },
    );

    test(
      'completeWelcome does not grant entry without active membership',
      () async {
        const paymentNeededEntryState = EntryState(
          canEnterApp: false,
          onboardingState: 'completed',
          onboardingCompleted: true,
          membershipActive: false,
          needsOnboarding: false,
          needsPayment: true,
          role: 'learner',
        );
        controller.dispose();
        controller = AuthController(
          repo,
          observer,
          loadEntryState: () async => paymentNeededEntryState,
        );
        when(() => repo.completeWelcome()).thenAnswer((_) async {});
        when(() => repo.getCurrentProfile()).thenAnswer((_) async => profile);

        await controller.completeWelcome();
        await Future<void>.delayed(Duration.zero);

        expect(controller.state.profile, equals(profile));
        expect(controller.state.entryState, equals(paymentNeededEntryState));
        expect(controller.state.canEnterApp, isFalse);
        expect(controller.state.isAuthenticated, isFalse);
        expect(gate.allowed, isFalse);
        verify(() => repo.completeWelcome()).called(1);
        verify(() => repo.getCurrentProfile()).called(1);
      },
    );
  });
}

String _jwtForSubject(String subject) {
  String encode(Map<String, Object?> value) {
    return base64Url.encode(utf8.encode(jsonEncode(value))).replaceAll('=', '');
  }

  return '${encode({'alg': 'none', 'typ': 'JWT'})}.${encode({'sub': subject})}.';
}
