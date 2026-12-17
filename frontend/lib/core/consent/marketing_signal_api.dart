import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/api_paths.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/consent/consent_service.dart';
import 'package:aveli/core/consent/campaign_attribution.dart';

final registrationSignalSinkProvider = Provider<RegistrationSignalSink?>((ref) {
  return (String eventId, MarketingConversionSignal signal) async {
    try {
      final attributionToken = ref
          .read(campaignAttributionProvider)
          .registrationToken;
      await ref
          .read(apiClientProvider)
          .post<Map<String, dynamic>>(
            ApiPaths.marketingConversionSignal,
            body: <String, Object?>{
              'event_name': 'CompleteRegistration',
              'event_id': eventId,
              'marketing_signal': signal.toJson(),
              if (attributionToken != null)
                'attribution_token': attributionToken,
            },
          );
    } catch (_) {}
  };
});

final marketingSignalRevokerProvider = Provider<MarketingSignalRevoker?>((ref) {
  return (String accountId) async {
    final result = await ref
        .read(apiClientProvider)
        .delete<Map<String, dynamic>>(
          '${ApiPaths.marketingConversionSignalRevoke}?expected_user_id=$accountId',
        );
    if (result?['status'] != 'revoked') {
      throw StateError('consent_withdrawal_not_acknowledged');
    }
  };
});

final consentDecisionRecorderProvider = Provider<ConsentDecisionRecorder?>((
  ref,
) {
  return (
    String choice,
    int consentVersion,
    String accountId,
    DateTime decidedAt,
  ) async {
    final result = await ref
        .read(apiClientProvider)
        .post<Map<String, dynamic>>(
          ApiPaths.marketingConsentDecision,
          body: <String, Object?>{
            'choice': choice,
            'consent_version': consentVersion,
            'expected_user_id': accountId,
            'decided_at': decidedAt.toUtc().toIso8601String(),
          },
        );
    if (result['status'] != 'recorded') {
      throw StateError('consent_decision_not_acknowledged');
    }
  };
});
