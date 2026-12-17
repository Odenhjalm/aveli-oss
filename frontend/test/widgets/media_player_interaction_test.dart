import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
// ignore: depend_on_referenced_packages
import 'package:video_player_platform_interface/video_player_platform_interface.dart';

import 'package:aveli/shared/utils/video_playback_source.dart';
import 'package:aveli/shared/widgets/media_player.dart';

class _FakeVideoPlayerPlatform extends VideoPlayerPlatform {
  final Map<int, StreamController<VideoEvent>> _streams =
      <int, StreamController<VideoEvent>>{};
  final List<DataSource> dataSources = <DataSource>[];
  int _nextPlayerId = 1;

  @override
  Future<void> init() async {}

  @override
  Future<int?> create(DataSource dataSource) {
    return createWithOptions(
      VideoCreationOptions(
        dataSource: dataSource,
        viewType: VideoViewType.textureView,
      ),
    );
  }

  @override
  Future<int?> createWithOptions(VideoCreationOptions options) async {
    dataSources.add(options.dataSource);
    final playerId = _nextPlayerId++;
    final stream = StreamController<VideoEvent>();
    _streams[playerId] = stream;
    scheduleMicrotask(() {
      stream.add(
        VideoEvent(
          eventType: VideoEventType.initialized,
          duration: const Duration(seconds: 12),
          size: const Size(1280, 720),
        ),
      );
      stream.add(
        VideoEvent(
          eventType: VideoEventType.isPlayingStateUpdate,
          isPlaying: false,
        ),
      );
    });
    return playerId;
  }

  @override
  Stream<VideoEvent> videoEventsFor(int playerId) {
    return _streams[playerId]!.stream;
  }

  @override
  Future<void> dispose(int playerId) async {
    await _streams.remove(playerId)?.close();
  }

  @override
  Future<void> play(int playerId) async {}

  @override
  Future<void> pause(int playerId) async {}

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
  Widget buildView(int playerId) => const SizedBox.expand();

  @override
  Widget buildViewWithOptions(VideoViewOptions options) {
    return const SizedBox.expand();
  }
}

class _FakeInlinePlaybackHandle implements InlinePlaybackHandle {
  _FakeInlinePlaybackHandle({required bool isPlaying}) : _isPlaying = isPlaying;

  bool _isPlaying;
  int playCalls = 0;
  int pauseCalls = 0;
  int seekToStartCalls = 0;

  @override
  bool get isPlaying => _isPlaying;

  @override
  Future<void> play() async {
    playCalls++;
    _isPlaying = true;
  }

  @override
  Future<void> pause() async {
    pauseCalls++;
    _isPlaying = false;
  }

  @override
  Future<void> seekToStart() async {
    seekToStartCalls++;
  }
}

