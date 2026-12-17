import 'package:aveli/features/home/application/home_audio_controller.dart';
import 'package:aveli/features/home/application/home_audio_session_controller.dart';
import 'package:aveli/features/home/data/home_audio_repository.dart';
import 'package:aveli/features/home/presentation/widgets/home_audio_section.dart';
import 'package:aveli/shared/utils/resolved_media_contract.dart';
import 'package:flutter/material.dart';
import 'package:flutter/scheduler.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

import '../helpers/fake_home_audio_engine.dart';

class _CachedFeed extends HomeAudioController {
  @override
  HomeAudioState build() {
    const logo = HomePlayerLogoAsset(
      assetKey: 'logo',
      resolvedUrl: 'https://media.test/logo.png',
    );
    return HomeAudioState.fromPayload(
      HomeAudioFeedPayload(
        homeplayerLogo: const HomePlayerLogoSet(closed: logo, open: logo),
        items: [
          HomeAudioFeedItem(
            sourceType: HomeAudioSourceType.directUpload,
            title: 'Kvällsmeditation',
            teacherId: 'teacher',
            createdAt: DateTime.utc(2026),
            media: const ResolvedMediaData(
              mediaId: 'track',
              state: 'ready',
              resolvedUrl: 'https://media.test/track.mp3',
            ),
          ),
        ],
      ),
    );
  }
}

void main() {
  testWidgets('a cached Home audio feed hydrates the queue after build', (
    tester,
  ) async {
    final engines = FakeHomeAudioEngineFactory();
    final container = ProviderContainer(
      overrides: [
        homeAudioProvider.overrideWith(_CachedFeed.new),
        homeAudioEngineFactoryProvider.overrideWithValue(engines.create),
      ],
    );
    addTearDown(container.dispose);
    final feed = container.listen(homeAudioProvider, (_, _) {});
    addTearDown(feed.close);
    expect(feed.read().requireValue.items.single.isReady, isTrue);

    final phases = <SchedulerPhase>[];
    final queue = container.listen(homeAudioSessionControllerProvider, (
      old,
      next,
    ) {
      if (old?.queue.isEmpty == true && next.queue.isNotEmpty) {
        phases.add(SchedulerBinding.instance.schedulerPhase);
      }
    });
    addTearDown(queue.close);

    await tester.pumpWidget(
      UncontrolledProviderScope(
        container: container,
        child: const MaterialApp(home: Scaffold(body: HomeAudioSection())),
      ),
    );
    await tester.pump();

    expect(tester.takeException(), isNull);
    expect(phases, [SchedulerPhase.postFrameCallbacks]);
    expect(queue.read().queue.single.title, 'Kvällsmeditation');
  });
}
