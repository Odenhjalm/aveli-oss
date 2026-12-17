import 'dart:async';
import 'dart:io';

import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_manifest.dart';
import 'package:aveli/core/routing/route_media_policy.dart';
import 'package:aveli/features/classrooms/presentation/replay_player_surface_io.dart';
import 'package:aveli/features/home/application/ambient_home_audio_runtime_bridge.dart';
import 'package:aveli/features/home/application/home_audio_session_controller.dart';
import 'package:aveli/features/home/data/home_audio_repository.dart';
import 'package:aveli/shared/media/runtime/ambient_media_runtime_controller.dart';
import 'package:aveli/shared/media/runtime/ambient_media_shell_host.dart';
import 'package:aveli/shared/media/runtime/media_arbitration_controller.dart';
import 'package:aveli/shared/utils/media_kit_support.dart';
import 'package:aveli/shared/utils/resolved_media_contract.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';
// ignore: depend_on_referenced_packages
import 'package:video_player_platform_interface/video_player_platform_interface.dart';

import '../features/widget_screenshots/iphone_widget_screenshot_test_helpers.dart'
    show TestImageHttpOverrides, appShellTestOverrides;
import '../helpers/fake_home_audio_engine.dart';

const _hostKey = ValueKey('learner-ambient-host');
const _position = Duration(seconds: 42);
final _track = HomeAudioFeedItem(
  sourceType: HomeAudioSourceType.directUpload,
  title: 'Persistent ambient',
  teacherId: 'fixture-teacher',
  createdAt: DateTime.utc(2026, 10, 18),
  media: const ResolvedMediaData(
    mediaId: 'persistent-ambient',
    state: 'ready',
    resolvedUrl: 'https://assets.test/persistent-ambient.mp3',
  ),
);

