import 'package:dio/dio.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/features/profile/data/badge_models.dart';

class CredentialVisibilityConsentChanged implements Exception {
  const CredentialVisibilityConsentChanged();
}

class BadgesApi {
  BadgesApi(this._client);

  final ApiClient _client;

  Future<CredentialBadgesProjection?> fetch() async {
    try {
      final data = await _client.get<Map<String, dynamic>>(ApiPaths.authMe);
      return CredentialBadgesProjection.fromProfileResponse(data);
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }

  Future<CredentialVisibilityDecisionResult> decide(
    CredentialVisibilityDecisionRequest request,
  ) async {
    try {
      final response = await _client.raw.post<Object?>(
        ApiPaths.credentialsVisibility,
        data: request.toJson(),
      );
      return CredentialVisibilityDecisionResult.fromResponse(response.data);
    } on DioException catch (error, stackTrace) {
      final data = error.response?.data;
      if (error.response?.statusCode == 422 &&
          data is Map &&
          data['detail'] == 'consent_text_version_unknown') {
        throw const CredentialVisibilityConsentChanged();
      }
      throw AppFailure.from(error, stackTrace);
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }
}
