import 'dart:async';

import 'package:aveli/core/bootstrap/boot_palette.dart';
import 'package:aveli/core/bootstrap/effects_policy.dart';
import 'package:aveli/core/bootstrap/native_boot_surface.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
// ignore: depend_on_referenced_packages
import 'package:video_player_platform_interface/video_player_platform_interface.dart';

class _BootVideoPlatform extends VideoPlayerPlatform {
  final sources = <DataSource>[];
  final streams = <int, StreamController<VideoEvent>>{};
  final disposed = <int>[];
  final cancelled = <int>[];
  final volumes = <double>[];
  final loops = <bool>[];
  final played = <int>[];
  var position = Duration.zero;

  @override
  Future<void> init() async {}

  @override
  Future<int?> createWithOptions(VideoCreationOptions options) async {
    sources.add(options.dataSource);
    final id = sources.length;
    streams[id] = StreamController<VideoEvent>(
      onCancel: () => cancelled.add(id),
    );
    return id;
  }

  @override
  Stream<VideoEvent> videoEventsFor(int playerId) => streams[playerId]!.stream;

  void initializePlayer(int id) => streams[id]!.add(
    VideoEvent(
      eventType: VideoEventType.initialized,
      duration: const Duration(milliseconds: 2800),
      size: const Size(760, 760),
    ),
  );

  @override
  Future<void> dispose(int playerId) async {
    disposed.add(playerId);
    await streams.remove(playerId)?.close();
  }

  @override
  Future<void> play(int playerId) async => played.add(playerId);

  @override
  Future<void> pause(int playerId) async {}

  @override
  Future<Duration> getPosition(int playerId) async => position;

  @override
  Future<void> seekTo(int playerId, Duration position) async {}

  @override
  Future<void> setLooping(int playerId, bool looping) async =>
      loops.add(looping);

  @override
  Future<void> setVolume(int playerId, double volume) async =>
      volumes.add(volume);

  @override
  Future<void> setPlaybackSpeed(int playerId, double speed) async {}

  @override
  Future<void> setMixWithOthers(bool mixWithOthers) async {}

  @override
  Widget buildViewWithOptions(VideoViewOptions options) =>
      const SizedBox.expand(key: ValueKey('native-video-texture'));
}

Future<void> _flushDecoderDisposal(WidgetTester tester) async {
  await tester.runAsync(() => Future<void>.delayed(Duration.zero));
  await tester.pump();
}

