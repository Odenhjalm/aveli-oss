import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/features/landing/presentation/legal/legal_document_models.dart';

class LegalPostureResolver {
  const LegalPostureResolver._();

  static LegalPosture fromConfig(AppConfig config) {
    if (config.isIosOrientedRuntime && config.purchasesEnabled) {
      return LegalPosture.nativeStoreKitCommerce;
    }
    if (config.stripePurchaseInitiationEnabled) {
      return LegalPosture.webCommerce;
    }
    if (config.isFreeLearnerIosRelease) {
      return LegalPosture.iosFreeLearner;
    }
    return LegalPosture.iosFreeLearner;
  }
}

final legalPostureProvider = Provider<LegalPosture>((ref) {
  return LegalPostureResolver.fromConfig(ref.watch(appConfigProvider));
});
