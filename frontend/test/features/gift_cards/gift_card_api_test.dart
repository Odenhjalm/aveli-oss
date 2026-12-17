import 'dart:convert';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/public_content_api_client.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/features/gift_cards/data/gift_card_api.dart';

const orderId = 'c4616abf-2ff6-505c-b45d-8ef231fab7fd';
const product = (kind: GiftProductKind.course, productId: 'meditation');
final quoteJson = <String, dynamic>{
  'available': true,
  'title': 'Meditation',
  'amount_cents': 390000,
  'currency': 'sek',
  'included_membership_months': 12,
  'terms_hash': 'a' * 64,
  'validity_months': 12,
};

class _Adapter implements HttpClientAdapter {
  _Adapter(this.handler);
  final ResponseBody Function(RequestOptions request) handler;
  @override
  void close({bool force = false}) {}
  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<List<int>>? requestStream,
    Future? cancelFuture,
  ) async => handler(options);
}

ResponseBody _json(Object value, [int status = 200]) => ResponseBody.fromString(
  jsonEncode(value),
  status,
  headers: {
    Headers.contentTypeHeader: ['application/json'],
  },
);

void main() {
  test('December availability is public and never starts checkout', () async {
    final seen = <RequestOptions>[];
    final client = ApiClient(
      baseUrl: 'https://api.test',
      tokenStorage: const PublicContentTokenStorage(),
    );
    client.raw.httpClientAdapter = _Adapter((request) {
      seen.add(request);
      return _json(quoteJson);
    });
    final quote = await GiftCardApi(client).availability(product);
    expect(quote.amountCents, 390000);
    expect(seen.single.method, 'GET');
    expect(seen.single.path, '/api/gift-cards/availability');
    expect(seen.single.extra['skipAuth'], true);
    expect(seen.single.queryParameters, {
      'kind': 'course',
      'product_id': 'meditation',
    });
  });

  test(
    'gift checkout uses dedicated endpoint and stable request ID on retry',
    () async {
      final seen = <RequestOptions>[];
      final client = ApiClient(
        baseUrl: 'https://api.test',
        tokenStorage: const PublicContentTokenStorage(),
      );
      client.raw.httpClientAdapter = _Adapter((request) {
        seen.add(request);
        if (seen.length == 1) {
          return _json({
            'status': 'error',
            'error_code': 'gift_card_provider_unavailable',
            'message': 'Försök igen med samma köp.',
          }, 503);
        }
        return _json({
          'order_id': orderId,
          'checkout_url': 'https://checkout.stripe.com/c/pay/cs_test',
          'status': 'pending',
        });
      });
      final api = GiftCardApi(client);
      Future<GiftCheckoutLaunch> attempt() => api.checkout(
        product: product,
        termsHash: 'a' * 64,
        requestId: orderId,
      );
      await expectLater(
        attempt(),
        throwsA(
          isA<ServerFailure>().having(
            (error) => error.message,
            'Swedish message',
            'Försök igen med samma köp.',
          ),
        ),
      );
      expect((await attempt()).orderId, orderId);
      expect(seen.length, 2);
      expect(seen.map((request) => request.path).toSet(), {
        '/api/gift-cards/checkout',
      });
      expect(seen[0].data, seen[1].data);
      expect(seen[0].data, {
        'kind': 'course',
        'product_id': 'meditation',
        'terms_hash': 'a' * 64,
        'request_id': orderId,
      });
    },
  );

  test('disabled purchase configuration prevents transport', () async {
    var calls = 0;
    final client = ApiClient(
      baseUrl: 'https://api.test',
      tokenStorage: const PublicContentTokenStorage(),
    );
    client.raw.httpClientAdapter = _Adapter((request) {
      calls++;
      return _json({});
    });
    await expectLater(
      GiftCardApi(
        client,
        purchasesEnabled: false,
      ).checkout(product: product, termsHash: 'a' * 64, requestId: orderId),
      throwsA(isA<ConfigurationFailure>()),
    );
    expect(calls, 0);
  });

  test('hosted checkout must be a verified Stripe link', () {
    for (final url in [
      'https://checkout.stripe.com.evil.test/c/pay/cs_test',
      'http://checkout.stripe.com/c/pay/cs_test',
      'https://evil.test',
      'javascript:alert(1)',
    ]) {
      expect(
        () => GiftCheckoutLaunch.fromJson({
          'order_id': orderId,
          'checkout_url': url,
          'status': 'pending',
        }),
        throwsFormatException,
      );
    }
    expect(
      () => GiftCheckoutLaunch.fromJson({
        'order_id': orderId,
        'checkout_url': null,
        'status': 'invented',
      }),
      throwsFormatException,
    );
    expect(
      GiftCheckoutLaunch.fromJson({
        'order_id': orderId,
        'checkout_url': null,
        'status': 'issued',
      }).checkoutUrl,
      isNull,
    );
  });

  test('only issued status may reveal a code; URL success does not count', () {
    final data = <String, dynamic>{
      'title': 'Meditation',
      'amount_cents': 390000,
      'currency': 'sek',
      'expires_at': '2027-12-04T13:35:00Z',
    };
    for (final status in [
      'pending',
      'redeemed',
      'failed',
      'refunded',
      'review',
      'expired',
    ]) {
      expect(GiftOrder.fromJson({...data, 'status': status}).code, isNull);
      expect(
        () => GiftOrder.fromJson({...data, 'status': status, 'code': 'SECRET'}),
        throwsFormatException,
      );
    }
    expect(
      () => GiftOrder.fromJson({...data, 'status': 'issued'}),
      throwsFormatException,
    );
    expect(
      () => GiftOrder.fromJson({
        ...data,
        'status': 'issued',
        'code': 'SECRET',
        'expires_at': null,
      }),
      throwsFormatException,
    );
    expect(
      () => GiftOrder.fromJson({
        ...data,
        'order_id': 'different-order',
        'status': 'issued',
        'code': 'SECRET',
      }, expectedOrderId: orderId),
      throwsFormatException,
    );
    expect(
      GiftOrder.fromJson({...data, 'status': 'issued', 'code': 'SECRET'}).code,
      'SECRET',
    );
  });

  test('redemption code is only sent in authenticated POST body', () async {
    final seen = <RequestOptions>[];
    final client = ApiClient(
      baseUrl: 'https://api.test',
      tokenStorage: const PublicContentTokenStorage(),
    );
    client.raw.httpClientAdapter = _Adapter((request) {
      seen.add(request);
      return _json({
        'status': 'redeemed',
        'title': 'Meditation',
        'course_slug': 'meditation',
      });
    });
    expect(
      (await GiftCardApi(client).redeem('  SECRET-CODE  ')).title,
      'Meditation',
    );
    expect(seen.single.method, 'POST');
    expect(seen.single.path, '/api/gift-cards/redeem');
    expect(seen.single.queryParameters, isEmpty);
    expect(seen.single.data, {'code': 'SECRET-CODE'});
    expect(seen.single.extra['skipAuth'], isNot(true));
  });

  test('unavailable or malformed quote never becomes a payable card', () {
    expect(GiftQuote.fromJson({'available': false}).available, false);
    for (final change in [
      {'amount_cents': -1},
      {'amount_cents': '390000'},
      {'currency': 'usd'},
      {'terms_hash': ''},
      {'available': 'true'},
      {'included_membership_months': -12},
      {'validity_months': 6},
    ]) {
      expect(
        () => GiftQuote.fromJson({...quoteJson, ...change}),
        throwsFormatException,
      );
    }
  });
}
