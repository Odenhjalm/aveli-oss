import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/assessments/data/assessments_repository.dart';
import 'family_attempt_test_fixtures.dart';

class _Client implements ApiClient {
  _Client(this.raw);
  @override
  final Dio raw;
  @override
  dynamic noSuchMethod(Invocation invocation) => throw UnimplementedError();
}

Map<String, Object?> _receipt({
  String action = 'start',
  String resolution = 'started',
  bool replayed = false,
  String id = 'command-1',
}) => {
  'id': id,
  'action': action,
  'resolution': resolution,
  'original_http_status': resolution == 'started' ? 201 : 200,
  'replayed': replayed,
};

void main() {
  group('lifecycle wire', () {
    test('historical submitted read permits absent old conduct timestamp', () {
      final raw = familyAttemptFixture(state: 'submitted');
      (raw['attempt'] as Map)['conduct_accepted_at'] = null;
      expect(FamilyAttemptLifecycle.fromResponse(raw).result!.passed, isFalse);
    });
    for (final status in ['active', 'revoked']) {
      test('$status credential must retain its own attempt version', () {
        final raw = familyAttemptFixture(
          state: 'submitted',
          passed: true,
          credentialStatus: status,
        );
        (raw['credential'] as Map)['assessment_version'] = 2;
        expect(
          () => FamilyAttemptLifecycle.fromResponse(raw),
          throwsStateError,
        );
      });
    }
    for (final state in [
      'open',
      'submitted',
      'aborted',
      'closed_legacy',
      'closed_retired',
    ]) {
      test('parses $state without deriving another lifecycle', () {
        final model = FamilyAttemptLifecycle.fromResponse(
          familyAttemptFixture(state: state),
        );
        expect(model.state, FamilyAttemptState.parse(state));
        expect(model.isOpen, state == 'open');
        expect(model.questions, state == 'open' ? hasLength(2) : isEmpty);
        expect(model.courseFamilyId, 'f-1');
        expect(model.version, 1);
        if (model.isOpen) {
          expect(model.asStart.questions.map((q) => q.id), ['q-1', 'q-2']);
          expect(model.actionTarget?.attemptId, 'at-1');
        } else {
          expect(() => model.asStart, throwsStateError);
        }
      });
    }
    for (final status in ['active', 'revoked']) {
      test('passed $status preserves its original credential', () {
        final result = FamilyAttemptLifecycle.fromResponse(
          familyAttemptFixture(
            state: 'submitted',
            passed: true,
            credentialStatus: status,
          ),
        ).result!;
        expect(result.passed, isTrue);
        expect(result.credential!.status, status);
        expect(result.credential!.assessmentVersion, 1);
        expect(result.credential!.examinerSignatureName, 'Demo Lärare');
        if (status == 'revoked') {
          expect(
            result.credential!.presentation.text('record'),
            contains('provversion 1'),
          );
          expect(result.credential!.profileActionAvailable, isFalse);
        }
      });
    }
    test(
      'passed with pending practice progress parses without a credential',
      () {
        final lifecycle = FamilyAttemptLifecycle.fromResponse(
          familyAttemptFixture(
            state: 'submitted',
            passed: true,
            pendingPractice: true,
          ),
        );
        final result = lifecycle.result!;
        expect(result.passed, isTrue);
        expect(result.credential, isNull);
        expect(result.pendingPractice, isTrue);
        expect(result.diplomaProgress!.state, 'pending_practice');
        expect(result.diplomaProgress!.qualificationRoundRef, 'round-1');
        expect(result.diplomaProgress!.requirementsVersionRef, 'req-v1');
        expect(result.diplomaActions.single.kind, 'view_requirements');
        expect(result.diplomaActions.single.label, 'Visa kravlistan');
        expect(result.presentation.text('title'), 'Du har klarat slutprovet.');
      },
    );
    for (final contractError in [
      'pending_with_credential',
      'issued_without_credential',
      'unknown_state',
      'pending_without_pin',
    ]) {
      test('$contractError is a controlled parsing failure', () {
        final raw = familyAttemptFixture(
          state: 'submitted',
          passed: true,
          pendingPractice: true,
        );
        switch (contractError) {
          case 'pending_with_credential':
            raw['credential'] = (familyAttemptFixture(
              state: 'submitted',
              passed: true,
            ))['credential'];
          case 'issued_without_credential':
            raw['diploma_progress'] = <String, Object?>{
              'state': 'issued',
              'qualification_round_ref': 'round-1',
              'requirements_version_ref': 'req-v1',
            };
          case 'unknown_state':
            raw['diploma_progress'] = <String, Object?>{
              'state': 'revoked',
              'qualification_round_ref': 'round-1',
              'requirements_version_ref': 'req-v1',
            };
          case 'pending_without_pin':
            raw['diploma_progress'] = <String, Object?>{
              'state': 'pending_practice',
              'requirements_version_ref': 'req-v1',
            };
        }
        expect(
          () => FamilyAttemptLifecycle.fromResponse(raw),
          throwsStateError,
        );
      });
    }
    for (final invalid in [
      'null',
      'unknown',
      'version',
      'issuer',
      'number',
      'examiner',
      'catalog',
    ]) {
      test('passed with invalid $invalid is a controlled parsing failure', () {
        final raw = familyAttemptFixture(state: 'submitted', passed: true);
        final credential = raw['credential']! as Map;
        switch (invalid) {
          case 'null':
            raw['credential'] = null;
          case 'unknown':
            credential['status'] = 'pending';
          case 'version':
            credential['assessment_version'] = null;
          case 'issuer':
            credential['issued_by_authority'] = 'teacher';
          case 'number':
            credential.remove('credential_number');
          case 'examiner':
            credential.remove('examiner_signature_name');
          case 'catalog':
            raw['text_bundles'] = <Object?>[];
        }
        expect(
          () => FamilyAttemptLifecycle.fromResponse(raw),
          throwsStateError,
        );
      });
    }
    for (final invalid in [
      'scope',
      'count',
      'version',
      'conduct',
      'duplicate_question',
      'answer_key',
      'cancel_copy',
      'open_target',
      'result_id',
      'closure_reason',
    ]) {
      test('rejects inconsistent $invalid wire', () {
        final raw = familyAttemptFixture(
          state: invalid == 'result_id'
              ? 'submitted'
              : invalid == 'closure_reason'
              ? 'aborted'
              : 'open',
        );
        final attempt = raw['attempt']! as Map;
        switch (invalid) {
          case 'scope':
            attempt['scope'] = 'lesson';
          case 'count':
            attempt['question_count'] = 3;
          case 'version':
            attempt['version'] = 0;
          case 'conduct':
            attempt['conduct_accepted_at'] = null;
          case 'duplicate_question':
            ((raw['questions'] as List)[1] as Map)['id'] = 'q-1';
          case 'answer_key':
            ((raw['questions'] as List)[0] as Map)['correct'] = [1];
          case 'cancel_copy':
            (raw['presentation'] as Map).remove('cancel_body');
          case 'open_target':
            (raw['action_target'] as Map)['attempt_id'] = 'foreign';
          case 'result_id':
            raw['attempt_id'] = 'foreign';
          case 'closure_reason':
            (raw['closure'] as Map)['reason'] = 'version_retired';
        }
        expect(
          () => FamilyAttemptLifecycle.fromResponse(raw),
          throwsStateError,
        );
      });
    }
    test('old deadline does not override canonical start or back', () {
      for (final action in ['start', 'back']) {
        final raw = familyAttemptFixture(
          state: 'closed_retired',
          nextAction: action,
        )..['next_attempt_at'] = '2020-01-01T00:00:00Z';
        final model = FamilyAttemptLifecycle.fromResponse(raw);
        expect(model.nextAction, FamilyAttemptAction.parse(action));
        expect(model.nextAttemptAt!.year, 2020);
      }
    });
    test('retained history and current resume target are separate', () {
      final raw = familyAttemptFixture(
        state: 'closed_legacy',
        nextAction: 'resume',
        resumeAttemptId: 'open-now',
      );
      (raw['closure'] as Map).addAll(<String, Object?>{
        'retained_attempt_id': 'old-submitted',
        'retained_attempt': {
          'id': 'old-submitted',
          'version': 1,
          'started_at': '2026-09-22T10:00:00Z',
          'state': 'submitted',
          'href': '/assessments/attempts/old-submitted',
          'label': 'Visa försöket',
        },
      });
      final model = FamilyAttemptLifecycle.fromResponse(raw);
      expect(
        model.closure!.retainedAttempt!.state,
        FamilyAttemptState.submitted,
      );
      expect(model.actionTarget!.attemptId, 'open-now');
      expect(model.closure!.retainedAttempt!.id, 'old-submitted');
    });
    test('start receipt can replay a later terminal lifecycle', () {
      final model = FamilyAttemptLifecycle.fromResponse(
        familyAttemptFixture(
          state: 'aborted',
          command: _receipt(replayed: true),
        ),
      );
      expect(model.state, FamilyAttemptState.aborted);
      expect(model.command!.resolution, 'started');
      expect(model.command!.originalHttpStatus, 201);
      expect(model.command!.replayed, isTrue);
    });
    test('null course target does not prevent historical owner read', () {
      final model = FamilyAttemptLifecycle.fromResponse(
        familyAttemptFixture(state: 'submitted')..['course_target'] = null,
      );
      expect(model.result, isA<DiplomaResult>());
      expect(model.courseTarget, isNull);
    });
    test(
      'overview inherits bundle for each independently numbered closure',
      () {
        final raw = familyOverviewFixture(
          openAttempt: familyAttemptFixture(),
          closures: [
            familyAttemptFixture(state: 'closed_retired', attemptId: 'old-1')
              ..['display_number'] = 1,
            familyAttemptFixture(state: 'closed_retired', attemptId: 'old-2')
              ..['display_number'] = 2,
          ],
        );
        final model = FamilyAttemptOverview.fromResponse(raw);
        expect(model.closures.map((c) => c.displayNumber), [1, 2]);
        expect(model.closures.every((c) => !c.text.isEmpty), isTrue);
        expect(model.nextAction, FamilyAttemptAction.resume);
        expect(model.openAttempt!.attempt.id, 'at-1');
      },
    );
    test('overview rejects another family or non-open open slot', () {
      final raw = familyOverviewFixture(openAttempt: familyAttemptFixture());
      raw['course_family_id'] = 'foreign';
      expect(() => FamilyAttemptOverview.fromResponse(raw), throwsStateError);
      expect(
        () => FamilyAttemptOverview.fromResponse(
          familyOverviewFixture(
            openAttempt: familyAttemptFixture(state: 'submitted'),
          ),
        ),
        throwsStateError,
      );
    });
    test(
      'context keeps accepted attempt independently of today blocked gate',
      () {
        final context = AssessmentContext.fromResponse(
          familyContextFixture(
            blocked: true,
            overview: familyOverviewFixture(
              openAttempt: familyAttemptFixture(),
            ),
          ),
        );
        expect(context.diploma!.attemptState!.openAttempt!.isOpen, isTrue);
        expect(context.diploma!.issuanceReadiness!.isReady, isFalse);
      },
    );
  });

  group('real repository transport', () {
    late Dio dio;
    late AssessmentsRepository repository;
    late List<RequestOptions> requests;
    setUp(() {
      dio = Dio(BaseOptions(baseUrl: 'https://example.test'));
      repository = AssessmentsRepository(client: _Client(dio));
      requests = [];
    });
    tearDown(() => dio.close(force: true));
    void respond(Object? Function(RequestOptions) body) {
      dio.interceptors.add(
        InterceptorsWrapper(
          onRequest: (request, handler) {
            requests.add(request);
            handler.resolve(
              Response(
                requestOptions: request,
                statusCode: 200,
                data: body(request),
              ),
            );
          },
        ),
      );
    }

    const command = FamilyAttemptStartCommand(
      commandId: 'command-1',
      assessmentId: 'd-1',
      conductTextVersion: 1,
    );
    test(
      'canonical response accepts supported UUID aliases without changing retry body',
      () async {
        const id = 'f14cfddb-e0e7-5315-973e-a59ded476311';
        final alias = '{${id.toUpperCase()}}';
        respond((request) {
          if (request.path.contains('diploma-attempt-state')) {
            final raw = familyOverviewFixture(nextAction: 'back');
            raw['course_family_id'] = id;
            return raw;
          }
          final raw = familyAttemptFixture(
            attemptId: id,
            command: request.method == 'POST' ? _receipt(id: id) : null,
          );
          (raw['attempt'] as Map)['assessment_id'] = id;
          return raw;
        });
        await repository.fetchFamilyAttempt(alias);
        await repository.fetchFamilyAttemptState('urn:uuid:$id');
        final original = FamilyAttemptStartCommand(
          commandId: alias,
          assessmentId: 'urn:uuid:$id',
          conductTextVersion: 1,
        );
        await repository.startFamilyAttempt(original);
        expect(requests.last.data, original.toJson());
        expect((requests.last.data as Map)['command_id'], alias);
        expect(requests.last.path, contains('urn%3Auuid%3A'));
      },
    );
    test(
      'same immutable start URL and body retry returns current terminal state',
      () async {
        respond(
          (request) => familyAttemptFixture(
            state: requests.length == 1 ? 'open' : 'aborted',
            command: _receipt(replayed: requests.length > 1),
          ),
        );
        expect((await repository.startFamilyAttempt(command)).isOpen, isTrue);
        expect(
          (await repository.startFamilyAttempt(command)).state,
          FamilyAttemptState.aborted,
        );
        expect(requests.map((r) => r.path), [
          '/assessments/d-1/attempts',
          '/assessments/d-1/attempts',
        ]);
        expect(requests.map((r) => r.data), [
          command.toJson(),
          command.toJson(),
        ]);
        expect(
          () => command.toJson()['conduct_text_version'] = 2,
          throwsUnsupportedError,
        );
      },
    );
    for (final state in [
      'open',
      'submitted',
      'aborted',
      'closed_legacy',
      'closed_retired',
    ]) {
      test('owner GET $state issues no start, submit or cancel', () async {
        respond((_) => familyAttemptFixture(state: state));
        expect(
          (await repository.fetchFamilyAttempt('at-1')).state,
          FamilyAttemptState.parse(state),
        );
        expect(requests.single.method, 'GET');
        expect(requests.single.path, '/assessments/attempts/at-1');
        expect(requests.single.data, isNull);
      });
    }
    test('submit keeps empty answers without client grading', () async {
      respond((_) => familyAttemptFixture(state: 'submitted'));
      final result = await repository.submitFamilyAttempt(
        'at-1',
        answers: {
          'q-1': [],
          'q-2': [1],
        },
      );
      expect(requests.single.path, '/assessments/attempts/at-1/submit');
      expect(requests.single.data, {
        'answers': {
          'q-1': [],
          'q-2': [1],
        },
      });
      expect(result.result!.passed, isFalse);
    });
    test('cancel may lose to a committed submitted result', () async {
      respond(
        (_) => familyAttemptFixture(
          state: 'submitted',
          passed: true,
          command: _receipt(action: 'cancel', resolution: 'already_terminal'),
        ),
      );
      final result = await repository.cancelFamilyAttempt(
        'at-1',
        commandId: 'command-1',
      );
      expect(result.result!.passed, isTrue);
      expect(requests.single.path, '/assessments/attempts/at-1/cancel');
      expect(requests.single.data, {'command_id': 'command-1'});
      expect(requests.single.method, 'POST');
    });
    test(
      'overview checks family identity and sends no query authority',
      () async {
        respond((_) => familyOverviewFixture());
        await repository.fetchFamilyAttemptState('f-1');
        expect(
          requests.single.path,
          '/course-families/f-1/diploma-attempt-state',
        );
        expect(requests.single.queryParameters, isEmpty);
        await expectLater(
          repository.fetchFamilyAttemptState('foreign'),
          throwsA(isA<AppFailure>()),
        );
      },
    );
    test(
      'wrong attempt identity cannot be accepted from GET or submit',
      () async {
        respond((_) => familyAttemptFixture(attemptId: 'foreign'));
        await expectLater(
          repository.fetchFamilyAttempt('at-1'),
          throwsA(isA<AppFailure>()),
        );
        await expectLater(
          repository.submitFamilyAttempt('at-1', answers: {}),
          throwsA(isA<AppFailure>()),
        );
      },
    );
    test('another command receipt is rejected', () async {
      respond((_) => familyAttemptFixture(command: _receipt(id: 'other')));
      await expectLater(
        repository.startFamilyAttempt(command),
        throwsA(isA<AppFailure>()),
      );
    });
    test(
      'canonical answers_invalid retains completed backend message',
      () async {
        dio.interceptors.add(
          InterceptorsWrapper(
            onRequest: (request, handler) {
              requests.add(request);
              handler.reject(
                DioException(
                  requestOptions: request,
                  type: DioExceptionType.badResponse,
                  response: Response(
                    requestOptions: request,
                    statusCode: 409,
                    data: {
                      'detail': {
                        'code': 'answers_invalid',
                        'facts': {},
                        'message': 'Svarens format är ogiltigt.',
                      },
                    },
                  ),
                ),
              );
            },
          ),
        );
        await expectLater(
          repository.submitFamilyAttempt(
            'at-1',
            answers: {
              'unknown': [1],
            },
          ),
          throwsA(
            isA<AssessmentRefusal>()
                .having((e) => e.code, 'code', 'answers_invalid')
                .having(
                  (e) => e.message,
                  'message',
                  'Svarens format är ogiltigt.',
                ),
          ),
        );
        expect(requests, hasLength(1));
      },
    );
  });

  group('EvidenceRecovery (C1-S05a)', () {
    test('required and recorded parse with their own action kinds', () {
      final required = EvidenceRecovery.fromResponse(evidenceRecoveryFixture());
      expect(required.state, 'required');
      expect(required.recorded, isFalse);
      expect(required.recoveryRef, isNull);
      expect(required.action.kind, 'request_recovery');
      expect(required.action.label, evidenceRecoveryRequestLabel);
      expect(required.targetAttemptId, 'at-1');
      final recorded = EvidenceRecovery.fromResponse(
        evidenceRecoveryFixture(state: 'recorded', recoveryRef: 'case-7'),
      );
      expect(recorded.recorded, isTrue);
      expect(recorded.recoveryRef, 'case-7');
      expect(recorded.action.kind, 'view_recovery');
      expect(recorded.body, evidenceRecoveryRecordedBody);
    });

    test('an unknown state, a reference on the wrong state, a mismatched '
        'action or target, or a missing body is refused', () {
      final cases = <Map<String, Object?>>[
        evidenceRecoveryFixture(state: 'resolved'),
        {...evidenceRecoveryFixture(state: 'recorded'), 'recovery_ref': null},
        {...evidenceRecoveryFixture(), 'recovery_ref': 'case-1'},
        {...evidenceRecoveryFixture(), 'recovery_ref': ''},
        {
          ...evidenceRecoveryFixture(),
          'action': evidenceRecoveryFixture(state: 'recorded')['action'],
        },
        {
          ...evidenceRecoveryFixture(state: 'recorded', recoveryRef: 'case-1'),
          'action': evidenceRecoveryFixture(
            state: 'recorded',
            recoveryRef: 'case-2',
          )['action'],
        },
        evidenceRecoveryFixture(malformed: true),
        {...evidenceRecoveryFixture(), 'action': null},
      ];
      for (final payload in cases) {
        expect(
          () => EvidenceRecovery.fromResponse(payload),
          throwsA(anyOf(isA<FormatException>(), isA<StateError>())),
          reason: payload.toString(),
        );
      }
    });
  });

  group('C1-S05a recovery transport', () {
    late Dio dio;
    late AssessmentsRepository repository;
    late List<RequestOptions> requests;
    setUp(() {
      dio = Dio(BaseOptions(baseUrl: 'https://example.test'));
      repository = AssessmentsRepository(client: _Client(dio));
      requests = [];
    });
    tearDown(() => dio.close(force: true));
    void answer(int status, Object? Function(RequestOptions) body) {
      dio.interceptors.add(
        InterceptorsWrapper(
          onRequest: (request, handler) {
            requests.add(request);
            final response = Response(
              requestOptions: request,
              statusCode: status,
              data: body(request),
            );
            if (status < 400) return handler.resolve(response);
            handler.reject(
              DioException(
                requestOptions: request,
                type: DioExceptionType.badResponse,
                response: response,
              ),
            );
          },
        ),
      );
    }

    test(
      'the attempt read refused with read_state recovery is a typed refusal '
      'carrying the case and the backend body only',
      () async {
        answer(409, (_) => recoveryRefusalBody());
        await expectLater(
          repository.fetchFamilyAttempt('at-1'),
          throwsA(
            isA<AssessmentRefusal>()
                .having((r) => r.code, 'code', 'qualification_evidence_unavailable')
                .having((r) => r.detail['read_state'], 'read_state', 'recovery')
                .having((r) => r.message, 'message', evidenceRecoveryRequiredBody)
                .having(
                  (r) => EvidenceRecovery.fromResponse(r.detail['recovery']).state,
                  'embedded case',
                  'required',
                ),
          ),
        );
      },
    );

    test('a recovery refusal without a readable case is still typed', () async {
      answer(409, (_) => recoveryRefusalBody(malformed: true));
      await expectLater(
        repository.fetchFamilyAttempt('at-1'),
        throwsA(isA<AssessmentRefusal>().having((r) => r.message, 'message', '')),
      );
    });

    test('the case is read and requested on the recovery route', () async {
      answer(
        200,
        (request) => request.method == 'POST'
            ? evidenceRecoveryFixture(state: 'recorded')
            : evidenceRecoveryFixture(),
      );
      final read = await repository.fetchQualificationRecovery('at-1');
      expect(read.state, 'required');
      final recorded = await repository.requestQualificationRecovery(
        'at-1',
        commandId: 'cmd-1',
      );
      expect(recorded.recorded, isTrue);
      expect(requests.map((r) => r.method), ['GET', 'POST']);
      expect(
        requests.map((r) => r.path),
        everyElement('/assessments/attempts/at-1/qualification-recovery'),
      );
      expect(requests.last.data, {'command_id': 'cmd-1'});
    });

    test('a refused request keeps the backend refusal', () async {
      answer(
        409,
        (_) => {
          'detail': {
            'code': 'qualification_recovery_not_applicable',
            'facts': {},
            'message':
                'Bevisåterställning gäller inte det här försöket. Hämta det senaste läget.',
          },
        },
      );
      await expectLater(
        repository.requestQualificationRecovery('at-1', commandId: 'cmd-1'),
        throwsA(
          isA<AssessmentRefusal>().having(
            (r) => r.code,
            'code',
            'qualification_recovery_not_applicable',
          ),
        ),
      );
    });
  });
}
