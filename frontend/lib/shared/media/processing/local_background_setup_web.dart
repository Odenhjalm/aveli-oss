import 'dart:js_interop';
import 'dart:js_interop_unsafe';

import 'package:flutter/foundation.dart';

import 'local_background_setup_types.dart';

LocalBackgroundSetup createLocalBackgroundSetup() =>
    const _WebLocalBackgroundSetup();

class _WebLocalBackgroundSetup implements LocalBackgroundSetup {
  const _WebLocalBackgroundSetup();

  JSObject? get _bridge {
    if (!kIsWeb) return null;
    final candidate = globalContext.getProperty<JSAny?>(
      'AveliLiveKitBackgroundBlur'.toJS,
    );
    if (candidate == null || !candidate.typeofEquals('object')) return null;
    final bridge = candidate as JSObject;
    for (final method in ['openLocalSetup', 'localSetupStatus']) {
      final function = bridge.getProperty<JSAny?>(method.toJS);
      if (function == null || !function.typeofEquals('function')) return null;
    }
    return bridge;
  }

  @override
  LocalBackgroundSetupStatus get status {
    try {
      final result = _bridge
          ?.callMethod<JSAny?>('localSetupStatus'.toJS)
          ?.dartify();
      if (result is! Map) return const LocalBackgroundSetupStatus();
      return LocalBackgroundSetupStatus(
        supported:
            defaultTargetPlatform == TargetPlatform.macOS &&
            result['supported'] == true,
        prepared: result['prepared'] == true,
        selected: result['selected'] == true,
        busy: result['busy'] == true,
        device: result['device'] is String ? result['device'] as String : null,
        reasonCode: result['reasonCode'] is String
            ? result['reasonCode'] as String
            : null,
      );
    } catch (_) {
      return const LocalBackgroundSetupStatus();
    }
  }

  @override
  Future<void> open() async {
    final bridge = _bridge;
    if (bridge == null || defaultTargetPlatform != TargetPlatform.macOS) {
      throw const LocalBackgroundSetupException('local_setup_unsupported');
    }
    try {
      await bridge.callMethod<JSPromise<JSAny?>>('openLocalSetup'.toJS).toDart;
    } catch (error) {
      final description = error.toString();
      for (final reason in [
        'local_setup_busy',
        'local_setup_unsupported',
        'local_setup_trial_active',
        'local_setup_timeout',
      ]) {
        if (description.contains(reason)) {
          throw LocalBackgroundSetupException(reason);
        }
      }
      throw const LocalBackgroundSetupException('local_setup_failed');
    }
  }
}
