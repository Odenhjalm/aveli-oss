import 'dart:async';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/features/assessments/application/assessment_presentation_provider.dart';
import 'package:aveli/features/assessments/data/assessment_models.dart';
import 'package:aveli/features/community/application/profile_window_providers.dart';
import 'package:aveli/features/community/data/profile_window_api.dart';
import 'package:aveli/features/community/data/profile_window_model.dart';
import 'package:aveli/shared/widgets/profile_window_sheet.dart';
import '../features/assessments/assessment_test_fixtures.dart';
import '../features/community/profile_window_test_fixtures.dart';

final _session = StateProvider<AuthSessionScope>((ref) => windowViewer);
final _showTrigger = StateProvider<bool>((ref) => true);

class _Api implements ProfileWindowApi {
  Future<ProfileWindow> Function() onRead = () async =>
      ProfileWindow.fromResponse(profileWindowFixture());
  int reads = 0;
  @override
  Future<ProfileWindow> fetch(String userId) {
    reads += 1;
    return onRead();
  }
}

class _Observer extends NavigatorObserver {
  int pops = 0;
  @override
  void didPop(Route<dynamic> route, Route<dynamic>? previousRoute) => pops += 1;
}

class _Harness {
  _Harness(this.api, {this.trigger = false, this.bootstrap}) {
    container = ProviderContainer(
      overrides: [
        authSessionScopeProvider.overrideWith((ref) => ref.watch(_session)),
        profileWindowApiProvider.overrideWithValue(api),
        profileWindowAvailableProvider.overrideWith(
          (ref) => ref.watch(authSessionScopeProvider).isAuthenticated,
        ),
        assessmentPresentationTextsProvider.overrideWith(
          (ref) => bootstrap?.call() ?? Future.value(neutralAssessmentBundle()),
        ),
      ],
    );
  }
  final _Api api;
  final bool trigger;
  final Future<SurfaceTextBundle> Function()? bootstrap;
  late final ProviderContainer container;
  final observer = _Observer();
  int closes = 0;

  Future<void> mount(WidgetTester tester, {bool settle = true}) async {
    await tester.pumpWidget(
      UncontrolledProviderScope(
        container: container,
        child: MaterialApp(
          navigatorObservers: [observer],
          home: Scaffold(
            body: trigger
                ? Consumer(
                    builder: (context, ref, _) => Column(
                      children: [
                        const Text('underlying-surface'),
                        if (ref.watch(_showTrigger))
                          const ProfileWindowTrigger(
                            userId: 'subject-1',
                            child: SizedBox(width: 48, height: 48),
                          ),
                      ],
                    ),
                  )
                : ProfileWindowSheet(
                    userId: 'subject-1',
                    onClose: () => closes += 1,
                  ),
          ),
        ),
      ),
    );
    if (settle) await tester.pumpAndSettle();
  }

  Future<void> open(WidgetTester tester, {bool settle = true}) async {
    await tester.tap(
      find.byKey(const ValueKey('profile-window-trigger-subject-1')),
    );
    if (settle) {
      await tester.pumpAndSettle();
    } else {
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 350));
    }
  }
}

