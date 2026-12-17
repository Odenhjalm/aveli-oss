import 'dart:async';

import 'package:flutter/foundation.dart' show debugPrint, kDebugMode;
import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import 'package:aveli/core/bootstrap/boot_log.dart';

class TokenStorage {
  const TokenStorage({FlutterSecureStorage? storage})
    : _storage = storage ?? const FlutterSecureStorage();

  final FlutterSecureStorage _storage;
  static const String _accessTokenKey = 'auth_access_token';
  static const String _refreshTokenKey = 'auth_refresh_token';
  static Completer<void>? _mutationBarrier;
  static int _sessionMutationRevision = 0;

  static Future<void> _serializeMutation(
    Future<void> Function() mutation, {
    bool Function()? shouldAcceptSession,
    int? expectedSessionRevision,
  }) {
    final conditional =
        shouldAcceptSession != null || expectedSessionRevision != null;
    if (!conditional) _sessionMutationRevision += 1;
    final predecessor = _mutationBarrier;
    final barrier = Completer<void>();
    _mutationBarrier = barrier;
    Future<void> execute() async {
      try {
        if (predecessor != null) await predecessor.future;
        if (!conditional) {
          await mutation();
          return;
        }
        if ((expectedSessionRevision != null &&
                expectedSessionRevision != _sessionMutationRevision) ||
            (shouldAcceptSession != null && !shouldAcceptSession())) {
          throw StateError('Session mutation no longer current');
        }
        final committedRevision = _sessionMutationRevision;
        await mutation();
        if (_sessionMutationRevision != committedRevision ||
            (shouldAcceptSession != null && !shouldAcceptSession())) {
          throw StateError('Session mutation no longer current');
        }
        _sessionMutationRevision += 1;
      } finally {
        if (identical(_mutationBarrier, barrier)) _mutationBarrier = null;
        barrier.complete();
      }
    }

    return execute();
  }

  Future<void> saveTokens({
    required String accessToken,
    required String refreshToken,
    bool Function()? shouldAcceptSession,
    int? expectedSessionRevision,
  }) => _serializeMutation(
    () => _writeTokenPair(accessToken: accessToken, refreshToken: refreshToken),
    shouldAcceptSession: shouldAcceptSession,
    expectedSessionRevision: expectedSessionRevision,
  );

  Future<void> _writeTokenPair({
    required String accessToken,
    required String refreshToken,
  }) async {
    await _storage.write(key: _accessTokenKey, value: accessToken);
    await _storage.write(key: _refreshTokenKey, value: refreshToken);
  }

  Future<void> updateAccessToken(String accessToken) => _serializeMutation(
    () => _storage.write(key: _accessTokenKey, value: accessToken),
  );

  Future<String?> readAccessToken() async {
    BootLog.event(
      'boot.token_read_start',
      {'token_kind': 'access'},
      phase: BootPhase.securityBootstrap,
      owner: 'token_storage',
      outcome: 'start',
    );
    final token = await _storage.read(key: _accessTokenKey);
    BootLog.event(
      'boot.token_read_complete',
      {
        'token_kind': 'access',
        'token_present': token != null && token.isNotEmpty,
        'length_bucket': _tokenLengthBucket(token),
      },
      phase: BootPhase.securityBootstrap,
      owner: 'token_storage',
      outcome: 'complete',
    );
    _logTokenRead(
      'access',
      present: token != null && token.isNotEmpty,
      lengthBucket: _tokenLengthBucket(token),
    );
    return token;
  }

  Future<String?> readRefreshToken() async {
    BootLog.event(
      'boot.token_read_start',
      {'token_kind': 'refresh'},
      phase: BootPhase.securityBootstrap,
      owner: 'token_storage',
      outcome: 'start',
    );
    final token = await _storage.read(key: _refreshTokenKey);
    BootLog.event(
      'boot.token_read_complete',
      {
        'token_kind': 'refresh',
        'token_present': token != null && token.isNotEmpty,
      },
      phase: BootPhase.securityBootstrap,
      owner: 'token_storage',
      outcome: 'complete',
    );
    _logTokenRead('refresh', present: token != null && token.isNotEmpty);
    return token;
  }

  Future<void> clear({int? expectedSessionRevision}) =>
      _serializeMutation(() async {
        await _storage.delete(key: _accessTokenKey);
        await _storage.delete(key: _refreshTokenKey);
      }, expectedSessionRevision: expectedSessionRevision);

  static String _tokenLengthBucket(String? token) {
    if (token == null || token.isEmpty) return 'none';
    final jwtLike = token.split('.').length == 3 && token.length >= 80;
    return jwtLike ? 'jwt_like' : 'short';
  }

  static void _logTokenRead(
    String kind, {
    required bool present,
    String? lengthBucket,
  }) {
    if (!kDebugMode) return;
    final bucket = lengthBucket == null ? '' : ' length_bucket=$lengthBucket';
    debugPrint(
      '[AveliEditorLifecycle] event=share_link_auth.token_storage_read '
      'token_kind=$kind token_present=$present$bucket',
    );
  }
}

extension SessionTokenMutationRevision on TokenStorage {
  int get sessionMutationRevision => TokenStorage._sessionMutationRevision;
}
