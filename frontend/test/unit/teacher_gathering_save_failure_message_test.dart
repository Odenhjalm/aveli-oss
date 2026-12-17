import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/studio/presentation/teacher_classroom_page.dart';

DioException _failure(Object? data, {int statusCode = 400}) {
  final request = RequestOptions(path: '/studio/classrooms/x/gatherings');
  return DioException(
    requestOptions: request,
    response: Response<Object?>(
      requestOptions: request,
      statusCode: statusCode,
      data: data,
    ),
  );
}

void main() {
  group('gathering save failure messages', () {
    test('428 names the precondition and the press that satisfies it', () {
      final message = gatheringSaveFailureMessageForTesting(
        _failure(
          <String, Object?>{'detail': 'audience_confirmation_required'},
          statusCode: 428,
        ),
      );

      expect(
        message,
        'Samlingen sparades inte än – du behöver bekräfta vilka som får '
        'lektionen. Tryck Spara igen så visas publiken.',
      );
    });

    test('400 says it is technical and not something she did', () {
      final message = gatheringSaveFailureMessageForTesting(
        _failure(<String, Object?>{'detail': 'invalid_classroom_gathering'}),
      );

      expect(
        message,
        'Samlingen kunde inte sparas just nu – det är ett tekniskt fel, inte '
        'något du gjort. Försök igen om en stund.',
      );
    });

    test('a stale confirmation points at the current audience', () {
      final message = gatheringSaveFailureMessageForTesting(
        _failure(<String, Object?>{'detail': 'audience_confirmation_invalid'}),
      );

      expect(
        message,
        'Bekräftelsen stämde inte med publiken. Tryck Spara igen så visas '
        'den aktuella publiken.',
      );
    });

    test('an identity mismatch asks for a reload', () {
      final message = gatheringSaveFailureMessageForTesting(
        _failure(
          <String, Object?>{'detail': 'classroom_identity_mismatch'},
          statusCode: 409,
        ),
      );

      expect(
        message,
        'Samlingen hör inte till det här klassrummet. Ladda om sidan och '
        'försök igen.',
      );
    });

    test('the nested detail shape is read too', () {
      final message = gatheringSaveFailureMessageForTesting(
        _failure(
          <String, Object?>{
            'detail': <String, Object?>{
              'code': 'audience_confirmation_required',
              'audience': <String, Object?>{},
            },
          },
          statusCode: 428,
        ),
      );

      expect(message, contains('bekräfta vilka som får lektionen'));
    });

    test('an unclassified failure keeps the old sentence', () {
      expect(
        gatheringSaveFailureMessageForTesting(
          _failure(<String, Object?>{'detail': 'something_new'}),
        ),
        'Samlingen kunde inte sparas.',
      );
      expect(
        gatheringSaveFailureMessageForTesting(StateError('not a Dio error')),
        'Samlingen kunde inte sparas.',
      );
      expect(
        gatheringSaveFailureMessageForTesting(_failure(null)),
        'Samlingen kunde inte sparas.',
      );
    });
  });
}
