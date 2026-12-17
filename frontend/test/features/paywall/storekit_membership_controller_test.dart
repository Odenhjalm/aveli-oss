import 'dart:async';
import 'dart:io';

import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:in_app_purchase/in_app_purchase.dart';

import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/features/paywall/application/storekit_membership_controller.dart';
import 'package:aveli/features/paywall/data/native_payment_api.dart';

const _storeKitPurchaseRetryMessage = 'Köpet slutfördes inte. Försök igen.';
const _genericValidationMessage =
    'Förfrågan kunde inte behandlas. Kontrollera uppgifterna och försök igen.';

void main() {
  group('StoreKit membership controller', () {
    test('queries exactly the approved Apple membership products', () async {
      final iap = _FakeStoreKitIapClient();
      final api = _FakeNativeMembershipApi();

      final controller = StoreKitMembershipController(
        iap: iap,
        prepareClient: api,
        verificationClient: api,
      );
      addTearDown(controller.dispose);
      await _flush();

      expect(iap.queriedProductIds, [approvedStoreKitMembershipProductIds]);
      expect(controller.state.status, StoreKitMembershipStatus.ready);
      expect(
        controller.state.products.keys.toSet(),
        approvedStoreKitMembershipProductIds,
      );
      expect(controller.state.productDiscoveryDiagnostics, isNull);
    });

    test('free learner review performs zero ProductDetails queries', () async {
      final iap = _FakeStoreKitIapClient();
      final api = _FakeNativeMembershipApi();

      final controller = StoreKitMembershipController(
        iap: iap,
        prepareClient: api,
        verificationClient: api,
        releasePosture: 'free_learner_review',
      );
      addTearDown(controller.dispose);
      await _flush();

      expect(iap.queriedProductIds, isEmpty);
      expect(controller.state.status, StoreKitMembershipStatus.failed);
      expect(controller.state.products, isEmpty);
      expect(
        controller.state.productDiscoveryDiagnostics?.failureReason,
        'storekit_discovery_disabled_for_free_learner_review',
      );
      expect(
        controller.state.productDiscoveryDiagnostics?.requestedProductIds,
        isEmpty,
      );
    });

    for (final posture in const [
      'storekit_full_review',
      'storekit_full_open_production_validation',
    ]) {
      test(
        '$posture fails closed without querying membership-only products',
        () async {
          final iap = _FakeStoreKitIapClient();
          final api = _FakeNativeMembershipApi();

          final controller = StoreKitMembershipController(
            iap: iap,
            prepareClient: api,
            verificationClient: api,
            releasePosture: posture,
          );
          addTearDown(controller.dispose);
          await _flush();

          expect(iap.queriedProductIds, isEmpty);
          expect(controller.state.status, StoreKitMembershipStatus.failed);
          expect(controller.state.products, isEmpty);
          expect(
            controller.state.productDiscoveryDiagnostics?.failureReason,
            'storekit_full_review_product_matrix_unavailable',
          );
          expect(
            controller.state.productDiscoveryDiagnostics?.requestedProductIds,
            isEmpty,
          );
        },
      );
    }

    test(
      'legacy premium UI validation remains restricted to membership products',
      () async {
        final iap = _FakeStoreKitIapClient();
        final api = _FakeNativeMembershipApi();

        final controller = StoreKitMembershipController(
          iap: iap,
          prepareClient: api,
          verificationClient: api,
          releasePosture: 'storekit_premium_ui_validation',
        );
        addTearDown(controller.dispose);
        await _flush();

        expect(iap.queriedProductIds, [approvedStoreKitMembershipProductIds]);
        expect(controller.state.status, StoreKitMembershipStatus.ready);
        expect(
          controller.state.products.keys.toSet(),
          approvedStoreKitMembershipProductIds,
        );
      },
    );

    test('preserves product discovery notFoundIDs for validation evidence', () async {
      final diagnosticsLog = <String>[];
      final iap = _FakeStoreKitIapClient(
        products: const <ProductDetails>[],
        notFoundIDs: const <String>[
          storeKitMembershipMonthlyProductId,
          storeKitMembershipAnnualProductId,
        ],
      );
      final api = _FakeNativeMembershipApi();

      final controller = StoreKitMembershipController(
        iap: iap,
        prepareClient: api,
        verificationClient: api,
        runtimeLabel: 'storekit-validation',
        releasePosture: 'storekit_membership_validation',
        bundleIdentifier: 'org.example.aveli',
        diagnosticLogger: diagnosticsLog.add,
      );
      addTearDown(controller.dispose);
      await _flush();

      final diagnostics = controller.state.productDiscoveryDiagnostics;
      expect(controller.state.status, StoreKitMembershipStatus.failed);
      expect(
        controller.state.message,
        'App Store-produkterna kunde inte hämtas.',
      );
      expect(diagnostics, isNotNull);
      expect(diagnostics!.failureReason, 'storekit_products_missing');
      expect(diagnostics.runtimeLabel, 'storekit-validation');
      expect(diagnostics.releasePosture, 'storekit_membership_validation');
      expect(diagnostics.bundleIdentifier, 'org.example.aveli');
      expect(diagnostics.isAvailable, isTrue);
      expect(
        diagnostics.requestedProductIds,
        containsAll(approvedStoreKitMembershipProductIds),
      );
      expect(diagnostics.returnedProductIds, isEmpty);
      expect(
        diagnostics.notFoundIds,
        containsAll(approvedStoreKitMembershipProductIds),
      );
      expect(
        diagnostics.operatorReport,
        contains(
          'not_found_ids=[org.example.membership.annual,org.example.membership.monthly]',
        ),
      );
      expect(
        diagnostics.operatorReport,
        contains(
          'requested_product_ids=[org.example.membership.annual,org.example.membership.monthly]',
        ),
      );
      expect(diagnosticsLog, hasLength(1));
      expect(diagnosticsLog.single, contains('storekit_products_missing'));
      expect(
        diagnosticsLog.single,
        contains(
          'not_found_ids=[org.example.membership.annual,org.example.membership.monthly]',
        ),
      );
    });

    test('preserves product discovery response error details', () async {
      final diagnosticsLog = <String>[];
      final iap = _FakeStoreKitIapClient(
        products: const <ProductDetails>[],
        error: IAPError(
          source: 'app_store',
          code: 'storekit_response_error',
          message: 'Product request failed',
        ),
      );
      final api = _FakeNativeMembershipApi();

      final controller = StoreKitMembershipController(
        iap: iap,
        prepareClient: api,
        verificationClient: api,
        runtimeLabel: 'storekit-validation',
        releasePosture: 'storekit_membership_validation',
        bundleIdentifier: 'org.example.aveli',
        diagnosticLogger: diagnosticsLog.add,
      );
      addTearDown(controller.dispose);
      await _flush();

      final diagnostics = controller.state.productDiscoveryDiagnostics;
      expect(controller.state.status, StoreKitMembershipStatus.failed);
      expect(
        controller.state.message,
        'App Store-produkterna kunde inte hämtas.',
      );
      expect(diagnostics, isNotNull);
      expect(diagnostics!.failureReason, 'storekit_products_missing');
      expect(diagnostics.responseErrorCode, 'storekit_response_error');
      expect(diagnostics.responseErrorMessage, 'Product request failed');
      expect(diagnostics.responseErrorSource, 'app_store');
      expect(
        diagnostics.operatorReport,
        contains('response_error_code=storekit_response_error'),
      );
      expect(
        diagnostics.operatorReport,
        contains('response_error_message=Product request failed'),
      );
      expect(
        diagnostics.operatorReport,
        contains('response_error_source=app_store'),
      );
      expect(diagnosticsLog, hasLength(1));
      expect(
        diagnosticsLog.single,
        contains('response_error_source=app_store'),
      );
    });

    test('fails closed when StoreKit returns an unexpected product', () async {
      final iap = _FakeStoreKitIapClient(
        products: [
          _product(storeKitMembershipMonthlyProductId),
          _product(storeKitMembershipAnnualProductId),
          _product('org.example.membership.debug'),
        ],
      );
      final api = _FakeNativeMembershipApi();

      final controller = StoreKitMembershipController(
        iap: iap,
        prepareClient: api,
        verificationClient: api,
      );
      addTearDown(controller.dispose);
      await _flush();

      expect(controller.state.status, StoreKitMembershipStatus.failed);
      expect(api.prepareRequests, isEmpty);
      expect(iap.buyParams, isEmpty);
    });

    test(
      'purchases through StoreKit and completes only after backend verification',
      () async {
        final iap = _FakeStoreKitIapClient();
        final api = _FakeNativeMembershipApi();
        final controller = StoreKitMembershipController(
          iap: iap,
          prepareClient: api,
          verificationClient: api,
        );
        addTearDown(controller.dispose);
        await _flush();

        await controller.startPurchase('month');
        await _flush();

        expect(api.prepareRequests.single.membershipInterval, 'month');
        expect(api.prepareRequests.single.platform, NativePaymentPlatform.ios);
        expect(
          iap.buyParams.single.productDetails.id,
          storeKitMembershipMonthlyProductId,
        );
        expect(iap.buyParams.single.applicationUserName, 'app-token-month');

        final purchase = _purchase(
          productId: storeKitMembershipMonthlyProductId,
          status: PurchaseStatus.purchased,
        )..pendingCompletePurchase = true;
        iap.emit([purchase]);
        await _flush();

        expect(
          api.verifiedEvidence.single.productId,
          storeKitMembershipMonthlyProductId,
        );
        expect(api.verifiedEvidence.single.transactionId, 'tx-month');
        expect(
          api.verifiedEvidence.single.signedTransactionJws,
          'signed-jws-month',
        );
        expect(api.verifiedEvidence.single.receiptData, isNull);
        expect(
          api.verifiedEvidence.single.eventType,
          NativeApplePurchaseEventType.purchase,
        );
        expect(iap.completedPurchases, [purchase]);
        expect(controller.state.status, StoreKitMembershipStatus.succeeded);
      },
    );

    test(
      'duplicate same transaction id purchase emits one backend verify call',
      () async {
        final iap = _FakeStoreKitIapClient();
        final api = _FakeNativeMembershipApi();
        final controller = StoreKitMembershipController(
          iap: iap,
          prepareClient: api,
          verificationClient: api,
        );
        addTearDown(controller.dispose);
        await _flush();

        await controller.startPurchase('month');
        await _flush();

        final purchase = _purchase(
          productId: storeKitMembershipMonthlyProductId,
          status: PurchaseStatus.purchased,
        )..pendingCompletePurchase = true;
        iap.emit([purchase]);
        await _flush();
        iap.emit([purchase]);
        await _flush();

        expect(api.verifiedEvidence, hasLength(1));
        expect(api.verifiedEvidence.single.transactionId, 'tx-month');
        expect(iap.completedPurchases, [purchase]);
        expect(controller.state.status, StoreKitMembershipStatus.succeeded);
      },
    );

    test(
      'duplicate same JWS without transaction id emits one backend verify call',
      () async {
        final iap = _FakeStoreKitIapClient();
        final api = _FakeNativeMembershipApi();
        final controller = StoreKitMembershipController(
          iap: iap,
          prepareClient: api,
          verificationClient: api,
        );
        addTearDown(controller.dispose);
        await _flush();

        await controller.startPurchase('month');
        await _flush();

        final purchase = _purchase(
          productId: storeKitMembershipMonthlyProductId,
          status: PurchaseStatus.purchased,
          missingPurchaseId: true,
          serverVerificationData: 'same-signed-transaction-jws',
        )..pendingCompletePurchase = true;
        iap.emit([purchase]);
        await _flush();
        iap.emit([purchase]);
        await _flush();

        expect(api.verifiedEvidence, hasLength(1));
        expect(api.verifiedEvidence.single.transactionId, isNull);
        expect(
          api.verifiedEvidence.single.signedTransactionJws,
          'same-signed-transaction-jws',
        );
        expect(controller.state.status, StoreKitMembershipStatus.succeeded);
      },
    );

    test(
      'duplicate event during in-flight verify does not issue second verify',
      () async {
        final verificationCompleter =
            Completer<NativePurchaseVerificationResponse>();
        final iap = _FakeStoreKitIapClient();
        final api = _FakeNativeMembershipApi(
          verificationCompleter: verificationCompleter,
        );
        final controller = StoreKitMembershipController(
          iap: iap,
          prepareClient: api,
          verificationClient: api,
        );
        addTearDown(controller.dispose);
        await _flush();

        await controller.startPurchase('month');
        await _flush();

        final purchase = _purchase(
          productId: storeKitMembershipMonthlyProductId,
          status: PurchaseStatus.purchased,
        )..pendingCompletePurchase = true;
        iap.emit([purchase]);
        await _flush();

        expect(api.verifiedEvidence, hasLength(1));
        expect(controller.state.status, StoreKitMembershipStatus.verifying);

        iap.emit([purchase]);
        await _flush();

        expect(api.verifiedEvidence, hasLength(1));
        verificationCompleter.complete(_verificationResponse());
        await _flush();

        expect(api.verifiedEvidence, hasLength(1));
        expect(iap.completedPurchases, [purchase]);
        expect(controller.state.status, StoreKitMembershipStatus.succeeded);
      },
    );

    test(
      'duplicate failure cannot overwrite prior accepted verification',
      () async {
        final iap = _FakeStoreKitIapClient();
        final api = _FakeNativeMembershipApi(
          verificationOutcomes: [
            _verificationResponse(),
            UnexpectedFailure(message: 'duplicate verify should not run'),
          ],
        );
        final controller = StoreKitMembershipController(
          iap: iap,
          prepareClient: api,
          verificationClient: api,
        );
        addTearDown(controller.dispose);
        await _flush();

        await controller.startPurchase('month');
        await _flush();

        final purchase = _purchase(
          productId: storeKitMembershipMonthlyProductId,
          status: PurchaseStatus.purchased,
        )..pendingCompletePurchase = true;
        iap.emit([purchase]);
        await _flush();

        expect(controller.state.status, StoreKitMembershipStatus.succeeded);

        iap.emit([purchase]);
        await _flush();

        expect(api.verifiedEvidence, hasLength(1));
        expect(iap.completedPurchases, [purchase]);
        expect(controller.state.status, StoreKitMembershipStatus.succeeded);
        expect(controller.state.message, 'Medlemskapet är bekräftat.');
      },
    );

    test('emits one flow id across StoreKit verification events', () async {
      AveliObservability.resetForTesting();
      final iap = _FakeStoreKitIapClient();
      final api = _FakeNativeMembershipApi();
      final controller = StoreKitMembershipController(
        iap: iap,
        prepareClient: api,
        verificationClient: api,
      );
      addTearDown(controller.dispose);
      await _flush();

      await controller.startPurchase('month');
      await _flush();
      iap.emit([
        _purchase(
          productId: storeKitMembershipMonthlyProductId,
          status: PurchaseStatus.purchased,
        )..pendingCompletePurchase = true,
      ]);
      await _flush();

      final paymentEvents = AveliObservability.eventsSnapshot(
        category: ObservabilityCategory.payment,
      );
      final paymentData = paymentEvents
          .map((event) => event['data'])
          .whereType<Map<String, Object?>>()
          .toList(growable: false);
      final flowIds = paymentData
          .map((data) => data['flow_id'])
          .whereType<String>()
          .toSet();
      expect(flowIds, hasLength(1));
      final flowId = flowIds.single;
      expect(
        RegExp(
          r'^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$',
        ).hasMatch(flowId),
        isTrue,
      );
      expect(api.verifiedEvidence.single.flowId, flowId);
      expect(
        paymentData.map((data) => data['event_type']),
        containsAll(<String>[
          'purchase_started',
          'purchase_completed',
          'verify_request_started',
          'verify_response_received',
          'verify_success',
        ]),
      );
      expect(
        paymentData.map((data) => data['stage']),
        containsAll(<String>[
          AppleVerifyStage.received,
          AppleVerifyStage.jwsPresentCheck,
          AppleVerifyStage.storeKit2VerifyCall,
          AppleVerifyStage.appleResponseReceived,
          AppleVerifyStage.validationResult,
        ]),
      );
      final serializedEvents = paymentData.toString();
      expect(serializedEvents, isNot(contains('signed-jws-month')));
      expect(serializedEvents, isNot(contains('app-token-month')));
    });

    test(
      'logs safe diagnostics and verifies signed StoreKit transaction JWS without purchaseID',
      () async {
        final diagnostics = <String>[];
        const rawJws = 'raw-sensitive-signed-transaction-jws';
        final iap = _FakeStoreKitIapClient();
        final api = _FakeNativeMembershipApi();
        final controller = StoreKitMembershipController(
          iap: iap,
          prepareClient: api,
          verificationClient: api,
          diagnosticLogger: diagnostics.add,
        );
        addTearDown(controller.dispose);
        await _flush();

        iap.emit([
          _purchase(
            productId: storeKitMembershipMonthlyProductId,
            status: PurchaseStatus.purchased,
            missingPurchaseId: true,
            serverVerificationData: rawJws,
          ),
        ]);
        await _flush();

        expect(api.verifiedEvidence, hasLength(1));
        expect(api.verifiedEvidence.single.transactionId, isNull);
        expect(api.verifiedEvidence.single.signedTransactionJws, rawJws);
        expect(api.verifiedEvidence.single.rawPayloadReference, isNull);
        expect(controller.state.status, StoreKitMembershipStatus.succeeded);
        expect(diagnostics, hasLength(2));
        expect(diagnostics.first, contains('reason=purchase_received'));
        expect(diagnostics.first, contains('jwsForwardedToBackend=false'));
        expect(
          diagnostics.last,
          contains('reason=forwarding_signed_transaction_jws'),
        );
        expect(diagnostics.last, contains('jwsForwardedToBackend=true'));
        expect(diagnostics.last, contains('purchaseIDPresent=false'));
        expect(
          diagnostics.last,
          contains('serverVerificationDataPresent=true'),
        );
        expect(
          diagnostics.last,
          contains('serverVerificationDataLength=${rawJws.length}'),
        );
        expect(diagnostics.join('\n'), isNot(contains(rawJws)));
      },
    );

    test('classifies missing signed transaction JWS distinctly', () async {
      AveliObservability.resetForTesting();
      final diagnostics = <String>[];
      final iap = _FakeStoreKitIapClient();
      final api = _FakeNativeMembershipApi();
      final controller = StoreKitMembershipController(
        iap: iap,
        prepareClient: api,
        verificationClient: api,
        diagnosticLogger: diagnostics.add,
      );
      addTearDown(controller.dispose);
      await _flush();

      iap.emit([
        _purchase(
          productId: storeKitMembershipAnnualProductId,
          status: PurchaseStatus.purchased,
          serverVerificationData: '',
        ),
      ]);
      await _flush();

      expect(api.verifiedEvidence, isEmpty);
      expect(controller.state.status, StoreKitMembershipStatus.failed);
      expect(controller.state.message, _storeKitPurchaseRetryMessage);
      expect(diagnostics, hasLength(2));
      expect(diagnostics.first, contains('reason=purchase_received'));
      expect(diagnostics.first, contains('jwsForwardedToBackend=false'));
      final missingJwsDiagnostics = diagnostics.last;
      expect(
        missingJwsDiagnostics,
        contains('reason=missing_signed_transaction_jws'),
      );
      expect(
        missingJwsDiagnostics,
        contains('productID=$storeKitMembershipAnnualProductId'),
      );
      expect(missingJwsDiagnostics, contains('purchaseIDPresent=true'));
      expect(missingJwsDiagnostics, contains('purchaseID=tx-year'));
      expect(missingJwsDiagnostics, contains('purchaseIDLength=7'));
      expect(
        missingJwsDiagnostics,
        contains('serverVerificationDataPresent=false'),
      );
      expect(missingJwsDiagnostics, contains('serverVerificationDataLength=0'));
      expect(missingJwsDiagnostics, contains('jwsForwardedToBackend=false'));
      expect(
        missingJwsDiagnostics,
        contains('verificationDataSource=app_store'),
      );
      expect(missingJwsDiagnostics, contains('pendingCompletePurchase=false'));
      final paymentEvents = AveliObservability.eventsSnapshot(
        category: ObservabilityCategory.payment,
      );
      final failedEvent = paymentEvents.lastWhere(
        (event) => event['event_name'] == 'payment.storekit.verify_failed',
      );
      final failedData = failedEvent['data']! as Map<String, Object?>;
      expect(failedData['cluster_type'], 'JWS_MISSING');
    });

    test(
      'fails closed when purchaseID and signed JWS are both missing',
      () async {
        final diagnostics = <String>[];
        final iap = _FakeStoreKitIapClient();
        final api = _FakeNativeMembershipApi();
        final controller = StoreKitMembershipController(
          iap: iap,
          prepareClient: api,
          verificationClient: api,
          diagnosticLogger: diagnostics.add,
        );
        addTearDown(controller.dispose);
        await _flush();

        iap.emit([
          _purchase(
            productId: storeKitMembershipMonthlyProductId,
            status: PurchaseStatus.purchased,
            missingPurchaseId: true,
            serverVerificationData: '',
          ),
        ]);
        await _flush();

        expect(api.verifiedEvidence, isEmpty);
        expect(controller.state.status, StoreKitMembershipStatus.failed);
        expect(controller.state.message, _storeKitPurchaseRetryMessage);
        expect(diagnostics, hasLength(2));
        expect(
          diagnostics.last,
          contains('reason=missing_signed_transaction_jws'),
        );
        expect(diagnostics.last, contains('purchaseIDPresent=false'));
        expect(diagnostics.last, contains('purchaseID=unavailable'));
        expect(
          diagnostics.last,
          contains('serverVerificationDataPresent=false'),
        );
        expect(diagnostics.last, contains('jwsForwardedToBackend=false'));
      },
    );

    test(
      'does not complete StoreKit transaction after backend rejection',
      () async {
        final iap = _FakeStoreKitIapClient();
        final api = _FakeNativeMembershipApi(verificationAccepted: false);
        final controller = StoreKitMembershipController(
          iap: iap,
          prepareClient: api,
          verificationClient: api,
        );
        addTearDown(controller.dispose);
        await _flush();

        await controller.startPurchase('year');
        await _flush();
        iap.emit([
          _purchase(
            productId: storeKitMembershipAnnualProductId,
            status: PurchaseStatus.purchased,
          )..pendingCompletePurchase = true,
        ]);
        await _flush();

        expect(
          api.verifiedEvidence.single.productId,
          storeKitMembershipAnnualProductId,
        );
        expect(iap.completedPurchases, isEmpty);
        expect(controller.state.status, StoreKitMembershipStatus.failed);
        expect(controller.state.message, _storeKitPurchaseRetryMessage);
      },
    );

    test(
      'backend verification request failure exposes retry message instead of generic validation',
      () async {
        final iap = _FakeStoreKitIapClient();
        final api = _FakeNativeMembershipApi(
          verificationError: ValidationFailure(
            message: _genericValidationMessage,
          ),
        );
        final controller = StoreKitMembershipController(
          iap: iap,
          prepareClient: api,
          verificationClient: api,
        );
        addTearDown(controller.dispose);
        await _flush();

        await controller.startPurchase('month');
        await _flush();
        iap.emit([
          _purchase(
            productId: storeKitMembershipMonthlyProductId,
            status: PurchaseStatus.purchased,
          ),
        ]);
        await _flush();

        expect(api.verifiedEvidence, hasLength(1));
        expect(controller.state.status, StoreKitMembershipStatus.failed);
        expect(controller.state.message, _storeKitPurchaseRetryMessage);
        expect(controller.state.message, isNot(_genericValidationMessage));
      },
    );

    test(
      'backend verification 422 emits safe flow diagnostics for replay',
      () async {
        AveliObservability.resetForTesting();
        final diagnostics = <String>[];
        final api = _FakeNativeMembershipApi(
          verificationErrorForEvidence: (evidence) {
            final requestOptions = RequestOptions(
              path: '/api/native-payments/apple/verify',
            );
            return AppFailure.from(
              DioException(
                requestOptions: requestOptions,
                response: Response<dynamic>(
                  requestOptions: requestOptions,
                  statusCode: 422,
                  data: const {'detail': 'apple_jws_invalid_signature'},
                  headers: Headers.fromMap({
                    'x-request-id': ['req-storekit-422'],
                    nativeAppleVerifyFlowIdHeader: [evidence.flowId ?? ''],
                    nativeAppleVerifyStageHeader: ['VERIFY_FAILURE'],
                  }),
                ),
                type: DioExceptionType.badResponse,
              ),
            );
          },
        );
        final iap = _FakeStoreKitIapClient();
        final controller = StoreKitMembershipController(
          iap: iap,
          prepareClient: api,
          verificationClient: api,
          diagnosticLogger: diagnostics.add,
        );
        addTearDown(controller.dispose);
        await _flush();

        await controller.startPurchase('month');
        await _flush();
        iap.emit([
          _purchase(
            productId: storeKitMembershipMonthlyProductId,
            status: PurchaseStatus.purchased,
          )..pendingCompletePurchase = true,
        ]);
        await _flush();

        expect(api.verifiedEvidence, hasLength(1));
        expect(iap.completedPurchases, isEmpty);
        expect(controller.state.status, StoreKitMembershipStatus.failed);
        expect(controller.state.message, _storeKitPurchaseRetryMessage);
        final verifyDiagnostics = diagnostics.singleWhere(
          (line) =>
              line.contains('StoreKit membership verify failure diagnostics'),
        );
        expect(verifyDiagnostics, contains('httpStatusCode=422'));
        expect(
          verifyDiagnostics,
          contains('responseDetail=apple_jws_invalid_signature'),
        );
        expect(
          verifyDiagnostics,
          contains('backendRequestID=req-storekit-422'),
        );
        expect(
          verifyDiagnostics,
          contains('backendVerificationStage=VERIFY_FAILURE'),
        );
        expect(
          verifyDiagnostics,
          contains('backendFlowID=${api.verifiedEvidence.single.flowId}'),
        );
        final failedEvent =
            AveliObservability.eventsSnapshot(
              category: ObservabilityCategory.payment,
            ).lastWhere(
              (event) =>
                  event['event_name'] == 'payment.storekit.verify_failed',
            );
        final failedData = failedEvent['data']! as Map<String, Object?>;
        expect(failedData['flow_id'], api.verifiedEvidence.single.flowId);
        expect(failedData['http_status_code'], 422);
        expect(failedData['response_detail'], 'apple_jws_invalid_signature');
        expect(
          failedData['backend_flow_id'],
          api.verifiedEvidence.single.flowId,
        );
        expect(failedData['backend_verification_stage'], 'VERIFY_FAILURE');
        expect(failedData['request_id'], 'req-storekit-422');
        expect(
          failedData['failure_reason_class'],
          'apple_jws_invalid_signature',
        );
        expect(failedData['cluster_type'], 'APPLE_REJECTED');
        final serializedEvents = AveliObservability.exportJsonLines(
          category: ObservabilityCategory.payment,
        );
        expect(serializedEvents, isNot(contains('signed-jws-month')));
        expect(serializedEvents, isNot(contains('app-token-month')));
      },
    );

    test(
      'purchase errors expose retry message without backend verify',
      () async {
        final diagnostics = <String>[];
        final iap = _FakeStoreKitIapClient();
        final api = _FakeNativeMembershipApi();
        final controller = StoreKitMembershipController(
          iap: iap,
          prepareClient: api,
          verificationClient: api,
          diagnosticLogger: diagnostics.add,
        );
        addTearDown(controller.dispose);
        await _flush();

        iap.emit([
          _purchase(
            productId: storeKitMembershipMonthlyProductId,
            status: PurchaseStatus.error,
            error: IAPError(
              source: 'app_store',
              code: 'storekit_failed',
              message: 'Generic StoreKit failure',
            ),
          ),
        ]);
        await _flush();

        expect(api.verifiedEvidence, isEmpty);
        expect(controller.state.status, StoreKitMembershipStatus.failed);
        expect(controller.state.message, _storeKitPurchaseRetryMessage);
        expect(diagnostics, hasLength(2));
        expect(diagnostics.last, contains('reason=storekit_purchase_error'));
        expect(diagnostics.last, contains('jwsForwardedToBackend=false'));
        expect(
          diagnostics.join('\n'),
          isNot(contains('Generic StoreKit failure')),
        );
      },
    );

    test(
      'unsupported interval fails fast without prepare or StoreKit purchase',
      () async {
        final diagnostics = <String>[];
        final iap = _FakeStoreKitIapClient();
        final api = _FakeNativeMembershipApi();
        final controller = StoreKitMembershipController(
          iap: iap,
          prepareClient: api,
          verificationClient: api,
          diagnosticLogger: diagnostics.add,
        );
        addTearDown(controller.dispose);
        await _flush();

        await controller.startPurchase('week');
        await _flush();

        expect(api.prepareRequests, isEmpty);
        expect(iap.buyParams, isEmpty);
        expect(controller.state.status, StoreKitMembershipStatus.failed);
        expect(controller.state.message, _storeKitPurchaseRetryMessage);
        expect(diagnostics, hasLength(1));
        expect(diagnostics.single, contains('reason=unsupported_interval'));
      },
    );

    test(
      'missing selected StoreKit product fails fast without prepare or purchase',
      () async {
        final diagnostics = <String>[];
        final iap = _FakeStoreKitIapClient(
          products: [_product(storeKitMembershipAnnualProductId)],
        );
        final api = _FakeNativeMembershipApi();
        final controller = StoreKitMembershipController(
          iap: iap,
          prepareClient: api,
          verificationClient: api,
          diagnosticLogger: diagnostics.add,
        );
        addTearDown(controller.dispose);
        await _flush();

        await controller.startPurchase('month');
        await _flush();

        expect(api.prepareRequests, isEmpty);
        expect(iap.buyParams, isEmpty);
        expect(controller.state.status, StoreKitMembershipStatus.failed);
        expect(controller.state.message, _storeKitPurchaseRetryMessage);
        expect(
          diagnostics,
          anyElement(contains('reason=selected_product_missing')),
        );
      },
    );

    test(
      'prepare product mismatch fails fast before StoreKit purchase',
      () async {
        final diagnostics = <String>[];
        final iap = _FakeStoreKitIapClient();
        final api = _FakeNativeMembershipApi(
          providerProductIdOverride: 'org.example.membership.debug',
        );
        final controller = StoreKitMembershipController(
          iap: iap,
          prepareClient: api,
          verificationClient: api,
          diagnosticLogger: diagnostics.add,
        );
        addTearDown(controller.dispose);
        await _flush();

        await controller.startPurchase('month');
        await _flush();

        expect(api.prepareRequests, hasLength(1));
        expect(iap.buyParams, isEmpty);
        expect(controller.state.status, StoreKitMembershipStatus.failed);
        expect(controller.state.message, _storeKitPurchaseRetryMessage);
        expect(
          diagnostics,
          anyElement(contains('reason=backend_prepare_product_mismatch')),
        );
      },
    );

    test(
      'restore calls InAppPurchase restore and verifies restored evidence',
      () async {
        final restored = _purchase(
          productId: storeKitMembershipAnnualProductId,
          status: PurchaseStatus.restored,
        )..pendingCompletePurchase = true;
        final iap = _FakeStoreKitIapClient(restoreEmissions: [restored]);
        final api = _FakeNativeMembershipApi();
        final controller = StoreKitMembershipController(
          iap: iap,
          prepareClient: api,
          verificationClient: api,
        );
        addTearDown(controller.dispose);
        await _flush();

        await controller.restorePurchases();
        await _flush();

        expect(api.prepareRequests.first.membershipInterval, 'month');
        expect(iap.restoreApplicationUserNames, ['app-token-month']);
        await _flush();

        expect(api.prepareRequests.last.membershipInterval, 'year');
        expect(
          api.verifiedEvidence.single.eventType,
          NativeApplePurchaseEventType.restore,
        );
        expect(
          api.verifiedEvidence.single.productId,
          storeKitMembershipAnnualProductId,
        );
        expect(
          api.verifiedEvidence.single.signedTransactionJws,
          'signed-jws-year',
        );
        expect(api.verifiedEvidence.single.receiptData, isNull);
        expect(iap.completedPurchases, [restored]);
        expect(controller.state.status, StoreKitMembershipStatus.succeeded);
      },
    );

    test(
      'current entitlement reconciliation verifies purchased evidence as restore',
      () async {
        final entitlement = _purchase(
          productId: storeKitMembershipMonthlyProductId,
          status: PurchaseStatus.purchased,
          missingPurchaseId: true,
        );
        final iap = _FakeStoreKitIapClient(restoreEmissions: [entitlement]);
        final api = _FakeNativeMembershipApi();
        final controller = StoreKitMembershipController(
          iap: iap,
          prepareClient: api,
          verificationClient: api,
        );
        addTearDown(controller.dispose);
        await _flush();

        await controller.reconcileCurrentEntitlements();
        await _flush();

        expect(iap.restoreApplicationUserNames, ['app-token-month']);
        expect(api.verifiedEvidence.single.transactionId, isNull);
        expect(
          api.verifiedEvidence.single.signedTransactionJws,
          'signed-jws-month',
        );
        expect(
          api.verifiedEvidence.single.eventType,
          NativeApplePurchaseEventType.restore,
        );
        expect(controller.state.status, StoreKitMembershipStatus.succeeded);
      },
    );

    test('backend replayed reconciliation is accepted', () async {
      final entitlement = _purchase(
        productId: storeKitMembershipMonthlyProductId,
        status: PurchaseStatus.restored,
        missingPurchaseId: true,
      );
      final iap = _FakeStoreKitIapClient(restoreEmissions: [entitlement]);
      final api = _FakeNativeMembershipApi(verificationStatus: 'replayed');
      final controller = StoreKitMembershipController(
        iap: iap,
        prepareClient: api,
        verificationClient: api,
      );
      addTearDown(controller.dispose);
      await _flush();

      await controller.reconcileCurrentEntitlements();
      await _flush();

      expect(
        api.verifiedEvidence.single.eventType,
        NativeApplePurchaseEventType.restore,
      );
      expect(api.verifiedEvidence.single.transactionId, isNull);
      expect(controller.state.status, StoreKitMembershipStatus.succeeded);
    });

    test(
      'missing current entitlement JWS fails closed before backend verify',
      () async {
        final entitlement = _purchase(
          productId: storeKitMembershipMonthlyProductId,
          status: PurchaseStatus.restored,
          serverVerificationData: '',
        );
        final iap = _FakeStoreKitIapClient(restoreEmissions: [entitlement]);
        final api = _FakeNativeMembershipApi();
        final controller = StoreKitMembershipController(
          iap: iap,
          prepareClient: api,
          verificationClient: api,
        );
        addTearDown(controller.dispose);
        await _flush();

        await controller.reconcileCurrentEntitlements();
        await _flush();

        expect(api.verifiedEvidence, isEmpty);
        expect(controller.state.status, StoreKitMembershipStatus.failed);
        expect(controller.state.message, _storeKitPurchaseRetryMessage);
      },
    );

    test('no restored current entitlement fails closed', () async {
      final iap = _FakeStoreKitIapClient();
      final api = _FakeNativeMembershipApi();
      final controller = StoreKitMembershipController(
        iap: iap,
        prepareClient: api,
        verificationClient: api,
      );
      addTearDown(controller.dispose);
      await _flush();

      await controller.reconcileCurrentEntitlements();
      await _flush();

      expect(api.verifiedEvidence, isEmpty);
      expect(controller.state.status, StoreKitMembershipStatus.failed);
      expect(
        controller.state.message,
        'Aveli hittade inget aktivt App Store-medlemskap att bekräfta.',
      );
    });

    test('backend rejected current entitlement fails closed', () async {
      final entitlement = _purchase(
        productId: storeKitMembershipMonthlyProductId,
        status: PurchaseStatus.restored,
      );
      final iap = _FakeStoreKitIapClient(restoreEmissions: [entitlement]);
      final api = _FakeNativeMembershipApi(verificationStatus: 'expired');
      final controller = StoreKitMembershipController(
        iap: iap,
        prepareClient: api,
        verificationClient: api,
      );
      addTearDown(controller.dispose);
      await _flush();

      await controller.reconcileCurrentEntitlements();
      await _flush();

      expect(api.verifiedEvidence, hasLength(1));
      expect(controller.state.status, StoreKitMembershipStatus.failed);
      expect(controller.state.message, _storeKitPurchaseRetryMessage);
    });

    test('already subscribed purchase error triggers reconciliation', () async {
      final entitlement = _purchase(
        productId: storeKitMembershipAnnualProductId,
        status: PurchaseStatus.restored,
      );
      final iap = _FakeStoreKitIapClient(restoreEmissions: [entitlement]);
      final api = _FakeNativeMembershipApi();
      final controller = StoreKitMembershipController(
        iap: iap,
        prepareClient: api,
        verificationClient: api,
      );
      addTearDown(controller.dispose);
      await _flush();

      iap.emit([
        _purchase(
          productId: storeKitMembershipAnnualProductId,
          status: PurchaseStatus.error,
          error: IAPError(
            source: 'app_store',
            code: 'storekit_duplicate_product_object',
            message: 'There is a pending transaction for this product.',
          ),
        ),
      ]);
      await _flush();

      expect(iap.restoreApplicationUserNames, ['app-token-month']);
      expect(
        api.verifiedEvidence.single.productId,
        storeKitMembershipAnnualProductId,
      );
      expect(
        api.verifiedEvidence.single.eventType,
        NativeApplePurchaseEventType.restore,
      );
      expect(controller.state.status, StoreKitMembershipStatus.succeeded);
    });
  });

  group('StoreKit membership static release guards', () {
    test(
      'production StoreKit controller uses approved IDs and required APIs',
      () {
        final source = _readFrontendSource(
          'lib/features/paywall/application/storekit_membership_controller.dart',
        );

        expect(source, contains('org.example.membership.monthly'));
        expect(source, contains('org.example.membership.annual'));
        expect(source, contains('approvedStoreKitMembershipProductIds'));
        expect(source, contains('InAppPurchase.instance'));
        expect(source, contains('purchaseStream'));
        expect(source, contains('buyNonConsumable'));
        expect(source, contains('completePurchase'));
        expect(source, contains('restorePurchases'));
        expect(source, isNot(contains('org.example.membership.debug')));
      },
    );

    test('iOS Stripe checkout surfaces fail closed at the platform boundary', () {
      final appConfig = _readFrontendSource('lib/core/env/app_config.dart');
      final checkoutApi = _readFrontendSource(
        'lib/features/paywall/data/checkout_api.dart',
      );
      final router = _readFrontendSource('lib/core/routing/app_router.dart');
      final checkoutWebView = _readFrontendSource(
        'lib/features/paywall/presentation/checkout_webview_page.dart',
      );
      final embeddedSurface = _readFrontendSource(
        'lib/features/payments/presentation/embedded_membership_checkout_surface.dart',
      );
      final coursePage = _readFrontendSource(
        'lib/features/courses/presentation/course_page.dart',
      );
      final specialOfferPage = _readFrontendSource(
        'lib/features/offers/presentation/special_offer_package_page.dart',
      );
      final paywallPrompt = _readFrontendSource(
        'lib/features/payments/presentation/paywall_prompt.dart',
      );

      expect(appConfig, contains('stripePurchaseInitiationEnabled'));
      expect(checkoutApi, contains('config.stripePurchaseInitiationEnabled'));
      expect(router, contains('isIosOrientedRuntime'));
      expect(router, contains('return const NotFoundPage();'));
      expect(checkoutWebView, contains('Platform.isIOS'));
      expect(
        embeddedSurface,
        contains(
          "if (dart.library.io) 'embedded_membership_checkout_surface_webview.dart'",
        ),
      );
      expect(coursePage, contains('_isIosStripeCheckoutAction'));
      expect(
        specialOfferPage,
        isNot(contains('_isIosStripeSpecialOfferAction')),
      );
      expect(specialOfferPage, isNot(contains('createSpecialOfferCheckout')));
      expect(paywallPrompt, contains('config.isIosOrientedRuntime'));
    });

    test('product discovery diagnostics are gated to validation runtimes', () {
      expect(
        storeKitProductDiagnosticsVisibleForRuntime(
          iosRuntime: true,
          releasePosture: 'storekit_membership_validation',
        ),
        isTrue,
      );
      expect(
        storeKitProductDiagnosticsVisibleForRuntime(
          iosRuntime: true,
          releasePosture: 'storekit_premium_ui_validation',
        ),
        isTrue,
      );
      expect(
        storeKitProductDiagnosticsVisibleForRuntime(
          iosRuntime: true,
          releasePosture: 'free_learner',
        ),
        isFalse,
      );
      expect(
        storeKitProductDiagnosticsVisibleForRuntime(
          iosRuntime: false,
          releasePosture: 'storekit_membership_validation',
        ),
        isFalse,
      );
    });
  });
}

