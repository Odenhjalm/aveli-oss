library;

import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/data/models/home_player_library.dart';
import 'package:aveli/features/home/application/home_audio_controller.dart';
import 'package:aveli/features/home/application/home_audio_session_controller.dart';
import 'package:aveli/features/home/data/home_audio_repository.dart';
import 'package:aveli/shared/utils/resolved_media_contract.dart';

import '../helpers/fake_home_audio_engine.dart';

HomeAudioFeedItem _item({
  required String title,
  required String mediaId,
  required String url,
}) {
  return HomeAudioFeedItem(
    sourceType: HomeAudioSourceType.directUpload,
    title: title,
    teacherId: 'teacher-1',
    createdAt: DateTime.utc(2026, 4, 22, 10),
    media: ResolvedMediaData(
      mediaId: mediaId,
      state: 'ready',
      resolvedUrl: url,
    ),
  );
}

class _GatedHomeAudioRepository implements HomeAudioRepository {
  final List<Completer<void>> gates = <Completer<void>>[];
  int fetchCount = 0;

  Future<HomeAudioFeedRead> _read() async {
    fetchCount += 1;
    final gate = Completer<void>();
    gates.add(gate);
    await gate.future;
    return HomeAudioFeedRead(
      payload: HomeAudioFeedPayload(
        items: [
          _item(
            title: 'Spår $fetchCount',
            mediaId: 'media-1',
            url: 'https://cdn.test/audio/signed-$fetchCount.mp3',
          ),
        ],
        homeplayerLogo: const HomePlayerLogoSet(
          closed: HomePlayerLogoAsset(
            assetKey: 'homeplayer_logo_closed',
            resolvedUrl: 'https://cdn.test/logo-closed.png',
          ),
          open: HomePlayerLogoAsset(
            assetKey: 'homeplayer_logo_open',
            resolvedUrl: 'https://cdn.test/logo-open.png',
          ),
        ),
        textBundle: const HomePlayerTextBundle(),
      ),
      statusCode: 200,
      backendRequestId: 'req-$fetchCount',
      backendDurationMs: 1,
      dioRoundTripMs: 1,
      payloadBytes: 1,
      contentLengthBytes: 1,
      transferSizeBytes: 1,
      transferSizeSource: 'test',
    );
  }

  @override
  Future<HomeAudioFeedPayload> fetchHomeAudio({int limit = 30}) async {
    return (await fetchHomeAudioWithMetadata(limit: limit)).payload;
  }

  @override
  Future<HomeAudioFeedRead> fetchHomeAudioWithMetadata({int limit = 30}) {
    return _read();
  }

  void releaseAll() {
    for (final gate in gates) {
      if (!gate.isCompleted) {
        gate.complete();
      }
    }
  }
}

