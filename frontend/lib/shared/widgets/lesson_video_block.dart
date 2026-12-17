import 'dart:math' as math;

import 'package:flutter/material.dart';

import 'package:aveli/shared/theme/ui_consts.dart';
import 'package:aveli/shared/utils/lesson_video_display_orientation.dart';
import 'package:aveli/shared/widgets/aveli_video_player.dart';

class LessonVideoBlock extends StatelessWidget {
  const LessonVideoBlock({
    super.key,
    required this.url,
    this.title,
    this.autoPlay = false,
    this.minimalUi = false,
    this.semanticLabel,
    this.semanticHint,
    this.containerKey,
    this.surfaceKey,
    this.playerKey,
    this.displayOrientation = LessonVideoDisplayOrientation.landscape,
  });

  final String url;
  final String? title;
  final bool autoPlay;
  final bool minimalUi;
  final String? semanticLabel;
  final String? semanticHint;
  final Key? containerKey;
  final Key? surfaceKey;
  final Key? playerKey;
  final LessonVideoDisplayOrientation displayOrientation;

  static const double _desktopBreakpoint = 960;
  static const double _desktopMaxWidth = 920;
  static const double _contentMaxWidth = 860;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final label =
        semanticLabel ??
        (title == null || title!.isEmpty
            ? 'Lektionsvideo'
            : 'Lektionsvideo: ${title!}');
    const fallbackHint =
        'Aktivera spelknappen med Enter eller mellanslag för att starta videon.';
    final hint =
        semanticHint ??
        (autoPlay
            ? '$fallbackHint Videon startar automatiskt om miljön tillåter det.'
            : fallbackHint);

    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 4),
      child: LayoutBuilder(
        builder: (context, constraints) {
          final maxWidth = constraints.maxWidth >= _desktopBreakpoint
              ? _desktopMaxWidth
              : _contentMaxWidth;
          final constrainedMaxWidth = constraints.maxWidth.isFinite
              ? math.min(maxWidth, constraints.maxWidth)
              : maxWidth;
          return Align(
            alignment: Alignment.center,
            child: ConstrainedBox(
              key: containerKey,
              constraints: BoxConstraints(
                minWidth: 0,
                maxWidth: constrainedMaxWidth,
              ),
              child: Semantics(
                container: true,
                label: label,
                hint: hint,
                child: DecoratedBox(
                  key: surfaceKey,
                  decoration: BoxDecoration(
                    color: theme.colorScheme.surface.withValues(alpha: 0.72),
                    borderRadius: br16,
                    border: Border.all(
                      color: theme.colorScheme.outlineVariant.withValues(
                        alpha: 0.42,
                      ),
                    ),
                  ),
                  child: Padding(
                    padding: p8,
                    child: AveliVideoPlayer(
                      key: playerKey,
                      playbackUrl: url,
                      displayOrientation: displayOrientation,
                    ),
                  ),
                ),
              ),
            ),
          );
        },
      ),
    );
  }
}
