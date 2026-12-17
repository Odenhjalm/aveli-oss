import 'dart:async';
import 'dart:convert';

import 'package:dio/dio.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/domain/models/entry_state.dart';

class _MemoryTokens extends TokenStorage {
  _MemoryTokens() : this._(_MemorySecureStorage());
  _MemoryTokens._(this.memory) : super(storage: memory);
  final _MemorySecureStorage memory;

  String? get access => memory.values[_accessKey];
  set access(String? value) {
    if (value == null) {
      memory.values.remove(_accessKey);
    } else {
      memory.values[_accessKey] = value;
    }
  }

  String? get refresh => memory.values[_refreshKey];
}

const _accessKey = 'auth_access_token';
const _refreshKey = 'auth_refresh_token';

class _StorageBarrier {
  final entered = Completer<void>();
  final released = Completer<void>();
}

class _MemorySecureStorage extends FlutterSecureStorage {
  final values = <String, String>{};
  final mutations = <String>[];
  _StorageBarrier? nextWriteBarrier;
  _StorageBarrier? nextDeleteBarrier;

  @override
  Future<String?> read({
    required String key,
    IOSOptions? iOptions,
    AndroidOptions? aOptions,
    LinuxOptions? lOptions,
    WebOptions? webOptions,
    WindowsOptions? wOptions,
    MacOsOptions? mOptions,
  }) async => values[key];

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
    final barrier = nextWriteBarrier;
    nextWriteBarrier = null;
    if (barrier != null) {
      barrier.entered.complete();
      await barrier.released.future;
    }
    mutations.add('write:$key');
    if (value == null) {
      values.remove(key);
    } else {
      values[key] = value;
    }
  }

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
    final barrier = nextDeleteBarrier;
    nextDeleteBarrier = null;
    if (barrier != null) {
      barrier.entered.complete();
      await barrier.released.future;
    }
    mutations.add('delete:$key');
    values.remove(key);
  }
}

class _Adapter implements HttpClientAdapter {
  _Adapter(this.respond);
  final FutureOr<Map<String, dynamic>> Function(RequestOptions) respond;
  @override
  void close({bool force = false}) {}
  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<List<int>>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    return ResponseBody.fromString(
      jsonEncode(await respond(options)),
      200,
      headers: {
        Headers.contentTypeHeader: ['application/json'],
      },
    );
  }
}

Map<String, dynamic> _recoveryResponse({required bool clearsSession}) => {
  'recovery_version': AuthSessionRecoveryDecision.version,
  'outcome': clearsSession ? 'reauthentication_required' : 'session_refreshed',
  'authentication_state': clearsSession
      ? 'reauthentication_required'
      : 'authenticated',
  'retry_permitted': false,
  'reauthentication_required': clearsSession,
  'next_action': clearsSession ? 'reauthenticate' : 'read_entry_state',
  'error_code': clearsSession ? 'unauthenticated' : null,
  'clear_local_session': clearsSession,
  'reread_entry_state': !clearsSession,
  if (!clearsSession) ...{
    'access_token': 'refreshed-session-fixture',
    'refresh_token': 'refreshed-refresh-fixture',
    'token_type': 'bearer',
  },
};

