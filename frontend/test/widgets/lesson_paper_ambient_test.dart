import 'dart:io';
import 'dart:ui' as ui;

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/core/env/app_config.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/data/models/home_player_library.dart';
import 'package:aveli/editor/document/lesson_document.dart';
import 'package:aveli/editor/document/lesson_document_renderer.dart';
import 'package:aveli/features/assessments/application/assessment_providers.dart';
import 'package:aveli/features/courses/application/course_providers.dart';
import 'package:aveli/features/courses/data/lesson_view_surface.dart';
import 'package:aveli/features/courses/presentation/lesson_page.dart';
import 'package:aveli/features/home/application/ambient_home_audio_runtime_bridge.dart';
import 'package:aveli/features/home/application/home_audio_controller.dart';
import 'package:aveli/features/home/application/home_audio_session_controller.dart';
import 'package:aveli/features/home/data/home_audio_repository.dart';
import 'package:aveli/features/home/presentation/widgets/home_audio_section.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';
import 'package:aveli/shared/media/runtime/ambient_media_runtime_controller.dart';
import 'package:aveli/shared/media/runtime/ambient_media_shell_host.dart';
import 'package:aveli/shared/utils/resolved_media_contract.dart';
import 'package:aveli/shared/widgets/brand_header.dart';

import '../features/widget_screenshots/iphone_widget_screenshot_test_helpers.dart'
    show TestImageHttpOverrides, testAppRenderInputs;
import '../helpers/fake_home_audio_engine.dart';

