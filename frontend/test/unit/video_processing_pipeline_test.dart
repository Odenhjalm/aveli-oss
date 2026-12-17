import 'dart:async';

import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/shared/media/diagnostics/teacher_presence_quality_diagnostics.dart';
import 'package:aveli/shared/media/processing/video_processing_pipeline.dart';

final class _FakeTrack {
  _FakeTrack(this.id);

  final String id;
  bool disposed = false;
}

final class _FakeProcessor implements VideoProcessor<_FakeTrack, _FakeTrack> {
  _FakeProcessor({
    required this.name,
    this.throwOnProcess = false,
    this.createProcessedTrack = false,
  });

  final String name;
  final bool throwOnProcess;
  final bool createProcessedTrack;

  final List<VideoProcessingContext<_FakeTrack>> contexts = [];
  bool initialized = false;
  bool disposed = false;
  int disposedProcessedTracks = 0;
  int failDisposals = 0;
  Completer<void>? disposalBarrier;

  @override
  VirtualBackgroundMode get mode => VirtualBackgroundMode.none;

  @override
  Future<void> initialize() async {
    initialized = true;
  }

  @override
  Future<VideoProcessorResult<_FakeTrack, _FakeTrack>> process(
    VideoProcessingContext<_FakeTrack> context,
  ) async {
    if (!initialized) {
      throw StateError('$name was not initialized');
    }
    if (disposed) {
      throw StateError('$name was disposed');
    }
    if (throwOnProcess) {
      throw StateError('$name failed');
    }
    contexts.add(context);
    final processedTrack = createProcessedTrack
        ? _FakeTrack('${context.rawTrack.id}-processed')
        : context.rawTrack;
    return VideoProcessorResult<_FakeTrack, _FakeTrack>(
      context: context,
      processedTrack: processedTrack,
      mode: mode,
      preservesRawTrackIdentity: identical(processedTrack, context.rawTrack),
      disposeProcessedTrack: createProcessedTrack
          ? (track) async {
              if (disposalBarrier != null) await disposalBarrier!.future;
              if (failDisposals > 0) {
                failDisposals--;
                throw StateError('controlled_release_failure');
              }
              track.disposed = true;
              disposedProcessedTracks += 1;
            }
          : null,
    );
  }

  @override
  Future<void> dispose() async {
    disposed = true;
  }
}

