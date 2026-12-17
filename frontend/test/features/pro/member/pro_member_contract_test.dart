import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/features/pro/member/pro_member_models.dart';
import 'package:aveli/features/pro/member/pro_member_repository.dart';

final proFixture =
    jsonDecode(File('test/fixtures/dpp_m06/pro.json').readAsStringSync())
        as Map<String, dynamic>;
Map<String, dynamic> proEnvelope(String name) =>
    jsonDecode(jsonEncode(proFixture['cases'][name])) as Map<String, dynamic>;
typedef MemberReply = FutureOr<(Object?, int)> Function(RequestOptions request);

class MemberHarness {
  MemberHarness(this.reply) {
    dio.interceptors.add(
      InterceptorsWrapper(
        onRequest: (request, handler) async {
          requests.add(request);
          final (body, status) = await reply(request);
          if (status == 0) {
            handler.reject(
              DioException(
                requestOptions: request,
                type: DioExceptionType.connectionError,
              ),
            );
          } else {
            final response = Response<Object?>(
              requestOptions: request,
              data: body,
              statusCode: status,
            );
            if (status >= 400) {
              handler.reject(
                DioException(
                  requestOptions: request,
                  response: response,
                  type: DioExceptionType.badResponse,
                ),
              );
            } else {
              handler.resolve(response);
            }
          }
        },
      ),
    );
  }
  final MemberReply reply;
  final dio = Dio(BaseOptions(baseUrl: 'https://synthetic.invalid'));
  final requests = <RequestOptions>[];
}