void main() {
  late _MemoryTokens tokens;
  late ApiClient client;
  late AuthRepository repo;
  setUp(() {
    tokens = _MemoryTokens();
    client = ApiClient(baseUrl: 'http://localhost', tokenStorage: tokens);
    repo = AuthRepository(client, tokens);
  });

  for (final widgetZone in [1, 2]) {
    testWidgets('token writes and logout complete in widget zone $widgetZone', (
      tester,
    ) async {
      await tokens.saveTokens(
        accessToken: 'widget-session-fixture',
        refreshToken: 'widget-refresh-fixture',
      );
      expect(await tokens.readAccessToken(), 'widget-session-fixture');
      expect(await tokens.readRefreshToken(), 'widget-refresh-fixture');
      await tokens.clear();
      expect(await tokens.readAccessToken(), isNull);
      expect(await tokens.readRefreshToken(), isNull);
    });
  }

  for (final action in ['activate', 'continue', 'accept']) {
    test('logout while $action waits cannot restore its session', () async {
      final requestStarted = Completer<void>();
      final response = Completer<Map<String, dynamic>>();
      var entryStateReads = 0;
      client.raw.httpClientAdapter = _Adapter((request) {
        requestStarted.complete();
        return response.future;
      });
      final observer = AuthHttpObserver();
      final controller = AuthController(
        repo,
        observer,
        loadEntryState: () async {
          entryStateReads += 1;
          return const EntryState(
            canEnterApp: true,
            onboardingState: 'completed',
            onboardingCompleted: true,
            membershipActive: true,
            needsOnboarding: false,
            needsPayment: false,
            role: 'learner',
          );
        },
      );
      addTearDown(controller.dispose);
      addTearDown(observer.dispose);
      final activation = switch (action) {
        'activate' => controller.activateInvitation(
          token: 'INV123',
          password: 'password-fixture',
        ),
        'continue' => controller.continueInvitation(token: 'INV123'),
        _ => controller.acceptPendingInvitation(invitationId: 'invitation-id'),
      };
      final rejected = expectLater(activation, throwsStateError);
      await requestStarted.future;
      await controller.logout();
      response.complete({
        'access_token': 'late-session-fixture',
        'refresh_token': 'late-refresh-fixture',
      });
      await rejected;
      expect(tokens.access, isNull);
      expect(tokens.refresh, isNull);
      expect(controller.state.hasStoredToken, isFalse);
      expect(controller.state.entryState, isNull);
      expect(entryStateReads, 0);
    });

    test('logout during $action storage write leaves no session', () async {
      final barrier = _StorageBarrier();
      tokens.memory.nextWriteBarrier = barrier;
      var entryStateReads = 0;
      client.raw.httpClientAdapter = _Adapter(
        (_) => {
          'access_token': 'accepted-session-fixture',
          'refresh_token': 'accepted-refresh-fixture',
        },
      );
      final observer = AuthHttpObserver();
      final controller = AuthController(
        repo,
        observer,
        loadEntryState: () async {
          entryStateReads += 1;
          throw StateError('A superseded activation must not read entry state');
        },
      );
      addTearDown(controller.dispose);
      addTearDown(observer.dispose);
      final activation = switch (action) {
        'activate' => controller.activateInvitation(
          token: 'INV123',
          password: 'password-fixture',
        ),
        'continue' => controller.continueInvitation(token: 'INV123'),
        _ => controller.acceptPendingInvitation(invitationId: 'invitation-id'),
      };
      final rejected = expectLater(activation, throwsStateError);
      await barrier.entered.future;
      final logout = controller.logout();
      await Future<void>.delayed(Duration.zero);
      expect(tokens.memory.mutations, isEmpty);
      barrier.released.complete();
      await Future.wait([rejected, logout]);
      expect(tokens.access, isNull);
      expect(tokens.refresh, isNull);
      expect(controller.state.hasStoredToken, isFalse);
      expect(entryStateReads, 0);
      expect(tokens.memory.mutations, [
        'write:$_accessKey',
        'write:$_refreshKey',
        'delete:$_accessKey',
        'delete:$_refreshKey',
      ]);
    });
  }

  test('queued invitation rechecks ownership before writing', () async {
    final barrier = _StorageBarrier();
    tokens.memory.nextWriteBarrier = barrier;
    final earlier = tokens.saveTokens(
      accessToken: 'earlier-session-fixture',
      refreshToken: 'earlier-refresh-fixture',
    );
    await barrier.entered.future;
    var current = true;
    final queued = tokens.saveTokens(
      accessToken: 'stale-session-fixture',
      refreshToken: 'stale-refresh-fixture',
      shouldAcceptSession: () => current,
    );
    final rejected = expectLater(queued, throwsStateError);
    current = false;
    final logout = tokens.clear();
    barrier.released.complete();
    await Future.wait([earlier, rejected, logout]);
    expect(tokens.access, isNull);
    expect(tokens.refresh, isNull);
    expect(
      tokens.memory.mutations.where((event) => event.startsWith('write')),
      ['write:$_accessKey', 'write:$_refreshKey'],
    );
  });

  test('older logout cannot clear a newer valid session', () async {
    final barrier = _StorageBarrier();
    tokens.memory.nextWriteBarrier = barrier;
    var current = true;
    final earlier = tokens.saveTokens(
      accessToken: 'earlier-session-fixture',
      refreshToken: 'earlier-refresh-fixture',
      shouldAcceptSession: () => current,
    );
    final rejected = expectLater(earlier, throwsStateError);
    await barrier.entered.future;
    current = false;
    final logout = tokens.clear();
    final later = tokens.saveTokens(
      accessToken: 'new-session-fixture',
      refreshToken: 'new-refresh-fixture',
      shouldAcceptSession: () => true,
    );
    barrier.released.complete();
    await Future.wait([rejected, logout, later]);
    expect(tokens.access, 'new-session-fixture');
    expect(tokens.refresh, 'new-refresh-fixture');
  });

  test(
    'access refresh ordered before logout cannot restore cleared access',
    () async {
      final barrier = _StorageBarrier();
      tokens.memory.nextWriteBarrier = barrier;
      final refreshed = tokens.updateAccessToken('refreshed-session-fixture');
      await barrier.entered.future;
      final logout = tokens.clear();
      barrier.released.complete();
      await Future.wait([refreshed, logout]);
      expect(tokens.access, isNull);
      expect(tokens.refresh, isNull);
    },
  );

  for (final clearsSession in [false, true]) {
    final outcome = clearsSession ? 'clear' : 'refresh';
    for (final startsNewSession in [false, true]) {
      final successor = startsNewSession ? 'new login' : 'logout';
      test('late recovery $outcome cannot replace $successor', () async {
        await tokens.saveTokens(
          accessToken: 'original-session-fixture',
          refreshToken: 'original-refresh-fixture',
        );
        final requested = Completer<void>();
        final response = Completer<Map<String, dynamic>>();
        client.raw.httpClientAdapter = _Adapter((_) {
          requested.complete();
          return response.future;
        });
        final recovery = client.recoverSession();
        final rejected = expectLater(recovery, throwsStateError);
        await requested.future;
        await tokens.clear();
        if (startsNewSession) {
          await tokens.saveTokens(
            accessToken: 'new-session-fixture',
            refreshToken: 'new-refresh-fixture',
          );
        }
        response.complete(_recoveryResponse(clearsSession: clearsSession));
        await rejected;
        expect(tokens.access, startsNewSession ? 'new-session-fixture' : null);
        expect(tokens.refresh, startsNewSession ? 'new-refresh-fixture' : null);
      });

      test('queued recovery $outcome rechecks before $successor', () async {
        await tokens.saveTokens(
          accessToken: 'original-session-fixture',
          refreshToken: 'original-refresh-fixture',
        );
        final barrier = _StorageBarrier();
        tokens.memory.nextWriteBarrier = barrier;
        final preceding = tokens.saveTokens(
          accessToken: 'preceding-session-fixture',
          refreshToken: 'preceding-refresh-fixture',
        );
        await barrier.entered.future;
        final responseDelivered = Completer<void>();
        client.raw.httpClientAdapter = _Adapter((_) {
          responseDelivered.complete();
          return _recoveryResponse(clearsSession: clearsSession);
        });
        final recovery = client.recoverSession();
        final rejected = expectLater(recovery, throwsStateError);
        await responseDelivered.future;
        await Future<void>.delayed(Duration.zero);
        final logout = tokens.clear();
        final newer = startsNewSession
            ? tokens.saveTokens(
                accessToken: 'new-session-fixture',
                refreshToken: 'new-refresh-fixture',
              )
            : Future<void>.value();
        barrier.released.complete();
        await Future.wait([preceding, rejected, logout, newer]);
        expect(tokens.access, startsNewSession ? 'new-session-fixture' : null);
        expect(tokens.refresh, startsNewSession ? 'new-refresh-fixture' : null);
      });
    }

    test(
      'recovery $outcome in storage cannot overwrite a later login',
      () async {
        await tokens.saveTokens(
          accessToken: 'original-session-fixture',
          refreshToken: 'original-refresh-fixture',
        );
        final barrier = _StorageBarrier();
        if (clearsSession) {
          tokens.memory.nextDeleteBarrier = barrier;
        } else {
          tokens.memory.nextWriteBarrier = barrier;
        }
        client.raw.httpClientAdapter = _Adapter(
          (_) => _recoveryResponse(clearsSession: clearsSession),
        );
        final recovery = client.recoverSession();
        final rejected = expectLater(recovery, throwsStateError);
        await barrier.entered.future;
        final logout = tokens.clear();
        final newer = tokens.saveTokens(
          accessToken: 'new-session-fixture',
          refreshToken: 'new-refresh-fixture',
        );
        barrier.released.complete();
        await Future.wait([rejected, logout, newer]);
        expect(tokens.access, 'new-session-fixture');
        expect(tokens.refresh, 'new-refresh-fixture');
      },
    );
  }

  test(
    'entry action is read with current identity and missing actions fail closed',
    () async {
      tokens.access = 'current-session-fixture';
      client.raw.httpClientAdapter = _Adapter((request) {
        expect(request.path, '/invitations/INV123/entry');
        expect(
          request.headers['Authorization'],
          'Bearer current-session-fixture',
        );
        return {'valid': true, 'next_action': 'continue'};
      });
      expect(
        (await repo.getInvitationEntryState('INV123')).nextAction,
        InvitationEntryAction.continueInvitation,
      );
      expect(
        InvitationEntryResponse.fromJson({'valid': true}).nextAction,
        InvitationEntryAction.unavailable,
      );
      expect(
        InvitationEntryResponse.fromJson({
          'next_action': 'unsupported',
        }).nextAction,
        InvitationEntryAction.unavailable,
      );
    },
  );

  test(
    'activation and continuation preserve distinct explicit request bodies',
    () async {
      final bodies = <dynamic>[];
      client.raw.httpClientAdapter = _Adapter((request) {
        expect(request.path, '/auth/invitations/activate');
        bodies.add(request.data);
        return {
          'access_token': 'accepted-session-fixture',
          'refresh_token': 'accepted-refresh-fixture',
        };
      });
      await repo.activateInvitation(
        token: 'INV123',
        password: 'password-fixture',
      );
      await repo.continueInvitation(token: 'INV123');
      expect(bodies, [
        {'token': 'INV123', 'password': 'password-fixture'},
        {'token': 'INV123'},
      ]);
      expect(tokens.access, 'accepted-session-fixture');
      expect(tokens.refresh, 'accepted-refresh-fixture');
    },
  );

  test('reset request binds invitation without granting a session', () async {
    client.raw.httpClientAdapter = _Adapter((request) {
      expect(request.path, '/auth/forgot-password');
      expect(request.data, {
        'email': 'demo-2d985f6@example.invalid',
        'invitation_token': 'INV123',
      });
      expect(request.extra['skipAuth'], isTrue);
      return {'status': 'ok'};
    });
    await repo.requestInvitationPasswordReset(
      email: 'demo-2d985f6@example.invalid',
      invitationToken: 'INV123',
    );
    expect(tokens.access, isNull);
  });

  test(
    'reset completion returns only the backend-bound local invitation',
    () async {
      client.raw.httpClientAdapter = _Adapter((request) {
        expect(request.data, {
          'token': 'reset-fixture',
          'new_password': 'password-fixture',
        });
        return {'status': 'ok', 'invitation_entry_path': '/invite/INV123'};
      });
      expect(
        await repo.resetPasswordWithContinuation(
          token: 'reset-fixture',
          newPassword: 'password-fixture',
        ),
        '/invite/INV123',
      );
      expect(tokens.access, isNull);
    },
  );

  for (final continuation in [
    'https://example.com/invite/INV123',
    '//example.com/invite/INV123',
    '/home',
    '/invite/INV123?redirect=/home',
    '/invite/INV123#fragment',
    '/invite/%2Fother',
  ]) {
    test(
      'rejects reset continuation outside canonical invite path: $continuation',
      () async {
        client.raw.httpClientAdapter = _Adapter(
          (_) => {'status': 'ok', 'invitation_entry_path': continuation},
        );
        await expectLater(
          repo.resetPasswordWithContinuation(
            token: 'reset-fixture',
            newPassword: 'password-fixture',
          ),
          throwsFormatException,
        );
      },
    );
  }

  test('ordinary password reset has no invitation continuation', () async {
    client.raw.httpClientAdapter = _Adapter((_) => {'status': 'ok'});
    expect(
      await repo.resetPasswordWithContinuation(
        token: 'reset-fixture',
        newPassword: 'password-fixture',
      ),
      isNull,
    );
  });

  test(
    'pending invitation discovery and acceptance use no raw invitation token',
    () async {
      tokens.access = 'current-session-fixture';
      client.raw.httpClientAdapter = _Adapter((request) {
        expect(
          request.headers['Authorization'],
          'Bearer current-session-fixture',
        );
        if (request.method == 'GET') {
          expect(request.path, '/auth/invitations/pending');
          return {
            'invitations': [
              {
                'invitation_id': 'invitation-id',
                'teacher_display_name': 'Teacher',
                'has_membership': true,
                'membership_duration': {'unit': 'days', 'value': 30},
                'courses': [
                  {'id': 'course-id', 'title': 'Introduktion'},
                ],
              },
            ],
          };
        }
        expect(request.path, '/auth/invitations/invitation-id/accept');
        expect(request.data, isNull);
        return {
          'access_token': 'accepted-session-fixture',
          'refresh_token': 'accepted-refresh-fixture',
        };
      });
      final invitations = await repo.getPendingInvitations();
      expect(invitations.single.courseTitles, ['Introduktion']);
      expect(tokens.access, 'current-session-fixture');
      await repo.acceptPendingInvitation(invitationId: invitations.single.id);
      expect(tokens.access, 'accepted-session-fixture');
    },
  );
}
