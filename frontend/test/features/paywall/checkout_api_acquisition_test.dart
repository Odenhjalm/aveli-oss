import 'dart:convert';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:aveli/core/consent/consent_service.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/features/offers/navigation/special_offer_navigation.dart';
import 'package:aveli/features/paywall/data/checkout_api.dart';

import '../../helpers/special_offer_price_quote_test_utils.dart';

class _FakeTokenStorage implements TokenStorage {
  @override
  Future<void> clear({int? expectedSessionRevision}) async {}

  @override
  Future<String?> readAccessToken() async => 'access-token';

  @override
  Future<String?> readRefreshToken() async => 'refresh-token';

  @override
  Future<void> saveTokens({
    required String accessToken,
    required String refreshToken,
    bool Function()? shouldAcceptSession,
    int? expectedSessionRevision,
  }) async {}

  @override
  Future<void> updateAccessToken(String accessToken) async {}
}

class _RecordingAdapter implements HttpClientAdapter {
  _RecordingAdapter(this._handler);

  final Future<ResponseBody> Function(RequestOptions options) _handler;

  @override
  void close({bool force = false}) {}

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<List<int>>? requestStream,
    Future? cancelFuture,
  ) {
    return _handler(options);
  }
}

class _SignalBridge implements MetaPixelBridge {
  bool _loaded = false;
  Map<String, String?>? cookies = {
    'fbp': 'fb.1.1700000000000.123456789',
    'fbc': 'fb.1.1700000000000.example-click',
  };

  @override
  void load(String pixelId) => _loaded = true;

  @override
  bool get isLoaded => _loaded;

  @override
  void revoke() => _loaded = false;

  @override
  void flush() {}

  @override
  Map<String, String?>? clickIds() => cookies;

  @override
  MetaPixelDispatch track(
    String eventName,
    Map<String, Object?> params, {
    String? eventId,
  }) => MetaPixelDispatch.dropped;
}

ApiClient _acquisitionClient(List<RequestOptions> requests) {
  final client = ApiClient(
    baseUrl: 'https://api.test',
    tokenStorage: _FakeTokenStorage(),
  );
  client.raw.httpClientAdapter = _RecordingAdapter((options) async {
    requests.add(options);
    return ResponseBody.fromString(
      jsonEncode({
        'url': 'https://checkout.test/acquisition',
        'session_id': 'cs_acquisition',
        'order_id': 'order_acquisition',
      }),
      200,
      headers: {
        Headers.contentTypeHeader: ['application/json'],
      },
    );
  });
  return client;
}

