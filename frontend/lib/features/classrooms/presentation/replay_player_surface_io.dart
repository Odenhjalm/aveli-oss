import 'package:flutter/material.dart';

import 'package:aveli/shared/widgets/media_player.dart';

const bool supportsReplayPlayback = true;

class ReplayPlayerSurface extends StatelessWidget {
  const ReplayPlayerSurface({
    super.key,
    required this.playbackUri,
    required this.title,
    this.onEngineEvent,
  });

  final Uri playbackUri;
  final String title;
  final ValueChanged<String>? onEngineEvent;

  @override
  Widget build(BuildContext context) {
    return InlineVideoPlayer(
      key: const ValueKey<String>('replay-player-native'),
      playback: VideoPlaybackState(
        mediaId: 'replay',
        url: playbackUri.toString(),
        title: title,
        controlsMode: InlineVideoControlsMode.lesson,
        controlChrome: InlineVideoControlChrome.playPauseAndStop,
        minimalUi: false,
      ),
      autoPlay: true,
      onPlaybackStateChanged: (playing) {
        onEngineEvent?.call(playing ? 'playing' : 'paused');
      },
    );
  }
}
