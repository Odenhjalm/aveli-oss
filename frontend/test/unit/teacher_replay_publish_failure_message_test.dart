import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/studio/presentation/teacher_classroom_page.dart';

DioException _refusal(Object? data, {int statusCode = 409}) {
  final request = RequestOptions(path: '/studio/classrooms/x/replays/y/publish');
  return DioException(
    requestOptions: request,
    response: Response<Object?>(
      requestOptions: request,
      statusCode: statusCode,
      data: data,
    ),
  );
}

DioException _reason(String code, {int statusCode = 409}) =>
    _refusal(<String, Object?>{'detail': code}, statusCode: statusCode);

void main() {
  group('replay publish failure messages', () {
    test('already published is stated as the state it is, not as an error', () {
      final message = replayPublishFailureMessageForTesting(
        _reason('replay_publication_not_hidden'),
      );

      expect(message, 'Återblicken är redan publicerad och syns för eleverna.');
      expect(message.toLowerCase(), isNot(contains('inte')));
      expect(message.toLowerCase(), isNot(contains('fel')));
    });

    test('media not ready says not her fault and that retrying helps', () {
      expect(
        replayPublishFailureMessageForTesting(
          _reason('replay_publication_media_not_ready'),
        ),
        'Inspelningen är inte färdig än – det är inte något du gjort. '
        'Försök igen om en stund.',
      );
    });

    test('a live closure suffix reaches the not-closed branch by prefix', () {
      expect(
        replayPublishFailureMessageForTesting(
          _reason(
            'replay_publication_live_not_closed:session_lifecycle_is_not_ended',
          ),
        ),
        'Återblicken kunde inte publiceras än – lektionen är inte helt '
        'avslutad. Det är inte något du gjort. Försök igen om en stund.',
      );
    });

    test('an unresolved reconciliation does not advise a retry', () {
      final message = replayPublishFailureMessageForTesting(
        _reason('replay_publication_unresolved_reconciliation'),
      );

      expect(
        message,
        'Ett olöst läge håller kvar återblicken. Det behöver ses över '
        'innan den kan publiceras – att försöka igen hjälper tyvärr inte.',
      );
      expect(message, isNot(contains('Försök igen')));
    });

    test('both source-binding refusals say technical, not hers, no retry', () {
      const expected =
          'Återblicken kunde inte publiceras – det är ett tekniskt fel i '
          'inspelningens härkomst, inte något du gjort. Att försöka igen '
          'löser det tyvärr inte.';
      expect(
        replayPublishFailureMessageForTesting(
          _reason('replay_publication_source_binding_missing'),
        ),
        expected,
      );
      expect(
        replayPublishFailureMessageForTesting(
          _reason('replay_publication_source_binding_conflict'),
        ),
        expected,
      );
    });

    test('a policy list suffix reaches the policy branch by prefix', () {
      expect(
        replayPublishFailureMessageForTesting(
          _reason('replay_publication_policy_not_permitted:x,y'),
        ),
        'En spärr håller kvar återblicken, så den kan inte publiceras '
        'just nu.',
      );
    });

    test('a replay outside the classroom asks for a reload', () {
      expect(
        replayPublishFailureMessageForTesting(
          _reason(
            'teacher_replay_publication_replay_not_in_classroom',
            statusCode: 404,
          ),
        ),
        'Återblicken hör inte till det här klassrummet. Ladda om sidan '
        'och försök igen.',
      );
    });

    test('an unclassified failure keeps the old sentence', () {
      expect(
        replayPublishFailureMessageForTesting(
          _reason('replay_publication_something_new'),
        ),
        'Återblicken kunde inte publiceras.',
      );
      expect(
        replayPublishFailureMessageForTesting(StateError('not a Dio error')),
        'Återblicken kunde inte publiceras.',
      );
      expect(
        replayPublishFailureMessageForTesting(_refusal(null)),
        'Återblicken kunde inte publiceras.',
      );
    });

    test('a sibling code sharing a prefix spelling is not captured', () {
      expect(
        replayPublishFailureMessageForTesting(
          _reason('replay_publication_live_not_closed_audit'),
        ),
        'Återblicken kunde inte publiceras.',
      );
    });
  });
}
