import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/shared/download/authenticated_download_platform.dart';
import 'package:aveli/shared/download/authenticated_download_service.dart';
import 'package:aveli/shared/download/authenticated_download_failure.dart';

class _FakeTokenStorage implements TokenStorage {
  const _FakeTokenStorage(this.token);

  final String token;

  @override
  Future<void> clear({int? expectedSessionRevision}) async {}

  @override
  Future<String?> readAccessToken() async => token;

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

class _RecordingDownloadPlatform implements AuthenticatedDownloadPlatform {
  Uri? uri;
  Map<String, String>? headers;
  String? suggestedName;
  bool Function()? isCurrent;

  @override
  Future<void> startDownload({
    required Uri uri,
    required Map<String, String> headers,
    String? suggestedName,
    bool Function()? isCurrent,
  }) async {
    this.uri = uri;
    this.headers = headers;
    this.suggestedName = suggestedName;
    this.isCurrent = isCurrent;
  }
}

class _DelayedTokenStorage extends _FakeTokenStorage {
  _DelayedTokenStorage(super.token);
  final started = Completer<void>(), resume = Completer<void>();
  @override
  Future<String?> readAccessToken() async {
    if (!started.isCompleted) started.complete();
    await resume.future;
    return token;
  }
}

void main() {
  for (final status in [401, 403, 404, 410]) {
    test(
      'native byte HTTP $status is a typed denial without retaining its body',
      () async {
        final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
        try {
          final incoming = server.first;
          final transfer = const AuthenticatedDownloadPlatform().startDownload(
            uri: Uri.parse('http://127.0.0.1:${server.port}/synthetic.pdf'),
            headers: const {},
          );
          final expected = expectLater(
            transfer,
            throwsA(
              isA<AuthenticatedDownloadFailure>()
                  .having((e) => e.statusCode, 'status', status)
                  .having((e) => e.denied, 'denied', true),
            ),
          );
          final request = await incoming;
          request.response.statusCode = status;
          request.response.write(
            'Synthetic refusal payload must not be retained.',
          );
          await request.response.close();
          await expected;
        } finally {
          await server.close(force: true);
        }
      },
    );
  }
  test(
    'scope lost during header lookup never starts the file request',
    () async {
      final storage = _DelayedTokenStorage(_jwtWithExpSeconds(4102444800));
      final platform = _RecordingDownloadPlatform();
      final service = ApiAuthenticatedDownloadService(
        client: ApiClient(
          baseUrl: 'https://api.example.test',
          tokenStorage: storage,
        ),
        platform: platform,
      );
      var live = true;
      final pending = service.startDownload(
        '/private/material/content',
        isCurrent: () => live,
      );
      await storage.started.future;
      live = false;
      storage.resume.complete();
      await pending;
      expect(platform.uri, isNull);
    },
  );
  test(
    'scope callback reaches the final platform guard without freezing its value',
    () async {
      final platform = _RecordingDownloadPlatform();
      final service = ApiAuthenticatedDownloadService(
        client: ApiClient(
          baseUrl: 'https://api.example.test',
          tokenStorage: _FakeTokenStorage(_jwtWithExpSeconds(4102444800)),
        ),
        platform: platform,
      );
      var live = true;
      await service.startDownload(
        '/private/material/content',
        isCurrent: () => live,
      );
      expect(platform.isCurrent?.call(), true);
      live = false;
      expect(platform.isCurrent?.call(), false);
    },
  );
  test(
    'native delayed bytes are discarded before any save dialog after scope loss',
    () async {
      final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
      var live = true;
      try {
        final request = server.first;
        final transfer = const AuthenticatedDownloadPlatform().startDownload(
          uri: Uri.parse('http://127.0.0.1:${server.port}/synthetic.pdf'),
          headers: const {},
          isCurrent: () => live,
        );
        final incoming = await request.timeout(const Duration(seconds: 5));
        live = false;
        incoming.response.headers.contentType = ContentType(
          'application',
          'pdf',
        );
        incoming.response.add(utf8.encode('%PDF-synthetic-test-bytes'));
        await incoming.response.close();
        await transfer.timeout(const Duration(seconds: 5));
      } finally {
        await server.close(force: true);
      }
    },
  );
  test(
    'starts an authenticated platform download for backend endpoints',
    () async {
      final platform = _RecordingDownloadPlatform();
      final client = ApiClient(
        baseUrl: 'https://api.example.test',
        tokenStorage: _FakeTokenStorage(_jwtWithExpSeconds(4102444800)),
      );
      final service = ApiAuthenticatedDownloadService(
        client: client,
        platform: platform,
      );

      await service.startDownload(
        '/classrooms/classroom-1/course-material/material-1/download',
        suggestedName: 'Workbook',
      );

      expect(
        platform.uri,
        Uri.parse(
          'https://api.example.test/classrooms/classroom-1/course-material/material-1/download',
        ),
      );
      expect(platform.headers?['Accept'], 'application/octet-stream');
      expect(platform.headers?['Authorization'], startsWith('Bearer '));
      expect(platform.suggestedName, 'Workbook');
    },
  );
}

String _jwtWithExpSeconds(int expSeconds) {
  final header = base64Url.encode(utf8.encode(json.encode({'alg': 'HS256'})));
  final payload = base64Url.encode(
    utf8.encode(json.encode({'exp': expSeconds})),
  );
  return '$header.$payload.signature';
}
