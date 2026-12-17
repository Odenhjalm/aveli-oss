import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/api/public_content_api_client.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/assessments/application/assessment_providers.dart';
import 'package:aveli/features/assessments/data/assessments_repository.dart';
import 'package:aveli/features/assessments/data/verification_answer.dart';
import 'package:aveli/features/assessments/presentation/diploma_verify_page.dart';
import 'assessment_test_fixtures.dart';

class _Client implements ApiClient {
  _Client(this.raw);
  @override
  final Dio raw;
  @override
  dynamic noSuchMethod(Invocation invocation) =>
      throw StateError('Unexpected API method');
}

void _answer(
  RequestOptions request,
  RequestInterceptorHandler handler,
  Object? body, {
  int status = 200,
}) {
  final response = Response<Object?>(
    requestOptions: request,
    data: body,
    statusCode: status,
  );
  if (status < 400) {
    handler.resolve(response);
  } else {
    handler.reject(
      DioException(
        requestOptions: request,
        response: response,
        type: DioExceptionType.badResponse,
      ),
    );
  }
}

Map<String, Object?> _verified() => {
  'credential_number': 'AV-2026-000041',
  'title': 'Samtalsledare',
  'course_family_id': 'family-1',
  'course_family_name': null,
  'issued_at': '2026-09-23T10:00:00+00:00',
  'issued_by_authority': 'aveli',
  'assessment_version': 3,
  'status': 'active',
  'revoked_at': null,
  'holder_name': null,
  'presentation': {
    'issued': 'Utfärdat av Aveli den 23 september 2026, provversion 3',
  },
  'text_bundles': [
    {
      'bundle_id': 'credential.verify.v1',
      'locale': 'sv-SE',
      'version': '1',
      'hash': 'sha256:verified-fixture',
      'texts': {
        'credential.verify.title': 'Kontrollera diplom',
        'credential.verify.valid': 'Diplom utfärdat av Aveli',
        'credential.verify.status_valid': 'Gäller',
      },
    },
  ],
};

