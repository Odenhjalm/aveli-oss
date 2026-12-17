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
import 'package:aveli/data/models/profile.dart';
import 'package:aveli/data/repositories/profile_repository.dart';
import 'package:aveli/domain/models/entry_state.dart';
import 'package:aveli/features/assessments/application/assessment_presentation_provider.dart';
import 'package:aveli/features/community/presentation/profile_page.dart';
import 'package:aveli/features/community/presentation/widgets/profile_logout_section.dart';
import 'package:aveli/features/courses/application/course_providers.dart';
import 'package:aveli/features/home/application/ambient_home_audio_runtime_bridge.dart';
import 'package:aveli/features/home/application/home_audio_controller.dart';
import 'package:aveli/features/home/application/home_audio_session_controller.dart';
import 'package:aveli/features/home/data/home_audio_repository.dart';
import 'package:aveli/features/home/presentation/widgets/home_audio_section.dart';
import 'package:aveli/features/media/application/profile_avatar_upload_controller.dart';
import 'package:aveli/features/profile/application/badges_providers.dart';
import 'package:aveli/features/profile/application/notification_preferences_providers.dart';
import 'package:aveli/features/profile/data/badge_models.dart';
import 'package:aveli/features/profile/data/badges_api.dart';
import 'package:aveli/features/profile/data/notification_preferences_api.dart';
import 'package:aveli/shared/media/runtime/ambient_media_runtime_controller.dart';
import 'package:aveli/shared/media/runtime/ambient_media_shell_host.dart';
import 'package:aveli/shared/navigation/learner_room_navigation.dart';
import 'package:aveli/shared/utils/resolved_media_contract.dart';
import 'package:aveli/shared/widgets/app_scaffold.dart';
import 'package:aveli/shared/widgets/brand_header.dart';
import 'package:aveli/shared/widgets/learner_room_container.dart';

import '../features/profile/badge_test_fixtures.dart';
import '../features/widget_screenshots/iphone_widget_screenshot_test_helpers.dart'
    show
        TestImageHttpOverrides,
        TestAuthController,
        appShellTestOverrides,
        testProfile;
import '../helpers/fake_home_audio_engine.dart';

const _avatarUrl = 'https://assets.test/profile-scroll-avatar.png';
const _scrollKey = PageStorageKey<String>('profile-scroll');
const _avatarKey = ValueKey('profile-avatar-picker');
const _toggleKey = ValueKey('home-audio-track-list-toggle');
const _playKey = ValueKey('home-player-play-button');
late List<int> _magentaPng;

final _profileEditFields = find.byWidgetPredicate(
  (widget) =>
      widget is TextField && widget.decoration?.labelText != 'Presentkortskod',
);