void main() {
  late HttpOverrides? previousOverrides;
  setUpAll(() {
    previousOverrides = HttpOverrides.current;
    HttpOverrides.global = TestImageHttpOverrides();
  });
  tearDownAll(() => HttpOverrides.global = previousOverrides);
  setUp(clearAmbientMediaRuntimeInitialRoutePolicySeed);
  tearDown(clearAmbientMediaRuntimeInitialRoutePolicySeed);

  testWidgets(
    'every learner-preserve route retains the active ambient engine',
    (tester) async {
      final harness = await _mount(tester, AppRoute.home);
      final engine = await _play(tester, harness);
      final learnerRoutes = routeMediaPolicyByRouteName.entries.where(
        (entry) => entry.value.preservesPlayback,
      );

      for (final entry in learnerRoutes) {
        _navigate(harness.router, entry.key);
        await tester.pumpAndSettle();
        expect(find.text('Page ${entry.key}'), findsOneWidget);
        expect(find.byKey(_hostKey), findsOneWidget, reason: entry.key);
        final runtime = harness.container.read(
          ambientMediaRuntimeStateProvider,
        );
        expect(runtime.routePolicy, entry.value, reason: entry.key);
        expect(runtime.canPlayAmbient, isTrue, reason: entry.key);
        _expectPlaying(harness, engine);
      }
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('classroom MaterialPageRoute push and pop retain ambient audio', (
    tester,
  ) async {
    final harness = await _mount(tester, AppRoute.classroom);
    final engine = await _play(tester, harness);
    await tester.tap(find.text('Open local detail'));
    await tester.pumpAndSettle();
    expect(find.text('Page local detail'), findsOneWidget);
    expect(find.byKey(_hostKey), findsOneWidget);
    _expectPlaying(harness, engine);

    await tester.tap(find.text('Close local detail'));
    await tester.pumpAndSettle();
    expect(find.text('Page ${AppRoute.classroom}'), findsOneWidget);
    _expectPlaying(harness, engine);
    expect(tester.takeException(), isNull);
  });

  testWidgets('native replay pauses ambient and preserves manual resume', (
    tester,
  ) async {
    debugMediaKitVideoEnabledOverride = false;
    addTearDown(() => debugMediaKitVideoEnabledOverride = null);
    final originalPlatform = VideoPlayerPlatform.instance;
    VideoPlayerPlatform.instance = _ReplayVideoPlatform();
    addTearDown(() => VideoPlayerPlatform.instance = originalPlatform);
    final harness = await _mount(tester, AppRoute.classroom);
    final engine = await _play(tester, harness);
    await tester.tap(find.text('Open replay'));
    await tester.pumpAndSettle();

    expect(find.byType(ReplayPlayerSurface), findsOneWidget);
    expect(find.byKey(_hostKey), findsOneWidget);
    expect(
      harness.container
          .read(mediaArbitrationControllerProvider)
          .activeClaim
          ?.domain,
      MediaPlaybackDomain.inlineMedia,
    );
    expect(
      harness.container.read(ambientMediaRuntimeStateProvider).isSuspended,
      isTrue,
    );
    _expectRetained(harness, engine);
    expect(
      harness.container.read(homeAudioSessionControllerProvider).isPlaying,
      isFalse,
    );
    expect(engine.pauseCalls, greaterThanOrEqualTo(1));
    expect(engine.playCalls, 1);

    await tester.tap(find.text('Close local detail'));
    await tester.pumpAndSettle();
    expect(
      harness.container.read(mediaArbitrationControllerProvider).claims,
      isEmpty,
    );
    expect(
      harness.container.read(ambientMediaRuntimeStateProvider).canPlayAmbient,
      isTrue,
    );
    _expectRetained(harness, engine);
    expect(
      harness.container.read(homeAudioSessionControllerProvider).isPlaying,
      isFalse,
    );
    expect(engine.playCalls, 1, reason: 'releasing video must not auto-resume');

    await tester.tap(find.text('Resume ambient'));
    await tester.pump();
    _expectRetained(harness, engine);
    expect(
      harness.container.read(homeAudioSessionControllerProvider).isPlaying,
      isTrue,
    );
    expect(engine.playCalls, 2);
    expect(tester.takeException(), isNull);
  });

  for (final route in [
    AppRoute.teacherEditor,
    AppRoute.checkout,
    AppRoute.landingRoot,
  ]) {
    testWidgets('$route keeps its suppression or disposal boundary', (
      tester,
    ) async {
      final harness = await _mount(tester, AppRoute.home);
      final engine = await _play(tester, harness);
      _navigate(harness.router, route);
      await tester.pumpAndSettle();

      final expected = routeMediaPolicyByRouteName[route]!;
      final runtime = harness.container.read(ambientMediaRuntimeStateProvider);
      expect(runtime.routePolicy, expected);
      expect(runtime.canRender, isFalse);
      expect(find.byKey(_hostKey), findsNothing);
      expect(
        harness.container.read(homeAudioSessionControllerProvider).isPlaying,
        isFalse,
      );
      expect(engine.disposeCalls, expected.disposesAmbient ? 1 : 0);
      expect(engine.pauseCalls, greaterThanOrEqualTo(1));
      expect(harness.factory.createCount, 1);
      expect(tester.takeException(), isNull);
    });
  }

  testWidgets('a surface without a router remains fail-closed', (tester) async {
    final factory = FakeHomeAudioEngineFactory();
    final container = _container(factory);
    addTearDown(container.dispose);
    container
        .read(ambientMediaRuntimeControllerProvider.notifier)
        .applyRouteName(AppRoute.home);
    await tester.pumpWidget(
      UncontrolledProviderScope(
        container: container,
        child: const _BridgeApp(),
      ),
    );
    await tester.pumpAndSettle();
    final runtime = container.read(ambientMediaRuntimeStateProvider);
    expect(runtime.routePolicy, routeMediaUnknownDisposePolicy);
    expect(runtime.shouldDispose, isTrue);
    expect(find.byKey(_hostKey), findsNothing);
    expect(factory.createCount, 0);
    expect(tester.takeException(), isNull);
  });
}

typedef _Harness = ({
  ProviderContainer container,
  GoRouter router,
  FakeHomeAudioEngineFactory factory,
});

ProviderContainer _container(FakeHomeAudioEngineFactory factory) =>
    ProviderContainer(
      overrides: [
        ...appShellTestOverrides(),
        homeAudioEngineFactoryProvider.overrideWithValue(factory.create),
        ambientMediaRuntimeAuthGateProvider.overrideWithValue(true),
        ambientMediaShellRenderBuilderProvider.overrideWithValue(
          (context, state) => const _AmbientProbe(key: _hostKey),
        ),
      ],
    );

Future<_Harness> _mount(WidgetTester tester, String initialRoute) async {
  final names = {
    for (final entry in routeMediaPolicyByRouteName.entries)
      if (entry.value.preservesPlayback) entry.key,
    AppRoute.teacherEditor,
    AppRoute.checkout,
    AppRoute.landingRoot,
  };
  final router = GoRouter(
    initialLocation: _location(initialRoute),
    routes: [
      for (final entry in routeManifest.where(
        (entry) => names.contains(entry.name),
      ))
        GoRoute(
          name: entry.name,
          path: entry.path,
          builder: (context, state) => _PolicyPage(name: state.name!),
        ),
    ],
  );
  final factory = FakeHomeAudioEngineFactory();
  final container = _container(factory);
  addTearDown(container.dispose);
  addTearDown(router.dispose);
  container
      .read(ambientMediaRuntimeControllerProvider.notifier)
      .applyRouteName(initialRoute);
  await tester.pumpWidget(
    UncontrolledProviderScope(
      container: container,
      child: _BridgeApp(router: router),
    ),
  );
  await tester.pumpAndSettle();
  return (container: container, router: router, factory: factory);
}

String _location(String route) => routeManifest
    .singleWhere((entry) => entry.name == route)
    .path
    .replaceAll(RegExp(r':[A-Za-z0-9_]+'), 'fixture');

void _navigate(GoRouter router, String route) => router.go(_location(route));

Future<FakeHomeAudioEngine> _play(WidgetTester tester, _Harness harness) async {
  final controller = harness.container.read(
    homeAudioSessionControllerProvider.notifier,
  );
  await tester.runAsync(() async {
    await controller.hydrateQueue([_track]);
    await controller.play();
  });
  final engine = harness.factory.single;
  engine.emitProgress(_position);
  await tester.pump();
  _expectPlaying(harness, engine);
  return engine;
}

void _expectPlaying(_Harness harness, FakeHomeAudioEngine engine) {
  _expectRetained(harness, engine);
  expect(engine.playCalls, 1);
  expect(engine.pauseCalls, 0);
  expect(
    harness.container.read(homeAudioSessionControllerProvider).isPlaying,
    isTrue,
  );
}

void _expectRetained(_Harness harness, FakeHomeAudioEngine engine) {
  expect(harness.factory.createCount, 1);
  expect(engine.loadedUrls, hasLength(1));
  expect(engine.disposeCalls, 0);
  expect(engine.currentPosition, _position);
  final session = harness.container.read(homeAudioSessionControllerProvider);
  expect(session.currentEntry?.mediaId, 'persistent-ambient');
  expect(session.position, _position);
}

class _AmbientProbe extends ConsumerWidget {
  const _AmbientProbe({super.key});

  @override
  Widget build(BuildContext context, WidgetRef ref) => TextButton(
    onPressed: ref.watch(ambientMediaRuntimeStateProvider).canPlayAmbient
        ? () => unawaited(
            ref.read(homeAudioSessionControllerProvider.notifier).play(),
          )
        : null,
    child: const Text('Resume ambient'),
  );
}

class _BridgeApp extends ConsumerWidget {
  const _BridgeApp({this.router});
  final GoRouter? router;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    ref.watch(ambientHomeAudioRuntimeBridgeProvider);
    return router == null
        ? const MaterialApp(home: _PolicyPage(name: 'unrouted'))
        : MaterialApp.router(routerConfig: router);
  }
}

class _PolicyPage extends StatelessWidget {
  const _PolicyPage({required this.name, this.replay = false});
  final String name;
  final bool replay;

  @override
  Widget build(BuildContext context) => AppScaffold(
    title: name,
    neutralBackground: true,
    useBasePage: false,
    showHomeAction: false,
    disableBack: true,
    body: Center(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          Text('Page $name'),
          if (replay)
            SizedBox(
              width: 280,
              height: 180,
              child: ReplayPlayerSurface(
                playbackUri: Uri.parse('https://fixture.invalid/replay.m3u8'),
                title: 'Fixture replay',
              ),
            ),
          if (name == AppRoute.classroom)
            for (final withReplay in [false, true])
              TextButton(
                onPressed: () => unawaited(
                  Navigator.of(context).push<void>(
                    MaterialPageRoute<void>(
                      builder: (_) =>
                          _PolicyPage(name: 'local detail', replay: withReplay),
                    ),
                  ),
                ),
                child: Text(withReplay ? 'Open replay' : 'Open local detail'),
              ),
          if (name == 'local detail')
            TextButton(
              onPressed: () => Navigator.of(context).pop(),
              child: const Text('Close local detail'),
            ),
        ],
      ),
    ),
  );
}

