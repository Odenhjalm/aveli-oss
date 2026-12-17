import 'dart:async';
import 'dart:io';
import 'dart:ui' as ui;

import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:go_router/go_router.dart';

import 'package:aveli/api/auth_repository.dart';
import 'package:aveli/core/auth/auth_controller.dart';
import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/core/routing/route_paths.dart';
import 'package:aveli/data/models/home_player_library.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/features/classrooms/application/classroom_entry_view_provider.dart';
import 'package:aveli/features/classrooms/application/classroom_state_delivery_controller.dart';
import 'package:aveli/features/classrooms/data/classroom_entry_view_repository.dart';
import 'package:aveli/features/classrooms/data/live_classroom_join_funnel_repository.dart';
import 'package:aveli/features/classrooms/presentation/classroom_page.dart';
import 'package:aveli/features/community/application/profile_window_providers.dart';
import 'package:aveli/features/community/data/profile_window_model.dart';
import 'package:aveli/features/home/application/ambient_home_audio_runtime_bridge.dart';
import 'package:aveli/features/home/application/home_audio_controller.dart';
import 'package:aveli/features/home/application/home_audio_session_controller.dart';
import 'package:aveli/features/home/data/home_audio_repository.dart';
import 'package:aveli/features/home/presentation/widgets/home_audio_section.dart';
import 'package:aveli/shared/media/runtime/ambient_media_runtime_controller.dart';
import 'package:aveli/shared/media/runtime/ambient_media_shell_host.dart';
import 'package:aveli/shared/media/runtime/media_arbitration_controller.dart';
import 'package:aveli/shared/utils/resolved_media_contract.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/shared/widgets/brand_header.dart';

import '../features/widget_screenshots/iphone_widget_screenshot_test_helpers.dart'
    show
        TestImageHttpOverrides,
        TestAuthController,
        appShellTestOverrides,
        testProfile;
import '../helpers/fake_home_audio_engine.dart';
import '../features/community/profile_window_test_fixtures.dart';

const _coverUrl = 'https://assets.test/classroom-scroll-cover.png';
const _scrollKey = ValueKey<String>('classroom-shell');
const _toggleKey = ValueKey('home-audio-track-list-toggle');
const _playKey = ValueKey('home-player-play-button');
const _replaySurfaceKey = ValueKey('replay-engine-fixture');
late List<int> _magentaPng;

