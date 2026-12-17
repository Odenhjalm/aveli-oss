import 'dart:async';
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
import 'package:aveli/shared/media/aveli_lesson_image.dart';
import 'package:aveli/shared/media/runtime/ambient_media_runtime_controller.dart';
import 'package:aveli/shared/media/runtime/ambient_media_shell_host.dart';
import 'package:aveli/shared/utils/resolved_media_contract.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/shared/widgets/brand_header.dart';

import '../features/widget_screenshots/iphone_widget_screenshot_test_helpers.dart'
    show TestImageHttpOverrides, appShellTestOverrides, testAppRenderInputs;
import '../helpers/fake_home_audio_engine.dart';

const _imageUrl = 'https://assets.test/scroll-probe.png';
const _probeColor = Color(0xFFFF00FF);
late List<int> _probeImageBytes;

void main() {
  late HttpOverrides? previousHttpOverrides;

  setUpAll(() async {
    previousHttpOverrides = HttpOverrides.current;
    HttpOverrides.global = _ImageOverrides();
    final recorder = ui.PictureRecorder();
    Canvas(recorder).drawPaint(Paint()..color = _probeColor);
    final picture = recorder.endRecording();
    final image = await picture.toImage(4, 3);
    _probeImageBytes = (await image.toByteData(
      format: ui.ImageByteFormat.png,
    ))!.buffer.asUint8List();
    image.dispose();
    picture.dispose();
  });

  tearDownAll(() => HttpOverrides.global = previousHttpOverrides);

  for (final (size, insets) in const [
    (Size(390, 844), EdgeInsets.zero),
    (Size(1440, 1000), EdgeInsets.zero),
    (Size(390, 844), EdgeInsets.only(top: 47, bottom: 34)),
  ]) {
    for (final mode in LessonDocumentReadingMode.values) {
      testWidgets(
        '${mode.name} lesson paints beneath usable chrome at ${size.width} with inset ${insets.top}',
        (tester) async {
          _setViewport(tester, size, insets);
          final captureKey = GlobalKey();
          final factory = FakeHomeAudioEngineFactory();
          var lessonLoads = 0;
          final router = GoRouter(
            initialLocation: '/lesson/scroll-probe',
            routes: [
              GoRoute(
                path: RoutePath.lesson,
                name: AppRoute.lesson,
                builder: (context, state) =>
                    const LessonPage(lessonId: 'scroll-probe'),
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
                (ref, id) async => throw StateError('No fixture timeline'),
              ),
              courseAssessmentsProvider.overrideWith(
                (ref, id) async => throw StateError('No fixture assessment'),
              ),
              homeAudioProvider.overrideWith(_FixtureAudio.new),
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
              .applyRoutePath('/lesson/scroll-probe');
          await tester.pumpWidget(
            UncontrolledProviderScope(
              container: container,
              child: RepaintBoundary(
                key: captureKey,
                child: _Harness(router: router),
              ),
            ),
          );
          await tester.runAsync(() async {
            final context = tester.element(find.byType(LessonPage));
            await Future.wait([
              for (final url in [
                _imageUrl,
                testAppRenderInputs.brand.logo.resolvedUrl,
                testAppRenderInputs.ui.backgrounds.lesson.resolvedUrl,
              ])
                precacheImage(NetworkImage(url), context),
            ]);
          });
          await tester.pumpAndSettle();
          if (mode == LessonDocumentReadingMode.paper) {
            await tester.tap(find.text('Papper'));
            await tester.pumpAndSettle();
          }

          final header = find.byType(BrandHeader);
          final player = find.byType(HomeAudioSection);
          final image = find.byType(AveliLessonImage);
          final play = find.byKey(const ValueKey('home-player-play-button'));
          final toggle = find.byKey(
            const ValueKey('home-audio-track-list-toggle'),
          );
          final mainScroll = tester
              .state<ScrollableState>(
                find
                    .descendant(
                      of: find.byType(CustomScrollView),
                      matching: find.byType(Scrollable),
                    )
                    .first,
              )
              .position;
          final playerState = tester.state(player);
          final imageElement = tester.element(image);
          final initialHeader = tester.getRect(header);
          final initialPlayer = tester.getRect(player);
          expect(initialHeader.top, 0);
          expect(initialPlayer.top, greaterThanOrEqualTo(insets.top));
          _expectDockPlacement(tester, size.width);
          await tester.tap(play);
          await tester.pumpAndSettle();
          final engine = factory.single;
          engine.emitProgress(const Duration(seconds: 42));
          await tester.pump();

          final imageRect = tester.getRect(image);
          mainScroll.jumpTo(
            mainScroll.pixels + imageRect.top - (initialHeader.bottom - 25),
          );
          await tester.pumpAndSettle();
          expect(tester.getRect(header), initialHeader);
          expect(tester.getRect(player), initialPlayer);
          final movedImage = tester.getRect(image);
          final samples = await _pixels(tester, captureKey, [
            Offset(movedImage.center.dx, initialHeader.bottom - 6),
            Offset(movedImage.center.dx, initialPlayer.bottom - 5),
          ]);
          for (final pixel in samples) {
            expect(pixel[0], greaterThan(180));
            expect(pixel[1], lessThan(130));
            expect(pixel[2], greaterThan(180));
            expect(pixel[3], 255);
          }

          await tester.tap(play);
          await tester.pumpAndSettle();
          expect(engine.pauseCalls, 1);
          expect(
            container.read(homeAudioSessionControllerProvider).isPlaying,
            isFalse,
          );
          await tester.tap(play);
          await tester.pumpAndSettle();
          expect(engine.playCalls, 2);
          final offsetBeforeOpen = mainScroll.pixels;
          await tester.tap(toggle);
          await tester.pumpAndSettle();
          expect(
            find.byKey(const ValueKey('home-audio-track-list')),
            findsOneWidget,
          );
          expect(mainScroll.pixels, closeTo(offsetBeforeOpen, 0.01));
          final playlist = find.byKey(
            const ValueKey('home-audio-track-list-scroll'),
          );
          final playlistPosition = tester
              .state<ScrollableState>(
                find.descendant(
                  of: playlist,
                  matching: find.byType(Scrollable),
                ),
              )
              .position;
          await tester.drag(playlist, const Offset(0, -100));
          await tester.pumpAndSettle();
          expect(playlistPosition.pixels, greaterThan(0));
          expect(mainScroll.pixels, closeTo(offsetBeforeOpen, 0.01));
          expect(tester.state(player), same(playerState));

          mainScroll.jumpTo(0);
          await tester.pumpAndSettle();
          _expectDockPlacement(tester, size.width);
          await tester.tap(toggle);
          await tester.pumpAndSettle();
          mainScroll.jumpTo(24);
          await tester.pumpAndSettle();
          final modeToggle = tester.widget<LessonDocumentReadingModeToggle>(
            find.byType(LessonDocumentReadingModeToggle),
          );
          modeToggle.onChanged(
            mode == LessonDocumentReadingMode.glass
                ? LessonDocumentReadingMode.paper
                : LessonDocumentReadingMode.glass,
          );
          await tester.pumpAndSettle();
          expect(mainScroll.pixels, closeTo(24, 0.01));
          expect(
            tester
                .state<ScrollableState>(
                  find
                      .descendant(
                        of: find.byType(CustomScrollView),
                        matching: find.byType(Scrollable),
                      )
                      .first,
                )
                .position,
            same(mainScroll),
          );
          expect(find.byType(LessonDocumentReadingModeToggle), findsOneWidget);
          expect(tester.state(player), same(playerState));
          expect(tester.element(image), same(imageElement));
          expect(factory.createCount, 1);
          expect(engine.loadedUrls, hasLength(1));
          expect(engine.playCalls, 2);
          expect(engine.pauseCalls, 1);
          expect(engine.disposeCalls, 0);
          expect(engine.currentPosition, const Duration(seconds: 42));
          expect(
            container.read(homeAudioSessionControllerProvider).isPlaying,
            isTrue,
          );
          expect(lessonLoads, 1);
          expect(tester.takeException(), isNull);
        },
      );
    }
  }

  testWidgets('chrome paints above overlapping content and wins the tap', (
    tester,
  ) async {
    _setViewport(tester, const Size(390, 844), EdgeInsets.zero);
    final captureKey = GlobalKey();
    final scroll = ScrollController();
    addTearDown(scroll.dispose);
    var ambientTaps = 0;
    var contentTaps = 0;
    var backTaps = 0;
    final router = GoRouter(
      initialLocation: '/lesson/layout-probe',
      routes: [
        GoRoute(
          path: RoutePath.lesson,
          name: AppRoute.lesson,
          builder: (context, state) => AppScaffold(
            title: 'Layout',
            onBack: () => backTaps++,
            useBasePage: false,
            scrollController: scroll,
            sliverBody: SliverToBoxAdapter(
              child: GestureDetector(
                onTap: () => contentTaps++,
                child: const ColoredBox(
                  color: _probeColor,
                  child: SizedBox(height: 1800),
                ),
              ),
            ),
          ),
        ),
      ],
    );
    addTearDown(router.dispose);
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          ...appShellTestOverrides(),
          ambientMediaRuntimeAuthGateProvider.overrideWithValue(true),
          ambientMediaShellRenderBuilderProvider.overrideWithValue(
            (context, state) => GestureDetector(
              key: const ValueKey('opaque-ambient-control'),
              behavior: HitTestBehavior.opaque,
              onTap: () => ambientTaps++,
              child: const ColoredBox(
                color: Color(0xFF00CC00),
                child: SizedBox(height: 72, width: double.infinity),
              ),
            ),
          ),
        ],
        child: RepaintBoundary(
          key: captureKey,
          child: MaterialApp.router(routerConfig: router),
        ),
      ),
    );
    await tester.runAsync(() async {
      final context = tester.element(find.byType(AppScaffold));
      await Future.wait([
        for (final url in [
          testAppRenderInputs.brand.logo.resolvedUrl,
          testAppRenderInputs.ui.backgrounds.defaultBackground.resolvedUrl,
        ])
          precacheImage(NetworkImage(url), context),
      ]);
    });
    await tester.pumpAndSettle();
    scroll.jumpTo(250);
    await tester.pumpAndSettle();
    final control = find.byKey(const ValueKey('opaque-ambient-control'));
    final controlRect = tester.getRect(control);
    final points = [
      controlRect.center,
      Offset(controlRect.center.dx, controlRect.bottom + 24),
    ];
    final samples = await _pixels(tester, captureKey, points);
    expect(samples[0], [0, 204, 0, 255]);
    expect(samples[1], [255, 0, 255, 255]);
    await tester.tapAt(points[0]);
    expect(ambientTaps, 1);
    expect(contentTaps, 0);
    await tester.tap(find.byIcon(Icons.arrow_back_rounded));
    expect(backTaps, 1);
    expect(contentTaps, 0);
    final headerRect = tester.getRect(find.byType(BrandHeader));
    await tester.tapAt(Offset(220, headerRect.bottom - 4));
    expect(
      contentTaps,
      0,
      reason: 'Empty header space must not activate a lesson link behind it.',
    );
    expect(controlRect.top, greaterThan(headerRect.bottom));
    await tester.tapAt(Offset(220, (headerRect.bottom + controlRect.top) / 2));
    expect(
      contentTaps,
      0,
      reason: 'The gap before the fixed player also protects underlying links.',
    );
    await tester.tapAt(Offset(controlRect.center.dx, controlRect.bottom + 5));
    expect(
      contentTaps,
      0,
      reason: 'The fixed player bottom padding protects underlying links.',
    );
    expect(backTaps, 1);
    expect(ambientTaps, 1);
    await tester.tapAt(points[1]);
    expect(contentTaps, 1);
    final beforeDrag = scroll.offset;
    await tester.dragFrom(
      points[1] + const Offset(0, 100),
      const Offset(0, -80),
    );
    await tester.pumpAndSettle();
    expect(scroll.offset, greaterThan(beforeDrag));
    expect(tester.takeException(), isNull);
  });

  testWidgets('pinned accessory protects only its visible control surface', (
    tester,
  ) async {
    _setViewport(tester, const Size(1440, 1000), EdgeInsets.zero);
    final captureKey = GlobalKey();
    final scroll = ScrollController();
    addTearDown(scroll.dispose);
    var accessoryTaps = 0;
    var contentTaps = 0;
    final router = GoRouter(
      initialLocation: '/lesson/accessory-probe',
      routes: [
        GoRoute(
          path: RoutePath.lesson,
          name: AppRoute.lesson,
          builder: (context, state) => AppScaffold(
            title: 'Läs och lyssna',
            useBasePage: false,
            maxContentWidth: 1200,
            scrollController: scroll,
            pinnedTrailing: Listener(
              behavior: HitTestBehavior.opaque,
              onPointerDown: (_) => accessoryTaps++,
              child: const ColoredBox(
                key: ValueKey('accessory-control'),
                color: Color(0xFF0000FF),
                child: SizedBox(width: 240, height: 112),
              ),
            ),
            sliverBody: SliverToBoxAdapter(
              child: GestureDetector(
                onTap: () => contentTaps++,
                child: const ColoredBox(
                  color: _probeColor,
                  child: SizedBox(height: 1800),
                ),
              ),
            ),
          ),
        ),
      ],
    );
    addTearDown(router.dispose);
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          ...appShellTestOverrides(),
          ambientMediaRuntimeAuthGateProvider.overrideWithValue(true),
          ambientMediaShellRenderBuilderProvider.overrideWithValue(
            (context, state) => const ColoredBox(
              key: ValueKey('accessory-player'),
              color: Color(0xFF00CC00),
              child: SizedBox(height: 72, width: double.infinity),
            ),
          ),
        ],
        child: RepaintBoundary(
          key: captureKey,
          child: MaterialApp.router(routerConfig: router),
        ),
      ),
    );
    await tester.runAsync(() async {
      final context = tester.element(find.byType(AppScaffold));
      await Future.wait([
        for (final url in [
          testAppRenderInputs.brand.logo.resolvedUrl,
          testAppRenderInputs.ui.backgrounds.defaultBackground.resolvedUrl,
        ])
          precacheImage(NetworkImage(url), context),
      ]);
    });
    await tester.pumpAndSettle();
    final accessory = tester.getRect(
      find.byKey(const ValueKey('accessory-control')),
    );
    final player = tester.getRect(
      find.byKey(const ValueKey('accessory-player')),
    );
    expect(accessory.left, greaterThan(player.right));
    scroll.jumpTo(350);
    await tester.pumpAndSettle();
    expect(
      tester.getRect(find.byKey(const ValueKey('accessory-control'))),
      accessory,
    );
    final freePoint = Offset(player.center.dx, player.bottom + 24);
    expect(freePoint.dy, lessThan(accessory.bottom));
    final samples = await _pixels(tester, captureKey, [
      accessory.center,
      freePoint,
    ]);
    expect(samples[0], [0, 0, 255, 255]);
    expect(samples[1], [255, 0, 255, 255]);
    await tester.tapAt(accessory.center);
    expect(accessoryTaps, 1);
    expect(contentTaps, 0);
    await tester.tapAt(freePoint);
    expect(contentTaps, 1);
    final beforeDrag = scroll.offset;
    await tester.dragFrom(freePoint, const Offset(0, -80));
    await tester.pumpAndSettle();
    expect(scroll.offset, greaterThan(beforeDrag));
    expect(tester.takeException(), isNull);
  });
}

