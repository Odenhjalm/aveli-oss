import 'package:aveli/core/routing/app_router.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('provider path cancel retains its order even with default hash route', () {
    expect(
      resolveInitialCheckoutLocation(
        isWeb: true,
        platformRouteName: '/',
        baseUri: Uri.parse(
          'https://app.example.invalid/checkout/cancel?special_offer_order_id=order-1',
        ),
      ),
      '/checkout/cancel?special_offer_order_id=order-1',
    );
  });
  test('checkout hash entry wins over the document path', () {
    expect(
      resolveInitialCheckoutLocation(
        isWeb: true,
        platformRouteName: '/',
        baseUri: Uri.parse(
          'https://app.example.invalid/#/checkout/return?special_offer_order_id=order-1',
        ),
      ),
      '/checkout/return?special_offer_order_id=order-1',
    );
    expect(
      resolveInitialCheckoutLocation(
        isWeb: true,
        platformRouteName: '/',
        baseUri: Uri.parse(
          'https://app.example.invalid/checkout/cancel?special_offer_order_id=stale#/offers/current',
        ),
      ),
      isNull,
    );
  });
  String? resolve({
    bool isWeb = true,
    String platformRouteName = '/',
    String baseUri = 'https://studio.example.invalid/',
  }) {
    return resolveInitialLandingLocation(
      isWeb: isWeb,
      platformRouteName: platformRouteName,
      baseUri: Uri.parse(baseUri),
    );
  }

  test('cold web visit to the site root resolves to the landing root', () {
    expect(resolve(), RoutePath.landingRoot);
  });

  test('cold web visit to the landing path keeps that path', () {
    expect(resolve(platformRouteName: RoutePath.landing), RoutePath.landing);
  });

  test('landing query parameters survive the cold-start resolution', () {
    expect(
      resolve(platformRouteName: '${RoutePath.landing}?utm_source=ads'),
      '${RoutePath.landing}?utm_source=ads',
    );
  });

  test('landing resolves from the hash route of a cold web load', () {
    expect(
      resolve(
        platformRouteName: RoutePath.landing,
        baseUri: 'https://studio.example.invalid/#${RoutePath.landing}',
      ),
      RoutePath.landing,
    );
  });

  test('a hash deep link is never collapsed into landing', () {
    expect(
      resolve(
        platformRouteName: RoutePath.login,
        baseUri: 'https://studio.example.invalid/#${RoutePath.login}',
      ),
      isNull,
    );
    expect(
      resolve(
        platformRouteName: '/classroom/42',
        baseUri: 'https://studio.example.invalid/#/classroom/42',
      ),
      isNull,
    );
  });

  test('the browser url only fills in an empty platform route name', () {
    expect(
      resolve(
        platformRouteName: '',
        baseUri: 'https://studio.example.invalid${RoutePath.landing}',
      ),
      RoutePath.landing,
    );
    expect(
      resolve(
        platformRouteName: '',
        baseUri: 'https://studio.example.invalid${RoutePath.login}',
      ),
      isNull,
    );
  });

  test('non-landing web routes do not resolve to landing', () {
    expect(resolve(platformRouteName: RoutePath.login), isNull);
    expect(
      resolve(
        platformRouteName: RoutePath.home,
        baseUri: 'https://studio.example.invalid${RoutePath.home}',
      ),
      isNull,
    );
  });

  test('native cold start never resolves to landing', () {
    expect(resolve(isWeb: false), isNull);
    expect(resolve(isWeb: false, platformRouteName: RoutePath.landing), isNull);
  });


  test('the #_=_ Meta appends to an ad link resolves to landing', () {
    expect(
      resolve(platformRouteName: '_=_', baseUri: 'https://studio.example.invalid/#_=_'),
      RoutePath.landingRoot,
    );
  });

  test('a bare word fragment resolves to landing', () {
    expect(
      resolve(platformRouteName: 'hem', baseUri: 'https://app.example.invalid/#hem'),
      RoutePath.landingRoot,
    );
  });

  test('an in-page anchor fragment resolves to landing', () {
    expect(
      resolve(
        platformRouteName: 'sektion-2',
        baseUri: 'https://studio.example.invalid/#sektion-2',
      ),
      RoutePath.landingRoot,
    );
  });

  test('a rooted fragment is still read as the route it names', () {
    expect(
      resolve(
        platformRouteName: RoutePath.landingRoot,
        baseUri: 'https://studio.example.invalid/#/',
      ),
      RoutePath.landingRoot,
    );
    expect(
      resolve(
        platformRouteName: RoutePath.classroom,
        baseUri: 'https://studio.example.invalid/#/classrooms/classroom-1',
      ),
      isNull,
    );
  });

  test('the four addresses measured on 2026-09-15 all resolve to landing', () {
    expect(
      resolve(platformRouteName: '/', baseUri: 'https://studio.example.invalid/'),
      RoutePath.landingRoot,
    );
    expect(
      resolve(
        platformRouteName: '/?fbclid=abc',
        baseUri: 'https://app.example.invalid/?fbclid=abc',
      ),
      '/?fbclid=abc',
    );
    expect(
      resolve(platformRouteName: '_=_', baseUri: 'https://studio.example.invalid/#_=_'),
      RoutePath.landingRoot,
    );
    expect(
      resolve(platformRouteName: 'hem', baseUri: 'https://app.example.invalid/#hem'),
      RoutePath.landingRoot,
    );
  });
}