void main() {
  late HttpOverrides? previousOverrides;
  late bool previousHitTestWarningPolicy;
  setUpAll(() async {
    previousOverrides = HttpOverrides.current;
    HttpOverrides.global = _ImageOverrides();
    previousHitTestWarningPolicy = WidgetController.hitTestWarningShouldBeFatal;
    WidgetController.hitTestWarningShouldBeFatal = true;
    final recorder = ui.PictureRecorder();
    Canvas(recorder).drawPaint(Paint()..color = const Color(0xFFFF00FF));
    final picture = recorder.endRecording();
    final image = await picture.toImage(4, 3);
    _magentaPng = (await image.toByteData(
      format: ui.ImageByteFormat.png,
    ))!.buffer.asUint8List();
    image.dispose();
    picture.dispose();
  });
  tearDownAll(() {
    HttpOverrides.global = previousOverrides;
    WidgetController.hitTestWarningShouldBeFatal = previousHitTestWarningPolicy;
  });

  for (final (size, insets) in const [
    (Size(390, 844), EdgeInsets.zero),
    (Size(1440, 1000), EdgeInsets.zero),
    (Size(390, 844), EdgeInsets.only(top: 47, bottom: 34)),
  ]) {
    testWidgets(
      'Classroom scrolls under chrome and opens replay without ambient media at ${size.width} inset ${insets.top}',
      (tester) async {
        _setViewport(tester, size, insets);
        final fixture = await _pumpClassroom(tester);
        final main = _mainPosition(tester);
        final classroomState = tester.state(find.byType(ClassroomPage));
        final playerState = tester.state(find.byType(HomeAudioSection));
        final cover = find.byKey(
          const ValueKey('authorized-course-cover-image-course-0'),
        );
        final replayButton = find.byKey(const ValueKey('replay-open-replay-0'));
        var playCalls = 1;
        var pauseCalls = 0;
        expect(main.physics, isA<AlwaysScrollableScrollPhysics>());

        for (final expanded in [false, true]) {
          if (expanded) {
            final before = main.pixels;
            await tester.tap(find.byKey(_toggleKey));
            await _pumpFrames(tester);
            expect(_mainPosition(tester), same(main));
            expect(main.pixels, closeTo(before, 0.01));
            final playlist = find.byKey(
              const ValueKey('home-audio-track-list-scroll'),
            );
            final playlistPosition = _position(tester, playlist);
            await tester.drag(playlist, const Offset(0, -100));
            await _pumpFrames(tester);
            expect(playlistPosition.pixels, greaterThan(0));
            expect(main.pixels, closeTo(before, 0.01));
          }
          main.jumpTo(0);
          await _pumpFrames(tester);
          final header = tester.getRect(find.byType(BrandHeader));
          final player = tester.getRect(find.byType(HomeAudioSection));
          final classroomHeader = tester.getRect(
            find.byKey(const ValueKey('classroom-header')),
          );
          expect(header.top, 0);
          expect(player.top, closeTo(header.bottom + 8, 0.5));
          expect(classroomHeader.top, greaterThan(player.bottom));
          expect(classroomHeader.top - player.bottom, lessThan(60));
          expect(
            find.byKey(
              ValueKey(
                size.width >= 840
                    ? 'classroom-wide-columns'
                    : 'classroom-mobile-sections',
              ),
            ),
            findsOneWidget,
          );

          final x = tester.getCenter(cover).dx;
          expect(x, inInclusiveRange(player.left, player.right));
          for (final y in [header.bottom - 6, player.bottom - 5]) {
            await _moveCenterTo(tester, main, cover, y);
            final pixel = (await _pixels(tester, fixture.captureKey, [
              Offset(x, y),
            ])).single;
            expect(pixel[0], greaterThan(180));
            expect(pixel[1], lessThan(130));
            expect(pixel[2], greaterThan(180));
            expect(pixel[3], 255);
            expect(tester.getRect(find.byType(BrandHeader)), header);
            expect(tester.getRect(find.byType(HomeAudioSection)), player);
          }
          for (final y in [
            header.bottom - 4,
            (header.bottom + player.top) / 2,
            player.bottom + 5,
          ]) {
              await _moveCenterTo(tester, main, replayButton, y);
              await tester.tapAt(tester.getCenter(replayButton));
            await _pumpFrames(tester);
            expect(fixture.repository.replayReads, pauseCalls);
            expect(find.byKey(_replaySurfaceKey), findsNothing);
          }
          final beforeDrag = main.pixels;
          await tester.dragFrom(
            Offset(size.width / 2, player.bottom + 100),
            const Offset(0, -70),
          );
          await _pumpFrames(tester);
          expect(main.pixels, greaterThan(beforeDrag));
          expect(
            tester.state(find.byType(HomeAudioSection)),
            same(playerState),
          );
          fixture.expectAudio(playCalls: playCalls, pauseCalls: pauseCalls);

          main.jumpTo(main.maxScrollExtent);
          await _pumpFrames(tester);
          final lastReplay = find.byKey(const ValueKey('replay-open-replay-5'));
          final lastRect = tester.getRect(lastReplay);
          expect(lastRect.top, greaterThan(player.bottom));
          expect(
            lastRect.bottom,
            lessThanOrEqualTo(size.height - insets.bottom - 42),
          );
          expect(lastReplay.hitTestable(), findsOneWidget);

          final entry = find.byKey(const ValueKey('replay-open-replay-0'));
          await _moveCenterTo(tester, main, entry, player.bottom + 55);
          final beforeReplay = main.pixels;
          await tester.tap(entry);
          await _pumpFrames(tester);
          pauseCalls++;
          expect(fixture.repository.replayReads, pauseCalls);
          expect(
            fixture.playbackUri?.path,
            '/classrooms/classroom-1/replay/replay-0/media',
          );
          expect(
            fixture.playbackUri?.queryParameters['replay_token'],
            'fresh-fixture-proof',
          );
          final arbitration = fixture.container.read(
            mediaArbitrationControllerProvider.notifier,
          );
          for (final stage in [
            'Loading video',
            'Video playing',
            'Video paused',
            'Video failed',
          ]) {
            if (stage == 'Video playing') {
              arbitration.acquireClaim(
                id: 'replay-fixture-engine',
                domain: MediaPlaybackDomain.inlineMedia,
                owner: 'replay-fixture-engine',
              );
            } else {
              arbitration.releaseClaim('replay-fixture-engine');
            }
            fixture.replayStage.value = stage;
            await _pumpFrames(tester);
            expect(find.byKey(_replaySurfaceKey), findsOneWidget);
            expect(find.text(stage), findsOneWidget);
            expect(find.byType(HomeAudioSection), findsNothing);
            expect(find.byKey(_toggleKey), findsNothing);
            expect(find.byKey(_playKey), findsNothing);
            expect(
              fixture.container.read(mediaArbitrationControllerProvider).claims,
              hasLength(stage == 'Video playing' ? 2 : 1),
            );
            fixture.expectAudio(
              playing: false,
              playCalls: playCalls,
              pauseCalls: pauseCalls,
            );
          }
          expect(find.textContaining('fresh-fixture-proof'), findsNothing);
          await tester.tap(find.byIcon(Icons.arrow_back_rounded));
          await _pumpFrames(tester);
          expect(
            tester.state(find.byType(ClassroomPage)),
            same(classroomState),
          );
          expect(
            tester.state(find.byType(HomeAudioSection)),
            same(playerState),
          );
          expect(_mainPosition(tester), same(main));
          expect(main.pixels, closeTo(beforeReplay, 0.01));
          expect(
            fixture.container.read(mediaArbitrationControllerProvider).claims,
            isEmpty,
          );
          fixture.expectAudio(
            playing: false,
            playCalls: playCalls,
            pauseCalls: pauseCalls,
          );
          expect(
            find.byKey(const ValueKey('home-audio-track-list')),
            expanded ? findsOneWidget : findsNothing,
          );
          await tester.tap(find.byKey(_playKey));
          await _pumpFrames(tester);
          playCalls++;
          fixture.expectAudio(playCalls: playCalls, pauseCalls: pauseCalls);
        }

        await tester.tap(find.byKey(_toggleKey));
        await _pumpFrames(tester);
        final player = tester.getRect(find.byType(HomeAudioSection));
        if (size.width > 900) {
          final teacher = find.byKey(
            const ValueKey('profile-window-trigger-teacher-1'),
          );
          await _moveCenterTo(tester, main, teacher, player.center.dy);
          expect(tester.getCenter(teacher).dx, lessThan(player.left));
          await tester.tap(teacher);
          await _pumpFrames(tester);
          expect(fixture.profileReads, 1);
          expect(find.byKey(const ValueKey('profile-window')), findsOneWidget);
          await tester.tap(find.byKey(const ValueKey('profile-window-close')));
          await _pumpFrames(tester);
          fixture.expectAudio(playCalls: playCalls, pauseCalls: pauseCalls);
        }
        final course = find.byKey(
          const ValueKey('authorized-course-open-course-0'),
        );
        await _moveCenterTo(tester, main, course, player.bottom + 50);
        final beforeCourse = main.pixels;
        await tester.tap(course);
        await _pumpFrames(tester);
        expect(find.text('Course fixture reached'), findsOneWidget);
        fixture.expectAudio(playCalls: playCalls, pauseCalls: pauseCalls);
        await tester.tap(find.byIcon(Icons.arrow_back_rounded));
        await _pumpFrames(tester);
        expect(_mainPosition(tester), same(main));
        expect(main.pixels, closeTo(beforeCourse, 0.01));

        main.jumpTo(0);
        await _pumpFrames(tester);
        final readsBeforeRefresh = fixture.repository.entryReads;
        await tester.dragFrom(
          Offset(size.width / 2, player.bottom + 80),
          const Offset(0, 300),
        );
        await _pumpFrames(tester);
        expect(fixture.repository.entryReads, readsBeforeRefresh + 1);
        expect(_mainPosition(tester), same(main));
        expect(tester.state(find.byType(HomeAudioSection)), same(playerState));
        fixture.expectAudio(playCalls: playCalls, pauseCalls: pauseCalls);
        expect(tester.takeException(), isNull);
      },
    );
  }

  testWidgets('Classroom loading and retry share the same fixed chrome', (
    tester,
  ) async {
    _setViewport(
      tester,
      const Size(390, 844),
      const EdgeInsets.only(top: 47, bottom: 34),
    );
    final pending = Completer<ClassroomEntryViewPayload>();
    final fixture = await _pumpClassroom(tester, pending: pending);
    final main = _mainPosition(tester);
    final player = tester.state(find.byType(HomeAudioSection));
    expect(find.text('Klassrummet öppnas.'), findsOneWidget);
    pending.completeError(StateError('Local fixture failure'));
    await _pumpFrames(tester);
    expect(find.text('Klassrummet kunde inte laddas.'), findsOneWidget);
    expect(_mainPosition(tester), same(main));
    expect(tester.state(find.byType(HomeAudioSection)), same(player));
    final retry = find.text('Försök igen');
    expect(retry.hitTestable(), findsOneWidget);
    fixture.repository.pending = null;
    await tester.tap(retry);
    await _pumpFrames(tester);
    expect(find.text('Meditation'), findsOneWidget);
    expect(_mainPosition(tester), same(main));
    expect(tester.state(find.byType(HomeAudioSection)), same(player));
    expect(fixture.repository.entryReads, 2);
    fixture.expectAudio();
    expect(tester.takeException(), isNull);
  });
}

