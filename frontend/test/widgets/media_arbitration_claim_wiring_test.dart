import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
// ignore: depend_on_referenced_packages
import 'package:video_player_platform_interface/video_player_platform_interface.dart';

import 'package:aveli/core/routing/route_media_policy.dart';
import 'package:aveli/shared/media/aveli_lesson_media_player.dart';
import 'package:aveli/shared/media/runtime/ambient_media_runtime_controller.dart';
import 'package:aveli/shared/media/runtime/media_arbitration_claim_handle.dart';
import 'package:aveli/shared/media/runtime/media_arbitration_controller.dart';
import 'package:aveli/shared/widgets/course_video.dart';
import 'package:aveli/shared/widgets/inline_audio_player.dart';

import '../helpers/fake_home_audio_engine.dart';

void main() {
  late VideoPlayerPlatform originalVideoPlatform;

  setUp(() {
    originalVideoPlatform = VideoPlayerPlatform.instance;
  });

  tearDown(() {
    VideoPlayerPlatform.instance = originalVideoPlatform;
  });

  testWidgets('lesson video playback acquires and releases a lesson claim', (
    tester,
  ) async {
    VideoPlayerPlatform.instance = _ClaimAwareVideoPlayerPlatform();
    final container = _claimContainer();
    addTearDown(container.dispose);

    await tester.pumpWidget(
      UncontrolledProviderScope(
        container: container,
        child: const MaterialApp(
          home: Scaffold(
            body: SizedBox(
              width: 420,
              child: AveliLessonMediaPlayer(
                mediaUrl: 'https://cdn.test/lesson-video.mp4',
                title: 'Lektionsvideo',
                kind: 'video',
              ),
            ),
          ),
        ),
      ),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));

    await tester.tapAt(tester.getCenter(find.byType(AveliLessonMediaPlayer)));
    await tester.pump();

    var arbitration = container.read(mediaArbitrationControllerProvider);
    expect(arbitration.activeClaim?.domain, MediaPlaybackDomain.lessonVideo);
    expect(
      container.read(ambientMediaRuntimeStateProvider).isSuspended,
      isTrue,
    );

    await tester.tapAt(tester.getCenter(find.byType(AveliLessonMediaPlayer)));
    await tester.pump();

    arbitration = container.read(mediaArbitrationControllerProvider);
    expect(arbitration.claims, isEmpty);
    expect(
      container.read(ambientMediaRuntimeStateProvider).canPlayAmbient,
      isTrue,
    );
  });

  testWidgets('editor preview video uses editor preview claim domain', (
    tester,
  ) async {
    VideoPlayerPlatform.instance = _ClaimAwareVideoPlayerPlatform();
    final container = _claimContainer();
    addTearDown(container.dispose);

    await tester.pumpWidget(
      UncontrolledProviderScope(
        container: container,
        child: const MaterialApp(
          home: Scaffold(
            body: SizedBox(
              width: 420,
              child: AveliLessonMediaPlayer(
                mediaUrl: 'https://cdn.test/editor-preview.mp4',
                title: 'Editor preview',
                kind: 'video',
                mediaPlaybackDomain: MediaPlaybackDomain.editorPreviewMedia,
              ),
            ),
          ),
        ),
      ),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));

    await tester.tapAt(tester.getCenter(find.byType(AveliLessonMediaPlayer)));
    await tester.pump();

    expect(
      container.read(mediaArbitrationControllerProvider).activeClaim?.domain,
      MediaPlaybackDomain.editorPreviewMedia,
    );

    await tester.pumpWidget(
      UncontrolledProviderScope(
        container: container,
        child: const MaterialApp(home: Scaffold(body: SizedBox.shrink())),
      ),
    );
    await tester.pump();

    expect(container.read(mediaArbitrationControllerProvider).claims, isEmpty);
  });

  testWidgets('inline audio playback acquires and releases inline claim', (
    tester,
  ) async {
    final engineFactory = FakeHomeAudioEngineFactory();
    final container = _claimContainer();
    addTearDown(container.dispose);

    await tester.pumpWidget(
      UncontrolledProviderScope(
        container: container,
        child: MaterialApp(
          home: Scaffold(
            body: InlineAudioPlayer(
              url: 'https://cdn.test/audio/inline.mp3',
              title: 'Inline audio',
              engineFactory: engineFactory.create,
            ),
          ),
        ),
      ),
    );
    await tester.pump();
    await tester.pump();

    await tester.tap(find.byIcon(Icons.play_arrow_rounded).first);
    await tester.pump();

    expect(
      container.read(mediaArbitrationControllerProvider).activeClaim?.domain,
      MediaPlaybackDomain.inlineMedia,
    );
    expect(
      container.read(ambientMediaRuntimeStateProvider).isSuspended,
      isTrue,
    );

    await tester.tap(find.byIcon(Icons.pause_rounded).first);
    await tester.pump();

    expect(container.read(mediaArbitrationControllerProvider).claims, isEmpty);
  });

  testWidgets('course video playback acquires course preview claim', (
    tester,
  ) async {
    VideoPlayerPlatform.instance = _ClaimAwareVideoPlayerPlatform();
    final container = _claimContainer();
    addTearDown(container.dispose);

    await tester.pumpWidget(
      UncontrolledProviderScope(
        container: container,
        child: const MaterialApp(
          home: Scaffold(
            body: CourseVideo(url: 'https://cdn.test/course-preview.mp4'),
          ),
        ),
      ),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 50));

    final courseRect = tester.getRect(find.byType(CourseVideo));
    await tester.tapAt(Offset(courseRect.right - 28, courseRect.bottom - 28));
    await tester.pump();

    expect(
      container.read(mediaArbitrationControllerProvider).activeClaim?.domain,
      MediaPlaybackDomain.coursePreviewMedia,
    );
  });

  testWidgets('claim handle prevents duplicate stale claims across rebuilds', (
    tester,
  ) async {
    final container = _claimContainer();
    addTearDown(container.dispose);

    await tester.pumpWidget(
      UncontrolledProviderScope(
        container: container,
        child: const Directionality(
          textDirection: TextDirection.ltr,
          child: _ClaimProbe(
            claimId: 'lesson-audio-1',
            domain: MediaPlaybackDomain.lessonAudio,
            active: true,
          ),
        ),
      ),
    );
    await tester.pump();
    expect(
      container.read(mediaArbitrationControllerProvider).claims,
      hasLength(1),
    );

    await tester.pumpWidget(
      UncontrolledProviderScope(
        container: container,
        child: const Directionality(
          textDirection: TextDirection.ltr,
          child: _ClaimProbe(
            claimId: 'lesson-audio-1',
            domain: MediaPlaybackDomain.lessonAudio,
            active: true,
          ),
        ),
      ),
    );
    await tester.pump();
    expect(
      container.read(mediaArbitrationControllerProvider).claims,
      hasLength(1),
    );

    await tester.pumpWidget(
      UncontrolledProviderScope(
        container: container,
        child: const Directionality(
          textDirection: TextDirection.ltr,
          child: _ClaimProbe(
            claimId: 'lesson-audio-2',
            domain: MediaPlaybackDomain.lessonAudio,
            active: true,
          ),
        ),
      ),
    );
    await tester.pump();

    final claims = container.read(mediaArbitrationControllerProvider).claims;
    expect(claims, hasLength(1));
    expect(claims.keys.single, 'lesson-audio-2');
  });
}