class _ReplayVideoPlatform extends VideoPlayerPlatform {
  final _events = <int, StreamController<VideoEvent>>{};
  int _nextId = 0;

  @override
  Future<void> init() async {}

  @override
  Future<int?> createWithOptions(VideoCreationOptions options) async {
    final id = ++_nextId;
    final events = StreamController<VideoEvent>();
    _events[id] = events;
    scheduleMicrotask(
      () => events.add(
        VideoEvent(
          eventType: VideoEventType.initialized,
          duration: const Duration(minutes: 2),
          size: const Size(1280, 720),
        ),
      ),
    );
    return id;
  }

  @override
  Stream<VideoEvent> videoEventsFor(int playerId) => _events[playerId]!.stream;

  @override
  Future<void> play(int playerId) async => _events[playerId]?.add(
    VideoEvent(eventType: VideoEventType.isPlayingStateUpdate, isPlaying: true),
  );

  @override
  Future<void> pause(int playerId) async => _events[playerId]?.add(
    VideoEvent(
      eventType: VideoEventType.isPlayingStateUpdate,
      isPlaying: false,
    ),
  );

  @override
  Future<void> dispose(int playerId) async {
    await _events.remove(playerId)?.close();
  }

  @override
  Future<Duration> getPosition(int playerId) async => Duration.zero;
  @override
  Future<void> seekTo(int playerId, Duration position) async {}
  @override
  Future<void> setLooping(int playerId, bool looping) async {}
  @override
  Future<void> setVolume(int playerId, double volume) async {}
  @override
  Future<void> setPlaybackSpeed(int playerId, double speed) async {}
  @override
  Future<void> setMixWithOthers(bool mixWithOthers) async {}
  @override
  Widget buildViewWithOptions(VideoViewOptions options) =>
      const SizedBox.expand();
}