void main() {
  test(
    'every real Pro projection parses without changing its authority facts',
    () {
      for (final entry in (proFixture['cases'] as Map).entries) {
        if (!(entry.value['data'] as Map).containsKey('status')) continue;
        final p = ProMemberProjection.fromResponse(entry.value);
        expect(
          p.status,
          entry.value['data']['status'],
          reason: entry.key.toString(),
        );
        expect(p.applicationRef, entry.value['data']['application_ref']);
      }
    },
  );
  test(
    'inline wording outside delivered bundle never becomes a question/ack',
    () {
      final p = ProMemberProjection.fromResponse(
        proEnvelope('question_pending'),
      );
      expect(p.question, isNotNull);
      expect(p.questionReady, isFalse);
      expect(p.actions.every((a) => !a.ready), isTrue);
      expect(
        ProMemberProjection.fromResponse(
          proEnvelope('suspended'),
        ).presentation.ready,
        isFalse,
      );
    },
  );
  test('a passed exam without a diploma asks and offers nothing', () {
    final p = ProMemberProjection.fromResponse(proEnvelope('not_eligible'));
    expect(p.question, isNull);
    expect(p.actions, isEmpty);
    expect(p.account, isNull);
  });
  test('a shown question stands, with its reference, until it is answered', () {
    final asked = ProMemberProjection.fromResponse(proEnvelope('question_lit'));
    final again = ProMemberProjection.fromResponse(
      proEnvelope('question_shown_lit'),
    );
    expect(asked.questionReady && again.questionReady, isTrue);
    expect(asked.question!.acknowledgementRequired, isTrue);
    expect(asked.question!.presentationRef, isNull);
    expect(again.question!.acknowledgementRequired, isFalse);
    expect(
      again.question!.presentationRef,
      proEnvelope(
        'acknowledged_pending',
      )['data']['question']['presentation_ref'],
    );
    for (final p in [asked, again]) {
      expect(p.question!.anchor, {
        'kind': 'diploma',
        'attempt_id': proFixture['context']['attempt_id'],
      });
      expect(p.actions.map((a) => a.kind), ['answer_yes', 'answer_no']);
    }
  });
  test('after a No, not even a later diploma asks again', () {
    for (final key in ['declined', 'declined_later_diploma']) {
      final p = ProMemberProjection.fromResponse(proEnvelope(key));
      expect(p.question, isNull);
      expect(p.actions.single.kind, 'answer_yes');
    }
    expect(
      proEnvelope('chosen')['data']['application_ref'],
      proEnvelope('chosen_again')['data']['application_ref'],
    );
  });
  test('neither a Yes nor an application brings an account step', () {
    for (final key in ['chosen', 'chosen_again', 'applied']) {
      expect(
        ProMemberProjection.fromResponse(proEnvelope(key)).account,
        isNull,
      );
    }
    final active = ProMemberProjection.fromResponse(proEnvelope('active'));
    expect(active.account!.status, 'not_started');
    final request = active.account!.actions.single;
    expect(request.kind, 'prepare_teacher_account');
    expect(request.target.context, 'diploma_view');
    expect(
      request.target.contextRef,
      proFixture['context']['course_family_id'],
    );
  });
  test('closed shapes reject unknown status, private fields and actions', () {
    for (final mutate in <void Function(Map<String, dynamic>)>[
      (e) => e['data']['status'] = 'paid',
      (e) => e['data']['email'] = 'private',
      (e) => e['data']['actions'][0]['kind'] = 'activate',
      (e) => e['data']['actions'][0]['target']['membership_tier'] = 'pro',
      (e) => e['data']['presentation']['body'] = '{status}',
    ]) {
      final raw = proEnvelope('chosen');
      mutate(raw);
      expect(() => ProMemberProjection.fromResponse(raw), throwsStateError);
    }
  });
  test('every answer and application belongs to the diploma view', () {
    for (final source in ['final_exam_result', 'requirements_view', null]) {
      for (final kind in ['answer_no', 'submit_application']) {
        final raw = proEnvelope('chosen');
        (raw['data']['actions'] as List).singleWhere(
          (a) => a['kind'] == kind,
        )['target']['source'] = source;
        expect(
          () => ProMemberProjection.fromResponse(raw),
          throwsStateError,
          reason: '$kind $source',
        );
      }
    }
  });
  test('the question hangs on the own diploma and nothing else', () {
    final attempt = proFixture['context']['attempt_id'];
    for (final anchor in [
      {'kind': 'final_exam_result', 'attempt_id': attempt},
      {
        'kind': 'historical_diploma',
        'attempt_id': attempt,
        'first_activation_ref': 'first-lighting',
      },
      {
        'kind': 'diploma',
        'attempt_id': attempt,
        'first_activation_ref': 'first-lighting',
      },
      {'kind': 'diploma'},
      {'attempt_id': attempt},
    ]) {
      final raw = proEnvelope('question_lit');
      raw['data']['question']['anchor'] = anchor;
      expect(
        () => ProMemberProjection.fromResponse(raw),
        throwsStateError,
        reason: '$anchor',
      );
    }
  });
  test(
    'bad independent Connect segment preserves Pro and reports local failure',
    () {
      final raw = proEnvelope('active');
      raw['data']['account']['provider_account_id'] = 'private';
      final p = ProMemberProjection.fromResponse(raw);
      expect(p.status, 'active');
      expect(p.accountInvalid, isTrue);
      expect(p.account, isNull);
    },
  );
  test(
    'terms bind version and digest; unchecked acceptance remains backend owned',
    () {
      final p = ProMemberProjection.fromResponse(proEnvelope('chosen'));
      final terms = ProMemberTerms.fromResponse(proEnvelope('terms'));
      expect(
        terms.binds(
          p.actions.singleWhere((a) => a.kind == 'submit_application'),
        ),
        isTrue,
      );
      final invalid = proEnvelope('chosen');
      invalid['data']['actions'].last['acceptance']['default_checked'] = true;
      expect(() => ProMemberProjection.fromResponse(invalid), throwsStateError);
    },
  );
  test(
    'the read asks under the selected diploma, on the web, past the browser\'s copy',
    () async {
      final h = MemberHarness((_) => (proEnvelope('declined'), 200));
      await ProMemberRepository(h.dio).projection('selected');
      expect(h.requests.single.method, 'GET');
      expect(h.requests.single.path, '/pro/me');
      expect(h.requests.single.queryParameters, {
        'context': 'diploma_view',
        'course_family_id': 'selected',
        'surface': 'web',
      });
      expect(h.requests.single.headers['Cache-Control'], 'no-cache, no-store');
    },
  );
  test(
    '410 is absence and canonical 401/403 are never unknown writes',
    () async {
      final p = ProMemberProjection.fromResponse(proEnvelope('chosen'));
      for (final status in [410, 401, 403]) {
        final repo = ProMemberRepository(
          MemberHarness((_) => ({'detail': 'entry'}, status)).dio,
        );
        await expectLater(
          repo.answer(p.actions.first),
          throwsA(status == 410 ? isA<ProSurfaceDark>() : isA<DioException>()),
        );
      }
    },
  );
  test(
    'unknown write retains original ID; command read uses that ID without repost',
    () async {
      final fixture = proEnvelope('acknowledged_command');
      final id = fixture['data']['command_id'] as String;
      final h = MemberHarness(
        (r) => r.method == 'POST' ? (null, 0) : (fixture, 200),
      );
      final repo = ProMemberRepository(h.dio);
      final q = ProMemberProjection.fromResponse(
        proEnvelope('question_pending'),
      ).question!;
      await expectLater(
        repo.acknowledge(q, commandId: id),
        throwsA(
          isA<ProUnknownOutcome>().having((e) => e.commandId, 'command id', id),
        ),
      );
      expect(h.requests.single.data, {
        'command_id': id,
        'source': 'diploma_view',
        'anchor': q.anchor,
      });
      final recorded = await repo.command(id);
      expect(
        recorded.question!.presentationRef,
        proEnvelope(
          'acknowledged_pending',
        )['data']['question']['presentation_ref'],
      );
      expect(h.requests.map((r) => r.method), ['POST', 'GET']);
      expect(h.requests.last.path, '/pro/commands/$id');
    },
  );
  test(
    'submission transport binds the read document version and exact action source',
    () async {
      final p = ProMemberProjection.fromResponse(proEnvelope('chosen'));
      final action = p.actions.singleWhere(
        (a) => a.kind == 'submit_application',
      );
      final terms = ProMemberTerms.fromResponse(proEnvelope('terms'));
      final h = MemberHarness((_) => (proEnvelope('applied'), 200));
      final result = await ProMemberRepository(
        h.dio,
      ).submit(action, terms, commandId: 'synthetic-command');
      expect(result.status, 'applied');
      expect(
        h.requests.single.path,
        '/pro/applications/${p.applicationRef}/submissions',
      );
      expect(h.requests.single.data, {
        'command_id': 'synthetic-command',
        'source': 'diploma_view',
        'terms_version_ref': terms.version,
        'document_sha256': terms.digest,
        'terms_accepted': true,
      });
      final changed = proEnvelope('terms');
      changed['data']['document_sha256'] = '0' * 64;
      await expectLater(
        ProMemberRepository(
          h.dio,
        ).submit(action, ProMemberTerms.fromResponse(changed)),
        throwsStateError,
      );
      expect(h.requests, hasLength(1));
    },
  );
  test('an answer carries its own source and the shown question', () async {
    final p = ProMemberProjection.fromResponse(
      proEnvelope('question_shown_lit'),
    );
    final h = MemberHarness((_) => (proEnvelope('declined'), 200));
    final repo = ProMemberRepository(h.dio);
    for (final action in p.actions) {
      await repo.answer(
        action,
        presentationRef: p.question!.presentationRef,
        commandId: action.kind,
      );
    }
    expect(h.requests.map((r) => r.path).toSet(), {'/pro/answers'});
    expect(h.requests.map((r) => r.data), [
      for (final (kind, answer) in [('answer_yes', 'yes'), ('answer_no', 'no')])
        {
          'command_id': kind,
          'answer': answer,
          'source': 'diploma_view',
          'presentation_ref': p.question!.presentationRef,
        },
    ]);
  });
  test(
    'a question or an answer from another place never reaches this host',
    () async {
      for (final mutate in <void Function(Map<String, dynamic>)>[
        (e) => e['data']['question']['anchor'] = {
          'kind': 'final_exam_result',
          'attempt_id': proFixture['context']['attempt_id'],
        },
        (e) =>
            e['data']['actions'][0]['target']['source'] = 'requirements_view',
      ]) {
        final raw = proEnvelope('question_lit');
        mutate(raw);
        final h = MemberHarness((_) => (raw, 200));
        await expectLater(
          ProMemberRepository(
            h.dio,
          ).projection(proFixture['context']['course_family_id']),
          throwsStateError,
        );
      }
    },
  );
}
