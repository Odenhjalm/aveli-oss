import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:aveli/features/paywall/application/membership_upgrade_offers.dart';
import 'package:aveli/features/classrooms/data/live_classroom_transport_authority_repository.dart';
import 'package:aveli/features/classrooms/presentation/live_lesson_upgrade_offer.dart';

void main() {
  test('denial preserves the backend upgrade decision', () {
    expect(
      authorityReasonForResponseForTest(
        statusCode: 403,
        detail: 'free_live_lesson_upgrade_required',
      ),
      liveClassroomTransportUpgradeRequiredReason,
    );
  });

  testWidgets('offers membership without presenting a connection error', (
    tester,
  ) async {
    var opened = false;
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          membershipUpgradeOffersProvider.overrideWith(
            (ref) async => const [
              MembershipUpgradePrice(
                name: 'Månadsmedlemskap',
                price: '130 kr i månaden',
                checkoutInterval: 'month',
              ),
            ],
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
    expect(find.byType(AlertDialog), findsOneWidget);
    expect(find.text('Du har använt din gratislektion'), findsOneWidget);
    expect(find.textContaining('delta i fler livelektioner'), findsOneWidget);
    expect(find.textContaining('130 kr i månaden'), findsOneWidget);
    await tester.tap(find.text('Bli prenumerant'));
    expect(opened, isTrue);
  });
}
