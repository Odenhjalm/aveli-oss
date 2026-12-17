import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart' show debugPrint, kDebugMode, kIsWeb;

import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/config/beta_flags.dart';
import 'package:aveli/core/observability/aveli_observability.dart';

String apiTelemetryPath(String raw) {
  String path;
  if (RegExp(r'%(?![0-9A-Fa-f]{2})').hasMatch(raw)) {
    return '/unparseable-request';
  }
  try {
    final uri = Uri.parse(raw);
    path = Uri.decodeComponent(
      !uri.hasScheme && uri.hasAuthority ? '/${uri.host}${uri.path}' : uri.path,
    ).replaceFirst(RegExp(r'^/{2,}'), '/');
  } on FormatException {
    return '/unparseable-request';
  } on ArgumentError {
    return '/unparseable-request';
  }
  if (path.startsWith('/practice/report-access')) {
    return '/practice/report-access/cases/{case_ref}/reports/{report_ref}/revisions/{revision_ref}';
  }
  if (path.startsWith('/operator/practice/')) {
    return path == '/operator/practice/quality' ? path : '/operator/practice/quality/{quality_ref}';
  }
  final teacher = RegExp(r'^/studio/course-families/[^/]+/practice(?:/|$)');
  if (teacher.hasMatch(path)) {
    return path.contains('/bookings/')
        ? '/studio/course-families/{family_id}/practice/bookings/{booking_ref}/reflection'
        : '/studio/course-families/{family_id}/practice';
  }
  if (path.startsWith('/practice/bookings/')) {
    return '/practice/bookings/{booking_ref}/{operation}';
  }
  if (path.startsWith('/practice/response-receipts/')) {
    return '/practice/response-receipts/{receipt_ref}';
  }
  if (path.startsWith('/practice/responses/')) {
    return '/practice/responses/{response_ref}/{operation}';
  }
  if (path.startsWith('/practice/invitations/')) {
    return '/practice/invitations/{token}/{operation}';
  }
  if (path.startsWith('/practice/commands/')) {
    return '/practice/commands/{command_id}';
  }
  if (path.startsWith('/practice/') &&
      path != '/practice/presentation-texts' &&
      path != '/practice/bookings') {
    return '/practice/{private-target}';
  }
  if (RegExp(r'^/course-families/[^/]+/qualification-rounds/').hasMatch(path)) {
    return '/course-families/{family_id}/qualification-rounds/{round_ref}/{operation}';
  }
  return path;
}

final class ApiResponseMetadata<T> {
  const ApiResponseMetadata({
    required this.data,
    required this.statusCode,
    required this.backendRequestId,
    required this.backendDurationMs,
    required this.dioRoundTripMs,
    required this.payloadBytes,
    required this.contentLengthBytes,
    required this.transferSizeBytes,
    required this.transferSizeSource,
    this.phases,
  });

  final T data;
  final int? statusCode;
  final String? backendRequestId;
  final double? backendDurationMs;

  final int dioRoundTripMs;

  final int? payloadBytes;
  final int? contentLengthBytes;
  final int? transferSizeBytes;
  final String transferSizeSource;

  final ApiRequestPhases? phases;
}

final class ApiRequestPhases {
  const ApiRequestPhases({
    required this.queuedBeforeInterceptorMs,
    required this.tokenReadMs,
    required this.interceptorTailMs,
    required this.dispatchToResponseMs,
    required this.responseQueueMs,
    this.parseMs,
  });

  final int? queuedBeforeInterceptorMs;
  final int? tokenReadMs;
  final int? interceptorTailMs;
  final int? dispatchToResponseMs;
  final int? responseQueueMs;
  final int? parseMs;

  ApiRequestPhases withParseMs(int parseMs) => ApiRequestPhases(
    queuedBeforeInterceptorMs: queuedBeforeInterceptorMs,
    tokenReadMs: tokenReadMs,
    interceptorTailMs: interceptorTailMs,
    dispatchToResponseMs: dispatchToResponseMs,
    responseQueueMs: responseQueueMs,
    parseMs: parseMs,
  );

  Map<String, Object?> toEventFields() => <String, Object?>{
    'queued_before_interceptor_ms': queuedBeforeInterceptorMs,
    'token_read_ms': tokenReadMs,
    'interceptor_tail_ms': interceptorTailMs,
    'dispatch_to_response_ms': dispatchToResponseMs,
    'response_queue_ms': responseQueueMs,
    if (parseMs != null) 'parse_ms': parseMs,
  };
}

final class ApiPhaseRecorder {
  ApiPhaseRecorder() : _clock = Stopwatch()..start();

  static const String extraKey = '__aveli_phase_recorder';

  final Stopwatch _clock;
  int? _interceptorEnteredUs;
  int? _tokenReadStartedUs;
  int? _tokenReadCompletedUs;
  int? _dispatchedUs;
  int? _responseInterceptedUs;
  int? _awaitReturnedUs;

  void markInterceptorEntered() => _interceptorEnteredUs ??= _nowUs;
  void markTokenReadStarted() => _tokenReadStartedUs ??= _nowUs;
  void markTokenReadCompleted() => _tokenReadCompletedUs ??= _nowUs;
  void markDispatched() => _dispatchedUs ??= _nowUs;
  void markResponseIntercepted() => _responseInterceptedUs ??= _nowUs;
  void markAwaitReturned() => _awaitReturnedUs ??= _nowUs;

