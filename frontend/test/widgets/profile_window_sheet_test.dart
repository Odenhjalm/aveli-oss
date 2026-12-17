import 'dart:ui' show SemanticsAction, Tristate;

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/api/api_client.dart';
import 'package:aveli/features/community/application/profile_window_providers.dart';
import 'package:aveli/features/community/data/profile_window_api.dart';
import 'package:aveli/features/community/data/profile_window_model.dart';
import 'package:aveli/shared/widgets/profile_window_sheet.dart';
import '../features/community/profile_window_test_fixtures.dart';


Map<String, Object?> _window({
  bool withBadges = true,
  bool anonymized = false,
}) => <String, Object?>{
  'user_id': 'u-2',
  'state': anonymized ? 'anonymized' : 'active',
  'display_name': anonymized ? 'Borttagen medlem' : 'Anna Andersson',
  'photo_url': null,
  'bio': anonymized ? null : 'Jag arbetar med healing sedan 2019.',
  'teacher': null,
  'sections': <String>['identity', if (withBadges && !anonymized) 'badges'],
  'self_view': false,
  if (withBadges && !anonymized)
    'badges': <Object?>[
      <String, Object?>{
        'kind': 'diploma',
        'course_family_id': 'f-1',
        'title': 'Änglahealer',
        'date': '2026-09-20T10:00:00+00:00',
        'credential_number': 'AV-2026-000041',
        'assessment_version': 3,
        'label': 'Diplomerad Änglahealer · Aveli · 20 september 2026 · provversion 3 · AV-2026-000041',
      },
    ],
  'text_bundles': <Object?>[
    <String, Object?>{
      'bundle_id': 'profile_window.v1',
      'locale': 'sv-SE',
      'version': '1',
      'hash': 'abc',
      'texts': <String, String>{
        'profile_window.badges.title': 'Märken',
        'profile_window.close': 'Stäng',
        'profile_window.self_hint': 'Så här ser andra dig.',
        'profile_window.teacher.title': 'Lärare på Aveli',
      },
    },
  ],
};

class _DioClient implements ApiClient {
  _DioClient(this.raw);

  @override
  final Dio raw;

  @override
  dynamic noSuchMethod(Invocation invocation) =>
      throw StateError('Unexpected API method');
}

class FakeProfileWindowApi implements ProfileWindowApi {
  FakeProfileWindowApi(this.payload);

  final Map<String, Object?> payload;
  final List<String> fetched = <String>[];

  @override
  Future<ProfileWindow> fetch(String userId) async {
    fetched.add(userId);
    return ProfileWindow.fromResponse(payload);
  }
}