void main() {
  test('the course reads keep a 403 quiet: the page hides it', () async {
    final dio = Dio(BaseOptions(baseUrl: 'https://example.test'));
    addTearDown(() => dio.close(force: true));
    final quiet = <String, bool>{};
    dio.interceptors.add(
      InterceptorsWrapper(
        onRequest: (request, handler) {
          quiet[request.path] =
              request.extra[kApiHandleForbiddenLocallyExtraKey] == true;
          _answer(request, handler, {
            'detail': {
              'code': 'assessment_access_denied',
              'facts': {},
              'message': 'Du har inte tillgång till det här provet.',
            },
          }, status: 403);
        },
      ),
    );
    final repository = AssessmentsRepository(client: _Client(dio));
    await expectLater(
      repository.fetchCourseAssessments('c-1'),
      throwsA(isA<AssessmentRefusal>()),
    );
    await expectLater(
      repository.fetchDiplomaGate('f-1'),
      throwsA(isA<AssessmentRefusal>()),
    );
    expect(quiet, {
      ApiPaths.courseAssessments('c-1'): true,
      ApiPaths.courseFamilyDiplomaGate('f-1'): true,
    });
  });

  test(
    'context request carries no query authority and preserves a completed 403 refusal',
    () async {
      final dio = Dio(BaseOptions(baseUrl: 'https://example.test'));
      addTearDown(() => dio.close(force: true));
      dio.interceptors.add(
        InterceptorsWrapper(
          onRequest: (request, handler) {
            expect(request.path, ApiPaths.assessmentContext('a-1'));
            expect(request.queryParameters, isEmpty);
            _answer(request, handler, {
              'detail': {
                'code': 'assessment_access_denied',
                'facts': {},
                'message': 'Du har inte tillgång till det här provet.',
              },
            }, status: 403);
          },
        ),
      );
      await expectLater(
        AssessmentsRepository(client: _Client(dio)).fetchContext('a-1'),
        throwsA(
          isA<AssessmentRefusal>().having(
            (error) => error.message,
            'message',
            'Du har inte tillgång till det här provet.',
          ),
        ),
      );
    },
  );

  test(
    'the real context provider awaits neutral bootstrap before the protected request',
    () async {
      final dio = Dio(BaseOptions(baseUrl: 'https://example.test'));
      addTearDown(() => dio.close(force: true));
      final paths = <String>[];
      dio.interceptors.add(
        InterceptorsWrapper(
          onRequest: (request, handler) {
            paths.add(request.path);
            _answer(
              request,
              handler,
              request.path == ApiPaths.assessmentPresentationTexts
                  ? neutralAssessmentPayload()
                  : assessmentContextFixture(),
            );
          },
        ),
      );
      final client = _Client(dio);
      final container = ProviderContainer(
        overrides: [
          authSessionScopeProvider.overrideWithValue(
            const AuthSessionScope.authenticated(
              userId: 'learner-1',
              generation: 1,
            ),
          ),
          publicContentApiClientProvider.overrideWithValue(client),
          apiClientProvider.overrideWithValue(client),
        ],
      );
      addTearDown(container.dispose);
      final value = await container.read(
        assessmentContextProvider('a-1').future,
      );
      expect(value.assessmentId, 'a-1');
      expect(paths, [
        ApiPaths.assessmentPresentationTexts,
        ApiPaths.assessmentContext('a-1'),
      ]);
    },
  );

  test(
    'anonymous 404 retains the neutral response and never asks the authenticated API',
    () async {
      final dio = Dio(BaseOptions(baseUrl: 'https://example.test'));
      addTearDown(() => dio.close(force: true));
      final paths = <String>[];
      dio.interceptors.add(const PublicContentRequestGuard());
      dio.interceptors.add(
        InterceptorsWrapper(
          onRequest: (request, handler) {
            expect(
              request.headers.keys.map((key) => key.toLowerCase()),
              isNot(contains('authorization')),
            );
            paths.add(request.path);
            final bootstrap =
                request.path == ApiPaths.assessmentPresentationTexts;
            _answer(
              request,
              handler,
              bootstrap
                  ? neutralAssessmentPayload()
                  : verificationNotFoundPayload(),
              status: bootstrap ? 200 : 404,
            );
          },
        ),
      );
      final container = ProviderContainer(
        overrides: [
          publicContentApiClientProvider.overrideWithValue(_Client(dio)),
          apiClientProvider.overrideWith(
            (ref) => throw StateError('Verification must remain public'),
          ),
        ],
      );
      addTearDown(container.dispose);
      await expectLater(
        container.read(credentialVerificationProvider('AV-2026-000041').future),
        throwsA(
          isA<CredentialVerificationNotFound>().having(
            (value) => value.message,
            'message',
            'Inget diplom med det numret',
          ),
        ),
      );
      expect(paths, [
        ApiPaths.assessmentPresentationTexts,
        ApiPaths.credentialVerify('AV-2026-000041'),
      ]);
    },
  );

  testWidgets(
    'public first verification transport failure uses bootstrap copy and retry',
    (tester) async {
      final dio = Dio(BaseOptions(baseUrl: 'https://example.test'));
      addTearDown(() => dio.close(force: true));
      var verificationReads = 0;
      dio.interceptors.add(const PublicContentRequestGuard());
      dio.interceptors.add(
        InterceptorsWrapper(
          onRequest: (request, handler) {
            if (request.path == ApiPaths.assessmentPresentationTexts) {
              _answer(request, handler, neutralAssessmentPayload());
            } else if (++verificationReads == 1) {
              _answer(request, handler, {'detail': 'transport'}, status: 502);
            } else {
              _answer(request, handler, _verified());
            }
          },
        ),
      );
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            publicContentApiClientProvider.overrideWithValue(_Client(dio)),
          ],
          child: const MaterialApp(
            home: Scaffold(
              body: CredentialVerifyView(credentialNumber: 'AV-2026-000041'),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(
        find.text('Diplomet kunde inte kontrolleras. Försök igen.'),
        findsOneWidget,
      );
      expect(find.textContaining('transport'), findsNothing);
      await tester.tap(find.text('Försök igen'));
      await tester.pumpAndSettle();
      expect(verificationReads, 2);
      expect(find.text('Samtalsledare'), findsOneWidget);
      expect(
        find.byKey(const ValueKey<String>('credential-verify-holder')),
        findsNothing,
      );
    },
  );

  testWidgets(
    'public disabled verification uses the neutral unavailable text',
    (tester) async {
      final dio = Dio(BaseOptions(baseUrl: 'https://example.test'));
      addTearDown(() => dio.close(force: true));
      dio.interceptors.add(
        InterceptorsWrapper(
          onRequest: (request, handler) {
            final bootstrap =
                request.path == ApiPaths.assessmentPresentationTexts;
            _answer(
              request,
              handler,
              bootstrap
                  ? neutralAssessmentPayload()
                  : {'detail': 'surface_not_lit'},
              status: bootstrap ? 200 : 410,
            );
          },
        ),
      );
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            publicContentApiClientProvider.overrideWithValue(_Client(dio)),
          ],
          child: const MaterialApp(
            home: Scaffold(
              body: CredentialVerifyView(credentialNumber: 'AV-2026-000041'),
            ),
          ),
        ),
      );
      await tester.pumpAndSettle();
      expect(
        find.text('Diplomverifieringen är inte tillgänglig ännu.'),
        findsOneWidget,
      );
      expect(find.textContaining('surface_not_lit'), findsNothing);
    },
  );
}
