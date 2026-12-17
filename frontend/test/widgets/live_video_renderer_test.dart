import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/semantics.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/observability/aveli_observability.dart';
import 'package:aveli/features/classrooms/presentation/live_classroom_video_surfaces.dart';
import 'package:aveli/shared/media/rendering/live_video_renderer.dart';

void main() {
  testWidgets('renders an active video track in a full-bleed viewport', (
    tester,
  ) async {
    const track = _FakeVideoTrack('processed-track');

    await tester.pumpWidget(
      _surface(
        LiveVideoRenderer<_FakeVideoTrack>(
          track: track,
          state: VideoSurfaceState.rendering,
          trackBuilder: (context, activeTrack) {
            return Text(
              activeTrack.id,
              key: const ValueKey<String>('rendered-track'),
            );
          },
        ),
      ),
    );

    expect(find.byKey(liveVideoRendererViewportKey), findsOneWidget);
    expect(find.byKey(liveVideoTrackRendererKey), findsOneWidget);
    expect(find.byKey(liveVideoPlaceholderKey), findsNothing);
    expect(find.text('processed-track'), findsOneWidget);

    final expandedBox = tester.widget<SizedBox>(
      find
          .descendant(
            of: find.byKey(liveVideoRendererViewportKey),
            matching: find.byType(SizedBox),
          )
          .first,
    );
    expect(expandedBox.width, double.infinity);
    expect(expandedBox.height, double.infinity);
  });

  testWidgets('renders state placeholders without invoking track builder', (
    tester,
  ) async {
    var builderCalls = 0;

    await tester.pumpWidget(
      _surface(
        LiveVideoRenderer<_FakeVideoTrack>(
          track: null,
          state: VideoSurfaceState.cameraOff,
          trackBuilder: (context, activeTrack) {
            builderCalls += 1;
            return Text(activeTrack.id);
          },
        ),
      ),
    );

    expect(builderCalls, 0);
    expect(find.byKey(liveVideoPlaceholderKey), findsOneWidget);
    expect(find.text('Kameran är avstängd'), findsOneWidget);
  });

  testWidgets(
    'render boundary contains a throwing track builder behind the canonical '
    'unavailable placeholder and reports once',
    (tester) async {
      AveliObservability.resetForTesting();
      const track = _FakeVideoTrack('processed-track');
      final reported = <Object>[];

      Widget subject() {
        return _surface(
          LiveVideoRenderer<_FakeVideoTrack>(
            track: track,
            state: VideoSurfaceState.rendering,
            onRenderError: (error, stackTrace) => reported.add(error),
            trackBuilder: (context, activeTrack) =>
                throw StateError('render exploded'),
          ),
        );
      }

      await tester.pumpWidget(subject());

      expect(tester.takeException(), isNull);
      expect(find.byKey(liveVideoPlaceholderKey), findsOneWidget);
      expect(find.text('Video är inte tillgänglig'), findsOneWidget);

      await tester.pump();
      expect(reported, hasLength(1));
      final runtimeEvents = AveliObservability.eventsSnapshot(
        category: ObservabilityCategory.runtime,
      );
      expect(runtimeEvents, hasLength(1));
      expect(
        (runtimeEvents.single['data']! as Map<String, Object?>)['source'],
        'live_video.render_boundary',
      );

      await tester.pumpWidget(subject());
      await tester.pump();
      expect(reported, hasLength(1));
      expect(find.byKey(liveVideoPlaceholderKey), findsOneWidget);
    },
  );

  testWidgets('render boundary re-arms per track binding', (tester) async {
    const failingTrackA = _FakeVideoTrack('broken-track-a');
    const healthyTrack = _FakeVideoTrack('healthy-track');
    const failingTrackB = _FakeVideoTrack('broken-track-b');
    final reported = <Object>[];

    Widget subject(_FakeVideoTrack track) {
      return _surface(
        LiveVideoRenderer<_FakeVideoTrack>(
          track: track,
          state: VideoSurfaceState.rendering,
          onRenderError: (error, stackTrace) => reported.add(error),
          trackBuilder: (context, activeTrack) {
            if (!identical(activeTrack, healthyTrack)) {
              throw StateError('render exploded');
            }
            return Text(activeTrack.id);
          },
        ),
      );
    }

    await tester.pumpWidget(subject(failingTrackA));
    await tester.pump();
    expect(find.byKey(liveVideoPlaceholderKey), findsOneWidget);
    expect(reported, hasLength(1));

    await tester.pumpWidget(subject(healthyTrack));
    expect(find.text('healthy-track'), findsOneWidget);
    expect(find.byKey(liveVideoPlaceholderKey), findsNothing);

    await tester.pumpWidget(subject(failingTrackB));
    await tester.pump();
    expect(find.byKey(liveVideoPlaceholderKey), findsOneWidget);
    expect(reported, hasLength(2));
  });

  testWidgets('teacher surface renders the processed local track only', (
    tester,
  ) async {
    const rawTrack = _FakeVideoTrack('raw-track');
    const processedTrack = _FakeVideoTrack('processed-track');
    _FakeVideoTrack? renderedTrack;

    await tester.pumpWidget(
      _surface(
        TeacherVideoSurfaceView<_FakeVideoTrack>(
          processedTrack: processedTrack,
          cameraEnabled: true,
          unavailable: false,
          trackBuilder: (context, activeTrack) {
            renderedTrack = activeTrack;
            return Text(activeTrack.id);
          },
        ),
      ),
    );

    expect(renderedTrack, same(processedTrack));
    expect(renderedTrack, isNot(same(rawTrack)));
    expect(find.text('processed-track'), findsOneWidget);
    expect(find.text('raw-track'), findsNothing);
    expect(
      tester
          .widgetList<Semantics>(find.byType(Semantics))
          .where(
            (widget) =>
                widget.properties.label == 'Din kamera visas i klassrummet.',
          ),
      hasLength(1),
    );
  });

  testWidgets('teacher surface preserves renderer across processed revisions', (
    tester,
  ) async {
    const processedTrack = _FakeVideoTrack('processed-track');
    var initCount = 0;
    var disposeCount = 0;

    Widget subject(String revision) {
      return _surface(
        TeacherVideoSurfaceView<_FakeVideoTrack>(
          processedTrack: processedTrack,
          processedTrackRevision: revision,
          cameraEnabled: true,
          unavailable: false,
          trackBuilder: (context, activeTrack) {
            return _RendererProbe(
              label: '${activeTrack.id}:$revision',
              onInit: () => initCount += 1,
              onDispose: () => disposeCount += 1,
            );
          },
        ),
      );
    }

    await tester.pumpWidget(subject('local-camera-1'));
    expect(find.text('processed-track:local-camera-1'), findsOneWidget);
    expect(initCount, 1);
    expect(disposeCount, 0);

    await tester.pumpWidget(subject('local-camera-2-blur'));
    expect(find.text('processed-track:local-camera-2-blur'), findsOneWidget);
    expect(initCount, 1);
    expect(disposeCount, 0);

    await tester.pumpWidget(subject('local-camera-3-none'));
    expect(find.text('processed-track:local-camera-3-none'), findsOneWidget);
    expect(initCount, 1);
    expect(disposeCount, 0);

    await tester.pumpWidget(const SizedBox.shrink());
    expect(disposeCount, 1);
  });

  testWidgets('failed renderer boundary retries only after a new revision', (
    tester,
  ) async {
    const track = _FakeVideoTrack('camera');
    var shouldFail = true;
    var reports = 0;
    Widget subject(int revision) => _surface(
      LiveVideoRenderer<_FakeVideoTrack>(
        track: track,
        trackRevision: revision,
        state: VideoSurfaceState.rendering,
        onRenderError: (_, _) => reports++,
        trackBuilder: (_, _) {
          if (shouldFail) throw StateError('controlled_render_failure');
          return const Text('Återställd bild');
        },
      ),
    );
    await tester.pumpWidget(subject(1));
    expect(reports, 1);
    shouldFail = false;
    await tester.pumpWidget(subject(1));
    expect(find.byKey(liveVideoPlaceholderKey), findsOneWidget);
    await tester.pumpWidget(subject(2));
    expect(find.text('Återställd bild'), findsOneWidget);
    shouldFail = true;
    await tester.pumpWidget(subject(3));
    expect(reports, 2);
    await tester.pumpWidget(subject(3));
    expect(reports, 2);
  });

  testWidgets('teacher surface keeps the renderer when revision is unchanged', (
    tester,
  ) async {
    const processedTrack = _FakeVideoTrack('processed-track');
    var initCount = 0;
    var disposeCount = 0;

    Widget subject() {
      return _surface(
        TeacherVideoSurfaceView<_FakeVideoTrack>(
          processedTrack: processedTrack,
          processedTrackRevision: 'local-camera-1',
          cameraEnabled: true,
          unavailable: false,
          trackBuilder: (context, activeTrack) {
            return _RendererProbe(
              label: activeTrack.id,
              onInit: () => initCount += 1,
              onDispose: () => disposeCount += 1,
            );
          },
        ),
      );
    }

    await tester.pumpWidget(subject());
    await tester.pumpWidget(subject());

    expect(find.text('processed-track'), findsOneWidget);
    expect(initCount, 1);
    expect(disposeCount, 0);
  });

  testWidgets('learner surface renders subscribed teacher track states', (
    tester,
  ) async {
    const remoteTrack = _FakeVideoTrack('remote-teacher-track');

    await tester.pumpWidget(
      _surface(
        LearnerTeacherVideoSurfaceView<_FakeVideoTrack>(
          remoteTrack: remoteTrack,
          remoteVideoMuted: false,
          teacherDisconnected: false,
          waitingForTeacher: false,
          unavailable: false,
          trackBuilder: (context, activeTrack) => Text(activeTrack.id),
        ),
      ),
    );
    expect(find.text('remote-teacher-track'), findsOneWidget);

    await tester.pumpWidget(
      _surface(
        LearnerTeacherVideoSurfaceView<_FakeVideoTrack>(
          remoteTrack: remoteTrack,
          remoteVideoMuted: true,
          teacherDisconnected: false,
          waitingForTeacher: false,
          unavailable: false,
          trackBuilder: (context, activeTrack) => Text(activeTrack.id),
        ),
      ),
    );
    expect(find.text('Lärarens kamera är avstängd'), findsOneWidget);
    expect(find.text('remote-teacher-track'), findsNothing);

    await tester.pumpWidget(
      _surface(
        LearnerTeacherVideoSurfaceView<_FakeVideoTrack>(
          remoteTrack: null,
          remoteVideoMuted: false,
          teacherDisconnected: true,
          waitingForTeacher: true,
          unavailable: false,
          trackBuilder: (context, activeTrack) => Text(activeTrack.id),
        ),
      ),
    );
    expect(find.text('Läraren är tillfälligt borta'), findsOneWidget);
    expect(
      find.text(
        'Lektionen är inte slut. Stanna kvar – läraren kan komma tillbaka.',
      ),
      findsOneWidget,
    );
    expect(
      tester
          .widgetList<Semantics>(find.byType(Semantics))
          .where(
            (widget) =>
                widget.properties.label ==
                    'Läraren är tillfälligt borta. Lektionen är inte slut. Stanna kvar.' &&
                widget.properties.role == SemanticsRole.status,
          ),
      hasLength(1),
    );
  });

  test('learner media continuity states remain passive and non-technical', () {
    const forbidden = [
      'livekit',
      'transport',
      'provider',
      'token',
      'track',
      'socket',
      'exception',
      'runtime',
    ];

    for (final state in VideoSurfaceState.values) {
      final presentation = LearnerTeacherVideoContinuityPresentation.from(
        state,
      );
      expect(presentation.actionRequired, isFalse, reason: state.name);
      final copy = [
        presentation.semanticLabel,
        presentation.placeholderTitle,
        presentation.placeholderMessage,
      ].whereType<String>().join(' ').toLowerCase();
      for (final term in forbidden) {
        expect(copy, isNot(contains(term)), reason: '${state.name}: $term');
      }
    }

    final interrupted = LearnerTeacherVideoContinuityPresentation.from(
      VideoSurfaceState.disconnected,
    );
    expect(interrupted.placeholderMessage, contains('Lektionen är inte slut'));

    final finishedLanguage = interrupted.semanticLabel.toLowerCase();
    expect(finishedLanguage, isNot(contains('lektionen är slut.')));
  });

  testWidgets(
    'learner media continuity recovers to teacher media without extra action',
    (tester) async {
      const remoteTrack = _FakeVideoTrack('teacher-is-back');

      await tester.pumpWidget(
        _surface(
          LearnerTeacherVideoSurfaceView<_FakeVideoTrack>(
            remoteTrack: null,
            remoteVideoMuted: false,
            teacherDisconnected: true,
            waitingForTeacher: true,
            unavailable: false,
            trackBuilder: (context, activeTrack) => Text(activeTrack.id),
          ),
          size: const Size(330, 264),
          textScaler: const TextScaler.linear(2),
        ),
      );

      expect(find.text('Läraren är tillfälligt borta'), findsOneWidget);
      expect(tester.takeException(), isNull);

      await tester.pumpWidget(
        _surface(
          LearnerTeacherVideoSurfaceView<_FakeVideoTrack>(
            remoteTrack: remoteTrack,
            remoteVideoMuted: false,
            teacherDisconnected: false,
            waitingForTeacher: false,
            unavailable: false,
            trackBuilder: (context, activeTrack) => Text(activeTrack.id),
          ),
          size: const Size(330, 264),
          textScaler: const TextScaler.linear(2),
        ),
      );

      expect(find.text('teacher-is-back'), findsOneWidget);
      expect(find.text('Läraren är tillfälligt borta'), findsNothing);
      expect(find.byType(FilledButton), findsNothing);
      expect(find.byType(ElevatedButton), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('provider-backed surfaces stay passive while flags are off', (
    tester,
  ) async {
    await tester.pumpWidget(
      ProviderScope(
        child: _surface(
          const Column(
            children: [
              Expanded(child: TeacherVideoSurface()),
              Expanded(
                child: LearnerTeacherVideoSurface(classroomId: 'classroom-1'),
              ),
            ],
          ),
        ),
      ),
    );

    expect(find.text('Väntar på video'), findsOneWidget);
    expect(find.text('Väntar på lärarens bild'), findsOneWidget);
    expect(find.byKey(liveVideoPlaceholderKey), findsNWidgets(2));
  });

  test('surface state helpers distinguish rendering from placeholders', () {
    const track = _FakeVideoTrack('track');

    expect(
      teacherVideoSurfaceState<_FakeVideoTrack>(
        processedTrack: track,
        cameraEnabled: true,
        unavailable: false,
      ),
      VideoSurfaceState.rendering,
    );
    expect(
      teacherVideoSurfaceState<_FakeVideoTrack>(
        processedTrack: null,
        cameraEnabled: false,
        unavailable: false,
      ),
      VideoSurfaceState.cameraOff,
    );
    expect(
      learnerTeacherVideoSurfaceState<_FakeVideoTrack>(
        remoteTrack: null,
        remoteVideoMuted: false,
        teacherDisconnected: false,
        waitingForTeacher: false,
        unavailable: false,
      ),
      VideoSurfaceState.cameraOff,
    );
  });

  test('keeps LiveKit renderer construction centralized', () {
    final offenders = <String>[];
    final constructorPattern = RegExp(
      r'\b(?:livekit|lk)\.VideoTrackRenderer\s*\(',
    );

    for (final entity in Directory('lib').listSync(recursive: true)) {
      if (entity is! File || !entity.path.endsWith('.dart')) continue;
      final source = entity.readAsStringSync();
      if (!constructorPattern.hasMatch(source)) continue;
      if (entity.path.replaceAll('\\', '/') !=
          'lib/shared/media/rendering/live_video_renderer.dart') {
        offenders.add(entity.path);
      }
    }

    expect(offenders, isEmpty);

    final rendererSource = File(
      'lib/shared/media/rendering/live_video_renderer.dart',
    ).readAsStringSync();
    expect(rendererSource, contains('fit: livekit.VideoViewFit.cover'));
    expect(rendererSource, contains('createLocalMediaStream'));
    expect(rendererSource, contains('TrackProcessorUpdateEvent'));
    expect(rendererSource, contains('teacher_presence_preview_track_attached'));
    expect(
      rendererSource,
      contains('teacher_presence_preview_attach_coalesced'),
    );
    expect(rendererSource, contains('_pendingAttachBindingToken'));
    expect(rendererSource, contains('_attachedBindingToken'));
    expect(rendererSource, contains("boundary: 'preview_rebind'"));
    expect(rendererSource, isNot(contains('MediaPipe')));
    expect(rendererSource, isNot(contains('BackgroundProcessor')));
    expect(rendererSource, isNot(contains('BlurProcessor')));
  });
}

Widget _surface(
  Widget child, {
  Size size = const Size(320, 180),
  TextScaler? textScaler,
}) {
  return MaterialApp(
    builder: textScaler == null
        ? null
        : (context, child) => MediaQuery(
            data: MediaQuery.of(context).copyWith(textScaler: textScaler),
            child: child!,
          ),
    home: Scaffold(
      body: SizedBox(width: size.width, height: size.height, child: child),
    ),
  );
}

class _FakeVideoTrack {
  const _FakeVideoTrack(this.id);

  final String id;
}

class _RendererProbe extends StatefulWidget {
  const _RendererProbe({
    required this.label,
    required this.onInit,
    required this.onDispose,
  });

  final String label;
  final VoidCallback onInit;
  final VoidCallback onDispose;

  @override
  State<_RendererProbe> createState() => _RendererProbeState();
}

class _RendererProbeState extends State<_RendererProbe> {
  @override
  void initState() {
    super.initState();
    widget.onInit();
  }

  @override
  void dispose() {
    widget.onDispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return Text(widget.label);
  }
}
