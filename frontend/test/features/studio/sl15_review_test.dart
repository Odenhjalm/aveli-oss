import 'dart:convert';
import 'dart:io';
import 'package:aveli/features/studio/data/studio_assessment_models.dart';
import 'package:aveli/features/studio/presentation/studio_draft_bank_review.dart';
import 'package:aveli/features/assessments/operator/operator_assessments_page.dart';
import 'dart:async';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/errors/app_failure.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/assessments/data/assessment_review_models.dart';
import 'package:aveli/features/assessments/operator/operator_assessment_models.dart';
import 'package:aveli/features/assessments/operator/operator_assessment_repository.dart';
import 'package:aveli/features/studio/application/studio_assessment_providers.dart';
import 'package:aveli/features/studio/data/studio_assessments_repository.dart';
import 'package:aveli/features/studio/presentation/studio_assessment_review_panel.dart';
import '../assessments/operator/operator_fixtures.dart';

Map<String, Object?> _review({String? state, String? action}) => {
  'submission_id': state == null ? null : 'submission',
  'state': state,
  'review_revision': 'a' * 64,
  'editable':
      state == null ||
      const ['withdrawn', 'returned', 'invalidated'].contains(state),
  'actions': [action ?? (state == null ? 'request' : 'withdraw')],
  'presentation': {
    'status': state == null
        ? 'Underlag klart.'
        : 'Version 2 väntar på granskning.',
    'confirm_body': 'Version 2 skickas till Owner och låses för redigering.',
    'withdraw_body':
        'Version 2 öppnas för redigering. Tidigare godkännande upphör.',
  },
};

const _texts = {
  'assessment.studio.review_request.confirm.title':
      'Skicka provversionen till granskning?',
  'assessment.studio.review_request.withdraw.title':
      'Ta tillbaka provversionen?',
  'assessment.studio.review_request.send': 'Skicka till granskning',
  'assessment.studio.review_request.confirm.send': 'Ja, skicka till granskning',
  'assessment.studio.review_request.confirm.keep': 'Fortsätt redigera',
  'assessment.studio.review_request.withdraw': 'Ta tillbaka för redigering',
  'assessment.studio.review_request.withdraw.confirm': 'Ja, ta tillbaka',
  'assessment.studio.review_request.withdraw.keep': 'Behåll för granskning',
  'assessment.studio.review_request.reason': 'Granskarens kommentar',
  'assessment.studio.save_failed': 'Ändringen kunde inte bekräftas.',
  'assessment.studio.refresh': 'Hämta senaste läget',
};
SurfaceTextBundle _bundle() => SurfaceTextBundle.parse(
  [
    {
      'bundle_id': 'assessment.studio.v1',
      'locale': 'sv-SE',
      'version': '1',
      'hash': 'fixture',
      'texts': _texts,
    },
  ],
  bundleIds: const {'assessment.studio.v1'},
);

class _Client implements ApiClient {
  _Client(this.raw);
  @override
  final Dio raw;
  @override
  dynamic noSuchMethod(Invocation invocation) => throw UnimplementedError();
}

({Dio dio, List<RequestOptions> sent}) _wire({Object? payload}) {
  final dio = Dio(BaseOptions(baseUrl: 'https://example.test'));
  final sent = <RequestOptions>[];
  dio.interceptors.add(
    InterceptorsWrapper(
      onRequest: (request, handler) {
        sent.add(request);
        handler.resolve(
          Response(
            requestOptions: request,
            statusCode: 200,
            data:
                payload ??
                {
                  'review': _review(state: 'requested'),
                  'presentation': {'status': 'Registrerat.'},
                  'version': {
                    'id': 'v',
                    'assessment_id': 'assessment',
                    'version': 2,
                    'status': 'published',
                    'created_at': '2026-10-01T12:00:00Z',
                  },
                },
          ),
        );
      },
    ),
  );
  addTearDown(() => dio.close(force: true));
  return (dio: dio, sent: sent);
}

