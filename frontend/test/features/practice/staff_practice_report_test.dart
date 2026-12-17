import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_access.dart';
import 'package:aveli/core/routing/route_manifest.dart';
import 'package:aveli/features/practice/application/staff_practice_report_provider.dart';
import 'package:aveli/features/practice/data/staff_practice_report.dart';
import 'package:aveli/features/practice/presentation/staff_practice_report_page.dart';

Map<String, dynamic> fixture(String key) => Map<String, dynamic>.from(
  (jsonDecode(File('test/fixtures/dpp_m07_practice.json').readAsStringSync())
          as Map)[key]
      as Map,
);
const target = StaffPracticeReportTarget(
  caseRef: 'case-a',
  reportRef: 'report-a',
  revisionRef: 'revision-a',
);

class Harness {
  Harness(this.reply) {
    dio.interceptors.add(
      InterceptorsWrapper(
        onRequest: (r, h) async {
          requests.add(r);
          final (data, status) = r.path == '/practice/presentation-texts'
              ? (fixture('bootstrap'), 200)
              : await reply(r);
          final response = Response<Object?>(
            requestOptions: r,
            data: data,
            statusCode: status,
          );
          if (status >= 400) {
            h.reject(
              DioException(
                requestOptions: r,
                response: response,
                type: DioExceptionType.badResponse,
              ),
            );
          } else {
            h.resolve(response);
          }
        },
      ),
    );
  }
  final FutureOr<(Object?, int)> Function(RequestOptions) reply;
  final dio = Dio(BaseOptions(baseUrl: 'https://synthetic.invalid'));
  final requests = <RequestOptions>[];
}

