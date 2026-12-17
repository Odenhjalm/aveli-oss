import 'dart:convert';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/domain/models/entry_state.dart';


const _presentedTextVersion = 'profile-window-v1-pre_activation-20260923';

class _FakeTokenStorage implements TokenStorage {
  @override
  Future<void> clear({int? expectedSessionRevision}) async {}

  @override
  Future<String?> readAccessToken() async => 'access-token';

  @override
  Future<String?> readRefreshToken() async => 'refresh-token';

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

class _RecordingAdapter implements HttpClientAdapter {
  final requests = <RequestOptions>[];

  @override
  void close({bool force = false}) {}

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<List<int>>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    requests.add(options);
    return ResponseBody.fromString(
      jsonEncode({
        'user_id': 'user-1',
        'email': 'demo-591afc3@example.invalid',
        'display_name': 'Aveli',
        'created_at': '2026-09-24T10:00:00Z',
        'updated_at': '2026-09-24T10:00:00Z',
      }),
      200,
      headers: {
        Headers.contentTypeHeader: ['application/json'],
      },
    );
  }
}

void main() {
  late _RecordingAdapter adapter;
  late AuthController controller;

  setUp(() {
    final tokens = _FakeTokenStorage();
    final client = ApiClient(baseUrl: 'http://localhost', tokenStorage: tokens);
    adapter = _RecordingAdapter();
    client.raw.httpClientAdapter = adapter;
    final observer = AuthHttpObserver();
    controller = AuthController(
      AuthRepository(client, tokens),
      observer,
      loadEntryState: () async => const EntryState(
        canEnterApp: true,
        onboardingState: 'completed',
        onboardingCompleted: true,
        membershipActive: true,
        needsOnboarding: false,
        needsPayment: false,
        role: 'learner',
      ),
    );
    addTearDown(controller.dispose);
    addTearDown(observer.dispose);
  });

  Map<String, dynamic> createProfileBody() {
    final posts = adapter.requests
        .where(
          (request) =>
              request.path.endsWith(ApiPaths.authOnboardingCreateProfile),
        )
        .toList();
    expect(posts, hasLength(1));
    expect(posts.single.method, 'POST');
    return Map<String, dynamic>.from(posts.single.data as Map);
  }

  test(
    'the presented notice identity reaches the create-profile request',
    () async {
      await controller.createProfile(
        displayName: 'Aveli',
        profileNoticeTextVersion: _presentedTextVersion,
      );

      final body = createProfileBody();
      expect(body['display_name'], 'Aveli');
      expect(body['profile_notice_text_version'], _presentedTextVersion);
      expect(controller.state.profile?.id, 'user-1');
    },
  );

  test(
    'no presented notice sends no identity, not an empty or null one',
    () async {
      await controller.createProfile(displayName: 'Aveli');

      final body = createProfileBody();
      expect(body['display_name'], 'Aveli');
      expect(body.containsKey('profile_notice_text_version'), isFalse);
    },
  );
}
