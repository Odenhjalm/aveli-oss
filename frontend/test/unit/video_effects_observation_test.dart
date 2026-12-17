import 'package:aveli/shared/media/processing/video_effects_observation.dart';
import 'package:aveli/shared/media/processing/video_processing_pipeline.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  const identity = VideoEffectsObservationIdentity(
    inputGeneration: 1,
    processorGeneration: 2,
    configurationGeneration: 3,
    mode: VirtualBackgroundMode.image,
  );
  VideoEffectsObservation event(VideoEffectsObservationKind kind) =>
      VideoEffectsObservation(
        identity: identity,
        kind: kind,
        stage: VideoEffectsObservationStage.output,
        occurredAt: const Duration(milliseconds: 12),
        frameSequence: kind == VideoEffectsObservationKind.frame ? 2 : null,
        maskSequence: kind == VideoEffectsObservationKind.frame ? 1 : null,
      );

  test(
    'input identity belongs to the existing wrapper across output changes',
    () {
      final wrapper = Object();
      final input = videoEffectsObservationInputGeneration(wrapper);
      expect(videoEffectsObservationInputGeneration(wrapper), input);
      expect(
        videoEffectsObservationInputGeneration(Object()),
        greaterThan(input),
      );
      expect(nextVideoEffectsObservationGeneration(), greaterThan(input));
    },
  );

  test('identity equality includes mode and all three generations', () {
    expect(
      identity,
      const VideoEffectsObservationIdentity(
        inputGeneration: 1,
        processorGeneration: 2,
        configurationGeneration: 3,
        mode: VirtualBackgroundMode.image,
      ),
    );
    for (final other in [
      const VideoEffectsObservationIdentity(
        inputGeneration: 9,
        processorGeneration: 2,
        configurationGeneration: 3,
        mode: VirtualBackgroundMode.image,
      ),
      const VideoEffectsObservationIdentity(
        inputGeneration: 1,
        processorGeneration: 9,
        configurationGeneration: 3,
        mode: VirtualBackgroundMode.image,
      ),
      const VideoEffectsObservationIdentity(
        inputGeneration: 1,
        processorGeneration: 2,
        configurationGeneration: 9,
        mode: VirtualBackgroundMode.image,
      ),
      const VideoEffectsObservationIdentity(
        inputGeneration: 1,
        processorGeneration: 2,
        configurationGeneration: 3,
        mode: VirtualBackgroundMode.blur,
      ),
    ]) {
      expect(identity, isNot(other));
    }
  });

  test(
    'first failure is delivered synchronously before cleanup can run',
    () async {
      final bus = VideoEffectsObservationBus();
      final order = <String>[];
      final subscription = bus.events.listen(
        (value) => order.add(value.kind.name),
      );
      bus.add(event(VideoEffectsObservationKind.error));
      order.add('cleanup');
      expect(order, ['error', 'cleanup']);
      await subscription.cancel();
      bus.dispose();
    },
  );

  for (final kind in VideoEffectsObservationKind.values.where(
    (kind) => kind != VideoEffectsObservationKind.frame,
  )) {
    test('$kind invalidates the bounded last frame', () {
      final bus = VideoEffectsObservationBus();
      bus.add(event(VideoEffectsObservationKind.frame));
      expect(bus.lastFrame?.occurredAt, const Duration(milliseconds: 12));
      bus.add(event(kind));
      expect(bus.lastFrame, isNull);
      expect(bus.latest?.kind, kind);
      bus.dispose();
    });
  }

  test('late events after scope disposal cannot restore readiness', () async {
    final bus = VideoEffectsObservationBus();
    final events = <VideoEffectsObservation>[];
    final subscription = bus.events.listen(events.add);
    bus.add(event(VideoEffectsObservationKind.frame));
    bus.dispose();
    bus.add(event(VideoEffectsObservationKind.frame));
    expect(events, hasLength(1));
    expect(bus.latest, isNull);
    expect(bus.lastFrame, isNull);
    bus.dispose();
    await subscription.cancel();
  });

  test('an injected local clock preserves frozen observation timestamps', () {
    var clock = const Duration(seconds: 10);
    final bus = VideoEffectsObservationBus(now: () => clock);
    final frozen = event(VideoEffectsObservationKind.frame);
    bus.add(frozen);
    clock += const Duration(seconds: 20);
    expect(bus.elapsed, const Duration(seconds: 30));
    expect(bus.lastFrame?.occurredAt, const Duration(milliseconds: 12));
    bus.dispose();
  });
}