void main() {
  group('Playback errors release the staging guard', () {
    late FakeHomeAudioEngineFactory engineFactory;
    late ProviderContainer container;
    late HomeAudioSessionController controller;

    setUp(() {
      engineFactory = FakeHomeAudioEngineFactory();
      container = ProviderContainer(
        overrides: [
          homeAudioEngineFactoryProvider.overrideWithValue(
            engineFactory.create,
          ),
        ],
      );
      final sub = container.listen(
        homeAudioSessionControllerProvider,
        (previous, next) {},
        fireImmediately: true,
      );
      addTearDown(sub.close);
      addTearDown(container.dispose);
      controller = container.read(homeAudioSessionControllerProvider.notifier);
    });

    HomeAudioSessionState state() =>
        container.read(homeAudioSessionControllerProvider);

    test('A playback error resets playbackWanted', () async {
      await controller.hydrateQueue([
        _item(
          title: 'Gammalt spår',
          mediaId: 'media-1',
          url: 'https://cdn.test/audio/stale.mp3',
        ),
      ]);
      await controller.play();
      expect(state().playbackWanted, isTrue);

      engineFactory.single.emitError('MEDIA_ERR_SRC_NOT_SUPPORTED');

      expect(state().playbackWanted, isFalse);
      expect(state().errorMessage, isNotNull);
      expect(state().isPlaying, isFalse);
      expect(state().isInitializing, isFalse);
    });

    test(
      'After a playback error a new snapshot replaces the queue and manual playback starts the fresh track',
      () async {
        await controller.hydrateQueue([
          _item(
            title: 'Gammalt spår',
            mediaId: 'media-1',
            url: 'https://cdn.test/audio/stale.mp3',
          ),
        ]);
        await controller.play();
        engineFactory.single.emitError('MEDIA_ERR_SRC_NOT_SUPPORTED');

        await controller.hydrateQueue([
          _item(
            title: 'Färskt spår',
            mediaId: 'media-1',
            url: 'https://cdn.test/audio/fresh.mp3',
          ),
        ]);

        final replaced = state();
        expect(replaced.queue, hasLength(1));
        expect(
          replaced.queue.single.resolvedUrl,
          'https://cdn.test/audio/fresh.mp3',
          reason: 'Recovery must replace the queue immediately',
        );
        expect(replaced.stagedQueue, isEmpty);
        expect(replaced.hasStagedSnapshot, isFalse);
        expect(replaced.errorMessage, isNull, reason: 'aktivering rensar felet');
        expect(
          replaced.isPlaying,
          isFalse,
          reason: 'Resuming playback requires a user gesture',
        );
        expect(
          engineFactory.single.loadedUrls.last,
          'https://cdn.test/audio/fresh.mp3',
        );
        final playCallsBeforeTap = engineFactory.single.playCalls;

        await controller.play();

        expect(engineFactory.single.playCalls, playCallsBeforeTap + 1);
        expect(state().playbackWanted, isTrue);
      },
    );

    test(
      'Activation clears stale stagedQueue state',
      () async {
        await controller.hydrateQueue([
          _item(
            title: 'Spår A',
            mediaId: 'media-1',
            url: 'https://cdn.test/audio/a.mp3',
          ),
        ]);
        await controller.play();
        await controller.hydrateQueue([
          _item(
            title: 'Spår B',
            mediaId: 'media-1',
            url: 'https://cdn.test/audio/b.mp3',
          ),
        ]);
        expect(state().hasStagedSnapshot, isTrue);

        engineFactory.single.emitError('MEDIA_ERR_SRC_NOT_SUPPORTED');
        await controller.hydrateQueue([
          _item(
            title: 'Spår C',
            mediaId: 'media-1',
            url: 'https://cdn.test/audio/c.mp3',
          ),
        ]);

        expect(state().queue.single.resolvedUrl, 'https://cdn.test/audio/c.mp3');
        expect(state().stagedQueue, isEmpty);
        expect(state().hasStagedSnapshot, isFalse);
      },
    );

    test('Unchanged content still bypasses rotation', () async {
      final items = [
        _item(
          title: 'Samma spår',
          mediaId: 'media-1',
          url: 'https://cdn.test/audio/same.mp3',
        ),
      ];
      await controller.hydrateQueue(items);
      final sessionKey = state().queue.single.sessionKey;
      await controller.play();
      engineFactory.single.emitError('MEDIA_ERR_SRC_NOT_SUPPORTED');

      await controller.hydrateQueue(items);

      expect(
        state().queue.single.sessionKey,
        sessionKey,
        reason: 'Unchanged content must preserve sessionKey',
      );
      expect(
        state().errorMessage,
        isNotNull,
        reason: 'The error persists until a retry reloads the unchanged URLs',
      );
    });
  });

  group('User input is never lost', () {
    late _GatedHomeAudioRepository repository;
    late ProviderContainer container;

    setUp(() {
      repository = _GatedHomeAudioRepository();
      container = ProviderContainer(
        overrides: [
          homeAudioRepositoryProvider.overrideWithValue(repository),
          homeAudioEngineFactoryProvider.overrideWithValue(
            FakeHomeAudioEngineFactory().create,
          ),
        ],
      );
      addTearDown(container.dispose);
    });

    test(
      'Multiple retry taps during a background refresh schedule exactly one additional run',
      () async {
        final sub = container.listen(
          homeAudioProvider,
          (previous, next) {},
          fireImmediately: true,
        );
        addTearDown(sub.close);
        final notifier = container.read(homeAudioProvider.notifier);
        repository.releaseAll();
        await container.read(homeAudioProvider.future);
        expect(repository.fetchCount, 1);

        final silentRun = notifier.refresh(silent: true);
        await Future<void>.delayed(Duration.zero);
        expect(repository.fetchCount, 2);

        final firstTap = notifier.refresh();
        final secondTap = notifier.refresh();
        await Future<void>.delayed(Duration.zero);
        expect(
          repository.fetchCount,
          2,
          reason: 'Taps wait for the pending run',
        );

        repository.releaseAll();
        await silentRun;
        await Future<void>.delayed(Duration.zero);
        repository.releaseAll();
        await firstTap;
        await secondTap;

        expect(
          repository.fetchCount,
          3,
          reason: 'Repeated taps trigger one additional run after the pending run',
        );
      },
    );

    test('Background requests are still dropped while busy', () async {
      final sub = container.listen(
        homeAudioProvider,
        (previous, next) {},
        fireImmediately: true,
      );
      addTearDown(sub.close);
      final notifier = container.read(homeAudioProvider.notifier);
      repository.releaseAll();
      await container.read(homeAudioProvider.future);
      expect(repository.fetchCount, 1);

      final userRun = notifier.refresh();
      await Future<void>.delayed(Duration.zero);
      expect(repository.fetchCount, 2);

      await notifier.refresh(silent: true);
      expect(repository.fetchCount, 2);

      repository.releaseAll();
      await userRun;
      expect(repository.fetchCount, 2);
    });
  });
}