class _FakeStoreKitIapClient implements StoreKitIapClient {
  _FakeStoreKitIapClient({
    List<ProductDetails>? products,
    this.notFoundIDs = const <String>[],
    this.error,
    this.restoreEmissions = const <PurchaseDetails>[],
  }) : products =
           products ??
           [
             _product(storeKitMembershipMonthlyProductId),
             _product(storeKitMembershipAnnualProductId),
           ];

  final List<ProductDetails> products;
  final List<String> notFoundIDs;
  final IAPError? error;
  final List<PurchaseDetails> restoreEmissions;
  final StreamController<List<PurchaseDetails>> _controller =
      StreamController<List<PurchaseDetails>>();
  final List<Set<String>> queriedProductIds = <Set<String>>[];
  final List<PurchaseParam> buyParams = <PurchaseParam>[];
  final List<PurchaseDetails> completedPurchases = <PurchaseDetails>[];
  final List<String?> restoreApplicationUserNames = <String?>[];

  @override
  Stream<List<PurchaseDetails>> get purchaseStream => _controller.stream;

  @override
  Future<bool> isAvailable() async => true;

  @override
  Future<ProductDetailsResponse> queryProductDetails(
    Set<String> productIds,
  ) async {
    queriedProductIds.add(productIds);
    return ProductDetailsResponse(
      productDetails: products,
      notFoundIDs: notFoundIDs,
      error: error,
    );
  }

