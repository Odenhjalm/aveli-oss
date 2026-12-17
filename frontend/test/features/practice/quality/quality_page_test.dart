import 'dart:async';
import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/api/api_paths.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_access.dart';
import 'package:aveli/core/routing/route_manifest.dart';
import 'package:aveli/features/practice/quality/quality_page.dart';
import 'package:aveli/features/practice/quality/quality_repository.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';
import 'quality_models_test.dart' show qualityFixture;

typedef Reply = FutureOr<(Object?, int)> Function(RequestOptions request);
final _session = StateProvider(
  (_) =>
      const AuthSessionScope.authenticated(userId: 'operator', generation: 1),
);

class _Harness {
  _Harness(this.reply) {
    dio.interceptors.add(
      InterceptorsWrapper(
        onRequest: (request, handler) async {
          requests.add(request);
          final (raw, status) = await reply(request);
          final response = Response<Object?>(
            requestOptions: request,
            data: raw,
            statusCode: status,
          );
          if (status >= 400) {
            handler.reject(
              DioException.badResponse(
                statusCode: status,
                requestOptions: request,
                response: response,
              ),
            );
          } else {
            handler.resolve(response);
          }
        },
      ),
    );
  }
  final dio = Dio(BaseOptions(baseUrl: 'http://127.0.0.1:1'));
  final List<RequestOptions> requests = [];
  final Reply reply;
}

Future<ProviderContainer> _mount(
  WidgetTester t,
  _Harness harness,
  Widget widget,
) async {
  t.view.physicalSize = const Size(1400, 1200);
  t.view.devicePixelRatio = 1;
  addTearDown(t.view.reset);
  final container = ProviderContainer(
    overrides: [
      authSessionScopeProvider.overrideWith((ref) => ref.watch(_session)),
      practiceQualityRepositoryProvider.overrideWithValue(
        PracticeQualityRepository(harness.dio),
      ),
      appRenderInputsProvider.overrideWith(
        (ref) => Completer<AppRenderInputs>().future,
      ),
    ],
  );
  addTearDown(container.dispose);
  await t.pumpWidget(
    UncontrolledProviderScope(
      container: container,
      child: MaterialApp(home: widget),
    ),
  );
  await t.pumpAndSettle();
  return container;
}