void main() {
  late HttpOverrides? previousOverrides;
  late bool previousHitTestWarningPolicy;
  setUpAll(() async {
    previousHitTestWarningPolicy = WidgetController.hitTestWarningShouldBeFatal;
    WidgetController.hitTestWarningShouldBeFatal = true;
    previousOverrides = HttpOverrides.current;
    HttpOverrides.global = _ImageOverrides();
    final recorder = ui.PictureRecorder();
    Canvas(recorder).drawPaint(Paint()..color = const Color(0xFFFF00FF));
    final picture = recorder.endRecording();
    final image = await picture.toImage(4, 4);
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
    (Size(1440, 900), EdgeInsets.zero),
    (Size(390, 844), EdgeInsets.only(top: 47, bottom: 34)),
  ]) {
    testWidgets(
      'Profile paints below fixed chrome with usable controls at ${size.width} inset ${insets.top}',
      (tester) async {
        _setViewport(tester, size, insets);
        final fixture = await _pumpProfile(tester);
        final main = _mainPosition(tester);
        final originalPage = tester.state(find.byType(ProfilePage));
        final originalPlayer = tester.state(find.byType(HomeAudioSection));
        final avatar = find.byKey(_avatarKey);
        final avatarImage = find.descendant(
          of: avatar,
          matching: find.byType(Image),
        );
        expect(avatarImage, findsOneWidget);
        expect(find.byType(LearnerRoomContainer), findsOneWidget);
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
          final title = tester.getRect(find.text('Din profil'));
          expect(header.top, 0);
          expect(player.top, closeTo(header.bottom + 8, 0.5));
          expect(title.top, greaterThan(player.bottom));
          expect(title.top - player.bottom, inInclusiveRange(150, 190));
          expect(tester.getRect(avatar).width, 76);
          final x = tester.getCenter(avatarImage).dx;
          expect(x, inInclusiveRange(player.left, player.right));

          for (final y in [header.bottom - 6, player.bottom - 5]) {
            await _moveCenterTo(tester, main, avatarImage, y);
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
            await _moveCenterTo(tester, main, avatarImage, y);
            await tester.tapAt(Offset(x, y));
            await _pumpFrames(tester);
            expect(fixture.pickerCalls, 0);
            expect(find.byType(ProfilePage), findsOneWidget);
          }
          await _moveCenterTo(tester, main, avatarImage, player.bottom + 50);
          await tester.tap(avatar);
          await _pumpFrames(tester);
          expect(fixture.pickerCalls, 1);
          fixture.pickerCalls = 0;

          final beforeDrag = main.pixels;
          await tester.dragFrom(
            Offset(size.width / 2, player.bottom + 120),
            const Offset(0, -70),
          );
          await _pumpFrames(tester);
          expect(main.pixels, greaterThan(beforeDrag));
          expect(tester.state(find.byType(ProfilePage)), same(originalPage));
          expect(
            tester.state(find.byType(HomeAudioSection)),
            same(originalPlayer),
          );
          fixture.expectAudio();

          main.jumpTo(main.maxScrollExtent);
          await _pumpFrames(tester);
          final logout = tester.getRect(find.byType(ProfileLogoutSection));
          final logo = tester.getRect(
            find.byKey(const ValueKey('profile-terminal-logo')),
          );
          final footer = tester.getRect(
            find.byKey(const ValueKey('profile-legal-footer')),
          );
          final spacer = tester.getSize(
            find.byKey(const ValueKey('profile-bottom-safe-area-spacer')),
          );
          expect(logout.bottom, lessThanOrEqualTo(logo.top));
          expect(logo.bottom, lessThanOrEqualTo(footer.top));
          expect(footer.top, greaterThan(player.bottom));
          expect(
            footer.bottom,
            lessThanOrEqualTo(size.height - insets.bottom - 36),
          );
          expect(spacer.height, insets.bottom + 16);
          if (tester.getRect(find.text('Logga ut')).top < player.bottom + 10) {
            await _moveCenterTo(
              tester,
              main,
              find.text('Logga ut'),
              player.bottom + 45,
            );
          }
          final logoutOffset = main.pixels;
          await tester.tap(find.text('Logga ut'));
          await _pumpFrames(tester);
          expect(find.byType(AlertDialog), findsOneWidget);
          await tester.tap(find.text('Avbryt'));
          await _pumpFrames(tester);
          expect(main.pixels, closeTo(logoutOffset, 0.01));
          fixture.expectAudio();
        }

        await tester.tap(find.byKey(_toggleKey));
        await _pumpFrames(tester);
        final playCenter = tester.getCenter(find.byKey(_playKey));
        await _moveCenterTo(tester, main, avatarImage, playCenter.dy);
        await tester.tap(find.byKey(_playKey));
        await _pumpFrames(tester);
        expect(fixture.engine.pauseCalls, 1);
        expect(fixture.pickerCalls, 0);
        await tester.tap(find.byKey(_playKey));
        await _pumpFrames(tester);
        fixture.expectAudio(playCalls: 2, pauseCalls: 1);

        if (size.width > 900) {
          expect(tester.getRect(find.byKey(_scrollKey)).width, 860);
          await tester.tapAt(Offset(100, playCenter.dy));
          await _pumpFrames(tester);
          expect(fixture.pickerCalls, 0);
          fixture.expectAudio(playCalls: 2, pauseCalls: 1);
        }
        await tester.tap(find.byIcon(Icons.home_outlined));
        await _pumpFrames(tester);
        expect(find.text('Home fixture reached'), findsOneWidget);
        fixture.expectAudio(playCalls: 2, pauseCalls: 1);
        expect(tester.takeException(), isNull);
      },
    );
  }

  testWidgets(
    'Profile editing, focus and keyboard reachability survive player expansion and push/back',
    (tester) async {
      const size = Size(390, 844);
      const insets = EdgeInsets.only(top: 47, bottom: 34);
      _setViewport(tester, size, insets);
      final fixture = await _pumpProfile(tester);
      final main = _mainPosition(tester);
      await tester.tap(find.text('Ändra'));
      await _pumpFrames(tester);
      final name = _field('Visningsnamn');
      final bio = _field('Beskrivning');
      final compactPlayer = tester.getRect(find.byType(HomeAudioSection));
      await _moveCenterTo(tester, main, name, compactPlayer.bottom + 100);
      await tester.tap(name);
      await tester.enterText(name, 'Unsaved name');
      await tester.pumpAndSettle();
      await _moveCenterTo(tester, main, bio, compactPlayer.bottom + 110);
      await tester.pumpAndSettle();
      expect(bio.hitTestable(), findsOneWidget);
      await tester.tap(bio);
      await tester.enterText(bio, 'Unsaved biography');
      await _pumpFrames(tester);
      final nameController = tester.widget<TextField>(name).controller;
      final bioController = tester.widget<TextField>(bio).controller;
      final editable = tester.state<EditableTextState>(
        find.descendant(of: bio, matching: find.byType(EditableText)),
      );
      final page = tester.state(find.byType(ProfilePage));
      final player = tester.state(find.byType(HomeAudioSection));
      expect(editable.widget.focusNode.hasFocus, isTrue);
      final beforeExpansion = main.pixels;
      expect(
        tester.widget<IconButton>(find.byKey(_toggleKey)).onPressed,
        isNotNull,
      );
      await tester.tap(find.byKey(_toggleKey));
      await _pumpFrames(tester);
      expect(
        find.byKey(const ValueKey('home-audio-track-list')),
        findsOneWidget,
      );
      expect(_mainPosition(tester), same(main));
      expect(main.pixels, closeTo(beforeExpansion, 0.01));
      expect(tester.widget<TextField>(name).controller, same(nameController));
      expect(tester.widget<TextField>(bio).controller, same(bioController));
      expect(bioController!.text, 'Unsaved biography');
      expect(editable.widget.focusNode.hasFocus, isTrue);
      fixture.expectAudio();

      await _moveCenterTo(
        tester,
        main,
        bio,
        tester.getRect(find.byType(HomeAudioSection)).bottom + 110,
      );
      final beforeNavigation = main.pixels;

      unawaited(fixture.router.pushNamed<void>(AppRoute.settings));
      await _pumpFrames(tester);
      expect(find.text('Settings fixture reached'), findsOneWidget);
      fixture.router.pop();
      await _pumpFrames(tester);
      expect(tester.state(find.byType(ProfilePage)), same(page));
      expect(tester.state(find.byType(HomeAudioSection)), same(player));
      expect(_mainPosition(tester), same(main));
      expect(main.pixels, closeTo(beforeNavigation, 0.01));
      expect(tester.widget<TextField>(name).controller, same(nameController));
      expect(tester.widget<TextField>(bio).controller, same(bioController));
      expect(nameController!.text, 'Unsaved name');
      expect(bioController.text, 'Unsaved biography');
      expect(editable.widget.focusNode.hasFocus, isTrue);
      fixture.expectAudio();

      await tester.tap(find.byKey(_toggleKey));
      await _pumpFrames(tester);
      tester.view.viewInsets = const FakeViewPadding(bottom: 300);
      tester.view.padding = const FakeViewPadding(top: 47);
      await _pumpFrames(tester);
      final playerRect = tester.getRect(find.byType(HomeAudioSection));
      await _moveCenterTo(tester, main, bio, playerRect.bottom + 110);
      expect(tester.getRect(bio).top, greaterThan(playerRect.bottom));
      expect(tester.getRect(bio).bottom, lessThan(size.height - 300));
      expect(editable.widget.focusNode.hasFocus, isTrue);
      main.jumpTo(main.maxScrollExtent);
      await _pumpFrames(tester);
      final finalLink = tester.getRect(find.text('Data Deletion'));
      expect(finalLink.top, greaterThan(playerRect.bottom));
      expect(finalLink.bottom, lessThan(size.height - 300));

      await _moveCenterTo(
        tester,
        main,
        find.text('Avbryt'),
        playerRect.bottom + 45,
      );
      await tester.tap(find.text('Avbryt'));
      await _pumpFrames(tester);
      expect(_profileEditFields, findsNothing);
      expect(fixture.repository.updateCalls, 0);
      expect(find.text('Aveli User'), findsOneWidget);
      expect(find.text('Layout test profile'), findsOneWidget);

      tester.view.viewInsets = const FakeViewPadding();
      tester.view.padding = const FakeViewPadding(top: 47, bottom: 34);
      main.jumpTo(0);
      await _pumpFrames(tester);
      await tester.tap(find.text('Ändra'));
      await _pumpFrames(tester);
      await _moveCenterTo(
        tester,
        main,
        _field('Visningsnamn'),
        compactPlayer.bottom + 100,
      );
      await tester.tap(_field('Visningsnamn'));
      await tester.enterText(_field('Visningsnamn'), '  Updated name  ');
      await tester.pumpAndSettle();
      await _moveCenterTo(
        tester,
        main,
        _field('Beskrivning'),
        compactPlayer.bottom + 110,
      );
      await tester.pumpAndSettle();
      expect(_field('Beskrivning').hitTestable(), findsOneWidget);
      await tester.tap(_field('Beskrivning'));
      await tester.enterText(_field('Beskrivning'), '  Updated biography  ');
      await _pumpFrames(tester);
      await _moveCenterTo(
        tester,
        main,
        find.text('Spara'),
        tester.getRect(find.byType(HomeAudioSection)).bottom + 45,
      );
      await tester.tap(find.text('Spara'));
      await _pumpFrames(tester);
      expect(fixture.repository.updateCalls, 1);
      expect(fixture.repository.profile.displayName, 'Updated name');
      expect(fixture.repository.profile.bio, 'Updated biography');
      expect(_profileEditFields, findsNothing);
      expect(find.text('Updated name'), findsOneWidget);
      expect(find.text('Updated biography'), findsOneWidget);
      expect(find.text('Profilen uppdaterad.'), findsOneWidget);
      fixture.expectAudio();
      expect(tester.takeException(), isNull);
    },
  );
}

