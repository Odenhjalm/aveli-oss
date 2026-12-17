import 'dart:async';
import 'dart:convert';

import 'package:crypto/crypto.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:in_app_purchase/in_app_purchase.dart';
import 'package:uuid/uuid.dart';

import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/paywall/application/storekit_trial_authority.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/core/observability/apple_failure_cluster.dart';
import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/features/paywall/application/storekit_product_discovery_authority.dart';
import 'package:aveli/features/paywall/data/native_payment_api.dart';

const storeKitMembershipMonthlyProductId = 'org.example.membership.monthly';
const storeKitMembershipAnnualProductId = 'org.example.membership.annual';
const approvedStoreKitMembershipProductIds = <String>{
  storeKitMembershipMonthlyProductId,
  storeKitMembershipAnnualProductId,
};

final class AppleVerifyStage {
  const AppleVerifyStage._();

  static const received = 'RECEIVED';
  static const jwsPresentCheck = 'JWS_PRESENT_CHECK';
  static const jwsParse = 'JWS_PARSE';
  static const storeKit2VerifyCall = 'STOREKIT2_VERIFY_CALL';
  static const appleResponseReceived = 'APPLE_RESPONSE_RECEIVED';
  static const validationResult = 'VALIDATION_RESULT';
  static const failed = 'FAILED';
}

String storeKitMembershipProductIdForInterval(String interval) {
  switch (interval.trim()) {
    case 'month':
      return storeKitMembershipMonthlyProductId;
    case 'year':
      return storeKitMembershipAnnualProductId;
  }
  throw ArgumentError.value(interval, 'interval', 'unsupported interval');
}

String storeKitMembershipProductKeyForInterval(String interval) {
  switch (interval.trim()) {
    case 'month':
      return 'membership:month';
    case 'year':
      return 'membership:year';
  }
  throw ArgumentError.value(interval, 'interval', 'unsupported interval');
}

String? storeKitMembershipIntervalForProductId(String productId) {
  switch (productId.trim()) {
    case storeKitMembershipMonthlyProductId:
      return 'month';
    case storeKitMembershipAnnualProductId:
      return 'year';
  }
  return null;
}

abstract interface class StoreKitIapClient {
  Stream<List<PurchaseDetails>> get purchaseStream;
  Future<bool> isAvailable();
  Future<ProductDetailsResponse> queryProductDetails(Set<String> productIds);
  Future<bool> buyNonConsumable({required PurchaseParam purchaseParam});
  Future<void> completePurchase(PurchaseDetails purchase);
  Future<void> restorePurchases({String? applicationUserName});
}

typedef StoreKitMembershipDiagnosticLogger = void Function(String message);

const _storeKitPurchaseRetryMessage = 'Köpet slutfördes inte. Försök igen.';
const _storeKitNoCurrentEntitlementMessage =
    'Aveli hittade inget aktivt App Store-medlemskap att bekräfta.';
const _storeKitCurrentEntitlementGracePeriod = Duration(milliseconds: 600);
const _unknownStoreKitDiagnosticValue = 'unavailable';
const _storeKitFlowUuid = Uuid();
const _compiledIosBundleIdentifier = String.fromEnvironment(
  'PRODUCT_BUNDLE_IDENTIFIER',
);

bool storeKitProductDiagnosticsVisibleForRuntime({
  required bool iosRuntime,
  required String releasePosture,
}) {
  final normalizedPosture = releasePosture.trim().toLowerCase();
  return iosRuntime &&
      (normalizedPosture == 'storekit_membership_validation' ||
          normalizedPosture == 'storekit_premium_ui_validation');
}

@immutable
class StoreKitProductDiscoveryDiagnostics {
  StoreKitProductDiscoveryDiagnostics({
    required String failureReason,
    required String runtimeLabel,
    required String releasePosture,
    required String bundleIdentifier,
    required Iterable<String> requestedProductIds,
    required Iterable<String> returnedProductIds,
    required Iterable<String> notFoundIds,
    required this.isAvailable,
    this.responseErrorCode,
    this.responseErrorMessage,
    this.responseErrorSource,
  }) : failureReason = _normalizeDiagnosticValue(failureReason),
       runtimeLabel = _normalizeDiagnosticValue(runtimeLabel),
       releasePosture = _normalizeDiagnosticValue(releasePosture),
       bundleIdentifier = _normalizeDiagnosticValue(bundleIdentifier),
       requestedProductIds = _normalizeDiagnosticList(requestedProductIds),
       returnedProductIds = _normalizeDiagnosticList(returnedProductIds),
       notFoundIds = _normalizeDiagnosticList(notFoundIds);

  factory StoreKitProductDiscoveryDiagnostics.fromResponse({
    required String failureReason,
    required String runtimeLabel,
    required String releasePosture,
    required String bundleIdentifier,
    required Iterable<String> requestedProductIds,
    required ProductDetailsResponse response,
    required bool isAvailable,
  }) {
    final error = response.error;
    return StoreKitProductDiscoveryDiagnostics(
      failureReason: failureReason,
      runtimeLabel: runtimeLabel,
      releasePosture: releasePosture,
      bundleIdentifier: bundleIdentifier,
      requestedProductIds: requestedProductIds,
      returnedProductIds: response.productDetails.map((product) => product.id),
      notFoundIds: response.notFoundIDs,
      isAvailable: isAvailable,
      responseErrorCode: error?.code,
      responseErrorMessage: error?.message,
      responseErrorSource: error?.source,
    );
  }

  final String failureReason;
  final String runtimeLabel;
  final String releasePosture;
  final String bundleIdentifier;
  final List<String> requestedProductIds;
  final List<String> returnedProductIds;
  final List<String> notFoundIds;
  final bool isAvailable;
  final String? responseErrorCode;
  final String? responseErrorMessage;
  final String? responseErrorSource;

  String get operatorReport {
    return [
      'storekit_product_discovery_failure',
      'failure_reason=${_reportValue(failureReason)}',
      'runtime_label=${_reportValue(runtimeLabel)}',
      'release_posture=${_reportValue(releasePosture)}',
      'bundle_identifier=${_reportValue(bundleIdentifier)}',
      'is_available=$isAvailable',
      'requested_product_ids=${_reportList(requestedProductIds)}',
      'returned_product_ids=${_reportList(returnedProductIds)}',
      'not_found_ids=${_reportList(notFoundIds)}',
      'response_error_code=${_reportValue(responseErrorCode)}',
      'response_error_message=${_reportValue(responseErrorMessage)}',
      'response_error_source=${_reportValue(responseErrorSource)}',
    ].join('\n');
  }

  String get logLine => operatorReport.replaceAll('\n', ' ');

