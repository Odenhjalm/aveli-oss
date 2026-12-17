import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/routing/route_media_policy.dart';
import 'package:aveli/data/models/home_player_library.dart';
import 'package:aveli/features/home/application/ambient_home_audio_runtime_bridge.dart';
import 'package:aveli/features/home/application/home_audio_controller.dart';
import 'package:aveli/features/home/application/home_audio_session_controller.dart';
import 'package:aveli/features/home/data/home_audio_repository.dart';
import 'package:aveli/features/home/presentation/widgets/home_audio_section.dart';
import 'package:aveli/shared/media/ambient/ambient_media_audio_runtime_bridge.dart';
import 'package:aveli/shared/media/ambient/ambient_media_player.dart';
import 'package:aveli/shared/media/runtime/ambient_media_runtime_controller.dart';
import 'package:aveli/shared/media/runtime/ambient_media_shell_host.dart';
import 'package:aveli/shared/media/runtime/media_arbitration_controller.dart';
import 'package:aveli/shared/utils/resolved_media_contract.dart';

import '../helpers/fake_home_audio_engine.dart';

void main() {
  testWidgets('AmbientMediaPlayer renders HomeAudioSection internally', (
    tester,
  ) async {
    late final Widget rendered;

    await tester.pumpWidget(
      Builder(
        builder: (context) {
          rendered = const AmbientMediaPlayer().build(context);
          return const SizedBox.shrink();
        },
      ),
    );

    expect(rendered, isA<HomeAudioSection>());
  });

  test('main uses shell-named ambient media ownership adapters', () {
    final source = File('lib/main.dart').readAsStringSync();

    expect(source, isNot(contains('home_audio_section.dart')));
    expect(source, isNot(contains('HomeAudioSection')));
    expect(source, contains('ambient_media_player.dart'));
    expect(source, contains('const AmbientMediaPlayer()'));
    expect(source, contains('ambient_media_audio_runtime_bridge.dart'));
    expect(source, contains('ambientMediaAudioRuntimeBridgeProvider'));
    expect(source, isNot(contains('ambientHomeAudioRuntimeBridgeProvider')));
  });

  test('Home-named bridge provider remains a compatibility alias', () {
    expect(
      identical(
        ambientHomeAudioRuntimeBridgeProvider,
        ambientMediaAudioRuntimeBridgeProvider,
      ),
      isTrue,
    );
  });

  test(
    'studio/editor/admin suppress policy pauses ambient home audio without disposing engine',
    () async {
      final engineFactory = FakeHomeAudioEngineFactory();
      final container = ProviderContainer(
        overrides: [
          homeAudioEngineFactoryProvider.overrideWithValue(
            engineFactory.create,
          ),
          ambientMediaRuntimeAuthGateProvider.overrideWithValue(true),
        ],
      );
      addTearDown(container.dispose);
      final bridgeSub = container.listen<void>(
        ambientMediaAudioRuntimeBridgeProvider,
        (previous, next) {},
        fireImmediately: true,
      );
      addTearDown(bridgeSub.close);

      final runtime = container.read(
        ambientMediaRuntimeControllerProvider.notifier,
      );
      runtime.applyRoutePolicy(routeMediaLearnerPreserveRenderPolicy);
      final controller = container.read(
        homeAudioSessionControllerProvider.notifier,
      );
      await controller.hydrateQueue([
        _item(
          title: 'Ambient Track',
          mediaId: 'media-ambient',
          url: 'https://cdn.test/audio/ambient.mp3',
        ),
      ]);
      await controller.play();

      expect(
        container.read(homeAudioSessionControllerProvider).isPlaying,
        isTrue,
      );
      expect(engineFactory.createCount, 1);

      runtime.applyRoutePolicy(routeMediaStudioEditorAdminSuppressPolicy);
      await _flushAsync();

      final state = container.read(homeAudioSessionControllerProvider);
      expect(
        container.read(ambientMediaRuntimeStateProvider).isSuppressed,
        isTrue,
      );
      expect(state.playbackWanted, isFalse);
      expect(state.isPlaying, isFalse);
      expect(engineFactory.single.pauseCalls, greaterThanOrEqualTo(1));
      expect(engineFactory.single.disposeCalls, 0);
      expect(engineFactory.createCount, 1);
    },
  );

  test(
    'dispose policy clears ambient home audio session and tears down engine',
    () async {
      final engineFactory = FakeHomeAudioEngineFactory();
      final container = ProviderContainer(
        overrides: [
          homeAudioEngineFactoryProvider.overrideWithValue(
            engineFactory.create,
          ),
          ambientMediaRuntimeAuthGateProvider.overrideWithValue(true),
        ],
      );
      addTearDown(container.dispose);
      final bridgeSub = container.listen<void>(
        ambientMediaAudioRuntimeBridgeProvider,
        (previous, next) {},
        fireImmediately: true,
      );
      addTearDown(bridgeSub.close);

      final runtime = container.read(
        ambientMediaRuntimeControllerProvider.notifier,
      );
      runtime.applyRoutePolicy(routeMediaLearnerPreserveRenderPolicy);
      final controller = container.read(
        homeAudioSessionControllerProvider.notifier,
      );
      await controller.hydrateQueue([
        _item(
          title: 'Ambient Track',
          mediaId: 'media-ambient',
          url: 'https://cdn.test/audio/ambient.mp3',
        ),
      ]);
      await controller.play();
      final firstEngine = engineFactory.single;
      await _flushAsync();

      runtime.applyRoutePolicy(routeMediaUnknownDisposePolicy);
      await _flushAsync();

      expect(
        container.read(ambientMediaRuntimeStateProvider).shouldDispose,
        isTrue,
      );
      expect(firstEngine.pauseCalls, greaterThanOrEqualTo(1));
      expect(firstEngine.disposeCalls, 1);
      expect(engineFactory.createCount, 1);

      final resetState = container.read(homeAudioSessionControllerProvider);
      expect(engineFactory.createCount, 1);
      expect(resetState.hasQueue, isFalse);
      expect(resetState.playbackWanted, isFalse);
    },
  );

  test(
    'higher-priority lesson media claim pauses ambient without auto-resume',
    () async {
      final engineFactory = FakeHomeAudioEngineFactory();
      final container = ProviderContainer(
        overrides: [
          homeAudioEngineFactoryProvider.overrideWithValue(
            engineFactory.create,
          ),
          ambientMediaRuntimeAuthGateProvider.overrideWithValue(true),
        ],
      );
      addTearDown(container.dispose);
      final bridgeSub = container.listen<void>(
        ambientMediaAudioRuntimeBridgeProvider,
        (previous, next) {},
        fireImmediately: true,
      );
      addTearDown(bridgeSub.close);

      container
          .read(ambientMediaRuntimeControllerProvider.notifier)
          .applyRoutePolicy(routeMediaLearnerPreserveRenderPolicy);
      final controller = container.read(
        homeAudioSessionControllerProvider.notifier,
      );
      await controller.hydrateQueue([
        _item(
          title: 'Ambient Track',
          mediaId: 'media-ambient',
          url: 'https://cdn.test/audio/ambient.mp3',
        ),
      ]);
      await controller.play();
      expect(
        container.read(homeAudioSessionControllerProvider).isPlaying,
        isTrue,
      );

      container
          .read(mediaArbitrationControllerProvider.notifier)
          .acquireClaim(
            id: 'lesson-audio-claim',
            domain: MediaPlaybackDomain.lessonAudio,
            owner: 'test-lesson',
          );
      await _flushAsync();

      var runtime = container.read(ambientMediaRuntimeStateProvider);
      var session = container.read(homeAudioSessionControllerProvider);
      expect(runtime.isSuspended, isTrue);
      expect(session.playbackWanted, isFalse);
      expect(session.isPlaying, isFalse);

      container
          .read(mediaArbitrationControllerProvider.notifier)
          .releaseClaim('lesson-audio-claim');
      await _flushAsync();

      runtime = container.read(ambientMediaRuntimeStateProvider);
      session = container.read(homeAudioSessionControllerProvider);
      expect(runtime.canPlayAmbient, isTrue);
      expect(session.playbackWanted, isFalse);
      expect(session.isPlaying, isFalse);
    },
  );

  group('ambient runtime contradiction', () {
    test('C4a · equal runtime states do not notify', () {
      const first = AmbientMediaRuntimeState(
        routePolicy: routeMediaLearnerPreserveRenderPolicy,
        arbitrationPermission: AmbientPlaybackPermission.allowed,
        authAllowsRuntime: true,
        authResetEpoch: 3,
      );
      const second = AmbientMediaRuntimeState(
        routePolicy: routeMediaLearnerPreserveRenderPolicy,
        arbitrationPermission: AmbientPlaybackPermission.allowed,
        authAllowsRuntime: true,
        authResetEpoch: 3,
      );
      expect(first, equals(second));
      expect(first.hashCode, equals(second.hashCode));

      const differentEpoch = AmbientMediaRuntimeState(
        routePolicy: routeMediaLearnerPreserveRenderPolicy,
        arbitrationPermission: AmbientPlaybackPermission.allowed,
        authAllowsRuntime: true,
        authResetEpoch: 4,
      );
      const differentAuth = AmbientMediaRuntimeState(
        routePolicy: routeMediaLearnerPreserveRenderPolicy,
        arbitrationPermission: AmbientPlaybackPermission.allowed,
        authAllowsRuntime: false,
        authResetEpoch: 3,
      );
      const differentPolicy = AmbientMediaRuntimeState(
        routePolicy: routeMediaUnknownDisposePolicy,
        arbitrationPermission: AmbientPlaybackPermission.allowed,
        authAllowsRuntime: true,
        authResetEpoch: 3,
      );
      const differentArbitration = AmbientMediaRuntimeState(
        routePolicy: routeMediaLearnerPreserveRenderPolicy,
        arbitrationPermission: AmbientPlaybackPermission.suspended,
        authAllowsRuntime: true,
        authResetEpoch: 3,
      );
      expect(first, isNot(equals(differentEpoch)));
      expect(first, isNot(equals(differentAuth)));
      expect(first, isNot(equals(differentPolicy)));
      expect(first, isNot(equals(differentArbitration)));

      final container = ProviderContainer(
        overrides: [ambientMediaRuntimeAuthGateProvider.overrideWithValue(true)],
      );
      addTearDown(container.dispose);
      final runtime = container.read(
        ambientMediaRuntimeControllerProvider.notifier,
      );
      runtime.applyRoutePolicy(routeMediaLearnerPreserveRenderPolicy);

      var notifications = 0;
      final sub = container.listen<AmbientMediaRuntimeState>(
        ambientMediaRuntimeStateProvider,
        (previous, next) => notifications += 1,
      );
      addTearDown(sub.close);

      container
          .read(mediaArbitrationControllerProvider.notifier)
          .acquireClaim(
            id: 'ambient-self-claim',
            domain: MediaPlaybackDomain.ambientSession,
            owner: 'test-ambient',
          );
      container
          .read(mediaArbitrationControllerProvider.notifier)
          .releaseClaim('ambient-self-claim');
      expect(
        notifications,
        0,
        reason: 'recomputation onto an equal value must not notify',
      );
    });

    testWidgets(
      'C4b · an auth flap on an unchanged route restores that route policy',
      (tester) async {
        final container = ProviderContainer(
          overrides: [
            ambientMediaRuntimeAuthGateProvider.overrideWithValue(true),
          ],
        );
        addTearDown(container.dispose);

        final router = GoRouter(
          initialLocation: '/',
          routes: [
            GoRoute(
              path: '/',
              name: 'home',
              builder: (context, state) => const AmbientMediaRoutePolicySync(
                child: SizedBox.shrink(),
              ),
            ),
          ],
        );
        addTearDown(router.dispose);

        await tester.pumpWidget(
          UncontrolledProviderScope(
            container: container,
            child: MaterialApp.router(routerConfig: router),
          ),
        );
        await tester.pumpAndSettle();

        expect(
          container.read(ambientMediaRuntimeControllerProvider).routePolicy,
          routeMediaLearnerPreserveRenderPolicy,
          reason: 'precondition: Home resolves to a preserve policy',
        );

        container
            .read(ambientMediaRuntimeControllerProvider.notifier)
            .disposeForAuthLoss();
        await tester.pumpAndSettle();

        expect(
          container.read(ambientMediaRuntimeControllerProvider).routePolicy,
          routeMediaLearnerPreserveRenderPolicy,
          reason:
              'the current route policy must be re-applied without navigating',
        );
        expect(
          container.read(ambientMediaRuntimeControllerProvider).authResetEpoch,
          1,
          reason: 'the reset itself still happened and is still observable',
        );
      },
    );

    testWidgets(
      'C4c · a reset landing after activation still ends with a non-empty queue',
      (tester) async {
        final engineFactory = FakeHomeAudioEngineFactory();
        final container = ProviderContainer(
          overrides: [
            homeAudioEngineFactoryProvider.overrideWithValue(
              engineFactory.create,
            ),
            ambientMediaRuntimeAuthGateProvider.overrideWithValue(true),
            homeAudioProvider.overrideWith(_StubHomeAudioController.new),
          ],
        );
        addTearDown(container.dispose);

        container
            .read(ambientMediaRuntimeControllerProvider.notifier)
            .applyRoutePolicy(routeMediaLearnerPreserveRenderPolicy);

        await tester.pumpWidget(
          UncontrolledProviderScope(
            container: container,
            child: const MaterialApp(
              home: Scaffold(body: HomeAudioSection()),
            ),
          ),
        );
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 50));

        expect(
          container.read(homeAudioSessionControllerProvider).queue,
          isNotEmpty,
          reason: 'precondition: the section activated a queue',
        );

        await container
            .read(homeAudioSessionControllerProvider.notifier)
            .resetSession(adoptStaged: false);
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 50));

        expect(
          container.read(homeAudioSessionControllerProvider).queue,
          isNotEmpty,
          reason:
              'section visible + snapshot with ready items => non-empty queue',
        );
      },
    );
  });
}

class _StubHomeAudioController extends AutoDisposeAsyncNotifier<HomeAudioState>
    implements HomeAudioController {
  @override
  Future<HomeAudioState> build() async {
    return HomeAudioState(
      items: <HomeAudioFeedItem>[
        _item(
          title: 'Ambient Track',
          mediaId: 'media-ambient',
          url: 'https://cdn.test/audio/ambient.mp3',
        ),
      ],
      homeplayerLogo: const HomePlayerLogoSet(
        closed: HomePlayerLogoAsset(
          assetKey: 'homeplayer_logo_closed',
          resolvedUrl: '',
        ),
        open: HomePlayerLogoAsset(
          assetKey: 'homeplayer_logo_open',
          resolvedUrl: '',
        ),
      ),
      textBundle: const HomePlayerTextBundle(),
    );
  }

  @override
  Future<void> refresh({bool silent = false}) async {}

  @override
  dynamic noSuchMethod(Invocation invocation) =>
      super.noSuchMethod(invocation);
}

Future<void> _flushAsync() async {
  await Future<void>.delayed(Duration.zero);
  await Future<void>.delayed(Duration.zero);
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
