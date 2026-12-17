import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:mocktail/mocktail.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/core/deeplinks/deep_link_service.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/core/routing/app_router.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/paywall/application/checkout_flow.dart';
import 'package:aveli/features/paywall/data/checkout_api.dart';
import 'package:aveli/features/paywall/presentation/checkout_result_page.dart';
import 'package:aveli/features/studio/data/studio_models.dart';
import 'package:aveli/features/studio/data/studio_repository.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';
import 'package:aveli/shared/utils/backend_assets.dart';

import '../../helpers/backend_asset_resolver_stub.dart';

class _FakeTokenStorage implements TokenStorage {
  @override
  Future<void> clear({int? expectedSessionRevision}) async {}

  @override
  Future<String?> readAccessToken() async => null;

  @override
  Future<String?> readRefreshToken() async => null;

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

class _MockAuthRepository extends Mock implements AuthRepository {}

class _RecordingAuthController extends AuthController {
  _RecordingAuthController._(this._observer, {this.events})
    : super(_MockAuthRepository(), _observer);

  factory _RecordingAuthController() =>
      _RecordingAuthController._(AuthHttpObserver());

  factory _RecordingAuthController.withEvents(List<String> events) =>
      _RecordingAuthController._(AuthHttpObserver(), events: events);

  final AuthHttpObserver _observer;
  final List<String>? events;
  int loadSessionCalls = 0;

  @override
  Future<void> loadSession({bool hydrateProfile = true}) async {
    loadSessionCalls += 1;
    events?.add('entry-state');
  }

  @override
  void dispose() {
    _observer.dispose();
    super.dispose();
  }
}

class _RecordingCheckoutApi extends CheckoutApi {
  _RecordingCheckoutApi(this.events)
    : super(_recordingClient((_) async => _jsonResponse({})));

  final List<String> events;

