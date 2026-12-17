import 'package:aveli/core/errors/app_failure.dart';
import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:mocktail/mocktail.dart';

import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/auth/auth_http_observer.dart';
import 'package:aveli/core/consent/consent_service.dart';
import 'package:aveli/core/consent/consent_storage.dart';
import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/paywall/data/checkout_api.dart';
import 'package:aveli/features/paywall/presentation/checkout_result_page.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';
import 'package:aveli/shared/utils/backend_assets.dart';

import '../../helpers/backend_asset_resolver_stub.dart';

class _RecordedTrack {
  _RecordedTrack(this.eventName, this.params, this.eventId);

  final String eventName;
  final Map<String, Object?> params;
  final String? eventId;
}

class _CountingBridge implements MetaPixelBridge {
  final List<String> loads = <String>[];
  final List<_RecordedTrack> tracks = <_RecordedTrack>[];

  @override
  void load(String pixelId) => loads.add(pixelId);

  MetaPixelDispatch dispatch = MetaPixelDispatch.sent;

  int flushes = 0;

  final List<_RecordedTrack> attempts = <_RecordedTrack>[];

  @override
  MetaPixelDispatch track(
    String eventName,
    Map<String, Object?> params, {
    String? eventId,
  }) {
    final recorded = _RecordedTrack(eventName, Map.of(params), eventId);
    attempts.add(recorded);
    if (dispatch == MetaPixelDispatch.sent) tracks.add(recorded);
    return dispatch;
  }

  @override
  void flush() => flushes++;

  @override
  bool get isLoaded => loads.isNotEmpty;

  Map<String, String?>? clickIdsValue;

  @override
  Map<String, String?>? clickIds() => clickIdsValue;

  @override
  void revoke() {}
}

class _MemoryConsentStorage extends ConsentStorage {
  _MemoryConsentStorage();

  final Map<String, String> choices = <String, String>{};
  final Map<String, String> versions = <String, String>{};
  final Map<String, String> registrationEventIds = <String, String>{};
  final Map<String, String> pendingDecisions = <String, String>{};
  bool pendingWithdrawal = false;
  Set<String> trackedOrders = <String>{};

  @override
  Future<String?> readPendingDecision({required String accountId}) async =>
      pendingDecisions[accountId];

  @override
  Future<void> writePendingDecision({
    required String accountId,
    required String value,
  }) async {
    pendingDecisions[accountId] = value;
  }

  @override
  Future<void> clearPendingDecision({required String accountId}) async {
    pendingDecisions.remove(accountId);
  }

  @override
  Future<bool> readPendingWithdrawal() async => pendingWithdrawal;

  @override
  Future<void> writePendingWithdrawal(bool pending) async {
    pendingWithdrawal = pending;
  }

  static String _scope(String? accountId) =>
      (accountId == null || accountId.isEmpty) ? '' : accountId;

  String? get choice => choices[''];

  set choice(String? value) {
    if (value == null) {
      choices.remove('');
    } else {
      choices[''] = value;
    }
  }

  String? get version => versions[''];

  set version(String? value) {
    if (value == null) {
      versions.remove('');
    } else {
      versions[''] = value;
    }
  }

  @override
  Future<String?> readChoice({String? accountId}) async =>
      choices[_scope(accountId)];

  @override
  Future<String?> readVersion({String? accountId}) async =>
      versions[_scope(accountId)];

  @override
  Future<void> writeChoice({
    required String choice,
    required int version,
    String? accountId,
  }) async {
    choices[_scope(accountId)] = choice;
    versions[_scope(accountId)] = '$version';
  }

  @override
  Future<void> clearChoice({String? accountId}) async {
    choices.remove(_scope(accountId));
    versions.remove(_scope(accountId));
  }

  @override
  Future<Set<String>> readTrackedOrders() async => Set.of(trackedOrders);

  @override
  Future<void> writeTrackedOrders(Set<String> orderIds) async {
    trackedOrders = Set.of(orderIds);
  }

  @override
  Future<String?> readRegistrationEventId({required String accountId}) async =>
      registrationEventIds[accountId];

  @override
  Future<void> writeRegistrationEventId({
    required String accountId,
    required String eventId,
  }) async {
    registrationEventIds[accountId] = eventId;
  }
}

class _MockAuthRepository extends Mock implements AuthRepository {}

class _RecordingAuthController extends AuthController {
  _RecordingAuthController._(this._observer)
    : super(_MockAuthRepository(), _observer);

  factory _RecordingAuthController() =>
      _RecordingAuthController._(AuthHttpObserver());

  final AuthHttpObserver _observer;

  @override
  Future<void> loadSession({bool hydrateProfile = true}) async {}

  @override
  void dispose() {
    _observer.dispose();
    super.dispose();
  }
}

class _StubCheckoutApi extends Fake implements CheckoutApi {
  _StubCheckoutApi(this._resolution);

