import 'dart:async';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/api/public_content_api_client.dart';
import 'package:aveli/features/assessments/application/assessment_presentation_provider.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/assessments/data/verification_answer.dart';
import 'package:aveli/features/assessments/presentation/diploma_verify_page.dart';
import 'assessment_test_fixtures.dart';

Map<String, Object?> _original({String status = 'active', String? holder}) => {
  'credential_number': 'AV-2026-000041',
  'title': 'Samtalsledare',
  'course_family_id': 'historical-family',
  'course_family_name': 'Historisk utbildning',
  'issued_at': '2026-09-23T10:00:00Z',
  'issued_by_authority': 'aveli',
  'assessment_version': 1,
  'status': status,
  'revoked_at': status == 'revoked' ? '2026-09-24T10:00:00Z' : null,
  'holder_name': holder,
  'presentation': {
    'issued': 'Utfärdat av Aveli den 23 september 2026, provversion 1',
    'family': 'Utbildning: Historisk utbildning',
    if (holder != null) 'holder': 'Innehavare: $holder',
  },
  'text_bundles': [
    {
      'bundle_id': 'credential.verify.v1',
      'locale': 'sv-SE',
      'version': '1',
      'hash': 'sl19-fixture',
      'texts': <String, String>{
        'credential.verify.title': 'Kontrollera diplom',
        'credential.verify.valid': 'Diplom utfärdat av Aveli',
        'credential.verify.status_valid': 'Gäller',
        'credential.verify.revoked': 'Diplomet är återkallat',
      },
    },
  ],
};

class _Client implements ApiClient {
  _Client(this.raw);
  @override
  final Dio raw;
  @override
  dynamic noSuchMethod(Invocation invocation) =>
      throw StateError('Unexpected authenticated API call');
}

Widget _view(ProviderContainer container, {String number = 'AV-2026-000041'}) =>
    UncontrolledProviderScope(
      container: container,
      child: MaterialApp(
        home: Scaffold(body: CredentialVerifyView(credentialNumber: number)),
      ),
    );

