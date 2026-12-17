import 'dart:async';

import 'video_processing_pipeline.dart';

enum VideoEffectsObservationKind { starting, frame, error, ended, invalidated }

enum VideoEffectsObservationStage {
  module,
  assets,
  source,
  processorInit,
  segmentation,
  composite,
  output,
  lifecycle,
}

abstract final class VideoEffectsObservationReasons {
  static const moduleReloadRequired = 'module_reload_required';
  static const moduleLoadFailed = 'module_load_failed';
  static const assetsUnavailable = 'assets_unavailable';
  static const sourceUnavailable = 'source_unavailable';
  static const processorInitFailed = 'processor_init_failed';
  static const imageLoadFailed = 'image_load_failed';
  static const segmentationFailed = 'segmentation_failed';
  static const compositeFailed = 'composite_failed';
  static const outputFailed = 'output_failed';
  static const startTimeout = 'effect_start_timeout';
  static const stalled = 'observation_stalled';
  static const sourceEnded = 'source_ended';
  static const outputEnded = 'output_ended';
  static const cancelled = 'cancelled';
  static const disposed = 'disposed';
  static const configurationChanged = 'configuration_changed';
  static const values = <String>{
    moduleReloadRequired,
    moduleLoadFailed,
    assetsUnavailable,
    sourceUnavailable,
    processorInitFailed,
    imageLoadFailed,
    segmentationFailed,
    compositeFailed,
    outputFailed,
    startTimeout,
    stalled,
    sourceEnded,
    outputEnded,
    cancelled,
    disposed,
    configurationChanged,
  };
}

final Stopwatch _observationClock = Stopwatch()..start();
int _observationGeneration = 0;
final _inputGenerations = Expando<int>('videoEffectsObservationInput');

Duration videoEffectsObservationNow() => _observationClock.elapsed;

int nextVideoEffectsObservationGeneration() => ++_observationGeneration;

int videoEffectsObservationInputGeneration(Object rawTrack) =>
    _inputGenerations[rawTrack] ??= nextVideoEffectsObservationGeneration();

final class VideoEffectsObservationIdentity {
  const VideoEffectsObservationIdentity({
    required this.inputGeneration,
    required this.processorGeneration,
    required this.configurationGeneration,
    required this.mode,
  });

  final int inputGeneration;
  final int processorGeneration;
  final int configurationGeneration;
  final VirtualBackgroundMode mode;

  @override
  bool operator ==(Object other) =>
      other is VideoEffectsObservationIdentity &&
      inputGeneration == other.inputGeneration &&
      processorGeneration == other.processorGeneration &&
      configurationGeneration == other.configurationGeneration &&
      mode == other.mode;

  @override
  int get hashCode => Object.hash(
    inputGeneration,
    processorGeneration,
    configurationGeneration,
    mode,
  );
}

final class VideoEffectsObservation {
  const VideoEffectsObservation({
    required this.identity,
    required this.kind,
    required this.stage,
    required this.occurredAt,
    this.reasonCode,
    this.frameSequence,
    this.maskSequence,
  });

  final VideoEffectsObservationIdentity identity;
  final VideoEffectsObservationKind kind;
  final VideoEffectsObservationStage stage;
  final Duration occurredAt;
  final String? reasonCode;
  final int? frameSequence;
  final int? maskSequence;
}

typedef VideoEffectsObservationSink = void Function(VideoEffectsObservation);

final class VideoEffectsObservationBus {
  VideoEffectsObservationBus({Duration Function()? now})
    : _now = now ?? videoEffectsObservationNow;

  final Duration Function() _now;
  final _events = StreamController<VideoEffectsObservation>.broadcast(
    sync: true,
  );
  VideoEffectsObservation? _latest;
  VideoEffectsObservation? _lastFrame;
  bool _closed = false;

  Duration get elapsed => _now();
  VideoEffectsObservation? get latest => _latest;
  VideoEffectsObservation? get lastFrame => _lastFrame;
  Stream<VideoEffectsObservation> get events => _events.stream;

  void add(VideoEffectsObservation event) {
    if (_closed) return;
    _latest = event;
    if (event.kind == VideoEffectsObservationKind.frame) {
      _lastFrame = event;
    } else if (event.kind == VideoEffectsObservationKind.starting ||
        event.kind == VideoEffectsObservationKind.invalidated ||
        event.kind == VideoEffectsObservationKind.error ||
        event.kind == VideoEffectsObservationKind.ended) {
      _lastFrame = null;
    }
    _events.add(event);
  }

  void dispose() {
    if (_closed) return;
    _closed = true;
    _latest = null;
    _lastFrame = null;
    unawaited(_events.close());
  }
}