  int get _nowUs => _clock.elapsedMicroseconds;

  static ApiPhaseRecorder? of(RequestOptions options) {
    final value = options.extra[extraKey];
    return value is ApiPhaseRecorder ? value : null;
  }

  ApiRequestPhases toPhases() {
    int? ms(int? fromUs, int? toUs) => (fromUs == null || toUs == null)
        ? null
        : ((toUs - fromUs) / 1000).round();
    return ApiRequestPhases(
      queuedBeforeInterceptorMs: ms(0, _interceptorEnteredUs),
      tokenReadMs: ms(_tokenReadStartedUs, _tokenReadCompletedUs),
      interceptorTailMs: ms(
        _tokenReadCompletedUs ?? _interceptorEnteredUs,
        _dispatchedUs,
      ),
      dispatchToResponseMs: ms(_dispatchedUs, _responseInterceptedUs),
      responseQueueMs: ms(_responseInterceptedUs, _awaitReturnedUs),
    );
  }
}

final class AuthSessionRecoveryDecision {
  const AuthSessionRecoveryDecision._({
    required this.outcome,
    required this.authenticationState,
    required this.retryPermitted,
    required this.reauthenticationRequired,
    required this.nextAction,
    required this.errorCode,
    required this.clearLocalSession,
    required this.rereadEntryState,
  });

  static const version = 'auth_session_recovery.v1';
  static const _baseKeys = <String>{
    'recovery_version',
    'outcome',
    'authentication_state',
    'retry_permitted',
    'reauthentication_required',
    'next_action',
    'error_code',
    'clear_local_session',
    'reread_entry_state',
  };
  static const _matrix = <String, Map<String, Object?>>{
    'session_valid': {
      'authentication_state': 'authenticated',
      'retry_permitted': false,
      'reauthentication_required': false,
      'next_action': 'read_entry_state',
      'error_code': null,
      'clear_local_session': false,
      'reread_entry_state': true,
    },
    'session_refreshed': {
      'authentication_state': 'authenticated',
      'retry_permitted': false,
      'reauthentication_required': false,
      'next_action': 'read_entry_state',
      'error_code': null,
      'clear_local_session': false,
      'reread_entry_state': true,
    },
    'reauthentication_required': {
      'authentication_state': 'reauthentication_required',
      'retry_permitted': false,
      'reauthentication_required': true,
      'next_action': 'reauthenticate',
      'error_code': 'unauthenticated',
      'clear_local_session': true,
      'reread_entry_state': false,
    },
    'session_revoked': {
      'authentication_state': 'reauthentication_required',
      'retry_permitted': false,
      'reauthentication_required': true,
      'next_action': 'reauthenticate',
      'error_code': 'session_revoked',
      'clear_local_session': true,
      'reread_entry_state': false,
    },
    'session_expired_unrecoverable': {
      'authentication_state': 'reauthentication_required',
      'retry_permitted': false,
      'reauthentication_required': true,
      'next_action': 'reauthenticate',
      'error_code': 'session_expired',
      'clear_local_session': true,
      'reread_entry_state': false,
    },
    'invalid_recovery_request': {
      'authentication_state': 'anonymous',
      'retry_permitted': false,
      'reauthentication_required': true,
      'next_action': 'reauthenticate',
      'error_code': 'invalid_recovery_request',
      'clear_local_session': true,
      'reread_entry_state': false,
    },
    'provider_temporarily_unavailable': {
      'authentication_state': 'unchanged',
      'retry_permitted': true,
      'reauthentication_required': false,
      'next_action': 'retry_recovery',
      'error_code': 'auth_provider_temporarily_unavailable',
      'clear_local_session': false,
      'reread_entry_state': false,
    },
  };

  final String outcome;
  final String authenticationState;
  final bool retryPermitted;
  final bool reauthenticationRequired;
  final String nextAction;
  final String? errorCode;
  final bool clearLocalSession;
  final bool rereadEntryState;

  bool get sessionRefreshed => outcome == 'session_refreshed';
  bool get authenticated =>
      outcome == 'session_valid' || outcome == 'session_refreshed';

  static AuthSessionRecoveryDecision parse(Map<String, dynamic> json) {
    if (json['recovery_version'] != version) {
      throw const FormatException('Unsupported auth recovery response version');
    }
    final outcome = json['outcome'];
    final expected = outcome is String ? _matrix[outcome] : null;
    if (expected == null) {
      throw const FormatException('Unknown auth recovery outcome');
    }
    final expectedKeys = <String>{..._baseKeys};
    if (outcome == 'session_refreshed') {
      expectedKeys.addAll({'access_token', 'token_type', 'refresh_token'});
    }
    if (!_sameKeys(json.keys, expectedKeys)) {
      throw const FormatException('Invalid auth recovery response shape');
    }
    for (final entry in expected.entries) {
      if (json[entry.key] != entry.value) {
        throw const FormatException('Invalid auth recovery outcome matrix');
      }
    }
    if (outcome == 'session_refreshed') {
      for (final key in const ['access_token', 'refresh_token']) {
        final value = json[key];
        if (value is! String || value.isEmpty) {
          throw const FormatException('Missing refreshed Aveli token');
        }
      }
      if (json['token_type'] != 'bearer') {
        throw const FormatException('Invalid refreshed token type');
      }
    }
    return AuthSessionRecoveryDecision._(
      outcome: outcome as String,
      authenticationState: json['authentication_state'] as String,
      retryPermitted: json['retry_permitted'] as bool,
      reauthenticationRequired: json['reauthentication_required'] as bool,
      nextAction: json['next_action'] as String,
      errorCode: json['error_code'] as String?,
      clearLocalSession: json['clear_local_session'] as bool,
      rereadEntryState: json['reread_entry_state'] as bool,
    );
  }

