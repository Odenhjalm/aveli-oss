import 'dart:convert';
import 'dart:typed_data';
import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/api/api_client.dart'
    show kApiHandleForbiddenLocallyExtraKey;
import 'package:aveli/features/practice/student/student_models.dart';
import 'package:aveli/features/practice/student/student_repository.dart';
import 'student_models_test.dart' show studentFixture, fixtureReport;

class StudentFixtureAdapter implements HttpClientAdapter {
  StudentFixtureAdapter(this.family);
  final Map<String, dynamic> family;
  final requests = <RequestOptions>[];
  Future<ResponseBody> Function(RequestOptions)? responder;
  Object? report;
  ResponseBody json(Object? data, [int status = 200]) =>
      ResponseBody.fromString(
        jsonEncode(data),
        status,
        headers: {
          Headers.contentTypeHeader: [Headers.jsonContentType],
        },
      );
  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<Uint8List>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    requests.add(options);
    if (responder != null) return responder!(options);
    if (options.path == '/practice/presentation-texts') {
      return json(studentFixture()['bootstrap']);
    }
    if (options.path.endsWith('/reflection')) {
      return json(report ?? family['initial']);
    }
    if (options.path.endsWith('/requirements') ||
        options.path.endsWith('/diploma-requirements')) {
      return json(family['requirements']);
    }
    if (options.path.contains('/practice-materials/')) {
      return json(family['material']);
    }
    if (options.path.endsWith('/contact')) return json(family['contact']);
    if (options.path.endsWith('/links/current')) return json(family['link']);
    if (options.path.endsWith('/slots')) return json(family['slots']);
    if (options.path == '/practice/bookings') return json(family['bookings']);
    if (options.path.startsWith('/practice/bookings/')) {
      return json(family['booking_view']);
    }
    if (options.path.startsWith('/practice/families/')) {
      return json(family['workspace']);
    }
    throw StateError('Unplanned fixture path');
  }

  @override
  void close({bool force = false}) {}
}

(StudentRepository, StudentFixtureAdapter) fixtureRepository(
  Map<String, dynamic> family,
) {
  final adapter = StudentFixtureAdapter(family);
  final dio = Dio(BaseOptions(baseUrl: 'https://synthetic.example.test'))
    ..httpClientAdapter = adapter;
  return (StudentRepository(dio), adapter);
}

void main() {
  test(
    'exact pinned material read uses encoded ref and version and no-store',
    () async {
      final f = studentFixture()['families'][0] as Map<String, dynamic>;
      final (repo, adapter) = fixtureRepository(f);
      await repo.template(
        f['family'],
        f['round'],
        f['requirements_version_ref'],
        f['material']['material_ref'],
      );
      final request = adapter.requests.single;
      expect(
        request.path,
        contains(Uri.encodeComponent(f['material']['material_ref'])),
      );
      expect(request.queryParameters, {
        'requirements_version_ref': f['requirements_version_ref'],
      });
      expect(request.headers['Cache-Control'], 'no-store');
      expect(request.extra[kApiHandleForbiddenLocallyExtraKey], true);
    },
  );
  test(
    'optional null/selected-empty write never invents answers and command is immutable',
    () {
      final f = studentFixture()['families'][0] as Map<String, dynamic>;
      final (repo, _) = fixtureRepository(f);
      final report = fixtureReport(f, f['initial']);
      final empty = repo.saveReflection(report, null, {});
      expect(empty.body['variant_id'], isNull);
      expect(empty.body['answers'], isEmpty);
      final values = <String, String?>{'own_development': 'Private draft'};
      final selected = repo.saveReflection(report, 'aura_chakra', values);
      values['own_development'] = 'Changed later';
      expect(
        (selected.body['answers'] as Map)['own_development'],
        'Private draft',
      );
      expect(
        repo.saveReflection(report, 'aura_chakra', {}).body['answers'],
        isEmpty,
      );
      expect(
        () => repo.saveReflection(report, 'aura_chakra', {
          'scanning_limits': 'wrong variant',
        }),
        throwsA(isA<StudentFailure>()),
      );
    },
  );
  test(
    'private transport failures retain no request, email, body or driver error',
    () async {
      final f = studentFixture()['families'][0] as Map<String, dynamic>;
      final (repo, adapter) = fixtureRepository(f);
      adapter.responder = (options) async =>
          adapter.json({'detail': 'private leaked body'}, 403);
      try {
        await repo.contact();
        fail('expected denial');
      } on StudentFailure catch (error) {
        expect(error.denied, true);
        expect(error.message, isNull);
        expect(error.toString(), 'StudentFailure');
      }
    },
  );
  test('cancellation command targets original backend booking only', () {
    final p = studentFixture()['pending'];
    final repo = StudentRepository(Dio());
    final b = StudentBooking(p['booking']['data'], p['round']);
    final command = repo.cancelBooking(b);
    expect(command.path, '/practice/bookings/${b.ref}/cancel');
    expect(command.body.keys, ['command_id']);
    expect(
      () => repo.cancelBooking(
        StudentBooking(p['cancelled']['data'], p['round']),
      ),
      throwsA(isA<StudentFailure>()),
    );
  });
}
