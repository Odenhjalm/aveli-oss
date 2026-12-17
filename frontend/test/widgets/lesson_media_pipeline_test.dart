import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'dart:ui' as ui;

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/env/app_config.dart';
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
import 'package:aveli/shared/data/app_render_inputs_repository.dart';
import 'package:aveli/shared/media/aveli_lesson_image.dart';
import 'package:aveli/shared/media/aveli_lesson_media_player.dart';
import 'package:aveli/shared/media/runtime/ambient_media_shell_host.dart';
import 'package:aveli/shared/utils/media_pipeline_progress.dart';
import 'package:aveli/shared/utils/resolved_media_contract.dart';
import 'package:aveli/shared/widgets/brand_logo_image.dart';
import 'package:aveli/shared/widgets/brand_header.dart';
import 'package:aveli/widgets/app_logo.dart';
import 'package:aveli/widgets/base_page.dart';

import '../helpers/lesson_paper_test_helpers.dart';

const _lessonFooterEmblemKey = ValueKey<String>('lesson_footer_emblem');

LessonViewSurface _buildLessonData({
  required List<LessonViewMediaItem> media,
  LessonDocument? contentDocument = _defaultLessonDocument,
  String id = 'lesson-1',
  String lessonTitle = 'Backend lesson title',
  int position = 1,
  String? previousLessonId,
  String? nextLessonId,
  LessonViewCTA? cta,
  LessonViewPricing? pricing,
  CourseAccessLessonReleaseProjection? lessonRelease,
  LessonViewProgression? progression,
  List<LessonViewExercise> exercises = const <LessonViewExercise>[],
}) {
  final unlocked = contentDocument != null;
  return LessonViewSurface(
    lesson: LessonViewLesson(
      id: id,
      courseId: 'course-1',
      lessonTitle: lessonTitle,
      position: position,
      contentDocument: contentDocument,
    ),
    navigation: LessonViewNavigation(
      previousLessonId: previousLessonId,
      nextLessonId: nextLessonId,
    ),
    access: LessonViewAccess(
      hasAccess: unlocked,
      isEnrolled: unlocked,
      isInDrip: !unlocked,
      isPremium: false,
      canEnroll: !unlocked,
      canPurchase: false,
    ),
    cta: cta,
    textBundles: _courseTextBundles,
    pricing: pricing,
    lessonRelease: lessonRelease,
    progression:
        progression ??
        LessonViewProgression(
          unlocked: unlocked,
          reason: unlocked ? 'available' : 'drip',
        ),
    media: unlocked ? media : const <LessonViewMediaItem>[],
    exercises: exercises,
  );
}

const LessonDocument _defaultLessonDocument = LessonDocument(
  blocks: [
    LessonHeadingBlock(level: 2, children: [LessonTextRun('Lektion')]),
  ],
);

const AppRenderInputs _testAppRenderInputs = AppRenderInputs(
  brand: BrandRenderInputs(
    logo: BrandLogoRenderInput(resolvedUrl: 'https://cdn.test/logo.png'),
  ),
  ui: UiRenderInputs(
    backgrounds: UiBackgroundRenderInputs(
      defaultBackground: UiBackgroundRenderInput(
        resolvedUrl: 'https://cdn.test/default.jpg',
      ),
      lesson: UiBackgroundRenderInput(
        resolvedUrl: 'https://cdn.test/lesson.jpg',
      ),
      observatory: UiBackgroundRenderInput(
        resolvedUrl: 'https://cdn.test/observatory.jpg',
      ),
    ),
  ),
);

LessonDocument _paragraphDocument(List<String> paragraphs) {
  return LessonDocument(
    blocks: [
      for (final paragraph in paragraphs)
        LessonParagraphBlock(children: [LessonTextRun(paragraph)]),
    ],
  );
}

LessonDocument _mediaDocument({
  required String mediaType,
  required String lessonMediaId,
  List<String> paragraphs = const <String>[],
}) {
  return LessonDocument(
    blocks: [
      for (final paragraph in paragraphs)
        LessonParagraphBlock(children: [LessonTextRun(paragraph)]),
      LessonMediaBlock(mediaType: mediaType, lessonMediaId: lessonMediaId),
    ],
  );
}

LessonViewMediaItem _lessonMediaItem({
  required String id,
  required String mediaType,
  required String state,
  String? resolvedUrl,
}) {
  return LessonViewMediaItem(
    lessonMediaId: id,
    position: 1,
    mediaType: mediaType,
    media: ResolvedMediaData(
      mediaId: 'asset-1',
      state: state,
      resolvedUrl: resolvedUrl,
    ),
  );
}