  static bool _sameKeys(Iterable<String> actual, Set<String> expected) {
    final actualKeys = actual.toSet();
    return actualKeys.length == expected.length &&
        actualKeys.containsAll(expected);
  }
}

const Duration kApiConnectTimeout = kIsWeb
    ? Duration(seconds: 40)
    : Duration(seconds: 10);

const Duration kApiReceiveTimeout = kIsWeb
    ? Duration(seconds: 20)
    : Duration(seconds: 40);

const String kApiConnectTimeoutOverrideExtraKey =
    '__aveli_connect_timeout_override';
const String kApiReceiveTimeoutOverrideExtraKey =
    '__aveli_receive_timeout_override';

const Map<String, String> kApiDarkSurfaceReadHeaders = {
  'Cache-Control': 'no-cache, no-store',
};

const String kApiHandleForbiddenLocallyExtraKey =
    '__aveli_handle_forbidden_locally';

const String kApiAuthRecoveryRetryableExtraKey =
    '__aveli_auth_recovery_retryable';

const String kApiTimeoutEventName = 'boot.api.transport_timeout';

bool _isLiveBackgroundPreflightRequest(RequestOptions options) =>
    options.extra['liveBackgroundPreflight'] == true &&
    options.method.toUpperCase() == 'GET' &&
    options.path == '/api/teacher-presence/assets/effects/preflight/surface';

bool _isLiveBackgroundFallbackWarningRequest(RequestOptions options) =>
    options.extra['liveBackgroundFallbackWarning'] == true &&
    options.method.toUpperCase() == 'GET' &&
    options.path ==
        '/api/teacher-presence/assets/effects/fallback-warning/surface';

bool _liveBackgroundDiagnosticIsCurrent(RequestOptions options) {
  final preflight = _isLiveBackgroundPreflightRequest(options);
  final warning = _isLiveBackgroundFallbackWarningRequest(options);
  if (options.extra['liveBackgroundDiagnostic'] != true &&
      !preflight &&
      !warning) {
    return true;
  }
  if (options.cancelToken?.isCancelled == true) return false;
  final guard =
      options.extra[warning
          ? 'liveBackgroundFallbackWarningIsCurrent'
          : preflight
          ? 'liveBackgroundPreflightIsCurrent'
          : 'liveBackgroundDiagnosticIsCurrent'];
  if (guard is! bool Function()) return false;
  try {
    return guard();
  } catch (_) {
    return false;
  }
}

