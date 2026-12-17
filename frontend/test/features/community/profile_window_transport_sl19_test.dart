import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/features/community/data/profile_window_api.dart';
import 'package:aveli/features/community/data/profile_window_model.dart';
import 'profile_window_test_fixtures.dart';

class _Client implements ApiClient {
  _Client(this.raw);
  @override
  final Dio raw;
  @override
  dynamic noSuchMethod(Invocation invocation) =>
      throw StateError('Unexpected API');
}

void main() {
  ProfileWindowApi api({
    int status = 200,
    Object? body,
    bool timeout = false,
    void Function(RequestOptions)? observe,
  }) {
    final dio = Dio(BaseOptions(baseUrl: 'http://profile-window.invalid'));
    addTearDown(dio.close);
    dio.interceptors.add(
      InterceptorsWrapper(
        onRequest: (request, handler) {
          observe?.call(request);
          if (status == 200 && !timeout) {
            handler.resolve(
              Response<Object?>(
                requestOptions: request,
                statusCode: status,
                data: body,
              ),
            );
          } else {
            handler.reject(
              DioException(
                requestOptions: request,
                type: timeout
                    ? DioExceptionType.receiveTimeout
                    : DioExceptionType.badResponse,
                response: timeout
                    ? null
                    : Response<Object?>(
                        requestOptions: request,
                        statusCode: status,
                        data: body,
                      ),
              ),
            );
          }
        },
      ),
    );
    return ProfileWindowApi(_Client(dio));
  }

  test(
    'only the subject window GET is sent and historical labels are preserved',
    () async {
      final requests = <RequestOptions>[];
      final result = await api(
        body: profileWindowFixture(),
        observe: requests.add,
      ).fetch('subject-1');
      expect(requests, hasLength(1));
      expect(requests.single.method, 'GET');
      expect(requests.single.path, '/community/profiles/subject-1/window');
      expect(requests.single.data, isNull);
      expect(result.badges!.map((b) => b.stableKey), [
        'course:10000000-0000-4000-8000-000000000001',
        'course:10000000-0000-4000-8000-000000000002',
        'diploma:AV-2026-000041',
      ]);
      expect(result.badges!.first.title, 'Historisk kurs 1');
      expect(result.badges![1].courseId, result.badges!.first.courseId);
      expect(result.badges!.last.assessmentVersion, 3);
    },
  );

  test('wrong subject response is refused before presentation', () async {
    await expectLater(
      api(body: profileWindowFixture(userId: 'another')).fetch('subject-1'),
      throwsStateError,
    );
  });

  test('canonical UUID response accepts equivalent request spelling', () async {
    const id = 'c4616abf-2ff6-505c-b45d-8ef231fab7fd';
    final result = await api(
      body: profileWindowFixture(userId: id),
    ).fetch(id.toUpperCase());
    expect(result.userId, id);
  });

  for (final status in [404, 410]) {
    test('$status remains neutral with backend presentation', () async {
      await expectLater(
        api(
          status: status,
          body: {
            'detail': {
              'code': status == 404
                  ? 'profile_not_found'
                  : 'profile_window_not_lit',
              'message': 'Backend neutral',
            },
            'presentation': {
              'body': 'Backend neutral',
              'close': 'Backend close',
            },
          },
        ).fetch('subject-1'),
        throwsA(
          isA<ProfileWindowUnavailable>()
              .having((e) => e.body, 'body', 'Backend neutral')
              .having((e) => e.close, 'close', 'Backend close'),
        ),
      );
    });

    test(
      '$status without safe presentation remains neutral without copying detail',
      () async {
        await expectLater(
          api(
            status: status,
            body: {
              'detail': {'message': 'Do not display account details'},
              'presentation': {'body': '', 'close': 4},
            },
          ).fetch('subject-1'),
          throwsA(
            isA<ProfileWindowUnavailable>()
                .having((e) => e.body, 'body', isNull)
                .having((e) => e.close, 'close', isNull),
          ),
        );
      },
    );
  }

  for (final timeout in [false, true]) {
    test(
      '${timeout ? 'timeout' : '500'} is technical, not neutral unavailability',
      () async {
        await expectLater(
          api(status: 500, timeout: timeout).fetch('subject-1'),
          throwsA(isA<DioException>()),
        );
      },
    );
  }

  for (final invalid in [
    'extra profile field',
    'extra presentation field',
    'extra detail field',
    'unknown code',
    'message mismatch',
    'unresolved body',
    'unresolved close',
  ]) {
    test(
      '404 $invalid uses neutral bootstrap instead of response words',
      () async {
        final detail = <String, Object?>{
          'code': 'profile_not_found',
          'message': 'Backend neutral',
        };
        final presentation = <String, Object?>{
          'body': 'Backend neutral',
          'close': 'Backend close',
        };
        final body = <String, Object?>{
          'detail': detail,
          'presentation': presentation,
        };
        switch (invalid) {
          case 'extra profile field':
            body['display_name'] = 'Private person';
          case 'extra presentation field':
            presentation['name'] = 'Private person';
          case 'extra detail field':
            detail['information_status'] = 'missing';
          case 'unknown code':
            detail['code'] = 'person_not_informed';
          case 'message mismatch':
            detail['message'] = 'Another message';
          case 'unresolved body':
            detail['message'] = 'Profil {name}';
            presentation['body'] = 'Profil {name}';
          case 'unresolved close':
            presentation['close'] = '{close}';
        }
        await expectLater(
          api(status: 404, body: body).fetch('subject-1'),
          throwsA(
            isA<ProfileWindowUnavailable>()
                .having((e) => e.body, 'body', isNull)
                .having((e) => e.close, 'close', isNull),
          ),
        );
      },
    );
  }

  test('anonymous tombstone cannot carry earlier personal sections', () {
    for (final field in ['photo_url', 'bio', 'teacher', 'badges']) {
      final payload = profileWindowFixture(anonymized: true);
      payload[field] = switch (field) {
        'teacher' => <String, Object?>{},
        'badges' => <Object?>[],
        _ => 'old personal fact',
      };
      expect(
        () => ProfileWindow.fromResponse(payload),
        throwsStateError,
        reason: field,
      );
    }
  });

  test(
    'missing required presentation cannot project person facts into a broken view',
    () {
      for (final id in [
        ProfileWindowTextIds.close,
        ProfileWindowTextIds.selfHint,
        ProfileWindowTextIds.badgesTitle,
      ]) {
        final payload = profileWindowFixture(self: true);
        final bundle = (payload['text_bundles'] as List).single as Map;
        (bundle['texts'] as Map).remove(id);
        expect(
          () => ProfileWindow.fromResponse(payload),
          throwsStateError,
          reason: id,
        );
      }
    },
  );

  for (final invalid in ['blank', 'placeholder', 'missing identity']) {
    test(
      'required static window text refuses $invalid without changing authored fields',
      () {
        final payload = profileWindowFixture(self: true);
        final bundle = (payload['text_bundles'] as List).single as Map;
        if (invalid == 'missing identity') {
          bundle.remove('hash');
        } else {
          (bundle['texts'] as Map)[ProfileWindowTextIds.selfHint] =
              invalid == 'blank' ? '   ' : 'Så visas {name}.';
        }
        expect(() => ProfileWindow.fromResponse(payload), throwsStateError);
        final valid = profileWindowFixture(name: '{författat namn}')
          ..['bio'] = 'Presentation {skriven av personen}';
        final parsed = ProfileWindow.fromResponse(valid);
        expect(parsed.displayName, '{författat namn}');
        expect(parsed.bio, 'Presentation {skriven av personen}');
      },
    );
  }
}
