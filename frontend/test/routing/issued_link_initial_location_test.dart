import 'package:aveli/core/routing/app_router.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  String? resolve(String base, {String platform = '/', bool web = true}) =>
      resolveInitialIssuedLinkLocation(
        isWeb: web,
        platformRouteName: platform,
        baseUri: Uri.parse(base),
      );

  const family = '00000000-0000-4000-8000-000000000202';

  test('a practice link keeps its token as a path, a hash or a platform route', () {
    expect(
      resolve('https://app.example/practice/invite/tok_1'),
      '/practice/invite/tok_1',
    );
    expect(
      resolve('https://app.example/practice/invite/tok_1?rebooks=b_7'),
      '/practice/invite/tok_1?rebooks=b_7',
    );
    expect(
      resolve('https://app.example/#/practice/invite/tok_1'),
      '/practice/invite/tok_1',
    );
    expect(
      resolve('https://app.example/', platform: '/practice/invite/tok_2'),
      '/practice/invite/tok_2',
    );
    expect(
      resolve(
        'aveli://app/',
        platform: '/practice/invite/tok_3',
        web: false,
      ),
      '/practice/invite/tok_3',
    );
  });

  test('the return from the account step keeps its context and outcome', () {
    expect(
      resolve(
        'https://app.example/pro/account-step/requirements/$family?outcome=return',
      ),
      '/pro/account-step/requirements/$family?outcome=return',
    );
    expect(
      resolve(
        'https://app.example/pro/account-step/result/$family?outcome=refresh',
      ),
      '/pro/account-step/result/$family?outcome=refresh',
    );
    expect(
      resolve('https://app.example/settings?connectOutcome=return'),
      '/settings?connectOutcome=return',
    );
    expect(
      resolve('https://app.example/settings?connectOutcome=refresh'),
      '/settings?connectOutcome=refresh',
    );
  });

  test('the return from a session Checkout keeps its outcome', () {
    expect(
      resolve('https://app.example/booking?checkout=return'),
      '/booking?checkout=return',
    );
    expect(
      resolve('https://app.example/booking?checkout=cancel'),
      '/booking?checkout=cancel',
    );
    expect(
      resolve('https://app.example/#/booking?checkout=return'),
      '/booking?checkout=return',
    );
  });

  test('another hash route never resolves to the hosting path', () {
    expect(
      resolve('https://app.example/practice/invite/tok_1#/classrooms/42'),
      isNull,
    );
    expect(
      resolve('https://app.example/settings?connectOutcome=return#/home'),
      isNull,
    );
  });

  test('neighbouring and incomplete addresses are not issued links', () {
    for (final address in [
      '/',
      '/practice/invite',
      '/practice/invite/',
      '/practice/invite/a/extra',
      '/practice/bookings',
      '/practice/bookings/b_1',
      '/invite/tok_1',
      '/pro/account-step/requirements',
      '/pro/account-step/requirements/',
      '/pro/review',
      '/settings',
      '/settings?connectOutcome=other',
      '/settings?ku90Year=2027',
      '/booking',
      '/booking?checkout=paid',
      '/booking?session_id=cs_test_1',
      '/checkout/return?checkout=return',
    ]) {
      expect(resolve('https://app.example$address'), isNull, reason: address);
    }
    expect(
      resolve('https://app.example/practice/invite/tok_1', web: false),
      isNull,
    );
  });
}