  @override
  Future<bool> buyNonConsumable({required PurchaseParam purchaseParam}) async {
    buyParams.add(purchaseParam);
    return true;
  }

  @override
  Future<void> completePurchase(PurchaseDetails purchase) async {
    completedPurchases.add(purchase);
  }

  @override
  Future<void> restorePurchases({String? applicationUserName}) async {
    restoreApplicationUserNames.add(applicationUserName);
    if (restoreEmissions.isNotEmpty) {
      emit(restoreEmissions);
    }
  }

  void emit(List<PurchaseDetails> purchases) {
    _controller.add(purchases);
  }
}

class _FakeNativeMembershipApi
    implements
        NativePurchasePrepareClient,
        NativeApplePurchaseVerificationClient {
  _FakeNativeMembershipApi({
    this.verificationAccepted = true,
    String? verificationStatus,
    this.providerProductIdOverride,
    this.verificationError,
    this.verificationErrorForEvidence,
    this.verificationCompleter,
    List<Object>? verificationOutcomes,
  }) : verificationStatus =
           verificationStatus ?? (verificationAccepted ? 'settled' : 'failed'),
       _verificationOutcomes = [...?verificationOutcomes];

  final bool verificationAccepted;
  final String verificationStatus;
  final String? providerProductIdOverride;
  final Object? verificationError;
  final Object Function(NativeApplePurchaseEvidence evidence)?
  verificationErrorForEvidence;
  final Completer<NativePurchaseVerificationResponse>? verificationCompleter;
  final List<Object> _verificationOutcomes;
  final List<NativePurchasePrepareRequest> prepareRequests =
      <NativePurchasePrepareRequest>[];
  final List<NativeApplePurchaseEvidence> verifiedEvidence =
      <NativeApplePurchaseEvidence>[];

  @override
  Future<NativePurchasePrepareResponse> preparePurchase(
    NativePurchasePrepareRequest request,
  ) async {
    prepareRequests.add(request);
    final interval = request.membershipInterval;
    final productId = interval == 'year'
        ? storeKitMembershipAnnualProductId
        : storeKitMembershipMonthlyProductId;
    return NativePurchasePrepareResponse(
      productKey: interval == 'year' ? 'membership:year' : 'membership:month',
      providerProductId: providerProductIdOverride ?? productId,
      appAccountToken: 'app-token-${interval ?? 'month'}',
    );
  }

  @override
  Future<NativePurchaseVerificationResponse> verifyApplePurchase(
    NativeApplePurchaseEvidence evidence,
  ) async {
    verifiedEvidence.add(evidence);
    final completer = verificationCompleter;
    if (completer != null) {
      return completer.future;
    }
    if (_verificationOutcomes.isNotEmpty) {
      final outcome = _verificationOutcomes.removeAt(0);
      if (outcome is NativePurchaseVerificationResponse) {
        return outcome;
      }
      throw outcome;
    }
    final errorFactory = verificationErrorForEvidence;
    if (errorFactory != null) {
      throw errorFactory(evidence);
    }
    final error = verificationError;
    if (error != null) {
      throw error;
    }
    return _verificationResponse(status: verificationStatus);
  }
}

