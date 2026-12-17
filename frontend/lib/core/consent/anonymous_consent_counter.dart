import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/core/consent/anonymous_consent_counter_bridge.dart';
import 'package:aveli/core/consent/consent_service.dart';

const String anonymousConsentCounterPath = '/_aveli/consent-count';

final anonymousConsentCounterProvider = Provider<AnonymousConsentCounter?>((
  ref,
) {
  return (String choice, int consentVersion) {
    postAnonymousConsentCount(
      anonymousConsentCounterPath,
      choice,
      consentVersion,
    );
  };
});