Future<_Fixture> _pumpClassroom(
  WidgetTester tester, {
  Completer<ClassroomEntryViewPayload>? pending,
}) async {
  final fixture = _Fixture();
  fixture.repository.pending = pending;
  overrideReplayPlayerSurfaceForTesting((uri, title) {
    fixture.playbackUri = uri;
    return ValueListenableBuilder<String>(
      valueListenable: fixture.replayStage,
      builder: (context, stage, child) => SizedBox(
        key: _replaySurfaceKey,
        width: 320,
        height: 180,
        child: ColoredBox(
          color: Colors.black,
          child: Center(child: Text(stage)),
        ),
      ),
    );
  });
  addTearDown(() => overrideReplayPlayerSurfaceForTesting(null));
  addTearDown(fixture.container.dispose);
  addTearDown(fixture.router.dispose);
  addTearDown(fixture.replayStage.dispose);
  fixture.container
      .read(ambientMediaRuntimeControllerProvider.notifier)
      .applyRoutePath(RoutePath.classroomWithId('classroom-1'));
  await tester.pumpWidget(
    UncontrolledProviderScope(
      container: fixture.container,
      child: RepaintBoundary(
        key: fixture.captureKey,
        child: _Harness(router: fixture.router),
      ),
    ),
  );
  await tester.pump();
  await tester.pump();
  final images = tester.widgetList<Image>(find.byType(Image)).toList();
  final context = tester.element(find.byType(Scaffold).first);
  await tester.runAsync(() async {
    await Future.wait([
      for (final image in images) precacheImage(image.image, context),
    ]);
  });
  await _pumpFrames(tester);
  await tester.tap(find.byKey(_playKey));
  await _pumpFrames(tester);
  fixture.engine.emitProgress(const Duration(seconds: 42));
  await tester.pump();
  fixture.expectAudio();
  return fixture;
}

