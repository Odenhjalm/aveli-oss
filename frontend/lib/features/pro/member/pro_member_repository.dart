import 'package:dio/dio.dart';
import 'package:uuid/uuid.dart';
import 'package:aveli/api/api_client.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart'
    show SurfaceTextBundle;
import '../operator/pro_operator_models.dart' show proMap;
import 'pro_member_models.dart';

class ProMemberRepository {
  const ProMemberRepository(this.client);
  final Dio client;
  Future<Object?> _request(
    String method,
    String path, {
    Object? body,
    Map<String, Object?>? query,
  }) async {
    try {
      return (await client.request<Object?>(
        path,
        data: body,
        queryParameters: query,
        options: Options(method: method, headers: kApiDarkSurfaceReadHeaders),
      )).data;
    } on DioException catch (error) {
      final status = error.response?.statusCode;
      if (status == 410) throw const ProSurfaceDark();
      final refusal = ProRefusal.fromResponse(error.response?.data, status);
      if ((status == 401 || status == 403) && refusal == null) rethrow;
      final id = body is Map ? body['command_id'] : null;
      if (id is String &&
          (refusal == null || refusal.code == 'pro_processing_unavailable')) {
        throw ProUnknownOutcome(id);
      }
      if (refusal != null) throw refusal;
      rethrow;
    }
  }

  Future<SurfaceTextBundle> bootstrap() async {
    final raw = proMap(await _request('GET', ApiPaths.proPresentationTexts));
    if (raw['catalog_id'] != 'pro') throw StateError('Invalid Pro bootstrap');
    return SurfaceTextBundle.parseRequired(
      raw['text_bundles'],
      bundleIds: const {'pro.member.v1'},
    );
  }

  Future<ProMemberProjection> projection(String courseFamilyId) async =>
      ProMemberProjection.fromResponse(
        await _request(
          'GET',
          ApiPaths.proMe,
          query: {
            'context': proDiplomaView,
            'course_family_id': courseFamilyId,
            'surface': 'web',
          },
        ),
      );

  Future<ProMemberProjection> acknowledge(
    ProMemberQuestion question, {
    String? commandId,
  }) async => ProMemberProjection.fromResponse(
    await _request(
      'POST',
      ApiPaths.proPresentations,
      body: {
        'command_id': commandId ?? const Uuid().v4(),
        'source': proDiplomaView,
        'anchor': question.anchor,
      },
    ),
  );
  Future<ProMemberProjection> answer(
    ProMemberAction action, {
    String? presentationRef,
    String? commandId,
  }) async => ProMemberProjection.fromResponse(
    await _request(
      'POST',
      ApiPaths.proAnswers,
      body: {
        'command_id': commandId ?? const Uuid().v4(),
        'answer': action.kind == 'answer_yes' ? 'yes' : 'no',
        'source': action.target['source'],
        'presentation_ref': presentationRef,
      },
    ),
  );
  Future<ProMemberTerms> terms() async => ProMemberTerms.fromResponse(
    await _request('GET', ApiPaths.proApplicationTermsCurrent),
  );
  Future<ProMemberProjection> submit(
    ProMemberAction action,
    ProMemberTerms terms, {
    String? commandId,
  }) async {
    if (!terms.binds(action)) throw StateError('Terms changed');
    return ProMemberProjection.fromResponse(
      await _request(
        'POST',
        ApiPaths.proApplicationSubmissions(
          action.target['application_ref'] as String,
        ),
        body: {
          'command_id': commandId ?? const Uuid().v4(),
          'source': action.target['source'],
          'terms_version_ref': terms.version,
          'document_sha256': terms.digest,
          'terms_accepted': true,
        },
      ),
    );
  }

  Future<ProMemberProjection> command(String id) async {
    final envelope = proMap(await _request('GET', ApiPaths.proCommand(id)));
    final row = proMap(envelope['data']);
    if (row['command_id'] != id || row['state'] != 'recorded') {
      throw StateError('Wrong command result');
    }
    final result = proMap(row['result']);
    if (result['kind'] != 'member_projection') {
      throw StateError('Wrong command kind');
    }
    return ProMemberProjection.fromResponse({
      'data': result['projection'],
      'text_bundles': envelope['text_bundles'],
    });
  }
}
