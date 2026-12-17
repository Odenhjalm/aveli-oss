library;

import 'package:aveli/features/classrooms/presentation/live_classroom_video_surfaces.dart';
import 'package:aveli/shared/media/rendering/live_video_renderer.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

const _probeKey = ValueKey<String>('lens-test-probe-surface');
const _bandKey = ValueKey<String>('lens-test-feedback-band');

class _RecordingNavigatorObserver extends NavigatorObserver {
  int pushCount = 0;
  int popCount = 0;

  @override
  void didPush(Route<dynamic> route, Route<dynamic>? previousRoute) {
    pushCount += 1;
  }

  @override
  void didPop(Route<dynamic> route, Route<dynamic>? previousRoute) {
    popCount += 1;
  }
}

class _ProbeSurface extends StatefulWidget {
  const _ProbeSurface({required this.log});

  final List<String> log;

  @override
  State<_ProbeSurface> createState() => _ProbeSurfaceState();
}

class _ProbeSurfaceState extends State<_ProbeSurface> {
  @override
  void initState() {
    super.initState();
    widget.log.add('init');
  }

  @override
  void dispose() {
    widget.log.add('dispose');
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return const ColoredBox(key: _probeKey, color: Colors.green);
  }
}

Future<void> _pumpStage(
  WidgetTester tester, {
  required Widget videoSurface,
  bool lensActive = true,
  Widget? feedbackBand,
  double aspectRatio = 16 / 9,
  double textScale = 1,
  NavigatorObserver? observer,
}) async {
  await tester.pumpWidget(
    MaterialApp(
      navigatorObservers: [if (observer != null) observer],
      builder: (context, child) => MediaQuery(
        data: MediaQuery.of(
          context,
        ).copyWith(textScaler: TextScaler.linear(textScale)),
        child: child!,
      ),
      home: Scaffold(
        body: Center(
          child: SizedBox(
            width: 480,
            child: AspectRatio(
              aspectRatio: aspectRatio,
              child: LearnerTeacherVideoLensStage(
                lensActive: lensActive,
                videoSurface: videoSurface,
                feedbackBand: feedbackBand,
              ),
            ),
          ),
        ),
      ),
    ),
  );
}

Finder _lens() => find.byKey(learnerVideoFullScreenLensKey);

Future<void> _expandViaIcon(WidgetTester tester) async {
  await tester.tap(find.byKey(learnerVideoExpandAffordanceKey));
  await tester.pump();
}

const _placeholderCases = <String, VideoSurfaceState>{
  'waiting': VideoSurfaceState.waiting,
  'overdue': VideoSurfaceState.overdue,
  'reconnecting': VideoSurfaceState.reconnecting,
  'cameraOff': VideoSurfaceState.cameraOff,
  'disconnected': VideoSurfaceState.disconnected,
  'unavailable': VideoSurfaceState.unavailable,
};

Widget _learnerSurfaceFor(VideoSurfaceState state) {
  return LearnerTeacherVideoSurfaceView<Object>(
    remoteTrack: null,
    remoteVideoMuted: state == VideoSurfaceState.cameraOff,
    teacherDisconnected: state == VideoSurfaceState.disconnected,
    waitingForTeacher:
        state == VideoSurfaceState.waiting ||
        state == VideoSurfaceState.overdue ||
        state == VideoSurfaceState.reconnecting,
    unavailable: state == VideoSurfaceState.unavailable,
    transportInterrupted: state == VideoSurfaceState.reconnecting,
    teacherVideoOverdue: state == VideoSurfaceState.overdue,
    trackBuilder: (context, track) => const SizedBox.shrink(),
  );
}

