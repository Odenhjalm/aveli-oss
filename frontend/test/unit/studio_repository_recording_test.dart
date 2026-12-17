import 'dart:convert';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/features/studio/data/studio_models.dart';
import 'package:aveli/features/studio/data/studio_repository.dart';

void main() {
  test('Recording decoder accepts the complete canonical surface', () {
    const statuses = <String>{
      'available',
      'unavailable',
      'starting',
      'recording',
      'stopping',
      'finalizing',
      'completed',
      'failed',
      'cancelled',
      'support_required',
    };

    for (final status in statuses) {
      final result = StudioClassroomRecordingControlResult.fromResponse(
        _recordingResponse(status: status),
      );

      expect(result.recordingStatus, status);
      expect(result.classroomId, 'classroom-1');
      expect(result.gatheringId, 'gathering-1');
    }
  });

  test('Recording decoder accepts only canonical teacher actions', () {
    const actions = <String>{
      'start_recording',
      'retry_recording',
      'stop_recording',
      'withdraw_recording',
    };

    final result = StudioClassroomRecordingControlResult.fromResponse(
      _recordingResponse(status: 'starting', allowedActions: actions.toList()),
    );

    expect(result.allowedActions, actions.toList());
  });

  test('Recording decoder rejects every legacy status and action', () {
    for (final status in const <String>{
      'recording_enabled',
      'recording_disabled',
      'recording_start_requested',
      'recording_active',
      'recording_stop_requested',
      'recording_stopped',
      'recording_start_failed',
      'recording_stop_failed',
    }) {
      expect(
        () => StudioClassroomRecordingControlResult.fromResponse(
          _recordingResponse(status: status),
        ),
        throwsStateError,
        reason: status,
      );
    }

    for (final action in const <String>{
      'enable_recording',
      'disable_recording',
    }) {
      expect(
        () => StudioClassroomRecordingControlResult.fromResponse(
          _recordingResponse(
            status: 'available',
            allowedActions: <String>[action],
          ),
        ),
        throwsStateError,
        reason: action,
      );
    }
  });

  test('Recording decoder rejects provider and storage authority leakage', () {
    for (final leakage in <Map<String, Object?>>[
      <String, Object?>{'provider_egress_id': 'EG_private'},
      <String, Object?>{'attempt_id': 'attempt-private'},
      <String, Object?>{'output_descriptor': 'descriptor-private'},
      <String, Object?>{'storage_path': 'recordings/private/output.mp4'},
      <String, Object?>{
        'signed_url': 'https://storage.example/private.mp4?token=private',
      },
    ]) {
      final response = _recordingResponse(status: 'recording');
      final recording = Map<String, Object?>.from(
        response['recording']! as Map,
      );
      response['recording'] = <String, Object?>{...recording, ...leakage};

      expect(
        () => StudioClassroomRecordingControlResult.fromResponse(response),
        throwsStateError,
        reason: leakage.keys.single,
      );
    }
  });

  test(
    'Recording repository uses only canonical status and intent routes',
    () async {
      final adapter = _RecordingAdapter((options) {
        final action = options.path.split('/').last;
        final status = switch ((options.method.toUpperCase(), action)) {
          ('GET', 'recording') => 'available',
          ('POST', 'start') => 'starting',
          ('POST', 'stop') => 'stopping',
          ('POST', 'retry') => 'starting',
          ('POST', 'withdraw') => 'cancelled',
          _ => 'unavailable',
        };
        return _jsonResponse(_recordingResponse(status: status));
      });
      final client = ApiClient(
        baseUrl: 'https://api.test',
        tokenStorage: const _FakeTokenStorage(),
      );
      client.raw.httpClientAdapter = adapter;
      final repository = StudioRepository(client: client);

      final fetched = await repository.fetchRecordingControlStatus(
        classroomId: 'classroom-1',
        gatheringId: 'gathering-1',
      );
      final started = await repository.startRecording(
        classroomId: 'classroom-1',
        gatheringId: 'gathering-1',
        requestId: 'start-1',
        reasonCode: 'teacher_recording_start',
      );
      final stopped = await repository.stopRecording(
        classroomId: 'classroom-1',
        gatheringId: 'gathering-1',
        requestId: 'stop-1',
        reasonCode: 'teacher_recording_stop',
      );
      final retried = await repository.retryRecording(
        classroomId: 'classroom-1',
        gatheringId: 'gathering-1',
        requestId: 'retry-1',
        reasonCode: 'teacher_recording_retry',
      );
      final withdrawn = await repository.withdrawRecording(
        classroomId: 'classroom-1',
        gatheringId: 'gathering-1',
        requestId: 'withdraw-1',
        reasonCode: 'teacher_recording_withdraw',
      );

      expect(fetched.recordingStatus, 'available');
      expect(started.recordingStatus, 'starting');
      expect(stopped.recordingStatus, 'stopping');
      expect(retried.recordingStatus, 'starting');
      expect(withdrawn.recordingStatus, 'cancelled');
      expect(adapter.requests.map((request) => request.path), <String>[
        '/studio/classrooms/classroom-1/gatherings/gathering-1/recording',
        '/studio/classrooms/classroom-1/gatherings/gathering-1/recording/start',
        '/studio/classrooms/classroom-1/gatherings/gathering-1/recording/stop',
        '/studio/classrooms/classroom-1/gatherings/gathering-1/recording/retry',
        '/studio/classrooms/classroom-1/gatherings/gathering-1/recording/withdraw',
      ]);
      expect(adapter.requests.map((request) => request.method.toUpperCase()), [
        'GET',
        'POST',
        'POST',
        'POST',
        'POST',
      ]);
      for (final request in adapter.requests.skip(1)) {
        final payload = Map<String, Object?>.from(request.data! as Map);
        expect(
          payload.keys,
          containsAll(<String>['request_id', 'reason_code']),
        );
        expect(payload.keys, isNot(contains('provider')));
        expect(payload.keys, isNot(contains('recording_status')));
      }
    },
  );
}

Map<String, Object?> _recordingResponse({
  required String status,
  List<String> allowedActions = const <String>[],
}) {
  return <String, Object?>{
    'recording': <String, Object?>{
      'classroom_id': 'classroom-1',
      'gathering_id': 'gathering-1',
      'recording_status': status,
      'reason_code': 'recording.$status',
    },
    'allowed_actions': allowedActions,
  };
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
    Stream<Uint8List>? requestStream,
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
    headers: <String, List<String>>{
      Headers.contentTypeHeader: <String>[Headers.jsonContentType],
    },
  );
}