void main() {
  late VideoPlayerPlatform originalPlatform;

  setUp(() {
    originalPlatform = VideoPlayerPlatform.instance;
  });

  tearDown(() {
    VideoPlayerPlatform.instance = originalPlatform;
    setVideoPlaybackBaseUrlOverrideForTesting(null);
  });

  test('toggleInlinePlayback pauses an active controller instance', () async {
    final handle = _FakeInlinePlaybackHandle(isPlaying: true);

    final playing = await toggleInlinePlayback(handle);

    expect(handle.pauseCalls, 1);
    expect(handle.playCalls, 0);
    expect(playing, isFalse);
    expect(handle.isPlaying, isFalse);
  });

  test('toggleInlinePlayback resumes from paused position/state', () async {
    final handle = _FakeInlinePlaybackHandle(isPlaying: false);

    final playing = await toggleInlinePlayback(handle);

    expect(handle.pauseCalls, 0);
    expect(handle.playCalls, 1);
    expect(playing, isTrue);
    expect(handle.isPlaying, isTrue);
  });

  test('stopInlinePlayback pauses and seeks to the beginning', () async {
    final handle = _FakeInlinePlaybackHandle(isPlaying: true);

    final playing = await stopInlinePlayback(handle);

    expect(handle.pauseCalls, 1);
    expect(handle.seekToStartCalls, 1);
    expect(handle.playCalls, 0);
    expect(playing, isFalse);
    expect(handle.isPlaying, isFalse);
  });

  test('controls mode resolves home and lesson/editor chrome consistently', () {
    final home = resolveInlineVideoControls(
      controlsMode: InlineVideoControlsMode.home,
      minimalUi: false,
      controlChrome: InlineVideoControlChrome.playPause,
    );
    expect(home.minimalUi, isTrue);
    expect(home.controlChrome, InlineVideoControlChrome.hidden);

    final lesson = resolveInlineVideoControls(
      controlsMode: InlineVideoControlsMode.lesson,
      minimalUi: false,
      controlChrome: InlineVideoControlChrome.hidden,
    );
    expect(lesson.minimalUi, isTrue);
    expect(lesson.controlChrome, InlineVideoControlChrome.playPauseAndStop);

    final editor = resolveInlineVideoControls(
      controlsMode: InlineVideoControlsMode.editor,
      minimalUi: false,
      controlChrome: InlineVideoControlChrome.hidden,
    );
    expect(editor.minimalUi, isTrue);
    expect(editor.controlChrome, InlineVideoControlChrome.playPauseAndStop);
  });

  testWidgets('lesson/editor modes expose stop button and home mode hides it', (
    tester,
  ) async {
    Future<bool>? stopFuture;

    Future<void> pumpOverlay({
      required InlineVideoControlsMode mode,
      required _FakeInlinePlaybackHandle handle,
    }) async {
      final config = resolveInlineVideoControls(
        controlsMode: mode,
        minimalUi: false,
        controlChrome: InlineVideoControlChrome.hidden,
      );
      stopFuture = null;
      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: Align(
              alignment: Alignment.bottomRight,
              child: InlineVideoControlOverlay(
                isPlaying: true,
                showStopButton:
                    config.controlChrome ==
                    InlineVideoControlChrome.playPauseAndStop,
                onToggle: () {},
                onStop: () {
                  stopFuture = stopInlinePlayback(handle);
                },
              ),
            ),
          ),
        ),
      );
    }

    final lessonHandle = _FakeInlinePlaybackHandle(isPlaying: true);
    await pumpOverlay(
      mode: InlineVideoControlsMode.lesson,
      handle: lessonHandle,
    );
    expect(find.byTooltip('Stoppa'), findsOneWidget);
    await tester.tap(find.byTooltip('Stoppa'));
    await tester.pump();
    await stopFuture!;
    expect(lessonHandle.pauseCalls, 1);
    expect(lessonHandle.seekToStartCalls, 1);

    final editorHandle = _FakeInlinePlaybackHandle(isPlaying: true);
    await pumpOverlay(
      mode: InlineVideoControlsMode.editor,
      handle: editorHandle,
    );
    expect(find.byTooltip('Stoppa'), findsOneWidget);
    await tester.tap(find.byTooltip('Stoppa'));
    await tester.pump();
    await stopFuture!;
    expect(editorHandle.pauseCalls, 1);
    expect(editorHandle.seekToStartCalls, 1);

    final homeHandle = _FakeInlinePlaybackHandle(isPlaying: true);
    await pumpOverlay(mode: InlineVideoControlsMode.home, handle: homeHandle);
    expect(find.byTooltip('Stoppa'), findsNothing);
  });

  testWidgets('surface tap toggles play pause resume state', (tester) async {
    var isPlaying = false;

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: StatefulBuilder(
            builder: (context, setState) {
              return Center(
                child: SizedBox(
                  width: 320,
                  height: 180,
                  child: VideoSurfaceTapTarget(
                    semanticLabel: 'Testspelare',
                    semanticHint: 'Tryck för att spela eller pausa.',
                    onActivate: () {
                      setState(() => isPlaying = !isPlaying);
                    },
                    child: ColoredBox(
                      color: Colors.black12,
                      child: Center(
                        child: Text(isPlaying ? 'Spelar' : 'Pausad'),
                      ),
                    ),
                  ),
                ),
              );
            },
          ),
        ),
      ),
    );

    expect(find.text('Pausad'), findsOneWidget);

    await tester.tap(find.byType(VideoSurfaceTapTarget));
    await tester.pump();
    expect(find.text('Spelar'), findsOneWidget);

    await tester.tap(find.byType(VideoSurfaceTapTarget));
    await tester.pump();
    expect(find.text('Pausad'), findsOneWidget);

    await tester.tap(find.byType(VideoSurfaceTapTarget));
    await tester.pump();
    expect(find.text('Spelar'), findsOneWidget);
  });

  testWidgets(
    'surface tap keeps toggling even when overlay controls are present',
    (tester) async {
      var isPlaying = false;
      var stopCalls = 0;

      await tester.pumpWidget(
        MaterialApp(
          home: Scaffold(
            body: StatefulBuilder(
              builder: (context, setState) {
                return Center(
                  child: SizedBox(
                    width: 320,
                    height: 180,
                    child: VideoSurfaceTapTarget(
                      semanticLabel: 'Testspelare',
                      semanticHint: 'Tryck för att spela eller pausa.',
                      onActivate: () {
                        setState(() => isPlaying = !isPlaying);
                      },
                      child: Stack(
                        fit: StackFit.expand,
                        children: [
                          ColoredBox(
                            color: Colors.black12,
                            child: Center(
                              child: Text(isPlaying ? 'Spelar' : 'Pausad'),
                            ),
                          ),
                          Positioned(
                            right: 8,
                            bottom: 8,
                            child: InlineVideoControlOverlay(
                              isPlaying: isPlaying,
                              showStopButton: true,
                              onToggle: () {
                                setState(() => isPlaying = !isPlaying);
                              },
                              onStop: () {
                                setState(() {
                                  stopCalls++;
                                  isPlaying = false;
                                });
                              },
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                );
              },
            ),
          ),
        ),
      );

      expect(find.text('Pausad'), findsOneWidget);

      await tester.tapAt(tester.getCenter(find.byType(VideoSurfaceTapTarget)));
      await tester.pump();
      expect(find.text('Spelar'), findsOneWidget);

      await tester.tap(find.byTooltip('Stoppa'));
      await tester.pump();
      expect(stopCalls, 1);
      expect(find.text('Pausad'), findsOneWidget);

      await tester.tapAt(tester.getCenter(find.byType(VideoSurfaceTapTarget)));
      await tester.pump();
      expect(find.text('Spelar'), findsOneWidget);
    },
  );

  testWidgets('keyboard space toggles playback on focused surface', (
    tester,
  ) async {
    final focusNode = FocusNode(debugLabel: 'test_video_surface');
    addTearDown(focusNode.dispose);
    var isPlaying = false;

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: StatefulBuilder(
            builder: (context, setState) {
              return Center(
                child: SizedBox(
                  width: 320,
                  height: 180,
                  child: VideoSurfaceTapTarget(
                    focusNode: focusNode,
                    semanticLabel: 'Testspelare',
                    semanticHint: 'Mellanslag eller Enter växlar uppspelning.',
                    onActivate: () {
                      setState(() => isPlaying = !isPlaying);
                    },
                    child: ColoredBox(
                      color: Colors.black12,
                      child: Center(
                        child: Text(isPlaying ? 'Spelar' : 'Pausad'),
                      ),
                    ),
                  ),
                ),
              );
            },
          ),
        ),
      ),
    );

    focusNode.requestFocus();
    await tester.pump();

    expect(find.text('Pausad'), findsOneWidget);

    await tester.sendKeyEvent(LogicalKeyboardKey.space);
    await tester.pump();
    expect(find.text('Spelar'), findsOneWidget);

    await tester.sendKeyEvent(LogicalKeyboardKey.space);
    await tester.pump();
    expect(find.text('Pausad'), findsOneWidget);

    await tester.sendKeyEvent(LogicalKeyboardKey.enter);
    await tester.pump();
    expect(find.text('Spelar'), findsOneWidget);
  });

  testWidgets('keyboard S triggers stop action when surface provides it', (
    tester,
  ) async {
    final focusNode = FocusNode(debugLabel: 'test_video_surface_with_stop');
    addTearDown(focusNode.dispose);
    var isPlaying = true;
    var stopCalls = 0;

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: StatefulBuilder(
            builder: (context, setState) {
              return Center(
                child: SizedBox(
                  width: 320,
                  height: 180,
                  child: VideoSurfaceTapTarget(
                    focusNode: focusNode,
                    semanticLabel: 'Testspelare',
                    semanticHint:
                        'Mellanslag växlar uppspelning och S stoppar.',
                    onActivate: () {
                      setState(() => isPlaying = !isPlaying);
                    },
                    onStop: () {
                      setState(() {
                        stopCalls++;
                        isPlaying = false;
                      });
                    },
                    child: ColoredBox(
                      color: Colors.black12,
                      child: Center(
                        child: Text(isPlaying ? 'Spelar' : 'Pausad'),
                      ),
                    ),
                  ),
                ),
              );
            },
          ),
        ),
      ),
    );

    focusNode.requestFocus();
    await tester.pump();

    expect(find.text('Spelar'), findsOneWidget);

    await tester.sendKeyEvent(LogicalKeyboardKey.keyS);
    await tester.pump();
    expect(stopCalls, 1);
    expect(find.text('Pausad'), findsOneWidget);

    await tester.sendKeyEvent(LogicalKeyboardKey.space);
    await tester.pump();
    expect(find.text('Spelar'), findsOneWidget);
  });

  testWidgets('inline player keeps active state across same-url rebuild', (
    tester,
  ) async {
    StateSetter? hostSetState;
    var rebuildTick = 0;
    var currentUrl = 'https://cdn.example.com/a.mp4';

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: StatefulBuilder(
            builder: (context, setState) {
              hostSetState = setState;
              return Column(
                children: [
                  Text('tick:$rebuildTick'),
                  InlineVideoPlayer(
                    playback: VideoPlaybackState(
                      mediaId: 'test-inline-player',
                      url: currentUrl,
                      title: 'Testvideo',
                      controlsMode: InlineVideoControlsMode.custom,
                      controlChrome: InlineVideoControlChrome.hidden,
                      minimalUi: false,
                    ),
                  ),
                ],
              );
            },
          ),
        ),
      ),
    );

    expect(find.text('Spela video'), findsOneWidget);

    await tester.tap(find.byType(VideoSurfaceTapTarget));
    await tester.pump();
    expect(find.text('Spela video'), findsNothing);

    hostSetState!(() {
      rebuildTick++;
    });
    await tester.pump();

    expect(find.text('tick:1'), findsOneWidget);
    expect(find.text('Spela video'), findsNothing);
  });

  testWidgets('inline player resets when media url changes', (tester) async {
    StateSetter? hostSetState;
    var currentUrl = 'https://cdn.example.com/a.mp4';

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: StatefulBuilder(
            builder: (context, setState) {
              hostSetState = setState;
              return InlineVideoPlayer(
                playback: VideoPlaybackState(
                  mediaId: 'test-inline-player-url-change',
                  url: currentUrl,
                  title: 'Testvideo',
                  controlsMode: InlineVideoControlsMode.custom,
                  controlChrome: InlineVideoControlChrome.hidden,
                  minimalUi: false,
                ),
              );
            },
          ),
        ),
      ),
    );

    expect(find.text('Spela video'), findsOneWidget);

    await tester.tap(find.byType(VideoSurfaceTapTarget));
    await tester.pump();
    expect(find.text('Spela video'), findsNothing);

    hostSetState!(() {
      currentUrl = 'https://cdn.example.com/b.mp4';
    });
    await tester.pump();

    expect(find.text('Spela video'), findsOneWidget);
  });

  testWidgets('inline player handles malformed or unsupported urls safely', (
    tester,
  ) async {
    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: InlineVideoPlayer(
            playback: VideoPlaybackState(
              mediaId: 'test-inline-player-invalid-url',
              url: 'http://[::1',
              title: 'Testvideo',
              controlsMode: InlineVideoControlsMode.custom,
              controlChrome: InlineVideoControlChrome.hidden,
              minimalUi: false,
            ),
            forceVideoPlayerForTesting: true,
          ),
        ),
      ),
    );

    expect(find.text('Spela video'), findsOneWidget);

    await tester.tap(find.byType(VideoSurfaceTapTarget));
    await tester.pump();

    expect(tester.takeException(), isNull);
    expect(find.textContaining('ogiltig'), findsOneWidget);
    expect(find.text('Laddar ström...'), findsNothing);
  });

  testWidgets('inline player initializes backend HLS with format hint', (
    tester,
  ) async {
    final fakePlatform = _FakeVideoPlayerPlatform();
    VideoPlayerPlatform.instance = fakePlatform;
    setVideoPlaybackBaseUrlOverrideForTesting(() => 'https://studio.example.invalid');

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: InlineVideoPlayer(
            playback: VideoPlaybackState(
              mediaId: 'lesson-media-hls',
              url: '/api/media/hls/asset-1/playlist?pt=token',
              title: 'Testvideo',
              controlsMode: InlineVideoControlsMode.custom,
              controlChrome: InlineVideoControlChrome.hidden,
              minimalUi: false,
            ),
            autoPlay: true,
            forceVideoPlayerForTesting: true,
          ),
        ),
      ),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));

    expect(fakePlatform.dataSources, hasLength(1));
    expect(
      fakePlatform.dataSources.single.uri,
      'https://studio.example.invalid/api/media/hls/asset-1/playlist?pt=token',
    );
    expect(fakePlatform.dataSources.single.formatHint, VideoFormat.hls);
    expect(fakePlatform.dataSources.single.uri, isNot(contains('/storage/')));
  });

  testWidgets('inline player fails closed for raw storage mp4 fallback', (
    tester,
  ) async {
    final fakePlatform = _FakeVideoPlayerPlatform();
    VideoPlayerPlatform.instance = fakePlatform;

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: InlineVideoPlayer(
            playback: VideoPlaybackState(
              mediaId: 'lesson-media-raw-storage',
              url:
                  'https://local.example.invalid/storage/v1/object/sign/course-media/media/asset/source.mp4',
              title: 'Testvideo',
              controlsMode: InlineVideoControlsMode.custom,
              controlChrome: InlineVideoControlChrome.hidden,
              minimalUi: false,
            ),
            forceVideoPlayerForTesting: true,
          ),
        ),
      ),
    );

    await tester.tap(find.byType(VideoSurfaceTapTarget));
    await tester.pump();

    expect(fakePlatform.dataSources, isEmpty);
    expect(find.text('Videons URL är ogiltig.'), findsOneWidget);
  });
}