class ApiClient {
  ApiClient({
    required String baseUrl,
    required TokenStorage tokenStorage,
    AuthHttpObserver? authObserver,
    AveliBetaFlags betaFlags = const AveliBetaFlags.failClosed(),
  }) : _tokenStorage = tokenStorage,
       _authObserver = authObserver,
       _betaFlags = betaFlags,
       _dio = Dio(
         BaseOptions(
           baseUrl: baseUrl,
           connectTimeout: kApiConnectTimeout,
           receiveTimeout: kApiReceiveTimeout,
           contentType: 'application/json; charset=utf-8',
         ),
       ) {
    _dio.interceptors.add(
      InterceptorsWrapper(
        onRequest: (options, handler) async {
          final phaseRecorder = ApiPhaseRecorder.of(options);
          phaseRecorder?.markInterceptorEntered();
          _applyTimeoutOverrides(options);
          _applyBetaHeaders(options);
          _applyObservabilityHeaders(options);
          options.extra['__aveli_sent_at_ms'] =
              DateTime.now().millisecondsSinceEpoch;
          final contractViolation = _mediaRequestContractViolation(options);
          if (contractViolation != null) {
            handler.reject(
              _contractViolationException(options, contractViolation),
            );
            return;
          }
          final skipAuth = options.extra['skipAuth'] == true;
          if (skipAuth) {
            _logShareLinkAuthProbe('request', options, <String, Object?>{
              'access_token_present': false,
              'access_token_length_bucket': 'none',
              'refresh_token_present': null,
              'authorization_attached': _hasBearerAuthorizationHeader(options),
            });
            phaseRecorder?.markDispatched();
            handler.next(options);
            return;
          }
          if (!_liveBackgroundDiagnosticIsCurrent(options)) {
            handler.reject(
              DioException(
                requestOptions: options,
                type: DioExceptionType.cancel,
              ),
            );
            return;
          }
          phaseRecorder?.markTokenReadStarted();
          final token = await _tokenStorage.readAccessToken();
          phaseRecorder?.markTokenReadCompleted();
          if (!_liveBackgroundDiagnosticIsCurrent(options)) {
            handler.reject(
              DioException(
                requestOptions: options,
                type: DioExceptionType.cancel,
              ),
            );
            return;
          }
          if (token != null && token.isNotEmpty) {
            options.headers['Authorization'] = 'Bearer $token';
          } else {
            options.headers.removeWhere(
              (name, _) => name.toLowerCase() == 'authorization',
            );
          }
          final refreshToken = _isShareLinkAuthProbePath(options.path)
              ? await _tokenStorage.readRefreshToken()
              : null;
          _logShareLinkAuthProbe('request', options, <String, Object?>{
            'access_token_present': token != null && token.isNotEmpty,
            'access_token_length_bucket': _tokenLengthBucket(token),
            'refresh_token_present':
                refreshToken != null && refreshToken.isNotEmpty,
            'authorization_attached': _hasBearerAuthorizationHeader(options),
          });
          phaseRecorder?.markDispatched();
          handler.next(options);
        },
        onResponse: (response, handler) {
          ApiPhaseRecorder.of(
            response.requestOptions,
          )?.markResponseIntercepted();
          _logShareLinkAuthProbe(
            'response',
            response.requestOptions,
            <String, Object?>{
              'final_status_code': response.statusCode,
              'retried': response.requestOptions.extra['retried'] == true,
              'authorization_attached': _hasBearerAuthorizationHeader(
                response.requestOptions,
              ),
            },
          );
          handler.next(response);
        },
        onError: (error, handler) async {
          if (error.requestOptions.extra['onboardingDiagnostic'] == true ||
              error.requestOptions.extra['liveBackgroundDiagnostic'] == true ||
              _isLiveBackgroundPreflightRequest(error.requestOptions) ||
              _isLiveBackgroundFallbackWarningRequest(error.requestOptions)) {
            handler.next(error);
            return;
          }
          final response = error.response;
          final requestOptions = error.requestOptions;
          _reportTransportTimeout(error);
          final alreadyRetried = requestOptions.extra['retried'] == true;
          final skipAuth = requestOptions.extra['skipAuth'] == true;
          final handleForbiddenLocally =
              requestOptions.extra[kApiHandleForbiddenLocallyExtraKey] == true;
          final isMultipartRetryUnsafe =
              requestOptions.data is FormData ||
              requestOptions.contentType?.toLowerCase().contains(
                    'multipart/form-data',
                  ) ==
                  true ||
              requestOptions.headers[Headers.contentTypeHeader]
                      ?.toString()
                      .toLowerCase()
                      .contains('multipart/form-data') ==
                  true;
          final method = requestOptions.method.toUpperCase();
          final originalRequestReplaySafe =
              !isMultipartRetryUnsafe &&
              const {'GET', 'HEAD', 'OPTIONS'}.contains(method);

          if (response?.statusCode == 403 && !skipAuth) {
            if (!handleForbiddenLocally) {
              _notifyForbidden(requestOptions);
            }
            handler.next(error);
            return;
          }

          _logShareLinkAuthProbe('error', requestOptions, <String, Object?>{
            'final_status_code': response?.statusCode,
            'already_retried': alreadyRetried,
            'authorization_attached': _hasBearerAuthorizationHeader(
              requestOptions,
            ),
          });

          if (response?.statusCode == 401 && !alreadyRetried && !skipAuth) {
            requestOptions.extra.remove(kApiAuthRecoveryRetryableExtraKey);
            _logShareLinkAuthProbe(
              'refresh_path_entered',
              requestOptions,
              <String, Object?>{
                'final_status_code': response?.statusCode,
                'authorization_attached': _hasBearerAuthorizationHeader(
                  requestOptions,
                ),
              },
            );
            AuthSessionRecoveryDecision? recovery;
            var retryableRecoveryFailure = false;
            try {
              recovery = await recoverSession();
            } catch (recoveryError) {
              retryableRecoveryFailure = _isTransientAuthRecoveryFailure(
                recoveryError,
              );
            }
            if (retryableRecoveryFailure ||
                (recovery?.retryPermitted == true &&
                    recovery?.authenticated != true &&
                    recovery?.clearLocalSession != true)) {
              requestOptions.extra[kApiAuthRecoveryRetryableExtraKey] = true;
            }
            _logShareLinkAuthProbe(
              'refresh_result',
              requestOptions,
              <String, Object?>{
                'outcome': recovery?.outcome,
                'replay_safe': originalRequestReplaySafe,
              },
            );
            if (recovery?.authenticated == true && originalRequestReplaySafe) {
              final newToken = await _tokenStorage.readAccessToken();
              if (newToken != null && newToken.isNotEmpty) {
                requestOptions.headers['Authorization'] = 'Bearer $newToken';
              }
              requestOptions.extra['retried'] = true;
              _logShareLinkAuthProbe('original_retry_attempt', requestOptions, <
                String,
                Object?
              >{
                'access_token_present': newToken != null && newToken.isNotEmpty,
                'access_token_length_bucket': _tokenLengthBucket(newToken),
                'authorization_attached': _hasBearerAuthorizationHeader(
                  requestOptions,
                ),
              });
              try {
                final retryResponse = await _dio.fetch(requestOptions);
                _logShareLinkAuthProbe(
                  'original_retry_success',
                  retryResponse.requestOptions,
                  <String, Object?>{
                    'final_status_code': retryResponse.statusCode,
                    'authorization_attached': _hasBearerAuthorizationHeader(
                      retryResponse.requestOptions,
                    ),
                  },
                );
                handler.resolve(retryResponse);
                return;
              } catch (retryError) {
                final dioError = retryError is DioException
                    ? retryError
                    : error;
                _logShareLinkAuthProbe(
                  'original_retry_error',
                  dioError.requestOptions,
                  <String, Object?>{
                    'final_status_code': dioError.response?.statusCode,
                    'authorization_attached': _hasBearerAuthorizationHeader(
                      dioError.requestOptions,
                    ),
                  },
                );
                handler.next(dioError);
                return;
              }
            }
            if (recovery?.clearLocalSession == true) {
              final alreadyNotified =
                  requestOptions.extra['sessionExpiredNotified'] == true;
              if (!alreadyNotified) {
                requestOptions.extra['sessionExpiredNotified'] = true;
                _notifySessionExpired();
              }
            }
          }
          handler.next(error);
        },
      ),
    );
  }

