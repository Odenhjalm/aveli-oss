import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/core/errors/app_failure.dart';

class MediaControlPlaneRepository {
  MediaControlPlaneRepository(this._client);

  final ApiClient _client;

  Future<Map<String, dynamic>> fetchHealth() async {
    try {
      final response = await _client.get<Map<String, dynamic>>(
        ApiPaths.adminMediaHealth,
      );
      return Map<String, dynamic>.from(response);
    } catch (error, stackTrace) {
      throw AppFailure.from(error, stackTrace);
    }
  }
}
