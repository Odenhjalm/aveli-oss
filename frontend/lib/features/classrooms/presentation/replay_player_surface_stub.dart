import 'package:flutter/material.dart';

const bool supportsReplayPlayback = false;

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
    return const Center(
      child: Padding(
        padding: EdgeInsets.all(20),
        child: Text(
          'Uppspelning är inte tillgänglig på den här plattformen.',
          textAlign: TextAlign.center,
        ),
      ),
    );
  }
}
