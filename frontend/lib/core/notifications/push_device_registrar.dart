import 'dart:async';

import 'package:firebase_messaging/firebase_messaging.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/core/bootstrap/boot_log.dart';
import 'package:aveli/core/bootstrap/firebase_bootstrap.dart';
import 'package:aveli/features/community/application/community_providers.dart';
import 'package:aveli/features/community/data/notifications_repository.dart';

class PushDeviceRegistrar {
  PushDeviceRegistrar(this._notifications, this._firebaseBootstrap);

  final NotificationsRepository _notifications;
  final FirebaseBootstrapState _firebaseBootstrap;
  StreamSubscription<String>? _tokenRefreshSubscription;
  bool _started = false;

  Future<void> registerCurrentDevice() async {
    if (_started) return;
    _started = true;
    final startedAt = DateTime.now();
    BootLog.event(
      'boot.push_registration_start',
      {
        'firebase_ready': _firebaseBootstrap.isReady,
        'deferred_after_home_ready': true,
        'status': 'started',
        'outcome': 'start',
      },
      phase: BootPhase.deferredServices,
      owner: 'push_device_registrar',
      outcome: 'start',
    );

    if (!_firebaseBootstrap.isReady) {
      _started = false;
      _logComplete(
        startedAt,
        outcome: 'skipped',
        data: const <String, Object?>{'reason': 'firebase_not_ready'},
      );
      return;
    }

    final token = await _resolveToken();
    var tokenRegistered = false;
    if (token != null && token.isNotEmpty) {
      tokenRegistered = await _registerToken(token);
    }

    try {
      _tokenRefreshSubscription ??= FirebaseMessaging.instance.onTokenRefresh
          .listen((nextToken) {
            unawaited(_registerToken(nextToken));
          });
    } catch (_) {
      _logComplete(
        startedAt,
        outcome: 'complete',
        data: <String, Object?>{
          'registration_status': tokenRegistered
              ? 'registered'
              : token == null || token.isEmpty
              ? 'no_token'
              : 'not_registered',
          'token_present': token != null && token.isNotEmpty,
          'token_registered': tokenRegistered,
          'token_refresh_listener_attached': false,
        },
      );
      return;
    }
    _logComplete(
      startedAt,
      outcome: 'complete',
      data: <String, Object?>{
        'registration_status': tokenRegistered
            ? 'registered'
            : token == null || token.isEmpty
            ? 'no_token'
            : 'not_registered',
        'token_present': token != null && token.isNotEmpty,
        'token_registered': tokenRegistered,
        'token_refresh_listener_attached': true,
      },
    );
  }

  Future<void> dispose() async {
    await _tokenRefreshSubscription?.cancel();
    _tokenRefreshSubscription = null;
    _started = false;
  }

  Future<String?> _resolveToken() async {
    try {
      final messaging = FirebaseMessaging.instance;
      await messaging.requestPermission(provisional: true);
      return await messaging.getToken();
    } catch (_) {
      return null;
    }
  }

  Future<bool> _registerToken(String token) async {
    try {
      await _notifications.registerDevice(
        pushToken: token,
        platform: _platformName(),
      );
      return true;
    } catch (_) {
      return false;
    }
  }

  void _logComplete(
    DateTime startedAt, {
    required String outcome,
    required Map<String, Object?> data,
  }) {
    BootLog.event(
      'boot.push_registration_complete',
      {
        ...data,
        'status': outcome,
        'outcome': outcome,
        'elapsed_ms': DateTime.now().difference(startedAt).inMilliseconds,
      },
      phase: BootPhase.deferredServices,
      owner: 'push_device_registrar',
      outcome: outcome,
    );
  }

  String _platformName() {
    if (kIsWeb) return 'web';
    return switch (defaultTargetPlatform) {
      TargetPlatform.android => 'android',
      TargetPlatform.iOS => 'ios',
      TargetPlatform.macOS => 'macos',
      TargetPlatform.windows => 'windows',
      TargetPlatform.linux => 'linux',
      TargetPlatform.fuchsia => 'fuchsia',
    };
  }
}

final pushDeviceRegistrarProvider = Provider<PushDeviceRegistrar>((ref) {
  final registrar = PushDeviceRegistrar(
    ref.watch(notificationsRepositoryProvider),
    ref.watch(firebaseBootstrapStateProvider),
  );
  ref.onDispose(() {
    unawaited(registrar.dispose());
  });
  return registrar;
});
