import 'package:aveli/shared/media/runtime/ambient_media_runtime_controller.dart';
import 'package:aveli/shared/media/runtime/ambient_media_shell_host.dart';
import 'package:aveli/shared/media/runtime/media_arbitration_controller.dart';
import 'package:flutter/widgets.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('AmbientMediaRuntimeController', () {
    late ProviderContainer container;

    setUp(() {
      container = ProviderContainer(
        overrides: [
          ambientMediaRuntimeAuthGateProvider.overrideWithValue(true),
        ],
      );
    });

    tearDown(() {
      container.dispose();
    });

    test('is provider-owned and not HomeDashboardPage-owned', () {
      final controller = container.read(
        ambientMediaRuntimeControllerProvider.notifier,
      );

      controller.applyRoutePath('/home');

      final state = container.read(ambientMediaRuntimeStateProvider);
      expect(state.canRender, isTrue);
      expect(state.canPlayAmbient, isTrue);
      expect(state.shouldDispose, isFalse);
    });

    test('suspends ambient playback when arbitration has a higher claim', () {
      container
          .read(ambientMediaRuntimeControllerProvider.notifier)
          .applyRoutePath('/lesson/lesson-1');
      container
          .read(mediaArbitrationControllerProvider.notifier)
          .acquireClaim(
            id: 'lesson-audio',
            domain: MediaPlaybackDomain.lessonAudio,
          );

      final state = container.read(ambientMediaRuntimeStateProvider);

      expect(state.canRender, isTrue);
      expect(state.isSuspended, isTrue);
      expect(state.canPlayAmbient, isFalse);
    });

    test('suppresses rendering on studio routes', () {
      container
          .read(ambientMediaRuntimeControllerProvider.notifier)
          .applyRoutePath('/teacher/editor');

      final state = container.read(ambientMediaRuntimeStateProvider);

      expect(state.isSuppressed, isTrue);
      expect(state.canRender, isFalse);
      expect(state.canPlayAmbient, isFalse);
    });

    test(
      'route suppress and dispose policies win over active media claims',
      () {
        final runtime = container.read(
          ambientMediaRuntimeControllerProvider.notifier,
        );
        final arbitration = container.read(
          mediaArbitrationControllerProvider.notifier,
        );

        runtime.applyRoutePath('/teacher/editor');
        arbitration.acquireClaim(
          id: 'lesson-video',
          domain: MediaPlaybackDomain.lessonVideo,
        );

        var state = container.read(ambientMediaRuntimeStateProvider);
        expect(state.isSuppressed, isTrue);
        expect(state.isSuspended, isFalse);
        expect(state.shouldDispose, isFalse);

        runtime.applyUnknownRoutePolicy();

        state = container.read(ambientMediaRuntimeStateProvider);
        expect(state.shouldDispose, isTrue);
        expect(state.isSuppressed, isFalse);
        expect(state.isSuspended, isFalse);
      },
    );

    test('disposes runtime state for auth loss', () {
      final controller = container.read(
        ambientMediaRuntimeControllerProvider.notifier,
      );

      controller.applyRoutePath('/home');
      final before = container.read(ambientMediaRuntimeStateProvider);
      controller.disposeForAuthLoss();
      final after = container.read(ambientMediaRuntimeStateProvider);

      expect(before.shouldDispose, isFalse);
      expect(after.shouldDispose, isTrue);
      expect(after.authResetEpoch, before.authResetEpoch + 1);
      expect(after.canRender, isFalse);
    });

    test('fails closed when auth gate does not allow runtime', () {
      final closedContainer = ProviderContainer();
      addTearDown(closedContainer.dispose);

      closedContainer
          .read(ambientMediaRuntimeControllerProvider.notifier)
          .applyRoutePath('/home');

      final state = closedContainer.read(ambientMediaRuntimeStateProvider);
      expect(state.authAllowsRuntime, isFalse);
      expect(state.shouldDispose, isTrue);
      expect(state.canRender, isFalse);
    });
  });

  group('AmbientMediaShellHost', () {
    testWidgets('renders only through the supplied shell host contract', (
      tester,
    ) async {
      final container = ProviderContainer(
        overrides: [
          ambientMediaRuntimeAuthGateProvider.overrideWithValue(true),
        ],
      );
      addTearDown(container.dispose);
      container
          .read(ambientMediaRuntimeControllerProvider.notifier)
          .applyRoutePath('/home');

      await tester.pumpWidget(
        UncontrolledProviderScope(
          container: container,
          child: const Directionality(
            textDirection: TextDirection.ltr,
            child: SizedBox(
              width: 240,
              height: 160,
              child: AmbientMediaShellHost(
                ambientBuilder: _ambientBuilder,
                child: Text('route-body'),
              ),
            ),
          ),
        ),
      );

      expect(find.text('ambient-host'), findsOneWidget);
      expect(find.text('route-body'), findsOneWidget);
    });
  });
}

Widget _ambientBuilder(BuildContext context, AmbientMediaRuntimeState state) {
  return const Text('ambient-host');
}
