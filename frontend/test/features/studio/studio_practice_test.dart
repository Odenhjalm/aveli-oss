import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart'
    show SurfaceTextBundle;
import 'package:aveli/features/practice/application/staff_practice_report_provider.dart';
import 'package:aveli/features/practice/data/practice_read_support.dart';
import 'package:aveli/features/studio/application/studio_practice_provider.dart';
import 'package:aveli/features/studio/data/studio_practice.dart';
import 'package:aveli/features/studio/data/studio_assessment_models.dart'
    show StudioCourseAssessmentsPayload;
import 'package:aveli/features/studio/presentation/studio_practice_panel.dart';

Map<String, dynamic> fixture(String key) => Map<String, dynamic>.from(
  (jsonDecode(File('test/fixtures/dpp_m07_practice.json').readAsStringSync())
          as Map)[key]
      as Map,
);
final text = SurfaceTextBundle.parseRequired(
  fixture('list')['text_bundles'],
  bundleIds: {'practice.studio.v1'},
);

class Harness {
  Harness(this.reply) {
    dio.interceptors.add(
      InterceptorsWrapper(
        onRequest: (request, handler) async {
          requests.add(request);
          late final (Object?, int) replyValue;
          try {
            replyValue = await reply(request);
          } on DioException catch (error) {
            handler.reject(error);
            return;
          }
          final (body, status) = replyValue;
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
        },
      ),
    );
  }
  final FutureOr<(Object?, int)> Function(RequestOptions) reply;
  final Dio dio = Dio(BaseOptions(baseUrl: 'https://synthetic.invalid'));
  final requests = <RequestOptions>[];
}

Future<void> mount(
  WidgetTester tester,
  Harness h, {
  String family = 'family-a',
  int generation = 1,
  bool posture = true,
  bool authenticated = true,
  bool settle = true,
}) async {
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        authSessionScopeProvider.overrideWithValue(
          authenticated
              ? AuthSessionScope.authenticated(
                  userId: 'teacher',
                  generation: generation,
                )
              : const AuthSessionScope.anonymous(),
        ),
        studioPracticeReadPostureProvider.overrideWithValue(posture),
        studioPracticeRepositoryProvider.overrideWithValue(
          StudioPracticeRepository(client: h.dio),
        ),
      ],
      child: MaterialApp(
        home: Scaffold(
          body: SingleChildScrollView(
            child: StudioPracticePanel(familyId: family, bootstrapText: text),
          ),
        ),
      ),
    ),
  );
  if (settle) {
    await tester.pumpAndSettle();
  } else {
    await tester.pump();
  }
}