  @override
  Future<CheckoutResolution> resolveMembershipCheckout({
    required String sessionId,
    String? orderId,
  }) async {
    events.add('resolver:$sessionId:${orderId ?? ''}');
    return CheckoutResolution(
      status: CheckoutResolutionStatus.resolved,
      sessionId: sessionId,
      orderId: orderId ?? 'order_resolved',
      entryStateRefreshRequired: true,
    );
  }
}

final _pendingLogo = Completer<BrandLogoRenderInput>().future;
final _pendingBackground = Completer<UiBackgroundRenderInput>().future;

List<Override> _appShellOverrides() {
  return [
    appConfigProvider.overrideWithValue(
      const AppConfig(
        apiBaseUrl: 'http://localhost',
        subscriptionsEnabled: false,
      ),
    ),
    brandLogoRenderInputProvider.overrideWith((ref) => _pendingLogo),
    uiBackgroundRenderInputProvider.overrideWith(
      (ref, key) => _pendingBackground,
    ),
    backendAssetResolverProvider.overrideWith(
      (ref) => TestBackendAssetResolver(),
    ),
  ];
}

void main() {
  for (final path in [
    'lib/features/payments/presentation/subscribe_screen.dart',
    'lib/features/landing/presentation/landing_page.dart',
    'lib/features/courses/presentation/course_intro_page.dart',
  ]) {
    test('ordinary signup copy has no trial promise: $path', () {
      final source = File(path).readAsStringSync();
      expect(source, isNot(contains('30 dagar provperiod')));
      expect(source, isNot(contains("('30 dagar', 'provperiod')")));
      expect(source, isNot(contains('Du får 30 dagar att testa appen')));
      expect(source, isNot(contains('Första månaden är en provperiod')));
    });
  }

  TestWidgetsFlutterBinding.ensureInitialized();

  group('checkout launch contract', () {
    test(
      'membership checkout calls the backend subscription endpoint',
      () async {
        final requests = <RequestOptions>[];
        final api = CheckoutApi(
          _recordingClient((options) async {
            requests.add(options);
            expect(options.path, '/api/billing/create-subscription');
            return _jsonResponse({
              'client_secret': 'cs_secret_membership',
              'session_id': 'cs_membership',
              'order_id': 'order_membership',
            });
          }),
        );

        final launch = await api.createMembershipCheckout(interval: 'month');

        expect(requests, hasLength(1));
        expect(requests.single.path, '/api/billing/create-subscription');
        expect(requests.single.data, {'interval': 'month'});
        expect(launch.clientSecret, 'cs_secret_membership');
        expect(launch.sessionId, 'cs_membership');
        expect(launch.orderId, 'order_membership');
      },
    );

    test(
      'onboarding checkout recovery calls backend projection before creation',
      () async {
        final requests = <RequestOptions>[];
        final api = CheckoutApi(
          _recordingClient((options) async {
            requests.add(options);
            expect(options.method, 'GET');
            expect(options.path, '/api/billing/onboarding-checkout-state');
            expect(options.queryParameters, {'interval': 'month'});
            return _jsonResponse({
              'action': 'resume_checkout',
              'reason': 'open_attempt',
              'launch': {
                'client_secret': 'cs_secret_recovery',
                'session_id': 'cs_recovery',
                'order_id': 'order_recovery',
              },
            });
          }),
        );

        final recovery = await api.getOnboardingCheckoutState(
          interval: 'month',
        );

        expect(requests, hasLength(1));
        expect(
          recovery.action,
          MembershipCheckoutRecoveryAction.resumeCheckout,
        );
        expect(recovery.launch?.clientSecret, 'cs_secret_recovery');
        expect(recovery.launch?.sessionId, 'cs_recovery');
        expect(recovery.launch?.orderId, 'order_recovery');
      },
    );

    test(
      'membership reactivation checkout calls the backend reactivation endpoint',
      () async {
        final requests = <RequestOptions>[];
        final api = CheckoutApi(
          _recordingClient((options) async {
            requests.add(options);
            expect(options.path, '/api/billing/reactivate-membership');
            return _jsonResponse({
              'client_secret': 'cs_secret_reactivation',
              'session_id': 'cs_reactivation',
              'order_id': 'order_reactivation',
            });
          }),
        );

        final launch = await api.createMembershipReactivationCheckout();

        expect(requests, hasLength(1));
        expect(requests.single.path, '/api/billing/reactivate-membership');
        expect(requests.single.data, isNull);
        expect(launch.clientSecret, 'cs_secret_reactivation');
        expect(launch.sessionId, 'cs_reactivation');
        expect(launch.orderId, 'order_reactivation');
      },
    );

    test(
      'course checkout calls the backend course checkout endpoint',
      () async {
        final requests = <RequestOptions>[];
        final api = CheckoutApi(
          _recordingClient((options) async {
            requests.add(options);
            expect(options.path, '/api/checkout/create');
            return _jsonResponse({
              'url': 'https://checkout.test/course',
              'session_id': 'cs_course',
              'order_id': 'order_course',
            });
          }),
        );

        final launch = await api.createCourseCheckout(slug: 'test-kurs');

        expect(requests, hasLength(1));
        expect(requests.single.path, '/api/checkout/create');
        expect(requests.single.data, {'slug': 'test-kurs'});
        expect(launch.url, 'https://checkout.test/course');
        expect(launch.sessionId, 'cs_course');
        expect(launch.orderId, 'order_course');
      },
    );

    test(
      'only the course API verified processing conflict can offer a receipt',
      () async {
        const id = '138a6109-0edf-540a-817c-f4a846c25211';
        final base = <String, Object?>{
          'status': 'error',
          'error_code': 'course_checkout_payment_processing',
          'order_id': id,
          'message': 'Betalningen är registrerad.',
        };
        final api = CheckoutApi(
          _recordingClient((request) async {
            expect(request.path, '/api/checkout/create');
            return _jsonResponse(base, statusCode: 409);
          }),
        );
        await expectLater(
          api.createCourseCheckout(slug: 'course'),
          throwsA(
            isA<PendingCourseReceipt>().having(
              (e) => e.orderId,
              'verified order',
              id,
            ),
          ),
        );
        for (final rejected in [
          {...base, 'order_id': null},
          {...base, 'order_id': 'https://example.invalid'},
          {...base, 'error_code': 'course_checkout_access_review'},
          {...base, 'special_offer_order_id': id},
          {...base, 'bundle_id': id},
        ]) {
          expect(PendingCourseReceipt.fromResponse(409, rejected), isNull);
        }
        expect(PendingCourseReceipt.fromResponse(500, base), isNull);
      },
    );

    test(
      'special offer direct checkout route is retained but retired',
      () async {
        final requests = <RequestOptions>[];
        final api = CheckoutApi(
          _recordingClient((options) async {
            requests.add(options);
            expect(
              options.path,
              '/api/special-offers/offer-1/checkout-session',
            );
            return _jsonResponse({
              'status': 'error',
              'error_code': 'special_offer_direct_checkout_retired',
              'message': 'Special Offer direct checkout is retired.',
            }, statusCode: 410);
          }),
        );

        await expectLater(
          api.createSpecialOfferCheckout(specialOfferId: 'offer-1'),
          throwsA(
            isA<ValidationFailure>().having(
              (failure) => failure.code,
              'code',
              'special_offer_direct_checkout_retired',
            ),
          ),
        );

        expect(requests, hasLength(1));
        expect(
          requests.single.path,
          '/api/special-offers/offer-1/checkout-session',
        );
        expect(requests.single.data, isNull);
      },
    );

    test(
      'membership checkout return calls the backend resolver endpoint',
      () async {
        final requests = <RequestOptions>[];
        final api = CheckoutApi(
          _recordingClient((options) async {
            requests.add(options);
            expect(options.path, '/api/billing/resolve-checkout-session');
            return _jsonResponse({
              'resolution_status': 'pending',
              'session_id': 'cs_membership',
              'order_id': 'order_membership',
              'retry_after_ms': 1500,
            }, statusCode: 202);
          }),
        );

        final resolution = await api.resolveMembershipCheckout(
          sessionId: 'cs_membership',
          orderId: 'order_membership',
        );

        expect(requests, hasLength(1));
        expect(requests.single.path, '/api/billing/resolve-checkout-session');
        expect(requests.single.data, {
          'session_id': 'cs_membership',
          'order_id': 'order_membership',
        });
        expect(resolution.status, CheckoutResolutionStatus.pending);
        expect(resolution.retryAfterMs, 1500);
      },
    );

    test(
      'special offer creation uses the backend execution endpoint',
      () async {
        final requests = <RequestOptions>[];
        final repo = StudioRepository(
          client: _recordingClient((options) async {
            requests.add(options);
            expect(options.path, '/api/teachers/special-offers/execution');
            return _jsonResponse(_specialOfferResponse());
          }),
        );

        final offer = await repo.createSpecialOfferExecution(
          courseIds: const ['course-1', 'course-2'],
          priceAmountCents: 24900,
          productTitle: 'Backend title',
          productDescription: 'Backend description',
          productTagline: 'Backend tagline',
        );

        expect(requests, hasLength(1));
        expect(requests.single.path, '/api/teachers/special-offers/execution');
        expect(requests.single.data, {
          'course_ids': ['course-1', 'course-2'],
          'price_amount_cents': 24900,
          'product_title': 'Backend title',
          'product_description': 'Backend description',
          'product_tagline': 'Backend tagline',
        });
        expect((requests.single.data as Map).containsKey('currency'), isFalse);
        expect((requests.single.data as Map).containsKey('is_active'), isFalse);
        expect(offer.specialOfferId, 'offer-1');
        expect(offer.courseIds, ['course-1', 'course-2']);
        expect(offer.productTitle, 'Backend title');
      },
    );

    test(
      'special offer update sends product-surface intent without DELETE',
      () async {
        final requests = <RequestOptions>[];
        final repo = StudioRepository(
          client: _recordingClient((options) async {
            requests.add(options);
            expect(
              options.path,
              '/api/teachers/special-offers/offer-1/execution',
            );
            return _jsonResponse(
              _specialOfferResponse(
                productTitle: 'Backend normalized title',
                productDescription: null,
                productTagline: null,
                commerceStatus: 'prepare_required',
                blockedReason: 'prepare_required',
              ),
            );
          }),
        );

        final offer = await repo.updateSpecialOfferExecution(
          'offer-1',
          productTitle: '  Backend normalized title  ',
          productDescription: '',
          productTagline: null,
        );

        expect(requests, hasLength(1));
        expect(requests.single.method, isNot('DELETE'));
        expect(requests.single.data, {
          'product_title': '  Backend normalized title  ',
          'product_description': '',
          'product_tagline': null,
        });
        expect(offer.productTitle, 'Backend normalized title');
        expect(offer.productDescription, isNull);
        expect(offer.productTagline, isNull);
      },
    );

    test('special offer model parses backend readiness without Stripe ids', () {
      final state = SpecialOfferExecutionState.fromResponse(
        _specialOfferResponse(
          lifecycleStatus: 'active',
          sellable: true,
          checkoutReady: true,
          prepared: true,
          preparedAt: '2026-05-07T12:00:00Z',
          commerceStatus: 'checkout_ready',
          blockedReason: null,
        ),
      );

      expect(state.sellable, isTrue);
      expect(state.checkoutReady, isTrue);
      expect(state.prepared, isTrue);
      expect(state.preparedAt, DateTime.parse('2026-05-07T12:00:00Z'));
      expect(state.priceCurrency, 'sek');
      expect(state.formattedPrice, '249 kr');
      expect(state.lifecycleStatus, 'active');
      expect(state.commerceStatus, 'checkout_ready');
      expect(state.blockedReason, isNull);
      expect(state.productTitle, 'Backend title');
      expect(state.productDescription, 'Backend description');
      expect(state.productTagline, 'Backend tagline');
      expect(state.productTitleReady, isTrue);
      expect(state.productSurfaceReadyForPrepare, isTrue);

      expect(
        () => SpecialOfferExecutionState.fromResponse({
          ..._specialOfferResponse(),
          'stripe_product_id': 'prod_must_not_enter_frontend',
        }),
        throwsStateError,
      );
      expect(
        () => SpecialOfferExecutionState.fromResponse({
          ..._specialOfferResponse(),
          'active_stripe_price_id': 'price_must_not_enter_frontend',
        }),
        throwsStateError,
      );
    });

    test('special offer model does not synthesize fallback product copy', () {
      final state = SpecialOfferExecutionState.fromResponse(
        _specialOfferResponse(
          productTitle: null,
          productDescription: null,
          productTagline: null,
          commerceStatus: 'product_title_required',
          blockedReason: 'product_title_required',
          productTitleReady: false,
          productDescriptionReady: false,
          productSurfaceReadyForPrepare: false,
          productSurfaceReadyForDiscovery: false,
        ),
      );

      expect(state.productTitle, isNull);
      expect(state.productDescription, isNull);
      expect(state.productTagline, isNull);
      expect(state.blockedReason, 'product_title_required');
    });

    test('special offer model parses backend compositor output metadata', () {
      final state = SpecialOfferExecutionState.fromResponse(
        _specialOfferResponse(
          activeCompositorVersion: 'landscape_luxury_v1',
          activeOutputWidth: 1600,
          activeOutputHeight: 1000,
          activeOutputAspectRatio: 1.6,
          image: const {
            'media_id': 'media-1',
            'state': 'ready',
            'resolved_url': 'https://cdn.test/offer.jpg',
            'compositor_version': 'landscape_luxury_v1',
            'output_width': 1600,
            'output_height': 1000,
            'aspect_ratio': 1.6,
          },
        ),
      );

      expect(state.activeCompositorVersion, 'landscape_luxury_v1');
      expect(state.activeOutputWidth, 1600);
      expect(state.activeOutputHeight, 1000);
      expect(state.activeOutputAspectRatio, 1.6);
      expect(state.image?.compositorVersion, 'landscape_luxury_v1');
      expect(state.image?.outputWidth, 1600);
      expect(state.image?.outputHeight, 1000);
      expect(state.image?.aspectRatio, 1.6);
      expect(state.backendImageAspectRatio, 1.6);
      expect(state.hasRenderableImage, isTrue);
    });

    test(
      'special offer prepare calls backend endpoint without frontend authority',
      () async {
        final requests = <RequestOptions>[];
        final repo = StudioRepository(
          client: _recordingClient((options) async {
            requests.add(options);
            expect(
              options.path,
              '/api/teachers/special-offers/offer-1/prepare',
            );
            return _jsonResponse(
              _specialOfferResponse(
                sellable: true,
                checkoutReady: true,
                prepared: true,
                preparedAt: '2026-05-07T12:00:00Z',
                commerceStatus: 'checkout_ready',
                blockedReason: null,
              ),
            );
          }),
        );

        final offer = await repo.prepareSpecialOffer('offer-1');

        expect(requests, hasLength(1));
        expect(
          requests.single.path,
          '/api/teachers/special-offers/offer-1/prepare',
        );
        expect(requests.single.data, isNull);
        expect(offer.sellable, isTrue);
        expect(offer.checkoutReady, isTrue);
      },
    );

    test(
      'special offer image generation uses backend execution endpoints',
      () async {
        final requests = <RequestOptions>[];
        final repo = StudioRepository(
          client: _recordingClient((options) async {
            requests.add(options);
            return _jsonResponse(_specialOfferResponse());
          }),
        );

        await repo.generateSpecialOfferImage('offer-1');
        await repo.regenerateSpecialOfferImage(
          'offer-1',
          confirmOverwrite: true,
        );
        await repo.activateSpecialOffer('offer-1');

        expect(requests, hasLength(3));
        expect(
          requests.first.path,
          '/api/teachers/special-offers/offer-1/execution/generate',
        );
        expect(requests.first.data, isNull);
        expect(
          requests.last.path,
          '/api/teachers/special-offers/offer-1/activate',
        );
        expect(requests.last.data, {'reason_code': 'teacher_activate'});
        expect(
          requests[1].path,
          '/api/teachers/special-offers/offer-1/execution/regenerate',
        );
        expect(requests[1].data, {'confirm_overwrite': true});
      },
    );

    test(
      'special offer archive calls backend route without hard delete',
      () async {
        final requests = <RequestOptions>[];
        final repo = StudioRepository(
          client: _recordingClient((options) async {
            requests.add(options);
            expect(
              options.path,
              '/api/teachers/special-offers/offer-1/archive',
            );
            return _jsonResponse(
              _specialOfferResponse(
                lifecycleStatus: 'archived',
                sellable: false,
                checkoutReady: false,
                prepared: false,
                commerceStatus: 'offer_not_active',
                blockedReason: 'offer_not_active',
              ),
            );
          }),
        );

        final offer = await repo.archiveSpecialOffer('offer-1');

        expect(requests, hasLength(1));
        expect(requests.single.method, 'POST');
        expect(
          requests.single.path,
          '/api/teachers/special-offers/offer-1/archive',
        );
        expect(requests.single.method.toUpperCase(), isNot('DELETE'));
        expect(requests.single.data, {'reason_code': 'teacher_archive'});
        expect(offer.lifecycleStatus, 'archived');
        expect(offer.sellable, isFalse);
        expect(offer.checkoutReady, isFalse);
      },
    );
  });

  group('redirect handling contract', () {
    testWidgets('checkout result recovers auth before resolving session', (
      tester,
    ) async {
      final events = <String>[];
      final auth = _RecordingAuthController.withEvents(events);
      final router = GoRouter(
        initialLocation:
            '${RoutePath.checkoutReturn}?session_id=cs_result&order_id=order_result',
        routes: [
          GoRoute(
            path: RoutePath.checkoutReturn,
            builder: (context, state) =>
                const CheckoutResultPage(success: true),
          ),
        ],
      );
      addTearDown(router.dispose);

      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            ..._appShellOverrides(),
            authControllerProvider.overrideWith((ref) => auth),
            checkoutApiProvider.overrideWithValue(
              _RecordingCheckoutApi(events),
            ),
          ],
          child: MaterialApp.router(routerConfig: router),
        ),
      );
      await tester.pumpAndSettle();

      expect(events, [
        'entry-state',
        'resolver:cs_result:order_result',
        'entry-state',
      ]);
      expect(auth.loadSessionCalls, 2);
    });