void main() {
  late HttpOverrides? previousHttpOverrides;

  setUpAll(() {
    previousHttpOverrides = HttpOverrides.current;
    HttpOverrides.global = TestImageHttpOverrides();
  });

  tearDownAll(() {
    HttpOverrides.global = previousHttpOverrides;
  });

  for (final size in const [
    Size(390, 844),
    Size(800, 1000),
    Size(1440, 1000),
  ]) {
    testWidgets(
      'white paper fills the viewport while ambient playback survives at ${size.width}',
      (tester) async {
        tester.view.physicalSize = size;
        tester.view.devicePixelRatio = 1;
        addTearDown(tester.view.resetPhysicalSize);
        addTearDown(tester.view.resetDevicePixelRatio);
        final captureKey = GlobalKey();
        final factory = FakeHomeAudioEngineFactory();
        var lessonLoads = 0;
        final router = GoRouter(
          initialLocation: '/lesson/lesson-paper',
          routes: [
            GoRoute(
              path: RoutePath.lesson,
              name: AppRoute.lesson,
              builder: (context, state) =>
                  const LessonPage(lessonId: 'lesson-paper'),
            ),
          ],
        );
        final container = ProviderContainer(
          overrides: [
            appConfigProvider.overrideWithValue(
              const AppConfig(
                apiBaseUrl: 'http://localhost',
                subscriptionsEnabled: false,
              ),
            ),
            appRenderInputsProvider.overrideWith(
              (ref) async => testAppRenderInputs,
            ),
            lessonDetailProvider.overrideWith((ref, id) async {
              lessonLoads++;
              return _lesson();
            }),
            courseEntryViewProvider.overrideWith(
              (ref, id) async =>
                  throw StateError('No course timeline in the ambient fixture'),
            ),
            courseAssessmentsProvider.overrideWith(
              (ref, id) async =>
                  throw StateError('No assessment in the ambient fixture'),
            ),
            homeAudioProvider.overrideWith(_FixtureHomeAudioController.new),
            homeAudioEngineFactoryProvider.overrideWithValue(factory.create),
            ambientMediaRuntimeAuthGateProvider.overrideWithValue(true),
            ambientMediaShellRenderBuilderProvider.overrideWithValue(
              (context, state) => const HomeAudioSection(),
            ),
          ],
        );
        addTearDown(container.dispose);
        addTearDown(router.dispose);
        container
            .read(ambientMediaRuntimeControllerProvider.notifier)
            .applyRoutePath('/lesson/lesson-paper');
        await tester.pumpWidget(
          UncontrolledProviderScope(
            container: container,
            child: RepaintBoundary(
              key: captureKey,
              child: _AmbientLessonHarness(router: router),
            ),
          ),
        );
        await tester.runAsync(() async {
          final context = tester.element(find.byType(LessonPage));
          await Future.wait([
            for (final url in [
              testAppRenderInputs.brand.logo.resolvedUrl,
              testAppRenderInputs.ui.backgrounds.lesson.resolvedUrl,
            ])
              precacheImage(NetworkImage(url), context),
          ]);
        });
        await tester.pumpAndSettle();

        expect(find.byType(HomeAudioSection), findsOneWidget);
        expect(find.byType(LessonDocumentReadingModeToggle), findsOneWidget);
        final playerState = tester.state(find.byType(HomeAudioSection));
        await tester.tap(find.byKey(const ValueKey('home-player-play-button')));
        await tester.pumpAndSettle();
        final engine = factory.single;
        engine.emitProgress(const Duration(seconds: 42));
        await tester.pump();
        expect(engine.playCalls, 1);
        expect(engine.loadedUrls, hasLength(1));
        final glassForeground = await _readFileForeground(tester, captureKey);

        await tester.tap(find.text('Papper'));
        await tester.pumpAndSettle();
        await _expectRuledViewport(tester, captureKey);
        final paperForeground = await _readFileForeground(tester, captureKey);
        expect(paperForeground.darkestText, lessThan(96));
        expect(
          paperForeground.darkestText,
          lessThanOrEqualTo(glassForeground.darkestText + 2),
          reason: 'the paper card does not fade the file title',
        );
        for (var i = 0; i < paperForeground.iconColors.length; i++) {
          expect(
            paperForeground.iconColors[i],
            closeTo(glassForeground.iconColors[i], 3),
            reason: 'the foreground icon retains its opaque colors',
          );
        }
        expect(find.text('Ladda ner dokument'), findsOneWidget);
        expect(
          tester
              .widget<IconButton>(
                find.byKey(const ValueKey('home-player-play-button')),
              )
              .onPressed,
          isNotNull,
        );

        final lessonList = find.byType(CustomScrollView).first;
        final scroll = tester.state<ScrollableState>(
          find
              .descendant(of: lessonList, matching: find.byType(Scrollable))
              .first,
        );
        await tester.drag(lessonList, const Offset(0, -24));
        await tester.pumpAndSettle();
        final scrollOffset = scroll.position.pixels;
        expect(scrollOffset, greaterThan(0));
        for (final label in ['Glas', 'Papper']) {
          await tester.tap(find.text(label));
          await tester.pumpAndSettle();
          expect(scroll.position.pixels, closeTo(scrollOffset, 0.01));
          expect(
            tester.state(find.byType(HomeAudioSection)),
            same(playerState),
          );
          expect(find.byType(LessonDocumentReadingModeToggle), findsOneWidget);
          final session = container.read(homeAudioSessionControllerProvider);
          expect(session.isPlaying, isTrue);
          expect(session.currentEntry?.title, 'En stund av stillhet');
          expect(engine.currentPosition, const Duration(seconds: 42));
          expect(factory.createCount, 1);
          expect(engine.loadedUrls, hasLength(1));
          expect(engine.playCalls, 1);
          expect(engine.pauseCalls, 0);
          expect(engine.disposeCalls, 0);
          if (label == 'Papper') {
            await _expectRuledViewport(tester, captureKey);
          }
        }
        expect(lessonLoads, 1);
        expect(tester.takeException(), isNull);
      },
    );
  }
}

Future<({int darkestText, List<int> iconColors})> _readFileForeground(
  WidgetTester tester,
  GlobalKey captureKey,
) async {
  final boundary =
      captureKey.currentContext!.findRenderObject()! as RenderRepaintBoundary;
  final title = tester.getRect(find.text('Lektionsfil'));
  final icon = tester.getRect(find.byIcon(Icons.description_outlined));
  final samples = await tester.runAsync(() async {
    final image = await boundary.toImage();
    try {
      final pixels = (await image.toByteData(
        format: ui.ImageByteFormat.rawRgba,
      ))!;
      var darkestText = 255;
      for (var y = title.top.ceil(); y < title.bottom.floor(); y++) {
        for (var x = title.left.ceil(); x < title.right.floor(); x++) {
          final red = pixels.getUint8((y * image.width + x) * 4);
          if (red < darkestText) darkestText = red;
        }
      }
      return (
        darkestText: darkestText,
        iconColors: [
          for (final point in [
            icon.topLeft + const Offset(1, 1),
            icon.bottomRight - const Offset(2, 2),
          ])
            for (var channel = 0; channel < 3; channel++)
              pixels.getUint8(
                (point.dy.floor() * image.width + point.dx.floor()) * 4 +
                    channel,
              ),
        ],
      );
    } finally {
      image.dispose();
    }
  });
  return samples!;
}