void main() {
  late VideoPlayerPlatform original;
  late _BootVideoPlatform platform;
  late ValueNotifier<bool> failed, destination;
  late ValueNotifier<Widget?> application;

  setUp(() {
    original = VideoPlayerPlatform.instance;
    platform = _BootVideoPlatform();
    VideoPlayerPlatform.instance = platform;
    failed = ValueNotifier(false);
    destination = ValueNotifier(false);
    application = ValueNotifier(null);
  });
  tearDown(() {
    VideoPlayerPlatform.instance = original;
    failed.dispose();
    destination.dispose();
    application.dispose();
  });

  Widget host({EffectsPolicy policy = EffectsPolicy.full}) => NativeBootSurface(
    application: application,
    failed: failed,
    destinationPainted: destination,
    effectsPolicy: policy,
  );
  Finder getPoster(Brightness brightness) => find.byWidgetPredicate(
    (widget) =>
        widget is Image &&
        widget.image is AssetImage &&
        (widget.image as AssetImage).assetName ==
            'assets/brand/aveli-boot-start-${brightness.name}.png',
  );
  final texture = find.byKey(const ValueKey('native-video-texture'));
  final page = find.byKey(const ValueKey('real-app'));
  Future<void> position(WidgetTester tester, int ms) async {
    platform.position = Duration(milliseconds: ms);
    await tester.pump(const Duration(milliseconds: 120));
    await tester.pump();
  }

  Future<void> complete(WidgetTester tester) async {
    platform.streams[1]!.add(VideoEvent(eventType: VideoEventType.completed));
    await tester.pump();
    await tester.pump();
  }

  Future<void> finishFade(WidgetTester tester) async {
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 180));
    await tester.pump();
    await _flushDecoderDisposal(tester);
  }

  testWidgets(
    'fast painted page mounts behind one full muted intro and fading last texture',
    (tester) async {
      var taps = 0;
      await tester.pumpWidget(host());
      expect(getPoster(Brightness.light), findsOneWidget);
      expect(find.byType(BootLogo), findsNothing);
      expect(
        platform.sources.single.asset,
        BootPalette.videoAsset(Brightness.light),
      );
      application.value = Semantics(
        label: 'Testdestination',
        child: GestureDetector(
          key: const ValueKey('real-app'),
          behavior: HitTestBehavior.opaque,
          onTap: () => taps++,
        ),
      );
      await tester.pump();
      destination.value = true;
      await tester.pump();
      expect(page, findsOneWidget);
      final exclusion = tester.widget<ExcludeSemantics>(
        find.ancestor(of: page, matching: find.byType(ExcludeSemantics)).first,
      );
      expect(exclusion.excluding, isTrue);
      await tester.tapAt(tester.getCenter(page));
      expect(taps, 0);
      platform.initializePlayer(1);
      await tester.pump();
      expect(platform.played, [1]);
      expect(platform.volumes, everyElement(0));
      expect(platform.loops, everyElement(false));
      await position(tester, 1100);
      await position(tester, 1680);
      await position(tester, 2020);
      expect(texture, findsOneWidget);
      expect(find.byType(BootLogo), findsNothing);
      await complete(tester);
      await tester.pump(const Duration(milliseconds: 70));
      expect(
        texture,
        findsOneWidget,
        reason: 'keep the actual final video frame during fade',
      );
      expect(platform.disposed, isEmpty);
      await finishFade(tester);
      expect(texture, findsNothing);
      expect(getPoster(Brightness.light), findsNothing);
      expect(page, findsOneWidget);
      expect(platform.disposed, [1]);
      await tester.tapAt(tester.getCenter(page));
      expect(taps, 1);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'slow startup holds the glass before the catch-light then continues forward once',
    (tester) async {
      tester.platformDispatcher.platformBrightnessTestValue = Brightness.dark;
      addTearDown(tester.platformDispatcher.clearPlatformBrightnessTestValue);
      await tester.pumpWidget(host());
      expect(getPoster(Brightness.dark), findsOneWidget);
      platform.initializePlayer(1);
      await tester.pump();
      await position(tester, 1120);
      await tester.pump(const Duration(milliseconds: 550));
      final transform = tester.widget<Transform>(find.byType(Transform).first);
      expect(transform.transform.storage[0], greaterThan(1));
      await tester.pump(const Duration(seconds: 5));
      expect(texture, findsOneWidget);
      expect(platform.disposed, isEmpty);
      expect(platform.played, [1]);
      application.value = const SizedBox.expand(key: ValueKey('real-app'));
      await tester.pump();
      destination.value = true;
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 150));
      await tester.pump();
      expect(platform.played, [1, 1]);
      expect(platform.sources, hasLength(1));
      await position(tester, 1660);
      await position(tester, 2020);
      await complete(tester);
      await finishFade(tester);
      expect(getPoster(Brightness.dark), findsNothing);
      expect(platform.disposed, [1]);
      expect(page, findsOneWidget);
      expect(tester.takeException(), isNull);
    },
  );

  for (final initialized in [false, true]) {
    testWidgets(
      'ready page survives ${initialized ? 'stalled media clock' : 'decoder never initializing'}',
      (tester) async {
        await tester.pumpWidget(host());
        if (initialized) {
          platform.initializePlayer(1);
          await tester.pump();
        }
        application.value = const SizedBox.expand(key: ValueKey('real-app'));
        await tester.pump();
        destination.value = true;
        await tester.pump(const Duration(milliseconds: 2100));
        await finishFade(tester);
        expect(getPoster(Brightness.light), findsNothing);
        expect(page, findsOneWidget);
        expect(platform.disposed, [1]);
        expect(tester.takeException(), isNull);
      },
    );
  }

  testWidgets(
    'slow but advancing media cannot indefinitely cover a painted destination',
    (tester) async {
      await tester.pumpWidget(host());
      platform.initializePlayer(1);
      await tester.pump();
      await position(tester, 100);
      application.value = const SizedBox.expand(key: ValueKey('real-app'));
      await tester.pump();
      destination.value = true;
      await tester.pump();
      for (var second = 0; second < 5; second++) {
        platform.position += const Duration(milliseconds: 1);
        await tester.pump(const Duration(seconds: 1));
        await tester.pump();
        expect(texture, findsOneWidget);
        expect(platform.disposed, isEmpty);
      }
      await finishFade(tester);
      expect(page, findsOneWidget);
      expect(texture, findsNothing);
      expect(platform.disposed, [1]);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'reduced motion and safe effects keep poster and release on ready',
    (tester) async {
      tester.platformDispatcher.accessibilityFeaturesTestValue =
          const FakeAccessibilityFeatures(disableAnimations: true);
      addTearDown(
        tester.platformDispatcher.clearAccessibilityFeaturesTestValue,
      );
      await tester.pumpWidget(host());
      expect(platform.sources, isEmpty);
      expect(getPoster(Brightness.light), findsOneWidget);
      application.value = const SizedBox.expand(key: ValueKey('real-app'));
      destination.value = true;
      await tester.pump();
      expect(getPoster(Brightness.light), findsNothing);
      expect(page, findsOneWidget);
      await tester.pumpWidget(const SizedBox());
      destination.value = false;
      tester.platformDispatcher.clearAccessibilityFeaturesTestValue();
      await tester.pumpWidget(host(policy: EffectsPolicy.safe));
      expect(platform.sources, isEmpty);
      expect(getPoster(Brightness.light), findsOneWidget);
    },
  );

  testWidgets(
    'theme change and background do not replay or expose the old theme',
    (tester) async {
      tester.platformDispatcher.platformBrightnessTestValue = Brightness.light;
      addTearDown(tester.platformDispatcher.clearPlatformBrightnessTestValue);
      await tester.pumpWidget(host());
      platform.initializePlayer(1);
      await tester.pump();
      await position(tester, 200);
      tester.platformDispatcher.platformBrightnessTestValue = Brightness.dark;
      await tester.pump();
      await _flushDecoderDisposal(tester);
      expect(platform.disposed, [1]);
      expect(texture, findsNothing);
      expect(getPoster(Brightness.dark), findsOneWidget);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.inactive);
      tester.binding.handleAppLifecycleStateChanged(AppLifecycleState.resumed);
      await tester.pump();
      expect(platform.sources, hasLength(1));
      application.value = const SizedBox.expand(key: ValueKey('real-app'));
      destination.value = true;
      await finishFade(tester);
      expect(page, findsOneWidget);
      expect(getPoster(Brightness.dark), findsNothing);
    },
  );

  testWidgets(
    'media failure preserves poster, long stall and actual initialization failure remain legible',
    (tester) async {
      await tester.pumpWidget(host());
      platform.streams[1]!.addError(
        PlatformException(code: 'decoder', message: 'unavailable'),
      );
      await tester.pump();
      await _flushDecoderDisposal(tester);
      expect(platform.disposed, [1]);
      expect(getPoster(Brightness.light), findsOneWidget);
      await tester.pump(const Duration(seconds: 60));
      expect(find.textContaining('Starten tar längre tid'), findsOneWidget);
      failed.value = true;
      await tester.pump();
      expect(
        find.textContaining('Det gick inte att starta Aveli.'),
        findsOneWidget,
      );
      expect(tester.takeException(), isNull);
    },
  );
}
