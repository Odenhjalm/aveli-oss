import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/core/auth/token_storage.dart';
import 'package:aveli/api/api_client.dart';
import 'package:aveli/core/bootstrap/boot_log.dart';
import 'package:aveli/features/home/application/home_audio_controller.dart';
import 'package:aveli/features/home/application/home_audio_session_controller.dart';
import 'package:aveli/features/home/application/home_player_startup_metrics.dart';
import 'package:aveli/features/home/data/home_audio_repository.dart';

HomeAudioFeedPayload _payload(List<Map<String, Object?>> items) {
  return HomeAudioFeedPayload.fromJson({
    'items': items,
    'homeplayer_logo': const {
      'closed': {
        'asset_key': 'homeplayer_logo_closed',
        'resolved_url': 'https://cdn.test/logo-closed.png',
      },
      'open': {
        'asset_key': 'homeplayer_logo_open',
        'resolved_url': 'https://cdn.test/logo-open.png',
      },
    },
    'text_bundle': const <String, Object?>{},
  });
}

Map<String, Object?> _item(String mediaId, {String? title}) {
  return {
    'source_type': 'direct_upload',
    'title': title ?? 'Track $mediaId',
    'lesson_title': null,
    'course_id': null,
    'course_title': null,
    'course_slug': null,
    'teacher_id': 'teacher-1',
    'teacher_name': 'Aveli Teacher',
    'created_at': '2026-04-22T10:00:00Z',
    'media': {
      'media_id': mediaId,
      'state': 'ready',
      'resolved_url': 'https://cdn.test/audio/$mediaId.mp3',
    },
  };
}

class _RecordingHomeAudioRepository extends HomeAudioRepository {
  _RecordingHomeAudioRepository(this.byLimit)
    : super(
        ApiClient(
          baseUrl: 'https://api.test',
          tokenStorage: const TokenStorage(),
        ),
      );

  final Map<int, HomeAudioFeedPayload> byLimit;
  final List<int> requestedLimits = <int>[];

  @override
  Future<HomeAudioFeedRead> fetchHomeAudioWithMetadata({int limit = 30}) async {
    requestedLimits.add(limit);
    final payload = byLimit[limit];
    if (payload == null) {
      throw StateError('no canned payload for limit=$limit');
    }
    return HomeAudioFeedRead(
      payload: payload,
      statusCode: 200,
      backendRequestId: 'req-test',
      backendDurationMs: 100,
      dioRoundTripMs: 1,
      payloadBytes: 1,
      contentLengthBytes: 1,
      transferSizeBytes: 1,
      transferSizeSource: 'test',
    );
  }
}

