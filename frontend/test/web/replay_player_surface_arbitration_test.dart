@TestOn('browser')
library;

// ignore_for_file: uri_does_not_exist, avoid_web_libraries_in_flutter, deprecated_member_use
import 'dart:html' as html;
import 'dart:js_util' as js_util;

import 'package:aveli/core/routing/app_routes.dart';
import 'package:aveli/features/classrooms/presentation/replay_player_surface_web.dart';
import 'package:aveli/features/home/application/home_audio_session_controller.dart';
import 'package:aveli/features/home/data/home_audio_repository.dart';
import 'package:aveli/shared/media/ambient/ambient_media_audio_runtime_bridge.dart';
import 'package:aveli/shared/media/runtime/ambient_media_runtime_controller.dart';
import 'package:aveli/shared/media/runtime/media_arbitration_controller.dart';
import 'package:aveli/shared/utils/resolved_media_contract.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import '../helpers/fake_home_audio_engine.dart';

const _position = Duration(seconds: 42);
final _firstUri = Uri.parse(
  'https://fixture.invalid/one.m3u8?proof=private-one',
);
final _secondUri = Uri.parse(
  'https://fixture.invalid/two.m3u8?proof=private-two',
);

Object get _fixture =>
    js_util.getProperty<Object>(html.window, '__replayFixture');
html.VideoElement get _video =>
    js_util.getProperty<html.VideoElement>(_fixture, 'video');
int _count(String key) => js_util.getProperty<num>(_fixture, key).toInt();
void _script(String script) =>
    js_util.callMethod<void>(html.window, 'eval', [script]);

