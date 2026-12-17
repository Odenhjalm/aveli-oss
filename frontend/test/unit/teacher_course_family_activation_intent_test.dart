import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/features/studio/data/studio_repository.dart';

void main() {
  test(
    'submits only canonical active activation intent and family target',
    () async {
      late RequestOptions captured;
      final client = ApiClient(
        baseUrl: 'http://127.0.0.1:1',
        tokenStorage: const _FakeTokenStorage(),
      );
      client.raw.httpClientAdapter = _RecordingAdapter((options) {
        captured = options;
        return ResponseBody.fromString(
          jsonEncode({
            'classroom': {
              'classroom_id': 'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
              'course_group_id': 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
              'course_id': null,
              'lesson_id': null,
              'classroom_status': 'active',
            },
          }),
          201,
          headers: {
            Headers.contentTypeHeader: [Headers.jsonContentType],
          },
        );
      });
      final repository = StudioRepository(client: client);

      final result = await repository.activateCourseFamilyClassroom(
        courseFamilyId: 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
      );

      expect(captured.method, 'POST');
      expect(captured.path, '/studio/classrooms');
      expect(captured.data, {
        'course_group_id': 'bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb',
        'classroom_status': 'active',
      });
      expect(
        result.classroom.classroomId,
        'aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa',
      );
      expect(result.classroom.classroomStatus, 'active');
    },
  );
}

final class _RecordingAdapter implements HttpClientAdapter {
  const _RecordingAdapter(this.handler);

  final ResponseBody Function(RequestOptions options) handler;

  @override
  void close({bool force = false}) {}

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    return handler(options);
  }
}

final class _FakeTokenStorage extends TokenStorage {
  const _FakeTokenStorage();

  @override
  Future<String?> readAccessToken() async => 'access-token';

  @override
  Future<String?> readRefreshToken() async => 'refresh-token';
}