CourseEntryViewData _courseEntryViewForLesson(
  LessonViewSurface data, {
  List<CourseEntryLessonShellData>? lessons,
}) {
  return CourseEntryViewData(
    course: CourseEntryCourseData(
      id: data.lesson.courseId,
      slug: 'course-1',
      title: 'Course One',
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
    lessons:
        lessons ??
        [
          _courseEntryLesson(
            id: data.lesson.id,
            title: data.lesson.lessonTitle,
            position: data.lesson.position,
            progression: const CourseEntryLessonProgressionData(
              state: 'current',
              completedAt: null,
              isNextRecommended: true,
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
    cta: CourseEntryCtaData(
      type: 'continue',
      textId: 'course.cta.continue',
      enabled: true,
      reasonCode: null,
      reasonText: null,
      price: null,
      action: {'type': 'lesson', 'lesson_id': data.lesson.id},
    ),
    pricing: null,
    textBundles: _courseTextBundles,
  );
}

CourseEntryLessonShellData _courseEntryLesson({
  required String id,
  required String title,
  required int position,
  required CourseEntryLessonProgressionData progression,
  CourseEntryLessonAvailabilityData availability =
      const CourseEntryLessonAvailabilityData(
        state: 'unlocked',
        canOpen: true,
        reasonCode: null,
        reasonText: null,
        nextUnlockAt: null,
      ),
}) {
  return CourseEntryLessonShellData(
    id: id,
    lessonTitle: title,
    position: position,
    availability: availability,
    progression: progression,
  );
}

Finder _lessonAudioMediaPlayerFinder() {
  return find.byWidgetPredicate(
    (widget) => widget is AveliLessonMediaPlayer && widget.kind == 'audio',
    description: 'AveliLessonMediaPlayer(kind: audio)',
  );
}

Object? _takeUnexpectedException(WidgetTester tester) {
  Object? unexpected;
  Object? current;
  while ((current = tester.takeException()) != null) {
    if (current is NetworkImageLoadException) {
      continue;
    }
    if (current.toString().startsWith('Multiple exceptions')) {
      continue;
    }
    unexpected ??= current;
  }
  return unexpected;
}

void _setLessonSurfaceSize(WidgetTester tester, Size size) {
  final view = tester.view;
  view.physicalSize = size;
  view.devicePixelRatio = 1.0;
}

void _resetLessonSurfaceSize(WidgetTester tester) {
  final view = tester.view;
  view.resetPhysicalSize();
  view.resetDevicePixelRatio();
}

Future<Size> _expectLessonNavigationButtonInsideViewport(
  WidgetTester tester,
  Finder button, {
  required double viewportWidth,
  required String reason,
}) async {
  await tester.ensureVisible(button);
  await tester.pumpAndSettle();
  final rect = tester.getRect(button);
  expect(rect.left, greaterThanOrEqualTo(-0.5), reason: reason);
  expect(rect.right, lessThanOrEqualTo(viewportWidth + 0.5), reason: reason);
  return tester.getSize(button);
}

Future<void> _expectLessonNavigationButtonsEqualWidth(
  WidgetTester tester, {
  required double viewportWidth,
  required String context,
}) async {
  final previousButton = find.widgetWithText(FilledButton, 'Föregående');
  final nextButton = find.widgetWithText(FilledButton, 'Nästa');

  expect(previousButton, findsOneWidget, reason: context);
  expect(nextButton, findsOneWidget, reason: context);

  final previousSize = await _expectLessonNavigationButtonInsideViewport(
    tester,
    previousButton,
    viewportWidth: viewportWidth,
    reason: '$context previous button stays inside viewport',
  );
  final nextSize = await _expectLessonNavigationButtonInsideViewport(
    tester,
    nextButton,
    viewportWidth: viewportWidth,
    reason: '$context next button stays inside viewport',
  );

  expect(
    previousSize.width,
    closeTo(nextSize.width, 0.5),
    reason: '$context buttons have equal visual width',
  );
  expect(
    previousSize.width,
    lessThanOrEqualTo(220.5),
    reason: '$context previous button keeps compact footprint',
  );
  expect(
    nextSize.width,
    lessThanOrEqualTo(220.5),
    reason: '$context next button keeps compact footprint',
  );
}

List<String> _numberedParagraphs(int count) {
  return List<String>.generate(
    count,
    (index) => 'Scroll paragraph ${index + 1}',
  );
}

Finder _footerLogoImageFinder() {
  return find.descendant(
    of: find.byKey(_lessonFooterEmblemKey),
    matching: find.byType(BrandLogoImage),
  );
}

Future<void> _pumpLessonPage(
  WidgetTester tester, {
  required LessonViewSurface data,
  GlobalKey? captureKey,
  VoidCallback? onLessonLoad,
  LessonViewSurface Function()? readLesson,
  CourseEntryViewData? courseEntryView,
  AppConfig appConfig = const AppConfig(
    apiBaseUrl: 'http://localhost',
    subscriptionsEnabled: false,
  ),
}) async {
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        appConfigProvider.overrideWithValue(appConfig),
        appRenderInputsProvider.overrideWith(
          (ref) async => _testAppRenderInputs,
        ),
        lessonDetailProvider.overrideWith((ref, lessonId) async {
          onLessonLoad?.call();
          return readLesson?.call() ?? data;
        }),
        courseEntryViewProvider.overrideWith(
          (ref, courseIdOrSlug) async =>
              courseEntryView ?? _courseEntryViewForLesson(data),
        ),
        courseAssessmentsProvider.overrideWith(
          (ref, courseId) async =>
              throw StateError('No assessments in the media harness'),
        ),
      ],
      child: RepaintBoundary(
        key: captureKey,
        child: const MaterialApp(
          debugShowCheckedModeBanner: false,
          home: LessonPage(lessonId: 'lesson-1'),
        ),
      ),
    ),
  );
}

Future<void> _pumpLessonPageLoading(WidgetTester tester) async {
  final pendingLesson = Completer<LessonViewSurface>();
  addTearDown(() {
    if (!pendingLesson.isCompleted) {
      pendingLesson.complete(_buildLessonData(media: const []));
    }
  });

  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        appConfigProvider.overrideWithValue(
          const AppConfig(
            apiBaseUrl: 'http://localhost',
            subscriptionsEnabled: false,
          ),
        ),
        appRenderInputsProvider.overrideWith(
          (ref) async => _testAppRenderInputs,
        ),
        lessonDetailProvider.overrideWith(
          (ref, lessonId) => pendingLesson.future,
        ),
      ],
      child: const MaterialApp(home: LessonPage(lessonId: 'lesson-1')),
    ),
  );
}

Future<void> _pumpLessonPageWithError(WidgetTester tester) async {
  await tester.pumpWidget(
    ProviderScope(
      overrides: [
        appConfigProvider.overrideWithValue(
          const AppConfig(
            apiBaseUrl: 'http://localhost',
            subscriptionsEnabled: false,
          ),
        ),
        appRenderInputsProvider.overrideWith(
          (ref) async => _testAppRenderInputs,
        ),
        lessonDetailProvider.overrideWith(
          (ref, lessonId) async => throw StateError('Malformed lesson payload'),
        ),
      ],
      child: const MaterialApp(home: LessonPage(lessonId: 'lesson-1')),
    ),
  );
}

Future<void> _expectPageBackground(
  WidgetTester tester,
  GlobalKey captureKey, {
  required Color? expectedBackground,
  Offset? lessonImageCenter,
}) async {
  final expectRuledPaper = expectedBackground != null;
  final boundary =
      captureKey.currentContext!.findRenderObject()! as RenderRepaintBoundary;
  final ruleArea = expectRuledPaper
      ? tester.getRect(find.byType(LessonPaperRuling))
      : null;
  final ruleX = ruleArea == null ? null : ruleArea.right - 1;
  final samples = await tester.runAsync(() async {
    final image = await boundary.toImage();
    try {
      final pixels = (await image.toByteData(
        format: ui.ImageByteFormat.rawRgba,
      ))!;
      final points = <Offset>[
        if (lessonImageCenter != null) lessonImageCenter,
        Offset(image.width / 2, 2),
        for (var y = 0; y < image.height; y++) ...[
          Offset(2, y.toDouble()),
          Offset(image.width - 3.0, y.toDouble()),
        ],
        if (ruleArea != null)
          for (
            var y = ruleArea.top.ceil().clamp(0, image.height);
            y < ruleArea.bottom.floor().clamp(0, image.height);
            y++
          )
            Offset(ruleX!, y.toDouble()),
      ];
      return [
        for (final point in points)
          (
            point,
            List<int>.generate(
              4,
              (i) => pixels.getUint8(
                (point.dy.toInt() * image.width + point.dx.toInt()) * 4 + i,
              ),
            ),
          ),
      ];
    } finally {
      image.dispose();
    }
  });
  final paperSamples = <(Offset, List<int>)>[];
  final ruleColumn = <List<int>>[];
  for (final (point, rgba) in samples!) {
    if (point == lessonImageCenter) {
      expect(rgba, equals([76, 175, 80, 255]));
    } else if (point.dx == ruleX) {
      ruleColumn.add(rgba);
    } else if (expectRuledPaper) {
      expect(rgba[0], inInclusiveRange(235, 255), reason: 'Papper at $point');
      expect(rgba[1], rgba[0], reason: 'Neutral paper/line at $point');
      expect(rgba[2], rgba[0], reason: 'Neutral paper/line at $point');
      expect(rgba[3], 255, reason: 'Opaque paper at $point');
      paperSamples.add((point, rgba));
    } else {
      expect(
        rgba,
        isNot(equals([255, 255, 255, 255])),
        reason: 'Glas keeps the nature background at $point',
      );
    }
  }
  if (expectRuledPaper) {
    final pageWidth = boundary.size.width;
    expect(
      paperSamples
          .where((s) => s.$1.dx == 2 || s.$1.dx == pageWidth - 3)
          .every((s) => s.$2[0] == 255),
      isTrue,
      reason: 'The page stays plain white outside the paper margins.',
    );
    if (ruleColumn.isNotEmpty) {
      expect(
        ruleColumn.any((rgba) => rgba[0] < 255),
        isTrue,
        reason: 'Real rules are painted across the reading surface.',
      );
    }
  }
}