void main() {
  setUp(() {
    clearAmbientMediaRuntimeInitialRoutePolicySeed();
    _script(_installFixture);
  });
  tearDown(() {
    _script('__replayFixture.restore()');
    clearAmbientMediaRuntimeInitialRoutePolicySeed();
  });

  testWidgets('web replay events suspend ambient without losing its session', (
    tester,
  ) async {
    final harness = await _mount(tester);
    _expectRetained(harness);
    _expectClaim(harness.container, active: true);
    expect(harness.engine.pauseCalls, 1);
    expect(
      harness.container.read(homeAudioSessionControllerProvider).isPlaying,
      isFalse,
    );

    for (final event in ['pause', 'ended', 'error']) {
      _video.dispatchEvent(html.Event(event));
      await tester.pump();
      _expectClaim(harness.container, active: false);
      _expectRetained(harness);
      expect(
        harness.container.read(homeAudioSessionControllerProvider).isPlaying,
        isFalse,
        reason: 'release never auto-resumes ambient',
      );
      await tester.runAsync(
        () => harness.container
            .read(homeAudioSessionControllerProvider.notifier)
            .play(),
      );
      _video.dispatchEvent(html.Event('play'));
      _video.dispatchEvent(html.Event('playing'));
      await tester.pump();
      _expectClaim(harness.container, active: true);
      expect(
        harness.container.read(homeAudioSessionControllerProvider).isPlaying,
        isFalse,
      );
    }
    expect(harness.engine.playCalls, 4);
    expect(harness.engine.pauseCalls, 4);
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pumpAndSettle();
    _expectClaim(harness.container, active: false);
    _expectRetained(harness);
  });

  testWidgets('source replacement and dispose release the owned web claim', (
    tester,
  ) async {
    final harness = await _mount(tester);
    final originalVideo = _video;
    await tester.pumpWidget(_app(harness.container, _secondUri));
    await tester.pumpAndSettle();
    expect(_video, same(originalVideo));
    expect(_count('attachments'), 2);
    expect(_count('destroyed'), 1);
    _expectClaim(harness.container, active: true);
    _expectRetained(harness);

    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pumpAndSettle();
    _expectClaim(harness.container, active: false);
    expect(_count('destroyed'), 2);
    originalVideo.dispatchEvent(html.Event('play'));
    await tester.pump();
    _expectClaim(harness.container, active: false);
    _expectRetained(harness);
    expect(tester.takeException(), isNull);
  });

  testWidgets('a rejected autoplay releases the web claim', (tester) async {
    _script('__replayFixture.rejectPlay = true');
    final harness = await _mount(tester);
    _expectClaim(harness.container, active: false);
    _expectRetained(harness);
    expect(harness.events, contains('play_rejected'));
    expect(
      find.text('Tryck på spela i videon för att starta återblicken.'),
      findsOneWidget,
    );
    expect(harness.engine.playCalls, 1, reason: 'release never auto-resumes');
    expect(tester.takeException(), isNull);
    await tester.pumpWidget(const SizedBox.shrink());
  });

  testWidgets('fatal HLS errors release pending playback; recovery keeps it', (
    tester,
  ) async {
    _script('__replayFixture.pendingPlay = true');
    final harness = await _mount(tester);
    _expectClaim(harness.container, active: true);
    _script('__replayFixture.emitError(0, false)');
    await tester.pump();
    _expectClaim(harness.container, active: true);
    expect(_count('destroyed'), 0);

    _script('__replayFixture.emitError(0, true)');
    await tester.pump();
    _expectClaim(harness.container, active: false);
    _expectRetained(harness);
    expect(_count('destroyed'), 1);
    expect(harness.events, contains('hlsjs_fatal_error'));
    expect(
      find.text(
        'Återblicken kunde inte spelas upp. Gå tillbaka och öppna den igen.',
      ),
      findsOneWidget,
    );
    expect(harness.events.join(' '), isNot(contains('private')));
    expect(
      harness.container.read(homeAudioSessionControllerProvider).isPlaying,
      isFalse,
    );
    await tester.pumpWidget(const SizedBox.shrink());
    expect(_count('destroyed'), 1);
    expect(tester.takeException(), isNull);
  });

  testWidgets('late HLS errors cannot release a replacement attachment', (
    tester,
  ) async {
    final harness = await _mount(tester);
    await tester.pumpWidget(_app(harness.container, _secondUri));
    await tester.pumpAndSettle();
    _expectClaim(harness.container, active: true);
    _script('__replayFixture.emitError(0, true)');
    await tester.pump();
    _expectClaim(harness.container, active: true);
    expect(_count('destroyed'), 1);
    await tester.pumpWidget(const SizedBox.shrink());
    _script('__replayFixture.emitError(1, true)');
    await tester.pumpAndSettle();
    _expectClaim(harness.container, active: false);
    expect(_count('destroyed'), 2);
    expect(tester.takeException(), isNull);
  });

  for (final stage in [
    'isSupported',
    'constructor',
    'on',
    'loadSource',
    'attachMedia',
  ]) {
    testWidgets('synchronous HLS $stage failure releases the web claim', (
      tester,
    ) async {
      _script('__replayFixture.throwAt = "$stage"');
      final harness = await _mount(tester);
      _expectClaim(harness.container, active: false);
      _expectRetained(harness);
      expect(
        _count('destroyed'),
        ['isSupported', 'constructor'].contains(stage) ? 0 : 1,
      );
      expect(harness.events, contains('hlsjs_attach_failed'));
      expect(harness.events.join(' '), isNot(contains('private')));
      expect(_count('plays'), 0);
      expect(tester.takeException(), isNull);
      await tester.pumpWidget(const SizedBox.shrink());
    });
  }

  testWidgets('queued source changes attach only the current revision', (
    tester,
  ) async {
    final harness = await _mount(tester);
    final element = tester.element(find.byType(ReplayPlayerSurface));
    element.owner!.buildScope(element, () {
      for (final uri in [_secondUri, _firstUri]) {
        element.update(
          ReplayPlayerSurface(
            key: const ValueKey('replay'),
            playbackUri: uri,
            title: 'Replay fixture',
          ),
        );
      }
    });
    await tester.pumpWidget(_app(harness.container, _firstUri));
    await tester.pumpAndSettle();
    expect(_count('attachments'), 2);
    expect(_count('destroyed'), 1);
    _expectClaim(harness.container, active: true);
    _expectRetained(harness);
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pumpAndSettle();
    expect(_count('destroyed'), 2);
    expect(tester.takeException(), isNull);
  });

  testWidgets('late HLS completion cannot restart a disposed surface', (
    tester,
  ) async {
    _script('__replayFixture.withholdHls()');
    final harness = await _mount(tester);
    _expectClaim(harness.container, active: true);
    expect(_count('attachments'), 0);
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pumpAndSettle();
    _expectClaim(harness.container, active: false);
    _script('__replayFixture.finishHls()');
    await tester.pump();
    expect(_count('attachments'), 0);
    expect(_count('plays'), 0);
    _expectClaim(harness.container, active: false);
    _expectRetained(harness);
    expect(tester.takeException(), isNull);
  });

  testWidgets('reopening during script loading shares one download', (
    tester,
  ) async {
    _script('__replayFixture.withholdHls()');
    final harness = await _mount(tester);
    expect(_count('scriptRequests'), 1);
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pumpAndSettle();
    await tester.pumpWidget(_app(harness.container, _secondUri));
    await tester.pumpAndSettle();
    expect(_count('scriptRequests'), 1);
    expect(_count('attachments'), 0);
    _script('__replayFixture.finishHls()');
    await tester.runAsync(() => Future<void>.delayed(Duration.zero));
    await tester.pumpAndSettle();
    expect(_count('attachments'), 1);
    expect(_count('plays'), 1);
    _expectClaim(harness.container, active: true);
    await tester.pumpWidget(const SizedBox.shrink());
    await tester.pumpAndSettle();
    expect(_count('destroyed'), 1);
    expect(tester.takeException(), isNull);
  });

  for (final timeout in [false, true]) {
    testWidgets(
      'script ${timeout ? "timeout" : "failure"} releases playback and allows retry',
      (tester) async {
        _script('__replayFixture.withholdHls()');
        final harness = await _mount(tester);
        if (timeout) {
          await tester.pump(const Duration(seconds: 16));
        } else {
          _script('__replayFixture.script.dispatchEvent(new Event("error"))');
        }
        await tester.runAsync(() => Future<void>.delayed(Duration.zero));
        await tester.pumpAndSettle();
        expect(harness.events, contains('hlsjs_load_failed'));
        expect(
          find.text(
            'Återblicken kunde inte spelas upp. Gå tillbaka och öppna den igen.',
          ),
          findsOneWidget,
        );
        _expectClaim(harness.container, active: false);
        expect(_count('attachments'), 0);
        await tester.pumpWidget(const SizedBox.shrink());
        await tester.pumpAndSettle();
        await tester.pumpWidget(_app(harness.container, _secondUri));
        await tester.pumpAndSettle();
        expect(_count('scriptRequests'), 2);
        _script('__replayFixture.finishHls()');
        await tester.runAsync(() => Future<void>.delayed(Duration.zero));
        await tester.pumpAndSettle();
        expect(_count('attachments'), 1);
        expect(_count('plays'), 1);
        _expectClaim(harness.container, active: true);
        await tester.pumpWidget(const SizedBox.shrink());
        await tester.pumpAndSettle();
        _expectClaim(harness.container, active: false);
        expect(tester.takeException(), isNull);
      },
    );
  }
}

