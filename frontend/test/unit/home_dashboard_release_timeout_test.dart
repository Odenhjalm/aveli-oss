import 'package:fake_async/fake_async.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/bootstrap/boot_log.dart';
import 'package:aveli/features/home/application/home_player_startup_metrics.dart';

void main() {
  HomeDashboardReleaseObservation observation({
    bool hasCurrentEntry = false,
    bool hasAudioRequestError = false,
    bool hasAudioSnapshot = false,
    bool audioSnapshotHasReadyItems = false,
  }) {
    return HomeDashboardReleaseObservation(
      hasCurrentEntry: hasCurrentEntry,
      currentEntryMediaId: hasCurrentEntry ? 'media-1' : null,
      readyQueueCount: hasCurrentEntry ? 1 : 0,
      hasAudioRequestError: hasAudioRequestError,
      hasAudioSnapshot: hasAudioSnapshot,
      audioSnapshotHasReadyItems: audioSnapshotHasReadyItems,
    );
  }

  group('S13 · the late emission of boot.first_player_visible', () {
    setUp(BootLog.resetForTesting);

    Map<String, Object?> lastFirstPlayerVisible() {
      final events = BootLog.eventsSnapshot()
          .where((e) => e['event_name'] == 'boot.first_player_visible')
          .toList();
      expect(events, isNotEmpty, reason: 'the event must be emitted at all');
      return (events.last['data']! as Map).cast<String, Object?>();
    }

    test(
      'the failsafe no longer censors it — the event fires late, marked late, '
      'with its own elapsed time from home mount',
      () {
        FakeAsync().run((async) {
          final container = ProviderContainer();
          addTearDown(container.dispose);
          final notifier = container.read(
            homePlayerStartupMetricsProvider.notifier,
          );

          notifier.startHomeDashboardMount(
            mountedAt: DateTime.now().subtract(const Duration(seconds: 52)),
          );
          async.elapse(
            kDashboardReleaseTimeout + const Duration(milliseconds: 1),
          );
          expect(
            container.read(homePlayerStartupMetricsProvider).dashboardReleaseReason,
            'timeout',
            reason: 'precondition: the failsafe got there first',
          );
          expect(
            BootLog.eventsSnapshot()
                .where((e) => e['event_name'] == 'boot.first_player_visible'),
            isEmpty,
            reason: 'nothing visible yet — nothing to record yet',
          );

          notifier.requestDashboardReleaseReevaluation(
            observation(hasCurrentEntry: true),
          );

          final data = lastFirstPlayerVisible();
          expect(data['late'], isTrue);
          expect(data['released_before_visible_reason'], 'timeout');
          final elapsed =
              data['home_dashboard_to_first_player_visible_ms']! as int;
          expect(elapsed, greaterThanOrEqualTo(52000));

          final state = container.read(homePlayerStartupMetricsProvider);
          expect(state.isPlayerVisible, isTrue);
          expect(
            state.dashboardReleaseReason,
            'timeout',
            reason: 'the late emission must not rewrite the release reason',
          );
          expect(
            BootLog.eventsSnapshot()
                .where((e) => e['event_name'] == 'boot.dashboard_release')
                .length,
            1,
            reason: 'invariants 11 and 12: exactly one release, ever',
          );
        });
      },
    );

    test('the normal path is unchanged and is NOT marked late', () {
      FakeAsync().run((async) {
        final container = ProviderContainer();
        addTearDown(container.dispose);
        final notifier = container.read(
          homePlayerStartupMetricsProvider.notifier,
        );

        notifier.startHomeDashboardMount(mountedAt: DateTime.now());
        async.elapse(const Duration(seconds: 3));
        notifier.requestDashboardReleaseReevaluation(
          observation(hasCurrentEntry: true),
        );

        final data = lastFirstPlayerVisible();
        expect(data['late'], isFalse);
        expect(data.containsKey('released_before_visible_reason'), isFalse);
        final state = container.read(homePlayerStartupMetricsProvider);
        expect(state.dashboardReleaseReason, 'first_player_visible');
      });
    });

    test('a second visibility observation does not emit twice', () {
      FakeAsync().run((async) {
        final container = ProviderContainer();
        addTearDown(container.dispose);
        final notifier = container.read(
          homePlayerStartupMetricsProvider.notifier,
        );

        notifier.startHomeDashboardMount(mountedAt: DateTime.now());
        async.elapse(kDashboardReleaseTimeout + const Duration(seconds: 1));
        notifier.requestDashboardReleaseReevaluation(
          observation(hasCurrentEntry: true),
        );
        notifier.requestDashboardReleaseReevaluation(
          observation(hasCurrentEntry: true),
        );

        expect(
          BootLog.eventsSnapshot()
              .where((e) => e['event_name'] == 'boot.first_player_visible')
              .length,
          1,
        );
      });
    });
  });

  test('the failsafe sits well above the measured normal path', () {
    expect(kDashboardReleaseTimeout.inMilliseconds, greaterThan(5122));
  });

  test('timeout is an accepted terminal release reason', () {
    FakeAsync().run((async) {
      final container = ProviderContainer();
      addTearDown(container.dispose);
      final notifier = container.read(homePlayerStartupMetricsProvider.notifier);

      notifier.startHomeDashboardMount(mountedAt: DateTime.now());
      async.elapse(kDashboardReleaseTimeout + const Duration(milliseconds: 1));

      final state = container.read(homePlayerStartupMetricsProvider);
      expect(state.shouldRenderDashboardPayloads, isTrue);
      expect(state.dashboardReleaseReason, 'timeout');
    });
  });

  test('the dashboard is still gated before the timeout elapses', () {
    FakeAsync().run((async) {
      final container = ProviderContainer();
      addTearDown(container.dispose);
      final notifier = container.read(homePlayerStartupMetricsProvider.notifier);

      notifier.startHomeDashboardMount(mountedAt: DateTime.now());
      async.elapse(kDashboardReleaseTimeout - const Duration(milliseconds: 1));

      final state = container.read(homePlayerStartupMetricsProvider);
      expect(
        state.shouldRenderDashboardPayloads,
        isFalse,
        reason: 'the gate must still hold right up to the threshold',
      );
      expect(state.dashboardReleaseReason, isNull);
    });
  });

  test('a normal release still wins and the timeout never fires', () {
    FakeAsync().run((async) {
      final container = ProviderContainer();
      addTearDown(container.dispose);
      final notifier = container.read(homePlayerStartupMetricsProvider.notifier);

      notifier.startHomeDashboardMount(mountedAt: DateTime.now());
      async.elapse(const Duration(seconds: 4));
      notifier.requestDashboardReleaseReevaluation(
        observation(hasCurrentEntry: true),
      );

      var state = container.read(homePlayerStartupMetricsProvider);
      expect(state.dashboardReleaseReason, 'first_player_visible');

      async.elapse(kDashboardReleaseTimeout * 2);
      state = container.read(homePlayerStartupMetricsProvider);
      expect(
        state.dashboardReleaseReason,
        'first_player_visible',
        reason: 'the timeout must not clobber an earlier terminal release',
      );
    });
  });

  test('the existing terminal reasons are unchanged', () {
    for (final entry in <String, HomeDashboardReleaseObservation>{
      'audio_error': observation(hasAudioRequestError: true),
      'audio_no_ready_items': observation(hasAudioSnapshot: true),
    }.entries) {
      FakeAsync().run((async) {
        final container = ProviderContainer();
        addTearDown(container.dispose);
        final notifier = container.read(
          homePlayerStartupMetricsProvider.notifier,
        );

        notifier.startHomeDashboardMount(mountedAt: DateTime.now());
        async.elapse(const Duration(seconds: 1));
        notifier.requestDashboardReleaseReevaluation(entry.value);

        expect(
          container.read(homePlayerStartupMetricsProvider).dashboardReleaseReason,
          entry.key,
        );
      });
    }
  });
}
