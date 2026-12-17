import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/classrooms/data/classroom_entry_view_repository.dart';
import 'package:aveli/features/classrooms/presentation/classroom_page.dart';

void main() {
  group('replay playback uri', () {
    test('appends the proof as the gate\'s own query parameter', () {
      final uri = replayPlaybackUriFor(
        base: Uri.parse('https://api.test/classrooms/c/replay/r/media'),
        token: 'proof-fixture',
      );
      expect(uri.toString(), 'https://api.test/classrooms/c/replay/r/media?replay_token=proof-fixture');
    });

    test('keeps an existing query and puts the proof last', () {
      final uri = replayPlaybackUriFor(
        base: Uri.parse('https://api.test/classrooms/c/replay/r/media?member=m1'),
        token: 'proof-fixture',
      );
      expect(uri.queryParameters['member'], 'm1');
      expect(uri.queryParameters['replay_token'], 'proof-fixture');
    });
  });

  group('replay item parsing', () {
    test('reads the proof when present and parses without it', () {
      final json = <String, dynamic>{
        'replay_id': 'replay-1',
        'recording_artifact_id': 'artifact-1',
        'title': 'First Replay',
        'description': null,
        'display_order': 0,
        'media_asset_id': 'media-1',
        'media_type': 'video',
        'playback_endpoint': '/classrooms/c/replay/replay-1/media',
        'published_at': '2026-09-01T09:00:00Z',
      };
      expect(ClassroomReplayItem.fromJson(json).playbackToken, isNull);
      expect(
        ClassroomReplayItem.fromJson({...json, 'playback_token': 'proof-fixture'})
            .playbackToken,
        'proof-fixture',
      );
    });
  });

  group('replay open failure wording', () {
    DioException failure({int? statusCode}) {
      final request = RequestOptions(
        path: '/classrooms/c/replay/r/media?replay_token=proof-fixture-in-url',
      );
      return DioException(
        requestOptions: request,
        response: statusCode == null
            ? null
            : Response<Object?>(requestOptions: request, statusCode: statusCode),
        type: statusCode == null
            ? DioExceptionType.connectionError
            : DioExceptionType.badResponse,
      );
    }

    test('401 asks for a new login', () {
      expect(
        replayOpenFailureMessageForTesting(failure(statusCode: 401)),
        'Du behöver logga in igen för att se återblicken.',
      );
    });

    test('403 and 404 say not available, without saying why', () {
      for (final code in [403, 404]) {
        expect(
          replayOpenFailureMessageForTesting(failure(statusCode: code)),
          'Återblicken är inte tillgänglig för dig just nu.',
        );
      }
    });

    test('a missing response names the connection', () {
      expect(
        replayOpenFailureMessageForTesting(failure()),
        'Återblicken kunde inte hämtas – kontrollera uppkopplingen och '
        'försök igen.',
      );
    });

    test('an unclassified failure keeps the plain sentence', () {
      expect(
        replayOpenFailureMessageForTesting(StateError('anything')),
        'Återblicken kunde inte öppnas.',
      );
    });

    test('no message ever carries the url or the proof it holds', () {
      for (final error in [
        failure(statusCode: 401),
        failure(statusCode: 404),
        failure(statusCode: 500),
        failure(),
      ]) {
        final message = replayOpenFailureMessageForTesting(error);
        expect(message, isNot(contains('proof-fixture-in-url')));
        expect(message, isNot(contains('replay_token')));
        expect(message, isNot(contains('/classrooms/')));
      }
    });
  });
}