  static String _normalizeDiagnosticValue(String? value) {
    final normalized = value?.trim();
    if (normalized == null || normalized.isEmpty) {
      return _unknownStoreKitDiagnosticValue;
    }
    return normalized;
  }

  static List<String> _normalizeDiagnosticList(Iterable<String> values) {
    final normalized = values
        .map((value) => value.trim())
        .where((value) => value.isNotEmpty)
        .toSet()
        .toList(growable: false);
    normalized.sort();
    return normalized;
  }

  static String _reportValue(String? value) {
    return _normalizeDiagnosticValue(value).replaceAll('\n', r'\n');
  }

  static String _reportList(List<String> values) {
    if (values.isEmpty) return '[]';
    return '[${values.map(_reportValue).join(',')}]';
  }
}

class StoreKitInAppPurchaseClient implements StoreKitIapClient {
  StoreKitInAppPurchaseClient(this._iap);

  final InAppPurchase _iap;

  @override
  Stream<List<PurchaseDetails>> get purchaseStream => _iap.purchaseStream;

  @override
  Future<bool> isAvailable() => _iap.isAvailable();

  @override
  Future<ProductDetailsResponse> queryProductDetails(Set<String> productIds) {
    return _iap.queryProductDetails(productIds);
  }

  @override
  Future<bool> buyNonConsumable({required PurchaseParam purchaseParam}) {
    return _iap.buyNonConsumable(purchaseParam: purchaseParam);
  }

  @override
  Future<void> completePurchase(PurchaseDetails purchase) {
    return _iap.completePurchase(purchase);
  }

  @override
  Future<void> restorePurchases({String? applicationUserName}) {
    return _iap.restorePurchases(applicationUserName: applicationUserName);
  }
}

enum StoreKitMembershipStatus {
  loading,
  ready,
  purchasing,
  restoring,
  pending,
  verifying,
  succeeded,
  failed,
}

@immutable
class StoreKitMembershipState {
  const StoreKitMembershipState({
    required this.status,
    this.products = const <String, ProductDetails>{},
    this.activeInterval,
    this.message,
    this.productDiscoveryDiagnostics,
  });

  final StoreKitMembershipStatus status;
  final Map<String, ProductDetails> products;
  final String? activeInterval;
  final String? message;
  final StoreKitProductDiscoveryDiagnostics? productDiscoveryDiagnostics;

  bool get busy =>
      status == StoreKitMembershipStatus.loading ||
      status == StoreKitMembershipStatus.purchasing ||
      status == StoreKitMembershipStatus.restoring ||
      status == StoreKitMembershipStatus.verifying;

  bool get canPurchase =>
      status == StoreKitMembershipStatus.ready ||
      status == StoreKitMembershipStatus.failed;

  ProductDetails? productForInterval(String interval) {
    return products[storeKitMembershipProductIdForInterval(interval)];
  }

  StoreKitMembershipState copyWith({
    StoreKitMembershipStatus? status,
    Map<String, ProductDetails>? products,
    String? activeInterval,
    String? message,
    StoreKitProductDiscoveryDiagnostics? productDiscoveryDiagnostics,
    bool clearMessage = false,
    bool clearActiveInterval = false,
    bool clearProductDiscoveryDiagnostics = false,
  }) {
    return StoreKitMembershipState(
      status: status ?? this.status,
      products: products ?? this.products,
      activeInterval: clearActiveInterval
          ? null
          : activeInterval ?? this.activeInterval,
      message: clearMessage ? null : message ?? this.message,
      productDiscoveryDiagnostics: clearProductDiscoveryDiagnostics
          ? null
          : productDiscoveryDiagnostics ?? this.productDiscoveryDiagnostics,
    );
  }
}

