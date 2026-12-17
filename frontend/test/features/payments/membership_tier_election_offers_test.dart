import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/payments/presentation/membership_tier_election_offers.dart';

import 'support/membership_tier_election_test_support.dart';

String spaces(String text) => text.replaceAll('\u00a0', ' ');

Map<String, dynamic> offer(
  int amount,
  String unit, {
  String currency = 'sek',
  int count = 1,
}) => {
  'amount_minor': amount,
  'currency': currency,
  'interval': unit,
  'interval_count': count,
};

void main() {
  test('Localized SEK prices include the calculated annual savings', () {
    final result = MembershipTierElectionOffers.fromResponse(
      measuredElectionOffers,
    );
    expect(spaces(result.headline), '130 kr/mån');
    expect(result.details.map(spaces), ['1 300 kr/år', 'Spara 260 kr per år']);
  });

  test('Updated amounts work without hard-coded discounts or product names', () {
    final result = MembershipTierElectionOffers.fromResponse({
      'offers': [offer(145000, 'year'), offer(14550, 'month')],
    });
    expect(spaces(result.headline), '145,50 kr/mån');
    expect(result.details.map(spaces), ['1 450 kr/år', 'Spara 296 kr per år']);
  });

  test('Prices in different currencies produce no savings claim', () {
    final result = MembershipTierElectionOffers.fromResponse({
      'offers': [offer(13000, 'month'), offer(10000, 'year', currency: 'eur')],
    });
    expect(result.details.any((line) => line.contains('Spara')), isFalse);
  });

  test('Mismatched billing periods prevent a monthly and annual comparison', () {
    final result = MembershipTierElectionOffers.fromResponse({
      'offers': [offer(39000, 'month', count: 3), offer(130000, 'year')],
    });
    expect(spaces(result.headline), '390 kr/3 månader');
    expect(result.details.any((line) => line.contains('Spara')), isFalse);
  });

  test('A more expensive annual plan produces no savings claim', () {
    final result = MembershipTierElectionOffers.fromResponse({
      'offers': [offer(10000, 'month'), offer(150000, 'year')],
    });
    expect(result.details.any((line) => line.contains('Spara')), isFalse);
  });

  test('Currency precision determines the minor unit', () {
    final result = MembershipTierElectionOffers.fromResponse({
      'offers': [offer(2000, 'month', currency: 'jpy')],
    });
    expect(spaces(result.headline), '2 000 JPY/mån');
  });

  test('Missing or invalid pricing leaves the price unavailable', () {
    for (final response in <Map<String, dynamic>>[
      {},
      {'offers': []},
      {
        'offers': [offer(-1, 'month')],
      },
      {
        'offers': [offer(13000, 'month', count: 0)],
      },
      {
        'offers': [offer(13000, 'quarter')],
      },
      {
        'offers': [offer(13000, 'month', currency: '')],
      },
      {
        'offers': [
          {
            'amount_minor': 1.5,
            'currency': 'sek',
            'interval': 'month',
            'interval_count': 1,
          },
        ],
      },
    ]) {
      expect(
        () => MembershipTierElectionOffers.fromResponse(response),
        throwsFormatException,
      );
    }
  });
}