typedef _Harness = ({
  ProviderContainer container,
  FakeHomeAudioEngine engine,
  FakeHomeAudioEngineFactory factory,
  List<String> events,
});

Future<_Harness> _mount(WidgetTester tester) async {
  final factory = FakeHomeAudioEngineFactory();
  final container = ProviderContainer(
    overrides: [
      homeAudioEngineFactoryProvider.overrideWithValue(factory.create),
      ambientMediaRuntimeAuthGateProvider.overrideWithValue(true),
    ],
  );
  addTearDown(container.dispose);
  container
      .read(ambientMediaRuntimeControllerProvider.notifier)
      .applyRouteName(AppRoute.classroom);
  final bridge = container.listen<void>(
    ambientMediaAudioRuntimeBridgeProvider,
    (previous, next) {},
    fireImmediately: true,
  );
  addTearDown(bridge.close);
  await tester.runAsync(() async {
    final session = container.read(homeAudioSessionControllerProvider.notifier);
    await session.hydrateQueue([
      HomeAudioFeedItem(
        sourceType: HomeAudioSourceType.directUpload,
        title: 'Ambient fixture',
        teacherId: 'fixture-teacher',
        createdAt: DateTime.utc(2026, 10, 18),
        media: const ResolvedMediaData(
          mediaId: 'ambient-fixture',
          state: 'ready',
          resolvedUrl: 'https://fixture.invalid/ambient.mp3',
        ),
      ),
    ]);
    await session.play();
  });
  final engine = factory.single;
  engine.emitProgress(_position);
  final events = <String>[];
  await tester.pumpWidget(_app(container, _firstUri, events: events));
  await tester.runAsync(() => Future<void>.delayed(Duration.zero));
  await tester.pumpAndSettle();
  return (
    container: container,
    engine: engine,
    factory: factory,
    events: events,
  );
}

