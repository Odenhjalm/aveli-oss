import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/features/paywall/application/membership_upgrade_offers.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';

import 'support/membership_tier_election_test_support.dart';

Future<ElectionHarness> mountElection(
  WidgetTester tester, {
  ElectionHarness? harness,
  Size size = const Size(900, 1100),
  double scale = 1,
}) async {
  final value = harness ?? ElectionHarness();
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.reset);
  addTearDown(value.dispose);
  await tester.pumpWidget(value.app(textScale: scale));
  await tester.pumpAndSettle();
  return value;
}

Future<void> choose(WidgetTester tester, String tier) async {
  final button = find.byKey(ValueKey('tier-choice-$tier'));
  await tester.ensureVisible(button);
  await tester.tap(button);
}

void main() {
  testWidgets('The booking announcement precedes membership selection', (tester) async {
    await mountElection(tester, size: const Size(390, 844));
    expect(find.text('Nu kan du boka en sittning med Demo'), findsOneWidget);
    expect(
      find.text('Välj coaching eller distanshealing, även utan medlemskap.'),
      findsOneWidget,
    );
    expect(find.text('Boka Session').hitTestable(), findsOneWidget);
  });

  testWidgets('Tier selection presents two equally prominent named choices', (tester) async {
    final harness = await mountElection(tester);
    expect(find.text('Nyfiken'), findsOneWidget);
    expect(find.text('Medlem'), findsOneWidget);
    expect(find.text('Börja som Nyfiken'), findsOneWidget);
    expect(find.text('Bli medlem'), findsOneWidget);
    expect(
      harness.requests.where((request) => request.method == 'POST'),
      isEmpty,
    );
    expect(find.textContaining('repris'), findsNothing);
    expect(find.textContaining('Astralkartan'), findsNothing);
    expect(find.textContaining('provperiod'), findsNothing);
    final free = tester.getRect(find.byKey(const ValueKey('tier-card-free')));
    final paid = tester.getRect(find.byKey(const ValueKey('tier-card-paid')));
    expect(free.top, paid.top);
    expect(free.width, paid.width);
    expect(free.height, paid.height);
    final freeAction = tester.getRect(
      find.byKey(const ValueKey('tier-choice-free')),
    );
    final paidAction = tester.getRect(
      find.byKey(const ValueKey('tier-choice-paid')),
    );
    expect(freeAction.size, paidAction.size);
    expect(freeAction.bottom, paidAction.bottom);
    final freeFill = tester.getRect(
      find.descendant(
        of: find.byKey(const ValueKey('tier-choice-free')),
        matching: find.byType(FilledButton),
      ),
    );
    final paidFill = tester.getRect(
      find.descendant(
        of: find.byKey(const ValueKey('tier-choice-paid')),
        matching: find.byType(FilledButton),
      ),
    );
    expect(freeFill.size, paidFill.size);
    expect(freeFill.width, freeAction.width);
  });

  testWidgets('Explicitly selecting Nyfiken follows the server profile route', (
    tester,
  ) async {
    final harness = await mountElection(tester);
    await choose(tester, 'free');
    await tester.pumpAndSettle();
    final write = harness.requests.singleWhere(
      (request) => request.method == 'POST',
    );
    expect(write.path, '/membership-tier-election');
    expect(write.data, {'elected_tier': 'free'});
    expect(harness.auth.refreshCalls, 1);
    expect(find.text('Skapa profil'), findsOneWidget);
  });

  testWidgets('Selecting Medlem follows the existing membership payment flow', (
    tester,
  ) async {
    final harness = ElectionHarness();
    harness.auth.nextEntry = electionPaidEntry;
    await mountElection(tester, harness: harness);
    await choose(tester, 'paid');
    await tester.pumpAndSettle();
    final write = harness.requests.singleWhere(
      (request) => request.method == 'POST',
    );
    expect(write.data, {'elected_tier': 'paid'});
    expect(find.text('Medlemsbetalning'), findsOneWidget);
    expect(
      harness.requests.where((request) => request.path.contains('checkout')),
      isEmpty,
    );
  });

  testWidgets('Tier selection preserves a private menu choice on the way to the profile', (
    tester,
  ) async {
    final harness = await mountElection(tester);
    const selected = '/home?section=my-courses';
    harness.router.go(
      Uri(path: '/', queryParameters: {'redirect': selected}).toString(),
    );
    await tester.pumpAndSettle();
    await choose(tester, 'free');
    await tester.pumpAndSettle();
    final next = harness.router.routeInformationProvider.value.uri;
    expect(next.path, '/create-profile');
    expect(next.queryParameters['redirect'], selected);
  });

  testWidgets('Both buttons remain disabled while the choice is pending', (
    tester,
  ) async {
    final pending = Completer<void>();
    final harness = ElectionHarness()..onElection = (_) => pending.future;
    await mountElection(tester, harness: harness);
    await choose(tester, 'free');
    await tester.pump();
    await tester.runAsync(() => Future<void>.delayed(Duration.zero));
    for (var frame = 0; frame < 5; frame += 1) {
      await tester.pump(const Duration(milliseconds: 100));
    }
    expect(
      tester
          .widget<GradientButton>(
            find.byKey(const ValueKey('tier-choice-free')),
          )
          .onPressed,
      isNull,
    );
    expect(
      tester
          .widget<GradientButton>(
            find.byKey(const ValueKey('tier-choice-paid')),
          )
          .onPressed,
      isNull,
    );
    expect(
      harness.requests.where((request) => request.method == 'POST'),
      hasLength(1),
    );
    pending.complete();
    await tester.pumpAndSettle();
    expect(harness.auth.refreshCalls, 1);
  });

  testWidgets('Save failures offer recovery without selecting a tier', (tester) async {
    final harness = ElectionHarness()
      ..onElection = (_) async => throw StateError('Lokal avvisning');
    await mountElection(tester, harness: harness);
    await choose(tester, 'free');
    await tester.pumpAndSettle();
    expect(find.text('Valet kunde inte sparas. Försök igen.'), findsOneWidget);
    expect(harness.auth.refreshCalls, 0);
    harness.onElection = null;
    await choose(tester, 'free');
    await tester.pumpAndSettle();
    expect(find.text('Skapa profil'), findsOneWidget);
  });

  testWidgets('Both button colors provide clear contrast with white text', (
    tester,
  ) async {
    await mountElection(tester);
    for (final (tier, label) in [
      ('free', 'Börja som Nyfiken'),
      ('paid', 'Bli medlem'),
    ]) {
      final button = tester.widget<GradientButton>(
        find.byKey(ValueKey('tier-choice-$tier')),
      );
      final text = tester.widget<Text>(find.text(label));
      expect(text.style?.color, Colors.white);
      for (final fill in (button.gradient! as LinearGradient).colors) {
        final highlighted = Color.alphaBlend(const Color(0x14FFFFFF), fill);
        final ratio = 1.05 / (highlighted.computeLuminance() + 0.05);
        expect(ratio, greaterThanOrEqualTo(4.5));
      }
    }
  });

  testWidgets('Pricing errors allow a retry and leave Nyfiken available', (
    tester,
  ) async {
    final harness = ElectionHarness()
      ..onOffers = (_) async => ElectionHarness.response({}, status: 503);
    await mountElection(tester, harness: harness);
    expect(find.text('Priset kunde inte hämtas just nu.'), findsOneWidget);
    harness.onOffers = null;
    await tester.tap(find.text('Hämta priset igen'));
    await tester.pumpAndSettle();
    expect(harness.offerReads, 2);
    expect(find.text('Priset kunde inte hämtas just nu.'), findsNothing);
    await choose(tester, 'free');
    await tester.pumpAndSettle();
    expect(find.text('Skapa profil'), findsOneWidget);
  });

  for (final size in [
    const Size(320, 693),
    const Size(390, 844),
    const Size(600, 1000),
  ]) {
    testWidgets(
      'Nyfiken comes first and remains legible at large text sizes on a phone of width ${size.width}',
      (tester) async {
        await mountElection(tester, size: size, scale: 1.6);
        final free = tester.getRect(
          find.byKey(const ValueKey('tier-card-free')),
        );
        final paid = tester.getRect(
          find.byKey(const ValueKey('tier-card-paid')),
        );
        if (size.width < 600) expect(paid.top, greaterThan(free.bottom));
        await tester.ensureVisible(
          find.byKey(const ValueKey('tier-choice-paid')),
        );
        expect(tester.takeException(), isNull);
      },
    );
  }

  testWidgets('The free iOS profile explicitly shows Nyfiken without paid options', (
    tester,
  ) async {
    final harness = ElectionHarness(
      config: const AppConfig(
        apiBaseUrl: 'http://localhost',
        subscriptionsEnabled: true,
        iosRuntime: true,
        releasePosture: 'free_learner_review',
      ),
    );
    await mountElection(tester, harness: harness);
    expect(find.text('Börja som Nyfiken'), findsOneWidget);
    expect(find.byKey(const ValueKey('tier-card-paid')), findsNothing);
    expect(harness.offerReads, 0);
    expect(
      harness.requests.where((request) => request.method == 'POST'),
      isEmpty,
    );
    await choose(tester, 'free');
    await tester.pumpAndSettle();
    expect(find.text('Skapa profil'), findsOneWidget);
  });

  testWidgets('The iOS member profile uses native pricing without the Stripe catalog', (
    tester,
  ) async {
    final harness = ElectionHarness(
      config: const AppConfig(
        apiBaseUrl: 'http://localhost',
        subscriptionsEnabled: true,
        iosRuntime: true,
        releasePosture: 'storekit_membership_review',
      ),
    );
    addTearDown(harness.dispose);
    tester.view.physicalSize = const Size(900, 1100);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(
      harness.app(
        overrides: [
          membershipUpgradeOffersProvider.overrideWith(
            (ref) async => const [
              MembershipUpgradePrice(
                name: 'Native medlemskap',
                price: '119 kr / 1 månad',
              ),
            ],
          ),
        ],
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('119 kr / 1 månad'), findsOneWidget);
    expect(find.text('Bli medlem'), findsOneWidget);
    expect(find.text('Native medlemskap'), findsNothing);
    expect(harness.offerReads, 0);
  });
}
