@TestOn('browser')
library;

import 'dart:js_interop';
import 'dart:js_interop_unsafe';
import 'dart:ui' as ui;

import 'package:dart_webrtc/dart_webrtc.dart' as dart_rtc;
import 'package:flutter/material.dart';
import 'package:flutter/rendering.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:livekit_client/livekit_client.dart' as livekit;
import 'package:web/web.dart' as web;

import 'package:aveli/features/classrooms/presentation/live_classroom_video_surfaces.dart';
import 'package:aveli/shared/media/rendering/live_video_renderer.dart';

@JS('eval')
external JSAny? _eval(JSString code);

void _script(String code) => _eval(code.toJS);
JSObject get _fixture =>
    globalContext.getProperty<JSObject>('previewFixture'.toJS);

Future<List<int>> _pixel(WidgetTester tester, GlobalKey key) async {
  return (await tester.runAsync(() async {
    final boundary =
        key.currentContext!.findRenderObject()! as RenderRepaintBoundary;
    final image = await boundary.toImage(pixelRatio: 1);
    final bytes = (await image.toByteData(format: ui.ImageByteFormat.rawRgba))!;
    final offset = ((image.height ~/ 2) * image.width + image.width ~/ 2) * 4;
    final rgb = List<int>.generate(
      3,
      (channel) => bytes.getUint8(offset + channel),
    );
    image.dispose();
    return rgb;
  }))!;
}

Future<List<int>> _waitColor(
  WidgetTester tester,
  GlobalKey key,
  int channel, {
  bool retainImage = false,
}) async {
  var pixel = <int>[];
  for (var i = 0; i < 150; i++) {
    await tester.runAsync(
      () => Future<void>.delayed(const Duration(milliseconds: 20)),
    );
    await tester.pump(const Duration(milliseconds: 20));
    pixel = await _pixel(tester, key);
    if (retainImage) {
      expect(
        pixel.any((value) => value > 100),
        isTrue,
        reason: 'Black frame while decoding the replacement track ($pixel)',
      );
    }
    if (pixel[channel] > 150 && pixel[(channel + 1) % 3] < 90) return pixel;
  }
  fail('No test color rendered. Last RGB value was $pixel');
}