  final CheckoutResolution Function(String sessionId, String? orderId)
  _resolution;

  @override
  Future<CheckoutResolution> resolveMembershipCheckout({
    required String sessionId,
    String? orderId,
  }) async => _resolution(sessionId, orderId);
}

class _OwnerReceiptApi extends Fake implements CheckoutApi {
  @override
  Future<PurchaseReceipt> readPurchaseReceipt({
    String? orderId,
    String? sessionId,
  }) async {
    expect(orderId, 'order_specific');
    expect(sessionId, 'cs_specific');
    return const PurchaseReceipt(
      orderId: 'order_specific',
      status: PurchaseReceiptStatus.fulfilled,
      amountCents: 1500,
      currency: 'sek',
      courseSlug: 'min-kurs',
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

GoRouter _resultRouter() {
  return GoRouter(
    initialLocation:
        '${RoutePath.checkoutReturn}?session_id=cs_result&order_id=order_result',
    routes: [
      GoRoute(
        path: RoutePath.checkoutReturn,
        builder: (context, state) => const CheckoutResultPage(success: true),
      ),
    ],
  );
}

Future<void> _pumpResultPage(
  WidgetTester tester, {
  required ConsentService consentService,
  required CheckoutApi api,
  required GoRouter router,
}) async {
  final auth = _RecordingAuthController();
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        ..._appShellOverrides(),
        authControllerProvider.overrideWith((ref) => auth),
        checkoutApiProvider.overrideWithValue(api),
        consentServiceProvider.overrideWith((ref) => consentService),
      ],
      child: MaterialApp.router(routerConfig: router),
    ),
  );
}

