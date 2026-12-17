import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/not_found_page.dart';
import 'package:aveli/core/routing/route_media_policy.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/features/home/application/ambient_home_audio_runtime_bridge.dart';
import 'package:aveli/features/home/application/home_audio_session_controller.dart';
import 'package:aveli/features/home/data/home_audio_repository.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';
import 'package:aveli/shared/media/runtime/ambient_media_runtime_controller.dart';
import 'package:aveli/shared/media/runtime/ambient_media_shell_host.dart';
import 'package:aveli/shared/utils/resolved_media_contract.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

import '../helpers/fake_home_audio_engine.dart';

const _renderInputs = AppRenderInputs(
  brand: BrandRenderInputs(
    logo: BrandLogoRenderInput(resolvedUrl: 'https://assets.test/logo.png'),
  ),
  ui: UiRenderInputs(
    backgrounds: UiBackgroundRenderInputs(
      defaultBackground: UiBackgroundRenderInput(
        resolvedUrl: 'https://assets.test/background.jpg',
      ),
      lesson: UiBackgroundRenderInput(
        resolvedUrl: 'https://assets.test/lesson.jpg',
      ),
      observatory: UiBackgroundRenderInput(
        resolvedUrl: 'https://assets.test/observatory.jpg',
      ),
    ),
  ),
);

