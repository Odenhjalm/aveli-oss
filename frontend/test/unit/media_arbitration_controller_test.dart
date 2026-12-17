import 'package:aveli/shared/media/runtime/media_arbitration_controller.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('MediaArbitrationController', () {
    late ProviderContainer container;

    setUp(() {
      container = ProviderContainer();
    });

    tearDown(() {
      container.dispose();
    });

    test('allows ambient playback when no higher-priority claim exists', () {
      final state = container.read(mediaArbitrationControllerProvider);

      expect(state.activeClaim, isNull);
      expect(state.ambientPermission, AmbientPlaybackPermission.allowed);
      expect(state.ambientMayPlay, isTrue);
    });

    test('suspends ambient playback for lesson media claims', () {
      container
          .read(mediaArbitrationControllerProvider.notifier)
          .acquireClaim(
            id: 'lesson-video-1',
            domain: MediaPlaybackDomain.lessonVideo,
            owner: 'lesson',
          );

      final state = container.read(mediaArbitrationControllerProvider);

      expect(state.activeClaim?.domain, MediaPlaybackDomain.lessonVideo);
      expect(state.ambientPermission, AmbientPlaybackPermission.suspended);
      expect(state.ambientIsSuspended, isTrue);
    });

    test(
      'suspends ambient playback for inline course and editor preview claims',
      () {
        final controller = container.read(
          mediaArbitrationControllerProvider.notifier,
        );

        for (final domain in const [
          MediaPlaybackDomain.inlineMedia,
          MediaPlaybackDomain.coursePreviewMedia,
          MediaPlaybackDomain.editorPreviewMedia,
        ]) {
          controller.clearClaims();
          controller.acquireClaim(id: domain.name, domain: domain);

          final state = container.read(mediaArbitrationControllerProvider);
          expect(state.activeClaim?.domain, domain);
          expect(state.ambientPermission, AmbientPlaybackPermission.suspended);
          expect(state.ambientIsSuspended, isTrue);
        }
      },
    );

    test('orders competing claims deterministically by priority', () {
      final controller = container.read(
        mediaArbitrationControllerProvider.notifier,
      );

      controller.acquireClaim(
        id: 'ambient',
        domain: MediaPlaybackDomain.ambientSession,
      );
      controller.acquireClaim(
        id: 'inline',
        domain: MediaPlaybackDomain.inlineMedia,
      );
      controller.acquireClaim(
        id: 'lesson-audio',
        domain: MediaPlaybackDomain.lessonAudio,
      );
      controller.acquireClaim(
        id: 'studio',
        domain: MediaPlaybackDomain.studioEditorAdminBoundary,
      );
      controller.acquireClaim(
        id: 'auth',
        domain: MediaPlaybackDomain.authBoundary,
      );

      final state = container.read(mediaArbitrationControllerProvider);

      expect(state.activeClaim?.id, 'auth');
      expect(state.ambientPermission, AmbientPlaybackPermission.disposed);
    });

    test('uses oldest claim when priority ties', () {
      final controller = container.read(
        mediaArbitrationControllerProvider.notifier,
      );

      controller.acquireClaim(
        id: 'lesson-video',
        domain: MediaPlaybackDomain.lessonVideo,
      );
      controller.acquireClaim(
        id: 'lesson-audio',
        domain: MediaPlaybackDomain.lessonAudio,
      );

      final state = container.read(mediaArbitrationControllerProvider);

      expect(state.activeClaim?.id, 'lesson-video');
      expect(state.ambientPermission, AmbientPlaybackPermission.suspended);
    });

    test('releases claims and restores ambient permission', () {
      final controller = container.read(
        mediaArbitrationControllerProvider.notifier,
      );

      controller.acquireClaim(
        id: 'lesson-audio',
        domain: MediaPlaybackDomain.lessonAudio,
      );
      expect(
        container.read(mediaArbitrationControllerProvider).ambientPermission,
        AmbientPlaybackPermission.suspended,
      );

      controller.releaseClaim('lesson-audio');

      expect(
        container.read(mediaArbitrationControllerProvider).ambientPermission,
        AmbientPlaybackPermission.allowed,
      );
    });
  });
}