Future<ConsentService> _grantedConsentService(
  _CountingBridge bridge,
  _MemoryConsentStorage storage,
) async {
  final service = ConsentService(
    bridge: bridge,
    storage: storage,
    pixelId: 'px-test',
  );
  await service.hydrate();
  await service.grantMarketing();
  return service;
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  testWidgets(
    'a contradictory return displays no receipt and never starts verification',
    (tester) async {
      final router = GoRouter(
        initialLocation:
            '/checkout/return?session_id=cs_x&purchase_order_id=A&order_id=B',
        routes: [
          GoRoute(
            path: '/checkout/return',
            builder: (_, __) => const CheckoutResultPage(success: true),
          ),
        ],
      );
      addTearDown(router.dispose);
      final consent = await _grantedConsentService(
        _CountingBridge(),
        _MemoryConsentStorage(),
      );
      await _pumpResultPage(
        tester,
        consentService: consent,
        api: _OwnerReceiptApi(),
        router: router,
      );
      await tester.pumpAndSettle();
      expect(
        find.textContaining('Köplänken innehåller motstridiga uppgifter'),
        findsOneWidget,
      );
      expect(find.text('Betalningen är bekräftad'), findsNothing);
      expect(find.text('Öppna kursen'), findsNothing);
    },
  );
  testWidgets(
    'a course cancel link shows the actual fulfilled order and opens its course',
    (tester) async {
      final router = GoRouter(
        initialLocation:
            '/checkout/cancel?purchase_order_id=order_specific&session_id=cs_specific',
        routes: [
          GoRoute(
            path: '/checkout/cancel',
            builder: (_, __) => const CheckoutResultPage(success: false),
          ),
          GoRoute(
            path: '/course/:slug',
            builder: (_, state) => Text('Kurs ${state.pathParameters["slug"]}'),
          ),
        ],
      );
      addTearDown(router.dispose);
      final consent = await _grantedConsentService(
        _CountingBridge(),
        _MemoryConsentStorage(),
      );
      await _pumpResultPage(
        tester,
        consentService: consent,
        api: _OwnerReceiptApi(),
        router: router,
      );
      await tester.pumpAndSettle();
      expect(find.text('Betalningen är bekräftad'), findsOneWidget);
      await tester.tap(find.text('Öppna kursen'));
      await tester.pumpAndSettle();
      expect(find.text('Kurs min-kurs'), findsOneWidget);
    },
  );
  testWidgets(
    'persistent 503 stops after four reads, manual refresh confirms without a new purchase',
    (tester) async {
      var calls = 0;
      final api = _StubCheckoutApi((session, order) {
        calls++;
        if (calls < 5)
          throw CheckoutResolutionException(
            statusCode: 503,
            detail: 'stripe_unavailable',
            failure: ServerFailure(message: 'Otillgängligt'),
          );
        return CheckoutResolution(
          status: CheckoutResolutionStatus.resolved,
          sessionId: session,
          orderId: order!,
          entryStateRefreshRequired: true,
          amountTotalMinorUnits: 9900,
          currency: 'sek',
        );
      });
      final router = _resultRouter();
      addTearDown(router.dispose);
      final consent = await _grantedConsentService(
        _CountingBridge(),
        _MemoryConsentStorage(),
      );
      await _pumpResultPage(
        tester,
        consentService: consent,
        api: api,
        router: router,
      );
      for (final seconds in [2, 4, 8, 60]) {
        await tester.pump(Duration(seconds: seconds));
      }
      expect(calls, 4);
      expect(find.text('Kontrollera igen'), findsOneWidget);
      await tester.tap(find.text('Kontrollera igen'));
      await tester.pumpAndSettle();
      expect(calls, 5);
      expect(find.text('Betalningen är bekräftad'), findsOneWidget);
    },
  );

  testWidgets('terminal successful resolution fires exactly one Purchase with '
      'value, currency and eventId = order_id', (tester) async {
    final bridge = _CountingBridge();
    final storage = _MemoryConsentStorage();
    final consentService = await _grantedConsentService(bridge, storage);
    final api = _StubCheckoutApi(
      (sessionId, orderId) => CheckoutResolution(
        status: CheckoutResolutionStatus.alreadyResolved,
        sessionId: sessionId,
        orderId: orderId ?? 'order_result',
        entryStateRefreshRequired: true,
        amountTotalMinorUnits: 9900,
        currency: 'sek',
      ),
    );
    final router = _resultRouter();
    addTearDown(router.dispose);

    await _pumpResultPage(
      tester,
      consentService: consentService,
      api: api,
      router: router,
    );
    await tester.pumpAndSettle();

    final purchases = bridge.tracks
        .where((t) => t.eventName == 'Purchase')
        .toList();
    expect(purchases, hasLength(1));
    expect(purchases.single.params, {'value': 99.0, 'currency': 'sek'});
    expect(purchases.single.eventId, 'order_result');
    expect(storage.trackedOrders, {'order_result'});
  });

  testWidgets(
    'a reload that resolves already_resolved again does not fire a second '
    'Purchase',
    (tester) async {
      final bridge = _CountingBridge();
      final storage = _MemoryConsentStorage();
      CheckoutResolution resolution(String sessionId, String? orderId) =>
          CheckoutResolution(
            status: CheckoutResolutionStatus.alreadyResolved,
            sessionId: sessionId,
            orderId: orderId ?? 'order_result',
            entryStateRefreshRequired: true,
            amountTotalMinorUnits: 9900,
            currency: 'sek',
          );

      final firstService = await _grantedConsentService(bridge, storage);
      final firstRouter = _resultRouter();
      addTearDown(firstRouter.dispose);
      await _pumpResultPage(
        tester,
        consentService: firstService,
        api: _StubCheckoutApi(resolution),
        router: firstRouter,
      );
      await tester.pumpAndSettle();
      expect(
        bridge.tracks.where((t) => t.eventName == 'Purchase'),
        hasLength(1),
      );

      final reloadBridge = _CountingBridge();
      final reloadService = await _grantedConsentService(reloadBridge, storage);
      final reloadRouter = _resultRouter();
      addTearDown(reloadRouter.dispose);
      await _pumpResultPage(
        tester,
        consentService: reloadService,
        api: _StubCheckoutApi(resolution),
        router: reloadRouter,
      );
      await tester.pumpAndSettle();

      expect(
        reloadBridge.tracks.where((t) => t.eventName == 'Purchase'),
        isEmpty,
      );
    },
  );

  testWidgets('a pending resolution fires no Purchase', (tester) async {
    final bridge = _CountingBridge();
    final storage = _MemoryConsentStorage();
    final consentService = await _grantedConsentService(bridge, storage);
    final api = _StubCheckoutApi(
      (sessionId, orderId) => CheckoutResolution(
        status: CheckoutResolutionStatus.pending,
        sessionId: sessionId,
        orderId: orderId ?? 'order_result',
        retryAfterMs: 1500,
      ),
    );
    final router = _resultRouter();
    addTearDown(router.dispose);

    await _pumpResultPage(
      tester,
      consentService: consentService,
      api: api,
      router: router,
    );
    await tester.pump();
    await tester.pump();

    expect(bridge.tracks.where((t) => t.eventName == 'Purchase'), isEmpty);

    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pump(const Duration(seconds: 2));
  });

  group('CheckoutResolution.fromJson amount fields', () {
    test('reads amount_total and currency when present', () {
      final resolution = CheckoutResolution.fromJson(const {
        'resolution_status': 'already_resolved',
        'session_id': 'cs_json',
        'order_id': 'order_json',
        'entry_state_refresh_required': true,
        'amount_total': 9900,
        'currency': 'sek',
      });

      expect(resolution.amountTotalMinorUnits, 9900);
      expect(resolution.currency, 'sek');
    });

    test('absence of the fields is not an error', () {
      final resolution = CheckoutResolution.fromJson(const {
        'resolution_status': 'pending',
        'session_id': 'cs_json',
        'order_id': 'order_json',
        'retry_after_ms': 1500,
      });

      expect(resolution.amountTotalMinorUnits, isNull);
      expect(resolution.currency, isNull);
    });
  });
}