class _Fixture {
  final captureKey = GlobalKey();
  final factory = FakeHomeAudioEngineFactory();
  final repository = _ClassroomRepository();
  final replayStage = ValueNotifier('Loading video');
  Uri? playbackUri;
  int profileReads = 0;
  FakeHomeAudioEngine get engine => factory.single;
  late final router = GoRouter(
    initialLocation: RoutePath.classroomWithId('classroom-1'),
    routes: [
      GoRoute(
        path: RoutePath.classroom,
        name: AppRoute.classroom,
        builder: (context, state) =>
            ClassroomPage(classroomId: state.pathParameters['classroomId']!),
      ),
      GoRoute(
        path: RoutePath.course,
        name: AppRoute.course,
        builder: (context, state) => const AppScaffold(
          title: 'Course',
          body: Text('Course fixture reached'),
        ),
      ),
      GoRoute(
        path: RoutePath.home,
        name: AppRoute.home,
        builder: (context, state) => const AppScaffold(
          title: 'Home',
          body: Text('Home fixture reached'),
        ),
      ),
    ],
  );
  late final container = ProviderContainer(
    overrides: [
      ...appShellTestOverrides(),
      ...windowReadOverrides(),
      profileWindowAvailableProvider.overrideWithValue(true),
      profileWindowProvider.overrideWith((ref, userId) async {
        profileReads++;
        return ProfileWindow.fromResponse(
          profileWindowFixture(
            name: 'Teacher fixture',
            userId: userId,
            badges: false,
          ),
        );
      }),
      authControllerProvider.overrideWith((ref) => _FixtureAuthController()),
      tokenStorageProvider.overrideWithValue(_FixtureTokenStorage()),
      classroomEntryViewRepositoryProvider.overrideWithValue(repository),
      classroomStateDeliveryControllerProvider.overrideWith(
        (ref, id) => ClassroomStateDeliveryController(
          classroomId: id,
          fetchLiveState: () async => const ClassroomLiveStateProjection(
            state: 'idle',
            visibility: 'visible',
            reasonCode: 'idle',
            gatheringId: null,
            startsAt: null,
            endsAt: null,
            allowedActions: [],
          ),
          reconcileEntryView: () async => '',
          policy: ClassroomStateDeliveryPolicy(
            pollInterval: const Duration(days: 1),
            retryBaseDelay: const Duration(days: 1),
            maxRetryDelay: const Duration(days: 1),
            freshnessTimeout: const Duration(days: 1),
          ),
        ),
      ),
      liveClassroomJoinFunnelSinkProvider.overrideWithValue(
        const InertLiveClassroomJoinFunnelSink(),
      ),
      homeAudioProvider.overrideWith(_FixtureAudio.new),
      homeAudioEngineFactoryProvider.overrideWithValue(factory.create),
      ambientMediaRuntimeAuthGateProvider.overrideWithValue(true),
      ambientMediaShellRenderBuilderProvider.overrideWithValue(
        (context, state) => const HomeAudioSection(),
      ),
    ],
  );