    test('success deep link defers backend refresh to checkout result', () async {
      final auth = _RecordingAuthController();
      final router = _checkoutRouter();
      addTearDown(router.dispose);
      final container = ProviderContainer(
        overrides: [
          authControllerProvider.overrideWith((ref) => auth),
          appRouterProvider.overrideWithValue(router),
        ],
      );
      addTearDown(container.dispose);

      final handled = await container
          .read(deepLinkServiceProvider)
          .handleUri(
            Uri.parse(
              'aveliapp://checkout/return?session_id=cs_deep&order_id=order_deep',
            ),
          );

      expect(handled, isTrue);
      expect(auth.loadSessionCalls, 0);
      final redirect = container.read(checkoutRedirectStateProvider);
      expect(redirect.status, CheckoutRedirectStatus.processing);
      expect(redirect.sessionId, 'cs_deep');
      expect(redirect.orderId, 'order_deep');
      final uri = router.routeInformationProvider.value.uri;
      expect(uri.path, RoutePath.checkoutSuccess);
      expect(uri.queryParameters['session_id'], 'cs_deep');
      expect(uri.queryParameters['order_id'], 'order_deep');
    });

    test(
      'free learner iOS deep link routes home without checkout state',
      () async {
        final auth = _RecordingAuthController();
        final router = _checkoutRouter();
        addTearDown(router.dispose);
        final container = ProviderContainer(
          overrides: [
            authControllerProvider.overrideWith((ref) => auth),
            appConfigProvider.overrideWithValue(
              const AppConfig(
                apiBaseUrl: 'http://localhost',
                subscriptionsEnabled: true,
                releasePosture: 'free_learner',
                iosRuntime: true,
              ),
            ),
            appRouterProvider.overrideWithValue(router),
          ],
        );
        addTearDown(container.dispose);

        final handled = await container
            .read(deepLinkServiceProvider)
            .handleUri(
              Uri.parse(
                'aveliapp://checkout/return?session_id=cs_deep&order_id=order_deep',
              ),
            );

        expect(handled, isTrue);
        expect(auth.loadSessionCalls, 0);
        final redirect = container.read(checkoutRedirectStateProvider);
        expect(redirect.status, CheckoutRedirectStatus.idle);
        expect(redirect.sessionId, isNull);
        expect(router.routeInformationProvider.value.uri.path, RoutePath.home);
      },
    );