  static bool _isTransientAuthRecoveryFailure(Object error) {
    if (error is! DioException) return false;
    if (const {
      DioExceptionType.connectionTimeout,
      DioExceptionType.sendTimeout,
      DioExceptionType.receiveTimeout,
      DioExceptionType.connectionError,
    }.contains(error.type)) {
      return true;
    }
    final status = error.response?.statusCode;
    return status == 408 ||
        status == 429 ||
        (status != null && status >= 500 && status <= 599);
  }

  void _applyTimeoutOverrides(RequestOptions options) {
    final connectOverride = options.extra[kApiConnectTimeoutOverrideExtraKey];
    if (connectOverride is Duration && connectOverride > Duration.zero) {
      options.connectTimeout = connectOverride;
    }
    final receiveOverride = options.extra[kApiReceiveTimeoutOverrideExtraKey];
    if (receiveOverride is Duration && receiveOverride > Duration.zero) {
      options.receiveTimeout = receiveOverride;
    }
  }

  final Dio _dio;
  final TokenStorage _tokenStorage;
  final AuthHttpObserver? _authObserver;
  final AveliBetaFlags _betaFlags;
  Completer<AuthSessionRecoveryDecision>? _recoveryCompleter;
  int? _recoverySessionRevision;

  static String _debugLifecycleValue(Object? value) {
    if (value == null) return 'null';
    if (value is String) {
      final escaped = value
          .replaceAll('\\', r'\\')
          .replaceAll('\r', r'\r')
          .replaceAll('\n', r'\n')
          .replaceAll('\t', r'\t')
          .replaceAll(' ', '_');
      return escaped.isEmpty ? '<empty>' : escaped;
    }
    return value.toString();
  }

  static void _logEditorLifecycle(String event, Map<String, Object?> fields) {
    if (!kDebugMode) return;
    final details = fields.entries
        .map((entry) => '${entry.key}=${_debugLifecycleValue(entry.value)}')
        .join(' ');
    debugPrint('[AveliEditorLifecycle] event=$event $details');
  }

  static bool _isShareLinkAuthProbePath(String path) {
    if (path == ApiPaths.authRefresh) return true;
    if (path == '/api/teachers/special-offers/execution/current') return true;
    if (path == '/studio/courses' || path.startsWith('/studio/courses/')) {
      return true;
    }
    return RegExp(
      r'^/api/teachers/special-offers/[^/]+/share-link$',
    ).hasMatch(path);
  }

  static String _tokenLengthBucket(String? token) {
    if (token == null || token.isEmpty) return 'none';
    final jwtLike = token.split('.').length == 3 && token.length >= 80;
    return jwtLike ? 'jwt_like' : 'short';
  }

  static bool _hasBearerAuthorizationHeader(RequestOptions options) {
    return _authorizationHeaderBucket(options) == 'bearer_shaped';
  }

  static String _authorizationHeaderBucket(RequestOptions options) {
    final raw =
        options.headers['Authorization'] ?? options.headers['authorization'];
    if (raw == null) return 'none';
    final value = raw.toString();
    if (value.isEmpty) return 'empty';
    if (value == 'Bearer' || value == 'Bearer ') return 'bearer_empty';
    if (value.startsWith('Bearer ')) return 'bearer_shaped';
    return 'non_bearer';
  }

  static void _logShareLinkAuthProbe(
    String event,
    RequestOptions options,
    Map<String, Object?> fields,
  ) {
    if (!_isShareLinkAuthProbePath(options.path)) return;
    _logEditorLifecycle('share_link_auth.$event', <String, Object?>{
      'method': options.method.toUpperCase(),
      'path': options.path,
      'skipAuth': options.extra['skipAuth'] == true,
      'authorization_header_bucket': _authorizationHeaderBucket(options),
      ...fields,
    });
  }

  static DioException _contractViolationException(
    RequestOptions options,
    String detail,
  ) {
    return DioException(
      requestOptions: options,
      response: Response<dynamic>(
        requestOptions: options,
        statusCode: 400,
        data: {'detail': detail},
      ),
      type: DioExceptionType.badResponse,
      error: StateError(detail),
    );
  }

  static String? _mediaRequestContractViolation(RequestOptions options) {
    return null;
  }

  Map<String, dynamic>? _buildExtra(
    Map<String, dynamic>? extra,
    bool skipAuth,
  ) {
    if (!skipAuth && (extra == null || extra.isEmpty)) {
      return extra;
    }
    final merged = <String, dynamic>{if (extra != null) ...extra};
    if (skipAuth) {
      merged['skipAuth'] = true;
    }
    return merged;
  }

  void _applyBetaHeaders(RequestOptions options) {
    if (!_betaFlags.isTestFlightBeta) return;
    options.headers.addAll(_betaFlags.apiHeaders);
    options.extra['aveliBetaArtifactGuard'] = aveliBetaArtifactGuardSentinel();
  }

