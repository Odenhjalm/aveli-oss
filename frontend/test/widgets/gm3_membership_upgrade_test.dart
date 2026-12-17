import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:mocktail/mocktail.dart';
import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/features/classrooms/presentation/live_lesson_upgrade_offer.dart';

class _Api extends Mock implements ApiClient {}

void main() {
  testWidgets('The denial view uses the price supplied by the purchase service', (
    tester,
  ) async {
    var opened = false;
    final api = _Api();
    var reads = 0;
    when(
      () => api.get<Map<String, dynamic>>('/api/billing/membership-offers'),
    ).thenAnswer((_) async {
      if (reads++ == 0) throw StateError('offline');
      return {
        'offers': [
          for (final (interval, name, amount) in [
            ('year', 'Årsmedlemskap', 130000),
            ('month', 'Auktoritetens erbjudande', 41725),
          ])
            {
              'checkout_interval': interval,
              'name': name,
              'interval': interval,
              'interval_count': 1,
              'amount_minor': amount,
              'currency': 'sek',
            },
        ],
      };
    });
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          apiClientProvider.overrideWithValue(api),
          appConfigProvider.overrideWithValue(
            const AppConfig(
              apiBaseUrl: 'https://api.test',
              subscriptionsEnabled: true,
            ),
          ),
        ],
        child: MaterialApp(
          home: Scaffold(
            body: LiveLessonUpgradeOffer(onViewMembership: () => opened = true),
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();
    await tester.tap(find.textContaining('Månadspriset kunde inte hämtas'));
    await tester.pumpAndSettle();
    expect(find.textContaining('Auktoritetens erbjudande'), findsOneWidget);
    expect(find.textContaining('417,25 kr i månaden'), findsOneWidget);
    expect(find.textContaining('Årsmedlemskap'), findsNothing);
    await tester.tap(find.text('Bli prenumerant'));
    expect(opened, isTrue);
  });
}