void main() {
  testWidgets(
    'L3.S1/S2: the expand icon opens the lens and the one video subtree moves '
    'into it — one mount, never two',
    (tester) async {
      await _pumpStage(tester, videoSurface: const ColoredBox(key: _probeKey, color: Colors.green));

      expect(_lens(), findsNothing);
      expect(find.byKey(_probeKey), findsOneWidget);
      expect(find.byKey(learnerVideoExpandAffordanceKey), findsOneWidget);

      await _expandViaIcon(tester);

      expect(_lens(), findsOneWidget);
      expect(find.byKey(_probeKey), findsOneWidget);
      expect(
        find.descendant(of: _lens(), matching: find.byKey(_probeKey)),
        findsOneWidget,
      );
      expect(find.byKey(learnerVideoFullScreenCollapseKey), findsOneWidget);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('L3.S2: tapping the surface itself expands', (tester) async {
    await _pumpStage(tester, videoSurface: const ColoredBox(key: _probeKey, color: Colors.green));

    await tester.tap(find.byKey(_probeKey), warnIfMissed: false);
    await tester.pump();

    expect(_lens(), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'L3.S3: the video subtree is never torn down or re-established across '
    'expand and collapse — same State, no dispose, no re-init',
    (tester) async {
      final log = <String>[];
      await _pumpStage(tester, videoSurface: _ProbeSurface(log: log));
      expect(log, ['init']);

      await _expandViaIcon(tester);
      expect(log, ['init'], reason: 'expanding must not remount the subtree');

      await tester.tap(find.byKey(learnerVideoFullScreenCollapseKey));
      await tester.pump();
      expect(_lens(), findsNothing);
      expect(log, ['init'], reason: 'collapsing must not remount the subtree');
      expect(find.byKey(_probeKey), findsOneWidget);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'L3.S3: expand and collapse push no route and pop no route; the ordinary '
    'back gesture collapses the lens and leaves the room standing',
    (tester) async {
      final observer = _RecordingNavigatorObserver();
      await _pumpStage(
        tester,
        videoSurface: const ColoredBox(key: _probeKey, color: Colors.green),
        observer: observer,
      );
      final pushesAtStart = observer.pushCount;

      await _expandViaIcon(tester);
      expect(observer.pushCount, pushesAtStart, reason: 'no route change');

      final navigator = tester.state<NavigatorState>(find.byType(Navigator));
      await navigator.maybePop();
      await tester.pump();

      expect(_lens(), findsNothing);
      expect(observer.popCount, 0, reason: 'the room route never pops');
      expect(find.byKey(_probeKey), findsOneWidget);
      expect(observer.pushCount, pushesAtStart);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets('L3.S3: Escape is an ordinary dismiss on desktop', (
    tester,
  ) async {
    await _pumpStage(tester, videoSurface: const ColoredBox(key: _probeKey, color: Colors.green));
    await _expandViaIcon(tester);
    expect(_lens(), findsOneWidget);

    await tester.sendKeyEvent(LogicalKeyboardKey.escape);
    await tester.pump();

    expect(_lens(), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'Decision (c): when the live state stops being live an open lens '
    'collapses, and a non-live stage offers no expand affordance',
    (tester) async {
      await _pumpStage(tester, videoSurface: const ColoredBox(key: _probeKey, color: Colors.green));
      await _expandViaIcon(tester);
      expect(_lens(), findsOneWidget);

      await _pumpStage(
        tester,
        videoSurface: const ColoredBox(key: _probeKey, color: Colors.green),
        lensActive: false,
      );
      await tester.pump();

      expect(_lens(), findsNothing);
      expect(find.byKey(_probeKey), findsOneWidget);
      expect(find.byKey(learnerVideoExpandAffordanceKey), findsNothing);

      await tester.tap(find.byKey(_probeKey), warnIfMissed: false);
      await tester.pump();
      expect(_lens(), findsNothing);
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'Decision (b): the reconnect-feedback band travels into the lens',
    (tester) async {
      await _pumpStage(
        tester,
        videoSurface: const ColoredBox(key: _probeKey, color: Colors.green),
        feedbackBand: const SizedBox(key: _bandKey, height: 40),
      );
      expect(find.byKey(_bandKey), findsNothing);

      await _expandViaIcon(tester);

      expect(
        find.descendant(of: _lens(), matching: find.byKey(_bandKey)),
        findsOneWidget,
      );
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'L3.S4/S5: for every placeholder of the reconciled enumeration the lens '
    'shows the same composed copy and semantic label as the room, and never '
    'asks the learner to act',
    (tester) async {
      final semantics = tester.ensureSemantics();
      for (final entry in _placeholderCases.entries) {
        final state = entry.value;
        final presentation = LearnerTeacherVideoContinuityPresentation.from(
          state,
        );
        final title = presentation.placeholderTitle!;
        final message = presentation.placeholderMessage!;

        await _pumpStage(tester, videoSurface: _learnerSurfaceFor(state));

        expect(
          find.text(title),
          findsOneWidget,
          reason: '${entry.key}: room title',
        );
        expect(find.bySemanticsLabel(presentation.semanticLabel), findsOne);

        await _expandViaIcon(tester);

        expect(_lens(), findsOneWidget);
        expect(
          find.descendant(of: _lens(), matching: find.text(title)),
          findsOneWidget,
          reason: '${entry.key}: lens title identical',
        );
        expect(
          find.descendant(of: _lens(), matching: find.text(message)),
          findsOneWidget,
          reason: '${entry.key}: lens message identical',
        );
        expect(find.text(title), findsOneWidget, reason: 'no second copy');
        expect(find.bySemanticsLabel(presentation.semanticLabel), findsOne);

        for (final forbidden in ['adda om', 'örsök igen', 'ppdatera sidan']) {
          expect(
            find.descendant(
              of: _lens(),
              matching: find.textContaining(forbidden),
            ),
            findsNothing,
            reason: '${entry.key}: lens must never ask the learner to act',
          );
        }

        expect(find.byKey(learnerVideoFullScreenCollapseKey), findsOneWidget);

        await tester.tap(find.byKey(learnerVideoFullScreenCollapseKey));
        await tester.pump();
        expect(_lens(), findsNothing);
        expect(
          find.text(title),
          findsOneWidget,
          reason: '${entry.key}: room copy after return',
        );
      }
      semantics.dispose();
      expect(tester.takeException(), isNull);
    },
  );

  testWidgets(
    'L3.S6: at a large text scale the 1.25 room slot keeps its ratio across '
    'expand and return, the lens fills the screen, and the copy stays',
    (tester) async {
      await _pumpStage(
        tester,
        videoSurface: _learnerSurfaceFor(VideoSurfaceState.waiting),
        aspectRatio: 1.25,
        textScale: 2,
      );

      final slotSize = tester.getSize(find.byType(AspectRatio));
      expect(slotSize.width / slotSize.height, closeTo(1.25, 0.001));

      await _expandViaIcon(tester);

      final lensSize = tester.getSize(_lens());
      final screen = tester.view.physicalSize / tester.view.devicePixelRatio;
      expect(lensSize, screen, reason: 'the lens is the whole screen');
      expect(
        find.descendant(
          of: _lens(),
          matching: find.text('Väntar på lärarens bild'),
        ),
        findsOneWidget,
      );

      await tester.tap(find.byKey(learnerVideoFullScreenCollapseKey));
      await tester.pump();

      final slotAfter = tester.getSize(find.byType(AspectRatio));
      expect(slotAfter.width / slotAfter.height, closeTo(1.25, 0.001));
      expect(find.text('Väntar på lärarens bild'), findsOneWidget);
      expect(tester.takeException(), isNull);
    },
  );
}
