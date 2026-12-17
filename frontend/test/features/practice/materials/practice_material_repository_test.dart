import 'dart:convert';
import 'dart:typed_data';
import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/features/practice/materials/practice_material_models.dart';
import 'package:aveli/features/practice/materials/practice_material_repository.dart';
import 'practice_material_models_test.dart' show materialFixture;

class MaterialAdapter implements HttpClientAdapter {
  MaterialAdapter(this.fixture);
  final Map<String, dynamic> fixture;
  final requests = <RequestOptions>[];
  Future<ResponseBody> Function(RequestOptions)? respond;
  ResponseBody json(Object? value, [int status = 200]) =>
      ResponseBody.fromString(
        jsonEncode(value),
        status,
        headers: {
          Headers.contentTypeHeader: [Headers.jsonContentType],
        },
      );
  @override
  Future<ResponseBody> fetch(
    RequestOptions o,
    Stream<Uint8List>? stream,
    Future<void>? cancelFuture,
  ) async {
    requests.add(o);
    if (respond != null) return respond!(o);
    if (o.path == '/practice/presentation-texts') {
      return json(fixture['bootstrap']);
    }
    final pinned = o.path.contains('/qualification-rounds/');
    final old =
        pinned &&
        o.queryParameters['requirements_version_ref'] ==
            fixture['old_pinned']['requirements_version_ref'];
    if (Uri.decodeComponent(o.path).contains('c3-reflection:')) {
      return json(
        fixture[pinned
            ? (old ? 'old_template' : 'pinned_template')
            : 'preview_template'],
      );
    }
    final refs = fixture[pinned ? 'pinned_pdfs' : 'preview_pdfs'] as List;
    return json(
      refs.singleWhere((r) => o.path.endsWith('/${r['material_ref']}')),
    );
  }

  @override
  void close({bool force = false}) {}
}

(PracticeMaterialRepository, MaterialAdapter) materialRepository(
  Map<String, dynamic> f,
) {
  final adapter = MaterialAdapter(f);
  return (
    PracticeMaterialRepository(
      Dio(BaseOptions(baseUrl: 'https://synthetic.example.test'))
        ..httpClientAdapter = adapter,
    ),
    adapter,
  );
}

void main() {
  test(
    'preview and pinned reads have exact version query and no-store',
    () async {
      final f = materialFixture();
      final (repo, adapter) = materialRepository(f);
      for (final key in ['preview', 'old_pinned']) {
        final d = PracticeMaterialDefinition.fromRequirements(f[key]);
        await repo.template(d);
        final request = adapter.requests.last;
        expect(request.path, d.path(d.templateRef));
        expect(request.queryParameters, d.query);
        expect(request.headers['Cache-Control'], 'no-store');
      }
    },
  );
  test(
    'each PDF read reauthorizes and a completed denial retains no payload',
    () async {
      final f = materialFixture();
      final (repo, adapter) = materialRepository(f);
      final d = PracticeMaterialDefinition.fromRequirements(f['preview']);
      await repo.pdf(d, d.pdfRefs[0]);
      adapter.respond = (o) async => adapter.json({
        'detail': {
          'code': 'material_access_denied',
          'facts': {},
          'message': 'Du har inte tillgång till det här materialet.',
        },
      }, 403);
      await expectLater(
        repo.pdf(d, d.pdfRefs[0]),
        throwsA(
          isA<MaterialReadFailure>().having((e) => e.denied, 'denied', true),
        ),
      );
      expect(adapter.requests.length, 2);
    },
  );
}