void main() {
  group('VideoProcessingPipeline', () {
    test(
      'failed output release keeps the exact result reachable for retry',
      () async {
        final processor = _FakeProcessor(
          name: 'owned',
          createProcessedTrack: true,
        )..failDisposals = 1;
        final pipeline = VideoProcessingPipeline<_FakeTrack, _FakeTrack>(
          processor: processor,
        );
        final raw = _FakeTrack('raw');
        final result = await pipeline.process(
          VideoProcessingContext(
            trackId: 'slot',
            deviceId: 'camera',
            rawTrack: raw,
          ),
        );
        await expectLater(pipeline.clearProcessedTrack(), throwsStateError);
        expect(pipeline.currentResult, same(result));
        expect(result.processedTrack.disposed, isFalse);
        expect(raw.disposed, isFalse);
        await pipeline.clearProcessedTrack();
        expect(pipeline.currentResult, isNull);
        expect(processor.disposedProcessedTracks, 1);
        await pipeline.dispose();
        expect(processor.disposedProcessedTracks, 1);
        expect(raw.disposed, isFalse);
      },
    );

    test(
      'concurrent result release shares one actual cleanup and retries its failure',
      () async {
        final processor =
            _FakeProcessor(name: 'owned', createProcessedTrack: true)
              ..failDisposals = 1
              ..disposalBarrier = Completer<void>();
        final pipeline = VideoProcessingPipeline<_FakeTrack, _FakeTrack>(
          processor: processor,
        );
        final result = await pipeline.process(
          VideoProcessingContext(
            trackId: 'slot',
            deviceId: 'camera',
            rawTrack: _FakeTrack('raw'),
          ),
        );
        final first = expectLater(
          result.disposeProcessedTrack(),
          throwsStateError,
        );
        final second = expectLater(
          result.disposeProcessedTrack(),
          throwsStateError,
        );
        processor.disposalBarrier!.complete();
        await Future.wait([first, second]);
        expect(processor.disposedProcessedTracks, 0);
        expect(result.processedTrack.disposed, isFalse);
        await pipeline.clearProcessedTrack();
        expect(processor.disposedProcessedTracks, 1);
        await pipeline.dispose();
      },
    );

    test('creates a default no-op processor pipeline', () async {
      final pipeline = VideoProcessingPipeline.none<_FakeTrack>();
      final rawTrack = _FakeTrack('camera-track-1');

      final result = await pipeline.process(
        VideoProcessingContext<_FakeTrack>(
          trackId: 'local-camera-1',
          deviceId: 'camera-1',
          rawTrack: rawTrack,
        ),
      );

      expect(pipeline.activeProcessorCount, 1);
      expect(pipeline.activeMode, VirtualBackgroundMode.none);
      expect(result.rawTrack, same(rawTrack));
      expect(result.processedTrack, same(rawTrack));
      expect(result.preservesRawTrackIdentity, true);

      await pipeline.dispose();
    });

    test('initializes processor before processing', () async {
      final processor = _FakeProcessor(name: 'processor-1');
      final pipeline = VideoProcessingPipeline<_FakeTrack, _FakeTrack>(
        processor: processor,
      );

      await pipeline.process(
        VideoProcessingContext<_FakeTrack>(
          trackId: 'local-camera-1',
          deviceId: 'camera-1',
          rawTrack: _FakeTrack('camera-track-1'),
        ),
      );

      expect(processor.initialized, true);
      expect(processor.contexts.single.trackId, 'local-camera-1');

      await pipeline.dispose();
    });

    test('emits scoped diagnostics for processor init and process', () async {
      final diagnostics = <TeacherPresenceQualityDiagnostic>[];
      final processor = _FakeProcessor(name: 'processor-1');
      final pipeline = VideoProcessingPipeline<_FakeTrack, _FakeTrack>(
        processor: processor,
        diagnosticsSink: diagnostics.add,
      );

      final result = await pipeline.process(
        VideoProcessingContext<_FakeTrack>(
          trackId: 'local-camera-1',
          deviceId: 'camera-1',
          rawTrack: _FakeTrack('camera-track-1'),
        ),
      );

      expect(result.processedTrack.id, 'camera-track-1');
      expect(
        diagnostics.map((event) => event.eventName),
        containsAllInOrder([
          'teacher_presence_processor_initialized',
          'teacher_presence_processor_process_completed',
        ]),
      );
      expect(
        diagnostics.last.toData(),
        containsPair('boundary', 'processor_execution'),
      );
      expect(diagnostics.last.toData(), containsPair('result_mode', 'none'));

      await pipeline.dispose();
    });

    test('replaces processor and keeps exactly one active processor', () async {
      final first = _FakeProcessor(
        name: 'processor-1',
        createProcessedTrack: true,
      );
      final second = _FakeProcessor(name: 'processor-2');
      final pipeline = VideoProcessingPipeline<_FakeTrack, _FakeTrack>(
        processor: first,
      );

      await pipeline.process(
        VideoProcessingContext<_FakeTrack>(
          trackId: 'local-camera-1',
          deviceId: 'camera-1',
          rawTrack: _FakeTrack('camera-track-1'),
        ),
      );

      await pipeline.replaceProcessor(second);

      expect(first.disposedProcessedTracks, 1);
      expect(first.disposed, true);
      expect(second.initialized, true);
      expect(pipeline.activeProcessorCount, 1);

      final result = await pipeline.process(
        VideoProcessingContext<_FakeTrack>(
          trackId: 'local-camera-2',
          deviceId: 'camera-2',
          rawTrack: _FakeTrack('camera-track-2'),
        ),
      );

      expect(result.processedTrack.id, 'camera-track-2');
      expect(second.contexts.single.trackId, 'local-camera-2');

      await pipeline.dispose();
    });

    test('disposes current processed result and active processor', () async {
      final processor = _FakeProcessor(
        name: 'processor-1',
        createProcessedTrack: true,
      );
      final pipeline = VideoProcessingPipeline<_FakeTrack, _FakeTrack>(
        processor: processor,
      );

      final result = await pipeline.process(
        VideoProcessingContext<_FakeTrack>(
          trackId: 'local-camera-1',
          deviceId: 'camera-1',
          rawTrack: _FakeTrack('camera-track-1'),
        ),
      );

      await pipeline.dispose();

      expect(result.processedTrack.disposed, true);
      expect(processor.disposedProcessedTracks, 1);
      expect(processor.disposed, true);
      expect(pipeline.isDisposed, true);
    });

    test(
      'can recover after a processor failure by replacing processor',
      () async {
        final failing = _FakeProcessor(name: 'failing', throwOnProcess: true);
        final pipeline = VideoProcessingPipeline<_FakeTrack, _FakeTrack>(
          processor: failing,
        );

        await expectLater(
          pipeline.process(
            VideoProcessingContext<_FakeTrack>(
              trackId: 'local-camera-1',
              deviceId: 'camera-1',
              rawTrack: _FakeTrack('camera-track-1'),
            ),
          ),
          throwsStateError,
        );

        expect(pipeline.currentResult, isNull);

        final none = NoneProcessor<_FakeTrack>();
        await pipeline.replaceProcessor(none);
        final rawTrack = _FakeTrack('camera-track-2');
        final result = await pipeline.process(
          VideoProcessingContext<_FakeTrack>(
            trackId: 'local-camera-2',
            deviceId: 'camera-2',
            rawTrack: rawTrack,
          ),
        );

        expect(result.processedTrack, same(rawTrack));
        expect(result.preservesRawTrackIdentity, true);
        expect(pipeline.activeProcessorCount, 1);

        await pipeline.dispose();
      },
    );
  });
}
