import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/auth_repository.dart' show apiClientProvider;
import 'package:aveli/shared/download/authenticated_download_platform.dart';

final authenticatedDownloadServiceProvider =
    Provider<AuthenticatedDownloadService>((ref) {
      final client = ref.watch(apiClientProvider);
      return ApiAuthenticatedDownloadService(client: client);
    });

abstract interface class AuthenticatedDownloadService {
  Future<void> startDownload(
    String endpoint, {
    String? suggestedName,
    bool Function()? isCurrent,
  });
}

class ApiAuthenticatedDownloadService implements AuthenticatedDownloadService {
  const ApiAuthenticatedDownloadService({
    required ApiClient client,
    AuthenticatedDownloadPlatform platform =
        const AuthenticatedDownloadPlatform(),
  }) : _client = client,
       _platform = platform;

  final ApiClient _client;
  final AuthenticatedDownloadPlatform _platform;

  @override
  Future<void> startDownload(
    String endpoint, {
    String? suggestedName,
    bool Function()? isCurrent,
  }) async {
    if (isCurrent != null && !isCurrent()) return;
    final normalized = endpoint.trim();
    if (normalized.isEmpty) {
      throw ArgumentError('Download endpoint is required.');
    }
    final headers = await _client.authenticatedHeadersFor(
      normalized,
      headers: const <String, String>{'Accept': 'application/octet-stream'},
    );
    if (isCurrent != null && !isCurrent()) return;
    await _platform.startDownload(
      uri: _client.resolveUri(normalized),
      headers: headers,
      suggestedName: suggestedName,
      isCurrent: isCurrent,
    );
  }
}
