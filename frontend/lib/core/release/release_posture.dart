enum AveliReleasePosture {
  freeLearnerReview('free_learner_review'),
  storeKitMembershipReview('storekit_membership_review'),
  storeKitFullReview('storekit_full_review'),
  storeKitFullOpenProductionValidation(
    'storekit_full_open_production_validation',
  );

  const AveliReleasePosture(this.key);

  final String key;

  static AveliReleasePosture parse(
    String raw, {
    bool allowLegacyAliases = true,
  }) {
    final parsed = tryParse(raw, allowLegacyAliases: allowLegacyAliases);
    if (parsed != null) return parsed;
    throw FormatException(
      'Unsupported Aveli release posture: ${_diagnosticValue(raw)}',
    );
  }

  static AveliReleasePosture? tryParse(
    String raw, {
    bool allowLegacyAliases = true,
  }) {
    final normalized = normalize(raw);
    if (normalized.isEmpty) return null;
    for (final posture in values) {
      if (posture.key == normalized) return posture;
    }
    if (!allowLegacyAliases) return null;
    return _legacyAliases[normalized];
  }

  static String normalize(String raw) => raw.trim().toLowerCase();
}

const Map<String, AveliReleasePosture> _legacyAliases = {
  'free_learner': AveliReleasePosture.freeLearnerReview,
  'storekit_membership_validation':
      AveliReleasePosture.storeKitMembershipReview,
  'storekit_premium_ui_validation': AveliReleasePosture.storeKitFullReview,
};

String _diagnosticValue(String raw) {
  final normalized = AveliReleasePosture.normalize(raw);
  return normalized.isEmpty ? '<empty>' : normalized;
}