    test(
      'success deep link without session id does not imply access',
      () async {
        final auth = _RecordingAuthController();
        final router = _checkoutRouter();
        addTearDown(router.dispose);
        final container = ProviderContainer(
          overrides: [
            authControllerProvider.overrideWith((ref) => auth),
            appRouterProvider.overrideWithValue(router),
          ],
        );
        addTearDown(container.dispose);

        final handled = await container
            .read(deepLinkServiceProvider)
            .handleUri(Uri.parse('aveliapp://checkout/return'));

        expect(handled, isTrue);
        expect(auth.loadSessionCalls, 0);
        final redirect = container.read(checkoutRedirectStateProvider);
        expect(redirect.status, CheckoutRedirectStatus.error);
        expect(redirect.error, 'Betalningssvaret saknar sessions-id.');
        final uri = router.routeInformationProvider.value.uri;
        expect(uri.path, RoutePath.checkoutCancel);
        expect(uri.queryParameters['errored'], '1');
      },
    );

    test(
      'cancel deep link refreshes backend state and stays non-authoritative',
      () async {
        final auth = _RecordingAuthController();
        final router = _checkoutRouter();
        addTearDown(router.dispose);
        final container = ProviderContainer(
          overrides: [
            authControllerProvider.overrideWith((ref) => auth),
            appRouterProvider.overrideWithValue(router),
          ],
        );
        addTearDown(container.dispose);

        final handled = await container
            .read(deepLinkServiceProvider)
            .handleUri(Uri.parse('aveliapp://checkout/cancel'));

        expect(handled, isTrue);
        expect(auth.loadSessionCalls, 1);
        final redirect = container.read(checkoutRedirectStateProvider);
        expect(redirect.status, CheckoutRedirectStatus.canceled);
        expect(
          router.routeInformationProvider.value.uri.path,
          RoutePath.checkoutCancel,
        );
      },
    );
  });

  group('non-authority source contract', () {
    test(
      'ordinary membership checkout uses embedded launch data without hosted URL navigation',
      () {
        final api = _readFrontendSource(
          'lib/features/paywall/data/checkout_api.dart',
        );
        final routePaths = _readFrontendSource(
          'lib/core/routing/route_paths.dart',
        );
        final appRouter = _readFrontendSource(
          'lib/core/routing/app_router.dart',
        );
        final membershipCheckout = _readFrontendSource(
          'lib/features/payments/presentation/subscribe_screen.dart',
        );
        final embeddedWeb = _readFrontendSource(
          'lib/features/payments/presentation/embedded_membership_checkout_surface_web.dart',
        );
        final embeddedHtml = _readFrontendSource(
          'lib/features/payments/presentation/embedded_checkout_html.dart',
        );

        expect(
          routePaths,
          contains("checkoutMembership = '/checkout/membership'"),
        );
        expect(appRouter, contains('path: RoutePath.checkoutMembership'));
        expect(
          appRouter,
          contains(
            'redirect: (context, state) => RoutePath.checkoutMembership',
          ),
        );
        expect(api, contains('MembershipCheckoutLaunch'));
        expect(api, contains("payload['client_secret']"));
        expect(membershipCheckout, contains('class MembershipCheckoutScreen'));
        expect(membershipCheckout, isNot(contains('class SubscribeScreen')));
        expect(
          membershipCheckout,
          contains('EmbeddedMembershipCheckoutSurface'),
        );
        expect(membershipCheckout, contains('launch.clientSecret'));
        expect(membershipCheckout, contains('utan provperiod'));
        expect(
          membershipCheckout,
          isNot(contains('Du får 30 dagar att testa appen')),
        );
        expect(membershipCheckout, contains('Kortuppgifter krävs'));
        expect(membershipCheckout, contains('_EmbeddedCheckoutViewport'));
        expect(membershipCheckout, contains('_EmbeddedCheckoutFrame'));
        expect(membershipCheckout, contains('BorderRadius.circular(18)'));
        expect(membershipCheckout, contains('withValues(alpha: 0.05)'));
        expect(membershipCheckout, contains('withValues(alpha: 0.12)'));
        expect(membershipCheckout, contains('const SizedBox(width: 42)'));
        expect(membershipCheckout, contains('Expanded(flex: 11'));
        expect(membershipCheckout, contains('EdgeInsets.all(20)'));
        expect(membershipCheckout, isNot(contains('height: 560')));
        expect(embeddedWeb, contains("style.overflowY = 'auto'"));
        expect(embeddedWeb, isNot(contains("style.overflow = 'hidden'")));
        expect(embeddedHtml, contains('overflow-y: auto'));
        expect(embeddedHtml, isNot(contains('overflow: hidden')));
        expect(
          membershipCheckout,
          isNot(contains('router.pushNamed(AppRoute.checkout')),
        );
        expect(membershipCheckout, isNot(contains('launch.url')));
      },
    );

    test(
      'embedded membership success polls backend entry state before routing',
      () {
        final membershipCheckout = _readFrontendSource(
          'lib/features/payments/presentation/subscribe_screen.dart',
        );
        final authController = _readFrontendSource(
          'lib/core/auth/auth_controller.dart',
        );
        final embeddedWeb = _readFrontendSource(
          'lib/features/payments/presentation/embedded_membership_checkout_surface_web.dart',
        );
        final embeddedHtml = _readFrontendSource(
          'lib/features/payments/presentation/embedded_checkout_html.dart',
        );
        final embeddedWebView = _readFrontendSource(
          'lib/features/payments/presentation/embedded_membership_checkout_surface_webview.dart',
        );

        expect(
          membershipCheckout,
          contains('await _waitForBackendMembershipConfirmation(uri);'),
        );
        expect(membershipCheckout, contains('resolveMembershipCheckout('));
        expect(membershipCheckout, contains('refreshEntryState()'));
        expect(
          membershipCheckout,
          contains('!entryState.needsMembershipSettlement'),
        );
        expect(
          membershipCheckout,
          matches(RegExp(
            r"if \(entryState\.needsOnboarding\) \{\s*"
            r"final next = entryState\.onboardingState == 'welcome_pending'\s*"
            r"\? RoutePath\.welcome\s*: RoutePath\.createProfile;\s*"
            r"context\.go\(returnTarget\?\.throughEntryStep\(next\) \?\? next\);",
          )),
        );
        expect(
          membershipCheckout,
          contains('context.go(returnTarget?.location ?? RoutePath.home)'),
        );
        expect(
          membershipCheckout,
          isNot(contains('context.go(RoutePath.checkoutMembership)')),
        );
        expect(
          authController,
          contains('Future<EntryState?> refreshEntryState()'),
        );
        expect(embeddedWeb, contains("'onComplete'"));
        expect(
          embeddedWeb,
          contains('widget.onCheckoutRedirect(_successUri())'),
        );
        expect(embeddedHtml, contains('onComplete'));
        expect(embeddedHtml, contains('window.location.href = successUri'));
        expect(embeddedWebView, contains('sessionId: widget.sessionId'));
        expect(embeddedWebView, contains('orderId: widget.orderId'));
      },
    );

    test(
      'onboarding checkout screen consumes backend recovery projection first',
      () {
        final membershipCheckout = _readFrontendSource(
          'lib/features/payments/presentation/subscribe_screen.dart',
        );
        final checkoutApi = _readFrontendSource(
          'lib/features/paywall/data/checkout_api.dart',
        );

        final recoveryCall = membershipCheckout.indexOf(
          'getOnboardingCheckoutState',
        );
        final createCall = membershipCheckout.indexOf(
          'createMembershipCheckout(',
          recoveryCall,
        );

        expect(checkoutApi, contains('billingOnboardingCheckoutState'));
        expect(checkoutApi, contains('MembershipCheckoutRecoveryAction'));
        expect(recoveryCall, greaterThanOrEqualTo(0));
        expect(createCall, greaterThanOrEqualTo(0));
        expect(recoveryCall, lessThan(createCall));
        expect(
          membershipCheckout,
          contains('MembershipCheckoutRecoveryAction.resumeCheckout'),
        );
        expect(
          membershipCheckout,
          contains('MembershipCheckoutRecoveryAction.restartCheckout'),
        );
        expect(
          membershipCheckout,
          contains('MembershipCheckoutRecoveryAction.waitForSettlement'),
        );
        expect(
          membershipCheckout,
          contains('MembershipCheckoutRecoveryAction.contactSupport'),
        );
        expect(membershipCheckout, contains('refreshEntryState()'));
        expect(membershipCheckout, isNot(contains('successUrlMembership')));
        expect(membershipCheckout, isNot(contains('membershipActive = true')));
      },
    );

    test(
      'payment surface has no direct Stripe or Supabase runtime authority',
      () {
        const forbidden = [
          'flutter_stripe',
          'supabase_flutter',
          'Supabase.instance',
          'SupabaseClient',
          'Stripe.instance',
          'PaymentIntent',
          'createToken(',
          'createSource(',
          'createPaymentMethod(',
          'payment_link',
          'paymentLink',
          'app.memberships',
          'canEnterApp = true',
          'membershipActive = true',
          'grantAccess',
        ];

        for (final path in _paymentSurfaceSourceFiles) {
          final source = _readFrontendSource(path);
          for (final token in forbidden) {
            expect(
              source,
              isNot(contains(token)),
              reason: '$path contains $token',
            );
          }
        }
      },
    );

    test(
      'result and WebView handling depend on backend refresh/session state',
      () {
        final result = _readFrontendSource(
          'lib/features/paywall/presentation/checkout_result_page.dart',
        );
        final webView = _readFrontendSource(
          'lib/features/paywall/presentation/checkout_webview_page.dart',
        );
        final deepLinks = _readFrontendSource(
          'lib/core/deeplinks/deep_link_service.dart',
        );

        expect(result, contains('resolveMembershipCheckout('));
        expect(result, contains('readPurchaseReceipt('));
        expect(result, isNot(contains('RoutePath.createProfile')));
        expect(
          webView,
          contains('_hasSessionId(uri) || _hasBackendCheckoutSession()'),
        );
        expect(webView, contains('await _refreshSession();'));
        expect(deepLinks, contains('RoutePath.checkoutSuccess'));
        expect(
          deepLinks,
          isNot(contains('status: CheckoutRedirectStatus.success')),
        );
      },
    );

    test('special offer execution remains backend-owned and non-entitling', () {
      final source = _readFrontendSource(
        'lib/features/studio/presentation/teacher_home_page.dart',
      );
      final previewSource = _readFrontendSource(
        'lib/features/studio/presentation/widgets/special_offer_image_preview.dart',
      );
      final displayOnlySource = '$source\n$previewSource';

      expect(source, contains('createSpecialOfferExecution('));
      expect(source, contains('prepareSpecialOffer('));
      expect(source, contains('generateSpecialOfferImage('));
      expect(source, contains('regenerateSpecialOfferImage('));
      expect(source, contains('archiveSpecialOffer('));
      expect(displayOnlySource, contains('BoxFit.contain'));
      expect(displayOnlySource, isNot(contains('BoxFit.cover')));
      expect(displayOnlySource, isNot(contains('CustomPaint')));
      expect(displayOnlySource, isNot(contains('Canvas(')));
      expect(displayOnlySource, isNot(contains('Positioned(')));
      expect(source, isNot(contains('AppRoute.checkout')));
      expect(source, isNot(contains("checkout['payment_link']")));
      expect(source, isNot(contains('payment_link')));
      expect(source, isNot(contains('app.memberships')));
      expect(source, isNot(contains('membershipActive')));
      expect(source, isNot(contains('canEnterApp')));
      expect(source, isNot(contains('grantAccess')));
    });

    test(
      'special offer authoring UI does not expose removed bundle fields',
      () {
        final pageSource = _readFrontendSource(
          'lib/features/studio/presentation/teacher_home_page.dart',
        );
        final repoSource = _readFrontendSource(
          'lib/features/studio/data/studio_repository.dart',
        );
        final specialOfferRepoSource = _specialOfferRepositorySource(
          repoSource,
        );

        expect(pageSource, isNot(contains('_descriptionController')));
        expect(pageSource, isNot(contains('_isActive')));
        expect(pageSource, isNot(contains("bundle['description']")));
        expect(pageSource, isNot(contains("bundle['is_active']")));
        expect(
          specialOfferRepoSource,
          isNot(contains('/api/teachers/course-bundles')),
        );
        expect(specialOfferRepoSource, isNot(contains("'description'")));
        expect(specialOfferRepoSource, isNot(contains("'currency'")));
        expect(specialOfferRepoSource, isNot(contains("'is_active'")));
        expect(specialOfferRepoSource, isNot(contains('.delete(')));
        expect(specialOfferRepoSource, isNot(contains('DELETE')));
      },
    );

    test('special offer failures do not expose technical exception text', () {
      final source = _readFrontendSource(
        'lib/features/studio/presentation/teacher_home_page.dart',
      );

      expect(source, contains('catch (_)'));
      expect(source, isNot(contains(r'Kunde inte spara paket: $e')));
      expect(source, isNot(contains(r'Kunde inte starta betalning: $e')));
      expect(source, isNot(contains(r'Kunde inte hämta kurser: $error')));
      expect(source, isNot(contains(r'Kunde inte läsa paket: $error')));
    });
  });
}