void main() {
  late HttpOverrides? previousHttpOverrides;

  setUpAll(() async {
    previousHttpOverrides = HttpOverrides.current;
    HttpOverrides.global = _TestImageHttpOverrides();
    final recorder = ui.PictureRecorder();
    Canvas(recorder).drawPaint(Paint()..color = Colors.green);
    final picture = recorder.endRecording();
    final image = await picture.toImage(4, 3);
    _greenImageBytes = (await image.toByteData(
      format: ui.ImageByteFormat.png,
    ))!.buffer.asUint8List();
    image.dispose();
    picture.dispose();
  });

  tearDownAll(() {
    HttpOverrides.global = previousHttpOverrides;
  });

  LessonViewExercise readableExercise(int position) => LessonViewExercise(
    exerciseId: 'exercise-$position',
    lessonId: 'lesson-1',
    exerciseTitle: 'Övningens rubrik $position',
    position: position,
    progression: const LessonViewExerciseProgression(
      unlocked: true,
      reason: 'available',
    ),
    contentDocument: _paragraphDocument([
      'Övningens innehåll $position',
      if (position == 2) ..._numberedParagraphs(30),
    ]),
    media: const <LessonViewExerciseMediaItem>[],
  );

  for (final size in const [Size(390, 844), Size(1440, 1000)]) {
    testWidgets(
      'one reading control governs lesson and later exercises at ${size.width}',
      (tester) async {
        _setLessonSurfaceSize(tester, size);
        addTearDown(() => _resetLessonSurfaceSize(tester));
        var lessonLoads = 0;
        var currentLesson = _buildLessonData(
          media: const [],
          contentDocument: _paragraphDocument(['Lektionens innehåll']),
          exercises: [readableExercise(1)],
        );
        await _pumpLessonPage(
          tester,
          data: currentLesson,
          readLesson: () => currentLesson,
          onLessonLoad: () => lessonLoads++,
        );
        await tester.pumpAndSettle();

        expect(find.byType(LessonDocumentReadingModeToggle), findsOneWidget);
        expect(find.text('Läsläge'), findsOneWidget);
        final control = tester.widget<LessonDocumentReadingModeToggle>(
          find.byType(LessonDocumentReadingModeToggle),
        );
        await tester.tap(find.text('Papper'));
        await tester.pumpAndSettle();

        currentLesson = _buildLessonData(
          media: const [],
          contentDocument: _paragraphDocument(['Lektionens innehåll']),
          exercises: [readableExercise(1), readableExercise(2)],
        );
        final container = ProviderScope.containerOf(
          tester.element(find.byType(LessonPage)),
        );
        container.invalidate(lessonDetailProvider('lesson-1'));
        await tester.pumpAndSettle();
        expect(
          tester
              .widget<LessonDocumentReadingModeToggle>(
                find.byType(LessonDocumentReadingModeToggle),
              )
              .value,
          LessonDocumentReadingMode.paper,
        );

        await tester.dragUntilVisible(
          lessonTextFinder('Övningens innehåll 2'),
          find.byType(CustomScrollView),
          const Offset(0, -160),
        );
        await tester.pumpAndSettle();
        expect(find.byType(LearnerExerciseContentRenderer), findsNWidgets(2));
        expect(
          find.descendant(
            of: find.byType(LearnerExerciseContentRenderer),
            matching: find.byType(LessonDocumentReadingModeToggle),
          ),
          findsNothing,
        );
        final exercisePreviews = find.descendant(
          of: find.byType(LearnerExerciseContentRenderer),
          matching: find.byType(LessonDocumentPreview),
        );
        expect(exercisePreviews, findsNWidgets(2));
        for (final preview in tester.widgetList<LessonDocumentPreview>(
          find.byType(LessonDocumentPreview),
        )) {
          expect(preview.readingMode, LessonDocumentReadingMode.paper);
        }
        final exerciseStates = tester.stateList(exercisePreviews).toList();
        final scroll = tester.state<ScrollableState>(
          find
              .descendant(
                of: find.byType(CustomScrollView),
                matching: find.byType(Scrollable),
              )
              .first,
        );
        final scrollOffset = scroll.position.pixels;
        expect(scrollOffset, greaterThan(0));
        expect(
          scroll.position.maxScrollExtent,
          greaterThan(scrollOffset + 100),
          reason: 'The measured anchor must be away from the paper end.',
        );

        control.onChanged(LessonDocumentReadingMode.glass);
        await tester.pumpAndSettle();
        expect(
          scroll.position.maxScrollExtent,
          greaterThan(scrollOffset + 100),
          reason: 'The same anchor must remain valid in glass mode.',
        );
        expect(scroll.position.pixels, closeTo(scrollOffset, 0.01));
        for (final preview in tester.widgetList<LessonDocumentPreview>(
          find.byType(LessonDocumentPreview),
        )) {
          expect(preview.readingMode, LessonDocumentReadingMode.glass);
        }
        expect(tester.stateList(exercisePreviews).toList(), exerciseStates);
        expect(
          lessonLoads,
          2,
          reason: 'Only the deliberate data refresh loads.',
        );

        scroll.position.jumpTo(0);
        await tester.pumpAndSettle();
        expect(find.byType(LessonDocumentReadingModeToggle), findsOneWidget);
        expect(find.text('Läsläge'), findsOneWidget);
        expect(_takeUnexpectedException(tester), isNull);
      },
    );
  }

  for (final document in [null, LessonDocument.empty()]) {
    testWidgets(
      'exercise-only lesson keeps one top control with ${document == null ? 'missing' : 'empty'} document',
      (tester) async {
        _setLessonSurfaceSize(tester, const Size(1440, 1000));
        addTearDown(() => _resetLessonSurfaceSize(tester));
        await _pumpLessonPage(
          tester,
          data: _buildLessonData(
            media: const [],
            contentDocument: document,
            exercises: [readableExercise(1)],
          ),
        );
        await tester.pumpAndSettle();
        expect(find.byType(LessonDocumentReadingModeToggle), findsOneWidget);
        expect(
          tester.getTopLeft(find.byType(LessonDocumentReadingModeToggle)).dy,
          lessThan(
            tester.getTopLeft(find.byType(LearnerExerciseContentRenderer)).dy,
          ),
        );
        await tester.tap(find.text('Papper'));
        await tester.pumpAndSettle();
        expect(
          tester
              .widget<LessonDocumentPreview>(find.byType(LessonDocumentPreview))
              .readingMode,
          LessonDocumentReadingMode.paper,
        );
        expect(find.byType(LessonDocumentReadingModeToggle), findsOneWidget);
        expect(_takeUnexpectedException(tester), isNull);
      },
    );
  }

  for (final (size, paperBackground) in const [
    (Size(390, 844), Color(0xFFFFFFFF)),
    (Size(1440, 1000), Color(0xFFFFFFFF)),
  ]) {
    testWidgets(
      'reading mode paints the whole lesson and preserves scroll at ${size.width}',
      (tester) async {
        _setLessonSurfaceSize(tester, size);
        addTearDown(() => _resetLessonSurfaceSize(tester));
        final captureKey = GlobalKey();
        var lessonLoads = 0;
        final data = _buildLessonData(
          previousLessonId: 'lesson-0',
          nextLessonId: 'lesson-2',
          media: [
            _lessonMediaItem(
              id: 'green-lesson-image',
              mediaType: 'image',
              state: 'ready',
              resolvedUrl: 'https://cdn.test/green-lesson-image.png',
            ),
          ],
          contentDocument: LessonDocument(
            blocks: [
              const LessonParagraphBlock(
                children: [LessonTextRun('Läs i lugn och ro.')],
              ),
              const LessonMediaBlock(
                mediaType: 'image',
                lessonMediaId: 'green-lesson-image',
              ),
              ..._paragraphDocument(_numberedParagraphs(40)).blocks,
            ],
          ),
        );
        await _pumpLessonPage(
          tester,
          data: data,
          captureKey: captureKey,
          onLessonLoad: () => lessonLoads++,
        );
        await tester.runAsync(() async {
          final context = tester.element(find.byType(LessonPage));
          await Future.wait([
            for (final url in [
              'https://cdn.test/logo.png',
              'https://cdn.test/lesson.jpg',
              'https://cdn.test/green-lesson-image.png',
            ])
              precacheImage(NetworkImage(url), context),
          ]);
        });
        await tester.pumpAndSettle();

        expect(find.text('Läsläge'), findsOneWidget);
        expect(
          tester.widget<ToggleButtons>(find.byType(ToggleButtons)).isSelected,
          [true, false],
        );
        final imageElement = tester.element(find.byType(AveliLessonImage));
        final mediaShellState = tester.state(
          find.byType(AmbientMediaShellHost),
        );
        final readingModeControl = tester.element(find.byType(ToggleButtons));
        final scroll = tester.state<ScrollableState>(
          find
              .descendant(
                of: find.byType(CustomScrollView),
                matching: find.byType(Scrollable),
              )
              .first,
        );
        await _expectPageBackground(
          tester,
          captureKey,
          expectedBackground: null,
          lessonImageCenter: tester.getCenter(find.byType(AveliLessonImage)),
        );

        await tester.tap(find.text('Papper'));
        await tester.pumpAndSettle();
        await _expectPageBackground(
          tester,
          captureKey,
          expectedBackground: paperBackground,
          lessonImageCenter: tester.getCenter(find.byType(AveliLessonImage)),
        );
        expect(
          tester.element(find.byType(AveliLessonImage)),
          same(imageElement),
        );
        expect(find.byType(BrandHeader), findsOneWidget);
        expect(find.byType(AmbientMediaShellHost), findsOneWidget);
        expect(
          tester.state(find.byType(AmbientMediaShellHost)),
          same(mediaShellState),
        );
        expect(
          tester.element(find.byType(ToggleButtons)),
          same(readingModeControl),
        );
        expect(
          find.byKey(
            const ValueKey<String>('lesson_document_paper_reading_surface'),
          ),
          findsOneWidget,
        );
        expect(
          tester.getRect(find.byType(LessonDocumentPreview)).width,
          lessThan(size.width),
        );

        await tester.drag(find.byType(CustomScrollView), const Offset(0, -24));
        await tester.pumpAndSettle();
        final scrolledOffset = scroll.position.pixels;
        expect(scrolledOffset, greaterThan(0));
        await _expectPageBackground(
          tester,
          captureKey,
          expectedBackground: paperBackground,
        );
        await tester.tap(find.text('Glas'));
        await tester.pumpAndSettle();
        expect(scroll.position.pixels, closeTo(scrolledOffset, 0.01));
        expect(
          tester.element(find.byType(AveliLessonImage)),
          same(imageElement),
        );
        await _expectPageBackground(
          tester,
          captureKey,
          expectedBackground: null,
        );
        await tester.tap(find.text('Papper'));
        await tester.pumpAndSettle();
        expect(scroll.position.pixels, closeTo(scrolledOffset, 0.01));
        expect(
          tester.state(find.byType(AmbientMediaShellHost)),
          same(mediaShellState),
        );
        expect(
          tester.element(find.byType(ToggleButtons)),
          same(readingModeControl),
        );

        await tester.dragUntilVisible(
          find.widgetWithText(FilledButton, 'Nästa'),
          find.byType(CustomScrollView),
          const Offset(0, -300),
          maxIteration: 30,
        );
        await tester.pumpAndSettle();
        await _expectPageBackground(
          tester,
          captureKey,
          expectedBackground: paperBackground,
        );
        expect(
          tester
              .widget<FilledButton>(find.widgetWithText(FilledButton, 'Nästa'))
              .onPressed,
          isNotNull,
        );
        expect(
          tester
              .widget<FilledButton>(
                find.widgetWithText(FilledButton, 'Föregående'),
              )
              .onPressed,
          isNotNull,
        );
        expect(
          lessonLoads,
          1,
          reason: 'Presentation changes must not reload lesson progress.',
        );
        final timeline = tester.widget<ExpandedLessonTimeline>(
          find.byType(ExpandedLessonTimeline),
        );
        expect(timeline.entries.single.progressionState, 'current');
        expect(_takeUnexpectedException(tester), isNull);
      },
    );
  }

  const navigationViewports = <String, Size>{
    'mobile': Size(320, 693),
    'tablet': Size(768, 1024),
    'desktop': Size(1200, 900),
  };

  for (final entry in navigationViewports.entries) {
    testWidgets(
      'lesson navigation buttons keep equal compact widths on ${entry.key}',
      (tester) async {
        final size = entry.value;
        _setLessonSurfaceSize(tester, size);
        addTearDown(() => _resetLessonSurfaceSize(tester));
        final data = _buildLessonData(
          previousLessonId: 'lesson-0',
          nextLessonId: 'lesson-2',
          media: const [],
          contentDocument: _paragraphDocument(['Navigation body']),
        );

        await _pumpLessonPage(tester, data: data);
        await tester.pumpAndSettle();

        await _expectLessonNavigationButtonsEqualWidth(
          tester,
          viewportWidth: size.width,
          context: 'lesson navigation ${entry.key}',
        );
        expect(_takeUnexpectedException(tester), isNull);
      },
    );
  }

  testWidgets('lesson loading state opts out of shared top logo chrome', (
    tester,
  ) async {
    await _pumpLessonPageLoading(tester);
    await tester.pump();

    expect(find.byType(CircularProgressIndicator), findsOneWidget);
    expect(find.byType(AppLogo), findsNothing);
    expect(find.byType(LegalLinks), findsNothing);
    expect(find.byKey(_lessonFooterEmblemKey), findsNothing);
    expect(find.byType(AmbientMediaShellHost), findsOneWidget);
    expect(_takeUnexpectedException(tester), isNull);
  });

  testWidgets('lesson renders empty content state without crashing', (
    tester,
  ) async {
    final data = _buildLessonData(
      media: const [],
      contentDocument: LessonDocument.empty(),
    );

    await _pumpLessonPage(tester, data: data);
    await tester.pumpAndSettle();

    expect(
      find.text(_catalogText('course_lesson.lesson.content_missing')),
      findsOneWidget,
    );
    expect(_takeUnexpectedException(tester), isNull);
  });

  testWidgets('lesson handles provider errors without render exceptions', (
    tester,
  ) async {
    await _pumpLessonPageWithError(tester);
    await tester.pumpAndSettle();

    expect(find.text('Lektionen kunde inte laddas.'), findsOneWidget);
    expect(find.byType(AppLogo), findsNothing);
    expect(find.byType(LegalLinks), findsNothing);
    expect(find.byKey(_lessonFooterEmblemKey), findsNothing);
    expect(_takeUnexpectedException(tester), isNull);
  });

  testWidgets('lesson renders footer emblem inside lesson scroll flow', (
    tester,
  ) async {
    _setLessonSurfaceSize(tester, const Size(1200, 900));
    addTearDown(() => _resetLessonSurfaceSize(tester));
    final data = _buildLessonData(
      media: const [],
      contentDocument: _paragraphDocument([
        'Opening lesson body',
        'Second lesson body',
      ]),
    );

    await _pumpLessonPage(tester, data: data);
    await tester.pumpAndSettle();

    final footer = find.byKey(_lessonFooterEmblemKey);
    final openingText = find.textContaining(
      'Opening lesson body',
      findRichText: true,
    );

    expect(find.byType(AppLogo), findsNothing);
    expect(footer, findsOneWidget);
    expect(_footerLogoImageFinder(), findsOneWidget);
    expect(
      find.ancestor(of: footer, matching: find.byType(CustomScrollView)),
      findsOneWidget,
    );
    expect(openingText, findsOneWidget);
    expect(
      tester.getTopLeft(openingText).dy,
      lessThan(tester.getTopLeft(footer).dy),
    );

    final footerLogo = tester.widget<BrandLogoImage>(_footerLogoImageFinder());
    expect(footerLogo.semanticLabel, isNull);
    expect(footerLogo.opacity, greaterThanOrEqualTo(0.55));
    expect(footerLogo.opacity, lessThan(1.0));
    expect(_takeUnexpectedException(tester), isNull);
  });

  testWidgets(
    'lesson renders dual timelines from course progression authority',
    (tester) async {
      _setLessonSurfaceSize(tester, const Size(900, 900));
      addTearDown(() => _resetLessonSurfaceSize(tester));
      final data = _buildLessonData(
        id: 'lesson-2',
        lessonTitle: 'Current Lesson',
        position: 2,
        previousLessonId: 'lesson-1',
        nextLessonId: 'lesson-3',
        media: const [],
        contentDocument: _paragraphDocument(['Timeline body']),
      );
      final courseEntryView = _courseEntryViewForLesson(
        data,
        lessons: [
          _courseEntryLesson(
            id: 'lesson-1',
            title: 'Opening Lesson',
            position: 1,
            progression: CourseEntryLessonProgressionData(
              state: 'completed',
              completedAt: DateTime.utc(2026, 1, 2),
              isNextRecommended: false,
              isOptional: false,
            ),
          ),
          _courseEntryLesson(
            id: 'lesson-2',
            title: 'Current Lesson',
            position: 2,
            progression: const CourseEntryLessonProgressionData(
              state: 'current',
              completedAt: null,
              isNextRecommended: true,
              isOptional: false,
            ),
          ),
          _courseEntryLesson(
            id: 'lesson-3',
            title: 'Closing Lesson With A Long Name',
            position: 3,
            availability: const CourseEntryLessonAvailabilityData(
              state: 'locked',
              canOpen: false,
              reasonCode: 'drip',
              reasonText: null,
              nextUnlockAt: null,
            ),
            progression: const CourseEntryLessonProgressionData(
              state: 'upcoming',
              completedAt: null,
              isNextRecommended: false,
              isOptional: false,
            ),
          ),
        ],
      );

      await _pumpLessonPage(
        tester,
        data: data,
        courseEntryView: courseEntryView,
      );
      await tester.pumpAndSettle();

      final compact = find.byKey(
        const ValueKey<String>('lesson_timeline_compact'),
      );
      final expanded = find.byKey(
        const ValueKey<String>('lesson_timeline_expanded'),
      );
      final readingMode = find.byKey(
        const ValueKey<String>('lesson_document_reading_mode_toggle'),
      );
      final body = find.textContaining('Timeline body', findRichText: true);
      final previous = find.text('Föregående');

      expect(find.byType(LessonTimelineWidget), findsNWidgets(2));
      expect(compact, findsOneWidget);
      expect(expanded, findsOneWidget);
      for (final id in ['lesson-1', 'lesson-2', 'lesson-3']) {
        expect(
          find.byKey(ValueKey<String>('lesson_timeline_dot_$id')),
          findsNWidgets(2),
        );
        expect(
          find.byKey(ValueKey<String>('lesson_timeline_title_$id')),
          findsOneWidget,
        );
      }
      expect(find.text('Opening Lesson'), findsOneWidget);
      expect(find.text('Closing Lesson With A Long Name'), findsOneWidget);
      expect(
        tester.getTopLeft(readingMode).dy,
        lessThan(tester.getTopLeft(compact).dy),
      );
      expect(
        tester.getTopLeft(compact).dy,
        lessThan(tester.getTopLeft(body).dy),
      );
      expect(
        tester.getTopLeft(expanded).dy,
        lessThan(tester.getTopLeft(previous).dy),
      );
      expect(find.text('Nästa'), findsOneWidget);
      expect(_takeUnexpectedException(tester), isNull);
    },
  );

  testWidgets('footer emblem scrolls with long lesson content', (tester) async {
    _setLessonSurfaceSize(tester, const Size(900, 700));
    addTearDown(() => _resetLessonSurfaceSize(tester));
    final data = _buildLessonData(
      media: const [],
      contentDocument: _paragraphDocument(_numberedParagraphs(28)),
    );

    await _pumpLessonPage(tester, data: data);
    await tester.pumpAndSettle();

    final footer = find.byKey(_lessonFooterEmblemKey);
    expect(find.byType(AppLogo), findsNothing);
    expect(footer, findsNothing);

    await tester.dragUntilVisible(
      footer,
      find.byType(CustomScrollView),
      const Offset(0, -260),
      maxIteration: 20,
    );
    await tester.pumpAndSettle();

    expect(footer, findsOneWidget);
    expect(
      find.ancestor(of: footer, matching: find.byType(CustomScrollView)),
      findsOneWidget,
    );
    expect(_takeUnexpectedException(tester), isNull);
  });

  testWidgets('legal footer is document-flow content after lesson body', (
    tester,
  ) async {
    _setLessonSurfaceSize(tester, const Size(900, 700));
    addTearDown(() => _resetLessonSurfaceSize(tester));
    final data = _buildLessonData(
      media: const [],
      contentDocument: _paragraphDocument(_numberedParagraphs(28)),
    );

    await _pumpLessonPage(tester, data: data);
    await tester.pumpAndSettle();

    final lessonScroll = find.byType(CustomScrollView);
    expect(lessonScroll, findsOneWidget);
    expect(find.text('Terms of Service'), findsNothing);
    expect(find.byType(LegalLinks), findsNothing);

    await tester.dragUntilVisible(
      find.text('Terms of Service'),
      lessonScroll,
      const Offset(0, -260),
      maxIteration: 24,
    );
    await tester.pumpAndSettle();

    final legalLinks = find.byType(LegalLinks);
    expect(find.text('Terms of Service'), findsOneWidget);
    expect(find.text('Privacy Policy'), findsOneWidget);
    expect(find.text('Data Deletion'), findsOneWidget);
    expect(legalLinks, findsOneWidget);
    expect(
      find.ancestor(of: legalLinks, matching: lessonScroll),
      findsOneWidget,
    );
    expect(_takeUnexpectedException(tester), isNull);
  });

  testWidgets('lesson footer emblem stays constrained on desktop and mobile', (
    tester,
  ) async {
    addTearDown(() => _resetLessonSurfaceSize(tester));
    final data = _buildLessonData(
      media: const [],
      contentDocument: _paragraphDocument(['Responsive lesson body']),
    );

    for (final size in const [Size(1200, 900), Size(390, 844)]) {
      _setLessonSurfaceSize(tester, size);
      await _pumpLessonPage(tester, data: data);
      await tester.pumpAndSettle();

      final footer = find.byKey(_lessonFooterEmblemKey);
      final logo = _footerLogoImageFinder();
      final footerRect = tester.getRect(footer);
      final logoSize = tester.getSize(logo);

      expect(find.byType(AppLogo), findsNothing);
      expect(find.byType(AmbientMediaShellHost), findsOneWidget);
      expect(footer, findsOneWidget);
      expect(footerRect.left, greaterThanOrEqualTo(0));
      expect(footerRect.right, lessThanOrEqualTo(size.width));
      expect(logoSize.height, lessThanOrEqualTo(120));
      expect(logoSize.width, lessThanOrEqualTo(size.width));
      expect(_takeUnexpectedException(tester), isNull);
    }
  });

  testWidgets('embedded media without backend row renders unavailable state', (
    tester,
  ) async {
    final data = _buildLessonData(
      media: const [],
      contentDocument: _mediaDocument(
        mediaType: 'video',
        lessonMediaId: 'media-video-missing',
        paragraphs: const ['Intro'],
      ),
    );

    await _pumpLessonPage(tester, data: data);
    await tester.pump();
    for (var i = 0; i < 8; i += 1) {
      await tester.pump(const Duration(milliseconds: 50));
    }

    expect(find.text('Lektionsmedia kunde inte laddas.'), findsOneWidget);
    expect(_takeUnexpectedException(tester), isNull);
  });

  testWidgets(
    'hides non-embedded processing audio without requesting playback',
    (tester) async {
      final data = _buildLessonData(
        media: [
          _lessonMediaItem(
            id: 'media-audio-1',
            mediaType: 'audio',
            state: 'processing',
          ),
        ],
      );

      await _pumpLessonPage(tester, data: data);
      await tester.pumpAndSettle();

      expect(_lessonAudioMediaPlayerFinder(), findsNothing);
      expect(_takeUnexpectedException(tester), isNull);
    },
  );

  testWidgets('embedded processing audio does not render player', (
    tester,
  ) async {
    final data = _buildLessonData(
      contentDocument: _mediaDocument(
        mediaType: 'audio',
        lessonMediaId: 'media-audio-1',
      ),
      media: [
        _lessonMediaItem(
          id: 'media-audio-1',
          mediaType: 'audio',
          state: 'processing',
        ),
      ],
    );

    await _pumpLessonPage(tester, data: data);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));

    expect(_lessonAudioMediaPlayerFinder(), findsNothing);
    expect(
      find.text(mediaPipelineProgressLabel(assetState: 'processing')!),
      findsOneWidget,
    );
    expect(_takeUnexpectedException(tester), isNull);
  });

  testWidgets('embedded failed audio does not render player', (tester) async {
    final data = _buildLessonData(
      contentDocument: _mediaDocument(
        mediaType: 'audio',
        lessonMediaId: 'media-audio-1',
      ),
      media: [
        _lessonMediaItem(
          id: 'media-audio-1',
          mediaType: 'audio',
          state: 'failed',
        ),
      ],
    );

    await _pumpLessonPage(tester, data: data);
    await tester.pumpAndSettle();

    expect(_lessonAudioMediaPlayerFinder(), findsNothing);
    expect(
      find.text(mediaPipelineProgressLabel(assetState: 'failed')!),
      findsOneWidget,
    );
    expect(_takeUnexpectedException(tester), isNull);
  });

  testWidgets('embedded ready audio renders only backend resolved url', (
    tester,
  ) async {
    final data = _buildLessonData(
      contentDocument: _mediaDocument(
        mediaType: 'audio',
        lessonMediaId: 'media-audio-1',
      ),
      media: [
        _lessonMediaItem(
          id: 'media-audio-1',
          mediaType: 'audio',
          state: 'ready',
          resolvedUrl: 'https://cdn.test/playback.mp3',
        ),
      ],
    );

    await _pumpLessonPage(tester, data: data);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));

    final player = tester.widget<AveliLessonMediaPlayer>(
      _lessonAudioMediaPlayerFinder(),
    );
    expect(player.mediaUrl, 'https://cdn.test/playback.mp3');
    expect(_takeUnexpectedException(tester), isNull);
  });

  testWidgets('hides non-embedded ready audio without requesting playback', (
    tester,
  ) async {
    final data = _buildLessonData(
      media: [
        _lessonMediaItem(
          id: 'media-audio-1',
          mediaType: 'audio',
          state: 'ready',
          resolvedUrl: 'https://cdn.test/lesson-audio.mp3',
        ),
      ],
    );

    await _pumpLessonPage(tester, data: data);
    await tester.pump();
    await tester.pump();

    expect(find.byType(LinearProgressIndicator), findsNothing);

    expect(_lessonAudioMediaPlayerFinder(), findsNothing);
    expect(_takeUnexpectedException(tester), isNull);
  });

  testWidgets('lesson hides non-embedded trailing image rows', (tester) async {
    final data = _buildLessonData(
      media: [
        _lessonMediaItem(
          id: 'media-image-1',
          mediaType: 'image',
          state: 'ready',
          resolvedUrl: 'https://cdn.test/lesson-image.webp',
        ),
      ],
    );

    await _pumpLessonPage(tester, data: data);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));

    expect(find.byType(AveliLessonImage), findsNothing);
    expect(_takeUnexpectedException(tester), isNull);
  });

  testWidgets('lesson hides non-embedded trailing document rows', (
    tester,
  ) async {
    final data = _buildLessonData(
      media: [
        _lessonMediaItem(
          id: 'media-document-1',
          mediaType: 'document',
          state: 'ready',
          resolvedUrl: 'https://cdn.test/lesson-document.pdf',
        ),
      ],
    );

    await _pumpLessonPage(tester, data: data);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));

    expect(find.text('Dokument'), findsNothing);
    expect(find.text('Ladda ner dokument'), findsNothing);
    expect(_takeUnexpectedException(tester), isNull);
  });

  testWidgets('lesson renders locked two-paragraph fixture content', (
    tester,
  ) async {
    final data = _buildLessonData(
      media: const [],
      contentDocument: _paragraphDocument(['Hello world', 'This is a lesson']),
    );

    await _pumpLessonPage(tester, data: data);
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 100));

    expect(
      find.textContaining('Hello world', findRichText: true),
      findsOneWidget,
    );
    expect(
      find.textContaining('This is a lesson', findRichText: true),
      findsOneWidget,
    );
    expect(find.text('LektionsinnehÃ¥llet kunde inte renderas.'), findsNothing);
    expect(_takeUnexpectedException(tester), isNull);
  });

  testWidgets(
    'lesson renders inline document tokens without trailing fallback duplication',
    (tester) async {
      final data = _buildLessonData(
        media: [
          _lessonMediaItem(
            id: 'media-document-1',
            mediaType: 'document',
            state: 'ready',
            resolvedUrl: 'https://cdn.test/lesson-document.pdf',
          ),
        ],
        contentDocument: _mediaDocument(
          mediaType: 'document',
          lessonMediaId: 'media-document-1',
          paragraphs: const ['Intro', 'Outro'],
        ),
      );

      await _pumpLessonPage(tester, data: data);
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 100));

      expect(find.textContaining('Intro', findRichText: true), findsOneWidget);
      expect(find.textContaining('Outro', findRichText: true), findsOneWidget);
      expect(
        find.textContaining('Ladda ner dokument', findRichText: true),
        findsOneWidget,
      );
      expect(find.textContaining('asset-1', findRichText: true), findsNothing);
      expect(
        find.textContaining('media-document-1', findRichText: true),
        findsNothing,
      );
      expect(
        find.textContaining('!document(', findRichText: true),
        findsNothing,
      );
      expect(find.text('Dokument'), findsNothing);
      expect(_takeUnexpectedException(tester), isNull);
    },
  );

  testWidgets('lesson page renders locked backend surface without media', (
    tester,
  ) async {
    final data = _buildLessonData(
      media: const [],
      contentDocument: null,
      cta: const LessonViewCTA(
        type: 'blocked',
        textId: 'lesson.cta.unavailable',
        enabled: false,
        reasonText: 'Tillg\u00e4nglig senare',
      ),
      pricing: const LessonViewPricing(
        priceAmountCents: 9900,
        priceCurrency: 'sek',
        formatted: '99 kr',
      ),
      progression: const LessonViewProgression(unlocked: false, reason: 'drip'),
    );

    await _pumpLessonPage(tester, data: data);
    await tester.pumpAndSettle();

    expect(find.text(_catalogText('lesson.cta.unavailable')), findsOneWidget);
    expect(find.text('blocked'), findsNothing);
    expect(find.text('Tillg\u00e4nglig senare'), findsOneWidget);
    expect(find.text('2026-01-04 06:45'), findsNothing);
    expect(find.text('99 kr'), findsOneWidget);
    expect(find.text('drip'), findsNothing);
    expect(find.byType(LearnerLessonContentRenderer), findsNothing);
    expect(_lessonAudioMediaPlayerFinder(), findsNothing);
    expect(_takeUnexpectedException(tester), isNull);
  });

  testWidgets('lesson page renders backend lesson release projection', (
    tester,
  ) async {
    final data = _buildLessonData(
      media: const [],
      contentDocument: null,
      cta: const LessonViewCTA(
        type: 'blocked',
        textId: 'lesson.cta.unavailable',
        enabled: false,
        reasonText: null,
      ),
      lessonRelease: _lessonReleaseProjection(
        message: 'Backend release message',
        unlockAt: DateTime(2026, 1, 4, 3),
        displayUnlockAt: DateTime(2026, 1, 4, 6, 45),
      ),
      progression: const LessonViewProgression(unlocked: false, reason: 'drip'),
    );

    await _pumpLessonPage(tester, data: data);
    await tester.pumpAndSettle();

    expect(find.text(_catalogText('lesson.cta.unavailable')), findsOneWidget);
    expect(find.text('Backend release message'), findsOneWidget);
    expect(find.text('2026-01-04 06:45'), findsOneWidget);
    expect(find.text('2026-01-04 03:00'), findsNothing);
    expect(find.text('course_access.lesson_release.drip_locked'), findsNothing);
    expect(find.byType(LearnerLessonContentRenderer), findsNothing);
    expect(_takeUnexpectedException(tester), isNull);
  });

  testWidgets(
    'free learner iOS locked lesson hides price and purchase/payment copy',
    (tester) async {
      final data = _buildLessonData(
        media: const [],
        contentDocument: null,
        cta: const LessonViewCTA(
          type: 'buy',
          textId: 'lesson.cta.buy',
          enabled: true,
          reasonText: 'Köp kursen för att låsa upp lektionen.',
          action: {'type': 'checkout'},
        ),
        pricing: const LessonViewPricing(
          priceAmountCents: 9900,
          priceCurrency: 'sek',
          formatted: '99 kr',
        ),
        progression: const LessonViewProgression(
          unlocked: false,
          reason: 'purchase_required',
        ),
      );

      await _pumpLessonPage(
        tester,
        data: data,
        appConfig: const AppConfig(
          apiBaseUrl: 'http://localhost',
          subscriptionsEnabled: false,
          releasePosture: 'free_learner',
          iosRuntime: true,
        ),
      );
      await tester.pumpAndSettle();

      expect(find.text(_catalogText('lesson.cta.buy')), findsNothing);
      expect(find.text('99 kr'), findsNothing);
      expect(find.textContaining('Köp'), findsNothing);
      expect(find.textContaining('Betal'), findsNothing);
      expect(find.textContaining('checkout'), findsNothing);
      expect(find.byType(LearnerLessonContentRenderer), findsNothing);
      expect(_takeUnexpectedException(tester), isNull);
    },
  );

  testWidgets('locked exercise renders no frontend-derived status label', (
    tester,
  ) async {
    final data = _buildLessonData(
      media: const [],
      contentDocument: _paragraphDocument(['Lektionsinnehåll']),
      exercises: [
        LessonViewExercise(
          exerciseId: 'exercise-locked',
          lessonId: 'lesson-1',
          exerciseTitle: 'Backend exercise title',
          position: 1,
          progression: const LessonViewExerciseProgression(
            unlocked: false,
            reason: 'exercise_drip',
          ),
          media: const <LessonViewExerciseMediaItem>[],
        ),
      ],
    );

    await _pumpLessonPage(tester, data: data);
    await tester.pumpAndSettle();

    expect(find.text('Backend exercise title'), findsOneWidget);
    expect(find.text('Kommer snart'), findsNothing);
    expect(find.text('Låst'), findsNothing);
    expect(find.text('exercise_drip'), findsNothing);
    expect(_takeUnexpectedException(tester), isNull);
  });

  testWidgets(
    'optional exercise preserves content without legacy enrichment label',
    (tester) async {
      final data = _buildLessonData(
        media: const [],
        contentDocument: _paragraphDocument(['Lektionsinnehåll']),
        exercises: [
          LessonViewExercise(
            exerciseId: 'exercise-optional',
            lessonId: 'lesson-1',
            exerciseTitle: 'Backend optional exercise',
            position: 1,
            progression: const LessonViewExerciseProgression(
              unlocked: true,
              reason: 'available',
              isOptional: true,
            ),
            contentDocument: LessonDocument.empty(),
            media: const <LessonViewExerciseMediaItem>[],
          ),
        ],
      );

      await _pumpLessonPage(tester, data: data);
      await tester.pumpAndSettle();

      expect(find.text('Backend optional exercise'), findsOneWidget);
      expect(
        find.text(_catalogText('course_lesson.exercise.optional_enrichment')),
        findsNothing,
      );
      expect(find.text('Slutförd'), findsNothing);
      expect(find.text('Obligatorisk'), findsNothing);
      expect(_takeUnexpectedException(tester), isNull);
    },
  );
}