  void _reportTransportTimeout(DioException error) {
    final type = error.type;
    final isTimeout =
        type == DioExceptionType.connectionTimeout ||
        type == DioExceptionType.receiveTimeout ||
        type == DioExceptionType.sendTimeout;
    if (!isTimeout) return;

    final sentAt = error.requestOptions.extra['__aveli_sent_at_ms'];
    final elapsedMs = sentAt is int
        ? DateTime.now().millisecondsSinceEpoch - sentAt
        : null;
    final ceiling = switch (type) {
      DioExceptionType.connectionTimeout => kApiConnectTimeout,
      DioExceptionType.receiveTimeout => kApiReceiveTimeout,
      _ => error.requestOptions.sendTimeout,
    };

    AveliObservability.emit(
      eventName: kApiTimeoutEventName,
      category: ObservabilityCategory.boot,
      phase: 'phase_1_security_bootstrap',
      owner: 'api_client',
      outcome: 'timeout',
      level: 900,
      data: <String, Object?>{
        'timeout_kind': type.name,
        'path': apiTelemetryPath(error.requestOptions.path),
        'method': error.requestOptions.method,
        'elapsed_ms': elapsedMs,
        'threshold_ms': ceiling?.inMilliseconds,
        'platform_semantics': kIsWeb
            ? 'web_xhr: connectTimeout=total_time_to_first_byte, receiveTimeout=inter_progress_gap'
            : 'io: connectTimeout=socket_connect, receiveTimeout=receive_phase',
      },
    );
  }

  void _applyObservabilityHeaders(RequestOptions options) {
    options.headers.putIfAbsent(
      AveliObservability.startupTraceHeader,
      () => AveliObservability.startupTraceId,
    );
    options.headers.putIfAbsent(
      AveliObservability.startupSessionHeader,
      () => AveliObservability.sessionId,
    );
    options.headers.putIfAbsent(
      AveliObservability.bootAttemptHeader,
      () => AveliObservability.bootAttemptId,
    );
    options.headers.putIfAbsent(
      AveliObservability.requestIdHeader,
      AveliObservability.newRequestId,
    );
  }

  void _notifySessionExpired() {
    _authObserver?.emit(AuthHttpEvent.sessionExpired);
  }

  void _notifyForbidden(RequestOptions requestOptions) {
    _logEditorLifecycle('auth_http.forbidden_emit', <String, Object?>{
      'method': requestOptions.method,
      'path': apiTelemetryPath(requestOptions.path),
    });
    _authObserver?.emit(AuthHttpEvent.forbidden);
  }

  bool _isTokenExpired(
    String token, {
    Duration leeway = const Duration(seconds: 30),
  }) {
    final parts = token.split('.');
    if (parts.length != 3) return true;
    try {
      final normalized = base64Url.normalize(parts[1]);
      final payload = utf8.decode(base64Url.decode(normalized));
      final data = json.decode(payload);
      if (data is! Map<String, dynamic>) return true;
      final rawExp = data['exp'];
      if (rawExp == null) return true;
      final expSeconds = rawExp is int
          ? rawExp
          : rawExp is num
          ? rawExp.toInt()
          : int.tryParse(rawExp.toString());
      if (expSeconds == null) return true;
      final expiry = DateTime.fromMillisecondsSinceEpoch(
        expSeconds * 1000,
        isUtc: true,
      );
      final now = DateTime.now().toUtc();
      return now.isAfter(expiry.subtract(leeway));
    } catch (_) {
      return true;
    }
  }

  Future<bool> ensureAuth({
    Duration leeway = const Duration(seconds: 30),
    void Function()? onRefresh,
  }) async {
    final token = await _tokenStorage.readAccessToken();
    if (token == null || token.isEmpty) {
      onRefresh?.call();
      return _refreshAccessToken();
    }
    if (_isTokenExpired(token, leeway: leeway)) {
      onRefresh?.call();
      return _refreshAccessToken();
    }
    return true;
  }

  Future<bool> _refreshAccessToken() async {
    try {
      final decision = await recoverSession();
      return decision.authenticated;
    } catch (error) {
      _logEditorLifecycle('share_link_auth.recovery_failed', {
        'path': ApiPaths.authSessionRecovery,
        'method': 'POST',
        'error_type': error.runtimeType,
      });
      return false;
    }
  }