Widget _app(ProviderContainer container, Uri uri, {List<String>? events}) =>
    UncontrolledProviderScope(
      container: container,
      child: MaterialApp(
        home: Scaffold(
          body: SizedBox(
            width: 400,
            child: ReplayPlayerSurface(
              key: const ValueKey('replay'),
              playbackUri: uri,
              title: 'Replay fixture',
              onEngineEvent: events?.add,
            ),
          ),
        ),
      ),
    );

void _expectClaim(ProviderContainer container, {required bool active}) {
  final arbitration = container.read(mediaArbitrationControllerProvider);
  expect(arbitration.claims, hasLength(active ? 1 : 0));
  if (active) {
    expect(arbitration.activeClaim?.domain, MediaPlaybackDomain.inlineMedia);
    expect(arbitration.activeClaim?.id, isNot(contains('proof')));
    expect(arbitration.activeClaim?.id, isNot(contains('private')));
  }
  final runtime = container.read(ambientMediaRuntimeStateProvider);
  expect(runtime.isSuspended, active);
  expect(runtime.canPlayAmbient, !active);
  expect(runtime.shouldDispose, isFalse);
}

void _expectRetained(_Harness harness) {
  expect(harness.factory.createCount, 1);
  expect(harness.engine.loadedUrls, hasLength(1));
  expect(harness.engine.disposeCalls, 0);
  expect(harness.engine.currentPosition, _position);
  final session = harness.container.read(homeAudioSessionControllerProvider);
  expect(session.currentEntry?.mediaId, 'ambient-fixture');
  expect(session.position, _position);
}

const _installFixture = r'''
(() => {
  const proto = HTMLMediaElement.prototype;
  const saved = {};
  for (const key of ['play', 'pause', 'load', 'canPlayType']) saved[key] = proto[key];
  const append = Node.prototype.appendChild;
  const oldHls = window.Hls;
  const f = window.__replayFixture = {
    attachments: 0, destroyed: 0, plays: 0, rejectPlay: false, pendingPlay: false,
    throwAt: null, instances: [],
    holdHls: false, script: null, video: null, scriptRequests: 0,
  };
  const fail = (stage) => {
    if (f.throwAt === stage) throw new Error('private fixture failure');
  };
  class Hls {
    static Events = { ERROR: 'hlsError' };
    static isSupported() { fail('isSupported'); return true; }
    constructor() { fail('constructor'); f.instances.push(this); }
    on(event, callback) { fail('on'); this.errorCallback = callback; }
    loadSource(source) { fail('loadSource'); this.source = source; }
    attachMedia(video) { fail('attachMedia'); f.video = video; f.attachments++; }
    destroy() { f.destroyed++; }
  }
  f.emitError = (index, fatal) => f.instances[index].errorCallback(
    Hls.Events.ERROR, { fatal, details: 'private fixture error' });
  window.Hls = Hls;
  proto.canPlayType = function() { return ''; };
  proto.play = function() {
    f.plays++;
    if (f.rejectPlay) return Promise.reject(new Error('fixture rejection'));
    if (f.pendingPlay) return new Promise(() => {});
    this.dispatchEvent(new Event('play'));
    this.dispatchEvent(new Event('playing'));
    return Promise.resolve();
  };
  proto.pause = function() { this.dispatchEvent(new Event('pause')); };
  proto.load = function() {};
  Node.prototype.appendChild = function(node) {
    if (f.holdHls && node.tagName === 'SCRIPT' &&
        node.src.includes('/vendor/hls_1.4.10.js')) {
      f.script = node;
      f.scriptRequests++;
      return node;
    }
    return append.call(this, node);
  };
  f.withholdHls = () => { delete window.Hls; f.holdHls = true; };
  f.finishHls = () => { window.Hls = Hls; f.script.dispatchEvent(new Event('load')); };
  f.restore = () => {
    for (const key of Object.keys(saved)) proto[key] = saved[key];
    Node.prototype.appendChild = append;
    if (oldHls === undefined) delete window.Hls; else window.Hls = oldHls;
    delete window.__replayFixture;
  };
})();
''';