void main() {
  _Harness harness(
    _Api api, {
    bool trigger = false,
    Future<SurfaceTextBundle> Function()? bootstrap,
  }) {
    final value = _Harness(api, trigger: trigger, bootstrap: bootstrap);
    addTearDown(value.container.dispose);
    return value;
  }

  testWidgets(
    'two historical course proofs and complete original diploma label are distinct',
    (tester) async {
      final h = harness(_Api());
      await h.mount(tester);
      for (final n in [1, 2]) {
        expect(
          find.byKey(
            ValueKey(
              'profile-window-badge-course:10000000-0000-4000-8000-00000000000$n',
            ),
          ),
          findsOneWidget,
        );
        expect(
          find.text('Historisk kurs $n, klarad 2$n september 2026'),
          findsOneWidget,
        );
      }
      expect(
        find.textContaining(
          'Aveli · 20 september 2026 · provversion 3 · AV-2026-000041',
        ),
        findsOneWidget,
      );
      expect(tester.takeException(), isNull);
    },
  );

  for (final timeout in [false, true]) {
    testWidgets(
      '${timeout ? 'timeout' : '500'} shows technical recovery and successful retry',
      (tester) async {
        final api = _Api()
          ..onRead = () async => throw DioException(
            requestOptions: RequestOptions(path: '/window'),
            type: timeout
                ? DioExceptionType.receiveTimeout
                : DioExceptionType.badResponse,
            response: timeout
                ? null
                : Response<Object?>(
                    requestOptions: RequestOptions(path: '/window'),
                    statusCode: 500,
                  ),
          );
        final h = harness(api);
        await h.mount(tester);
        expect(
          find.text(neutralAssessmentTexts[ProfileWindowTextIds.loadFailed]!),
          findsOneWidget,
        );
        expect(
          find.byKey(const ValueKey('profile-window-unavailable')),
          findsNothing,
        );
        expect(find.text('Historisk elev'), findsNothing);
        expect(
          find.byKey(const ValueKey('profile-window-close')),
          findsOneWidget,
        );
        api.onRead = () async =>
            ProfileWindow.fromResponse(profileWindowFixture());
        await tester.tap(find.byKey(const ValueKey('profile-window-retry')));
        await tester.pumpAndSettle();
        expect(api.reads, 2);
        expect(find.text('Historisk elev'), findsOneWidget);
      },
    );
  }

  for (final self in [false, true]) {
    testWidgets(
      'information refusal stays neutral for ${self ? 'own preview' : 'another subject'}',
      (tester) async {
        final api = _Api()
          ..onRead = () async => throw const ProfileWindowUnavailable();
        final h = harness(api);
        if (self) {
          h.container
              .read(_session.notifier)
              .state = const AuthSessionScope.authenticated(
            userId: 'subject-1',
            generation: 1,
          );
        }
        await h.mount(tester);
        expect(
          find.text(neutralAssessmentTexts[ProfileWindowTextIds.unavailable]!),
          findsOneWidget,
        );
        expect(
          find.byKey(const ValueKey('profile-window-retry')),
          findsNothing,
        );
        expect(find.byKey(const ValueKey('profile-window-name')), findsNothing);
        await tester.tap(find.byKey(const ValueKey('profile-window-close')));
        expect(h.closes, 1);
      },
    );
  }

  testWidgets(
    'bootstrap failure has icon retry and close without locally authored text',
    (tester) async {
      var ready = false;
      final api = _Api();
      final h = harness(
        api,
        bootstrap: () async {
          if (!ready) throw StateError('bootstrap unavailable');
          return neutralAssessmentBundle();
        },
      );
      await h.mount(tester);
      expect(api.reads, 0);
      expect(find.byType(Text), findsNothing);
      expect(
        find.byKey(const ValueKey('profile-window-retry')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey('profile-window-close')),
        findsOneWidget,
      );
      ready = true;
      await tester.tap(find.byKey(const ValueKey('profile-window-retry')));
      await tester.pumpAndSettle();
      expect(api.reads, 1);
      expect(find.text('Historisk elev'), findsOneWidget);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'loading can close before bootstrap without a late personal read',
    (tester) async {
      final bootstrap = Completer<SurfaceTextBundle>();
      final api = _Api();
      final h = harness(api, trigger: true, bootstrap: () => bootstrap.future);
      await h.mount(tester);
      await h.open(tester, settle: false);
      expect(
        find.byKey(const ValueKey('profile-window-loading')),
        findsOneWidget,
      );
      await tester.tap(find.byKey(const ValueKey('profile-window-close')));
      await tester.pumpAndSettle();
      bootstrap.complete(neutralAssessmentBundle());
      await tester.pumpAndSettle();
      expect(api.reads, 0);
      expect(find.byType(BottomSheet), findsNothing);
      expect(find.text('underlying-surface'), findsOneWidget);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'malformed protected catalog gives recovery rather than person data or StateError',
    (tester) async {
      final api = _Api()
        ..onRead = () async => ProfileWindow.fromResponse(
          profileWindowFixture()..remove('text_bundles'),
        );
      final h = harness(api);
      await h.mount(tester);
      expect(
        find.byKey(const ValueKey('profile-window-error')),
        findsOneWidget,
      );
      expect(
        find.byKey(const ValueKey('profile-window-retry')),
        findsOneWidget,
      );
      expect(find.text('Historisk elev'), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('reopening rejects held cached facts before a fresh 404 answer', (
    tester,
  ) async {
    final api = _Api();
    final h = harness(api, trigger: true);
    await h.mount(tester);
    await h.open(tester);
    final held = h.container.listen(
      profileWindowProvider('subject-1'),
      (_, _) {},
    );
    addTearDown(held.close);
    await tester.tap(find.byKey(const ValueKey('profile-window-close')));
    await tester.pumpAndSettle();
    final pending = Completer<ProfileWindow>();
    api.onRead = () => pending.future;
    await h.open(tester, settle: false);
    expect(api.reads, 2);
    expect(find.text('Historisk elev'), findsNothing);
    expect(find.byKey(const ValueKey('profile-window-badges')), findsNothing);
    pending.completeError(const ProfileWindowUnavailable());
    await tester.pumpAndSettle();
    expect(
      find.byKey(const ValueKey('profile-window-unavailable')),
      findsOneWidget,
    );
    expect(find.text('Historisk elev'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  for (final next in [
    const AuthSessionScope.authenticated(userId: 'viewer-b', generation: 2),
    const AuthSessionScope.authenticated(userId: 'viewer-a', generation: 2),
  ]) {
    testWidgets(
      'scope ${next.cacheKey} hides confirmed old data during a new pending read',
      (tester) async {
        final api = _Api();
        final h = harness(api);
        await h.mount(tester);
        expect(find.text('Historisk elev'), findsOneWidget);
        final pending = Completer<ProfileWindow>();
        api.onRead = () => pending.future;
        h.container.read(_session.notifier).state = next;
        await tester.pump();
        expect(find.text('Historisk elev'), findsNothing);
        expect(
          find.byKey(const ValueKey('profile-window-loading')),
          findsOneWidget,
        );
        pending.completeError(const ProfileWindowUnavailable());
        await tester.pumpAndSettle();
        expect(
          find.byKey(const ValueKey('profile-window-unavailable')),
          findsOneWidget,
        );
        expect(find.text('Historisk elev'), findsNothing);
      },
    );
  }

  testWidgets('logout hides personal data without another GET', (tester) async {
    final api = _Api();
    final h = harness(api);
    await h.mount(tester);
    h.container.read(_session.notifier).state =
        const AuthSessionScope.anonymous();
    await tester.pumpAndSettle();
    expect(api.reads, 1);
    expect(find.text('Historisk elev'), findsNothing);
    expect(
      find.byKey(const ValueKey('profile-window-unavailable')),
      findsOneWidget,
    );
  });

  testWidgets(
    'new canonical tombstone replaces all earlier facts after retry',
    (tester) async {
      final api = _Api();
      final h = harness(api);
      await h.mount(tester);
      api.onRead = () async =>
          ProfileWindow.fromResponse(profileWindowFixture(anonymized: true));
      h.container.invalidate(profileWindowProvider('subject-1'));
      await tester.pumpAndSettle();
      expect(find.text('Borttagen medlem'), findsOneWidget);
      expect(find.text('Historisk elev'), findsNothing);
      expect(find.byKey(const ValueKey('profile-window-bio')), findsNothing);
      expect(find.byKey(const ValueKey('profile-window-badges')), findsNothing);
    },
  );

  testWidgets(
    'technical-error close restores trigger focus and double callback pops only the sheet',
    (tester) async {
      final api = _Api()..onRead = () async => throw StateError('offline');
      final h = harness(api, trigger: true);
      await h.mount(tester);
      await h.open(tester);
      final close = tester
          .widget<TextButton>(
            find.byKey(const ValueKey('profile-window-close')),
          )
          .onPressed!;
      close();
      close();
      await tester.pumpAndSettle();
      expect(h.observer.pops, 1);
      expect(find.text('underlying-surface'), findsOneWidget);
      final trigger = tester.widget<InkWell>(
        find.byKey(const ValueKey('profile-window-trigger-subject-1')),
      );
      expect(trigger.focusNode!.hasFocus, isTrue);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'removed trigger and late response cannot restore disposed focus or reopen sheet',
    (tester) async {
      final pending = Completer<ProfileWindow>();
      final api = _Api()..onRead = () => pending.future;
      final h = harness(api, trigger: true);
      await h.mount(tester);
      await h.open(tester, settle: false);
      h.container.read(_showTrigger.notifier).state = false;
      await tester.pump();
      await tester.tap(find.byKey(const ValueKey('profile-window-close')));
      await tester.pumpAndSettle();
      pending.complete(ProfileWindow.fromResponse(profileWindowFixture()));
      await tester.pumpAndSettle();
      expect(find.byType(BottomSheet), findsNothing);
      expect(find.text('Historisk elev'), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );
}