void main() {
  late HttpOverrides? previousHttpOverrides;

  setUpAll(() {
    previousHttpOverrides = HttpOverrides.current;
    HttpOverrides.global = _TestImageHttpOverrides();
  });

  tearDownAll(() {
    HttpOverrides.global = previousHttpOverrides;
  });

  testWidgets('AppScaffold shell host follows route media policy', (
    tester,
  ) async {
    final router = GoRouter(
      initialLocation: RoutePath.home,
      errorBuilder: (context, state) => const NotFoundPage(),
      routes: [
        GoRoute(
          path: RoutePath.home,
          name: AppRoute.home,
          builder: (context, state) => const _RuntimePolicyTestPage(
            title: 'Home',
            bodyText: 'home-body',
          ),
        ),
        GoRoute(
          path: RoutePath.landingRoot,
          name: AppRoute.landingRoot,
          builder: (context, state) => const _RuntimePolicyTestPage(
            title: 'Landing',
            bodyText: 'landing-body',
          ),
        ),
        GoRoute(
          path: RoutePath.welcome,
          name: AppRoute.welcome,
          builder: (context, state) => const _RuntimePolicyTestPage(
            title: 'Welcome',
            bodyText: 'welcome-body',
          ),
        ),
        GoRoute(
          path: RoutePath.checkout,
          name: AppRoute.checkout,
          builder: (context, state) => const _RuntimePolicyTestPage(
            title: 'Checkout',
            bodyText: 'checkout-body',
          ),
        ),
        GoRoute(
          path: RoutePath.teacherEditor,
          name: AppRoute.teacherEditor,
          builder: (context, state) => const _RuntimePolicyTestPage(
            title: 'Editor',
            bodyText: 'editor-body',
          ),
        ),
      ],
    );
    final container = ProviderContainer(
      overrides: [
        appRenderInputsProvider.overrideWith((ref) async => _renderInputs),
        ambientMediaRuntimeAuthGateProvider.overrideWithValue(true),
        ambientMediaShellRenderBuilderProvider.overrideWithValue(
          (context, state) =>
              const Text('ambient-host', key: ValueKey('ambient-host')),
        ),
      ],
    );
    addTearDown(container.dispose);
    addTearDown(router.dispose);

    await tester.pumpWidget(
      UncontrolledProviderScope(
        container: container,
        child: MaterialApp.router(routerConfig: router),
      ),
    );
    var runtime = container.read(ambientMediaRuntimeStateProvider);
    expect(
      runtime.routePolicy.policyClass,
      RouteMediaPolicyClass.learnerPreserveRender,
    );
    expect(runtime.canRender, isTrue);
    expect(find.byType(AmbientMediaShellHost), findsOneWidget);
    expect(find.byKey(const ValueKey('ambient-host')), findsOneWidget);
    expect(find.text('home-body'), findsOneWidget);
    expect(
      find.byKey(const ValueKey('aveli-main-menu-button')),
      findsOneWidget,
    );

    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));

    expect(find.byType(AmbientMediaShellHost), findsOneWidget);
    expect(find.byKey(const ValueKey('ambient-host')), findsOneWidget);
    expect(find.text('home-body'), findsOneWidget);
    expect(container.read(ambientMediaRuntimeStateProvider).canRender, isTrue);

    router.goNamed(AppRoute.teacherEditor);
    await tester.pumpAndSettle();

    runtime = container.read(ambientMediaRuntimeStateProvider);
    expect(find.byType(AmbientMediaShellHost), findsOneWidget);
    expect(find.byKey(const ValueKey('ambient-host')), findsNothing);
    expect(find.text('editor-body'), findsOneWidget);
    expect(runtime.isSuppressed, isTrue);
    expect(runtime.canRender, isFalse);

    router.goNamed(AppRoute.landingRoot);
    await tester.pumpAndSettle();

    runtime = container.read(ambientMediaRuntimeStateProvider);
    expect(find.byType(AmbientMediaShellHost), findsOneWidget);
    expect(find.byKey(const ValueKey('ambient-host')), findsNothing);
    expect(find.text('landing-body'), findsOneWidget);
    expect(runtime.shouldDispose, isTrue);
    expect(runtime.canRender, isFalse);

    router.goNamed(AppRoute.welcome);
    await tester.pumpAndSettle();

    runtime = container.read(ambientMediaRuntimeStateProvider);
    expect(find.byType(AmbientMediaShellHost), findsOneWidget);
    expect(find.byKey(const ValueKey('ambient-host')), findsNothing);
    expect(find.text('welcome-body'), findsOneWidget);
    expect(runtime.shouldDispose, isTrue);
    expect(runtime.canRender, isFalse);

    router.goNamed(AppRoute.checkout);
    await tester.pumpAndSettle();

    runtime = container.read(ambientMediaRuntimeStateProvider);
    expect(find.byType(AmbientMediaShellHost), findsOneWidget);
    expect(find.byKey(const ValueKey('ambient-host')), findsNothing);
    expect(find.text('checkout-body'), findsOneWidget);
    expect(runtime.shouldDispose, isTrue);
    expect(runtime.canRender, isFalse);

    unawaited(router.push<void>('/unknown-runtime-surface'));
    await tester.pumpAndSettle();

    runtime = container.read(ambientMediaRuntimeStateProvider);
    expect(find.text('Sidan kunde inte hittas'), findsOneWidget);
    expect(find.byType(AmbientMediaShellHost), findsOneWidget);
    expect(find.byKey(const ValueKey('ambient-host')), findsNothing);
    expect(runtime.shouldDispose, isTrue);
    expect(runtime.canRender, isFalse);

    await tester.tap(find.byIcon(Icons.arrow_back_rounded));
    await tester.pumpAndSettle();
    expect(find.text('checkout-body'), findsOneWidget);
  });

  testWidgets('an unknown direct link has a working Back and Home', (
    tester,
  ) async {
    final router = GoRouter(
      initialLocation: '/old-bookmark',
      errorBuilder: (_, _) => const NotFoundPage(),
      routes: [
        GoRoute(
          path: RoutePath.home,
          name: AppRoute.home,
          builder: (_, _) => const Text('home-body'),
        ),
      ],
    );
    addTearDown(router.dispose);
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          appRenderInputsProvider.overrideWith((ref) async => _renderInputs),
          ambientMediaRuntimeAuthGateProvider.overrideWithValue(true),
        ],
        child: MaterialApp.router(routerConfig: router),
      ),
    );
    await tester.pumpAndSettle();

    expect(tester.takeException(), isNull);
    expect(find.text('Sidan kunde inte hittas'), findsOneWidget);
    expect(find.byKey(const ValueKey('aveli-main-menu-button')), findsNothing);
    expect(find.byTooltip('Hem'), findsOneWidget);
    expect(router.canPop(), isFalse);
    await tester.tap(find.byIcon(Icons.arrow_back_rounded));
    await tester.pumpAndSettle();
    expect(find.text('home-body'), findsOneWidget);

    router.go('/another-old-bookmark');
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('Hem'));
    await tester.pumpAndSettle();
    expect(find.text('home-body'), findsOneWidget);
  });

  testWidgets(
    'learner route body changes preserve ambient home audio session engine',
    (tester) async {
      final router = GoRouter(
        initialLocation: RoutePath.home,
        errorBuilder: (context, state) => const NotFoundPage(),
        routes: [
          GoRoute(
            path: RoutePath.home,
            name: AppRoute.home,
            builder: (context, state) => const _RuntimePolicyTestPage(
              title: 'Home',
              bodyText: 'home-body',
            ),
          ),
          GoRoute(
            path: RoutePath.profile,
            name: AppRoute.profile,
            builder: (context, state) => const _RuntimePolicyTestPage(
              title: 'Profile',
              bodyText: 'profile-body',
            ),
          ),
          GoRoute(
            path: RoutePath.teacherEditor,
            name: AppRoute.teacherEditor,
            builder: (context, state) => const _RuntimePolicyTestPage(
              title: 'Editor',
              bodyText: 'editor-body',
            ),
          ),
        ],
      );
      final engineFactory = FakeHomeAudioEngineFactory();
      final container = ProviderContainer(
        overrides: [
          appRenderInputsProvider.overrideWith((ref) async => _renderInputs),
          homeAudioEngineFactoryProvider.overrideWithValue(
            engineFactory.create,
          ),
          ambientMediaRuntimeAuthGateProvider.overrideWithValue(true),
          ambientMediaShellRenderBuilderProvider.overrideWithValue(
            (context, state) => const _SessionProbeHost(),
          ),
        ],
      );
      addTearDown(container.dispose);
      addTearDown(router.dispose);

      await tester.pumpWidget(
        UncontrolledProviderScope(
          container: container,
          child: _RuntimeBridgeHarness(router: router),
        ),
      );
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 50));

      final controller = container.read(
        homeAudioSessionControllerProvider.notifier,
      );
      await tester.runAsync(() async {
        await controller.hydrateQueue([
          _item(
            title: 'Persistent Ambient',
            mediaId: 'media-persistent',
            url: 'https://cdn.test/audio/persistent.mp3',
          ),
        ]);
        await controller.play();
      });
      await tester.pump();

      final firstEngine = engineFactory.single;
      expect(find.byKey(const ValueKey('session-probe-host')), findsOneWidget);
      expect(find.text('Persistent Ambient'), findsOneWidget);
      expect(firstEngine.playCalls, 1);
      expect(engineFactory.createCount, 1);

      router.goNamed(AppRoute.profile);
      await tester.pumpAndSettle();

      var state = container.read(homeAudioSessionControllerProvider);
      expect(find.text('profile-body'), findsOneWidget);
      expect(find.byKey(const ValueKey('session-probe-host')), findsOneWidget);
      expect(state.currentEntry?.title, 'Persistent Ambient');
      expect(state.isPlaying, isTrue);
      expect(firstEngine.disposeCalls, 0);
      expect(engineFactory.createCount, 1);

      router.goNamed(AppRoute.teacherEditor);
      await tester.pumpAndSettle();
      await tester.pump();

      state = container.read(homeAudioSessionControllerProvider);
      expect(find.text('editor-body'), findsOneWidget);
      expect(find.byKey(const ValueKey('session-probe-host')), findsNothing);
      expect(
        container.read(ambientMediaRuntimeStateProvider).isSuppressed,
        isTrue,
      );
      expect(state.playbackWanted, isFalse);
      expect(state.isPlaying, isFalse);
      expect(firstEngine.disposeCalls, 0);
      expect(engineFactory.createCount, 1);
    },
  );
}