  void expectAudio({
    bool playing = true,
    int playCalls = 1,
    int pauseCalls = 0,
  }) {
    expect(factory.createCount, 1);
    expect(engine.loadedUrls, hasLength(1));
    expect(engine.playCalls, playCalls);
    expect(engine.pauseCalls, pauseCalls);
    expect(engine.disposeCalls, 0);
    expect(engine.currentPosition, const Duration(seconds: 42));
    expect(
      container.read(homeAudioSessionControllerProvider).isPlaying,
      playing,
    );
  }
}

ClassroomEntryViewPayload _entryView() => ClassroomEntryViewPayload(
  classroomId: 'classroom-1',
  courseGroupId: 'family-1',
  classroomIdentity: const ClassroomIdentity(courseFamilyName: 'Meditation'),
  authorizedCourses: [
    for (var i = 0; i < 3; i++)
      ClassroomAuthorizedCourse(
        courseId: 'course-$i',
        slug: 'course-$i',
        title: 'Course $i',
        groupPosition: i,
        progressionLabel: 'Steg $i',
        accessSource: 'course_access',
        entry: ClassroomAuthorizedCourseEntry(
          cover: i == 0
              ? const ClassroomAuthorizedCourseEntryCover(
                  url: _coverUrl,
                  alt: 'Course cover',
                )
              : null,
          lessonTitle: 'Lesson $i',
          lessonLabel: 'Steg $i',
          cta: ClassroomAuthorizedCourseEntryCta(
            type: 'open_course_entry',
            label: 'Fortsätt',
            enabled: true,
            reasonCode: null,
            reasonText: null,
            action: ClassroomAuthorizedCourseEntryCtaAction(
              type: 'open_course_entry',
              route: '/course/course-$i',
              courseId: 'course-$i',
              courseSlug: 'course-$i',
            ),
          ),
        ),
      ),
  ],
  teacherBoard: const ClassroomTeacherBoard(
    state: 'published',
    visibility: 'visible',
    reasonCode: 'teacher_board_published',
    message: 'Välkommen till rummet.',
    effectiveVersion: 2,
    publishedAt: '2026-07-02T10:00:00Z',
    teacher: ClassroomTeacherBoardTeacher(
      id: 'teacher-1',
      displayName: 'Aveli Teacher',
    ),
  ),
  nextGathering: const ClassroomNextGathering(
    state: 'none',
    startsAt: null,
    endsAt: null,
  ),
  conversation: const ClassroomConversationSummary(
    state: 'empty',
    unreadCount: 0,
    pinnedCount: 0,
  ),
  liveConversationAuthoring: const ClassroomLiveConversationAuthoring(
    state: 'unavailable',
    reasonCode: 'no_gathering',
    authoritySource: 'classroom_access_authority',
  ),
  liveConversationModeration: const ClassroomLiveConversationModeration(
    state: 'unavailable',
    reasonCode: 'no_gathering',
    authoritySource: 'gathering_teacher_ownership',
  ),
  courseMaterial: const ClassroomCourseMaterial(
    state: 'available',
    visibility: 'visible',
    reasonCode: 'course_material_available',
    unreadCount: 0,
    items: [
      ClassroomCourseMaterialItem(
        materialId: 'material-1',
        versionId: 'version-1',
        title: 'Workbook',
        description: 'A gentle guide.',
        groupLabel: 'Practice',
        displayOrder: 1,
        mediaType: 'document',
        downloadEndpoint:
            '/classrooms/classroom-1/course-material/material-1/download',
        unread: false,
        effectiveVersion: 1,
        publishedAt: '2026-07-02T10:00:00Z',
      ),
    ],
  ),
  liveState: const ClassroomLiveState(state: 'idle'),
  timelyArea: const ClassroomTimelyArea(
    visibility: 'hidden',
    reasonCode: 'timely_area.no_current_event',
    event: null,
  ),
  waitingRoom: const ClassroomWaitingRoom(
    state: 'ready',
    visibility: 'visible',
    reasonCode: 'ready',
    label: 'Klassrummet är redo',
    summary: null,
    teacher: _ready,
    gathering: _ready,
    live: _ready,
    participants: ClassroomWaitingRoomParticipantReadiness(
      state: 'ready',
      reasonCode: 'ready',
      label: 'Redo',
      detail: null,
      expectedCount: 0,
      joinedCount: 0,
      readyCount: 0,
      waitingCount: 0,
      pendingCount: 0,
    ),
  ),
  recording: const ClassroomRecording(
    state: 'unavailable',
    visibility: 'visible',
    reasonCode: 'unavailable',
  ),
  replay: _replays(),
);