String _catalogText(String textId) => resolveText(textId, _courseTextBundles);

CourseAccessLessonReleaseProjection _lessonReleaseProjection({
  required String? message,
  required DateTime unlockAt,
  required DateTime displayUnlockAt,
}) {
  return CourseAccessLessonReleaseProjection(
    projectionVersion: 'course_access_lesson_release_v1',
    sourceAuthority: 'course_access',
    sourceId: 'course_access:lesson_release:enrollment-1:lesson-1',
    courseId: 'course-1',
    enrollmentId: 'enrollment-1',
    lessonId: 'lesson-1',
    lessonPosition: 2,
    lessonTitle: 'Next lesson',
    state: 'locked_by_drip',
    reasonCode: 'drip_locked',
    unlockAt: unlockAt,
    displayUnlockAt: displayUnlockAt,
    messageTextId: 'course_access.lesson_release.drip_locked',
    message: message,
    action: const CourseAccessLessonReleaseAction(
      type: 'none',
      enabled: false,
      target: null,
    ),
  );
}

const List<TextBundle> _courseTextBundles = <TextBundle>[
  TextBundle(
    bundleId: 'course_cta.v1',
    locale: 'sv-SE',
    version: 'catalog_v1',
    hash: 'sha256:test',
    texts: <String, TextNode>{
      'course.cta.continue': TextNode(value: 'Fortsätt'),
      'course.cta.enroll': TextNode(value: 'Börja kursen'),
      'course.cta.buy': TextNode(value: 'Köp kursen'),
      'course.cta.unavailable': TextNode(value: 'Inte tillgänglig'),
      'lesson.cta.continue': TextNode(value: 'Fortsätt'),
      'lesson.cta.start': TextNode(value: 'Börja kursen'),
      'lesson.cta.buy': TextNode(value: 'Köp kursen'),
      'lesson.cta.unavailable': TextNode(value: 'Inte tillgänglig'),
    },
  ),
  TextBundle(
    bundleId: 'course_lesson.chrome.v1',
    locale: 'sv-SE',
    version: 'catalog_v1',
    hash: 'sha256:chrome-test',
    texts: <String, TextNode>{
      'course_lesson.course.title_fallback': TextNode(value: 'Kurs'),
      'course_lesson.course.drip_release_notice': TextNode(
        value: 'Kursen släpps stegvis',
      ),
      'course_lesson.lesson.title_fallback': TextNode(value: 'Lektion'),
      'course_lesson.lesson.content_missing': TextNode(
        value: 'Lektionsinnehållet saknas.',
      ),
      'course_lesson.exercise.optional_enrichment': TextNode(
        value: 'Valfri f\u00f6rdjupning',
      ),
      'course_lesson.lesson.previous': TextNode(value: 'Föregående'),
      'course_lesson.lesson.next': TextNode(value: 'Nästa'),
    },
  ),
];

