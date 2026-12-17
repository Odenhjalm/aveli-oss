import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/shared/media/processing/background_blur_processor.dart';
import 'package:aveli/shared/media/processing/livekit_video_processing_mode_controller.dart';
import 'package:aveli/shared/media/processing/video_processing_pipeline.dart';

final class _FakeTrack {
  _FakeTrack(this.id);

  final String id;
  bool disposed = false;
}

final class _FakeBackgroundBlurDriver
    implements BackgroundBlurTrackDriver<_FakeTrack> {
  bool supported = true;
  bool initializeThrows = false;
  bool processThrows = false;
  bool initialized = false;
  bool disposed = false;
  BackgroundBlurConfiguration? configuration;
  final List<_FakeTrack> processedTracks = [];
  final List<_FakeTrack> disposedTracks = [];

  @override
  bool get isSupported => supported;

  @override
  Future<void> initialize(BackgroundBlurConfiguration configuration) async {
    if (initializeThrows) {
      throw StateError('blur initialize failed');
    }
    this.configuration = configuration;
    initialized = true;
  }

  @override
  Future<_FakeTrack> processTrack(_FakeTrack rawTrack) async {
    if (processThrows) {
      throw StateError('blur process failed');
    }
    final processed = _FakeTrack('blurred-${rawTrack.id}');
    processedTracks.add(processed);
    return processed;
  }

  @override
  Future<void> disposeProcessedTrack(_FakeTrack track) async {
    disposedTracks.add(track);
    track.disposed = true;
  }

  @override
  Future<void> dispose() async {
    disposed = true;
  }
}

void main() {
  group('BackgroundBlurProcessor', () {
    test('initializes driver and returns a blurred processed track', () async {
      final driver = _FakeBackgroundBlurDriver();
      final processor = BackgroundBlurProcessor<_FakeTrack>(
        driver: driver,
        configuration: const BackgroundBlurConfiguration(
          blurRadius: 12,
          maxFramesPerSecond: 20,
        ),
      );
      final rawTrack = _FakeTrack('camera-1');

      await processor.initialize();
      final result = await processor.process(
        VideoProcessingContext<_FakeTrack>(
          trackId: 'local-camera-1',
          deviceId: 'camera-device-1',
          rawTrack: rawTrack,
        ),
      );

      expect(driver.initialized, true);
      expect(
        driver.configuration,
        const BackgroundBlurConfiguration(
          blurRadius: 12,
          maxFramesPerSecond: 20,
        ),
      );
      expect(result.mode, VirtualBackgroundMode.blur);
      expect(result.rawTrack, same(rawTrack));
      expect(result.processedTrack.id, 'blurred-camera-1');
      expect(result.preservesRawTrackIdentity, false);

      await result.disposeProcessedTrack();

      expect(driver.disposedTracks.single, same(result.processedTrack));
      expect(result.processedTrack.disposed, true);
    });

    test('fails closed when driver is unsupported', () async {
      final driver = _FakeBackgroundBlurDriver()..supported = false;
      final processor = BackgroundBlurProcessor<_FakeTrack>(
        configuration: teacherPresenceBackgroundBlurConfiguration,
        driver: driver,
      );

      await expectLater(processor.initialize(), throwsUnsupportedError);
      expect(driver.initialized, false);
    });

    test('does not process before initialization', () async {
      final processor = BackgroundBlurProcessor<_FakeTrack>(
        configuration: teacherPresenceBackgroundBlurConfiguration,
        driver: _FakeBackgroundBlurDriver(),
      );

      await expectLater(
        processor.process(
          VideoProcessingContext<_FakeTrack>(
            trackId: 'local-camera-1',
            deviceId: 'camera-device-1',
            rawTrack: _FakeTrack('camera-1'),
          ),
        ),
        throwsStateError,
      );
    });

    test('disposes driver exactly once', () async {
      final driver = _FakeBackgroundBlurDriver();
      final processor = BackgroundBlurProcessor<_FakeTrack>(
        configuration: teacherPresenceBackgroundBlurConfiguration,
        driver: driver,
      );

      await processor.initialize();
      await processor.dispose();
      await processor.dispose();

      expect(driver.disposed, true);
      await expectLater(processor.initialize(), throwsStateError);
    });
  });
}
