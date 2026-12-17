import 'dart:async';
import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/features/practice/recipient/recipient_models.dart';
import 'package:aveli/features/practice/recipient/recipient_repository.dart';
import 'recipient_models_test.dart' show recipientFixture, recipientData;

class RecipientHarness {
  RecipientHarness(this.reply) {
    client.interceptors.add(
      InterceptorsWrapper(
        onRequest: (request, handler) async {
          requests.add(request);
          try {
            final (body, status) = await reply(request);
            final response = Response<Object?>(
              requestOptions: request,
              data: body,
              statusCode: status,
            );
            if (status >= 400) {
              handler.reject(
                DioException(
                  requestOptions: request,
                  response: response,
                  type: DioExceptionType.badResponse,
                ),
              );
            } else {
              handler.resolve(response);
            }
          } on Object catch (e) {
            handler.reject(
              DioException(
                requestOptions: request,
                error: e,
                type: DioExceptionType.receiveTimeout,
              ),
            );
          }
        },
      ),
    );
  }
  final FutureOr<(Object?, int)> Function(RequestOptions) reply;
  final client = Dio(BaseOptions(baseUrl: 'https://synthetic.invalid'));
  final requests = <RequestOptions>[];
  RecipientRepository get repository => RecipientRepository(client);
}

RecipientAction responseAction(String kind) => RecipientResponse.fromResponse(
  recipientData(kind == 'respond' ? 'response_empty' : 'response_submitted'),
).actions.singleWhere((action) => action.kind == kind);