void main() {
  setUp(BootLog.resetForTesting);

  group('appendQueueTail invariants', () {
    late ProviderContainer container;
    late HomeAudioSessionController session;

    setUp(() {
      container = ProviderContainer();
      session = container.read(homeAudioSessionControllerProvider.notifier);
    });
    tearDown(() => container.dispose());

    void seedQueue(List<String> mediaIds) {
      session.appendQueueTail(
        _payload([for (final id in mediaIds) _item(id)]).items,
      );
    }

    test(
      'existing entries stay byte-identical and currentIndex is untouched',
      () async {
        seedQueue(['a', 'b', 'c']);
        final before = container.read(homeAudioSessionControllerProvider);
        final beforeEntries = before.queue;
        final beforeIndex = before.currentIndex;

        final appended = session.appendQueueTail(
          _payload([_item('c'), _item('d'), _item('e')]).items,
        );

        final after = container.read(homeAudioSessionControllerProvider);
        expect(appended, 2);
        expect(after.queue.length, 5);
        for (var i = 0; i < beforeEntries.length; i += 1) {
          expect(
            identical(after.queue[i], beforeEntries[i]),
            isTrue,
            reason:
                'entry $i must be the same object — same sessionKey, '
                'no _materializeQueue seed bump',
          );
        }
        expect(after.currentIndex, beforeIndex);
      },
    );

    test('dedupe on mediaId, received order, continued indexes — prefix need '
        'not match', () async {
      seedQueue(['a', 'b', 'c']);

      session.appendQueueTail(
        _payload([_item('x'), _item('b'), _item('y'), _item('a')]).items,
      );

      final queue = container.read(homeAudioSessionControllerProvider).queue;
      expect(queue.map((e) => e.mediaId).toList(), ['a', 'b', 'c', 'x', 'y']);
      expect(queue.map((e) => e.index).toList(), [0, 1, 2, 3, 4]);
      expect(queue[3].sessionKey, endsWith('-3'));
      expect(queue[4].sessionKey, endsWith('-4'));
      expect(
        queue[3].sessionKey.split('-').elementAt(2),
        queue[0].sessionKey.split('-').elementAt(2),
        reason: 'same _sessionSeed as the existing entries',
      );
    });

    test('appending to an empty queue works and disturbs nothing', () {
      final appended = session.appendQueueTail(
        _payload([_item('a'), _item('b')]).items,
      );
      final state = container.read(homeAudioSessionControllerProvider);
      expect(appended, 2);
      expect(state.queue.map((e) => e.mediaId).toList(), ['a', 'b']);
      expect(state.currentIndex, isNull);
    });

    test('a full duplicate fetch appends nothing', () async {
      seedQueue(['a', 'b']);
      final before = container.read(homeAudioSessionControllerProvider).queue;
      final appended = session.appendQueueTail(
        _payload([_item('a'), _item('b')]).items,
      );
      expect(appended, 0);
      expect(
        identical(
          container.read(homeAudioSessionControllerProvider).queue,
          before,
        ),
        isTrue,
        reason: 'zero appends must not even replace the list instance',
      );
    });
  });

  group('boot limit and top-up trigger', () {
    test('cold boot fetches 12; release tops up to 30 append-only; a second '
        'release signal does not double-fetch', () async {
      final repo = _RecordingHomeAudioRepository({
        kHomeAudioBootQueueLimit: _payload([
          for (var i = 0; i < 12; i++) _item('boot-$i'),
        ]),
        kHomeAudioFullQueueLimit: _payload([
          for (var i = 0; i < 30; i++) _item('boot-$i'),
        ]),
      });
      final container = ProviderContainer(
        overrides: [homeAudioRepositoryProvider.overrideWithValue(repo)],
      );
      addTearDown(container.dispose);
      container.listen(homeAudioProvider, (_, _) {});

      final snapshot = await container.read(homeAudioProvider.future);
      expect(
        repo.requestedLimits,
        [kHomeAudioBootQueueLimit],
        reason: 'empty session queue == boot path == limit 12',
      );
      expect(snapshot.items.length, 12);

      container
          .read(homeAudioSessionControllerProvider.notifier)
          .appendQueueTail(snapshot.items);
      final bootQueue = container
          .read(homeAudioSessionControllerProvider)
          .queue;
      expect(bootQueue.length, 12);
      final firstEntry = bootQueue.first;

      final metrics = container.read(homePlayerStartupMetricsProvider.notifier);
      metrics.startHomeDashboardMount(canEnterApp: true);
      metrics.requestDashboardReleaseReevaluation(
        const HomeDashboardReleaseObservation(
          hasCurrentEntry: true,
          currentEntryMediaId: 'boot-0',
          readyQueueCount: 12,
          hasAudioRequestError: false,
          hasAudioSnapshot: true,
          audioSnapshotHasReadyItems: true,
        ),
      );
      await Future<void>.delayed(const Duration(milliseconds: 50));

      expect(repo.requestedLimits, [
        kHomeAudioBootQueueLimit,
        kHomeAudioFullQueueLimit,
      ], reason: 'exactly one top-up fetch, at full length');
      final topped = container.read(homeAudioSessionControllerProvider).queue;
      expect(topped.length, 30);
      expect(
        identical(topped.first, firstEntry),
        isTrue,
        reason: 'the first (playing) entry survives the top-up untouched',
      );

      metrics.startHomeDashboardMount(canEnterApp: true);
      metrics.requestDashboardReleaseReevaluation(
        const HomeDashboardReleaseObservation(
          hasCurrentEntry: true,
          currentEntryMediaId: 'boot-0',
          readyQueueCount: 30,
          hasAudioRequestError: false,
          hasAudioSnapshot: true,
          audioSnapshotHasReadyItems: true,
        ),
      );
      await Future<void>.delayed(const Duration(milliseconds: 50));
      expect(
        repo.requestedLimits.length,
        2,
        reason: 'top-up is once per controller and no-op at full length',
      );
    });

    test('a non-empty session queue makes the next build fetch full length '
        '(in-app re-entry is not a boot)', () async {
      final repo = _RecordingHomeAudioRepository({
        kHomeAudioFullQueueLimit: _payload([
          for (var i = 0; i < 30; i++) _item('t-$i'),
        ]),
      });
      final container = ProviderContainer(
        overrides: [homeAudioRepositoryProvider.overrideWithValue(repo)],
      );
      addTearDown(container.dispose);

      container
          .read(homeAudioSessionControllerProvider.notifier)
          .appendQueueTail(_payload([_item('old-a')]).items);

      container.listen(homeAudioProvider, (_, _) {});
      await container.read(homeAudioProvider.future);
      expect(
        repo.requestedLimits,
        [kHomeAudioFullQueueLimit],
        reason:
            're-entry over a live queue must fetch 30, never 12 — a '
            '12-item hydrate against a 30-queue is the rotation trap',
      );
    });

    test('a short boot queue (pool exhausted) does NOT top up', () async {
      final repo = _RecordingHomeAudioRepository({
        kHomeAudioBootQueueLimit: _payload([
          for (var i = 0; i < 3; i++) _item('small-$i'),
        ]),
      });
      final container = ProviderContainer(
        overrides: [homeAudioRepositoryProvider.overrideWithValue(repo)],
      );
      addTearDown(container.dispose);
      container.listen(homeAudioProvider, (_, _) {});

      final snapshot = await container.read(homeAudioProvider.future);
      container
          .read(homeAudioSessionControllerProvider.notifier)
          .appendQueueTail(snapshot.items);

      final metrics = container.read(homePlayerStartupMetricsProvider.notifier);
      metrics.startHomeDashboardMount(canEnterApp: true);
      metrics.requestDashboardReleaseReevaluation(
        const HomeDashboardReleaseObservation(
          hasCurrentEntry: true,
          currentEntryMediaId: 'small-0',
          readyQueueCount: 3,
          hasAudioRequestError: false,
          hasAudioSnapshot: true,
          audioSnapshotHasReadyItems: true,
        ),
      );
      await Future<void>.delayed(const Duration(milliseconds: 50));

      expect(repo.requestedLimits, [
        kHomeAudioBootQueueLimit,
      ], reason: 'no top-up fetch for a short queue');
    });

    test('a failed top-up is logged and dropped — fail-open', () async {
      final repo = _RecordingHomeAudioRepository({
        kHomeAudioBootQueueLimit: _payload([
          for (var i = 0; i < 12; i++) _item('b-$i'),
        ]),
      });
      final container = ProviderContainer(
        overrides: [homeAudioRepositoryProvider.overrideWithValue(repo)],
      );
      addTearDown(container.dispose);
      container.listen(homeAudioProvider, (_, _) {});

      final snapshot = await container.read(homeAudioProvider.future);
      container
          .read(homeAudioSessionControllerProvider.notifier)
          .appendQueueTail(snapshot.items);

      final metrics = container.read(homePlayerStartupMetricsProvider.notifier);
      metrics.startHomeDashboardMount(canEnterApp: true);
      metrics.requestDashboardReleaseReevaluation(
        const HomeDashboardReleaseObservation(
          hasCurrentEntry: true,
          currentEntryMediaId: 'b-0',
          readyQueueCount: 12,
          hasAudioRequestError: false,
          hasAudioSnapshot: true,
          audioSnapshotHasReadyItems: true,
        ),
      );
      await Future<void>.delayed(const Duration(milliseconds: 50));

      expect(
        container.read(homeAudioSessionControllerProvider).queue.length,
        12,
      );
      expect(container.read(homeAudioProvider).hasValue, isTrue);
      final events = BootLog.eventsSnapshot()
          .where((e) => e['event_name'] == 'boot.home_audio.queue_top_up')
          .toList();
      expect(events, isNotEmpty);
      expect((events.last['data']! as Map)['status'], 'failed');
    });
  });
}
