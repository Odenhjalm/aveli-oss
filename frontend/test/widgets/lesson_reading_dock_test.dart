import 'dart:convert';
import 'dart:io';
import 'dart:ui' as ui;

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter/services.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/data/models/home_player_library.dart';
import 'package:aveli/data/models/text_bundle.dart';
import 'package:aveli/editor/document/lesson_document.dart';
import 'package:aveli/editor/document/lesson_document_renderer.dart';
import 'package:aveli/editor/document/lesson_paper_paragraph.dart';
import 'package:aveli/features/assessments/application/assessment_providers.dart';
import 'package:aveli/features/courses/application/course_providers.dart';
import 'package:aveli/features/courses/data/courses_repository.dart';
import 'package:aveli/features/courses/data/lesson_view_surface.dart';
import 'package:aveli/features/courses/presentation/lesson_page.dart';
import 'package:aveli/features/courses/presentation/lesson_timeline_widget.dart';
import 'package:aveli/features/home/application/ambient_home_audio_runtime_bridge.dart';
import 'package:aveli/features/home/application/home_audio_controller.dart';
import 'package:aveli/features/home/application/home_audio_session_controller.dart';
import 'package:aveli/features/home/data/home_audio_repository.dart';
import 'package:aveli/features/home/presentation/widgets/home_audio_section.dart';
import 'package:aveli/shared/media/runtime/ambient_media_runtime_controller.dart';
import 'package:aveli/shared/media/runtime/ambient_media_shell_host.dart';
import 'package:aveli/shared/theme/light_theme.dart';
import 'package:aveli/shared/utils/resolved_media_contract.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';

import '../features/widget_screenshots/iphone_widget_screenshot_test_helpers.dart'
    show TestImageHttpOverrides, appShellTestOverrides;
import '../helpers/fake_home_audio_engine.dart';

