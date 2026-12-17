import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/core/routing/auth_redirect.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/features/gift_cards/data/gift_card_api.dart';
import 'package:aveli/features/gift_cards/presentation/gift_card_navigation.dart';
import 'package:aveli/features/gift_cards/presentation/gift_card_pages.dart';
import 'package:aveli/features/gift_cards/presentation/gift_purchase_button.dart';

const requestId = 'c4616abf-2ff6-505c-b45d-8ef231fab7fd';

void main() {
  test('December display follows Sweden rather than device local month', () {
    expect(isGiftCampaignMonth(DateTime.parse('2026-11-28T22:59:59Z')), false);
    expect(isGiftCampaignMonth(DateTime.parse('2026-11-28T23:00:00Z')), true);
    expect(isGiftCampaignMonth(DateTime.parse('2026-12-31T22:59:59Z')), true);
    expect(isGiftCampaignMonth(DateTime.parse('2026-12-31T23:00:00Z')), false);
    expect(isGiftCampaignMonth(DateTime.parse('2027-11-30T23:00:00Z')), true);
  });

  test('three-card selection survives login and signup', () {
    final location = giftPurchaseLocation(
      (kind: GiftProductKind.course, productId: 'meditation'),
      requestId: requestId,
      trio: true,
    );
    for (final path in [RoutePath.login, RoutePath.signup]) {
      final target = readAuthRedirect(
        Uri(path: path, queryParameters: authRedirectParameters(location)),
      )!;
      expect(giftCardLocation(target), target);
      expect(
        Uri.parse(target).queryParameters,
        Uri.parse(location).queryParameters,
      );
    }
  });

  test('gift checkout auth continuation survives flattened hash reload', () {
    final location = giftPurchaseLocation((
      kind: GiftProductKind.course,
      productId: 'meditation',
    ), requestId: requestId);
    final fields = authRedirectParameters(location);
    expect(fields, {
      'redirect': RoutePath.giftCardPurchase,
      'kind': 'course',
      'product_id': 'meditation',
      'request_id': requestId,
    });
    var target = location;
    for (final route in ['/login', '/signup', '/boot']) {
      final entry = Uri(
        path: route,
        queryParameters: authRedirectParameters(target),
      );
      target = readAuthRedirect(Uri.parse(entry.toString()))!;
      expect(
        Uri.parse(target).queryParameters,
        Uri.parse(location).queryParameters,
      );
    }
    expect(
      readAuthRedirect(
        Uri.parse(
          '/login?redirect=/presentkort/kop&kind=course&product_id=meditation&request_id=$requestId',
        ),
      ),
      location,
    );
    expect(
      readAuthRedirect(
        Uri(
          path: '/login',
          queryParameters: {
            'redirect': location,
            'request_id': '583cb323-7c37-582d-b5f1-609a009b0437',
          },
        ),
      ),
      isNull,
    );
  });

  test('redemption is public year-round, but code never belongs in route', () {
    expect(
      giftCardLocation(RoutePath.giftCardRedeem),
      RoutePath.giftCardRedeem,
    );
    expect(giftCardLocation('${RoutePath.giftCardRedeem}?code=SECRET'), isNull);
    expect(giftCardLocation('//evil.test/presentkort/los-in'), isNull);
    expect(giftCardLocation('https://evil.test/presentkort/los-in'), isNull);
    expect(
      giftCardLocation('/presentkort/order/$requestId?canceled=1'),
      isNotNull,
    );
    expect(
      giftCardLocation('/presentkort/order/$requestId?code=SECRET'),
      isNull,
    );
    expect(
      RoutePath.diagnosticLocation('/presentkort/order/$requestId'),
      RoutePath.giftCardOrder,
    );
  });

  test('direct and hash links survive cold start', () {
    for (final path in [
      RoutePath.giftCards,
      RoutePath.giftCardRedeem,
      '/presentkort/order/$requestId',
    ]) {
      expect(
        initialGiftCardLocation(
          isWeb: true,
          platformRouteName: '/',
          baseUri: Uri.parse('https://app.test/#$path'),
        ),
        path,
      );
      expect(
        initialGiftCardLocation(
          isWeb: true,
          platformRouteName: '/',
          baseUri: Uri.parse('https://app.test$path'),
        ),
        path,
      );
    }
  });

  test('expiry gives the exact Swedish deadline', () {
    expect(
      giftExpiry(DateTime.parse('2027-12-04T13:35:00Z')),
      '4/12 2027 kl. 14.35 (svensk tid)',
    );
  });

  test(
    'redeemed gift resumes canonical account setup before opening courses',
    () {
      const receipt = GiftRedemption(
        title: 'Meditation',
        courseSlug: 'meditation',
      );
      final entry = EntryState.fromJson({
        'can_enter_app': false,
        'onboarding_state': 'incomplete',
        'onboarding_completed': false,
        'membership_active': false,
        'needs_onboarding': true,
        'needs_payment': false,
        'needs_tier_election': false,
        'role': 'learner',
        'membership': {'is_active': false, 'lifecycle_state': 'none'},
      });
      final target = Uri.parse(giftRedemptionDestination(receipt, entry));
      expect(target.path, RoutePath.createProfile);
      expect(readAuthRedirect(target), '/course/meditation');
    },
  );
}