ProviderContainer _claimContainer() {
  final container = ProviderContainer(
    overrides: [ambientMediaRuntimeAuthGateProvider.overrideWithValue(true)],
  );
  container
      .read(ambientMediaRuntimeControllerProvider.notifier)
      .applyRoutePolicy(routeMediaLearnerPreserveRenderPolicy);
  return container;
}

class _ClaimProbe extends StatefulWidget {
  const _ClaimProbe({
    required this.claimId,
    required this.domain,
    required this.active,
  });

  final String claimId;
  final MediaPlaybackDomain domain;
  final bool active;

  @override
  State<_ClaimProbe> createState() => _ClaimProbeState();
}

class _ClaimProbeState extends State<_ClaimProbe> {
  late final MediaArbitrationClaimHandle _claim;

  @override
  void initState() {
    super.initState();
    _claim = MediaArbitrationClaimHandle(
      id: widget.claimId,
      domain: widget.domain,
      owner: 'ClaimProbe',
    );
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _claim.bind(context);
    _claim.setActive(widget.active);
  }

  @override
  void didUpdateWidget(covariant _ClaimProbe oldWidget) {
    super.didUpdateWidget(oldWidget);
    _claim.update(
      id: widget.claimId,
      domain: widget.domain,
      owner: 'ClaimProbe',
    );
    if (widget.active != oldWidget.active) {
      _claim.setActive(widget.active);
    }
  }

  @override
  void dispose() {
    _claim.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => const SizedBox.shrink();
}

class _ClaimAwareVideoPlayerPlatform extends VideoPlayerPlatform {
  final Map<int, StreamController<VideoEvent>> _streams =
      <int, StreamController<VideoEvent>>{};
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
  Future<void> play(int playerId) async {
    _streams[playerId]?.add(
      VideoEvent(
        eventType: VideoEventType.isPlayingStateUpdate,
        isPlaying: true,
      ),
    );
  }

  @override
  Future<void> pause(int playerId) async {
    _streams[playerId]?.add(
      VideoEvent(
        eventType: VideoEventType.isPlayingStateUpdate,
        isPlaying: false,
      ),
    );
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
  Widget buildView(int playerId) => const SizedBox.expand();

  @override
  Widget buildViewWithOptions(VideoViewOptions options) {
    return const SizedBox.expand();
  }
}
