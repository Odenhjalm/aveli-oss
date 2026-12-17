import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/discovery/data/discovery_repository.dart';
import 'package:aveli/features/offers/presentation/special_offer_video_hero.dart';

const _url =
    'https://storage.test/storage/v1/object/public/public-media/media/v-1/playback/hls/index.m3u8?x=1';

void main() {
  testWidgets(
    'shows the poster with a play button and plays nothing before a tap',
    (tester) async {
      final played = <Uri>[];
      await tester.pumpWidget(
        MaterialApp(
          home: SizedBox(
            width: 640,
            height: 400,
            child: SpecialOfferVideoHero(
              video: const DiscoverySpecialOfferVideo(
                mediaId: 'v-1',
                state: 'ready',
                resolvedUrl: _url,
              ),
              title: 'Änglautbildning',
              poster: const ColoredBox(
                key: ValueKey<String>('poster'),
                color: Colors.purple,
              ),
              playerBuilder: (context, uri, title) {
                played.add(uri);
                return Text(
                  'spelare $title',
                  key: const ValueKey('fake-player'),
                );
              },
            ),
          ),
        ),
      );

      expect(find.byKey(const ValueKey<String>('poster')), findsOneWidget);
      expect(
        find.byKey(const ValueKey<String>('special-offer-video-play-button')),
        findsOneWidget,
      );
      expect(find.byKey(const ValueKey('fake-player')), findsNothing);
      expect(played, isEmpty);

      await tester.tap(
        find.byKey(const ValueKey<String>('special-offer-video-play-button')),
      );
      await tester.pump();

      expect(find.byKey(const ValueKey<String>('poster')), findsNothing);
      expect(
        find.byKey(const ValueKey<String>('special-offer-video-player')),
        findsOneWidget,
      );
      expect(find.text('spelare Änglautbildning'), findsOneWidget);
      expect(played, hasLength(1));
      expect(played.single.toString(), _url);
    },
  );

  testWidgets('the play button is announced as a button', (tester) async {
    final handle = tester.ensureSemantics();
    await tester.pumpWidget(
      MaterialApp(
        home: SizedBox(
          width: 320,
          height: 200,
          child: SpecialOfferVideoHero(
            video: const DiscoverySpecialOfferVideo(
              mediaId: 'v-1',
              state: 'ready',
              resolvedUrl: _url,
            ),
            title: 'Paket',
            poster: const SizedBox.expand(),
            playerBuilder: (context, uri, title) => const SizedBox.shrink(),
          ),
        ),
      ),
    );
    expect(find.bySemanticsLabel('Spela upp videon'), findsOneWidget);
    handle.dispose();
  });
}