class StoreKitMembershipController
    extends StateNotifier<StoreKitMembershipState> {
  StoreKitMembershipController({
    required StoreKitIapClient iap,
    required NativePurchasePrepareClient prepareClient,
    required NativeApplePurchaseVerificationClient verificationClient,
    String runtimeLabel = '',
    String releasePosture = '',
    String bundleIdentifier = '',
    StoreKitProductDiscoveryAuthority discoveryAuthority =
        const StoreKitProductDiscoveryAuthority(),
    StoreKitMembershipDiagnosticLogger? diagnosticLogger,
    bool Function()? isFreeMembership,
    bool Function()? isOrdinarySignup,
  }) : _iap = iap,
       _prepareClient = prepareClient,
       _verificationClient = verificationClient,
       _runtimeLabel = runtimeLabel,
       _releasePosture = releasePosture,
       _bundleIdentifier = bundleIdentifier,
       _discoveryAuthority = discoveryAuthority,
       _isFreeMembership = isFreeMembership ?? (() => false),
       _isOrdinarySignup = isOrdinarySignup ?? (() => false),
       _diagnosticLogger =
           diagnosticLogger ?? _defaultStoreKitMembershipDiagnosticLogger,
       super(
         const StoreKitMembershipState(
           status: StoreKitMembershipStatus.loading,
         ),
       ) {
    _purchaseSub = _iap.purchaseStream.listen(
      _handlePurchaseUpdates,
      onError: (Object error, StackTrace stackTrace) {
        state = state.copyWith(
          status: StoreKitMembershipStatus.failed,
          message: AppFailure.from(error, stackTrace).message,
          clearActiveInterval: true,
        );
      },
    );
    unawaited(loadProducts());
  }

  final StoreKitIapClient _iap;
  final NativePurchasePrepareClient _prepareClient;
  final NativeApplePurchaseVerificationClient _verificationClient;
  final String _runtimeLabel;
  final String _releasePosture;
  final String _bundleIdentifier;
  final StoreKitProductDiscoveryAuthority _discoveryAuthority;
  final bool Function() _isFreeMembership;
  final bool Function() _isOrdinarySignup;
  final StoreKitMembershipDiagnosticLogger _diagnosticLogger;
  late final StreamSubscription<List<PurchaseDetails>> _purchaseSub;
  final Map<String, NativePurchasePrepareResponse> _preparedByProductId =
      <String, NativePurchasePrepareResponse>{};
  final Map<String, String> _flowIdByProductId = <String, String>{};
  final Map<String, Future<NativePurchaseVerificationResponse>>
  _verificationInFlightByKey =
      <String, Future<NativePurchaseVerificationResponse>>{};
  final Set<String> _acceptedVerificationKeys = <String>{};
  String? _activeFlowId;
  int _reconciliationGeneration = 0;
  int? _activeReconciliationGeneration;
  bool _activeReconciliationSawEvidence = false;

  Future<void> loadProducts({String? flowId}) async {
    if (flowId != null) {
      _emitStoreKitEvent(
        flowId: flowId,
        eventType: 'discovery_started',
        stage: AppleVerifyStage.received,
        statusClass: 'started',
      );
    }
    state = state.copyWith(
      status: StoreKitMembershipStatus.loading,
      clearMessage: true,
      clearProductDiscoveryDiagnostics: true,
    );
    final discoveryPolicy = _discoveryAuthority.resolve(
      releasePosture: _releasePosture,
      membershipProductIds: approvedStoreKitMembershipProductIds,
    );
    if (!discoveryPolicy.canQueryProductDetails) {
      _failProductDiscovery(
        flowId: flowId,
        message: 'App Store-produkterna är inte tillgängliga i denna version.',
        diagnostics: _diagnostics(
          failureReason:
              discoveryPolicy.failureReason ??
              'storekit_discovery_disabled_for_posture',
          isAvailable: false,
          requestedProductIds: discoveryPolicy.productIds,
          responseErrorMessage: discoveryPolicy.operatorMessage,
        ),
      );
      return;
    }
    final requestedProductIds = discoveryPolicy.productIds;
    if (requestedProductIds.isEmpty) {
      _failProductDiscovery(
        flowId: flowId,
        message: 'App Store-produkterna är inte konfigurerade.',
        diagnostics: _diagnostics(
          failureReason: 'storekit_product_matrix_empty',
          isAvailable: false,
          requestedProductIds: requestedProductIds,
        ),
      );
      return;
    }
    var isAvailable = false;
    try {
      isAvailable = await _iap.isAvailable();
      if (!isAvailable) {
        _failProductDiscovery(
          flowId: flowId,
          message: 'App Store-köp är inte tillgängliga just nu.',
          diagnostics: _diagnostics(
            failureReason: 'storekit_unavailable',
            isAvailable: isAvailable,
          ),
        );
        return;
      }
      final response = await _iap.queryProductDetails(requestedProductIds);
      final responseDiagnostics =
          StoreKitProductDiscoveryDiagnostics.fromResponse(
            failureReason: 'storekit_response',
            runtimeLabel: _runtimeLabel,
            releasePosture: _releasePosture,
            bundleIdentifier: _bundleIdentifier,
            requestedProductIds: requestedProductIds,
            response: response,
            isAvailable: isAvailable,
          );
      final unexpected = response.productDetails
          .map((product) => product.id)
          .where((id) => !requestedProductIds.contains(id))
          .toList(growable: false);
      if (unexpected.isNotEmpty) {
        _failProductDiscovery(
          flowId: flowId,
          message: 'App Store-produkterna matchar inte Avelis konfiguration.',
          diagnostics: _diagnostics(
            failureReason: 'storekit_unexpected_product',
            isAvailable: isAvailable,
            returnedProductIds: responseDiagnostics.returnedProductIds,
            notFoundIds: responseDiagnostics.notFoundIds,
            responseErrorCode: responseDiagnostics.responseErrorCode,
            responseErrorMessage: responseDiagnostics.responseErrorMessage,
            responseErrorSource: responseDiagnostics.responseErrorSource,
          ),
        );
        return;
      }
      if (response.error != null || response.notFoundIDs.isNotEmpty) {
        _failProductDiscovery(
          flowId: flowId,
          message: 'App Store-produkterna kunde inte hämtas.',
          diagnostics: _diagnostics(
            failureReason: 'storekit_products_missing',
            isAvailable: isAvailable,
            returnedProductIds: responseDiagnostics.returnedProductIds,
            notFoundIds: responseDiagnostics.notFoundIds,
            responseErrorCode: responseDiagnostics.responseErrorCode,
            responseErrorMessage: responseDiagnostics.responseErrorMessage,
            responseErrorSource: responseDiagnostics.responseErrorSource,
          ),
        );
        return;
      }
      final products = {
        for (final product in response.productDetails) product.id: product,
      };
      if (!products.keys.toSet().containsAll(requestedProductIds)) {
        _failProductDiscovery(
          flowId: flowId,
          message: 'App Store-produkterna är inte kompletta.',
          diagnostics: _diagnostics(
            failureReason: 'storekit_products_incomplete',
            isAvailable: isAvailable,
            returnedProductIds: responseDiagnostics.returnedProductIds,
            notFoundIds: responseDiagnostics.notFoundIds,
          ),
        );
        return;
      }
      if (state.status == StoreKitMembershipStatus.loading) {
        state = state.copyWith(
          status: StoreKitMembershipStatus.ready,
          products: products,
          clearMessage: true,
          clearActiveInterval: true,
          clearProductDiscoveryDiagnostics: true,
        );
      } else {
        state = state.copyWith(
          products: products,
          clearProductDiscoveryDiagnostics: true,
        );
      }
      if (flowId != null) {
        _emitStoreKitEvent(
          flowId: flowId,
          eventType: 'discovery_completed',
          stage: AppleVerifyStage.received,
          statusClass: 'success',
          returnedProductCount: products.length,
        );
      }
    } catch (error, stackTrace) {
      final diagnostics = _diagnostics(
        failureReason: 'storekit_product_query_exception',
        isAvailable: isAvailable,
        responseErrorMessage: error.toString(),
      );
      _logProductDiscoveryDiagnostics(diagnostics);
      if (flowId != null) {
        _emitStoreKitEvent(
          flowId: flowId,
          eventType: 'discovery_completed',
          stage: AppleVerifyStage.failed,
          statusClass: 'failure',
          failureReasonClass: diagnostics.failureReason,
          severity: ObservabilitySeverity.error,
          level: 1000,
        );
      }
      state = state.copyWith(
        status: StoreKitMembershipStatus.failed,
        message: AppFailure.from(error, stackTrace).message,
        productDiscoveryDiagnostics: diagnostics,
        clearActiveInterval: true,
      );
    }
  }

  StoreKitProductDiscoveryDiagnostics _diagnostics({
    required String failureReason,
    required bool isAvailable,
    Iterable<String> requestedProductIds = approvedStoreKitMembershipProductIds,
    Iterable<String> returnedProductIds = const <String>[],
    Iterable<String> notFoundIds = const <String>[],
    String? responseErrorCode,
    String? responseErrorMessage,
    String? responseErrorSource,
  }) {
    return StoreKitProductDiscoveryDiagnostics(
      failureReason: failureReason,
      runtimeLabel: _runtimeLabel,
      releasePosture: _releasePosture,
      bundleIdentifier: _bundleIdentifier,
      requestedProductIds: requestedProductIds,
      returnedProductIds: returnedProductIds,
      notFoundIds: notFoundIds,
      isAvailable: isAvailable,
      responseErrorCode: responseErrorCode,
      responseErrorMessage: responseErrorMessage,
      responseErrorSource: responseErrorSource,
    );
  }

  void _failProductDiscovery({
    String? flowId,
    required String message,
    required StoreKitProductDiscoveryDiagnostics diagnostics,
  }) {
    _logProductDiscoveryDiagnostics(diagnostics);
    if (flowId != null) {
      _emitStoreKitEvent(
        flowId: flowId,
        eventType: 'discovery_completed',
        stage: AppleVerifyStage.failed,
        statusClass: 'failure',
        failureReasonClass: diagnostics.failureReason,
        severity: ObservabilitySeverity.error,
        level: 1000,
      );
    }
    state = state.copyWith(
      status: StoreKitMembershipStatus.failed,
      message: message,
      productDiscoveryDiagnostics: diagnostics,
      clearActiveInterval: true,
    );
  }

  void _logProductDiscoveryDiagnostics(
    StoreKitProductDiscoveryDiagnostics? diagnostics,
  ) {
    if (diagnostics == null) return;
    _diagnosticLogger(
      'StoreKit product discovery diagnostics ${diagnostics.logLine}',
    );
  }

  Future<void> startPurchase(String interval) async {
    if (state.busy) return;
    final flowId = _beginFlow();
    final normalizedInterval = interval.trim();
    _emitStoreKitEvent(
      flowId: flowId,
      eventType: 'purchase_started',
      stage: AppleVerifyStage.received,
      statusClass: 'started',
      interval: normalizedInterval,
    );
    try {
      final productId = _storeKitMembershipProductIdForIntervalOrNull(
        normalizedInterval,
      );
      if (productId == null || productId.trim().isEmpty) {
        _failPurchaseConfiguration(
          flowId: flowId,
          reason: 'unsupported_interval',
          interval: normalizedInterval,
          productId: productId,
        );
        _endFlow(flowId: flowId);
        return;
      }
      _flowIdByProductId[productId] = flowId;
      var product = state.products[productId];
      if (product == null) {
        await loadProducts(flowId: flowId);
        product = state.products[productId];
        if (product == null) {
          _failPurchaseConfiguration(
            flowId: flowId,
            reason: 'selected_product_missing',
            interval: normalizedInterval,
            productId: productId,
          );
          _endFlow(flowId: flowId, productId: productId);
          return;
        }
      }

      if (_isOrdinarySignup() &&
          !const StoreKitTrialAuthority().ordinaryOfferForProduct(product).permitsOrdinaryPurchase) {
        state = state.copyWith(
          status: StoreKitMembershipStatus.ready,
          message: 'Medlemskapet kan inte köpas just nu. Köp utan introduktionserbjudande kunde inte bekräftas.',
          clearActiveInterval: true,
        );
        _endFlow(flowId: flowId, productId: productId);
        return;
      }
      if (_isFreeMembership() &&
          const StoreKitTrialAuthority().offerForProduct(product) != null) {
        state = state.copyWith(
          status: StoreKitMembershipStatus.ready,
          message: 'Uppgraderingen behöver ett erbjudande utan prövotid. '
              'Det här App Store-erbjudandet kan inte användas för uppgraderingen.',
          clearActiveInterval: true,
        );
        _endFlow(flowId: flowId, productId: productId);
        return;
      }
      state = state.copyWith(
        status: StoreKitMembershipStatus.purchasing,
        activeInterval: normalizedInterval,
        clearMessage: true,
      );
      final prepared = await _prepareMembershipPurchase(interval: interval);
      if (prepared.providerProductId != productId) {
        _failPurchaseConfiguration(
          flowId: flowId,
          reason: 'backend_prepare_product_mismatch',
          interval: normalizedInterval,
          productId: productId,
          preparedProviderProductId: prepared.providerProductId,
        );
        _endFlow(flowId: flowId, productId: productId);
        return;
      }
      _preparedByProductId[productId] = prepared;
      final started = await _iap.buyNonConsumable(
        purchaseParam: PurchaseParam(
          productDetails: product,
          applicationUserName: prepared.appAccountToken,
        ),
      );
      if (!started) {
        _failPurchaseConfiguration(
          flowId: flowId,
          reason: 'storekit_purchase_not_started',
          interval: normalizedInterval,
          productId: productId,
        );
        _endFlow(flowId: flowId, productId: productId);
        return;
      }
      _emitStoreKitEvent(
        flowId: flowId,
        eventType: 'purchase_started',
        stage: AppleVerifyStage.received,
        statusClass: 'success',
        productId: productId,
        interval: normalizedInterval,
      );
    } catch (error) {
      if (_isAlreadySubscribedPurchaseException(error)) {
        _endFlow(flowId: flowId);
        await reconcileCurrentEntitlements(force: true);
        return;
      }
      _logPurchaseConfigurationFailure(
        flowId: flowId,
        reason: 'storekit_purchase_exception',
        interval: normalizedInterval,
      );
      _emitStoreKitEvent(
        flowId: flowId,
        eventType: 'verify_failed',
        stage: AppleVerifyStage.failed,
        statusClass: 'failure',
        failureReasonClass: 'storekit_purchase_exception',
        interval: normalizedInterval,
        severity: ObservabilitySeverity.error,
        level: 1000,
      );
      state = state.copyWith(
        status: StoreKitMembershipStatus.failed,
        message: _storeKitPurchaseRetryMessage,
        clearActiveInterval: true,
      );
      _endFlow(flowId: flowId);
    }
  }

  Future<void> restorePurchases() async {
    await reconcileCurrentEntitlements();
  }

  Future<void> reconcileCurrentEntitlements({bool force = false}) async {
    if (state.busy && !force) return;
    final flowId = _beginFlow();
    _emitStoreKitEvent(
      flowId: flowId,
      eventType: 'purchase_started',
      stage: AppleVerifyStage.received,
      statusClass: 'started',
      interval: 'restore',
    );
    final generation = ++_reconciliationGeneration;
    _activeReconciliationGeneration = generation;
    _activeReconciliationSawEvidence = false;
    state = state.copyWith(
      status: StoreKitMembershipStatus.restoring,
      activeInterval: 'restore',
      clearMessage: true,
    );
    try {
      final prepared = await _prepareMembershipPurchase(interval: 'month');
      _preparedByProductId[prepared.providerProductId] = prepared;
      _flowIdByProductId[prepared.providerProductId] = flowId;
      await _iap.restorePurchases(
        applicationUserName: prepared.appAccountToken,
      );
      await Future<void>.delayed(_storeKitCurrentEntitlementGracePeriod);
      if (_activeReconciliationGeneration == generation &&
          !_activeReconciliationSawEvidence &&
          state.status == StoreKitMembershipStatus.restoring) {
        _clearActiveReconciliation();
        _emitStoreKitEvent(
          flowId: flowId,
          eventType: 'verify_failed',
          stage: AppleVerifyStage.failed,
          statusClass: 'failure',
          failureReasonClass: 'storekit_no_current_entitlement',
          interval: 'restore',
          severity: ObservabilitySeverity.warning,
          level: 900,
        );
        state = state.copyWith(
          status: StoreKitMembershipStatus.failed,
          message: _storeKitNoCurrentEntitlementMessage,
          clearActiveInterval: true,
        );
        _endFlow(flowId: flowId);
      }
    } catch (error, stackTrace) {
      if (_activeReconciliationGeneration == generation) {
        _clearActiveReconciliation();
      }
      _emitStoreKitEvent(
        flowId: flowId,
        eventType: 'verify_failed',
        stage: AppleVerifyStage.failed,
        statusClass: 'failure',
        failureReasonClass: AveliObservability.failureClass(error),
        interval: 'restore',
        severity: ObservabilitySeverity.error,
        level: 1000,
      );
      state = state.copyWith(
        status: StoreKitMembershipStatus.failed,
        message: AppFailure.from(error, stackTrace).message,
        clearActiveInterval: true,
      );
      _endFlow(flowId: flowId);
    }
  }

  Future<void> _handlePurchaseUpdates(List<PurchaseDetails> purchases) async {
    for (final purchase in purchases) {
      await _handlePurchase(purchase);
    }
  }

  Future<void> _handlePurchase(PurchaseDetails purchase) async {
    final flowId = _flowIdForPurchase(purchase);
    _logPurchaseDiagnostics(
      purchase,
      flowId: flowId,
      reason: 'purchase_received',
      jwsForwardedToBackend: false,
    );
    _emitStoreKitEvent(
      flowId: flowId,
      eventType: 'purchase_completed',
      stage: AppleVerifyStage.jwsPresentCheck,
      statusClass: _statusClassForPurchaseStatus(purchase.status),
      productId: purchase.productID,
      hasJws: _purchaseHasSignedTransactionJws(purchase),
      hasTransactionId: _purchaseHasTransactionId(purchase),
      pendingCompletePurchase: purchase.pendingCompletePurchase,
    );
    if (!approvedStoreKitMembershipProductIds.contains(purchase.productID)) {
      _clearActiveReconciliation();
      _emitStoreKitEvent(
        flowId: flowId,
        eventType: 'verify_failed',
        stage: AppleVerifyStage.failed,
        statusClass: 'failure',
        productId: purchase.productID,
        failureReasonClass: 'storekit_unapproved_product',
        severity: ObservabilitySeverity.error,
        level: 1000,
      );
      state = state.copyWith(
        status: StoreKitMembershipStatus.failed,
        message: _storeKitPurchaseRetryMessage,
        clearActiveInterval: true,
      );
      _endFlow(flowId: flowId, productId: purchase.productID);
      return;
    }
    switch (purchase.status) {
      case PurchaseStatus.pending:
        _clearActiveReconciliation();
        state = state.copyWith(
          status: StoreKitMembershipStatus.pending,
          message: 'Köpet väntar på bekräftelse från App Store.',
        );
        return;
      case PurchaseStatus.error:
        _logPurchaseDiagnostics(
          purchase,
          flowId: flowId,
          reason: 'storekit_purchase_error',
          jwsForwardedToBackend: false,
        );
        if (_isAlreadySubscribedPurchaseError(purchase.error)) {
          _endFlow(flowId: flowId, productId: purchase.productID);
          await reconcileCurrentEntitlements(force: true);
          return;
        }
        _clearActiveReconciliation();
        _emitStoreKitEvent(
          flowId: flowId,
          eventType: 'verify_failed',
          stage: AppleVerifyStage.failed,
          statusClass: 'failure',
          productId: purchase.productID,
          failureReasonClass: 'storekit_purchase_error',
          severity: ObservabilitySeverity.error,
          level: 1000,
        );
        state = state.copyWith(
          status: StoreKitMembershipStatus.failed,
          message: _storeKitPurchaseRetryMessage,
          clearActiveInterval: true,
        );
        _endFlow(flowId: flowId, productId: purchase.productID);
        return;
      case PurchaseStatus.canceled:
        _clearActiveReconciliation();
        _emitStoreKitEvent(
          flowId: flowId,
          eventType: 'verify_failed',
          stage: AppleVerifyStage.failed,
          statusClass: 'canceled',
          productId: purchase.productID,
          failureReasonClass: 'storekit_purchase_canceled',
          severity: ObservabilitySeverity.warning,
          level: 900,
        );
        state = state.copyWith(
          status: StoreKitMembershipStatus.ready,
          message: 'Köpet avbröts.',
          clearActiveInterval: true,
        );
        _endFlow(flowId: flowId, productId: purchase.productID);
        return;
      case PurchaseStatus.purchased:
      case PurchaseStatus.restored:
        final reconciliationGeneration = _activeReconciliationGeneration;
        if (reconciliationGeneration != null) {
          _activeReconciliationSawEvidence = true;
        }
        await _verifyAndComplete(
          purchase,
          flowId: flowId,
          forceRestoreEventType: reconciliationGeneration != null,
        );
        return;
    }
  }

  Future<void> _verifyAndComplete(
    PurchaseDetails purchase, {
    required String flowId,
    bool forceRestoreEventType = false,
  }) async {
    final transactionId = purchase.purchaseID?.trim();
    final signedTransactionJws = purchase
        .verificationData
        .serverVerificationData
        .trim();
    final verificationKey = _verificationKeyForPurchase(
      purchase: purchase,
      transactionId: transactionId,
      signedTransactionJws: signedTransactionJws,
    );
    if (signedTransactionJws.isEmpty) {
      _logPurchaseDiagnostics(
        purchase,
        flowId: flowId,
        reason: 'missing_signed_transaction_jws',
        jwsForwardedToBackend: false,
      );
      _emitStoreKitEvent(
        flowId: flowId,
        eventType: 'verify_failed',
        stage: AppleVerifyStage.failed,
        statusClass: 'failure',
        productId: purchase.productID,
        hasJws: false,
        hasTransactionId: transactionId != null && transactionId.isNotEmpty,
        failureReasonClass: 'missing_signed_transaction_jws',
        severity: ObservabilitySeverity.error,
        level: 1000,
      );
      state = state.copyWith(
        status: StoreKitMembershipStatus.failed,
        message: _storeKitPurchaseRetryMessage,
        clearActiveInterval: true,
      );
      _clearActiveReconciliation();
      _endFlow(flowId: flowId, productId: purchase.productID);
      return;
    }

    final hasTransactionId = transactionId != null && transactionId.isNotEmpty;
    if (_acceptedVerificationKeys.contains(verificationKey)) {
      _applyAcceptedVerification(
        purchase,
        flowId: flowId,
        verificationKey: verificationKey,
        hasTransactionId: hasTransactionId,
        responseStatus: 'replayed',
        completeStoreKitPurchase: false,
      );
      return;
    }

    state = state.copyWith(
      status: StoreKitMembershipStatus.verifying,
      activeInterval: storeKitMembershipIntervalForProductId(
        purchase.productID,
      ),
      clearMessage: true,
    );

    final inFlightVerification = _verificationInFlightByKey[verificationKey];
    if (inFlightVerification != null) {
      try {
        final response = await inFlightVerification;
        if (response.accepted ||
            _acceptedVerificationKeys.contains(verificationKey)) {
          _applyAcceptedVerification(
            purchase,
            flowId: flowId,
            verificationKey: verificationKey,
            hasTransactionId: hasTransactionId,
            responseStatus: response.accepted ? response.status : 'replayed',
            completeStoreKitPurchase: false,
          );
          return;
        }
        _applyRejectedVerificationResponse(
          purchase,
          flowId: flowId,
          hasTransactionId: hasTransactionId,
          response: response,
        );
        return;
      } catch (error) {
        if (_acceptedVerificationKeys.contains(verificationKey)) {
          _applyAcceptedVerification(
            purchase,
            flowId: flowId,
            verificationKey: verificationKey,
            hasTransactionId: hasTransactionId,
            responseStatus: 'replayed',
            completeStoreKitPurchase: false,
          );
          return;
        }
        _applyVerificationException(
          purchase,
          flowId: flowId,
          hasTransactionId: hasTransactionId,
          error: error,
        );
        return;
      }
    }

    try {
      final prepared = await _preparedResponseForPurchase(purchase);
      _logPurchaseDiagnostics(
        purchase,
        flowId: flowId,
        reason: 'forwarding_signed_transaction_jws',
        jwsForwardedToBackend: true,
      );
      _emitStoreKitEvent(
        flowId: flowId,
        eventType: 'verify_request_started',
        stage: AppleVerifyStage.storeKit2VerifyCall,
        statusClass: 'started',
        productId: purchase.productID,
        hasJws: true,
        hasTransactionId: hasTransactionId,
      );
      final verifyFuture = _verificationClient.verifyApplePurchase(
        NativeApplePurchaseEvidence(
          flowId: flowId,
          productId: purchase.productID,
          transactionId: hasTransactionId ? transactionId : null,
          appAccountToken: prepared.appAccountToken,
          signedTransactionJws: signedTransactionJws,
          rawPayloadReference: hasTransactionId
              ? 'storekit:$transactionId'
              : null,
          eventType:
              forceRestoreEventType ||
                  purchase.status == PurchaseStatus.restored
              ? NativeApplePurchaseEventType.restore
              : NativeApplePurchaseEventType.purchase,
        ),
      );
      _verificationInFlightByKey[verificationKey] = verifyFuture;
      final response = await verifyFuture;
      _emitStoreKitEvent(
        flowId: flowId,
        eventType: 'verify_response_received',
        stage: AppleVerifyStage.appleResponseReceived,
        statusClass: response.accepted ? 'success' : 'failure',
        productId: purchase.productID,
        hasJws: true,
        hasTransactionId: hasTransactionId,
        responseStatus: response.status,
      );
      if (!response.accepted) {
        _applyRejectedVerificationResponse(
          purchase,
          flowId: flowId,
          hasTransactionId: hasTransactionId,
          response: response,
        );
        return;
      }
      await _applyAcceptedVerification(
        purchase,
        flowId: flowId,
        verificationKey: verificationKey,
        hasTransactionId: hasTransactionId,
        responseStatus: response.status,
        completeStoreKitPurchase: true,
      );
    } catch (error) {
      if (_acceptedVerificationKeys.contains(verificationKey)) {
        _applyAcceptedVerification(
          purchase,
          flowId: flowId,
          verificationKey: verificationKey,
          hasTransactionId: hasTransactionId,
          responseStatus: 'replayed',
          completeStoreKitPurchase: false,
        );
        return;
      }
      _applyVerificationException(
        purchase,
        flowId: flowId,
        hasTransactionId: hasTransactionId,
        error: error,
      );
    } finally {
      if (_verificationInFlightByKey[verificationKey] != null) {
        _verificationInFlightByKey.remove(verificationKey);
      }
    }
  }

  String _verificationKeyForPurchase({
    required PurchaseDetails purchase,
    required String? transactionId,
    required String signedTransactionJws,
  }) {
    final normalizedTransactionId = transactionId?.trim();
    if (normalizedTransactionId != null && normalizedTransactionId.isNotEmpty) {
      return 'transaction:$normalizedTransactionId';
    }
    final jwsHash = sha256
        .convert(utf8.encode(signedTransactionJws))
        .toString();
    return 'jws:${purchase.productID}:$jwsHash';
  }

  Future<void> _applyAcceptedVerification(
    PurchaseDetails purchase, {
    required String flowId,
    required String verificationKey,
    required bool hasTransactionId,
    required String responseStatus,
    required bool completeStoreKitPurchase,
  }) async {
    if (completeStoreKitPurchase && purchase.pendingCompletePurchase) {
      await _iap.completePurchase(purchase);
    }
    _acceptedVerificationKeys.add(verificationKey);
    _emitStoreKitEvent(
      flowId: flowId,
      eventType: 'verify_success',
      stage: AppleVerifyStage.validationResult,
      statusClass: 'success',
      productId: purchase.productID,
      hasJws: true,
      hasTransactionId: hasTransactionId,
      responseStatus: responseStatus,
    );
    state = state.copyWith(
      status: StoreKitMembershipStatus.succeeded,
      message: 'Medlemskapet är bekräftat.',
      clearActiveInterval: true,
    );
    _clearActiveReconciliation();
    _endFlow(flowId: flowId, productId: purchase.productID);
  }

  void _applyRejectedVerificationResponse(
    PurchaseDetails purchase, {
    required String flowId,
    required bool hasTransactionId,
    required NativePurchaseVerificationResponse response,
  }) {
    _emitStoreKitEvent(
      flowId: flowId,
      eventType: 'verify_failed',
      stage: AppleVerifyStage.failed,
      statusClass: 'failure',
      productId: purchase.productID,
      hasJws: true,
      hasTransactionId: hasTransactionId,
      failureReasonClass: response.status,
      responseStatus: response.status,
      severity: ObservabilitySeverity.error,
      level: 1000,
    );
    state = state.copyWith(
      status: StoreKitMembershipStatus.failed,
      message: _storeKitPurchaseRetryMessage,
      clearActiveInterval: true,
    );
    _clearActiveReconciliation();
    _endFlow(flowId: flowId, productId: purchase.productID);
  }

  void _applyVerificationException(
    PurchaseDetails purchase, {
    required String flowId,
    required bool hasTransactionId,
    required Object error,
  }) {
    final diagnostics = nativeAppleVerifyFailureDiagnosticsFrom(error);
    _logVerifyFailureDiagnostics(
      flowId: flowId,
      productId: purchase.productID,
      diagnostics: diagnostics,
      error: error,
    );
    _emitStoreKitEvent(
      flowId: flowId,
      eventType: 'verify_failed',
      stage: AppleVerifyStage.failed,
      statusClass: 'failure',
      productId: purchase.productID,
      hasJws: true,
      hasTransactionId: hasTransactionId,
      failureReasonClass:
          diagnostics?.detail ?? AveliObservability.failureClass(error),
      httpStatusCode: diagnostics?.httpStatusCode,
      responseDetail: diagnostics?.detail,
      backendFlowId: diagnostics?.flowId,
      backendVerificationStage: diagnostics?.verificationStage,
      requestId: diagnostics?.requestId,
      severity: ObservabilitySeverity.error,
      level: 1000,
    );
    state = state.copyWith(
      status: StoreKitMembershipStatus.failed,
      message: _storeKitPurchaseRetryMessage,
      clearActiveInterval: true,
    );
    _clearActiveReconciliation();
    _endFlow(flowId: flowId, productId: purchase.productID);
  }

  void _clearActiveReconciliation() {
    _activeReconciliationGeneration = null;
    _activeReconciliationSawEvidence = false;
  }

  String _beginFlow() {
    final flowId = _storeKitFlowUuid.v4();
    _activeFlowId = flowId;
    return flowId;
  }

  String _flowIdForPurchase(PurchaseDetails purchase) {
    final existing = _flowIdByProductId[purchase.productID] ?? _activeFlowId;
    if (existing != null && existing.isNotEmpty) {
      _flowIdByProductId[purchase.productID] = existing;
      return existing;
    }
    final flowId = _beginFlow();
    _flowIdByProductId[purchase.productID] = flowId;
    return flowId;
  }

  void _endFlow({required String flowId, String? productId}) {
    if (_activeFlowId == flowId) {
      _activeFlowId = null;
    }
    if (productId != null) {
      final existing = _flowIdByProductId[productId];
      if (existing == flowId) {
        _flowIdByProductId.remove(productId);
      }
      return;
    }
    _flowIdByProductId.removeWhere((_, value) => value == flowId);
  }

  void _emitStoreKitEvent({
    required String flowId,
    required String eventType,
    required String stage,
    required String statusClass,
    String? productId,
    String? interval,
    String? failureReasonClass,
    String? responseStatus,
    int? httpStatusCode,
    String? responseDetail,
    String? backendFlowId,
    String? backendVerificationStage,
    String? requestId,
    bool? hasJws,
    bool? hasTransactionId,
    bool? pendingCompletePurchase,
    int? returnedProductCount,
    String severity = ObservabilitySeverity.info,
    int level = 800,
  }) {
    final clusterType =
        statusClass == 'failure' || stage == AppleVerifyStage.failed
        ? classifyAppleFailureCluster(
            stage: stage,
            reasonClass: failureReasonClass,
            httpStatusCode: httpStatusCode,
            environment: AveliObservability.environment,
            hasJws: hasJws,
            hasTransactionId: hasTransactionId,
          )
        : null;
    AveliObservability.emit(
      eventName: 'payment.storekit.$eventType',
      category: ObservabilityCategory.payment,
      phase: 'storekit_membership_validation',
      owner: 'storekit_membership_controller',
      outcome: statusClass == 'failure'
          ? 'failed'
          : statusClass == 'started'
          ? 'start'
          : 'complete',
      severity: severity,
      level: level,
      data: <String, Object?>{
        'flow_id': flowId,
        'source': 'frontend',
        'stage': stage,
        'event_type': eventType,
        'timestamp': DateTime.now().toUtc().toIso8601String(),
        'status_class': statusClass,
        if (productId != null) 'product_id': productId,
        if (interval != null) 'interval': interval,
        if (failureReasonClass != null)
          'failure_reason_class': failureReasonClass,
        if (responseStatus != null) 'response_status': responseStatus,
        if (httpStatusCode != null) 'http_status_code': httpStatusCode,
        if (responseDetail != null) 'response_detail': responseDetail,
        if (backendFlowId != null) 'backend_flow_id': backendFlowId,
        if (backendVerificationStage != null)
          'backend_verification_stage': backendVerificationStage,
        if (requestId != null) 'request_id': requestId,
        if (hasJws != null) 'has_jws': hasJws,
        if (hasTransactionId != null) 'has_transaction_id': hasTransactionId,
        if (clusterType != null) 'cluster_type': clusterType,
        if (pendingCompletePurchase != null)
          'pending_complete_purchase': pendingCompletePurchase,
        if (returnedProductCount != null)
          'returned_product_count': returnedProductCount,
      },
    );
  }

  String _statusClassForPurchaseStatus(PurchaseStatus status) {
    return switch (status) {
      PurchaseStatus.pending => 'pending',
      PurchaseStatus.error => 'failure',
      PurchaseStatus.canceled => 'canceled',
      PurchaseStatus.purchased => 'success',
      PurchaseStatus.restored => 'success',
    };
  }

  bool _purchaseHasSignedTransactionJws(PurchaseDetails purchase) {
    return purchase.verificationData.serverVerificationData.trim().isNotEmpty;
  }

  bool _purchaseHasTransactionId(PurchaseDetails purchase) {
    return purchase.purchaseID?.trim().isNotEmpty == true;
  }

  bool _isAlreadySubscribedPurchaseError(IAPError? error) {
    if (error == null) return false;
    return _looksAlreadySubscribed([
      error.code,
      error.message,
      if (error.details != null) error.details.toString(),
    ]);
  }

  bool _isAlreadySubscribedPurchaseException(Object error) {
    return _looksAlreadySubscribed([error.toString()]);
  }

  bool _looksAlreadySubscribed(Iterable<String> values) {
    final haystack = [
      for (final value in values) value,
    ].join(' ').toLowerCase();
    return haystack.contains('already') ||
        haystack.contains('subscribed') ||
        haystack.contains('duplicate') ||
        haystack.contains('pending transaction');
  }

  void _logPurchaseDiagnostics(
    PurchaseDetails purchase, {
    String? flowId,
    required String reason,
    required bool jwsForwardedToBackend,
  }) {
    final purchaseId = purchase.purchaseID?.trim();
    final purchaseIdPresent = purchaseId != null && purchaseId.isNotEmpty;
    final signedTransactionJws = purchase
        .verificationData
        .serverVerificationData
        .trim();
    final signedTransactionJwsPresent = signedTransactionJws.isNotEmpty;
    _diagnosticLogger(
      'StoreKit membership purchase diagnostics '
      'flowID=${StoreKitProductDiscoveryDiagnostics._reportValue(flowId)} '
      'reason=${StoreKitProductDiscoveryDiagnostics._reportValue(reason)} '
      'productID=${StoreKitProductDiscoveryDiagnostics._reportValue(purchase.productID)} '
      'purchaseStatus=${purchase.status} '
      'purchaseIDPresent=$purchaseIdPresent '
      'purchaseID=${purchaseIdPresent ? StoreKitProductDiscoveryDiagnostics._reportValue(purchaseId) : _unknownStoreKitDiagnosticValue} '
      'purchaseIDLength=${purchaseIdPresent ? purchaseId.length : 0} '
      'serverVerificationDataPresent=$signedTransactionJwsPresent '
      'serverVerificationDataLength='
      '${signedTransactionJwsPresent ? signedTransactionJws.length : 0} '
      'verificationDataSource=${StoreKitProductDiscoveryDiagnostics._reportValue(purchase.verificationData.source)} '
      'jwsForwardedToBackend=$jwsForwardedToBackend '
      'pendingCompletePurchase=${purchase.pendingCompletePurchase}',
    );
  }

  void _logVerifyFailureDiagnostics({
    required String flowId,
    required String productId,
    required NativeAppleVerifyFailureDiagnostics? diagnostics,
    required Object error,
  }) {
    _diagnosticLogger(
      'StoreKit membership verify failure diagnostics '
      'flowID=${StoreKitProductDiscoveryDiagnostics._reportValue(flowId)} '
      'productID=${StoreKitProductDiscoveryDiagnostics._reportValue(productId)} '
      'httpStatusCode=${diagnostics?.httpStatusCode ?? 0} '
      'responseDetail='
      '${StoreKitProductDiscoveryDiagnostics._reportValue(diagnostics?.detail)} '
      'backendFlowID='
      '${StoreKitProductDiscoveryDiagnostics._reportValue(diagnostics?.flowId)} '
      'backendVerificationStage='
      '${StoreKitProductDiscoveryDiagnostics._reportValue(diagnostics?.verificationStage)} '
      'backendRequestID='
      '${StoreKitProductDiscoveryDiagnostics._reportValue(diagnostics?.requestId)} '
      'failureClass=${AveliObservability.failureClass(error)}',
    );
  }

  void _failPurchaseConfiguration({
    String? flowId,
    required String reason,
    required String interval,
    String? productId,
    String? preparedProviderProductId,
  }) {
    _logPurchaseConfigurationFailure(
      flowId: flowId,
      reason: reason,
      interval: interval,
      productId: productId,
      preparedProviderProductId: preparedProviderProductId,
    );
    if (flowId != null) {
      _emitStoreKitEvent(
        flowId: flowId,
        eventType: 'verify_failed',
        stage: AppleVerifyStage.failed,
        statusClass: 'failure',
        productId: productId,
        interval: interval,
        failureReasonClass: reason,
        severity: ObservabilitySeverity.error,
        level: 1000,
      );
    }
    state = state.copyWith(
      status: StoreKitMembershipStatus.failed,
      message: _storeKitPurchaseRetryMessage,
      clearActiveInterval: true,
    );
  }

  void _logPurchaseConfigurationFailure({
    String? flowId,
    required String reason,
    required String interval,
    String? productId,
    String? preparedProviderProductId,
  }) {
    _diagnosticLogger(
      'StoreKit membership purchase configuration failure '
      'flowID=${StoreKitProductDiscoveryDiagnostics._reportValue(flowId)} '
      'reason=${StoreKitProductDiscoveryDiagnostics._reportValue(reason)} '
      'interval=${StoreKitProductDiscoveryDiagnostics._reportValue(interval)} '
      'productID=${StoreKitProductDiscoveryDiagnostics._reportValue(productId)} '
      'preparedProviderProductID='
      '${StoreKitProductDiscoveryDiagnostics._reportValue(preparedProviderProductId)}',
    );
  }

  Future<NativePurchasePrepareResponse> _preparedResponseForPurchase(
    PurchaseDetails purchase,
  ) async {
    final cached = _preparedByProductId[purchase.productID];
    if (cached != null) return cached;
    final interval = storeKitMembershipIntervalForProductId(purchase.productID);
    if (interval == null) {
      throw UnexpectedFailure(message: 'Okänd App Store-produkt.');
    }
    final prepared = await _prepareMembershipPurchase(interval: interval);
    _preparedByProductId[purchase.productID] = prepared;
    return prepared;
  }

  Future<NativePurchasePrepareResponse> _prepareMembershipPurchase({
    required String interval,
  }) {
    return _prepareClient.preparePurchase(
      NativePurchasePrepareRequest.membership(
        interval: interval,
        platform: NativePaymentPlatform.ios,
      ),
    );
  }

  @override
  void dispose() {
    unawaited(_purchaseSub.cancel());
    super.dispose();
  }
}