void main() {
  setUp(() {
    _script(r'''
      const f = globalThis.previewFixture = {streams: [], timers: [], calls: 0};
      f.create = color => {
        const canvas = document.createElement('canvas');
        canvas.width = 320; canvas.height = 180;
        const ctx = canvas.getContext('2d');
        const draw = () => {ctx.fillStyle = color; ctx.fillRect(0, 0, 320, 180);};
        draw();
        const stream = canvas.captureStream(30);
        f.timers.push(setInterval(draw, 30));
        f.streams.push(stream);
        return stream;
      };
      f.raw = f.create('#20d040');
      f.audioContext = new AudioContext();
      f.audio = f.audioContext.createMediaStreamDestination().stream;
      f.audioTrack = f.audio.getAudioTracks()[0];
      f.raw.addTrack(f.audioTrack);
      f.effect = f.create('#2040d0');
      f.image = f.create('#d04020');
      f.effectTrack = f.effect.getVideoTracks()[0];
      f.imageTrack = f.image.getVideoTracks()[0];
      f.savedGetUserMedia = navigator.mediaDevices.getUserMedia;
      navigator.mediaDevices.getUserMedia = async () => {f.calls++; return f.raw;};
      f.cleanup = () => {
        navigator.mediaDevices.getUserMedia = f.savedGetUserMedia;
        f.timers.forEach(clearInterval);
        f.streams.forEach(s => s.getTracks().forEach(t => t.stop()));
        f.audioContext.close();
        delete globalThis.previewFixture;
      };
    ''');
  });
  tearDown(() => _script('previewFixture.cleanup()'));

  testWidgets(
    'Classroom retains painted pixels throughout same-camera effect handoffs',
    (tester) async {
      final track = (await tester.runAsync(
        livekit.LocalVideoTrack.createCameraTrack,
      ))!;
      final raw = track.mediaStreamTrack;
      final effect = dart_rtc.MediaStreamTrackWeb(
        _fixture.getProperty<web.MediaStreamTrack>('effectTrack'.toJS),
      );
      final image = dart_rtc.MediaStreamTrackWeb(
        _fixture.getProperty<web.MediaStreamTrack>('imageTrack'.toJS),
      );
      final key = GlobalKey();

      Widget subject(String revision) => MaterialApp(
        home: Center(
          child: RepaintBoundary(
            key: key,
            child: SizedBox(
              width: 320,
              height: 180,
              child: ColoredBox(
                color: Colors.black,
                child: TeacherVideoSurfaceView<livekit.LocalVideoTrack>(
                  processedTrack: track,
                  processedTrackRevision: revision,
                  cameraEnabled: true,
                  unavailable: false,
                  trackBuilder: (context, activeTrack) =>
                      buildLiveKitVideoTrackRenderer(
                        context,
                        activeTrack,
                        mediaRevision: revision,
                      ),
                ),
              ),
            ),
          ),
        ),
      );

      try {
        await tester.pumpWidget(subject('raw-1'));
        await _waitColor(tester, key, 1);
        for (final step in [
          (track: effect, revision: 'blur-cold', channel: 2),
          (track: image, revision: 'image-warm', channel: 0),
          (track: raw, revision: 'raw-return', channel: 1),
          (track: effect, revision: 'blur-warm', channel: 2),
          (track: raw, revision: 'raw-final', channel: 1),
        ]) {
          // ignore: invalid_use_of_internal_member
          track.setProcessedTrack(step.track);
          // ignore: invalid_use_of_internal_member
          track.events.emit(livekit.TrackProcessorUpdateEvent(track: track));
          await tester.pumpWidget(subject(step.revision));
          final first = await _pixel(tester, key);
          debugPrint('PREVIEW_HANDOFF ${step.revision} first_rgb=$first');
          expect(
            first.any((value) => value > 100),
            isTrue,
            reason:
                '${step.revision}: keep the previous frame until the replacement renders',
          );
          await _waitColor(tester, key, step.channel, retainImage: true);
          expect(tester.takeException(), isNull);
        }
        // ignore: invalid_use_of_internal_member
        track.setProcessedTrack(effect);
        // ignore: invalid_use_of_internal_member
        track.events.emit(livekit.TrackProcessorUpdateEvent(track: track));
        await tester.pumpWidget(subject('cancel-start'));
        // ignore: invalid_use_of_internal_member
        track.setProcessedTrack(raw);
        // ignore: invalid_use_of_internal_member
        track.events.emit(livekit.TrackProcessorUpdateEvent(track: track));
        await tester.pumpWidget(subject('cancel-restore'));
        expect((await _pixel(tester, key)).any((value) => value > 100), isTrue);
        await _waitColor(tester, key, 1, retainImage: true);
        await tester.runAsync(effect.stop);
        await _waitColor(tester, key, 1, retainImage: true);

        _script(r'''
        previewFixture.savedAddTrack = MediaStream.prototype.addTrack;
        MediaStream.prototype.addTrack = function(track) {
          MediaStream.prototype.addTrack = previewFixture.savedAddTrack;
          throw Error('controlled_preview_attach_failure');
        };
      ''');
        // ignore: invalid_use_of_internal_member
        track.setProcessedTrack(image);
        await tester.pumpWidget(subject('attach-error'));
        await tester.pump(const Duration(milliseconds: 20));
        expect(find.byKey(liveVideoPlaceholderKey), findsOneWidget);
        // ignore: invalid_use_of_internal_member
        track.setProcessedTrack(raw);
        await tester.pumpWidget(subject('error-raw-fallback'));
        await _waitColor(tester, key, 1);

        expect(
          (raw as dart_rtc.MediaStreamTrackWeb).jsTrack.readyState,
          'live',
        );
        expect(effect.jsTrack.readyState, 'ended');
        expect(image.jsTrack.readyState, 'live');
        expect(
          _fixture
              .getProperty<web.MediaStreamTrack>('audioTrack'.toJS)
              .readyState,
          'live',
        );
        expect(_fixture.getProperty<JSNumber>('calls'.toJS).toDartInt, 1);
      } finally {
        await tester.pumpWidget(const SizedBox.shrink());
        await tester.pump(const Duration(milliseconds: 30));
        expect(
          (raw as dart_rtc.MediaStreamTrackWeb).jsTrack.readyState,
          'live',
        );
        expect(
          _fixture
              .getProperty<web.MediaStreamTrack>('audioTrack'.toJS)
              .readyState,
          'live',
        );
        await tester.runAsync(track.dispose);
      }
    },
  );

  testWidgets('initial renderer failure retries on the next slot revision', (
    tester,
  ) async {
    final track = (await tester.runAsync(
      livekit.LocalVideoTrack.createCameraTrack,
    ))!;
    final key = GlobalKey();
    Widget subject(int revision) => MaterialApp(
      home: Center(
        child: RepaintBoundary(
          key: key,
          child: SizedBox(
            width: 320,
            height: 180,
            child: TeacherVideoSurfaceView<livekit.LocalVideoTrack>(
              processedTrack: track,
              processedTrackRevision: revision,
              cameraEnabled: true,
              unavailable: false,
              trackBuilder: (context, activeTrack) =>
                  buildLiveKitVideoTrackRenderer(
                    context,
                    activeTrack,
                    mediaRevision: revision,
                  ),
            ),
          ),
        ),
      ),
    );
    _script(r'''
      previewFixture.savedCreateElement = document.createElement;
      document.createElement = function(name, options) {
        if (name.toLowerCase() === 'video') {
          document.createElement = previewFixture.savedCreateElement;
          throw Error('controlled_preview_initialize_failure');
        }
        return previewFixture.savedCreateElement.call(this, name, options);
      };
    ''');
    try {
      await tester.pumpWidget(subject(1));
      await tester.pump();
      expect(find.byKey(liveVideoPlaceholderKey), findsOneWidget);
      await tester.pumpWidget(subject(2));
      await _waitColor(tester, key, 1);
      expect(find.byKey(liveVideoPlaceholderKey), findsNothing);
      expect(tester.takeException(), isNull);
    } finally {
      _script('document.createElement = previewFixture.savedCreateElement');
      await tester.pumpWidget(const SizedBox.shrink());
      await tester.pump(const Duration(milliseconds: 30));
      await tester.runAsync(track.dispose);
    }
  });
}
