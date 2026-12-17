import 'package:aveli/api/api_client.dart';
import 'package:dio/dio.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/features/community/data/profile_window_model.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart'
    show assessmentIdentityMatches;

class ProfileWindowUnavailable implements Exception {
  const ProfileWindowUnavailable({this.body, this.close});

  final String? body;
  final String? close;

  factory ProfileWindowUnavailable.fromResponse(Object? payload) {
    bool exactKeys(Map value, Set<String> keys) =>
        value.length == keys.length && value.keys.toSet().containsAll(keys);
    bool staticText(Object? value) =>
        value is String &&
        value.trim().isNotEmpty &&
        !value.contains('{') &&
        !value.contains('}');
    if (payload is! Map ||
        !exactKeys(payload, {'detail', 'presentation'}) ||
        payload['detail'] is! Map ||
        payload['presentation'] is! Map) {
      return const ProfileWindowUnavailable();
    }
    final detail = payload['detail'] as Map;
    final presentation = payload['presentation'] as Map;
    final body = presentation['body'];
    final close = presentation['close'];
    if (!exactKeys(detail, {'code', 'message'}) ||
        !{
          'profile_not_found',
          'profile_window_not_lit',
        }.contains(detail['code']) ||
        !exactKeys(presentation, {'body', 'close'}) ||
        detail['message'] != body ||
        !staticText(body) ||
        !staticText(close)) {
      return const ProfileWindowUnavailable();
    }
    return ProfileWindowUnavailable(
      body: body as String,
      close: close as String,
    );
  }
}

class ProfileWindowApi {
  ProfileWindowApi(this._client);

  final ApiClient _client;

  Future<ProfileWindow> fetch(String userId) async {
    try {
      final response = await _client.raw.get<Object?>(
        ApiPaths.communityProfileWindow(userId),
      );
      final window = ProfileWindow.fromResponse(response.data);
      if (!assessmentIdentityMatches(window.userId, userId)) {
        throw StateError('Profile window belongs to another subject');
      }
      return window;
    } on DioException catch (error) {
      final status = error.response?.statusCode;
      if (status == 404 || status == 410) {
        throw ProfileWindowUnavailable.fromResponse(error.response?.data);
      }
      rethrow;
    }
  }
}
