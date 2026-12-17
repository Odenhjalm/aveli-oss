import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/features/practice/quality/failed_sessions_section.dart';
import 'package:aveli/features/practice/quality/quality_repository.dart';

Map<String, Object?> item({String result = 'failed'}) => {
  'booking_ref': 'booking-a',
  'course_family_id': 'family-a',
  'qualification_round_ref': 'round-a',
  'student_display_name': 'Alex Exempel (testdata)',
  'recipient_display_name': 'Kim Exempel (testdata)',
  'schedule_display': '16 november 2026 kl. 10:00–10:45',
  'session_outcome': {
    'result': result,
    'reason_codes': result == 'failed' ? ['session_not_held'] : <String>[],
    'recipient_qualified': false,
    'presentation': {
      'label': result == 'failed' ? 'Underkänd' : 'Godkänd',
      'reasons': result == 'failed'
          ? ['Sessionen hölls inte som bokat.']
          : <String>[],
      'counting': 'Sessionen hölls för träning och räknas inte mot diplomet.',
    },
  },
};

Future<List<RequestOptions>> mount(
  WidgetTester tester,
  (Object?, int) Function() reply,
) async {
  final dio = Dio(BaseOptions(baseUrl: 'https://synthetic.invalid'));
  final requests = <RequestOptions>[];
  dio.interceptors.add(
    InterceptorsWrapper(
      onRequest: (request, handler) {
        requests.add(request);
        final (body, status) = reply();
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
      },
    ),
  );
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        practiceQualityRepositoryProvider.overrideWithValue(
          PracticeQualityRepository(dio),
        ),
      ],
      child: const MaterialApp(
        home: Scaffold(body: PracticeFailedSessionsSection()),
      ),
    ),
  );
  await tester.pumpAndSettle();
  return requests;
}

void main() {
  testWidgets('Failed sessions show who, when and why from the server', (
    tester,
  ) async {
    final requests = await mount(
      tester,
      () => (
        {
          'data': {
            'items': [item()],
            'presentation': {'body': 'Underkända praktiksessioner'},
          },
        },
        200,
      ),
    );
    expect(requests.single.path, ApiPaths.operatorPracticeFailedSessions);
    expect(find.text('Underkända praktiksessioner'), findsOneWidget);
    expect(
      find.text('Alex Exempel (testdata) → Kim Exempel (testdata)'),
      findsOneWidget,
    );
    expect(
      find.textContaining('Sessionen hölls inte som bokat.'),
      findsOneWidget,
    );
  });

  for (final (name, reply) in <(String, (Object?, int) Function())>[
    ('a refusal', () => ({'detail': 'Forbidden'}, 403)),
    (
      'closed P10A access',
      () => (
        {
          'detail': {'code': 'practice_extended_access_not_lit'},
        },
        410,
      ),
    ),
    (
      'an empty list',
      () => (
        {
          'data': {
            'items': <Object?>[],
            'presentation': {'body': 'Underkända praktiksessioner'},
          },
        },
        200,
      ),
    ),
    (
      'a row that is not failed',
      () => (
        {
          'data': {
            'items': [item(result: 'approved')],
            'presentation': {'body': 'Underkända praktiksessioner'},
          },
        },
        200,
      ),
    ),
  ]) {
    testWidgets('Nothing is shown for $name', (tester) async {
      await mount(tester, reply);
      expect(
        find.byKey(const ValueKey('practice-failed-sessions')),
        findsNothing,
      );
      expect(find.textContaining('Exempel'), findsNothing);
    });
  }
}
