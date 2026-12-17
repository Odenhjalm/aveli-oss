import 'dart:io';

import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/shared/utils/error_messages.dart';
import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('error language authority kill-switch', () {
    test('unknown backend detail is not rendered as AppFailure text', () {
      final failure = AppFailure.from(
        _dioError(400, <String, Object?>{'detail': 'Invalid JSON payload'}),
      );

      expect(
        failure.message,
        'Förfrågan kunde inte behandlas. Kontrollera uppgifterna och försök igen.',
      );
      expect(failure.message, isNot(contains('Invalid JSON payload')));
    });

    test('known backend details keep stable Swedish mappings', () {
      final failure = AppFailure.from(
        _dioError(404, <String, Object?>{'detail': 'course not found'}),
      );

      expect(failure.message, 'Kursen kunde inte hittas.');
    });

    test('nested invitation mismatch keeps its code and recovery guidance', () {
      final failure = AppFailure.from(
        _dioError(403, <String, Object?>{
          'detail': <String, Object?>{'code': 'INVITATION_EMAIL_MISMATCH'},
        }),
      );

      expect(failure, isA<UnauthorizedFailure>());
      expect(failure.code, 'INVITATION_EMAIL_MISMATCH');
      expect(failure.message, contains('annan e-postadress'));
      expect(failure.message, contains('privat flik'));
      expect(failure.message, isNot(contains('Behörighet saknas')));
    });

    test('generic HTTP formatting does not include raw detail', () {
      final message = friendlyHttpError(
        _dioError(500, <String, Object?>{'detail': 'Database query failed'}),
      );

      expect(
        message,
        'Serverfel. Försök igen senare eller kontakta supporten om problemet kvarstår.',
      );
      expect(message, isNot(contains('Database query failed')));
    });

    test('static guard blocks direct raw-detail rendering patterns', () {
      for (final path in <String>[
        'lib/core/errors/app_failure.dart',
        'lib/features/paywall/data/checkout_api.dart',
        'lib/features/studio/application/studio_upload_queue.dart',
        'lib/features/studio/presentation/course_editor_page.dart',
      ]) {
        final source = File(path).readAsStringSync();
        expect(source, isNot(contains('return detail;')), reason: path);
        expect(source, isNot(contains('return detail.trim();')), reason: path);
      }

      final friendlyHttpSource = File(
        'lib/shared/utils/error_messages.dart',
      ).readAsStringSync();
      expect(friendlyHttpSource, isNot(contains(r'HTTP $status')));
      expect(friendlyHttpSource, isNot(contains(r': $detail')));
    });
  });
}

DioException _dioError(int statusCode, Object? data) {
  final requestOptions = RequestOptions(path: '/batch-a');
  return DioException(
    requestOptions: requestOptions,
    response: Response<Object?>(
      requestOptions: requestOptions,
      statusCode: statusCode,
      data: data,
    ),
    type: DioExceptionType.badResponse,
  );
}