const _evidenceDir = String.fromEnvironment('AVELI_DOCK_EVIDENCE_DIR');
const _increase = ValueKey('lesson-paper-scale-increase');
const _decrease = ValueKey('lesson-paper-scale-decrease');
const _sample = 'ÅÄÖ åäö – Jag går på bryggan. J G P Q Y j g p q y.';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  late HttpOverrides? previousHttp;
  setUpAll(() async {
    previousHttp = HttpOverrides.current;
    HttpOverrides.global = TestImageHttpOverrides();
  });
  tearDownAll(() => HttpOverrides.global = previousHttp);

  for (final width in [320.0, 390.0, 800.0, 1200.0, 1440.0]) {
    for (final systemScale in [1.0, 2.0]) {
      testWidgets('fixed reading dock at $width with text scale $systemScale', (
        tester,
      ) async {
        final fixture = await _pumpLesson(
          tester,
          width: width,
          systemScale: systemScale,
        );
        await tester.tap(find.text('Papper'));
        await tester.pumpAndSettle();
        final mode = find.byType(LessonDocumentReadingModeToggle);
        final scale = find.byType(LessonPaperScaleControls);
        final player = find.byType(HomeAudioSection);
        final initialMode = tester.getRect(mode);
        final initialScale = tester.getRect(scale);
        final initialPlayer = tester.getRect(player);
        final initialTimeline = tester.getRect(
          find.byType(CompactLessonTimeline),
        );
        _expectInside(tester, mode);
        _expectInside(tester, scale);
        expect(initialScale.top, greaterThanOrEqualTo(initialMode.bottom));
        if (width >= 1200) {
          expect(initialMode.left, greaterThanOrEqualTo(initialPlayer.right));
          expect(initialMode.top, lessThan(initialPlayer.top + 40));
        } else if (width <= 390) {
          expect(initialMode.top, greaterThanOrEqualTo(initialPlayer.bottom));
        }
        expect(
          initialTimeline.top,
          greaterThanOrEqualTo(initialScale.bottom),
          reason: 'Content clears the complete measured pinned header.',
        );
        final scene = '${width.toInt()}-system${(systemScale * 100).toInt()}';
        await _capture(tester, fixture, '$scene-start');

        fixture.scroll.jumpTo(100);
        await tester.pumpAndSettle();
        expect(
          tester.getRect(find.byType(CompactLessonTimeline)).top,
          closeTo(initialTimeline.top - 100, .01),
        );
        fixture.scroll.jumpTo(400);
        await tester.pumpAndSettle();
        expect(tester.getRect(mode), initialMode);
        expect(tester.getRect(scale), initialScale);
        expect(tester.getRect(player), initialPlayer);
        if (find.byType(CompactLessonTimeline).evaluate().isNotEmpty) {
          expect(
            tester.getRect(find.byType(CompactLessonTimeline)).top,
            closeTo(initialTimeline.top - 400, .01),
          );
        }
        await _capture(tester, fixture, '$scene-scroll400');

        for (final percent in [125, 150, 175, 200]) {
          await tester.tap(find.byKey(_increase));
          await tester.pumpAndSettle();
          expect(
            tester.widget<LessonPaperScaleControls>(scale).percent,
            percent,
          );
          expect(tester.getRect(mode), initialMode);
          expect(tester.getRect(scale), initialScale);
        }
        _expectPaperBaselines(tester);
        await _capture(tester, fixture, '$scene-maximum');
        await tester.tap(find.byKey(_increase), warnIfMissed: false);
        await tester.pumpAndSettle();
        expect(tester.widget<LessonPaperScaleControls>(scale).percent, 200);
        await tester.tap(find.byKey(_decrease));
        await tester.pumpAndSettle();
        expect(tester.widget<LessonPaperScaleControls>(scale).percent, 175);
        await tester.tap(find.text('Glas'));
        await tester.pumpAndSettle();
        expect(scale, findsNothing);
        expect(tester.getRect(mode), initialMode);
        await tester.tap(find.text('Papper'));
        await tester.pumpAndSettle();
        expect(tester.widget<LessonPaperScaleControls>(scale).percent, 175);
        expect(tester.getRect(scale), initialScale);
        expect(tester.takeException(), isNull);
      });
    }
  }

  for (final systemScale in [1.0, 2.0]) {
    testWidgets(
      'resize retains focused scale, open playlist and playing audio $systemScale',
      (tester) async {
        final fixture = await _pumpLesson(tester, systemScale: systemScale);
        await tester.tap(find.text('Papper'));
        await tester.pumpAndSettle();
        await tester.tap(find.byKey(const ValueKey('home-player-play-button')));
        await tester.pumpAndSettle();
        final engine = fixture.factory.single;
        engine.emitProgress(const Duration(seconds: 42));
        await tester.pump();
        await tester.tap(
          find.byKey(const ValueKey('home-audio-track-list-toggle')),
        );
        await tester.pumpAndSettle();
        final playlist = find.byKey(
          const ValueKey('home-audio-track-list-scroll'),
        );
        final playlistPosition = tester
            .state<ScrollableState>(
              find.descendant(of: playlist, matching: find.byType(Scrollable)),
            )
            .position;
        await tester.drag(playlist, const Offset(0, -80));
        await tester.pumpAndSettle();
        expect(playlistPosition.pixels, greaterThan(0));
        final playlistOffset = playlistPosition.pixels;
        final playerState = tester.state(find.byType(HomeAudioSection));
        final lessonState = tester.state(find.byType(LessonPage));
        fixture.scroll.jumpTo(400);
        await tester.pumpAndSettle();

        final focus = tester
            .widget<FocusableActionDetector>(
              find.descendant(
                of: find.byKey(_increase),
                matching: find.byType(FocusableActionDetector),
              ),
            )
            .focusNode!;
        focus.requestFocus();
        await tester.pump();
        expect(focus.hasFocus, isTrue);
        for (final width in [390.0, 800.0, 1440.0]) {
          tester.view.physicalSize = Size(width, 1000);
          await tester.pumpAndSettle();
          expect(
            tester.state(find.byType(HomeAudioSection)),
            same(playerState),
          );
          expect(tester.state(find.byType(LessonPage)), same(lessonState));
          expect(focus.hasFocus, isTrue);
          expect(
            find.byKey(const ValueKey('home-audio-track-list')),
            findsOneWidget,
          );
          expect(playlistPosition.pixels, closeTo(playlistOffset, .01));
          expect(fixture.scroll.pixels, closeTo(400, .01));
          _expectInside(tester, find.byType(LessonDocumentReadingModeToggle));
          _expectInside(tester, find.byType(LessonPaperScaleControls));
          final material = tester.widget<Material>(
            find.descendant(
              of: find.byKey(_increase),
              matching: find.byType(Material),
            ),
          );
          expect((material.shape! as RoundedRectangleBorder).side.width, 2);
        }
        await tester.sendKeyEvent(LogicalKeyboardKey.enter);
        await tester.pumpAndSettle();
        expect(
          tester
              .widget<LessonPaperScaleControls>(
                find.byType(LessonPaperScaleControls),
              )
              .percent,
          125,
        );
        expect(focus.hasFocus, isTrue);

        for (final label in ['Glas', 'Papper']) {
          final modeFocus = Focus.of(tester.element(find.text(label)));
          modeFocus.requestFocus();
          await tester.pump();
          await tester.sendKeyEvent(LogicalKeyboardKey.enter);
          await tester.pumpAndSettle();
          expect(modeFocus.hasFocus, isTrue);
          expect(Focus.of(tester.element(find.text(label))), same(modeFocus));
          expect(
            tester.state(find.byType(HomeAudioSection)),
            same(playerState),
          );
          expect(
            find.byKey(const ValueKey('home-audio-track-list')),
            findsOneWidget,
          );
          expect(playlistPosition.pixels, closeTo(playlistOffset, .01));
          expect(
            find.byType(LessonPaperScaleControls),
            label == 'Glas' ? findsNothing : findsOneWidget,
          );
        }
        expect(fixture.factory.createCount, 1);
        expect(engine.loadedUrls, hasLength(1));
        expect(engine.playCalls, 1);
        expect(engine.pauseCalls, 0);
        expect(engine.disposeCalls, 0);
        expect(engine.currentPosition, const Duration(seconds: 42));
        expect(
          fixture.container.read(homeAudioSessionControllerProvider).isPlaying,
          isTrue,
        );
        expect(tester.takeException(), isNull);
      },
    );
  }

  for (final systemScale in [1.0, 2.0]) {
    testWidgets(
      'player sliders remain usable beside or above dock at 800, scale $systemScale',
      (tester) async {
        final fixture = await _pumpLesson(
          tester,
          width: 800,
          systemScale: systemScale,
        );
        await tester.tap(find.text('Papper'));
        await tester.pumpAndSettle();
        final player = tester.getRect(find.byType(HomeAudioSection));
        final mode = tester.getRect(
          find.byType(LessonDocumentReadingModeToggle),
        );
        if (systemScale == 1) {
          expect(mode.left, greaterThan(player.right));
        } else {
          expect(mode.top, greaterThan(player.bottom));
        }
        fixture.scroll.jumpTo(400);
        await tester.pumpAndSettle();
        final engine = fixture.factory.single;
        final position = tester.getRect(
          find.byKey(const ValueKey('home-player-position-slider')),
        );
        final volume = tester.getRect(
          find.byKey(const ValueKey('home-player-volume-slider')),
        );
        expect(position.width, greaterThanOrEqualTo(96));
        expect(volume.width, greaterThanOrEqualTo(96));
        await tester.tapAt(
          Offset(position.left + position.width * .25, position.center.dy),
        );
        await tester.pumpAndSettle();
        final firstSeek = engine.seekHistory.last;
        await tester.tapAt(
          Offset(position.left + position.width * .75, position.center.dy),
        );
        await tester.pumpAndSettle();
        expect(
          engine.seekHistory.last - firstSeek,
          greaterThan(const Duration(seconds: 30)),
        );
        await tester.tapAt(
          Offset(volume.left + volume.width * .25, volume.center.dy),
        );
        await tester.pumpAndSettle();
        final firstVolume = engine.volumeHistory.last;
        await tester.tapAt(
          Offset(volume.left + volume.width * .75, volume.center.dy),
        );
        await tester.pumpAndSettle();
        expect(engine.volumeHistory.last - firstVolume, greaterThan(.25));
        expect(tester.takeException(), isNull);
      },
    );
  }

  testWidgets(
    'reading controls remain fixed and usable without an ambient slot',
    (tester) async {
      final fixture = await _pumpLesson(
        tester,
        showPlayer: false,
        width: 390,
        systemScale: 2,
      );
      expect(find.byType(HomeAudioSection), findsNothing);
      await tester.tap(find.text('Papper'));
      await tester.pumpAndSettle();
      final rect = tester.getRect(find.byType(LessonPaperScaleControls));
      fixture.scroll.jumpTo(700);
      await tester.pumpAndSettle();
      expect(tester.getRect(find.byType(LessonPaperScaleControls)), rect);
      await tester.tap(find.byKey(_increase));
      await tester.pumpAndSettle();
      expect(
        tester
            .widget<LessonPaperScaleControls>(
              find.byType(LessonPaperScaleControls),
            )
            .percent,
        125,
      );
      _expectInside(tester, find.byType(LessonDocumentReadingModeToggle));
      expect(tester.takeException(), isNull);
    },
  );

  for (final document in [null, const LessonDocument(blocks: [])]) {
    testWidgets(
      'exercise-only lesson has one dock with ${document == null ? 'missing' : 'empty'} main document',
      (tester) async {
        await _pumpLesson(
          tester,
          surface: _surface(document: document, exercises: true),
        );
        expect(find.byType(LessonDocumentReadingModeToggle), findsOneWidget);
        await tester.tap(find.text('Papper'));
        await tester.pumpAndSettle();
        await tester.tap(find.byKey(_increase));
        await tester.pumpAndSettle();
        expect(find.byType(LessonPaperScaleControls), findsOneWidget);
        final preview = tester.widget<LessonDocumentPreview>(
          find.byType(LessonDocumentPreview),
        );
        expect(preview.paperScalePercent, 125);
        expect(find.byType(CompactLessonTimeline), findsOneWidget);
        expect(tester.takeException(), isNull);
      },
    );
  }

  testWidgets('empty lesson has no reading controls and keeps its timeline', (
    tester,
  ) async {
    await _pumpLesson(
      tester,
      surface: _surface(document: const LessonDocument(blocks: [])),
    );
    expect(find.byType(LessonDocumentReadingModeToggle), findsNothing);
    expect(find.byType(LessonPaperScaleControls), findsNothing);
    expect(find.byType(CompactLessonTimeline), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'missing scale catalog leaves the mode dock and content available',
    (tester) async {
      final fixture = await _pumpLesson(
        tester,
        surface: _surface(document: _document(), catalog: false),
      );
      await tester.tap(find.text('Papper'));
      await tester.pumpAndSettle();
      expect(find.byType(LessonPaperScaleControls), findsNothing);
      expect(find.byType(LessonPaperParagraph), findsWidgets);
      final before = tester.getRect(
        find.byType(LessonDocumentReadingModeToggle),
      );
      fixture.scroll.jumpTo(400);
      await tester.pumpAndSettle();
      expect(
        tester.getRect(find.byType(LessonDocumentReadingModeToggle)),
        before,
      );
      expect(tester.takeException(), isNull);
    },
  );
}

void _expectInside(WidgetTester tester, Finder finder) {
  final rect = tester.getRect(finder);
  expect(rect.left, greaterThanOrEqualTo(0));
  expect(rect.right, lessThanOrEqualTo(tester.view.physicalSize.width));
  expect(rect.top, greaterThanOrEqualTo(0));
  expect(rect.bottom, lessThanOrEqualTo(tester.view.physicalSize.height));
}

void _expectPaperBaselines(WidgetTester tester) {
  var lineCount = 0;
  for (final element in find.byType(LessonPaperParagraph).evaluate()) {
    final paragraph = element.renderObject! as RenderLessonPaperParagraph;
    final lines = paragraph.lineMetrics;
    if (!paragraph.paintGuides || lines.isEmpty) continue;
    final guides = paragraph.guideBaselines;
    expect(guides.length, lines.length);
    for (var index = 0; index < lines.length; index++) {
      expect(guides[index], closeTo(lines[index].baseline, .001));
    }
    expect(
      lines.first.baseline - lines.first.ascent,
      greaterThanOrEqualTo(-.51),
    );
    expect(
      lines.last.baseline + lines.last.descent,
      lessThanOrEqualTo(paragraph.size.height + .51),
    );
    for (var index = 1; index < lines.length; index++) {
      expect(
        lines[index].baseline - lines[index].ascent,
        greaterThanOrEqualTo(
          lines[index - 1].baseline + lines[index - 1].descent - .51,
        ),
      );
    }
    for (final word in RegExp(
      r'\S+',
    ).allMatches(paragraph.text.toPlainText())) {
      for (final box in paragraph.getBoxesForSelection(
        TextSelection(baseOffset: word.start, extentOffset: word.end),
      )) {
        expect(box.top, greaterThanOrEqualTo(-.1));
        expect(box.bottom, lessThanOrEqualTo(paragraph.size.height + .1));
        expect(box.left, greaterThanOrEqualTo(-.1));
        expect(box.right, lessThanOrEqualTo(paragraph.size.width + .1));
      }
    }
    lineCount += lines.length;
  }
  expect(lineCount, greaterThan(50));
}

Future<void> _capture(
  WidgetTester tester,
  _Fixture fixture,
  String name,
) async {
  if (_evidenceDir.isEmpty) return;
  Map<String, double> rect(Finder finder) {
    final value = tester.getRect(finder);
    return {
      'x': value.left,
      'y': value.top,
      'width': value.width,
      'height': value.height,
    };
  }

  final measurements = {
    'viewportWidth': tester.view.physicalSize.width,
    'scrollOffset': fixture.scroll.pixels,
    'player': rect(find.byType(HomeAudioSection)),
    'mode': rect(find.byType(LessonDocumentReadingModeToggle)),
    'scale': rect(find.byType(LessonPaperScaleControls)),
    'positionSlider': rect(
      find.byKey(const ValueKey('home-player-position-slider')),
    ),
    'volumeSlider': rect(
      find.byKey(const ValueKey('home-player-volume-slider')),
    ),
    'percent': tester
        .widget<LessonPaperScaleControls>(find.byType(LessonPaperScaleControls))
        .percent,
  };
  final boundary =
      fixture.captureKey.currentContext!.findRenderObject()!
          as RenderRepaintBoundary;
  await tester.runAsync(() async {
    await Directory(_evidenceDir).create(recursive: true);
    final image = await boundary.toImage();
    try {
      final bytes = await image.toByteData(format: ui.ImageByteFormat.png);
      await File(
        '$_evidenceDir/$name.png',
      ).writeAsBytes(bytes!.buffer.asUint8List());
      await File(
        '$_evidenceDir/$name.json',
      ).writeAsString(const JsonEncoder.withIndent('  ').convert(measurements));
    } finally {
      image.dispose();
    }
  });
}

class _Fixture {
  const _Fixture(this.container, this.factory, this.scroll, this.captureKey);
  final ProviderContainer container;
  final FakeHomeAudioEngineFactory factory;
  final ScrollPosition scroll;
  final GlobalKey captureKey;
}

Future<_Fixture> _pumpLesson(
  WidgetTester tester, {
  double width = 1440,
  double systemScale = 1,
  bool showPlayer = true,
  LessonViewSurface? surface,
}) async {
  tester.view.physicalSize = Size(width, 1000);
  tester.view.devicePixelRatio = 1;
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  final lesson = surface ?? _surface(document: _document());
  final factory = FakeHomeAudioEngineFactory();
  final captureKey = GlobalKey();
  final router = GoRouter(
    initialLocation: '/lesson/dock-probe',
    routes: [
      GoRoute(
        path: RoutePath.lesson,
        name: AppRoute.lesson,
        builder: (_, _) => const LessonPage(lessonId: 'dock-probe'),
      ),
    ],
  );
  final container = ProviderContainer(
    overrides: [
      ...appShellTestOverrides(),
      lessonDetailProvider.overrideWith((ref, id) async => lesson),
      courseEntryViewProvider.overrideWith((ref, id) async => _course()),
      courseAssessmentsProvider.overrideWith(
        (ref, id) async => throw StateError('No assessment in this test'),
      ),
      homeAudioProvider.overrideWith(_FixtureAudio.new),
      homeAudioEngineFactoryProvider.overrideWithValue(factory.create),
      ambientMediaRuntimeAuthGateProvider.overrideWithValue(showPlayer),
      ambientMediaShellRenderBuilderProvider.overrideWithValue(
        (context, state) => const HomeAudioSection(),
      ),
    ],
  );
  addTearDown(container.dispose);
  addTearDown(router.dispose);
  container
      .read(ambientMediaRuntimeControllerProvider.notifier)
      .applyRoutePath('/lesson/dock-probe');
  await tester.pumpWidget(
    UncontrolledProviderScope(
      container: container,
      child: RepaintBoundary(
        key: captureKey,
        child: _Harness(router: router, systemScale: systemScale),
      ),
    ),
  );
  await tester.pumpAndSettle();
  final scroll = tester
      .state<ScrollableState>(
        find
            .descendant(
              of: find.byType(AppScaffold),
              matching: find.byType(Scrollable),
            )
            .first,
      )
      .position;
  return _Fixture(container, factory, scroll, captureKey);
}

class _Harness extends ConsumerWidget {
  const _Harness({required this.router, required this.systemScale});
  final GoRouter router;
  final double systemScale;
  @override
  Widget build(BuildContext context, WidgetRef ref) {
    ref.watch(ambientHomeAudioRuntimeBridgeProvider);
    return MaterialApp.router(
      debugShowCheckedModeBanner: false,
      theme: buildLightTheme(),
      routerConfig: router,
      builder: (context, child) => MediaQuery(
        data: MediaQuery.of(
          context,
        ).copyWith(textScaler: TextScaler.linear(systemScale)),
        child: child!,
      ),
    );
  }
}

LessonDocument _document() => LessonDocument(
  blocks: [
    const LessonParagraphBlock(children: [LessonTextRun(_sample)]),
    LessonParagraphBlock(
      children: [
        LessonTextRun(
          List.filled(100, '$_sample Läs lugnt och följ raden.').join(' '),
        ),
      ],
    ),
    const LessonHeadingBlock(
      level: 2,
      children: [LessonTextRun('Läs och lyssna – ÅÄÖ')],
    ),
    const LessonParagraphBlock(
      children: [
        LessonTextRun('Fet: $_sample ', marks: [LessonInlineMark.bold]),
        LessonTextRun('Kursiv: $_sample ', marks: [LessonInlineMark.italic]),
        LessonTextRun(
          'Länk: $_sample',
          marks: [LessonLinkMark('https://example.invalid')],
        ),
      ],
    ),
    const LessonListBlock.bullet(
      items: [
        LessonListItem(children: [LessonTextRun(_sample)]),
      ],
    ),
    for (var index = 0; index < 35; index++)
      LessonParagraphBlock(
        children: [LessonTextRun('Stycke $index: $_sample')],
      ),
  ],
);

LessonViewSurface _surface({
  LessonDocument? document,
  bool exercises = false,
  bool catalog = true,
}) => LessonViewSurface(
  lesson: LessonViewLesson(
    id: 'dock-probe',
    courseId: 'dock-course',
    lessonTitle: 'Läsning med svenska tecken',
    position: 1,
    contentDocument: document,
  ),
  navigation: const LessonViewNavigation(
    previousLessonId: null,
    nextLessonId: null,
  ),
  access: const LessonViewAccess(
    hasAccess: true,
    isEnrolled: true,
    isInDrip: false,
    isPremium: false,
    canEnroll: false,
    canPurchase: false,
  ),
  progression: const LessonViewProgression(unlocked: true, reason: 'available'),
  media: const [],
  exercises: [
    if (exercises)
      LessonViewExercise(
        exerciseId: 'dock-exercise',
        lessonId: 'dock-probe',
        exerciseTitle: 'Reflektion',
        position: 1,
        progression: const LessonViewExerciseProgression(
          unlocked: true,
          reason: 'available',
        ),
        media: const [],
        contentDocument: _document(),
      ),
  ],
  textBundles: [
    if (catalog)
      TextBundle(
        bundleId: 'course_lesson.chrome.v1',
        locale: 'sv-SE',
        version: 'fixture',
        hash: 'fixture',
        texts: {
          'course_lesson.lesson.paper_scale.label': const TextNode(
            value: 'Textstorlek',
          ),
          'course_lesson.lesson.paper_scale.decrease': const TextNode(
            value: 'Minska textstorlek',
          ),
          'course_lesson.lesson.paper_scale.increase': const TextNode(
            value: 'Öka textstorlek',
          ),
          for (final percent in LessonPaperScaleTexts.percentages)
            'course_lesson.lesson.paper_scale.percent_$percent': TextNode(
              value: '$percent %',
            ),
        },
      ),
  ],
);

CourseEntryViewData _course() => CourseEntryViewData(
  course: const CourseEntryCourseData(
    id: 'dock-course',
    slug: 'dock-course',
    title: 'Läs i egen takt',
    description: null,
    teacherIdentity: null,
    cover: null,
    requiredEnrollmentSource: null,
    premium: false,
    priceAmountCents: null,
    priceCurrency: null,
    formattedPrice: null,
    sellable: false,
  ),
  lessons: [
    for (var index = 0; index < 5; index++)
      CourseEntryLessonShellData(
        id: index == 0 ? 'dock-probe' : 'dock-$index',
        lessonTitle: 'Lektion $index',
        position: index + 1,
        availability: const CourseEntryLessonAvailabilityData(
          state: 'unlocked',
          canOpen: true,
          reasonCode: null,
          reasonText: null,
          nextUnlockAt: null,
        ),
        progression: const CourseEntryLessonProgressionData(
          state: 'current',
          completedAt: null,
          isNextRecommended: false,
          isOptional: false,
        ),
      ),
  ],
  access: const CourseEntryAccessData(
    isEnrolled: true,
    isInDrip: false,
    isInAnyIntroDrip: false,
    enrollAllowed: false,
    purchaseAllowed: false,
  ),
  cta: const CourseEntryCtaData(
    type: 'continue',
    textId: 'course.cta.continue',
    enabled: true,
    reasonCode: null,
    reasonText: null,
    price: null,
    action: {'type': 'lesson', 'lesson_id': 'dock-probe'},
  ),
  pricing: null,
  textBundles: const [],
);

class _FixtureAudio extends HomeAudioController {
  @override
  Future<HomeAudioState> build() async => HomeAudioState(
    items: [
      for (var index = 0; index < 8; index++)
        HomeAudioFeedItem(
          sourceType: HomeAudioSourceType.directUpload,
          title: 'Stillhet $index',
          teacherId: 'fixture-teacher',
          createdAt: DateTime.utc(2026, 10, 22),
          media: ResolvedMediaData(
            mediaId: 'ambient-$index',
            state: 'ready',
            resolvedUrl: 'https://assets.test/ambient-$index.mp3',
          ),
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
  @override
  Future<void> refresh({bool silent = false}) async {}
}