  Future<AuthSessionRecoveryDecision> recoverSession() async {
    final expectedSessionRevision = _tokenStorage.sessionMutationRevision;
    if (_recoveryCompleter != null &&
        _recoverySessionRevision == expectedSessionRevision) {
      _logEditorLifecycle('share_link_auth.refresh_join_existing', {
        'path': ApiPaths.authSessionRecovery,
        'method': 'POST',
      });
      return _recoveryCompleter!.future;
    }

    final completer = Completer<AuthSessionRecoveryDecision>();
    completer.future.ignore();
    _recoveryCompleter = completer;
    _recoverySessionRevision = expectedSessionRevision;

    try {
      _logEditorLifecycle('share_link_auth.refresh_entered', {
        'path': ApiPaths.authSessionRecovery,
        'method': 'POST',
      });
      final refreshToken = await _tokenStorage.readRefreshToken();
      final accessToken = await _tokenStorage.readAccessToken();
      _logEditorLifecycle('share_link_auth.refresh_token_read', {
        'path': ApiPaths.authSessionRecovery,
        'method': 'POST',
        'refresh_token_present':
            refreshToken != null && refreshToken.isNotEmpty,
      });

      _logEditorLifecycle('share_link_auth.refresh_network_attempted', {
        'path': ApiPaths.authSessionRecovery,
        'method': 'POST',
      });
      final refreshResponse = await _dio.post<Map<String, dynamic>>(
        ApiPaths.authSessionRecovery,
        data: {
          'recovery_version': AuthSessionRecoveryDecision.version,
          'refresh_token': refreshToken,
        },
        options: Options(
          extra: {'skipAuth': true},
          headers: {
            if (accessToken != null && accessToken.isNotEmpty)
              'Authorization': 'Bearer $accessToken',
          },
        ),
      );
      _logEditorLifecycle('share_link_auth.refresh_network_result', {
        'path': ApiPaths.authRefresh,
        'method': 'POST',
        'final_status_code': refreshResponse.statusCode,
      });

      final data = refreshResponse.data ?? <String, dynamic>{};
      final decision = AuthSessionRecoveryDecision.parse(data);
      if (decision.sessionRefreshed) {
        final newAccess = data['access_token'] as String;
        final newRefresh = data['refresh_token'] as String;
        await _tokenStorage.saveTokens(
          accessToken: newAccess,
          refreshToken: newRefresh,
          expectedSessionRevision: expectedSessionRevision,
        );
      } else if (decision.clearLocalSession) {
        await _tokenStorage.clear(
          expectedSessionRevision: expectedSessionRevision,
        );
      } else if (_tokenStorage.sessionMutationRevision !=
          expectedSessionRevision) {
        throw StateError('Recovered session no longer current');
      }
      completer.complete(decision);
      return decision;
    } catch (error, stackTrace) {
      _logEditorLifecycle('share_link_auth.recovery_failed', {
        'path': ApiPaths.authSessionRecovery,
        'method': 'POST',
        'error_type': error.runtimeType,
      });
      if (!completer.isCompleted) {
        completer.completeError(error, stackTrace);
      }
      rethrow;
    } finally {
      if (identical(_recoveryCompleter, completer)) {
        _recoveryCompleter = null;
        _recoverySessionRevision = null;
      }
    }
  }

  Future<T> get<T>(
    String path, {
    Map<String, dynamic>? queryParameters,
    T Function(Map<String, dynamic> data)? parser,
    bool skipAuth = false,
    Map<String, dynamic>? extra,
  }) async {
    final response = await _dio.get<Map<String, dynamic>>(
      path,
      queryParameters: queryParameters,
      options: Options(extra: _buildExtra(extra, skipAuth)),
    );
    if (parser != null && response.data != null) {
      return parser(response.data!);
    }
    return (response.data as T);
  }

  Future<ApiResponseMetadata<T>> getWithMetadata<T>(
    String path, {
    Map<String, dynamic>? queryParameters,
    T Function(Map<String, dynamic> data)? parser,
    bool skipAuth = false,
    Map<String, dynamic>? extra,
    Map<String, dynamic>? headers,
  }) async {
    final startedAt = DateTime.now();
    final recorder = ApiPhaseRecorder();
    final mergedExtra = <String, dynamic>{
      ...?_buildExtra(extra, skipAuth),
      ApiPhaseRecorder.extraKey: recorder,
    };
    final response = await _dio.get<Map<String, dynamic>>(
      path,
      queryParameters: queryParameters,
      options: Options(extra: mergedExtra, headers: headers),
    );
    recorder.markAwaitReturned();
    final dioRoundTripMs = DateTime.now().difference(startedAt).inMilliseconds;
    final T data;
    ApiRequestPhases phases = recorder.toPhases();
    if (parser != null && response.data != null) {
      final parseStarted = DateTime.now();
      data = parser(response.data!);
      phases = phases.withParseMs(
        DateTime.now().difference(parseStarted).inMilliseconds,
      );
    } else {
      data = response.data as T;
    }
    final payloadBytes = _parseHeaderInt(
      response.headers.value(AveliObservability.payloadBytesHeader),
    );
    final contentLengthBytes = _parseHeaderInt(
      response.headers.value(Headers.contentLengthHeader),
    );
    return ApiResponseMetadata<T>(
      data: data,
      statusCode: response.statusCode,
      backendRequestId: response.headers.value(
        AveliObservability.requestIdHeader,
      ),
      backendDurationMs: _parseHeaderDouble(
        response.headers.value(AveliObservability.backendDurationHeader),
      ),
      dioRoundTripMs: dioRoundTripMs,
      payloadBytes: payloadBytes,
      contentLengthBytes: contentLengthBytes,
      transferSizeBytes: contentLengthBytes ?? payloadBytes,
      transferSizeSource: _transferSizeSource(
        contentLengthBytes: contentLengthBytes,
        payloadBytes: payloadBytes,
      ),
      phases: phases,
    );
  }

  static double? _parseHeaderDouble(String? value) {
    if (value == null) return null;
    final normalized = value.trim();
    if (normalized.isEmpty) return null;
    return double.tryParse(normalized);
  }

  static int? _parseHeaderInt(String? value) {
    if (value == null) return null;
    final normalized = value.trim();
    if (normalized.isEmpty) return null;
    return int.tryParse(normalized);
  }

  static String _transferSizeSource({
    required int? contentLengthBytes,
    required int? payloadBytes,
  }) {
    if (contentLengthBytes != null) return 'content_length_header';
    if (payloadBytes != null) return 'payload_bytes_header';
    return 'unavailable';
  }

