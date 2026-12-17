import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:aveli/api/auth_repository.dart' show apiClientProvider;
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/assessments/data/assessment_presentation.dart';
import 'package:aveli/features/practice/data/practice_read_support.dart';
import 'quality_models.dart';

final practiceQualityRepositoryProvider = Provider<PracticeQualityRepository>((
  ref,
) {
  ref.watch(authSessionScopeProvider.select((state) => state.cacheKey));
  return PracticeQualityRepository(ref.watch(apiClientProvider).raw);
});

class QualityFailure implements Exception {
  const QualityFailure({
    this.message,
    this.dark = false,
    this.technical = false,
  });
  final String? message;
  final bool dark, technical;
  @override
  String toString() => 'QualityFailure';
}

class PracticeQualityRepository {
  const PracticeQualityRepository(this.client);
  final Dio client;

  Future<SurfaceTextBundle> bootstrap(CancelToken token) =>
      practiceBootstrap(client, cancelToken: token);

  Future<T> _get<T>(
    String path,
    T Function(Object?) parse,
    CancelToken token, {
    String? cursor,
  }) async {
    try {
      final response = await client.get<Object?>(
        path,
        options: practiceReadOptions(),
        cancelToken: token,
        queryParameters: cursor == null ? null : {'cursor': cursor},
      );
      return parse(response.data);
    } on DioException catch (error) {
      String? message;
      try {
        final refusal = SurfaceRefusal.fromResponse(
          practiceMap(error.response?.data)['detail'],
        );
        if (refusal.facts.isEmpty &&
            const {
              'practice_access_denied',
              'practice_not_found',
              'practice_request_invalid',
              'practice_posture_denied',
              'practice_processing_unavailable',
            }.contains(refusal.code)) {
          message = refusal.message;
        }
      } catch (_) {
        /* Unknown response data stays outside the private view. */
      }
      throw QualityFailure(
        message: message,
        dark: error.response?.statusCode == 404 && message == null,
      );
    } catch (_) {
      throw const QualityFailure(technical: true);
    }
  }

  Future<QualityPageResult> list(CancelToken token, {String? cursor}) => _get(
    ApiPaths.operatorPracticeQuality,
    QualityPageResult.fromResponse,
    token,
    cursor: cursor,
  );

  Future<QualityEntry> detail(String ref, CancelToken token) => _get(
    ApiPaths.operatorPracticeQualityDetail(ref),
    (body) => QualityEntry.fromResponse(body, expectedRef: ref),
    token,
  );
}