const _paymentSurfaceSourceFiles = [
  'lib/features/payments/application/billing_providers.dart',
  'lib/features/payments/data/billing_api.dart',
  'lib/features/payments/presentation/embedded_checkout_html.dart',
  'lib/features/payments/presentation/embedded_membership_checkout_surface.dart',
  'lib/features/payments/presentation/embedded_membership_checkout_surface_stub.dart',
  'lib/features/payments/presentation/embedded_membership_checkout_surface_web.dart',
  'lib/features/payments/presentation/embedded_membership_checkout_surface_webview.dart',
  'lib/features/payments/presentation/paywall_prompt.dart',
  'lib/features/payments/presentation/subscribe_screen.dart',
  'lib/features/paywall/application/checkout_flow.dart',
  'lib/features/paywall/application/pricing_providers.dart',
  'lib/features/paywall/data/checkout_api.dart',
  'lib/features/paywall/data/course_pricing_api.dart',
  'lib/features/paywall/presentation/checkout_result_page.dart',
  'lib/features/paywall/presentation/checkout_webview_page.dart',
  'lib/features/studio/data/studio_repository.dart',
  'lib/features/studio/presentation/teacher_home_page.dart',
  'lib/core/deeplinks/deep_link_service.dart',
];

ApiClient _recordingClient(
  Future<ResponseBody> Function(RequestOptions options) handler,
) {
  final client = ApiClient(
    baseUrl: 'http://localhost',
    tokenStorage: _FakeTokenStorage(),
  );
  client.raw.httpClientAdapter = _RecordingAdapter(handler);
  return client;
}

