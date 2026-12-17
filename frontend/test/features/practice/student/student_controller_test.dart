import 'dart:async';
import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/features/practice/student/student_controller.dart';
import 'student_models_test.dart' show studentFixture;
import 'student_repository_test.dart' show fixtureRepository;

void main() {
  test(
    'late read after scope disposal cannot restore private document',
    () async {
      final f = studentFixture()['families'][0] as Map<String, dynamic>;
      final (repo, adapter) = fixtureRepository(f);
      final controller = StudentController(
        repository: repo,
        familyId: f['family'],
        roundRef: f['round'],
        session: 'first',
      );
      final late = Completer<ResponseBody>();
      adapter.responder = (_) => late.future;
      final loading = controller.load();
      await Future<void>.delayed(Duration.zero);
      controller.clear();
      late.complete(adapter.json(studentFixture()['bootstrap']));
      await loading;
      expect(controller.workspace, isNull);
      expect(controller.report, isNull);
      controller.dispose();
    },
  );
  test(
    'uncertain save retries identical command/body and yields actual saved revision',
    () async {
      final f = studentFixture()['families'][0] as Map<String, dynamic>;
      final (repo, adapter) = fixtureRepository(f);
      final controller = StudentController(
        repository: repo,
        familyId: f['family'],
        roundRef: f['round'],
        session: 'same',
      );
      await controller.load();
      expect(controller.failure, isNull);
      await controller.openReport(controller.bookingItems.single);
      final report = controller.report!;
      final command = repo.saveReflection(report, 'scanning', {
        'own_development': 'Private draft',
      });
      adapter.responder = (options) async => throw DioException(
        requestOptions: options,
        type: DioExceptionType.connectionTimeout,
      );
      await controller.submit(command, 'reflection');
      expect(controller.hasPending, true);
      expect(controller.report, same(report));
      adapter.responder = (_) async => adapter.json(f['variants'][0]['saved']);
      await controller.retry();
      final writes = adapter.requests.where((r) => r.method == 'POST').toList();
      expect(writes, hasLength(2));
      expect(writes[0].data, writes[1].data);
      expect(
        controller.report!.revision,
        f['variants'][0]['saved']['data']['revision_ref'],
      );
      expect(controller.hasPending, false);
      controller.dispose();
    },
  );
  test(
    'fresh denial removes private report and uncertain command on account change',
    () async {
      final f = studentFixture()['families'][0] as Map<String, dynamic>;
      final (repo, adapter) = fixtureRepository(f);
      final c = StudentController(
        repository: repo,
        familyId: f['family'],
        roundRef: f['round'],
        session: 'same',
      );
      await c.load();
      await c.openReport(c.bookingItems.single);
      expect(c.report, isNotNull);
      adapter.responder = (_) async => adapter.json({}, 403);
      await c.load();
      expect(c.report, isNull);
      expect(c.template, isNull);
      expect(c.contact, isNull);
      expect(c.failure!.denied, true);
      c.clear();
      expect(c.pendingCommandId, isNull);
      c.dispose();
    },
  );
}