NativePurchaseVerificationResponse _verificationResponse({
  String status = 'settled',
}) {
  return NativePurchaseVerificationResponse(
    provider: 'apple_iap',
    status: status,
    detail: status == 'settled' || status == 'replayed'
        ? 'apple_membership_settled'
        : 'apple_receipt_invalid',
    settleable: false,
  );
}

ProductDetails _product(String id) {
  return ProductDetails(
    id: id,
    title: id,
    description: 'Aveli membership',
    price: id == storeKitMembershipAnnualProductId ? '999 kr' : '99 kr',
    rawPrice: id == storeKitMembershipAnnualProductId ? 999 : 99,
    currencyCode: 'SEK',
  );
}

PurchaseDetails _purchase({
  required String productId,
  required PurchaseStatus status,
  bool missingPurchaseId = false,
  String? serverVerificationData,
  IAPError? error,
}) {
  final suffix = productId == storeKitMembershipAnnualProductId
      ? 'year'
      : 'month';
  return PurchaseDetails(
    purchaseID: missingPurchaseId ? null : 'tx-$suffix',
    productID: productId,
    verificationData: PurchaseVerificationData(
      localVerificationData: 'local-$suffix',
      serverVerificationData: serverVerificationData ?? 'signed-jws-$suffix',
      source: 'app_store',
    ),
    transactionDate: '1770000000000',
    status: status,
  )..error = error;
}

Future<void> _flush() async {
  await Future<void>.delayed(Duration.zero);
  await Future<void>.delayed(Duration.zero);
  await Future<void>.delayed(Duration.zero);
}

String _readFrontendSource(String frontendRelativePath) {
  final file = File('frontend/$frontendRelativePath');
  if (file.existsSync()) {
    return file.readAsStringSync();
  }
  return File('../frontend/$frontendRelativePath').readAsStringSync();
}
