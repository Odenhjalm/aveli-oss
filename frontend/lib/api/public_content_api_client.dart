import 'dart:async';

import 'package:dio/dio.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/core/env/app_config.dart';

final publicContentApiClientProvider = Provider<ApiClient>((ref) {
  final config = ref.watch(appConfigProvider);
  final client = ApiClient(
    baseUrl: config.effectivePublicContentBaseUrl,
    tokenStorage: const PublicContentTokenStorage(),
  );
  client.raw.interceptors.add(const PublicContentRequestGuard());
  return client;
});

class PublicContentTokenStorage extends TokenStorage {
  const PublicContentTokenStorage() : super();

  @override
  Future<void> clear({int? expectedSessionRevision}) async {}

  @override
  Future<String?> readAccessToken() async => null;

  @override
  Future<String?> readRefreshToken() async => null;

  @override
  Future<void> saveTokens({
    required String accessToken,
    required String refreshToken,
    bool Function()? shouldAcceptSession,
    int? expectedSessionRevision,
  }) async {}

  @override
  Future<void> updateAccessToken(String accessToken) async {}
}

class PublicContentRequestGuard extends Interceptor {
  const PublicContentRequestGuard();

  @override
  void onRequest(RequestOptions options, RequestInterceptorHandler handler) {
    options.headers.remove('Authorization');
    options.headers.remove('authorization');
    final violation = publicContentRequestPolicyViolation(options);
    if (violation != null) {
      handler.reject(
        DioException(
          requestOptions: options,
          response: Response<dynamic>(
            requestOptions: options,
            statusCode: 400,
            data: {'detail': violation},
          ),
          type: DioExceptionType.badResponse,
          error: StateError(violation),
        ),
      );
      return;
    }
    handler.next(options);
  }
}

@visibleForTesting
String? publicContentRequestPolicyViolation(RequestOptions options) {
  if (options.method.toUpperCase() != 'GET') {
    return 'public_content_client_get_only';
  }
  final path = _normalizedRequestPath(options.path);
  if (_isAllowedPublicContentPath(path)) {
    return null;
  }
  return 'public_content_client_disallowed_path:$path';
}

bool _isAllowedPublicContentPath(String path) {
  if (path == ApiPaths.appRenderInputs) return true;
  if (_landingContentPaths.contains(path)) return true;
  if (path == '/api/discovery/feed') return true;
  if (path == ApiPaths.discoveryCourseCatalogFeaturedPackages) return true;
  if (_isSpecialOfferPackageViewPath(path)) return true;
  if (path == '/courses' || path == '/courses/') return true;
  if (_isPublicCourseDetailBySlugPath(path)) return true;
  if (_isPublicCourseEntryViewPath(path)) return true;
  if (_isPublicTeacherIdentityPath(path)) return true;
  if (path == ApiPaths.assessmentPresentationTexts) return true;
  if (_isPublicCredentialVerificationPath(path)) return true;
  return false;
}

bool _isPublicCredentialVerificationPath(String path) {
  const prefix = '/credentials/verify/';
  if (!path.startsWith(prefix)) return false;
  final number = path.substring(prefix.length);
  return number.isNotEmpty && !number.contains('/');
}

String _normalizedRequestPath(String rawPath) {
  final uri = Uri.tryParse(rawPath.trim());
  if (uri != null && uri.hasScheme) {
    return uri.path.isEmpty ? '/' : uri.path;
  }
  return rawPath.split('?').first;
}

bool _isPublicTeacherIdentityPath(String path) {
  const prefix = '/api/teacher-identities/';
  if (!path.startsWith(prefix)) return false;
  final id = path.substring(prefix.length);
  return id.isNotEmpty && id != 'me' && !id.contains('/');
}

bool _isSpecialOfferPackageViewPath(String path) {
  const prefix = '/api/special-offers/';
  const suffix = '/package-view';
  if (!path.startsWith(prefix) || !path.endsWith(suffix)) return false;
  final id = path.substring(prefix.length, path.length - suffix.length);
  return id.isNotEmpty && !id.contains('/');
}

bool _isPublicCourseDetailBySlugPath(String path) {
  const prefix = '/courses/by-slug/';
  if (!path.startsWith(prefix)) return false;
  final slug = path.substring(prefix.length);
  return slug.isNotEmpty && !slug.contains('/');
}

bool _isPublicCourseEntryViewPath(String path) {
  const prefix = '/courses/';
  const suffix = '/entry-view';
  if (!path.startsWith(prefix) || !path.endsWith(suffix)) return false;
  final courseIdOrSlug = path.substring(
    prefix.length,
    path.length - suffix.length,
  );
  return courseIdOrSlug.isNotEmpty && !courseIdOrSlug.contains('/');
}

const _landingContentPaths = <String>{
  '/landing/intro-courses',
  '/landing/popular-courses',
  '/landing/teachers',
};