void main() {
  test(
    'actual invitation member bundle and recipient bundle parse with exact targets and no-store',
    () async {
      final h = RecipientHarness(
        (r) => (
          recipientFixture(
            r.path.contains('/invitations/') ? 'invitation' : 'booking',
          ),
          200,
        ),
      );
      final invite = await h.repository.invitation(
        'opaque/?%',
        rebooksBookingRef: 'own-ref',
      );
      expect(invite.text.identities.keys, contains('practice.member.v1'));
      expect(h.requests.single.path, '/practice/invitations/opaque%2F%3F%25');
      expect(h.requests.single.queryParameters, {
        'rebooks_booking_ref': 'own-ref',
      });
      final booking = await h.repository.booking(
        recipientData('booking')['booking_ref'] as String,
      );
      expect(booking.text.identities.keys, contains('practice.recipient.v1'));
      expect(
        h.requests.every((r) => r.headers['Cache-Control'] == 'no-store'),
        isTrue,
      );
    },
  );

  test(
    'command payload has exact body, no invented consent, and Unicode scalar limit',
    () {
      final command = RecipientCommand.fromAction(
        responseAction('respond'),
        held: false,
        recommends: true,
        note: '🦉' * 500,
      );
      expect(command.body.keys.toSet(), {
        'command_id',
        'held_as_booked',
        'recommends_provider',
        'not_family_attestation',
        'note',
      });
      expect(command.body['not_family_attestation'], isFalse);
      expect(command.toString(), 'RecipientCommand');
      expect(
        () => RecipientCommand.fromAction(
          responseAction('respond'),
          held: true,
          recommends: true,
          note: '🦉' * 501,
        ),
        throwsA(isA<RecipientFailure>()),
      );
      expect(
        () => RecipientCommand.fromAction(
          responseAction('respond'),
          held: null,
          recommends: true,
        ),
        throwsA(isA<RecipientFailure>()),
      );
    },
  );

  test(
    'correction, withdrawal and note-only preserve their separate canonical schemas',
    () {
      final correction = RecipientCommand.fromAction(
        responseAction('correct_response'),
        held: false,
        recommends: false,
        expectedNoteRevision: 'revision',
      );
      final note = RecipientCommand.fromAction(
        responseAction('edit_note'),
        note: 'private',
        expectedNoteRevision: 'revision',
      );
      final withdrawal = RecipientCommand.fromAction(
        responseAction('withdraw_response'),
      );
      expect(correction.body['kind'], 'replace');
      expect(note.body.keys.toSet(), {
        'command_id',
        'kind',
        'expected_response_ref',
        'expected_note_revision_ref',
        'note',
      });
      expect(withdrawal.body.keys.toSet(), {
        'command_id',
        'kind',
        'expected_response_ref',
      });
      expect(withdrawal.body['kind'], 'withdraw');
    },
  );

  test(
    'ambiguous timeout retains identical command id and payload on explicit retry',
    () async {
      var calls = 0;
      final h = RecipientHarness((r) {
        if (calls++ == 0) throw StateError('private body');
        return (recipientFixture('training_receipt'), 200);
      });
      final command = RecipientCommand.fromAction(
        responseAction('respond'),
        held: true,
        recommends: true,
        note: 'private',
      );
      await expectLater(
        h.repository.send(command),
        throwsA(isA<RecipientUnknownOutcome>()),
      );
      final result = await h.repository.send(command);
      expect(result.data, isA<RecipientReceipt>());
      expect(h.requests[0].data, h.requests[1].data);
      expect(h.requests[0].path, h.requests[1].path);
    },
  );

  test(
    'malformed success remains unknown rather than a fresh command',
    () async {
      final h = RecipientHarness(
        (r) => ({'data': {}, 'text_bundles': []}, 200),
      );
      final command = RecipientCommand.fromAction(
        responseAction('respond'),
        held: true,
        recommends: true,
      );
      await expectLater(
        h.repository.send(command),
        throwsA(isA<RecipientUnknownOutcome>()),
      );
      expect(h.requests, hasLength(1));
    },
  );

  test(
    'command 404 is a read refusal and never permission to issue another write',
    () async {
      final h = RecipientHarness(
        (r) => (
          {
            'detail': {
              'code': 'practice_not_found',
              'facts': {},
              'message': 'Syntetisk vägran.',
            },
          },
          404,
        ),
      );
      await expectLater(
        h.repository.command('opaque-command'),
        throwsA(
          isA<RecipientFailure>().having(
            (e) => e.code,
            'code',
            'practice_not_found',
          ),
        ),
      );
      expect(h.requests.single.method, 'GET');
    },
  );

  test(
    'only complete facts-free refusal text crosses transport boundary; 401/403 are entry denied',
    () async {
      for (final status in [401, 403]) {
        final h = RecipientHarness(
          (r) => (
            {
              'detail': {
                'code': 'practice_not_found',
                'facts': {},
                'message': 'Syntetisk vägran.',
              },
            },
            status,
          ),
        );
        await expectLater(
          h.repository.booking('own'),
          throwsA(
            isA<RecipientFailure>()
                .having((e) => e.entryDenied, 'entry', true)
                .having((e) => e.message, 'message', 'Syntetisk vägran.'),
          ),
        );
      }
      final h = RecipientHarness(
        (r) => (
          {
            'detail': {
              'code': 'practice_not_found',
              'facts': {'note': 'private'},
              'message': 'private',
            },
          },
          409,
        ),
      );
      await expectLater(
        h.repository.booking('own'),
        throwsA(
          isA<RecipientFailure>().having(
            (e) => e.message,
            'private message removed',
            isNull,
          ),
        ),
      );
    },
  );

  test(
    'wrong wire bundle or malformed closed DTO produces controlled technical read failure',
    () async {
      final h = RecipientHarness((r) => (recipientFixture('invitation'), 200));
      await expectLater(
        h.repository.booking('own'),
        throwsA(
          isA<RecipientFailure>().having((e) => e.technical, 'technical', true),
        ),
      );
    },
  );
  test(
    'well-formed other booking, response, receipt and command identities fail closed',
    () async {
      for (final key in [
        'booking',
        'response_empty',
        'pending_receipt',
        'accept_command',
      ]) {
        final h = RecipientHarness((r) => (recipientFixture(key), 200));
        final Future<Object?> read = switch (key) {
          'booking' => h.repository.booking('different-target'),
          'response_empty' => h.repository.response('different-target'),
          'pending_receipt' => h.repository.receipt('different-target'),
          _ => h.repository.command('different-target'),
        };
        await expectLater(
          read,
          throwsA(
            isA<RecipientFailure>().having(
              (e) => e.technical,
              'target mismatch',
              true,
            ),
          ),
        );
      }
    },
  );
}