class _RuntimePolicyTestPage extends StatelessWidget {
  const _RuntimePolicyTestPage({required this.title, required this.bodyText});

  final String title;
  final String bodyText;

  @override
  Widget build(BuildContext context) {
    return AppScaffold(
      title: title,
      neutralBackground: true,
      useBasePage: false,
      body: Center(child: Text(bodyText)),
    );
  }
}

class _RuntimeBridgeHarness extends ConsumerWidget {
  const _RuntimeBridgeHarness({required this.router});

  final GoRouter router;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    ref.watch(ambientHomeAudioRuntimeBridgeProvider);
    return MaterialApp.router(routerConfig: router);
  }
}

class _SessionProbeHost extends ConsumerWidget {
  const _SessionProbeHost();

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final session = ref.watch(homeAudioSessionControllerProvider);
    return Text(
      session.currentEntry?.title ?? 'no-session',
      key: const ValueKey('session-probe-host'),
    );
  }
}

HomeAudioFeedItem _item({
  required String title,
  required String mediaId,
  required String url,
}) {
  return HomeAudioFeedItem(
    sourceType: HomeAudioSourceType.directUpload,
    title: title,
    teacherId: 'teacher-1',
    createdAt: DateTime.utc(2026, 4, 22, 11, 0),
    media: ResolvedMediaData(
      mediaId: mediaId,
      state: 'ready',
      resolvedUrl: url,
    ),
  );
}

final Uint8List _transparentImageBytes = base64Decode(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR42mNgAAIAAAUAAen63NgAAAAASUVORK5CYII=',
);

class _TestImageHttpOverrides extends HttpOverrides {
  @override
  HttpClient createHttpClient(SecurityContext? context) => _TestHttpClient();
}

class _TestHttpClient implements HttpClient {
  @override
  bool autoUncompress = true;

  @override
  Future<HttpClientRequest> getUrl(Uri url) async => _TestHttpClientRequest();

  @override
  void close({bool force = false}) {}

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _TestHttpClientRequest implements HttpClientRequest {
  @override
  Future<HttpClientResponse> close() async => _TestHttpClientResponse();

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _TestHttpClientResponse extends Stream<List<int>>
    implements HttpClientResponse {
  @override
  int get statusCode => HttpStatus.ok;

  @override
  int get contentLength => _transparentImageBytes.length;

  @override
  bool get persistentConnection => false;

  @override
  String get reasonPhrase => 'OK';

  @override
  HttpHeaders get headers => _TestHttpHeaders();

  @override
  X509Certificate? get certificate => null;

  @override
  HttpClientResponseCompressionState get compressionState =>
      HttpClientResponseCompressionState.notCompressed;

  @override
  List<Cookie> get cookies => const [];

  @override
  Future<Socket> detachSocket() => throw UnimplementedError();

  @override
  StreamSubscription<List<int>> listen(
    void Function(List<int> event)? onData, {
    Function? onError,
    void Function()? onDone,
    bool? cancelOnError,
  }) {
    return Stream<List<int>>.value(_transparentImageBytes).listen(
      onData,
      onError: onError,
      onDone: onDone,
      cancelOnError: cancelOnError,
    );
  }

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _TestHttpHeaders implements HttpHeaders {
  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}