const _ready = ClassroomWaitingRoomReadinessItem(
  state: 'ready',
  reasonCode: 'ready',
  label: 'Redo',
  detail: null,
);

ClassroomReplay _replays({String? token}) => ClassroomReplay(
  state: 'published',
  visibility: 'visible',
  reasonCode: 'classroom.replay.published',
  pendingCount: 0,
  items: [
    for (var i = 0; i < 6; i++)
      ClassroomReplayItem(
        replayId: 'replay-$i',
        recordingArtifactId: 'recording-$i',
        title: 'Replay $i',
        description: 'A quiet return to the gathering.',
        displayOrder: i,
        mediaAssetId: 'media-$i',
        mediaType: 'video',
        playbackEndpoint: '/classrooms/classroom-1/replay/replay-$i/media',
        playbackToken: token,
        publishedAt: '2026-07-02T10:00:00Z',
      ),
  ],
);

const _conversation = ClassroomConversationProjection(
  summary: ClassroomConversationProjectionSummary(
    state: 'empty',
    visibility: 'visible',
    reasonCode: 'empty',
    conversationId: 'conversation-1',
    rootThreadId: 'thread-1',
    lifecycleStatus: 'active',
    unreadCount: 0,
    latestMessageSequence: 0,
    pinnedCount: 0,
  ),
  messages: [],
  pinnedMessages: [],
);