Future<void> mount(
  WidgetTester tester,
  Harness h, {
  StaffPracticeReportTarget? caseTarget = target,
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
                  userId: 'exact-staff',
                  generation: generation,
                )
              : const AuthSessionScope.anonymous(),
        ),
        staffPracticeReadPostureProvider.overrideWithValue(posture),
        staffPracticeReportRepositoryProvider.overrideWithValue(
          StaffPracticeReportRepository(client: h.dio),
        ),
      ],
      child: MaterialApp(
        home: Scaffold(
          body: SingleChildScrollView(
            child: StaffPracticeReportReader(target: caseTarget),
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

Future<void> awaitCaseRequest(WidgetTester tester, Harness h) async {
  for (var i = 0; i < 50; i++) {
    if (h.requests.any((r) => r.path.contains('/cases/'))) {
      return;
    }
    await tester.pump(const Duration(milliseconds: 10));
  }
  fail('No case request was issued');
}

void main() {
  test(
    'Staff route is static authenticated entry, never teacher/admin admission',
    () {
      final route = routeManifest.singleWhere(
        (e) => e.name == AppRoute.staffPracticeReport,
      );
      expect(route.path, '/practice/report-access');
      expect(route.access, RouteAccessLevel.authenticated);
      expect(route.hasDynamicSegment, isFalse);
    },
  );
  test(
    'Closed staff DTO rejects identities, history, grants, edit and export metadata',
    () {
      for (final key in [
        'student_display_name',
        'recipient_display_name',
        'booking_ref',
        'grant_ref',
        'source_documents',
        'variants',
        'phone',
      ]) {
        final data = fixture('staff_report');
        data['data'][key] = 'forbidden';
        expect(
          () => StaffPracticeReport(data, target),
          throwsStateError,
          reason: key,
        );
      }
      final action = fixture('staff_report');
      action['data']['actions'] = [
        {'kind': 'export'},
      ];
      expect(() => StaffPracticeReport(action, target), throwsStateError);
      final field = fixture('staff_report');
      field['data']['fields'][0]['access'] = 'editable';
      expect(() => StaffPracticeReport(field, target), throwsStateError);
    },
  );
  test(
    'Staff DTO rejects wrong exact target, legacy pin, zero fields and missing storage',
    () {
      for (final key in [
        'case_ref',
        'report_ref',
        'revision_ref',
        'template_ref',
      ]) {
        final d = fixture('staff_report');
        d['data'][key] = 'foreign';
        expect(() => StaffPracticeReport(d, target), throwsStateError);
      }
      final empty = fixture('staff_report');
      empty['data']['fields'] = [];
      expect(() => StaffPracticeReport(empty, target), throwsStateError);
      final noStorage = fixture('staff_report');
      noStorage['data']['presentation'].remove('storage');
      expect(() => StaffPracticeReport(noStorage, target), throwsStateError);
    },
  );
  test('Staff permits authorized null answer without inventing an answer', () {
    final d = fixture('staff_report');
    d['data']['fields'][0]['value'] = null;
    final r = StaffPracticeReport(d, target);
    expect(r.content.fields.single.value, isNull);
  });
  testWidgets(
    'Exact case read displays only supplied field and server readers/storage',
    (tester) async {
      final h = Harness((_) => (fixture('staff_report'), 200));
      await mount(tester, h);
      expect(find.textContaining('Syntetiskt övningssvar:'), findsOneWidget);
      expect(find.textContaining('Dina svar sparas'), findsOneWidget);
      expect(find.text('Alex Exempel (testdata)'), findsNothing);
      expect(find.byType(TextField), findsNothing);
      expect(find.text('Spara praktikrapporten'), findsNothing);
      expect(
        h.requests.last.path,
        '/practice/report-access/cases/case-a/reports/report-a/revisions/revision-a',
      );
      expect(
        h.requests.every(
          (r) =>
              r.method == 'GET' &&
              r.queryParameters.isEmpty &&
              r.data == null &&
              r.headers['Cache-Control'] == 'no-store',
        ),
        isTrue,
      );
    },
  );
  testWidgets('Missing target or denied posture performs no report request', (
    tester,
  ) async {
    final h = Harness((_) => (fixture('staff_report'), 200));
    await mount(tester, h, caseTarget: null);
    expect(h.requests.where((r) => r.path.contains('/cases/')), isEmpty);
    await mount(tester, h, posture: false);
    expect(h.requests.where((r) => r.path.contains('/cases/')), isEmpty);
    expect(find.textContaining('Syntetiskt övningssvar:'), findsNothing);
  });
  testWidgets(
    'Case change drops late private response and request includes new exact revision',
    (tester) async {
      final waiting = Completer<(Object?, int)>();
      final h = Harness(
        (r) => r.path.contains('/case-a/')
            ? waiting.future
            : (
                {
                  'detail': {
                    'code': 'practice_not_found',
                    'facts': {},
                    'message': 'Det du söker kunde inte hittas.',
                  },
                },
                404,
              ),
      );
      await mount(tester, h, settle: false);
      await awaitCaseRequest(tester, h);
      await mount(
        tester,
        h,
        caseTarget: const StaffPracticeReportTarget(
          caseRef: 'case-b',
          reportRef: 'report-b',
          revisionRef: 'revision-b',
        ),
      );
      waiting.complete((fixture('staff_report'), 200));
      await tester.pumpAndSettle();
      expect(find.textContaining('Syntetiskt övningssvar:'), findsNothing);
      expect(find.text('Det du söker kunde inte hittas.'), findsOneWidget);
    },
  );
  testWidgets(
    'Account/session change clears body and rejects late prior-session response',
    (tester) async {
      var request = 0;
      final waiting = Completer<(Object?, int)>();
      final h = Harness(
        (_) => ++request == 1
            ? waiting.future
            : (
                {
                  'detail': {
                    'code': 'practice_not_found',
                    'facts': {},
                    'message': 'Det du söker kunde inte hittas.',
                  },
                },
                404,
              ),
      );
      await mount(tester, h, settle: false);
      await awaitCaseRequest(tester, h);
      await mount(tester, h, generation: 2);
      waiting.complete((fixture('staff_report'), 200));
      await tester.pumpAndSettle();
      expect(find.textContaining('Syntetiskt övningssvar:'), findsNothing);
    },
  );
  testWidgets('Denied or unavailable refresh never retains prior body', (
    tester,
  ) async {
    var deny = false;
    final h = Harness(
      (_) => deny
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
          : (fixture('staff_report'), 200),
    );
    await mount(tester, h);
    deny = true;
    await tester.tap(find.byKey(const ValueKey('staff-report-refresh')));
    await tester.pumpAndSettle();
    expect(find.textContaining('Syntetiskt övningssvar:'), findsNothing);
    expect(
      find.text('Underlaget kunde inte hämtas. Försök igen.'),
      findsOneWidget,
    );
  });
  testWidgets(
    'Posture change and background discard memory before another read',
    (tester) async {
      final h = Harness((_) => (fixture('staff_report'), 200));
      await mount(tester, h);
      final count = h.requests.length;
      await mount(tester, h, posture: false);
      expect(find.textContaining('Syntetiskt övningssvar:'), findsNothing);
      expect(h.requests.length, count);
      await mount(tester, h);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.hidden);
      await tester.pumpAndSettle();
      expect(find.textContaining('Syntetiskt övningssvar:'), findsNothing);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await tester.pumpAndSettle();
      expect(find.textContaining('Syntetiskt övningssvar:'), findsOneWidget);
    },
  );
}
