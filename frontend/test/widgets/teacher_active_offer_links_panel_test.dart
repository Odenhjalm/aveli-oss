import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/features/studio/application/studio_providers.dart';
import 'package:aveli/features/studio/data/offer_campaign_models.dart';
import 'package:aveli/features/studio/data/studio_models.dart';
import 'package:aveli/features/studio/presentation/teacher_home_page.dart';
import 'package:aveli/features/studio/presentation/widgets/teacher_active_offer_links_panel.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';

import 'support/teacher_home_screenshot_support.dart';

const _verifiedId = 'aaaaaaaa-0000-4000-8000-000000000001';
const _familyId = 'aaaaaaaa-0000-4000-8000-000000000002';
const _closedId = 'aaaaaaaa-0000-4000-8000-000000000003';
const _verifiedUrl = 'https://app.example.invalid/offers/$_verifiedId';

TeacherActiveOfferLinks _links() => TeacherActiveOfferLinks.fromResponse({
  'checked_at': '2026-11-04T12:30:00Z',
  'items': [
    {
      'special_offer_id': _verifiedId,
      'title': 'Eget paket',
      'status': 'verified',
      'status_text': 'Aktivt. Alla kan öppna länken och köpa.',
      'offer_url': _verifiedUrl,
      'formatted_price': '3 990 kr',
      'reason_code': null,
    },
    {
      'special_offer_id': _familyId,
      'title': 'Familjepaket',
      'status': 'verified',
      'status_text': 'Aktivt. Alla kan öppna länken och köpa.',
      'offer_url': 'https://app.example.invalid/offers/$_familyId',
      'formatted_price': '3 900 kr',
      'reason_code': null,
    },
    {
      'special_offer_id': _closedId,
      'title': 'Avslutat paket',
      'status': 'unavailable',
      'status_text': 'Erbjudandet är avslutat.',
      'offer_url': null,
      'formatted_price': null,
      'reason_code': 'special_offer_campaign_ended',
    },
  ],
});

Future<void> _pump(
  WidgetTester tester, {
  required Future<TeacherActiveOfferLinks> Function() read,
}) async {
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        teacherActiveOfferLinksProvider.overrideWith((ref) => read()),
        teacherSpecialOfferExecutionProvider.overrideWith((ref) async => null),
      ],
      child: const MaterialApp(
        home: Scaffold(
          body: SingleChildScrollView(child: TeacherActiveOfferLinksPanel()),
        ),
      ),
    ),
  );
}

ProviderContainer _container(WidgetTester tester) =>
    ProviderScope.containerOf(tester.element(find.byType(Scaffold)));