Finder _field(String label) => find.byWidgetPredicate(
  (widget) => widget is TextField && widget.decoration?.labelText == label,
);

Future<_Fixture> _pumpProfile(WidgetTester tester) async {
  final fixture = _Fixture();
  addTearDown(fixture.container.dispose);
  addTearDown(fixture.router.dispose);
  fixture.container
      .read(ambientMediaRuntimeControllerProvider.notifier)
      .applyRoutePath(RoutePath.profile);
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
  final repository = _ProfileRepository(
    testProfile().copyWith(photoUrl: _avatarUrl),
  );
  int pickerCalls = 0;
  FakeHomeAudioEngine get engine => factory.single;
  late final router = GoRouter(
    initialLocation: RoutePath.profile,
    routes: [
      GoRoute(
        path: RoutePath.profile,
        name: AppRoute.profile,
        builder: (context, state) => const ProfilePage(),
      ),
      GoRoute(
        path: RoutePath.home,
        name: AppRoute.home,
        builder: (context, state) => const AppScaffold(
          title: 'Home',
          body: Text('Home fixture reached'),
        ),
      ),
      GoRoute(
        path: RoutePath.settings,
        name: AppRoute.settings,
        builder: (context, state) => const AppScaffold(
          title: 'Settings',
          body: Text('Settings fixture reached'),
        ),
      ),
    ],
  );
  late final container = ProviderContainer(
    overrides: [
      ...appShellTestOverrides(),
      authControllerProvider.overrideWith(
        (ref) => _FixtureAuthController(repository.profile),
      ),
      tokenStorageProvider.overrideWithValue(_FixtureTokenStorage()),
      profileRepositoryProvider.overrideWithValue(repository),
      profileAvatarPickerProvider.overrideWithValue(() async {
        pickerCalls++;
        return null;
      }),
      myCoursesProvider.overrideWith((ref) async => []),
      badgesApiProvider.overrideWithValue(_EmptyBadgesApi()),
      assessmentPresentationTextsProvider.overrideWith(
        (ref) async => badgeNeutralFixture(),
      ),
      notificationPreferencesApiProvider.overrideWithValue(
        _EmptyNotificationPreferencesApi(),
      ),
      homeAudioProvider.overrideWith(_FixtureAudio.new),
      homeAudioEngineFactoryProvider.overrideWithValue(factory.create),
      ambientMediaRuntimeAuthGateProvider.overrideWithValue(true),
      ambientMediaShellRenderBuilderProvider.overrideWithValue(
        (context, state) => const HomeAudioSection(),
      ),
      learnerRoomContainerCanEnterAppProvider.overrideWithValue(true),
      learnerRoomSwipeNavigationEnabledProvider.overrideWithValue(true),
    ],
  );

  void expectAudio({int playCalls = 1, int pauseCalls = 0}) {
    expect(factory.createCount, 1);
    expect(engine.loadedUrls, hasLength(1));
    expect(engine.playCalls, playCalls);
    expect(engine.pauseCalls, pauseCalls);
    expect(engine.disposeCalls, 0);
    expect(engine.currentPosition, const Duration(seconds: 42));
    expect(
      container.read(homeAudioSessionControllerProvider).isPlaying,
      isTrue,
    );
  }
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
  addTearDown(tester.view.resetViewInsets);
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
  _FixtureAuthController(Profile profile) : super(profile: profile);

  @override
  Future<EntryState?> refreshEntryState() async => state.entryState;
}