ResponseBody _jsonResponse(
  Map<String, Object?> payload, {
  int statusCode = 200,
}) {
  return ResponseBody.fromString(
    jsonEncode(payload),
    statusCode,
    headers: {
      Headers.contentTypeHeader: ['application/json'],
    },
  );
}

Map<String, Object?> _specialOfferResponse({
  String lifecycleStatus = 'active',
  String? productTitle = 'Backend title',
  String? productDescription = 'Backend description',
  String? productTagline = 'Backend tagline',
  String? activeCompositorVersion,
  int? activeOutputWidth,
  int? activeOutputHeight,
  double? activeOutputAspectRatio,
  bool sellable = false,
  bool checkoutReady = false,
  bool prepared = false,
  String? preparedAt,
  String commerceStatus = 'prepare_required',
  String? blockedReason = 'prepare_required',
  bool productTitleReady = true,
  bool productDescriptionReady = true,
  bool productSurfaceReadyForPrepare = true,
  bool productSurfaceReadyForDiscovery = true,
  Map<String, Object?>? image,
}) {
  return {
    'special_offer_id': 'offer-1',
    'active_output_id': null,
    'active_media_asset_id': null,
    if (activeCompositorVersion != null)
      'active_compositor_version': activeCompositorVersion,
    if (activeOutputWidth != null) 'active_output_width': activeOutputWidth,
    if (activeOutputHeight != null) 'active_output_height': activeOutputHeight,
    if (activeOutputAspectRatio != null)
      'active_output_aspect_ratio': activeOutputAspectRatio,
    'state_hash': 'hash-1',
    'product_title': productTitle,
    'product_description': productDescription,
    'product_tagline': productTagline,
    'attempt_id': null,
    'status': 'draft',
    'text_id': null,
    'source_count': 2,
    'overwrite_applied': false,
    'image_current': false,
    'image_required': true,
    'price_amount_cents': 24900,
    'price_currency': 'sek',
    'formatted_price': '249 kr',
    'sellable': sellable,
    'lifecycle_status': lifecycleStatus,
    'checkout_ready': checkoutReady,
    'prepared': prepared,
    'prepared_at': preparedAt,
    'commerce_status': commerceStatus,
    'blocked_reason': blockedReason,
    'product_title_ready': productTitleReady,
    'product_description_ready': productDescriptionReady,
    'product_surface_ready_for_prepare': productSurfaceReadyForPrepare,
    'product_surface_ready_for_discovery': productSurfaceReadyForDiscovery,
    'course_ids': ['course-1', 'course-2'],
    'image': image,
  };
}