final _transparentImageBytes = base64Decode(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVR42mNgAAIAAAUAAen63NgAAAAASUVORK5CYII=',
);
late List<int> _greenImageBytes;

class _TestImageHttpOverrides extends HttpOverrides {
  @override
  HttpClient createHttpClient(SecurityContext? context) =>
      _TestImageHttpClient();
}

class _TestImageHttpClient implements HttpClient {
  @override
  bool autoUncompress = true;

  @override
  Future<HttpClientRequest> getUrl(Uri url) async => _TestHttpClientRequest(
    url.path.endsWith('green-lesson-image.png')
        ? _greenImageBytes
        : _transparentImageBytes,
  );

  @override
  void close({bool force = false}) {}

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _TestHttpClientRequest implements HttpClientRequest {
  _TestHttpClientRequest(this.imageBytes);
  final List<int> imageBytes;

  @override
  Future<HttpClientResponse> close() async =>
      _TestHttpClientResponse(imageBytes);

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _TestHttpClientResponse extends Stream<List<int>>
    implements HttpClientResponse {
  _TestHttpClientResponse(this.imageBytes);
  final List<int> imageBytes;

  @override
  int get statusCode => HttpStatus.ok;

  @override
  int get contentLength => imageBytes.length;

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
    return Stream<List<int>>.value(imageBytes).listen(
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
  List<String>? operator [](String name) => null;

  @override
  void add(String name, Object value, {bool preserveHeaderCase = false}) {}

  @override
  void clear() {}

  @override
  void forEach(void Function(String name, List<String> values) action) {}

  @override
  void noFolding(String name) {}

  @override
  void remove(String name, Object value) {}

  @override
  void removeAll(String name) {}

  @override
  void set(String name, Object value, {bool preserveHeaderCase = false}) {}

  @override
  String? value(String name) => null;

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}