Future<void> _expectRuledViewport(
  WidgetTester tester,
  GlobalKey captureKey,
) async {
  final boundary =
      captureKey.currentContext!.findRenderObject()! as RenderRepaintBoundary;
  final header = tester.getRect(find.byType(BrandHeader));
  final ambient = tester.getRect(find.byType(HomeAudioSection));
  final samples = await tester.runAsync(() async {
    final image = await boundary.toImage();
    try {
      final pixels = (await image.toByteData(
        format: ui.ImageByteFormat.rawRgba,
      ))!;
      List<int> pixel(int x, int y) => List<int>.generate(
        4,
        (channel) => pixels.getUint8((y * image.width + x) * 4 + channel),
      );
      return (
        edges: [
          for (var y = 0; y < image.height; y++)
            (y: y, left: pixel(2, y), right: pixel(image.width - 3, y)),
        ],
        top: [for (var x = 0; x < image.width; x++) pixel(x, 2)],
      );
    } finally {
      image.dispose();
    }
  });
  expect(samples, isNotNull);
  final captured = samples!;
  for (final pixel in [
    ...captured.top,
    for (final row in captured.edges) ...[row.left, row.right],
  ]) {
    expect(pixel[0], inInclusiveRange(228, 255));
    expect(pixel[1], pixel[0], reason: 'the paper has no warm or green tint');
    expect(pixel[2], pixel[0], reason: 'the paper has no warm or green tint');
    expect(pixel[3], 255, reason: 'the full-page paper is opaque');
  }
  for (final (label, start, end) in [
    ('header and navigation', 0.0, header.bottom),
    ('ambient player', ambient.top, ambient.bottom),
    ('scrolling content', ambient.bottom, captured.edges.length.toDouble()),
  ]) {
    final rows = captured.edges.where((row) => row.y >= start && row.y < end);
    expect(rows, isNotEmpty, reason: label);
    for (final values in [
      rows.map((row) => row.left[0]),
      rows.map((row) => row.right[0]),
    ]) {
      expect(values, contains(255), reason: '$label has a pure white base');
      expect(
        values.every((value) => value == 255),
        isTrue,
        reason: '$label has no independent guide raster in empty margins',
      );
    }
  }
}

class _AmbientLessonHarness extends ConsumerWidget {
  const _AmbientLessonHarness({required this.router});

  final GoRouter router;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    ref.watch(ambientHomeAudioRuntimeBridgeProvider);
    return MaterialApp.router(
      debugShowCheckedModeBanner: false,
      routerConfig: router,
    );
  }
}

LessonViewSurface _lesson() => LessonViewSurface(
  lesson: LessonViewLesson(
    id: 'lesson-paper',
    courseId: 'course-paper',
    lessonTitle: 'Stillhet och närvaro',
    position: 1,
    contentDocument: LessonDocument(
      blocks: [
        const LessonParagraphBlock(
          children: [
            LessonTextRun('Läs i din egen takt och låt tankarna landa.'),
          ],
        ),
        const LessonMediaBlock(
          mediaType: 'document',
          lessonMediaId: 'reflection-file',
        ),
        for (var index = 0; index < 20; index++)
          LessonParagraphBlock(
            children: [
              LessonTextRun(
                'En stund för reflektion ${index + 1}. Vad lade du märke till?',
              ),
            ],
          ),
      ],
    ),
  ),
  navigation: const LessonViewNavigation(
    previousLessonId: null,
    nextLessonId: 'lesson-next',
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
  media: const [
    LessonViewMediaItem(
      lessonMediaId: 'reflection-file',
      position: 1,
      mediaType: 'document',
      media: ResolvedMediaData(
        mediaId: 'reflection-asset',
        state: 'ready',
        resolvedUrl: 'https://assets.test/reflection.pdf',
      ),
    ),
  ],
);

class _FixtureHomeAudioController extends HomeAudioController {
  @override
  Future<HomeAudioState> build() async => HomeAudioState(
    items: [
      HomeAudioFeedItem(
        sourceType: HomeAudioSourceType.directUpload,
        title: 'En stund av stillhet',
        teacherId: 'teacher-paper',
        createdAt: DateTime.utc(2026, 10, 18),
        media: const ResolvedMediaData(
          mediaId: 'ambient-paper',
          state: 'ready',
          resolvedUrl: 'https://assets.test/ambient.mp3',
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
