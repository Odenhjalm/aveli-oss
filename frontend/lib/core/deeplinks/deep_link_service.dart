import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter/services.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/release/learner_release_ui_policy.dart';
import 'package:aveli/core/routing/app_router.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/core/routing/auth_redirect.dart';
import 'package:aveli/features/paywall/application/checkout_flow.dart';

final deepLinkServiceProvider = Provider<DeepLinkService>((ref) {
  final service = DeepLinkService(ref);
  ref.onDispose(service.dispose);
  return service;
});

class DeepLinkService {
  DeepLinkService(this._ref);

  final Ref _ref;
  bool _initialized = false;
  static Uri? _pendingInitialUri;

  Future<void> init() async {
    if (_initialized) return;
    _initialized = true;
    if (kIsWeb) return;
    final initial = _pendingInitialUri;
    _pendingInitialUri = null;
    if (initial != null) {
      await handleUri(initial);
    }
  }

  Future<bool> handleUri(Uri uri) async {
    if (_isAuthCallbackUri(uri)) {
      await _handleAuthCallback(uri);
      return true;
    }
    if (!_isCheckoutUri(uri)) return false;
    if (_freeLearnerPolicyBlocksCheckout()) {
      _ref.read(appRouterProvider).go(RoutePath.home);
      return true;
    }
    if (!hasConsistentReceiptReferences(uri)) {
      _ref.read(appRouterProvider).go(RoutePath.home);
      return true;
    }
    final isSuccess = _isSuccessPath(uri);
    final isCancel = _isCancelPath(uri);

    final receipt = <String, String>{
      for (final key in [
        'purchase_order_id',
        'special_offer_order_id',
        'session_id',
      ])
        if (uri.queryParameters[key]?.isNotEmpty == true)
          key: uri.queryParameters[key]!,
    };
    if (receipt.containsKey('purchase_order_id') ||
        receipt.containsKey('special_offer_order_id')) {
      _ref
          .read(appRouterProvider)
          .go(
            Uri(
              path: isSuccess
                  ? RoutePath.checkoutSuccess
                  : RoutePath.checkoutCancel,
              queryParameters: receipt,
            ).toString(),
          );
      return true;
    }

    if (isSuccess) {
      await _handleCheckoutSuccess(uri);
      return true;
    } else if (isCancel) {
      await _handleCheckoutCancel();
      return true;
    }
    return false;
  }

  bool _isCheckoutUri(Uri uri) {
    final scheme = uri.scheme.toLowerCase();
    final host = uri.host.toLowerCase();
    final pathOk = _isSuccessPath(uri) || _isCancelPath(uri);
    if (!pathOk) return false;
    if (scheme == 'aveliapp') return _isAveliAppCheckoutHost(host);
    if (scheme == 'https') return _isAveliWebHost(host);
    if (scheme == 'http') return _isLocalhost(host);
    return false;
  }

  bool _freeLearnerPolicyBlocksCheckout() {
    try {
      final config = _ref.read(appConfigProvider);
      return LearnerReleaseUiPolicy.fromConfig(config).hideCheckout;
    } catch (_) {
      return false;
    }
  }

  bool _isAveliAppCheckoutHost(String host) {
    return host == 'checkout' ||
        host == 'success' ||
        host == 'cancel' ||
        host == 'checkout_success' ||
        host == 'checkout_cancel';
  }

  bool _isAveliWebHost(String host) {
    return host == 'studio.example.invalid' || host.endsWith('.studio.example.invalid');
  }

  bool _isLocalhost(String host) {
    return host == 'localhost' || host == '127.0.0.1';
  }

  bool _isAuthCallbackUri(Uri uri) {
    final isAppScheme =
        uri.scheme == 'aveliapp' &&
        (uri.host == 'auth-callback' || uri.path.contains('auth-callback'));
    final isAuthCallback =
        uri.path.toLowerCase().contains('auth/callback') ||
        uri.path.toLowerCase().contains('auth-callback');
    final isHttp = uri.scheme == 'http' || uri.scheme == 'https';
    return isAppScheme || (isHttp && isAuthCallback);
  }

