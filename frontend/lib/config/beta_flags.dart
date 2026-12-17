import 'package:flutter/foundation.dart';

@immutable
class AveliBetaFlags {
  const AveliBetaFlags({
    required this.buildChannel,
    required this.iosBeta,
    required this.purchasesEnabled,
    required this.premiumContentEnabled,
    required this.teacherToolsEnabled,
    required this.adminToolsEnabled,
    this.betaApiBaseUrl = '',
  });

  const AveliBetaFlags.failClosed()
    : buildChannel = '',
      iosBeta = false,
      purchasesEnabled = false,
      premiumContentEnabled = false,
      teacherToolsEnabled = false,
      adminToolsEnabled = false,
      betaApiBaseUrl = '';

  static const testFlightBetaChannel = 'testflight_beta';
  static const internalValidationChannel = 'ios_internal_validation';
  static const buildChannelHeader = 'X-Aveli-Build-Channel';
  static const betaApiBaseUrlKey = 'AVELI_BETA_API_BASE_URL';
  static const approvedReadOnlyBetaApiBaseUrl = String.fromEnvironment(
    betaApiBaseUrlKey,
  );
  static const artifactGuardSentinel = 'local-beta-guard';

  final String buildChannel;
  final bool iosBeta;
  final bool purchasesEnabled;
  final bool premiumContentEnabled;
  final bool teacherToolsEnabled;
  final bool adminToolsEnabled;
  final String betaApiBaseUrl;

  bool get isExternalTestFlightBeta =>
      iosBeta && buildChannel == testFlightBetaChannel;

  bool get isInternalIosValidation =>
      iosBeta && buildChannel == internalValidationChannel;

  bool get isIosBetaRuntime =>
      isExternalTestFlightBeta || isInternalIosValidation;

  bool get isTestFlightBeta => isExternalTestFlightBeta;

  bool get hasReadOnlyFacade => betaApiBaseUrl.trim().isNotEmpty;

  bool get privilegedFeaturesDisabled =>
      !allowPurchases &&
      !premiumContentEnabled &&
      !teacherToolsEnabled &&
      !adminToolsEnabled;

  bool get allowPurchases => !isIosBetaRuntime && purchasesEnabled;

  bool get allowPremiumContent => !isIosBetaRuntime && premiumContentEnabled;

  bool get allowTeacherTools => !isIosBetaRuntime && teacherToolsEnabled;

  bool get allowAdminTools => !isIosBetaRuntime && adminToolsEnabled;

  Map<String, String> get apiHeaders {
    if (!isIosBetaRuntime) return const <String, String>{};
    return <String, String>{buildChannelHeader: buildChannel};
  }

  String effectiveApiBaseUrl(String defaultBaseUrl) {
    if (!isIosBetaRuntime) return defaultBaseUrl;
    return betaApiBaseUrl.trim();
  }

  bool blocksPrivilegedPath(String path) {
    if (!isIosBetaRuntime) return false;
    if (path == '/admin' || path.startsWith('/admin/')) return true;
    if (path == '/studio' || path.startsWith('/studio/')) return true;
    if (path == '/teacher' || path.startsWith('/teacher/editor')) return true;
    if (path == '/booking') return true;
    if (!allowPurchases &&
        (path == '/checkout/membership' ||
            path == '/checkout/special-offer-acquisition' ||
            path == '/subscribe')) {
      return true;
    }
    if (path == '/checkout/web' ||
        path == '/checkout/return' ||
        path == '/checkout/cancel' ||
        path == '/success' ||
        path == '/cancel') {
      return true;
    }
    return false;
  }
}

@pragma('vm:entry-point')
String aveliBetaArtifactGuardSentinel() => AveliBetaFlags.artifactGuardSentinel;