String? _storeKitMembershipProductIdForIntervalOrNull(String interval) {
  switch (interval.trim()) {
    case 'month':
      return storeKitMembershipMonthlyProductId;
    case 'year':
      return storeKitMembershipAnnualProductId;
  }
  return null;
}

void _defaultStoreKitMembershipDiagnosticLogger(String _) {
}

final storeKitIapClientProvider = Provider<StoreKitIapClient>((ref) {
  return StoreKitInAppPurchaseClient(InAppPurchase.instance);
});

final storeKitMembershipControllerProvider =
    StateNotifierProvider.autoDispose<
      StoreKitMembershipController,
      StoreKitMembershipState
    >((ref) {
      final config = ref.watch(appConfigProvider);
      return StoreKitMembershipController(
        isFreeMembership: () => ref.read(authControllerProvider).entryState?.isFreeMembership == true,
        isOrdinarySignup: () => isOrdinaryStoreKitSignup(ref.read(authControllerProvider).entryState),
        iap: ref.watch(storeKitIapClientProvider),
        prepareClient: ref.watch(nativePaymentApiProvider),
        verificationClient: ref.watch(nativePaymentApiProvider),
        runtimeLabel: config.runtimeLabel,
        releasePosture: config.releasePosture,
        bundleIdentifier: _compiledIosBundleIdentifier,
      );
    });
