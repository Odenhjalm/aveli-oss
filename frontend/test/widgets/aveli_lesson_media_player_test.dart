import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
// ignore: depend_on_referenced_packages
import 'package:video_player_platform_interface/video_player_platform_interface.dart';

import 'package:aveli/shared/media/aveli_lesson_media_player.dart';
import 'package:aveli/shared/utils/lesson_video_display_orientation.dart';
import 'package:aveli/shared/utils/video_playback_source.dart';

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

Future<void> _pumpLessonPlayer(
  WidgetTester tester, {
  required String mediaUrl,
  required String kind,
  String? playbackIdentity,
  LessonVideoDisplayOrientation displayOrientation =
      LessonVideoDisplayOrientation.landscape,
}) async {
  await tester.pumpWidget(
    MaterialApp(
      home: Scaffold(
        body: SizedBox(
          width: 420,
          child: AveliLessonMediaPlayer(
            mediaUrl: mediaUrl,
            title: 'Lektionsvideo',
            kind: kind,
            playbackIdentity: playbackIdentity,
            displayOrientation: displayOrientation,
          ),
        ),
      ),
    ),
  );
}

void main() {
  late VideoPlayerPlatform originalPlatform;

  setUp(() {
    originalPlatform = VideoPlayerPlatform.instance;
  });

  tearDown(() {
    debugDefaultTargetPlatformOverride = null;
    VideoPlayerPlatform.instance = originalPlatform;
    setVideoPlaybackBaseUrlOverrideForTesting(null);
  });

  testWidgets(
    'backend HLS playlist URL is treated as video and passed through unchanged',
    (tester) async {
      debugDefaultTargetPlatformOverride = TargetPlatform.android;
      try {
        final fakePlatform = _FakeVideoPlayerPlatform();
        VideoPlayerPlatform.instance = fakePlatform;
        setVideoPlaybackBaseUrlOverrideForTesting(
          () => 'https://studio.example.invalid',
        );
        const playlistUrl =
            '/api/media/hls/11111111-1111-4111-8111-111111111111/playlist';

        await _pumpLessonPlayer(tester, mediaUrl: playlistUrl, kind: 'video');
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 50));

        expect(fakePlatform.dataSources, hasLength(1));
        expect(
          fakePlatform.dataSources.single.uri,
          'https://studio.example.invalid/api/media/hls/11111111-1111-4111-8111-111111111111/playlist',
        );
        expect(fakePlatform.dataSources.single.formatHint, VideoFormat.hls);
        expect(
          fakePlatform.dataSources.single.uri,
          isNot(contains('/storage/')),
        );
        expect(find.text('Videon kunde inte laddas.'), findsNothing);
      } finally {
        debugDefaultTargetPlatformOverride = null;
      }
    },
  );

  testWidgets(
    'stable playback identity prevents HLS token rotation from recreating controller',
    (tester) async {
      debugDefaultTargetPlatformOverride = TargetPlatform.android;
      try {
        final fakePlatform = _FakeVideoPlayerPlatform();
        VideoPlayerPlatform.instance = fakePlatform;
        setVideoPlaybackBaseUrlOverrideForTesting(
          () => 'https://studio.example.invalid',
        );
        const playbackIdentity =
            'placement_id=lesson-media-1|media_asset_id=asset-1|asset_state=ready|media_type=video|playback_format=hls|resolved=resolved|display_orientation=portrait';

        await _pumpLessonPlayer(
          tester,
          mediaUrl: '/api/media/hls/asset-1/playlist?playlist_token=first',
          kind: 'video',
          playbackIdentity: playbackIdentity,
          displayOrientation: LessonVideoDisplayOrientation.portrait,
        );
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 50));

        await _pumpLessonPlayer(
          tester,
          mediaUrl: '/api/media/hls/asset-1/playlist?playlist_token=second',
          kind: 'video',
          playbackIdentity: playbackIdentity,
          displayOrientation: LessonVideoDisplayOrientation.portrait,
        );
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 50));

        expect(fakePlatform.dataSources, hasLength(1));
        expect(
          fakePlatform.dataSources.single.uri,
          'https://studio.example.invalid/api/media/hls/asset-1/playlist?playlist_token=first',
        );
      } finally {
        debugDefaultTargetPlatformOverride = null;
      }
    },
  );

  testWidgets('empty video URL fails safely without creating playback source', (
    tester,
  ) async {
    final fakePlatform = _FakeVideoPlayerPlatform();
    VideoPlayerPlatform.instance = fakePlatform;

    await _pumpLessonPlayer(tester, mediaUrl: '', kind: 'video');
    await tester.pump();

    expect(fakePlatform.dataSources, isEmpty);
    expect(find.text('Videon kunde inte laddas.'), findsOneWidget);
  });

  testWidgets('unsupported HLS platform fails closed without fallback source', (
    tester,
  ) async {
    debugDefaultTargetPlatformOverride = TargetPlatform.windows;
    try {
      final fakePlatform = _FakeVideoPlayerPlatform();
      VideoPlayerPlatform.instance = fakePlatform;
      setVideoPlaybackBaseUrlOverrideForTesting(() => 'https://studio.example.invalid');
      const playlistUrl =
          '/api/media/hls/22222222-2222-4222-8222-222222222222/playlist';

      await _pumpLessonPlayer(tester, mediaUrl: playlistUrl, kind: 'video');
      await tester.pump();

      expect(fakePlatform.dataSources, isEmpty);
      expect(
        find.text('Videon stöds inte på den här plattformen.'),
        findsOneWidget,
      );
    } finally {
      debugDefaultTargetPlatformOverride = null;
    }
  });

  testWidgets('raw storage mp4 fallback fails closed for lesson video', (
    tester,
  ) async {
    final fakePlatform = _FakeVideoPlayerPlatform();
    VideoPlayerPlatform.instance = fakePlatform;

    await _pumpLessonPlayer(
      tester,
      mediaUrl:
          'https://local.example.invalid/storage/v1/object/sign/course-media/media/asset/source.mp4',
      kind: 'video',
    );
    await tester.pump();

    expect(fakePlatform.dataSources, isEmpty);
    expect(find.text('Videon kunde inte laddas.'), findsOneWidget);
  });

  testWidgets('portrait lesson video uses deterministic fitted shell', (
    tester,
  ) async {
    final fakePlatform = _FakeVideoPlayerPlatform();
    VideoPlayerPlatform.instance = fakePlatform;

    await _pumpLessonPlayer(
      tester,
      mediaUrl: 'https://cdn.test/lesson-video.mp4',
      kind: 'video',
      displayOrientation: LessonVideoDisplayOrientation.portrait,
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));

    final shell = find.byKey(
      const ValueKey<String>('lesson_video_player_portrait_shell'),
    );
    expect(shell, findsOneWidget);
    final aspect = tester.widget<AspectRatio>(
      find.descendant(of: shell, matching: find.byType(AspectRatio)).first,
    );
    expect(aspect.aspectRatio, 9 / 16);

    final fitted = tester.widget<FittedBox>(
      find.descendant(of: shell, matching: find.byType(FittedBox)),
    );
    expect(fitted.fit, BoxFit.contain);
    expect(
      find.descendant(of: shell, matching: find.byType(Transform)),
      findsOneWidget,
    );
  });

  testWidgets('audio kind does not use the video playback path', (
    tester,
  ) async {
    final fakePlatform = _FakeVideoPlayerPlatform();
    VideoPlayerPlatform.instance = fakePlatform;

    await _pumpLessonPlayer(
      tester,
      mediaUrl: 'https://cdn.test/lesson-audio.mp3',
      kind: 'audio',
    );
    await tester.pump();

    expect(fakePlatform.dataSources, isEmpty);
  });
}
