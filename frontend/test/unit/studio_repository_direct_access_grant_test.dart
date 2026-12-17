import 'dart:convert';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/features/studio/data/studio_models.dart';
import 'package:aveli/features/studio/data/studio_repository.dart';

void main() {
  test('createDirectAccessGrant posts canonical backend payload', () async {
    final adapter = _RecordingAdapter((options) {
      expect(options.path, '/studio/direct-access-grants');
      expect(options.method, 'POST');
      return _jsonResponse(<String, Object?>{
        'status': 'succeeded',
        'request_id': 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
        'audit_event_id': 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
        'target_user_id': 'cccccccc-cccc-4ccc-8ccc-cccccccccccc',
        'target_email': 'demo-b6e346d@example.invalid',
        'membership_result': <String, Object?>{
          'status': 'created',
          'membership_id': 'dddddddd-dddd-4ddd-8ddd-dddddddddddd',
          'source': 'teacher_manual_grant',
          'expires_at': '2026-09-05T00:00:00Z',
        },
        'requested_courses': <String>['11111111-1111-4111-8111-111111111111'],
        'requested_families': <String>['22222222-2222-4222-8222-222222222222'],
        'expanded_courses': <String>[
          '11111111-1111-4111-8111-111111111111',
          '33333333-3333-4333-8333-333333333333',
        ],
        'created_enrollments': <Object?>[
          <String, Object?>{
            'course_id': '11111111-1111-4111-8111-111111111111',
            'enrollment_id': 'eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee',
          },
        ],
        'existing_enrollments': <Object?>[
          <String, Object?>{
            'course_id': '33333333-3333-4333-8333-333333333333',
            'enrollment_id': 'ffffffff-ffff-4fff-8fff-ffffffffffff',
            'source': 'purchase',
          },
        ],
      });
    });
    final client = ApiClient(
      baseUrl: 'https://api.test',
      tokenStorage: const _FakeTokenStorage(),
    );
    client.raw.httpClientAdapter = adapter;
    final repo = StudioRepository(client: client);

    final response = await repo.createDirectAccessGrant(
      const DirectAccessGrantRequest(
        clientRequestId: '99999999-9999-4999-8999-999999999999',
        email: 'demo-b6e346d@example.invalid',
        courseIds: <String>['11111111-1111-4111-8111-111111111111'],
        courseFamilyIds: <String>['22222222-2222-4222-8222-222222222222'],
        membershipDurationDays: 90,
        reason: 'manual correction',
        note: 'support note',
      ),
    );

    expect(response.status, 'succeeded');
    expect(response.requestId, 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa');
    expect(response.auditEventId, 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb');
    expect(response.targetEmail, 'demo-b6e346d@example.invalid');
    expect(response.membershipResult.status, 'created');
    expect(response.createdEnrollments, hasLength(1));
    expect(response.existingEnrollments.single.source, 'purchase');
    expect(response.expandedCourses, hasLength(2));

    expect(adapter.requests, hasLength(1));
    expect(Map<String, Object?>.from(adapter.requests.single.data as Map), {
      'client_request_id': '99999999-9999-4999-8999-999999999999',
      'email': 'demo-b6e346d@example.invalid',
      'course_ids': <String>['11111111-1111-4111-8111-111111111111'],
      'course_family_ids': <String>['22222222-2222-4222-8222-222222222222'],
      'membership_duration_days': 90,
      'reason': 'manual correction',
      'note': 'support note',
    });
  });

  test('DirectAccessGrantResponse accepts idempotent replay', () {
    final response = DirectAccessGrantResponse.fromResponse(<String, Object?>{
      'status': 'idempotent_replay',
      'request_id': 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
      'audit_event_id': 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
      'target_user_id': 'cccccccc-cccc-4ccc-8ccc-cccccccccccc',
      'target_email': null,
      'membership_result': <String, Object?>{
        'status': 'not_requested',
        'membership_id': null,
        'source': null,
        'expires_at': null,
      },
      'requested_courses': <String>[],
      'requested_families': <String>[],
      'expanded_courses': <String>[],
      'created_enrollments': <Object?>[],
      'existing_enrollments': <Object?>[],
    });

    expect(response.isIdempotentReplay, isTrue);
    expect(response.membershipResult.status, 'not_requested');
  });
}

class _FakeTokenStorage implements TokenStorage {
  const _FakeTokenStorage();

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

class _RecordingAdapter implements HttpClientAdapter {
  _RecordingAdapter(this._handler);

  final ResponseBody Function(RequestOptions options) _handler;
  final List<RequestOptions> requests = <RequestOptions>[];

  @override
  void close({bool force = false}) {}

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<List<int>>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    requests.add(options);
    return _handler(options);
  }
}

ResponseBody _jsonResponse(Object? body) {
  return ResponseBody.fromString(
    jsonEncode(body),
    200,
    headers: {
      Headers.contentTypeHeader: <String>['application/json'],
    },
  );
}