class _ClassroomRepository implements ClassroomEntryViewRepository {
  int entryReads = 0;
  int replayReads = 0;
  Completer<ClassroomEntryViewPayload>? pending;
  @override
  Future<ClassroomEntryViewPayload> fetchEntryView(String classroomId) {
    entryReads++;
    return pending?.future ?? Future.value(_entryView());
  }

  @override
  Future<ClassroomConversationProjection> fetchConversation(
    String classroomId,
  ) async => _conversation;
  @override
  Future<ClassroomReplay> fetchReplayProjection(String classroomId) async {
    replayReads++;
    return _replays(token: 'fresh-fixture-proof');
  }

  @override
  Uri replayPlaybackUri({required String endpoint, required String token}) =>
      replayPlaybackUriFor(
        base: Uri.parse('https://api.test$endpoint'),
        token: token,
      );
  @override
  dynamic noSuchMethod(Invocation invocation) => super.noSuchMethod(invocation);
}

ScrollPosition _mainPosition(WidgetTester tester) =>
    _position(tester, find.byKey(_scrollKey));
ScrollPosition _position(WidgetTester tester, Finder owner) => tester
    .state<ScrollableState>(
      find.descendant(of: owner, matching: find.byType(Scrollable)).first,
    )
    .position;

Future<void> _moveCenterTo(
  WidgetTester tester,
  ScrollPosition scroll,
  Finder target,
  double y,
) async {
  final offset = scroll.pixels + tester.getCenter(target).dy - y;
  expect(offset, inInclusiveRange(0, scroll.maxScrollExtent));
  scroll.jumpTo(offset);
  await _pumpFrames(tester);
  expect(tester.getCenter(target).dy, closeTo(y, 0.5));
}

Future<void> _pumpFrames(WidgetTester tester) async {
  await tester.pump();
  await tester.pump(const Duration(milliseconds: 500));
  await tester.pump();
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
            for (var c = 0; c < 4; c++)
              bytes.getUint8(
                (point.dy.toInt() * image.width + point.dx.toInt()) * 4 + c,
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

class _FixtureAuthController extends TestAuthController {
  _FixtureAuthController() : super(profile: testProfile());
  @override
  Future<EntryState?> refreshEntryState() async => state.entryState;
}

class _FixtureTokenStorage extends TokenStorage {
  @override
  Future<String?> readAccessToken() async => null;
}

class _FixtureAudio extends HomeAudioController {
  @override
  Future<HomeAudioState> build() async => HomeAudioState(
    items: [
      for (var i = 0; i < 8; i++)
        HomeAudioFeedItem(
          sourceType: HomeAudioSourceType.directUpload,
          title: 'Stillhet $i',
          teacherId: 'fixture-teacher',
          createdAt: DateTime.utc(2026, 10, 18),
          media: ResolvedMediaData(
            mediaId: 'ambient-$i',
            state: 'ready',
            resolvedUrl: 'https://assets.test/ambient-$i.mp3',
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
    url.toString() == _coverUrl
        ? _magentaPng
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
