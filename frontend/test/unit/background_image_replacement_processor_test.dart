import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/shared/media/processing/background_image_replacement_processor.dart';
import 'package:aveli/shared/media/processing/livekit_video_processing_mode_controller.dart';
import 'package:aveli/shared/media/processing/video_processing_pipeline.dart';

final class _FakeTrack {
  _FakeTrack(this.id);

  final String id;
  bool disposed = false;
}

final class _FakeBackgroundImageReplacementDriver
    implements BackgroundImageReplacementTrackDriver<_FakeTrack> {
  bool supported = true;
  bool initializeThrows = false;
  bool processThrows = false;
  bool initialized = false;
  bool disposed = false;
  BackgroundImageReplacementConfiguration? configuration;
  final List<_FakeTrack> processedTracks = [];
  final List<_FakeTrack> disposedTracks = [];

  @override
  bool get isSupported => supported;

  @override
  Future<void> initialize(
    BackgroundImageReplacementConfiguration configuration,
  ) async {
    if (initializeThrows) {
      throw StateError('image replacement initialize failed');
    }
    this.configuration = configuration;
    initialized = true;
  }

  @override
  Future<_FakeTrack> processTrack(_FakeTrack rawTrack) async {
    if (processThrows) {
      throw StateError('image replacement process failed');
    }
    final processed = _FakeTrack('image-replaced-${rawTrack.id}');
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
  group('BackgroundImageReplacementProcessor', () {
    test('initializes driver and returns an image-replaced track', () async {
      final driver = _FakeBackgroundImageReplacementDriver();
      const asset = BackgroundImageAsset(
        id: 'studio-blue',
        imageUrl: 'https://cdn.aveli.test/backgrounds/studio-blue.jpg',
      );
      final processor = BackgroundImageReplacementProcessor<_FakeTrack>(
        driver: driver,
        configuration: const BackgroundImageReplacementConfiguration(
          asset: asset,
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
        const BackgroundImageReplacementConfiguration(
          asset: asset,
          maxFramesPerSecond: 20,
        ),
      );
      expect(result.mode, VirtualBackgroundMode.image);
      expect(result.rawTrack, same(rawTrack));
      expect(result.processedTrack.id, 'image-replaced-camera-1');
      expect(result.preservesRawTrackIdentity, false);

      await result.disposeProcessedTrack();

      expect(driver.disposedTracks.single, same(result.processedTrack));
      expect(result.processedTrack.disposed, true);
    });

    test('fails closed when driver is unsupported', () async {
      final driver = _FakeBackgroundImageReplacementDriver()..supported = false;
      final processor = BackgroundImageReplacementProcessor<_FakeTrack>(
        driver: driver,
        configuration: const BackgroundImageReplacementConfiguration(
          maxFramesPerSecond: teacherPresenceMaxFramesPerSecond,
          asset: BackgroundImageAsset(
            id: 'studio-blue',
            imageUrl: 'https://cdn.aveli.test/backgrounds/studio-blue.jpg',
          ),
        ),
      );

      await expectLater(processor.initialize(), throwsUnsupportedError);
      expect(driver.initialized, false);
    });

    test('fails closed when image URL is empty', () async {
      final driver = _FakeBackgroundImageReplacementDriver();
      final processor = BackgroundImageReplacementProcessor<_FakeTrack>(
        driver: driver,
        configuration: const BackgroundImageReplacementConfiguration(
          maxFramesPerSecond: teacherPresenceMaxFramesPerSecond,
          asset: BackgroundImageAsset(id: 'empty', imageUrl: ' '),
        ),
      );

      await expectLater(processor.initialize(), throwsArgumentError);
      expect(driver.initialized, false);
    });

    test('does not process before initialization', () async {
      final processor = BackgroundImageReplacementProcessor<_FakeTrack>(
        driver: _FakeBackgroundImageReplacementDriver(),
        configuration: const BackgroundImageReplacementConfiguration(
          maxFramesPerSecond: teacherPresenceMaxFramesPerSecond,
          asset: BackgroundImageAsset(
            id: 'studio-blue',
            imageUrl: 'https://cdn.aveli.test/backgrounds/studio-blue.jpg',
          ),
        ),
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

    test('propagates processing failure from driver', () async {
      final driver = _FakeBackgroundImageReplacementDriver()
        ..processThrows = true;
      final processor = BackgroundImageReplacementProcessor<_FakeTrack>(
        driver: driver,
        configuration: const BackgroundImageReplacementConfiguration(
          maxFramesPerSecond: teacherPresenceMaxFramesPerSecond,
          asset: BackgroundImageAsset(
            id: 'studio-blue',
            imageUrl: 'https://cdn.aveli.test/backgrounds/studio-blue.jpg',
          ),
        ),
      );

      await processor.initialize();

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
      final driver = _FakeBackgroundImageReplacementDriver();
      final processor = BackgroundImageReplacementProcessor<_FakeTrack>(
        driver: driver,
        configuration: const BackgroundImageReplacementConfiguration(
          maxFramesPerSecond: teacherPresenceMaxFramesPerSecond,
          asset: BackgroundImageAsset(
            id: 'studio-blue',
            imageUrl: 'https://cdn.aveli.test/backgrounds/studio-blue.jpg',
          ),
        ),
      );

      await processor.initialize();
      await processor.dispose();
      await processor.dispose();

      expect(driver.disposed, true);
      await expectLater(processor.initialize(), throwsStateError);
    });
  });
}