  bool _isSuccessPath(Uri uri) {
    final host = uri.host.toLowerCase();
    final path = uri.path.toLowerCase();
    return host == 'success' ||
        host == 'checkout_success' ||
        path.contains('checkout/return') ||
        path.endsWith('/success') ||
        (host == 'checkout' && path.contains('return'));
  }

  bool _isCancelPath(Uri uri) {
    final host = uri.host.toLowerCase();
    final path = uri.path.toLowerCase();
    return host == 'cancel' ||
        host == 'checkout_cancel' ||
        path.contains('checkout/cancel') ||
        path.endsWith('/cancel') ||
        (host == 'checkout' && path.contains('cancel'));
  }

  Future<void> _handleCheckoutSuccess(Uri uri) async {
    final currentRedirect = _ref.read(checkoutRedirectStateProvider);
    final sessionId =
        _nonEmpty(uri.queryParameters['session_id']) ??
        currentRedirect.sessionId;
    if (sessionId == null || sessionId.isEmpty) {
      _handleMissingSession();
      return;
    }
    final orderId =
        _nonEmpty(uri.queryParameters['order_id']) ?? currentRedirect.orderId;
    _ref
        .read(checkoutRedirectStateProvider.notifier)
        .state = CheckoutRedirectState(
      status: CheckoutRedirectStatus.processing,
      sessionId: sessionId,
      orderId: orderId,
    );
    _goWithQuery(
      RoutePath.checkoutSuccess,
      sessionId: sessionId,
      orderId: orderId,
    );
  }

  Future<void> _handleCheckoutCancel() async {
    final currentRedirect = _ref.read(checkoutRedirectStateProvider);
    await _ref.read(authControllerProvider.notifier).loadSession();
    _ref
        .read(checkoutRedirectStateProvider.notifier)
        .state = CheckoutRedirectState(
      status: CheckoutRedirectStatus.canceled,
      sessionId: currentRedirect.sessionId,
      orderId: currentRedirect.orderId,
    );
    try {
      HapticFeedback.selectionClick();
    } catch (_) {}
    final router = _ref.read(appRouterProvider);
    router.go(RoutePath.checkoutCancel);
  }

  void _handleMissingSession() {
    _ref
        .read(checkoutRedirectStateProvider.notifier)
        .state = const CheckoutRedirectState(
      status: CheckoutRedirectStatus.error,
      error: 'Betalningssvaret saknar sessions-id.',
    );
    _goWithQuery(RoutePath.checkoutCancel, errored: true);
  }

  String? _nonEmpty(String? value) {
    return value == null || value.isEmpty ? null : value;
  }

  void _goWithQuery(
    String path, {
    String? sessionId,
    String? orderId,
    bool errored = false,
  }) {
    final params = <String, String>{};
    if (sessionId != null && sessionId.isNotEmpty) {
      params['session_id'] = sessionId;
    }
    if (orderId != null && orderId.isNotEmpty) {
      params['order_id'] = orderId;
    }
    if (errored) params['errored'] = '1';
    final uri = params.isEmpty
        ? path
        : Uri(path: path, queryParameters: params).toString();
    final router = _ref.read(appRouterProvider);
    router.go(uri);
  }

  Future<void> _handleAuthCallback(Uri uri) async {
    final router = _ref.read(appRouterProvider);
    final redirect = _sanitizeRedirect(uri.queryParameters['redirect']);
    final target = Uri(
      path: RoutePath.login,
      queryParameters: {
        if (redirect != null && redirect.isNotEmpty) 'redirect': redirect,
      },
    ).toString();
    router.go(target);
  }

  String? _sanitizeRedirect(String? raw) {
    if (raw == null || raw.isEmpty) return null;
    return raw.startsWith('/') ? raw : null;
  }

  void dispose() {
    _initialized = false;
  }

  static void injectInitialUri(Uri uri) {
    _pendingInitialUri = uri;
  }
}
