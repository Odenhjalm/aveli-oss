import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/config/beta_flags.dart';
import 'package:aveli/core/release/release_posture.dart';

@immutable
class AppConfig {
  const AppConfig({
    required this.apiBaseUrl,
    required this.subscriptionsEnabled,
    this.publicContentBaseUrl = '',
    this.frontendBaseUrl = '',
    this.stripePublishableKey = '',
    this.releasePosture = '',
    this.runtimeLabel = '',
    this.iosRuntime = false,
    this.imageLoggingEnabled = false,
    this.accountDeletionFrontendEnabled = false,
    this.iphoneReadySwipeNavigationEnabled = false,
    this.betaFlags = const AveliBetaFlags.failClosed(),
  });

  final String apiBaseUrl;
  final String publicContentBaseUrl;
  final bool subscriptionsEnabled;
  final String frontendBaseUrl;
  final String stripePublishableKey;
  final String releasePosture;
  final String runtimeLabel;
  final bool iosRuntime;
  final bool imageLoggingEnabled;
  final bool accountDeletionFrontendEnabled;
  final bool iphoneReadySwipeNavigationEnabled;
  final AveliBetaFlags betaFlags;

  String get effectivePublicContentBaseUrl {
    final normalized = publicContentBaseUrl.trim();
    return normalized.isEmpty ? apiBaseUrl : normalized;
  }

  bool get hasDistinctPublicContentAuthority {
    final publicBase = _normalizedBaseUrl(publicContentBaseUrl);
    if (publicBase.isEmpty) return false;
    return publicBase != _normalizedBaseUrl(apiBaseUrl);
  }

  bool get isTestFlightBeta => betaFlags.isTestFlightBeta;

  bool get isIosOrientedRuntime => iosRuntime || betaFlags.isIosBetaRuntime;

  AveliReleasePosture? get releasePostureModel =>
      AveliReleasePosture.tryParse(releasePosture);

  bool get isFreeLearnerReviewReleasePosture =>
      releasePostureModel == AveliReleasePosture.freeLearnerReview;

  bool get isStoreKitMembershipReviewReleasePosture =>
      releasePostureModel == AveliReleasePosture.storeKitMembershipReview;

  bool get isStoreKitFullReviewReleasePosture =>
      releasePostureModel == AveliReleasePosture.storeKitFullReview;

  bool get isStoreKitFullOpenProductionValidationReleasePosture =>
      releasePostureModel ==
      AveliReleasePosture.storeKitFullOpenProductionValidation;

  bool get isFreeLearnerReleasePosture =>
      releasePosture.trim().toLowerCase() == 'free_learner';

  bool get isStoreKitMembershipValidationReleasePosture =>
      releasePosture.trim().toLowerCase() == 'storekit_membership_validation';

  bool get isStoreKitPremiumUiValidationReleasePosture =>
      releasePosture.trim().toLowerCase() == 'storekit_premium_ui_validation';

  bool get isFreeLearnerIosRelease =>
      isIosOrientedRuntime && isFreeLearnerReleasePosture;

  bool get isStoreKitMembershipValidationIosRelease =>
      isIosOrientedRuntime && isStoreKitMembershipValidationReleasePosture;

  bool get isStoreKitPremiumUiValidationIosRelease =>
      isIosOrientedRuntime && isStoreKitPremiumUiValidationReleasePosture;

  bool get purchasesEnabled => subscriptionsEnabled && betaFlags.allowPurchases;

  bool get stripePurchaseInitiationEnabled =>
      purchasesEnabled && !isIosOrientedRuntime;

  bool get premiumContentEnabled => betaFlags.allowPremiumContent;

  bool get teacherToolsEnabled => betaFlags.allowTeacherTools;

  bool get adminToolsEnabled => betaFlags.allowAdminTools;
}

String _normalizedBaseUrl(String value) {
  final trimmed = value.trim();
  if (trimmed.isEmpty) return '';
  return trimmed.replaceFirst(RegExp(r'/+$'), '');
}

Uri? environmentBoundFrontendRouteUri({
  required String frontendBaseUrl,
  required String routePath,
  bool useHashRouting = true,
}) {
  final base = Uri.tryParse(frontendBaseUrl.trim());
  if (base == null ||
      (base.scheme != 'https' && base.scheme != 'http') ||
      !base.hasAuthority ||
      base.userInfo.isNotEmpty ||
      (base.path.isNotEmpty && base.path != '/') ||
      base.query.isNotEmpty ||
      base.fragment.isNotEmpty) {
    return null;
  }

  final trimmedRoute = routePath.trim();
  if (trimmedRoute.isEmpty) return null;
  final normalizedRoute = trimmedRoute.startsWith('/')
      ? trimmedRoute
      : '/$trimmedRoute';

  return useHashRouting
      ? Uri(
          scheme: base.scheme,
          host: base.host,
          port: base.hasPort ? base.port : null,
          path: '/',
          fragment: normalizedRoute,
        )
      : Uri(
          scheme: base.scheme,
          host: base.host,
          port: base.hasPort ? base.port : null,
          path: normalizedRoute,
        );
}

final appConfigProvider = Provider<AppConfig>((ref) {
  throw UnimplementedError('AppConfig has not been initialized');
});
