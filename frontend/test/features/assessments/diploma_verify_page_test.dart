import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/assessments/data/verification_answer.dart';
import 'package:aveli/features/assessments/presentation/diploma_verify_page.dart';
import 'package:aveli/features/assessments/application/assessment_presentation_provider.dart';
import 'package:aveli/shared/widgets/glass_card.dart';
import 'assessment_test_fixtures.dart';


Map<String, Object?> _answer({
  String status = 'active',
  String? familyName = 'Exempelkurs',
  String? holderName = 'Anna Andersson',
}) => <String, Object?>{
  'credential_number': 'AV-2026-000041',
  'title': 'Änglahealer',
  'course_family_id': 'f-1',
  'course_family_name': familyName,
  'issued_at': '2026-09-20T10:00:00+00:00',
  'issued_by_authority': 'aveli',
  'assessment_version': 3,
  'status': status,
  'revoked_at': status == 'revoked' ? '2026-09-22T10:00:00+00:00' : null,
  'holder_name': holderName,
  'presentation': {
    'issued': 'Utfärdat av Aveli den 20 september 2026, provversion 3',
    if (familyName != null) 'family': 'Utbildning: $familyName',
    if (holderName != null) 'holder': 'Innehavare: $holderName',
  },
  'text_bundles': <Object?>[
    <String, Object?>{
      'bundle_id': 'credential.verify.v1',
      'locale': 'sv-SE',
      'version': '1',
      'hash': 'abc',
      'texts': <String, String>{
        'credential.verify.title': 'Kontrollera diplom',
        'credential.verify.valid': 'Diplom utfärdat av Aveli',
        'credential.verify.revoked': 'Diplomet är återkallat',
        'credential.verify.not_found': 'Inget diplom med det numret',
        'credential.verify.family': 'Utbildning: {familj}',
        'credential.verify.issued':
            'Utfärdat av Aveli den {datum}, provversion {version}',
        'credential.verify.holder': 'Innehavare: {namn}',
        'credential.verify.status_valid': 'Gäller',
      },
    },
  ],
};

Widget _app(CredentialVerificationAnswer? answer) => ProviderScope(
  overrides: [
    assessmentPresentationTextsProvider.overrideWith(
      (ref) async => neutralAssessmentBundle(),
    ),
    credentialVerificationProvider.overrideWith((ref, number) async {
      if (answer == null) {
        throw CredentialVerificationNotFound.fromResponse(
          verificationNotFoundPayload(),
        );
      }
      return answer;
    }),
  ],
  child: const MaterialApp(
    home: Scaffold(
      body: CredentialVerifyView(credentialNumber: 'AV-2026-000041'),
    ),
  ),
);

void main() {
  testWidgets('renders title, status, family, issue facts and the holder', (
    tester,
  ) async {
    await tester.pumpWidget(
      _app(CredentialVerificationAnswer.fromResponse(_answer())),
    );
    await tester.pumpAndSettle();
    expect(find.text('Kontrollera diplom'), findsOneWidget);
    expect(tester.widget<GlassCard>(find.byType(GlassCard)).opacity, 1);
    expect(find.text('Änglahealer'), findsOneWidget);
    expect(find.text('Diplom utfärdat av Aveli'), findsOneWidget);
    expect(find.text('Gäller'), findsOneWidget);
    expect(find.text('Utbildning: Exempelkurs'), findsOneWidget);
    expect(
      find.text('Utfärdat av Aveli den 20 september 2026, provversion 3'),
      findsOneWidget,
    );
    expect(find.text('Innehavare: Anna Andersson'), findsOneWidget);
  });

  testWidgets('a missing holder or family is never shown, revoked says so', (
    tester,
  ) async {
    await tester.pumpWidget(
      _app(
        CredentialVerificationAnswer.fromResponse(
          _answer(status: 'revoked', familyName: null, holderName: null),
        ),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Diplomet är återkallat'), findsOneWidget);
    expect(find.text('Gäller'), findsNothing);
    expect(
      find.byKey(const ValueKey<String>('credential-verify-family')),
      findsNothing,
    );
    expect(
      find.byKey(const ValueKey<String>('credential-verify-holder')),
      findsNothing,
    );
    expect(find.textContaining('Innehavare'), findsNothing);
  });

  testWidgets('an unknown number shows only the neutral backend message', (
    tester,
  ) async {
    await tester.pumpWidget(_app(null));
    await tester.pumpAndSettle();
    expect(
      find.byKey(const ValueKey<String>('credential-verify-not-found')),
      findsOneWidget,
    );
    expect(find.text('Inget diplom med det numret'), findsOneWidget);
    expect(
      tester
          .element(find.text('Inget diplom med det numret'))
          .findAncestorWidgetOfExactType<Material>()!
          .color,
      Colors.white,
    );
    expect(find.text('AV-2026-000041'), findsNothing);
  });

  test('the answer refuses account fields', () {
    expect(
      () => CredentialVerificationAnswer.fromResponse(
        _answer()..['email'] = 'demo-106ab2d@example.invalid',
      ),
      throwsStateError,
    );
  });
}