void main() {
  test(
    'Studio window read keeps the practice bundle beside the assessment bundle',
    () {
      Map<String, Object?> bundle(String id, Map<String, String> texts) => {
        'bundle_id': id,
        'locale': 'sv-SE',
        'version': '1',
        'hash': 'h-$id',
        'texts': texts,
      };
      final payload = StudioCourseAssessmentsPayload.fromResponse(
        <String, Object?>{
          'course_id': 'c-1',
          'presentation': {'bank_status': 'Serverns bankstatus'},
          'lesson_options': <Object?>[],
          'course_family_id': 'f-1',
          'assessments': <Object?>[],
          'family_assessment': null,
          'credential_definition': null,
          'text_bundles': [
            bundle('assessment.studio.v1', {
              'assessment.studio.section.title': 'Prov',
            }),
            bundle('practice.studio.v1', {
              'practice.teacher.title': 'Elevernas praktik',
              'practice.bootstrap.studio.retry': 'Försök igen',
            }),
            bundle('practice.member.v1', {'practice.member.only': 'nej'}),
          ],
        },
      );
      expect(payload.text.has('practice.teacher.title'), isTrue);
      expect(
        payload.text.text('practice.bootstrap.studio.retry'),
        'Försök igen',
      );
      expect(payload.text.has('assessment.studio.section.title'), isTrue);
      expect(payload.text.has('practice.member.only'), isFalse);
    },
  );
  test(
    'Only exact family and booking action is admitted; no issuance action',
    () {
      for (final change in ['family', 'booking', 'kind']) {
        final data = fixture('list');
        final action = data['data']['items'][0]['actions'][0] as Map;
        if (change == 'family') {
          action['target']['course_family_id'] = 'foreign';
        }
        if (change == 'booking') action['target']['booking_ref'] = 'foreign';
        if (change == 'kind') action['kind'] = 'issue_diploma';
        expect(() => StudioPracticeRead(data, 'family-a'), throwsStateError);
      }
    },
  );
  test(
    'Report must match booking and qualification round and have no actions',
    () {
      for (final field in [
        'booking_ref',
        'qualification_round_ref',
        'actions',
      ]) {
        final data = fixture('teacher_report');
        data['data'][field] = field == 'actions'
            ? [
                {'kind': 'save_reflection'},
              ]
            : 'foreign';
        expect(
          () => StudioPracticeReport(
            data,
            booking: 'booking-a',
            round: 'round-a',
          ),
          throwsStateError,
        );
      }
    },
  );
  test(
    'Current HI pin requires storage and readers and filtered fields are not invented',
    () {
      final data = fixture('teacher_report');
      data['data']['presentation'].remove('storage');
      expect(
        () =>
            StudioPracticeReport(data, booking: 'booking-a', round: 'round-a'),
        throwsStateError,
      );
      final empty = fixture('teacher_report');
      empty['data']['fields'] = [];
      empty['data']['fields_restricted'] = true;
      empty['data']['restricted_presentation'] = {
        'body': 'Serverns begränsning',
      };
      final report = StudioPracticeReport(
        empty,
        booking: 'booking-a',
        round: 'round-a',
      );
      expect(report.content.fields, isEmpty);
      expect(report.content.restricted, 'Serverns begränsning');
    },
  );
  test(
    'Repository never reuses a family-bound row in another family',
    () async {
      final h = Harness((_) => (fixture('teacher_report'), 200));
      final row = StudioPracticeRead(fixture('list'), 'family-a').items.single;
      await expectLater(
        StudioPracticeRepository(client: h.dio).report('foreign', row),
        throwsA(isA<PracticeReadFailure>()),
      );
      expect(h.requests, isEmpty);
    },
  );
  testWidgets('Shows server status/counts and opens only read-only report', (
    tester,
  ) async {
    final h = Harness(
      (r) => (
        fixture(r.path.endsWith('/reflection') ? 'teacher_report' : 'list'),
        200,
      ),
    );
    await mount(tester, h);
    expect(find.text('Alex Exempel (testdata)'), findsOneWidget);
    expect(
      find.text(
        'Bekräftelser från olika diplomerade elever i utbildningen: 2 av 3.',
      ),
      findsOneWidget,
    );
    await tester.ensureVisible(
      find.byKey(const ValueKey('practice-open-booking-a')),
    );
    await tester.tap(find.byKey(const ValueKey('practice-open-booking-a')));
    await tester.pumpAndSettle();
    expect(find.textContaining('Syntetiskt övningssvar:'), findsOneWidget);
    expect(find.byType(TextField), findsNothing);
    expect(find.text('Spara praktikrapporten'), findsNothing);
    expect(
      h.requests.every(
        (r) => r.method == 'GET' && r.headers['Cache-Control'] == 'no-store',
      ),
      isTrue,
    );
  });
  testWidgets(
    'Foreign teacher denial does not display learner metadata or old body',
    (tester) async {
      var deny = false;
      final h = Harness(
        (r) => deny
            ? (
                {
                  'detail': {
                    'code': 'practice_not_found',
                    'facts': {},
                    'message': 'Det du söker kunde inte hittas.',
                  },
                },
                404,
              )
            : (
                fixture(
                  r.path.endsWith('/reflection') ? 'teacher_report' : 'list',
                ),
                200,
              ),
      );
      await mount(tester, h);
      deny = true;
      await mount(tester, h, family: 'foreign');
      expect(find.text('Alex Exempel (testdata)'), findsNothing);
      expect(find.text('Det du söker kunde inte hittas.'), findsOneWidget);
    },
  );
  testWidgets(
    'Family change rejects late report reply and clears previous name',
    (tester) async {
      final waiting = Completer<(Object?, int)>();
      final h = Harness((r) {
        if (r.path.endsWith('/reflection')) return waiting.future;
        if (r.path.contains('/family-b/')) {
          final d = fixture('list');
          d['data']['items'] = [];
          return (d, 200);
        }
        return (fixture('list'), 200);
      });
      await mount(tester, h);
      await tester.ensureVisible(
        find.byKey(const ValueKey('practice-open-booking-a')),
      );
      await tester.tap(find.byKey(const ValueKey('practice-open-booking-a')));
      await tester.pump();
      await mount(tester, h, family: 'family-b');
      waiting.complete((fixture('teacher_report'), 200));
      await tester.pumpAndSettle();
      expect(find.textContaining('Syntetiskt övningssvar:'), findsNothing);
      expect(find.text('Alex Exempel (testdata)'), findsNothing);
    },
  );
  testWidgets(
    'Logout and posture denial immediately clear report and stop reads',
    (tester) async {
      final h = Harness(
        (r) => (
          fixture(r.path.endsWith('/reflection') ? 'teacher_report' : 'list'),
          200,
        ),
      );
      await mount(tester, h);
      await tester.ensureVisible(
        find.byKey(const ValueKey('practice-open-booking-a')),
      );
      await tester.tap(find.byKey(const ValueKey('practice-open-booking-a')));
      await tester.pumpAndSettle();
      final calls = h.requests.length;
      await mount(tester, h, authenticated: false);
      expect(find.textContaining('Syntetiskt övningssvar:'), findsNothing);
      expect(h.requests.length, calls);
      await mount(tester, h, posture: false);
      expect(find.text('Alex Exempel (testdata)'), findsNothing);
      expect(h.requests.length, calls);
    },
  );
  testWidgets(
    'Denied refresh clears loaded private report; no fallback from local data',
    (tester) async {
      var deny = false;
      final h = Harness(
        (r) => deny
            ? (
                {
                  'detail': {
                    'code': 'practice_report_read_unavailable',
                    'facts': {},
                    'message': 'Underlaget kunde inte hämtas. Försök igen.',
                  },
                },
                503,
              )
            : (
                fixture(
                  r.path.endsWith('/reflection') ? 'teacher_report' : 'list',
                ),
                200,
              ),
      );
      await mount(tester, h);
      await tester.ensureVisible(
        find.byKey(const ValueKey('practice-open-booking-a')),
      );
      await tester.tap(find.byKey(const ValueKey('practice-open-booking-a')));
      await tester.pumpAndSettle();
      deny = true;
      await tester.ensureVisible(
        find.byKey(const ValueKey('practice-overview-refresh')),
      );
      await tester.tap(find.byKey(const ValueKey('practice-overview-refresh')));
      await tester.pumpAndSettle();
      expect(find.textContaining('Syntetiskt övningssvar:'), findsNothing);
      expect(find.text('Alex Exempel (testdata)'), findsNothing);
    },
  );

  Map<String, dynamic> teacherSet({
    String result = 'failed',
    bool approval = true,
  }) {
    final data = fixture('list');
    final item = data['data']['items'][0] as Map;
    item['qualification']['qualification_progress'] = {
      'qualification_policy_kind': 'teacher_set_recipient_count_v1',
      'approved_recipient_count': 1,
      'required_count': 3,
      'teacher_approved': false,
      'fulfilled': false,
      'progress_presentation': {
        'body': 'Godkända sessioner med olika kvalificerade mottagare: 1 av 3.',
      },
      'presentation': {'body': 'Serverns regeltext'},
    };
    item['session_outcome'] = {
      'result': result,
      'reason_codes': result == 'failed' ? ['not_recommended'] : <String>[],
      'recipient_qualified': true,
      'presentation': {
        'label': result == 'failed' ? 'Underkänd' : 'Godkänd',
        'reasons': result == 'failed'
            ? ['Mottagaren rekommenderar inte eleven.']
            : <String>[],
        'counting': 'Mottagaren är kvalificerad.',
      },
    };
    item['practice_approval'] = approval
        ? {
            'kind': 'approve_practice',
            'target': {
              'course_family_id': 'family-a',
              'qualification_round_ref': 'round-a',
            },
            'presentation': {
              'label': 'Godkänn praktiken',
              'confirm': 'Godkännandet kan inte ångras.',
            },
          }
        : null;
    return data;
  }

  test('Teacher-set progress, a failed session and the approval are read', () {
    final item = StudioPracticeRead(teacherSet(), 'family-a').items.single;
    expect(item.progressTexts, [
      'Serverns regeltext',
      'Godkända sessioner med olika kvalificerade mottagare: 1 av 3.',
    ]);
    expect(item.outcome!.failed, isTrue);
    expect(item.outcome!.reasons, ['Mottagaren rekommenderar inte eleven.']);
    expect(item.approval!.label, 'Godkänn praktiken');
    final plain = StudioPracticeRead(fixture('list'), 'family-a').items.single;
    expect(plain.outcome, isNull);
    expect(plain.approval, isNull);
  });

  test('Outcome and approval refuse unknown results and foreign targets', () {
    final unknown = teacherSet();
    unknown['data']['items'][0]['session_outcome']['result'] = 'passed';
    expect(() => StudioPracticeRead(unknown, 'family-a'), throwsStateError);
    final noted = teacherSet();
    noted['data']['items'][0]['session_outcome']['note'] = 'privat';
    expect(() => StudioPracticeRead(noted, 'family-a'), throwsStateError);
    final reasonless = teacherSet();
    reasonless['data']['items'][0]['session_outcome']['reason_codes'] =
        <String>[];
    expect(() => StudioPracticeRead(reasonless, 'family-a'), throwsStateError);
    for (final key in ['course_family_id', 'qualification_round_ref']) {
      final foreign = teacherSet();
      foreign['data']['items'][0]['practice_approval']['target'][key] = 'x';
      expect(() => StudioPracticeRead(foreign, 'family-a'), throwsStateError);
    }
  });

  testWidgets(
    'The teacher confirms before one approval command is sent and sees the receipt',
    (tester) async {
      var approved = false;
      final h = Harness((request) {
        if (request.method == 'POST') {
          approved = true;
          return (
            {
              'data': {
                'approval_ref': 'approval-a',
                'qualification_round_ref': 'round-a',
                'approved_at': '2026-11-16T10:00:00+00:00',
                'diploma_issued': true,
                'presentation': {
                  'body':
                      'Du har godkänt elevens praktik och diplomet är utfärdat.',
                },
              },
              'text_bundles': fixture('list')['text_bundles'],
            },
            200,
          );
        }
        return (teacherSet(approval: !approved), 200);
      });
      await mount(tester, h);
      expect(find.text('Underkänd'), findsOneWidget);
      expect(
        find.text('Mottagaren rekommenderar inte eleven.'),
        findsOneWidget,
      );
      await tester.tap(find.byKey(const ValueKey('practice-approve-round-a')));
      await tester.pumpAndSettle();
      expect(find.text('Godkännandet kan inte ångras.'), findsOneWidget);
      await tester.tap(find.byKey(const ValueKey('practice-approve-cancel')));
      await tester.pumpAndSettle();
      expect(h.requests.where((r) => r.method == 'POST'), isEmpty);
      await tester.tap(find.byKey(const ValueKey('practice-approve-round-a')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('practice-approve-confirm')));
      await tester.pumpAndSettle();
      final posts = h.requests.where((r) => r.method == 'POST').toList();
      expect(posts, hasLength(1));
      expect(
        posts.single.path,
        '/studio/course-families/family-a/practice/rounds/round-a/approval',
      );
      expect((posts.single.data as Map).keys, ['command_id']);
      expect(
        find.text('Du har godkänt elevens praktik och diplomet är utfärdat.'),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey('practice-approve-round-a')),
        findsNothing,
      );
    },
  );

  testWidgets(
    'A refused approval shows the server reason and keeps the button',
    (tester) async {
      final h = Harness((request) {
        if (request.method == 'POST') {
          return (
            {
              'detail': {
                'code': 'practice_approval_requires_session',
                'facts': <String, Object?>{},
                'message': 'Eleven behöver minst en godkänd session.',
              },
            },
            409,
          );
        }
        return (teacherSet(), 200);
      });
      await mount(tester, h);
      await tester.tap(find.byKey(const ValueKey('practice-approve-round-a')));
      await tester.pumpAndSettle();
      await tester.tap(find.byKey(const ValueKey('practice-approve-confirm')));
      await tester.pumpAndSettle();
      expect(
        find.text('Eleven behöver minst en godkänd session.'),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey('practice-approve-round-a')),
        findsOneWidget,
      );
    },
  );

  Map<String, Object?> approvedReceipt({String round = 'round-a'}) => {
    'data': {
      'approval_ref': 'approval-a',
      'qualification_round_ref': round,
      'approved_at': '2026-11-18T10:00:00+00:00',
      'diploma_issued': true,
      'presentation': {'body': 'Servern bekräftar lärargodkännandet.'},
    },
  };

  Future<void> confirmApproval(WidgetTester tester) async {
    final button = find.byKey(const ValueKey('practice-approve-round-a'));
    await tester.ensureVisible(button);
    await tester.tap(button);
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const ValueKey('practice-approve-confirm')));
    await tester.pump();
  }

  testWidgets(
    'A closed teacher-list projection keeps the overview and offers no approval',
    (tester) async {
      final data = fixture('list');
      final row = data['data']['items'][0] as Map;
      row['qualification'] = {
        'state': 'unavailable',
        'presentation': {
          'body': 'Kvalificeringens underlag kan inte visas just nu.',
        },
      };
      expect(row.containsKey('session_outcome'), isFalse);
      expect(row.containsKey('practice_approval'), isFalse);
      expect(
        (row['qualification'] as Map).containsKey('qualification_progress'),
        isFalse,
      );
      final parsed = StudioPracticeRead(data, 'family-a').items.single;
      expect(parsed.progressTexts, isEmpty);
      expect(parsed.outcome, isNull);
      expect(parsed.approval, isNull);

      final h = Harness((_) => (data, 200));
      await mount(tester, h);
      expect(find.text(row['student_display_name'] as String), findsOneWidget);
      expect(
        find.textContaining(row['recipient_display_name'] as String),
        findsOneWidget,
      );
      expect(find.text(row['schedule_display'] as String), findsOneWidget);
      expect(
        find.text('Kvalificeringens underlag kan inte visas just nu.'),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey('practice-open-booking-a')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey('practice-outcome-booking-a')),
        findsNothing,
      );
      expect(
        find.byKey(const ValueKey('practice-approve-round-a')),
        findsNothing,
      );
      expect(h.requests, hasLength(1));
      expect(h.requests.single.method, 'GET');
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'Optional extended fields can be omitted from compatible teacher-set projections',
    (tester) async {
      final data = teacherSet();
      (data['data']['items'][0] as Map)
        ..remove('session_outcome')
        ..remove('practice_approval');
      final h = Harness((_) => (data, 200));
      await mount(tester, h);
      expect(find.text('Alex Exempel (testdata)'), findsOneWidget);
      expect(
        find.text(
          'Godkända sessioner med olika kvalificerade mottagare: 1 av 3.',
        ),
        findsOneWidget,
      );
      expect(find.text('Underkänd'), findsNothing);
      expect(find.text('Godkänn praktiken'), findsNothing);
      expect(
        find.byKey(const ValueKey('practice-approve-round-a')),
        findsNothing,
      );
      expect(h.requests.where((r) => r.method == 'POST'), isEmpty);
    },
  );

  testWidgets(
    'Double activation opens one confirmation and one pending approval',
    (tester) async {
      final pending = Completer<(Object?, int)>();
      var approved = false;
      final h = Harness((request) {
        if (request.method == 'POST') return pending.future;
        return (teacherSet(approval: !approved), 200);
      });
      await mount(tester, h);
      final approve = tester
          .widget<FilledButton>(
            find.byKey(const ValueKey('practice-approve-round-a')),
          )
          .onPressed!;
      approve();
      approve();
      await tester.pumpAndSettle();
      expect(find.byType(AlertDialog), findsOneWidget);
      expect(h.requests.where((r) => r.method == 'POST'), isEmpty);
      await tester.tap(find.byKey(const ValueKey('practice-approve-confirm')));
      await tester.pumpAndSettle();
      expect(h.requests.where((r) => r.method == 'POST'), hasLength(1));
      expect(
        tester
            .widget<FilledButton>(
              find.byKey(const ValueKey('practice-approve-round-a')),
            )
            .onPressed,
        isNull,
      );
      approved = true;
      pending.complete((approvedReceipt(), 200));
      await tester.pumpAndSettle();
      expect(find.text('Servern bekräftar lärargodkännandet.'), findsOneWidget);
      expect(
        find.byKey(const ValueKey('practice-approve-round-a')),
        findsNothing,
      );
      expect(h.requests.where((r) => r.method == 'GET'), hasLength(2));
    },
  );

  testWidgets('An ambiguous network result retries the same approval command', (
    tester,
  ) async {
    var postCount = 0;
    final h = Harness((request) {
      if (request.method == 'POST') {
        postCount++;
        if (postCount == 1) {
          throw DioException(
            requestOptions: request,
            type: DioExceptionType.receiveTimeout,
          );
        }
        return (approvedReceipt(), 200);
      }
      return (teacherSet(approval: postCount < 2), 200);
    });
    await mount(tester, h);
    await confirmApproval(tester);
    await tester.pumpAndSettle();
    expect(
      find.byKey(const ValueKey('practice-approve-error')),
      findsOneWidget,
    );
    expect(find.byKey(const ValueKey('practice-approve-notice')), findsNothing);
    await confirmApproval(tester);
    await tester.pumpAndSettle();
    final posts = h.requests.where((r) => r.method == 'POST').toList();
    expect(posts, hasLength(2));
    expect(posts.last.data, posts.first.data);
    expect(
      (posts.first.data as Map)['command_id'],
      matches(RegExp(r'^[a-f0-9-]{36}$')),
    );
    expect(find.text('Servern bekräftar lärargodkännandet.'), findsOneWidget);
  });

  testWidgets('A closed approval route leaves confirmation absent', (
    tester,
  ) async {
    final h = Harness(
      (request) => request.method == 'POST'
          ? (
              {
                'detail': {'code': 'practice_extended_access_not_lit'},
              },
              410,
            )
          : (teacherSet(), 200),
    );
    await mount(tester, h);
    await confirmApproval(tester);
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey('practice-approve-notice')), findsNothing);
    expect(
      find.byKey(const ValueKey('practice-approve-error')),
      findsOneWidget,
    );
    expect(h.requests.where((r) => r.method == 'POST'), hasLength(1));
  });

  testWidgets('Changing family while confirming sends no approval', (
    tester,
  ) async {
    final h = Harness((request) {
      if (request.path.contains('family-b')) {
        final data = fixture('list');
        data['data']['items'] = [];
        return (data, 200);
      }
      return (teacherSet(), 200);
    });
    await mount(tester, h);
    await tester.ensureVisible(
      find.byKey(const ValueKey('practice-approve-round-a')),
    );
    await tester.tap(find.byKey(const ValueKey('practice-approve-round-a')));
    await tester.pumpAndSettle();
    await mount(tester, h, family: 'family-b');
    await tester.tap(find.byKey(const ValueKey('practice-approve-confirm')));
    await tester.pumpAndSettle();
    expect(h.requests.where((r) => r.method == 'POST'), isEmpty);
    expect(find.byKey(const ValueKey('practice-approve-notice')), findsNothing);
  });

  for (final change in ['family', 'session', 'posture', 'background']) {
    testWidgets('A late approval result is discarded after $change changes', (
      tester,
    ) async {
      final pending = Completer<(Object?, int)>();
      final h = Harness(
        (request) =>
            request.method == 'POST' ? pending.future : (teacherSet(), 200),
      );
      await mount(tester, h);
      await confirmApproval(tester);
      await tester.pumpAndSettle();
      final before = h.requests.length;
      if (change == 'background') {
        tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
        await tester.pump();
      } else {
        await mount(
          tester,
          h,
          family: change == 'family' ? 'family-b' : 'family-a',
          generation: change == 'session' ? 2 : 1,
          posture: change != 'posture',
        );
      }
      final afterChange = h.requests.length;
      pending.complete((approvedReceipt(), 200));
      await tester.pumpAndSettle();
      expect(afterChange, greaterThanOrEqualTo(before));
      expect(h.requests.length, afterChange);
      expect(
        find.byKey(const ValueKey('practice-approve-notice')),
        findsNothing,
      );
      if (change == 'background') {
        tester.binding.handleAppLifecycleStateChanged(
          AppLifecycleState.resumed,
        );
        await tester.pumpAndSettle();
      }
    });
  }

  test('An approval receipt for another round is rejected', () async {
    final h = Harness((_) => (approvedReceipt(round: 'another-round'), 200));
    final item = StudioPracticeRead(teacherSet(), 'family-a').items.single;
    await expectLater(
      StudioPracticeRepository(
        client: h.dio,
      ).approve('family-a', item, 'command-a'),
      throwsA(isA<PracticeReadFailure>()),
    );
  });

  test(
    'A client cannot synthesize an approval missing from the server',
    () async {
      final h = Harness((_) => (approvedReceipt(), 200));
      final item = StudioPracticeRead(
        teacherSet(approval: false),
        'family-a',
      ).items.single;
      await expectLater(
        StudioPracticeRepository(
          client: h.dio,
        ).approve('family-a', item, 'command-a'),
        throwsA(isA<PracticeReadFailure>()),
      );
      expect(h.requests, isEmpty);
    },
  );
}