  Future<T> post<T>(
    String path, {
    Map<String, dynamic>? body,
    T Function(Map<String, dynamic> data)? parser,
    bool skipAuth = false,
    Map<String, dynamic>? extra,
  }) async {
    final response = await _dio.post<Map<String, dynamic>>(
      path,
      data: body,
      options: Options(extra: _buildExtra(extra, skipAuth)),
    );
    if (parser != null && response.data != null) {
      return parser(response.data!);
    }
    return (response.data as T);
  }

  Future<T?> put<T>(
    String path, {
    Map<String, dynamic>? body,
    T Function(Map<String, dynamic> data)? parser,
    bool skipAuth = false,
    Map<String, dynamic>? extra,
  }) async {
    final response = await _dio.put<Map<String, dynamic>>(
      path,
      data: body,
      options: Options(extra: _buildExtra(extra, skipAuth)),
    );
    if (parser != null && response.data != null) {
      return parser(response.data!);
    }
    return response.data as T?;
  }

  Future<T?> patch<T>(
    String path, {
    Map<String, dynamic>? body,
    T Function(Map<String, dynamic> data)? parser,
    bool skipAuth = false,
    Map<String, dynamic>? extra,
  }) async {
    final response = await _dio.patch<Map<String, dynamic>>(
      path,
      data: body,
      options: Options(extra: _buildExtra(extra, skipAuth)),
    );
    if (parser != null && response.data != null) {
      return parser(response.data!);
    }
    return response.data as T?;
  }

  Future<T?> postForm<T>(
    String path,
    FormData formData, {
    T Function(Map<String, dynamic> data)? parser,
    ProgressCallback? onSendProgress,
    CancelToken? cancelToken,
    bool skipAuth = false,
    Map<String, dynamic>? extra,
  }) async {
    if (!skipAuth) {
      final authed = await ensureAuth(leeway: const Duration(minutes: 2));
      if (!authed) {
        final requestOptions = RequestOptions(
          path: path,
          baseUrl: _dio.options.baseUrl,
          method: 'POST',
        );
        throw DioException(
          requestOptions: requestOptions,
          response: Response<dynamic>(
            requestOptions: requestOptions,
            statusCode: 401,
            data: const {'detail': 'unauthorized'},
          ),
          type: DioExceptionType.badResponse,
        );
      }
    }

    final response = await _dio.post<Map<String, dynamic>>(
      path,
      data: formData,
      options: Options(
        contentType: 'multipart/form-data',
        extra: _buildExtra(extra, skipAuth),
      ),
      onSendProgress: onSendProgress,
      cancelToken: cancelToken,
    );
    if (parser != null && response.data != null) {
      return parser(response.data!);
    }
    return response.data as T?;
  }

  Future<T?> delete<T>(
    String path, {
    Map<String, dynamic>? body,
    T Function(Map<String, dynamic> data)? parser,
    bool skipAuth = false,
    Map<String, dynamic>? extra,
  }) async {
    final response = await _dio.delete<Map<String, dynamic>>(
      path,
      data: body,
      options: Options(extra: _buildExtra(extra, skipAuth)),
    );
    if (parser != null && response.data != null) {
      return parser(response.data!);
    }
    return response.data as T?;
  }

  Future<Uint8List> getBytes(
    String path, {
    bool skipAuth = false,
    Map<String, dynamic>? extra,
  }) async {
    final response = await _dio.get<List<int>>(
      path,
      options: Options(
        responseType: ResponseType.bytes,
        extra: _buildExtra(extra, skipAuth),
      ),
    );
    final data = response.data ?? <int>[];
    return Uint8List.fromList(data);
  }

  Uri resolveUri(String pathOrUrl) {
    final uri = Uri.parse(pathOrUrl);
    if (uri.hasScheme) {
      return uri;
    }
    return Uri.parse(_dio.options.baseUrl).resolve(pathOrUrl);
  }

  Future<Map<String, String>> authenticatedHeadersFor(
    String path, {
    String method = 'GET',
    Duration leeway = const Duration(minutes: 2),
    Map<String, String> headers = const <String, String>{},
  }) async {
    final authed = await ensureAuth(leeway: leeway);
    final requestOptions = RequestOptions(
      path: path,
      baseUrl: _dio.options.baseUrl,
      method: method,
    );
    if (!authed) {
      throw DioException(
        requestOptions: requestOptions,
        response: Response<dynamic>(
          requestOptions: requestOptions,
          statusCode: 401,
          data: const {'detail': 'unauthorized'},
        ),
        type: DioExceptionType.badResponse,
      );
    }

    final token = await _tokenStorage.readAccessToken();
    if (token == null || token.isEmpty) {
      throw DioException(
        requestOptions: requestOptions,
        response: Response<dynamic>(
          requestOptions: requestOptions,
          statusCode: 401,
          data: const {'detail': 'unauthorized'},
        ),
        type: DioExceptionType.badResponse,
      );
    }

    return <String, String>{
      ..._betaFlags.apiHeaders,
      ...AveliObservability.startupTraceHeaders,
      AveliObservability.requestIdHeader:
          headers[AveliObservability.requestIdHeader] ??
          AveliObservability.newRequestId(),
      ...headers,
      'Authorization': 'Bearer $token',
    };
  }

  String get baseUrl => _dio.options.baseUrl;

  Dio get raw => _dio;
}
