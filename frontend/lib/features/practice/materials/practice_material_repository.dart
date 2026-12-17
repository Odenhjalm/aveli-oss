import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/assessments/data/assessment_presentation.dart';
import 'package:aveli/features/practice/data/practice_read_support.dart';
import 'practice_material_models.dart';

final practiceMaterialRepositoryProvider = Provider<PracticeMaterialRepository>(
  (ref) {
    ref.watch(authSessionScopeProvider.select((s) => s.cacheKey));
    return PracticeMaterialRepository(ref.watch(apiClientProvider).raw);
  },
);

class MaterialReadFailure implements Exception {
  const MaterialReadFailure({
    this.message,
    this.denied = false,
    this.changed = false,
  });
  final String? message;
  final bool denied, changed;
  @override
  String toString() => 'MaterialReadFailure';
}

class PracticeMaterialRepository {
  PracticeMaterialRepository(this.client);
  final Dio client;
  Future<SurfaceTextBundle> bootstrap({CancelToken? cancelToken}) =>
      practiceBootstrap(client, cancelToken: cancelToken);

  Future<T> _read<T>(
    PracticeMaterialDefinition definition,
    String ref,
    T Function(Object?) parse,
    CancelToken? cancelToken,
  ) async {
    try {
      final response = await client.get<Object?>(
        definition.path(ref),
        queryParameters: definition.query,
        options: practiceReadOptions(),
        cancelToken: cancelToken,
      );
      return parse(response.data);
    } on DioException catch (error) {
      String? message;
      var changed = false;
      try {
        final refusal = SurfaceRefusal.fromResponse(
          practiceMap(error.response?.data)['detail'],
        );
        if (refusal.facts.isEmpty &&
            (refusal.code.startsWith('material_') ||
                refusal.code == 'preview_changed')) {
          message = refusal.message;
          changed = refusal.code == 'preview_changed';
        }
      } catch (_) {
        /* No response/request body crosses this boundary. */
      }
      throw MaterialReadFailure(
        message: message,
        changed: changed,
        denied: {401, 403, 404, 410}.contains(error.response?.statusCode),
      );
    } catch (_) {
      throw const MaterialReadFailure();
    }
  }

  Future<PracticeTemplateRead> template(
    PracticeMaterialDefinition d, {
    CancelToken? cancelToken,
  }) => _read(
    d,
    d.templateRef,
    (raw) => PracticeTemplateRead(raw, d),
    cancelToken,
  );
  Future<PracticePdfRead> pdf(
    PracticeMaterialDefinition d,
    String ref, {
    CancelToken? cancelToken,
  }) => _read(d, ref, (raw) => PracticePdfRead(raw, d, ref), cancelToken);
}