void main() {
  testWidgets(
    'Closed extended practice access preserves the existing quality page',
    (t) async {
      final f = qualityFixture();
      final h = _Harness((r) {
        if (r.path == ApiPaths.practiceTexts) return (f['bootstrap'], 200);
        if (r.path == ApiPaths.operatorPracticeFailedSessions) {
          return (
            {
              'detail': {'code': 'practice_extended_access_not_lit'},
            },
            410,
          );
        }
        return (f['first'], 200);
      });
      await _mount(t, h, const PracticeQualityPage());
      final entries = f['first']['data']['items'] as List;
      expect(entries, isNotEmpty);
      expect(
        find.byKey(ValueKey('quality-row-${entries.first['quality_ref']}')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey('practice-failed-sessions')),
        findsNothing,
      );
      expect(
        h.requests.where(
          (r) => r.path == ApiPaths.operatorPracticeFailedSessions,
        ),
        hasLength(1),
      );
      expect(h.requests.every((r) => r.method == 'GET'), isTrue);
      expect(t.takeException(), isNull);
    },
  );

  testWidgets(
    'a successful operator read exposes its navigation; revoked grant suppresses entry on click',
    (t) async {
      final f = qualityFixture();
      var allowed = true;
      final h = _Harness(
        (r) => allowed ? (f['first'], 200) : (f['denied'], 403),
      );
      await _mount(t, h, const Scaffold(body: PracticeQualityNavigation()));
      final link = find.byKey(const ValueKey('admin-nav-practice-quality'));
      expect(link, findsOneWidget);
      allowed = false;
      await t.tap(link);
      await t.pumpAndSettle();
      expect(link, findsNothing);
      expect(h.requests.length, 2);
      expect(
        h.requests.every(
          (r) =>
              r.method == 'GET' && r.path == ApiPaths.operatorPracticeQuality,
        ),
        isTrue,
      );
    },
  );

  testWidgets('no navigation or private data for a dark quality group', (
    t,
  ) async {
    final h = _Harness((_) => ({'detail': 'Not Found'}, 404));
    await _mount(t, h, const Scaffold(body: PracticeQualityNavigation()));
    expect(find.byType(TextButton), findsNothing);
  });

  testWidgets(
    'real pagination, warning detail and confirmed denial leave no prior row',
    (t) async {
      final f = qualityFixture();
      var allowed = true;
      final raw = f['warning']['data'];
      final ref = raw['quality_ref'];
      final h = _Harness((r) {
        if (r.path == ApiPaths.practiceTexts) return (f['bootstrap'], 200);
        if (!allowed) return (f['denied'], 403);
        if (r.path == ApiPaths.operatorPracticeQuality) {
          return (
            r.queryParameters['cursor'] == null ? f['first'] : f['second'],
            200,
          );
        }
        return (f['warning'], 200);
      });
      await _mount(t, h, const PracticeQualityPage());
      final more = f['first']['data']['list_presentation']['more_label'];
      await t.ensureVisible(find.text(more));
      await t.tap(find.text(more));
      await t.pumpAndSettle();
      expect(
        h.requests.any(
          (r) =>
              r.queryParameters['cursor'] == f['first']['data']['next_cursor'],
        ),
        isTrue,
      );
      final row = find.byKey(ValueKey('quality-row-$ref'));
      if (row.evaluate().isEmpty) {
        await t.tap(find.byType(BackButton));
        await t.pumpAndSettle();
      }
      await t.ensureVisible(row);
      await t.tap(row);
      await t.pumpAndSettle();
      expect(find.text(raw['presentation']['body']), findsOneWidget);
      expect(find.text(raw['credential_ref']), findsOneWidget);
      expect(
        h.requests.any(
          (r) => r.path == ApiPaths.operatorPracticeQualityDetail(ref),
        ),
        isTrue,
      );
      allowed = false;
      await t.tap(find.byType(BackButton));
      await t.pumpAndSettle();
      expect(find.text(raw['credential_ref']), findsNothing);
      expect(find.text(raw['presentation']['body']), findsNothing);
      expect(find.text(f['denied']['detail']['message']), findsOneWidget);
      expect(
        h.requests.every(
          (r) => r.method == 'GET' && r.headers['Cache-Control'] == 'no-store',
        ),
        isTrue,
      );
    },
  );

  for (final change in ['session', 'pause', 'covered route']) {
    testWidgets('late quality detail is discarded after $change', (t) async {
      final f = qualityFixture();
      final wait = Completer<(Object?, int)>();
      var deny = false;
      final rows = f['first']['data']['items'] as List;
      final id = rows.first['quality_ref'] as String;
      final source = rows.first;
      final h = _Harness((r) {
        if (r.path == ApiPaths.practiceTexts) return (f['bootstrap'], 200);
        if (r.path == ApiPaths.operatorPracticeQuality) {
          return deny ? (f['denied'], 403) : (f['first'], 200);
        }
        return wait.future;
      });
      final c = await _mount(t, h, const PracticeQualityPage());
      final row = find.byKey(ValueKey('quality-row-$id'));
      await t.ensureVisible(row);
      await t.tap(row);
      await t.pump();
      deny = true;
      if (change == 'session') {
        c.read(_session.notifier).state = const AuthSessionScope.authenticated(
          userId: 'other',
          generation: 2,
        );
      }
      if (change == 'pause') {
        t.binding.handleAppLifecycleStateChanged(AppLifecycleState.paused);
      }
      if (change == 'covered route') {
        unawaited(
          Navigator.of(t.element(find.byType(PracticeQualityPage))).push<void>(
            MaterialPageRoute<void>(builder: (_) => const Scaffold()),
          ),
        );
      }
      await t.pump();
      wait.complete((
        {'data': source, 'text_bundles': f['first']['text_bundles']},
        200,
      ));
      await t.pump();
      if (change == 'pause') {
        t.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      }
      if (change == 'covered route') {
        Navigator.of(t.element(find.byType(Scaffold).last)).pop();
      }
      await t.pumpAndSettle();
      expect(find.text(source['credential_ref']), findsNothing);
      expect(find.text(f['denied']['detail']['message']), findsOneWidget);
    });
  }
  test('practice quality entry uses canonical admin access', () {
    expect(
      routeManifest
          .singleWhere((r) => r.name == AppRoute.adminPracticeQuality)
          .access,
      RouteAccessLevel.admin,
    );
  });
}