void main() {
  for (final activation in [LogicalKeyboardKey.enter, LogicalKeyboardKey.space]) {
    testWidgets('profile keyboard ${activation.keyLabel} opens, closes and restores focus', (
      tester,
    ) async {
      final before = FocusNode();
      addTearDown(before.dispose);
      final api = FakeProfileWindowApi(_window());
      final router = GoRouter(routes: [
        GoRoute(path: '/', builder: (context, state) => Scaffold(
          body: Row(children: [
            TextButton(focusNode: before, onPressed: () {}, child: const Text('Before')),
            const ProfileWindowTrigger(
              userId: 'u-2', semanticLabel: 'Backend author',
              child: SizedBox(width: 40, height: 40),
            ),
            TextButton(onPressed: () {}, child: const Text('After')),
          ]),
        )),
      ]);
      addTearDown(router.dispose);
      await tester.pumpWidget(ProviderScope(
        overrides: [
          ...windowReadOverrides(),
          profileWindowApiProvider.overrideWithValue(api),
          profileWindowAvailableProvider.overrideWithValue(true),
        ],
        child: MaterialApp.router(routerConfig: router),
      ));
      await tester.pumpAndSettle();
      final trigger = find.byKey(const ValueKey<String>('profile-window-trigger-u-2'));
      final control = tester.widget<InkWell>(trigger);
      before.requestFocus();
      await tester.pump();
      await tester.sendKeyEvent(LogicalKeyboardKey.tab);
      await tester.pumpAndSettle();
      expect(control.focusNode!.hasFocus, isTrue);
      final data = tester.getSemantics(trigger).getSemanticsData();
      expect(data.label, 'Backend author');
      expect(data.flagsCollection.isButton, isTrue);
      expect(data.flagsCollection.isFocused, isNot(Tristate.none));
      expect(data.hasAction(SemanticsAction.tap), isTrue);
      final focusDecoration = tester.widget<DecoratedBox>(
        find.byKey(const ValueKey<String>('profile-window-focus-u-2')),
      ).decoration as BoxDecoration;
      expect(focusDecoration.border, Border.all(color: Colors.black, width: 2));
      expect(focusDecoration.boxShadow, isNull);
      final focusBackground = tester.widget<DecoratedBox>(
        find.byKey(const ValueKey<String>('profile-window-focus-background-u-2')),
      );
      expect(focusBackground.position, DecorationPosition.background);
      expect((focusBackground.decoration as BoxDecoration).boxShadow!.single.color, Colors.white);

      await tester.sendKeyEvent(activation);
      await tester.pumpAndSettle();
      expect(api.fetched, ['u-2']);
      expect(find.byKey(const ValueKey<String>('profile-window')), findsOneWidget);
      expect(router.routerDelegate.currentConfiguration.uri.path, '/');
      await tester.sendKeyEvent(LogicalKeyboardKey.escape);
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey<String>('profile-window')), findsNothing);
      expect(control.focusNode!.hasFocus, isTrue);

      await tester.sendKeyEvent(activation);
      await tester.pumpAndSettle();
      expect(api.fetched, ['u-2', 'u-2']);
      await tester.sendKeyEvent(LogicalKeyboardKey.tab);
      await tester.pumpAndSettle();
      final close = find.byKey(const ValueKey<String>('profile-window-close'));
      expect(tester.getSemantics(close).getSemanticsData().flagsCollection.isFocused, Tristate.isTrue);
      await tester.sendKeyEvent(LogicalKeyboardKey.enter);
      await tester.pumpAndSettle();
      expect(find.byKey(const ValueKey<String>('profile-window')), findsNothing);
      expect(control.focusNode!.hasFocus, isTrue);
      expect(router.routerDelegate.currentConfiguration.uri.path, '/');
    });
  }

  testWidgets('unavailable window renders only the backend refusal and close', (tester) async {
    var closed = false;
    await tester.pumpWidget(ProviderScope(
      overrides: [
        ...windowReadOverrides(),
        profileWindowProvider('u-2').overrideWith((ref) async {
        throw const ProfileWindowUnavailable(body: 'Backend unavailable', close: 'Backend close');
      })],
      child: MaterialApp(home: Scaffold(body: ProfileWindowSheet(
        userId: 'u-2', onClose: () => closed = true,
      ))),
    ));
    await tester.pumpAndSettle();
    expect(find.text('Backend unavailable'), findsOneWidget);
    expect(find.byKey(const ValueKey<String>('profile-window-name')), findsNothing);
    expect(find.text('Anna Andersson'), findsNothing);
    await tester.tap(find.text('Backend close'));
    expect(closed, isTrue);
  });

  for (final subjectId in <String?>[null, '', '   ']) {
    testWidgets('missing subject $subjectId cannot create a profile read', (
      tester,
    ) async {
      final api = FakeProfileWindowApi(_window());
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
          ...windowReadOverrides(),
            profileWindowApiProvider.overrideWithValue(api),
            profileWindowAvailableProvider.overrideWithValue(true),
          ],
          child: MaterialApp(
            home: Scaffold(
              body: ProfileWindowTrigger.maybe(
                userId: subjectId,
                child: const SizedBox(
                  key: ValueKey<String>('author-picture'),
                  width: 40,
                  height: 40,
                ),
              ),
            ),
          ),
        ),
      );
      expect(find.byType(ProfileWindowTrigger), findsNothing);
      expect(find.byType(InkWell), findsNothing);
      await tester.sendKeyEvent(LogicalKeyboardKey.tab);
      await tester.sendKeyEvent(LogicalKeyboardKey.enter);
      await tester.tap(find.byKey(const ValueKey<String>('author-picture')));
      await tester.pumpAndSettle();
      expect(api.fetched, isEmpty);
      expect(find.byType(ProfileWindowSheet), findsNothing);
    });
  }

  testWidgets('the body shows name, bio and badges from the payload', (
    tester,
  ) async {
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: ProfileWindowBody(
            window: ProfileWindow.fromResponse(_window()),
            onClose: () {},
          ),
        ),
      ),
    );
    expect(find.text('Anna Andersson'), findsOneWidget);
    expect(find.text('Jag arbetar med healing sedan 2019.'), findsOneWidget);
    expect(find.text('Märken'), findsOneWidget);
    expect(
      find.text('Diplomerad Änglahealer · Aveli · 20 september 2026 · provversion 3 · AV-2026-000041'),
      findsOneWidget,
    );
    expect(find.text('Stäng'), findsOneWidget);

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: ProfileWindowBody(
            window: ProfileWindow.fromResponse(_window(withBadges: false)),
            onClose: () {},
          ),
        ),
      ),
    );
    expect(
      find.byKey(const ValueKey<String>('profile-window-badges')),
      findsNothing,
    );

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: ProfileWindowBody(
            window: ProfileWindow.fromResponse(_window(anonymized: true)),
            onClose: () {},
          ),
        ),
      ),
    );
    expect(find.text('Borttagen medlem'), findsOneWidget);
    expect(
      find.byKey(const ValueKey<String>('profile-window-bio')),
      findsNothing,
    );
    expect(
      find.byKey(const ValueKey<String>('profile-window-badges')),
      findsNothing,
    );
  });

  testWidgets('a tap on the trigger opens the sheet over the surface, and '
      'back closes it without a route change', (tester) async {
    final api = FakeProfileWindowApi(_window());
    final router = GoRouter(
      routes: [
        GoRoute(
          path: '/',
          builder: (context, state) => const Scaffold(
            body: ProfileWindowTrigger(
              userId: 'u-2',
              child: SizedBox(width: 40, height: 40),
            ),
          ),
        ),
      ],
    );
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          ...windowReadOverrides(),
          profileWindowApiProvider.overrideWithValue(api),
          profileWindowAvailableProvider.overrideWithValue(true),
        ],
        child: MaterialApp.router(routerConfig: router),
      ),
    );
    await tester.tap(
      find.byKey(const ValueKey<String>('profile-window-trigger-u-2')),
    );
    await tester.pumpAndSettle();
    expect(api.fetched, <String>['u-2']);
    expect(
      find.byKey(const ValueKey<String>('profile-window')),
      findsOneWidget,
    );
    expect(find.text('Anna Andersson'), findsOneWidget);
    expect(router.routerDelegate.currentConfiguration.uri.path, '/');

    await tester.binding.handlePopRoute();
    await tester.pumpAndSettle();
    expect(find.byKey(const ValueKey<String>('profile-window')), findsNothing);
    expect(router.routerDelegate.currentConfiguration.uri.path, '/');

    api.payload
      ..clear()
      ..addAll(_window(withBadges: false));
    await tester.tap(
      find.byKey(const ValueKey<String>('profile-window-trigger-u-2')),
    );
    await tester.pumpAndSettle();
    expect(api.fetched, <String>['u-2', 'u-2']);
    expect(find.text('Anna Andersson'), findsOneWidget);
    expect(find.byKey(const ValueKey<String>('profile-window-badges')), findsNothing);
    expect(find.textContaining('AV-2026-000041'), findsNothing);
    expect(router.routerDelegate.currentConfiguration.uri.path, '/');

    await tester.tap(find.text('Stäng'));
    await tester.pumpAndSettle();
    api.payload
      ..clear()
      ..addAll(_window(withBadges: false, anonymized: true));
    await tester.tap(
      find.byKey(const ValueKey<String>('profile-window-trigger-u-2')),
    );
    await tester.pumpAndSettle();
    expect(api.fetched, <String>['u-2', 'u-2', 'u-2']);
    expect(find.text('Borttagen medlem'), findsOneWidget);
    expect(find.text('Anna Andersson'), findsNothing);
    expect(find.byKey(const ValueKey<String>('profile-window-bio')), findsNothing);
    expect(find.byKey(const ValueKey<String>('profile-window-badges')), findsNothing);
    expect(router.routerDelegate.currentConfiguration.uri.path, '/');
  });

  testWidgets(
    'a dark window (410) shows the backend refusal, not an empty sheet',
    (tester) async {
      final dio = Dio(BaseOptions(baseUrl: 'http://localhost'));
      dio.interceptors.add(
        InterceptorsWrapper(
          onRequest: (options, handler) => handler.reject(
            DioException(
              requestOptions: options,
              type: DioExceptionType.badResponse,
              response: Response<Object?>(
                requestOptions: options,
                statusCode: 410,
                data: <String, Object?>{
                  'detail': <String, Object?>{
                    'code': 'profile_window_not_lit',
                    'message': 'Backend dark refusal',
                  },
                  'presentation': <String, Object?>{
                    'body': 'Backend dark refusal',
                    'close': 'Backend close',
                  },
                },
              ),
            ),
          ),
        ),
      );
      await tester.pumpWidget(
        ProviderScope(
          overrides: [
          ...windowReadOverrides(),
            profileWindowApiProvider.overrideWithValue(
              ProfileWindowApi(_DioClient(dio)),
            ),
            profileWindowAvailableProvider.overrideWithValue(true),
          ],
          child: const MaterialApp(
            home: Scaffold(
              body: Center(
                child: ProfileWindowTrigger(
                  userId: 'u-2',
                  semanticLabel: 'Anna Andersson',
                  child: SizedBox(width: 40, height: 40),
                ),
              ),
            ),
          ),
        ),
      );

      await tester.tap(find.byType(ProfileWindowTrigger));
      await tester.pumpAndSettle();

      expect(
        find.byKey(const ValueKey<String>('profile-window-absent')),
        findsNothing,
      );
      expect(
        find.byKey(const ValueKey<String>('profile-window-unavailable')),
        findsOneWidget,
      );
      expect(find.text('Backend dark refusal'), findsOneWidget);
      await tester.tap(find.text('Backend close'));
      await tester.pumpAndSettle();
      expect(find.byType(BottomSheet), findsNothing);
    },
  );

  testWidgets('while the window is dark the avatar is only a picture', (
    tester,
  ) async {
    final api = FakeProfileWindowApi(_window());
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          ...windowReadOverrides(),
          profileWindowApiProvider.overrideWithValue(api),
          profileWindowAvailableProvider.overrideWithValue(false),
        ],
        child: const MaterialApp(
          home: Scaffold(
            body: Center(
              child: ProfileWindowTrigger(
                userId: 'u-2',
                semanticLabel: 'Anna Andersson',
                child: SizedBox(
                  key: ValueKey<String>('avatar-picture'),
                  width: 40,
                  height: 40,
                ),
              ),
            ),
          ),
        ),
      ),
    );
    await tester.pumpAndSettle();

    expect(find.byKey(const ValueKey<String>('avatar-picture')), findsOneWidget);
    expect(
      find.byKey(const ValueKey<String>('profile-window-trigger-u-2')),
      findsNothing,
    );
    expect(find.byType(InkWell), findsNothing);
    expect(find.bySemanticsLabel('Anna Andersson'), findsNothing);
    await tester.tap(find.byKey(const ValueKey<String>('avatar-picture')));
    await tester.pumpAndSettle();
    expect(find.byType(BottomSheet), findsNothing);
    expect(api.fetched, isEmpty);
  });
}