void main() {
  testWidgets('Verified rows contain links and closed rows have neither links nor buttons', (
    tester,
  ) async {
    await _pump(tester, read: () async => _links());
    await tester.pumpAndSettle();

    expect(find.text('Aktiva erbjudanden'), findsOneWidget);
    expect(find.text(_verifiedUrl), findsOneWidget);
    expect(find.text('3 990 kr'), findsOneWidget);
    expect(find.text('Aktivt. Alla kan öppna länken och köpa.'), findsNWidgets(2));
    expect(find.text('Erbjudandet är avslutat.'), findsOneWidget);
    expect(
      find.byKey(const ValueKey('teacher-active-offer-link-copy-$_closedId')),
      findsNothing,
    );
    expect(
      find.byKey(const ValueKey('teacher-active-offer-link-open-$_closedId')),
      findsNothing,
    );
    expect(find.textContaining(_closedId), findsNothing);
  });

  testWidgets('Copy places the exact verified link on the clipboard', (
    tester,
  ) async {
    String? clipboard;
    tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
      SystemChannels.platform,
      (call) async {
        if (call.method == 'Clipboard.setData') {
          clipboard = (call.arguments as Map)['text'] as String?;
        }
        return null;
      },
    );
    addTearDown(
      () => tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(
        SystemChannels.platform,
        null,
      ),
    );

    await _pump(tester, read: () async => _links());
    await tester.pumpAndSettle();
    await tester.tap(
      find.byKey(const ValueKey('teacher-active-offer-link-copy-$_verifiedId')),
    );
    await tester.pumpAndSettle();

    expect(clipboard, _verifiedUrl);
    expect(find.text('Länken är kopierad.'), findsOneWidget);
  });

  testWidgets('The panel stays hidden without active offers', (tester) async {
    await _pump(
      tester,
      read: () async => TeacherActiveOfferLinks(
        checkedAt: DateTime.utc(2026, 11, 4),
        items: const [],
      ),
    );
    await tester.pumpAndSettle();

    expect(find.text('Aktiva erbjudanden'), findsNothing);
  });

  testWidgets('Verification failure hides the link and offers a retry', (
    tester,
  ) async {
    var reads = 0;
    await _pump(
      tester,
      read: () async {
        reads += 1;
        if (reads == 1) throw StateError('Network error');
        return _links();
      },
    );
    await tester.pumpAndSettle();

    expect(
      find.text(
        'Länkarna kunde inte kontrolleras, så ingen länk visas just nu.',
      ),
      findsOneWidget,
    );
    expect(find.text(_verifiedUrl), findsNothing);

    await tester.tap(
      find.byKey(const ValueKey('teacher-active-offer-links-retry')),
    );
    await tester.pumpAndSettle();

    expect(reads, 2);
    expect(find.text(_verifiedUrl), findsOneWidget);
  });

  testWidgets('Verification hides any link from a previous check', (
    tester,
  ) async {
    final second = Completer<TeacherActiveOfferLinks>();
    var reads = 0;
    await _pump(
      tester,
      read: () {
        reads += 1;
        return reads == 1 ? Future.value(_links()) : second.future;
      },
    );
    await tester.pumpAndSettle();
    expect(find.text(_verifiedUrl), findsOneWidget);

    await tester.tap(
      find.byKey(const ValueKey('teacher-active-offer-links-recheck')),
    );
    await tester.pump();

    expect(find.text(_verifiedUrl), findsNothing);
    expect(find.byType(LinearProgressIndicator), findsOneWidget);

    second.complete(_links());
    await tester.pumpAndSettle();
    expect(find.text(_verifiedUrl), findsOneWidget);
  });

  testWidgets('Reloading a teacher offer rechecks the links', (
    tester,
  ) async {
    var reads = 0;
    await _pump(
      tester,
      read: () async {
        reads += 1;
        return _links();
      },
    );
    await tester.pumpAndSettle();
    expect(reads, 1);

    _container(tester).invalidate(teacherSpecialOfferExecutionProvider);
    await tester.pumpAndSettle();

    expect(reads, 2);
  });

  testWidgets(
    'Studio explains the missing teacher offer and still shows the links',
    (tester) async {
      tester.view.physicalSize = const Size(1100, 2600);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.reset);
      final client = ApiClient(
        baseUrl: 'http://localhost',
        tokenStorage: FakeTokenStorage(),
      );
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            testAuthOverride(),
            appConfigProvider.overrideWithValue(
              const AppConfig(
                apiBaseUrl: 'http://localhost',
                subscriptionsEnabled: false,
              ),
            ),
            apiClientProvider.overrideWithValue(client),
            appRenderInputsProvider.overrideWith(
              (ref) async => testAppRenderInputs,
            ),
            studioCoursesProvider.overrideWith((ref) async => const []),
            offerCampaignsProvider.overrideWith(
              (ref) async => const <OfferCampaign>[],
            ),
            teacherSpecialOfferExecutionProvider.overrideWith(
              (ref) async => null,
            ),
            teacherActiveOfferLinksProvider.overrideWith(
              (ref) async => _links(),
            ),
          ],
          child: const MaterialApp(home: TeacherHomeScreen()),
        ),
      );
      await tester.pumpAndSettle();
      drainNetworkImageExceptions(tester);

      expect(find.text('Aktiva erbjudanden'), findsOneWidget);
      expect(find.text(_verifiedUrl), findsOneWidget);
      expect(
        find.text('Du saknar ett eget erbjudande för en kampanj just nu.'),
        findsOneWidget,
      );
      expect(
        find.textContaining('Skapa först en kurs i Studio.'),
        findsOneWidget,
      );
      expect(
        find.textContaining('introerbjudanden går att dela'),
        findsOneWidget,
      );
    },
  );

  test('An unverified row cannot expose a link supplied by the response', () {
    final item = TeacherActiveOfferLink.fromResponse({
      'special_offer_id': _closedId,
      'title': 'Avslutat paket',
      'status': 'unavailable',
      'status_text': 'Erbjudandet är avslutat.',
      'offer_url': 'https://app.example.invalid/offers/$_closedId',
      'formatted_price': null,
    });

    expect(item.offerUrl, isNull);
    expect(item.isVerified, isFalse);
  });

  test('A verified row without a link is rejected', () {
    expect(
      () => TeacherActiveOfferLink.fromResponse({
        'special_offer_id': _verifiedId,
        'title': 'Eget paket',
        'status': 'verified',
        'status_text': 'Aktivt.',
        'offer_url': null,
        'formatted_price': null,
      }),
      throwsA(anything),
    );
  });
}