class _Repository implements StudioAssessmentsRepository {
  final requests = <Map<String, Object?>>[];
  Object? error;
  Completer<AssessmentReviewState>? pending;
  @override
  Future<AssessmentReviewState> requestReview(
    String assessmentId, {
    required AssessmentReviewState review,
    required String commandId,
  }) async {
    requests.add(review.command(commandId));
    if (error != null) throw error!;
    return pending == null
        ? AssessmentReviewState.fromResponse(_review(state: 'requested'))
        : pending!.future;
  }

  @override
  Future<AssessmentReviewState> withdrawReview(
    String assessmentId, {
    required AssessmentReviewState review,
    required String commandId,
  }) async {
    requests.add({
      'submission_id': review.submissionId,
      ...review.command(commandId),
    });
    return AssessmentReviewState.fromResponse(
      _review(state: 'withdrawn', action: 'request'),
    );
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => throw UnimplementedError();
}

Widget _panel(
  _Repository repo, {
  AssessmentReviewState? review,
  VoidCallback? onRefresh,
  ValueChanged<bool>? onBusy,
}) => ProviderScope(
  overrides: [studioAssessmentsRepositoryProvider.overrideWithValue(repo)],
  child: MaterialApp(
    home: Scaffold(
      body: StudioAssessmentReviewPanel(
        assessmentId: 'assessment',
        review: review ?? AssessmentReviewState.fromResponse(_review()),
        text: _bundle(),
        onRefresh: onRefresh ?? () {},
        onBusy: onBusy ?? (_) {},
      ),
    ),
  ),
);

void main() {
  for (final entry in [
    (state: 'invalidated', reason: 'source_changed', visible: false),
    (
      state: 'returned',
      reason: 'Kontrollera det ändrade kursinnehållet.',
      visible: true,
    ),
    (state: 'returned', reason: 'comparison_changed', visible: true),
  ]) {
    testWidgets(
      'Studio ${entry.state} distinguishes comment ${entry.reason}',
      (tester) async {
        const status = 'Kanonisk granskningsstatus från servern.';
        final raw = _review(state: entry.state, action: 'request')
          ..['reason'] = entry.reason;
        (raw['presentation'] as Map)['status'] = status;
        final repository = _Repository();
        await tester.pumpWidget(
          _panel(repository, review: AssessmentReviewState.fromResponse(raw)),
        );
        expect(find.text(status), findsOneWidget);
        expect(
          find.text(entry.reason),
          entry.visible ? findsOneWidget : findsNothing,
        );
        expect(
          find.text('Granskarens kommentar'),
          entry.visible ? findsOneWidget : findsNothing,
        );
        expect(
          find.byKey(const ValueKey('review-comparison-recovery')),
          findsNothing,
        );
        expect(
          find.byKey(const ValueKey('review-comparison-changed')),
          findsNothing,
        );
        expect(repository.requests, isEmpty);
        expect(tester.takeException(), isNull);
      },
    );
  }
  for (final withMessage in [false, true]) {
    testWidgets(
      'canonical comparison invalidation has message=$withMessage without raw reason',
      (tester) async {
        const message =
            'Delprovsunderlaget har ändrats. Hämta det senaste läget och granska diplomfrågorna igen.';
        final raw = _review(state: 'invalidated', action: 'request')
          ..['reason'] = 'comparison_changed';
        if (withMessage) {
          (raw['presentation'] as Map)['comparison_changed'] = message;
        }
        final repository = _Repository();
        var refreshes = 0;
        await tester.pumpWidget(
          _panel(
            repository,
            review: AssessmentReviewState.fromResponse(raw),
            onRefresh: () => refreshes++,
          ),
        );
        expect(find.text('comparison_changed'), findsNothing);
        expect(find.text(message), withMessage ? findsOneWidget : findsNothing);
        if (withMessage) {
          expect(
            find.byKey(const ValueKey('review-request-assessment')),
            findsOneWidget,
          );
        } else {
          expect(
            find.byKey(const ValueKey('review-comparison-recovery')),
            findsOneWidget,
          );
          expect(
            find.byKey(const ValueKey('review-request-assessment')),
            findsNothing,
          );
          await tester.tap(
            find.byKey(const ValueKey('assessment-neutral-retry')),
          );
          expect(refreshes, 1);
        }
        expect(repository.requests, isEmpty);
        expect(tester.takeException(), isNull);
      },
    );
  }
  final actual =
      jsonDecode(
            File(
              'test/features/studio/sl15_backend_payloads.json',
            ).readAsStringSync(),
          )
          as Map;
  test(
    'real SL15 PostgreSQL/HTTP payloads parse across both privileged surfaces',
    () {
      final course = StudioCourseAssessmentsPayload.fromResponse(
        actual['studio_course'],
      );
      final bank = StudioDraftBankPayload.fromResponse(actual['studio_draft']);
      final operator = OperatorReview.fromResponse(actual['operator_review']);
      final inventory = OperatorInventory.fromResponse(
        actual['operator_inventory'],
      );
      expect(course.familyAssessment!.review!.revision, bank.review!.revision);
      expect(operator.review!.submissionId, bank.review!.submissionId);
      expect(operator.review!.state, 'requested');
      expect(operator.requiredCount, (operator.questions.length / 5).ceil());
      expect(bank.review!.editable, isFalse);
      expect(operator.notices.single.eventType, 'requested');
      expect(operator.notices.single.target, contains(operator.assessmentId));
      expect(inventory.notices.single.eventId, operator.notices.single.eventId);
      expect(inventory.notices.single.target, operator.notices.single.target);
      expect(
        inventory.notices.single.presentation.text('message'),
        operator.notices.single.presentation.text('message'),
      );
    },
  );
  test(
    'real backend inventory and mutation acknowledgements cross repository parsers',
    () async {
      final rawReview = actual['operator_review'] as Map;
      final review = OperatorReview.fromResponse(rawReview);
      final read = review.questions
          .take(review.requiredCount)
          .map((q) => q.id)
          .toSet();
      final inventoryWire = _wire(payload: actual['operator_inventory']);
      final inventory = await OperatorAssessmentRepository(
        _Client(inventoryWire.dio),
      ).inventory();
      expect(inventory.notices.single.eventType, 'requested');
      expect(inventory.notices.single.target, contains(review.assessmentId));

      final approvedWire = _wire(payload: actual['approved']);
      final approved = await OperatorAssessmentRepository(
        _Client(approvedWire.dio),
      ).approve(review, read);
      expect(approved, (actual['approved'] as Map)['presentation']['status']);
      expect(approvedWire.sent, hasLength(1));
      final returnedWire = _wire(payload: actual['returned']);
      final returned = await OperatorAssessmentRepository(
        _Client(returnedWire.dio),
      ).returnReview(review, 'Granska igen');
      expect(returned, (actual['returned'] as Map)['presentation']['status']);
      expect(returnedWire.sent, hasLength(1));

      final requestWire = _wire(payload: actual['requested']);
      final requested =
          await StudioAssessmentsRepository(
            client: _Client(requestWire.dio),
          ).requestReview(
            review.assessmentId,
            review: review.review!,
            commandId: 'c0ffd6f8-672f-551c-a4d4-4e1ab57a32b3',
          );
      expect(requested.state, 'requested');
      expect(requested.submissionId, review.review!.submissionId);

      final readyToPublish = StudioDraftBankPayload.fromResponse(
        actual['studio_before_publish'],
      );
      expect(readyToPublish.review!.allows('publish'), isTrue);
      final publishedWire = _wire(payload: actual['published']);
      final published =
          await StudioAssessmentsRepository(
            client: _Client(publishedWire.dio),
          ).publishAssessment(
            review.assessmentId,
            review: readyToPublish.review,
            commandId: '408de7fc-877e-5fe2-8cb8-abe923865249',
          );
      expect(published.isPublished, isTrue);
      expect(published.isOperatorApproved, isTrue);
      expect(published.assessmentId, review.assessmentId);
      expect(publishedWire.sent.single.data, {
        'command_id': '408de7fc-877e-5fe2-8cb8-abe923865249',
        'submission_id': readyToPublish.review!.submissionId,
        'expected_review_revision': readyToPublish.review!.revision,
      });
      expect(
        published.presentation.text('status'),
        (actual['published'] as Map)['presentation']['status'],
      );
      final replayWire = _wire(payload: actual['published_replay']);
      final replay =
          await StudioAssessmentsRepository(
            client: _Client(replayWire.dio),
          ).publishAssessment(
            review.assessmentId,
            review: readyToPublish.review,
            commandId: '408de7fc-877e-5fe2-8cb8-abe923865249',
          );
      expect(replay.id, published.id);
      expect(
        replay.presentation.text('status'),
        published.presentation.text('status'),
      );
      expect(replayWire.sent.single.data, publishedWire.sent.single.data);
    },
  );
  test(
    'approve, return and publish reject an acknowledgement without status',
    () async {
      final review = OperatorReview.fromResponse(actual['operator_review']);
      for (final action in ['approved', 'returned']) {
        final raw = Map<String, Object?>.from(actual[action] as Map)
          ..remove('presentation');
        final wire = _wire(payload: raw);
        final repo = OperatorAssessmentRepository(_Client(wire.dio));
        await expectLater(
          action == 'approved'
              ? repo.approve(
                  review,
                  review.questions
                      .take(review.requiredCount)
                      .map((q) => q.id)
                      .toSet(),
                )
              : repo.returnReview(review, 'Granska igen'),
          throwsStateError,
        );
        expect(wire.sent, hasLength(1));
      }
      final raw = Map<String, Object?>.from(actual['published'] as Map)
        ..remove('presentation');
      final wire = _wire(payload: raw);
      await expectLater(
        StudioAssessmentsRepository(
          client: _Client(wire.dio),
        ).publishAssessment(
          review.assessmentId,
          review: StudioDraftBankPayload.fromResponse(
            actual['studio_before_publish'],
          ).review,
          commandId: 'f1a3f04c-fd8d-56d6-9762-dbf2cacd69ac',
        ),
        throwsA(
          isA<AppFailure>().having(
            (failure) => failure.original,
            'protocol failure',
            isA<StateError>(),
          ),
        ),
      );
      expect(wire.sent, hasLength(1));
    },
  );
  testWidgets(
    'requested bank with current checklist disables writes and exposes withdrawal',
    (tester) async {
      final draft = Map<String, Object?>.from(actual['studio_draft'] as Map);
      draft['text_bundles'] = [
        for (final raw in draft['text_bundles']! as List)
          if ((raw as Map)['bundle_id'] == 'assessment.studio.v1')
            {
              ...Map<String, Object?>.from(raw),
              'hash': 'sl17-test-catalog',
              'texts': {
                ...Map<String, Object?>.from(raw['texts'] as Map),
                'assessment.studio.checklist.answer_key':
                    'Facit stämmer med frågetypen och källan',
              },
            }
          else
            raw,
      ];
      final bank = StudioDraftBankPayload.fromResponse(draft);
      final repo = _Repository();
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
            studioAssessmentsRepositoryProvider.overrideWithValue(repo),
          ],
          child: MaterialApp(
            home: Scaffold(
              body: SingleChildScrollView(
                child: Column(
                  children: [
                    StudioAssessmentReviewPanel(
                      assessmentId: bank.assessmentId,
                      review: bank.review!,
                      text: bank.text,
                      onRefresh: () {},
                      onBusy: (_) {},
                    ),
                    StudioDraftBankReview(
                      assessmentId: bank.assessmentId,
                      isFamily: true,
                      bank: bank,
                      text: bank.text,
                      busy: false,
                      onChanged: () {},
                      onWriteState: (_) {},
                    ),
                  ],
                ),
              ),
            ),
          ),
        ),
      );
      expect(
        find.byKey(ValueKey('review-withdraw-${bank.assessmentId}')),
        findsOneWidget,
      );
      expect(
        tester
            .widget<OutlinedButton>(
              find.byKey(ValueKey('assessment-add-${bank.assessmentId}')),
            )
            .onPressed,
        isNull,
      );
      for (final question in bank.questions) {
        for (final action in ['approve', 'edit', 'regenerate', 'reject']) {
          expect(
            tester
                .widget<TextButton>(
                  find.byKey(ValueKey('assessment-$action-${question.id}')),
                )
                .onPressed,
            isNull,
          );
        }
      }
      expect(repo.requests, isEmpty);
    },
  );
  testWidgets(
    'real backend operator payload renders notice and exactly the required reading scope',
    (tester) async {
      final review = OperatorReview.fromResponse(actual['operator_review']);
      await tester.pumpWidget(
        ProviderScope(
          child: MaterialApp(
            home: Scaffold(
              body: SingleChildScrollView(
                child: OperatorReviewPanel(
                  review: review,
                  onRefresh: () {},
                  onApproved: () {},
                  onApproveTitle: (_) {},
                ),
              ),
            ),
          ),
        ),
      );
      expect(
        find.text(review.notices.single.presentation.text('message')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey('operator-return-version')),
        findsOneWidget,
      );
      final approve = find.byKey(const ValueKey('operator-approve-version'));
      for (final question in review.questions.take(review.requiredCount - 1)) {
        final check = find.byKey(ValueKey('read-${question.id}'));
        await tester.ensureVisible(check);
        await tester.tap(check);
        await tester.pump();
      }
      expect(tester.widget<FilledButton>(approve).onPressed, isNull);
      final last = find.byKey(
        ValueKey('read-${review.questions[review.requiredCount - 1].id}'),
      );
      await tester.ensureVisible(last);
      await tester.tap(last);
      await tester.pump();
      expect(tester.widget<FilledButton>(approve).onPressed, isNotNull);
    },
  );
  test('review does not accept raw snapshots or private keys recursively', () {
    for (final key in [
      'snapshot',
      'correct',
      'correct_options',
      'answer_keys',
      'keys',
      'answers',
    ]) {
      final raw = _review()
        ..['hidden'] = {
          key: [0],
        };
      expect(() => AssessmentReviewState.fromResponse(raw), throwsStateError);
      final operator = operatorTestReview()
        ..['hidden'] = {
          key: [0],
        };
      expect(() => OperatorReview.fromResponse(operator), throwsStateError);
    }
  });
  test('review identity is strict and editable is not a seventh state', () {
    for (final change in [
      {'state': 'editable'},
      {'review_revision': 'short'},
      {
        'actions': ['edit'],
      },
      {'editable': 'true'},
      {'state': 'requested', 'submission_id': null},
    ]) {
      expect(
        () => AssessmentReviewState.fromResponse({..._review(), ...change}),
        throwsStateError,
      );
    }
  });
  test('historical notice has only internal allowed navigation targets', () {
    for (final target in [
      'https://evil.test',
      '//evil.test/admin/assessments',
      '/admin/users',
    ]) {
      expect(
        () => AssessmentReviewNotice.fromResponse({
          'event_id': 'event',
          'submission_id': 'submission',
          'event_type': 'requested',
          'target': target,
          'presentation': {'message': 'Händelse registrerad.'},
        }),
        throwsStateError,
      );
    }
  });
  test(
    'studio request and withdrawal send exact revision and caller command identity',
    () async {
      final wire = _wire();
      final observed = StudioAssessmentsRepository(client: _Client(wire.dio));
      await observed.requestReview(
        'assessment',
        review: AssessmentReviewState.fromResponse(_review()),
        commandId: 'command',
      );
      await observed.withdrawReview(
        'assessment',
        review: AssessmentReviewState.fromResponse(_review(state: 'requested')),
        commandId: 'withdraw',
      );
      expect(wire.sent.map((r) => r.path), [
        '/studio/assessments/assessment/draft/review-submissions',
        '/studio/assessments/assessment/review-submissions/submission/withdraw',
      ]);
      expect(wire.sent.first.data, {
        'command_id': 'command',
        'expected_review_revision': 'a' * 64,
      });
      expect(wire.sent.last.data, {
        'command_id': 'withdraw',
        'expected_review_revision': 'a' * 64,
      });
    },
  );
  test(
    'operator approve and return bind the same submission but distinct commands',
    () async {
      final wire = _wire();
      final observed = OperatorAssessmentRepository(_Client(wire.dio));
      final review = OperatorReview.fromResponse(operatorTestReview());
      await observed.approve(review, {'q-0', 'q-1'});
      await observed.returnReview(review, 'Kontrollera källan.');
      final approve = wire.sent.first.data as Map,
          returned = wire.sent.last.data as Map;
      expect(approve.keys.toSet(), {
        'command_id',
        'submission_id',
        'review_revision',
        'reviewed_question_ids',
      });
      expect(approve['submission_id'], 'submission');
      expect(returned.keys.toSet(), {
        'command_id',
        'expected_review_revision',
        'reason',
      });
      expect(returned['reason'], 'Kontrollera källan.');
      expect(approve['command_id'], isNot(returned['command_id']));
    },
  );
  testWidgets('send asks confirmation and cancellation does not mutate', (
    tester,
  ) async {
    final repo = _Repository();
    await tester.pumpWidget(_panel(repo));
    await tester.tap(find.byKey(const ValueKey('review-request-assessment')));
    await tester.pumpAndSettle();
    expect(
      find.text('Version 2 skickas till Owner och låses för redigering.'),
      findsOneWidget,
    );
    await tester.tap(
      find.byKey(const ValueKey('review-request-confirm-cancel')),
    );
    await tester.pumpAndSettle();
    expect(repo.requests, isEmpty);
  });
  testWidgets(
    'confirmed send blocks duplicate clicks and waits for canonical read',
    (tester) async {
      final repo = _Repository()..pending = Completer();
      final busy = <bool>[];
      var refreshes = 0;
      await tester.pumpWidget(
        _panel(repo, onRefresh: () => refreshes++, onBusy: busy.add),
      );
      await tester.tap(find.byKey(const ValueKey('review-request-assessment')));
      await tester.pumpAndSettle();
      await tester.tap(
        find.byKey(const ValueKey('review-request-confirm-accept')),
      );
      await tester.pumpAndSettle();
      expect(repo.requests, hasLength(1));
      expect(
        tester
            .widget<FilledButton>(
              find.byKey(const ValueKey('review-request-assessment')),
            )
            .onPressed,
        isNull,
      );
      repo.pending!.complete(
        AssessmentReviewState.fromResponse(_review(state: 'requested')),
      );
      await tester.pumpAndSettle();
      expect(refreshes, 1);
      expect(busy, [true, false]);
      expect(
        tester
            .widget<FilledButton>(
              find.byKey(const ValueKey('review-request-assessment')),
            )
            .onPressed,
        isNull,
      );
    },
  );
  testWidgets(
    'lost mutation response triggers read and cannot issue a new command blindly',
    (tester) async {
      final repo = _Repository()..error = TimeoutException('lost response');
      var refreshes = 0;
      await tester.pumpWidget(_panel(repo, onRefresh: () => refreshes++));
      await tester.tap(find.byKey(const ValueKey('review-request-assessment')));
      await tester.pumpAndSettle();
      await tester.tap(
        find.byKey(const ValueKey('review-request-confirm-accept')),
      );
      await tester.pumpAndSettle();
      expect(repo.requests, hasLength(1));
      expect(refreshes, 1);
      expect(find.text('Ändringen kunde inte bekräftas.'), findsOneWidget);
      expect(
        tester
            .widget<FilledButton>(
              find.byKey(const ValueKey('review-request-assessment')),
            )
            .onPressed,
        isNull,
      );
    },
  );
  testWidgets(
    'withdraw binds submission and returns to backend editable state',
    (tester) async {
      final repo = _Repository();
      var refreshes = 0;
      await tester.pumpWidget(
        _panel(
          repo,
          review: AssessmentReviewState.fromResponse(
            _review(state: 'approved'),
          ),
          onRefresh: () => refreshes++,
        ),
      );
      expect(
        find.byKey(const ValueKey('review-request-assessment')),
        findsNothing,
      );
      await tester.tap(
        find.byKey(const ValueKey('review-withdraw-assessment')),
      );
      await tester.pumpAndSettle();
      await tester.tap(
        find.byKey(const ValueKey('review-withdraw-confirm-accept')),
      );
      await tester.pumpAndSettle();
      expect(repo.requests.single['submission_id'], 'submission');
      expect(refreshes, 1);
      await tester.pumpWidget(
        _panel(
          repo,
          review: AssessmentReviewState.fromResponse(
            _review(state: 'withdrawn', action: 'request'),
          ),
        ),
      );
      expect(
        tester
            .widget<FilledButton>(
              find.byKey(const ValueKey('review-request-assessment')),
            )
            .onPressed,
        isNotNull,
      );
    },
  );
}
