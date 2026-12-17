import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/errors/app_failure.dart';

@immutable
class AcquisitionIntentLaunch {
  const AcquisitionIntentLaunch({
    required this.id,
    required this.token,
    required this.status,
    required this.destinationPath,
  });

  final String id;
  final String token;
  final String status;
  final String destinationPath;

  factory AcquisitionIntentLaunch.fromJson(Map<String, dynamic> payload) {
    final id = payload['acquisition_intent_id'];
    final token = payload['acquisition_intent_token'];
    final status = payload['status'];
    final destinationPath = payload['destination_path'];
    if (id is! String || id.trim().isEmpty) {
      throw UnexpectedFailure(message: 'Aveli saknar fortsättnings-id.');
    }
    if (token is! String || token.trim().isEmpty) {
      throw UnexpectedFailure(message: 'Aveli saknar fortsättningstoken.');
    }
    if (status is! String || status.trim().isEmpty) {
      throw UnexpectedFailure(message: 'Aveli saknar fortsättningsstatus.');
    }
    if (destinationPath is! String || destinationPath.trim().isEmpty) {
      throw UnexpectedFailure(message: 'Aveli saknar fortsättningsmål.');
    }
    return AcquisitionIntentLaunch(
      id: id.trim(),
      token: token.trim(),
      status: status.trim(),
      destinationPath: destinationPath.trim(),
    );
  }
}

@immutable
class AcquisitionContinuation {
  const AcquisitionContinuation({
    required this.status,
    this.destinationPath,
    this.reasonCode,
  });

  final String status;
  final String? destinationPath;
  final String? reasonCode;

  factory AcquisitionContinuation.fromJson(Map<String, dynamic> payload) {
    final status = payload['status'];
    if (status is! String || status.trim().isEmpty) {
      throw UnexpectedFailure(message: 'Aveli saknar fortsättningsstatus.');
    }
    final destinationPath = payload['destination_path'];
    final reasonCode = payload['reason_code'];
    return AcquisitionContinuation(
      status: status.trim(),
      destinationPath:
          destinationPath is String && destinationPath.trim().isNotEmpty
          ? destinationPath.trim()
          : null,
      reasonCode: reasonCode is String && reasonCode.trim().isNotEmpty
          ? reasonCode.trim()
          : null,
    );
  }
}

class AcquisitionRepository {
  const AcquisitionRepository({required ApiClient client}) : _client = client;

  final ApiClient _client;

  Future<AcquisitionIntentLaunch> createIntent({
    String? offerId,
    String? campaignId,
    String? packageId,
    String? referrerUserId,
    String? offerLinkToken,
    String? originatingPath,
    String? destinationPath,
  }) async {
    try {
      final response = await _client.post<Map<String, dynamic>>(
        ApiPaths.acquisitionIntents,
        body: {
          if (_nonEmpty(offerId) != null) 'offer_id': _nonEmpty(offerId),
          if (_nonEmpty(campaignId) != null)
            'campaign_id': _nonEmpty(campaignId),
          if (_nonEmpty(packageId) != null) 'package_id': _nonEmpty(packageId),
          if (_nonEmpty(referrerUserId) != null)
            'referrer_user_id': _nonEmpty(referrerUserId),
          if (_nonEmpty(offerLinkToken) != null)
            'offer_link_token': _nonEmpty(offerLinkToken),
          if (_nonEmpty(originatingPath) != null)
            'originating_path': _nonEmpty(originatingPath),
          if (_nonEmpty(destinationPath) != null)
            'destination_path': _nonEmpty(destinationPath),
        },
      );
      return AcquisitionIntentLaunch.fromJson(response);
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }

  Future<AcquisitionContinuation> resolveNext() async {
    try {
      final response = await _client.get<Map<String, dynamic>>(
        ApiPaths.acquisitionIntentNext,
      );
      return AcquisitionContinuation.fromJson(response);
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }

  String? _nonEmpty(String? value) {
    final normalized = value?.trim();
    if (normalized == null || normalized.isEmpty) return null;
    return normalized;
  }
}

final acquisitionRepositoryProvider = Provider<AcquisitionRepository>((ref) {
  final client = ref.watch(apiClientProvider);
  return AcquisitionRepository(client: client);
});