void _expectDockPlacement(WidgetTester tester, double width) {
  final player = tester.getRect(find.byType(HomeAudioSection));
  final mode = tester.getRect(find.byType(LessonDocumentReadingModeToggle));
  if (width >= 1200) {
    expect(mode.left, greaterThanOrEqualTo(player.right));
    expect(mode.top, lessThan(player.top + 40));
  } else {
    expect(mode.top, greaterThanOrEqualTo(player.bottom));
  }
}

void _setViewport(WidgetTester tester, Size size, EdgeInsets insets) {
  tester.view.physicalSize = size;
  tester.view.devicePixelRatio = 1;
  tester.view.padding = FakeViewPadding(top: insets.top, bottom: insets.bottom);
  tester.view.viewPadding = FakeViewPadding(
    top: insets.top,
    bottom: insets.bottom,
  );
  addTearDown(tester.view.resetPhysicalSize);
  addTearDown(tester.view.resetDevicePixelRatio);
  addTearDown(tester.view.resetPadding);
  addTearDown(tester.view.resetViewPadding);
}

Future<List<List<int>>> _pixels(
  WidgetTester tester,
  GlobalKey captureKey,
  List<Offset> points,
) async {
  final boundary =
      captureKey.currentContext!.findRenderObject()! as RenderRepaintBoundary;
  return (await tester.runAsync(() async {
    final image = await boundary.toImage();
    try {
      final bytes = (await image.toByteData(
        format: ui.ImageByteFormat.rawRgba,
      ))!;
      return [
        for (final point in points)
          [
            for (var channel = 0; channel < 4; channel++)
              bytes.getUint8(
                (point.dy.toInt() * image.width + point.dx.toInt()) * 4 +
                    channel,
              ),
          ],
      ];
    } finally {
      image.dispose();
    }
  }))!;
}