void main() {
  for (final status in ['active', 'revoked']) {
    testWidgets(
      '$status shows original version, issuer and number without current-course facts',
      (tester) async {
        final container = ProviderContainer(
          overrides: [
            assessmentPresentationTextsProvider.overrideWith(
              (ref) async => neutralAssessmentBundle(),
            ),
            credentialVerificationProvider.overrideWith(
              (ref, number) async => CredentialVerificationAnswer.fromResponse(
                _original(status: status),
              ),
            ),
          ],
        );
        addTearDown(container.dispose);
        await tester.pumpWidget(_view(container));
        await tester.pumpAndSettle();
        expect(
          find.text('Utfärdat av Aveli den 23 september 2026, provversion 1'),
          findsOneWidget,
        );
        expect(find.text('AV-2026-000041'), findsOneWidget);
        expect(find.text('Samtalsledare'), findsOneWidget);
        expect(
          find.text('Gäller'),
          status == 'active' ? findsOneWidget : findsNothing,
        );
        expect(
          find.text('Diplomet är återkallat'),
          status == 'revoked' ? findsOneWidget : findsNothing,
        );
        expect(find.textContaining('Du är nu'), findsNothing);
      },
    );
  }

  final invalid = <String, void Function(Map<String, Object?>)>{
    'unknown status': (p) => p['status'] = 'pending',
    'blank title': (p) => p['title'] = ' \t\n',
    'missing date': (p) => p.remove('issued_at'),
    'missing original version': (p) => p.remove('assessment_version'),
    'zero version': (p) => p['assessment_version'] = 0,
    'negative version': (p) => p['assessment_version'] = -1,
    'other issuer': (p) => p['issued_by_authority'] = 'teacher',
    'blank number': (p) => p['credential_number'] = ' ',
    'missing catalog': (p) => p.remove('text_bundles'),
    'missing catalog identity': (p) =>
        ((p['text_bundles'] as List).single as Map).remove('hash'),
    'missing status text': (p) =>
        (((p['text_bundles'] as List).single as Map)['texts'] as Map).remove(
          'credential.verify.valid',
        ),
    'unresolved status text': (p) =>
        (((p['text_bundles'] as List).single as Map)['texts']
                as Map)['credential.verify.valid'] =
            '{titel}',
    'missing original presentation': (p) =>
        (p['presentation'] as Map).remove('issued'),
    'unauthorized holder presentation': (p) =>
        (p['presentation'] as Map)['holder'] = 'Innehavare: Hemlig',
    'account field': (p) => p['email'] = 'demo-e4374e1@example.invalid',
  };
  for (final entry in invalid.entries) {
    testWidgets(
      '${entry.key} recovers through real public GET without rendering credential',
      (tester) async {
        final dio = Dio(BaseOptions(baseUrl: 'https://example.test'));
        addTearDown(() => dio.close(force: true));
        final paths = <String>[];
        var reads = 0;
        dio.interceptors.add(const PublicContentRequestGuard());
        dio.interceptors.add(
          InterceptorsWrapper(
            onRequest: (request, handler) {
              expect(request.method, 'GET');
              expect(
                request.headers.keys.map((v) => v.toLowerCase()),
                isNot(contains('authorization')),
              );
              paths.add(request.path);
              Object? payload;
              if (request.path == ApiPaths.assessmentPresentationTexts) {
                payload = neutralAssessmentPayload();
              } else {
                final original = _original();
                if (++reads == 1) {
                  entry.value(original);
                }
                payload = original;
              }
              handler.resolve(
                Response<Object?>(
                  requestOptions: request,
                  statusCode: 200,
                  data: payload,
                ),
              );
            },
          ),
        );
        final container = ProviderContainer(
          overrides: [
            publicContentApiClientProvider.overrideWithValue(_Client(dio)),
            apiClientProvider.overrideWith(
              (ref) => throw StateError(
                'Public verification never uses authenticated client',
              ),
            ),
          ],
        );
        addTearDown(container.dispose);
        await tester.pumpWidget(_view(container));
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull);
        expect(
          find.text('Diplomet kunde inte kontrolleras. Försök igen.'),
          findsOneWidget,
        );
        expect(find.text('Gäller'), findsNothing);
        expect(find.text('Samtalsledare'), findsNothing);
        await tester.tap(find.text('Försök igen'));
        await tester.pumpAndSettle();
        expect(find.text('Samtalsledare'), findsOneWidget);
        expect(reads, 2);
        expect(
          paths.where((p) => p == ApiPaths.assessmentPresentationTexts),
          hasLength(1),
        );
      },
    );
  }

  testWidgets(
    'an already constructed invalid answer reaches outer recovery, not a StateError',
    (tester) async {
      final original = CredentialVerificationAnswer.fromResponse(_original());
      final invalid = CredentialVerificationAnswer(
        credentialNumber: original.credentialNumber,
        title: original.title,
        courseFamilyId: original.courseFamilyId,
        courseFamilyName: original.courseFamilyName,
        issuedAt: original.issuedAt,
        issuedByAuthority: original.issuedByAuthority,
        assessmentVersion: 0,
        status: 'unknown',
        revokedAt: null,
        holderName: null,
        text: SurfaceTextBundle.empty,
      );
      final container = ProviderContainer(
        overrides: [
          assessmentPresentationTextsProvider.overrideWith(
            (ref) async => neutralAssessmentBundle(),
          ),
          credentialVerificationProvider.overrideWith(
            (ref, number) async => invalid,
          ),
        ],
      );
      addTearDown(container.dispose);
      await tester.pumpWidget(_view(container));
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      expect(
        find.byKey(const ValueKey<String>('credential-verify-failed')),
        findsOneWidget,
      );
      expect(find.text('Gäller'), findsNothing);
    },
  );

  testWidgets(
    'late public response for a previous number cannot replace the current number',
    (tester) async {
      final old = Completer<CredentialVerificationAnswer>();
      final container = ProviderContainer(
        overrides: [
          assessmentPresentationTextsProvider.overrideWith(
            (ref) async => neutralAssessmentBundle(),
          ),
          credentialVerificationProvider.overrideWith((ref, number) async {
            if (number.endsWith('41')) {
              return old.future;
            }
            return CredentialVerificationAnswer.fromResponse(
              _original()
                ..['credential_number'] = number
                ..['title'] = 'Nytt original',
            );
          }),
        ],
      );
      addTearDown(container.dispose);
      await tester.pumpWidget(_view(container));
      await tester.pump();
      await tester.pumpWidget(_view(container, number: 'AV-2026-000042'));
      await tester.pumpAndSettle();
      old.complete(CredentialVerificationAnswer.fromResponse(_original()));
      await tester.pumpAndSettle();
      expect(find.text('Nytt original'), findsOneWidget);
      expect(find.text('Samtalsledare'), findsNothing);
    },
  );

  testWidgets(
    'cold bootstrap failure keeps an icon retry and then reads the public credential',
    (tester) async {
      var bootstrapReads = 0;
      final container = ProviderContainer(
        overrides: [
          assessmentPresentationTextsProvider.overrideWith((ref) async {
            if (++bootstrapReads == 1) {
              throw StateError('offline');
            }
            return neutralAssessmentBundle();
          }),
          credentialVerificationProvider.overrideWith((ref, number) async {
            await ref.watch(assessmentPresentationTextsProvider.future);
            return CredentialVerificationAnswer.fromResponse(_original());
          }),
        ],
      );
      addTearDown(container.dispose);
      await tester.pumpWidget(_view(container));
      await tester.pumpAndSettle();
      expect(
        find.byKey(const ValueKey<String>('assessment-neutral-retry')),
        findsOneWidget,
      );
      expect(find.text('Samtalsledare'), findsNothing);
      await tester.tap(
        find.byKey(const ValueKey<String>('assessment-neutral-retry')),
      );
      await tester.pumpAndSettle();
      expect(find.text('Samtalsledare'), findsOneWidget);
    },
  );

  testWidgets('a response for another credential number is refused', (
    tester,
  ) async {
    final container = ProviderContainer(
      overrides: [
        assessmentPresentationTextsProvider.overrideWith(
          (ref) async => neutralAssessmentBundle(),
        ),
        credentialVerificationProvider.overrideWith(
          (ref, number) async => CredentialVerificationAnswer.fromResponse(
            _original()..['credential_number'] = 'AV-2026-000999',
          ),
        ),
      ],
    );
    addTearDown(container.dispose);
    await tester.pumpWidget(_view(container));
    await tester.pumpAndSettle();
    expect(find.text('Gäller'), findsNothing);
    expect(
      find.byKey(const ValueKey<String>('credential-verify-failed')),
      findsOneWidget,
    );
  });
}