Future<CheckoutLaunch> _createAcquisition(CheckoutApi api) =>
    api.createSpecialOfferAcquisitionCheckout(
      specialOfferId: 'offer-id',
      acquisitionIntentId: 'intent-id',
      acquisitionIntentToken: 'intent-token',
      expectedQuoteId: 'quote-1',
    );

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() => FlutterSecureStorage.setMockInitialValues({}));

  test(
    'acquisition checkout reads current consent and omits the signal after withdrawal',
    () async {
      final requests = <RequestOptions>[];
      final bridge = _SignalBridge();
      final consent = ConsentService(bridge: bridge, pixelId: 'signal-test');
      addTearDown(consent.dispose);
      await consent.hydrate();
      await consent.grantMarketing();
      final api = CheckoutApi(
        _acquisitionClient(requests),
        marketingSignalSource: consent.marketingSignal,
      );

      await _createAcquisition(api);
      expect(requests.length, 1);
      final body = requests.first.data as Map;
      expect(body['expected_quote_id'], 'quote-1');
      expect(body['acquisition_intent_id'], 'intent-id');
      expect(body['acquisition_intent_token'] == 'intent-token', isTrue);
      final signal = body['marketing_signal'] as Map;
      expect(signal['consent_version'], ConsentService.consentVersion);
      expect(signal['fbp'] == bridge.cookies!['fbp'], isTrue);
      expect(signal['fbc'] == bridge.cookies!['fbc'], isTrue);
      expect(signal.length, 3);

      await consent.declineMarketing();
      await _createAcquisition(api);
      expect(requests.length, 2);
      final afterWithdrawal = requests.last.data as Map;
      expect(afterWithdrawal.containsKey('marketing_signal'), isFalse);
      expect(afterWithdrawal['expected_quote_id'], 'quote-1');
    },
  );

  for (final scenario in [
    'unset',
    'declined',
    'missing cookie',
    'disabled pixel',
  ]) {
    test(
      'acquisition checkout with $scenario carries no marketing signal',
      () async {
        final requests = <RequestOptions>[];
        final bridge = _SignalBridge();
        if (scenario == 'missing cookie') bridge.cookies = null;
        final consent = ConsentService(
          bridge: bridge,
          pixelId: scenario == 'disabled pixel' ? '' : 'signal-test',
        );
        addTearDown(consent.dispose);
        await consent.hydrate();
        if (scenario == 'declined') {
          await consent.declineMarketing();
        } else if (scenario != 'unset') {
          await consent.grantMarketing();
        }
        final api = CheckoutApi(
          _acquisitionClient(requests),
          marketingSignalSource: consent.marketingSignal,
        );
        await _createAcquisition(api);
        expect(requests.length, 1);
        expect(
          (requests.single.data as Map).containsKey('marketing_signal'),
          isFalse,
        );
      },
    );
  }

  test(
    'an unavailable consent source does not block acquisition or invent a signal',
    () async {
      final requests = <RequestOptions>[];
      final api = CheckoutApi(
        _acquisitionClient(requests),
        marketingSignalSource: () => throw StateError('unavailable'),
      );
      final launch = await _createAcquisition(api);
      expect(launch.orderId, 'order_acquisition');
      expect(requests.length, 1);
      expect(
        (requests.single.data as Map).containsKey('marketing_signal'),
        isFalse,
      );
    },
  );

  test(
    'membership checkout carries opaque acquisition intent fields',
    () async {
      final requests = <RequestOptions>[];
      final client = ApiClient(
        baseUrl: 'https://api.test',
        tokenStorage: _FakeTokenStorage(),
      );
      client.raw.httpClientAdapter = _RecordingAdapter((options) async {
        requests.add(options);
        return ResponseBody.fromString(
          jsonEncode({
            'client_secret': 'client_secret',
            'session_id': 'cs_test',
            'order_id': 'order_test',
          }),
          200,
          headers: {
            Headers.contentTypeHeader: ['application/json'],
          },
        );
      });

      final launch = await CheckoutApi(client).createMembershipCheckout(
        interval: 'month',
        acquisitionIntentId: 'intent-id',
        acquisitionIntentToken: 'intent-token',
      );

      expect(launch.sessionId, 'cs_test');
      expect(requests.length, 1);
      final request = requests.single;
      expect(request.method, 'POST');
      expect(request.path, ApiPaths.billingCreateSubscription);
      expect(request.headers['Authorization'] == 'Bearer access-token', isTrue);
      final body = request.data as Map;
      expect(body['interval'], 'month');
      expect(body['acquisition_intent_id'], 'intent-id');
      expect(body['acquisition_intent_token'] == 'intent-token', isTrue);
      expect(body.containsKey('marketing_signal'), isFalse);
    },
  );

  test(
    'special offer checkout binds the displayed quote and reads the server total',
    () async {
      final requests = <RequestOptions>[];
      final client = ApiClient(
        baseUrl: 'https://api.test',
        tokenStorage: _FakeTokenStorage(),
      );
      client.raw.httpClientAdapter = _RecordingAdapter((options) async {
        requests.add(options);
        return ResponseBody.fromString(
          jsonEncode({
            'url': 'https://checkout.test/acquisition',
            'session_id': 'cs_acquisition',
            'order_id': 'order_acquisition',
            'price_quote': specialOfferPriceQuotePayload(
              ownedCourses: [specialOfferOwnedCourseCreditPayload()],
            ),
          }),
          200,
          headers: {
            Headers.contentTypeHeader: ['application/json'],
          },
        );
      });

      final launch = await CheckoutApi(client)
          .createSpecialOfferAcquisitionCheckout(
            specialOfferId: 'offer-id',
            acquisitionIntentId: 'intent-id',
            acquisitionIntentToken: 'intent-token',
            expectedQuoteId: 'quote-1',
          );

      expect(launch.sessionId, 'cs_acquisition');
      expect(launch.priceQuote?.payableAmountCents, 300000);
      expect(launch.priceQuote?.quoteId, 'quote-1');
      expect(
        launch.priceQuote?.ownedCourses.single.formattedPaidAmount,
        '1 490 kr',
      );
      expect(
        launch.priceQuote?.ownedCourses.single.formattedDeduction,
        '990 kr',
      );
      expect(requests.length, 1);
      final request = requests.single;
      expect(request.method, 'POST');
      expect(
        request.path,
        ApiPaths.specialOfferAcquisitionCheckoutSession('offer-id'),
      );
      expect(request.headers['Authorization'] == 'Bearer access-token', isTrue);
      final body = request.data as Map;
      expect(body['acquisition_intent_id'], 'intent-id');
      expect(body['acquisition_intent_token'] == 'intent-token', isTrue);
      expect(body['expected_quote_id'], 'quote-1');
      expect(body.containsKey('marketing_signal'), isFalse);
    },
  );

  test(
    'special offer acquisition checkout carries preserved authority context',
    () async {
      final requests = <RequestOptions>[];
      final client = ApiClient(
        baseUrl: 'https://api.test',
        tokenStorage: _FakeTokenStorage(),
      );
      client.raw.httpClientAdapter = _RecordingAdapter((options) async {
        requests.add(options);
        return ResponseBody.fromString(
          jsonEncode({
            'url': 'https://checkout.test/acquisition',
            'session_id': 'cs_acquisition',
            'order_id': 'order_acquisition',
          }),
          200,
          headers: {
            Headers.contentTypeHeader: ['application/json'],
          },
        );
      });

      const authorityContext = SpecialOfferAuthorityContext(
        eligibilityId: 'eligibility-1',
        sourceAuthority: 'intro_transition_milestone',
        courseGroupId: 'family-1',
        premiumOfferFamilyBindingId: 'binding-1',
        specialOfferId: 'offer-id',
      );

      await CheckoutApi(client).createSpecialOfferAcquisitionCheckout(
        specialOfferId: 'offer-id',
        acquisitionIntentId: 'intent-id',
        acquisitionIntentToken: 'intent-token',
        authorityContext: authorityContext,
      );

      expect(requests.length, 1);
      final body = requests.single.data as Map;
      expect(body['acquisition_intent_id'], 'intent-id');
      expect(body['acquisition_intent_token'] == 'intent-token', isTrue);
      expect(body['eligibility_id'], 'eligibility-1');
      expect(body['source_authority'], 'intro_transition_milestone');
      expect(body['course_group_id'], 'family-1');
      expect(body['premium_offer_family_binding_id'], 'binding-1');
      expect(body['special_offer_id'], 'offer-id');
      expect(body.containsKey('marketing_signal'), isFalse);
    },
  );

  test(
    'special offer acquisition checkout rejects missing acquisition fields',
    () async {
      final requests = <RequestOptions>[];
      final client = ApiClient(
        baseUrl: 'https://api.test',
        tokenStorage: _FakeTokenStorage(),
      );
      client.raw.httpClientAdapter = _RecordingAdapter((options) async {
        requests.add(options);
        return ResponseBody.fromString(
          jsonEncode({
            'url': 'https://checkout.test/acquisition',
            'session_id': 'cs_acquisition',
            'order_id': 'order_acquisition',
          }),
          200,
          headers: {
            Headers.contentTypeHeader: ['application/json'],
          },
        );
      });

      await expectLater(
        CheckoutApi(client).createSpecialOfferAcquisitionCheckout(
          specialOfferId: 'offer-id',
          acquisitionIntentId: ' ',
          acquisitionIntentToken: 'intent-token',
        ),
        throwsA(
          isA<ValidationFailure>().having(
            (failure) => failure.code,
            'code',
            'acquisition_intent_required',
          ),
        ),
      );

      expect(requests.isEmpty, isTrue);
    },
  );
}