class _Harness extends ConsumerWidget {
  const _Harness({required this.router});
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
    id: 'scroll-probe',
    courseId: 'probe-course',
    lessonTitle: 'Läs och lyssna',
    position: 1,
    contentDocument: LessonDocument(
      blocks: [
        const LessonMediaBlock(
          mediaType: 'image',
          lessonMediaId: 'probe-image',
        ),
        for (var index = 0; index < 30; index++)
          LessonParagraphBlock(
            children: [LessonTextRun('Fortsätt i din egen takt. Rad $index.')],
          ),
      ],
    ),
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
  media: const [
    LessonViewMediaItem(
      lessonMediaId: 'probe-image',
      position: 1,
      mediaType: 'image',
      media: ResolvedMediaData(
        mediaId: 'probe-asset',
        state: 'ready',
        resolvedUrl: _imageUrl,
      ),
    ),
  ],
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
          createdAt: DateTime.utc(2026, 10, 18),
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

class _ImageOverrides extends HttpOverrides {
  @override
  HttpClient createHttpClient(SecurityContext? context) => _ImageClient();
}

class _ImageClient implements HttpClient {
  @override
  bool autoUncompress = true;

  @override
  Future<HttpClientRequest> getUrl(Uri url) async => _ImageRequest(
    url.toString() == _imageUrl
        ? _probeImageBytes
        : TestImageHttpOverrides.transparentPng,
  );

  @override
  void close({bool force = false}) {}

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _ImageRequest implements HttpClientRequest {
  _ImageRequest(this.bytes);
  final List<int> bytes;

  @override
  Future<HttpClientResponse> close() async => _ImageResponse(bytes);

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

class _ImageResponse extends Stream<List<int>> implements HttpClientResponse {
  _ImageResponse(this.bytes);
  final List<int> bytes;

  @override
  int get statusCode => HttpStatus.ok;

  @override
  int get contentLength => bytes.length;

  @override
  HttpClientResponseCompressionState get compressionState =>
      HttpClientResponseCompressionState.notCompressed;

  @override
  StreamSubscription<List<int>> listen(
    void Function(List<int>)? onData, {
    Function? onError,
    void Function()? onDone,
    bool? cancelOnError,
  }) => Stream<List<int>>.value(bytes).listen(
    onData,
    onError: onError,
    onDone: onDone,
    cancelOnError: cancelOnError,
  );

  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}