GoRouter _checkoutRouter() {
  return GoRouter(
    initialLocation: '/',
    routes: [
      GoRoute(path: '/', builder: (_, _) => const SizedBox.shrink()),
      GoRoute(path: RoutePath.home, builder: (_, _) => const SizedBox.shrink()),
      GoRoute(
        path: RoutePath.checkoutSuccess,
        builder: (_, _) => const SizedBox.shrink(),
      ),
      GoRoute(
        path: RoutePath.checkoutCancel,
        builder: (_, _) => const SizedBox.shrink(),
      ),
    ],
  );
}

String _readFrontendSource(String frontendRelativePath) {
  final candidates = [
    File(frontendRelativePath),
    File('frontend/$frontendRelativePath'),
  ];
  for (final file in candidates) {
    if (file.existsSync()) {
      return file.readAsStringSync();
    }
  }
  fail(
    'Source file not found in allowed COP-010 surface: $frontendRelativePath',
  );
}

String _specialOfferRepositorySource(String repoSource) {
  final start = repoSource.indexOf('fetchCurrentSpecialOfferExecutionState');
  final end = repoSource.indexOf('createInvitation');
  if (start < 0 || end <= start) {
    throw StateError('Special Offer repository source boundary not found');
  }
  return repoSource.substring(start, end);
}