class _FixtureTokenStorage extends TokenStorage {
  @override
  Future<String?> readAccessToken() async => null;
}

class _ProfileRepository implements ProfileRepository {
  _ProfileRepository(this.profile);
  Profile profile;
  int updateCalls = 0;
  @override
  Future<Profile?> getMe() async => profile;
  @override
  Future<Profile> updateMe({String? displayName, String? bio}) async {
    updateCalls++;
    return profile = profile.copyWith(displayName: displayName, bio: bio);
  }
}

class _EmptyBadgesApi implements BadgesApi {
  @override
  Future<CredentialBadgesProjection?> fetch() async => null;
  @override
  Future<CredentialVisibilityDecisionResult> decide(
    CredentialVisibilityDecisionRequest request,
  ) => throw StateError('Badge decisions are outside this fixture');
}

class _EmptyNotificationPreferencesApi implements NotificationPreferencesApi {
  @override
  Future<NotificationPreferencesSurface> fetch() async =>
      const NotificationPreferencesSurface(items: [], textBundles: []);
  @override
  Future<NotificationPreferenceRecord> setChannel({
    required String type,
    required NotificationChannel channel,
    required bool enabled,
  }) => throw StateError('Notification changes are outside this fixture');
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
    url.toString() == _avatarUrl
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
