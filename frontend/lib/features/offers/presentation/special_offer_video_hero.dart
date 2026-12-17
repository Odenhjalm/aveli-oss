import 'package:flutter/material.dart';

import 'package:aveli/features/classrooms/presentation/replay_player_surface.dart';
import 'package:aveli/features/discovery/data/discovery_repository.dart';

typedef SpecialOfferVideoPlayerBuilder =
    Widget Function(BuildContext context, Uri playbackUri, String title);

class SpecialOfferVideoHero extends StatefulWidget {
  const SpecialOfferVideoHero({
    super.key,
    required this.video,
    required this.title,
    required this.poster,
    this.playerBuilder,
  });

  final DiscoverySpecialOfferVideo video;
  final String title;
  final Widget poster;
  final SpecialOfferVideoPlayerBuilder? playerBuilder;

  @override
  State<SpecialOfferVideoHero> createState() => _SpecialOfferVideoHeroState();
}

class _SpecialOfferVideoHeroState extends State<SpecialOfferVideoHero> {
  bool _playing = false;

  Widget _defaultPlayer(BuildContext context, Uri playbackUri, String title) {
    return ReplayPlayerSurface(playbackUri: playbackUri, title: title);
  }

  @override
  Widget build(BuildContext context) {
    if (_playing) {
      final builder = widget.playerBuilder ?? _defaultPlayer;
      return KeyedSubtree(
        key: const ValueKey<String>('special-offer-video-player'),
        child: ColoredBox(
          color: Colors.black,
          child: builder(
            context,
            Uri.parse(widget.video.resolvedUrl),
            widget.title,
          ),
        ),
      );
    }
    return Stack(
      fit: StackFit.expand,
      children: [
        widget.poster,
        Center(
          child: Semantics(
            button: true,
            label: 'Spela upp videon',
            child: Material(
              color: Colors.black.withValues(alpha: 0.55),
              shape: const CircleBorder(),
              clipBehavior: Clip.antiAlias,
              child: InkWell(
                key: const ValueKey<String>('special-offer-video-play-button'),
                onTap: () => setState(() => _playing = true),
                child: const Padding(
                  padding: EdgeInsets.all(18),
                  child: Icon(
                    Icons.play_arrow_rounded,
                    size: 44,
                    color: Colors.white,
                  ),
                ),
              ),
            ),
          ),
        ),
      ],
    );
  }
}
