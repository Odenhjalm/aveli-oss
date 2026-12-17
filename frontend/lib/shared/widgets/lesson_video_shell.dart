import 'dart:math' as math;

import 'package:flutter/material.dart';
import 'package:video_player/video_player.dart';

import 'package:aveli/shared/utils/iphone_orientation_policy.dart';
import 'package:aveli/shared/utils/lesson_video_display_orientation.dart';

class LessonVideoShell extends StatelessWidget {
  const LessonVideoShell({
    super.key,
    required this.displayOrientation,
    required this.child,
  });

  final LessonVideoDisplayOrientation displayOrientation;
  final Widget child;

  @override
  Widget build(BuildContext context) {
    return VideoOrientationScope(
      child: AspectRatio(
        aspectRatio: displayOrientation.aspectRatio,
        child: child,
      ),
    );
  }
}

class LessonVideoConstrainedShell extends StatelessWidget {
  const LessonVideoConstrainedShell({
    super.key,
    required this.displayOrientation,
    required this.child,
    this.fallbackMaxWidth = 860,
  });

  final LessonVideoDisplayOrientation displayOrientation;
  final Widget child;
  final double fallbackMaxWidth;

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final constrainedWidth = constraints.maxWidth.isFinite
            ? constraints.maxWidth
            : fallbackMaxWidth;
        final orientationMaxWidth = displayOrientation.maxShellWidth;
        final maxShellWidth = orientationMaxWidth == null
            ? constrainedWidth
            : math.min(constrainedWidth, orientationMaxWidth);
        return Align(
          alignment: Alignment.center,
          child: ConstrainedBox(
            constraints: BoxConstraints(maxWidth: maxShellWidth),
            child: LessonVideoShell(
              key: ValueKey<String>(
                'lesson_video_${displayOrientation.wireValue}_shell',
              ),
              displayOrientation: displayOrientation,
              child: child,
            ),
          ),
        );
      },
    );
  }
}

class LessonVideoControllerSurface extends StatelessWidget {
  const LessonVideoControllerSurface({
    super.key,
    required this.controller,
    required this.displayOrientation,
  });

  final VideoPlayerController controller;
  final LessonVideoDisplayOrientation displayOrientation;

  @override
  Widget build(BuildContext context) {
    final size = _resolvedControllerSize();
    return FittedBox(
      fit: BoxFit.contain,
      child: SizedBox(
        width: size.width,
        height: size.height,
        child: Transform.rotate(angle: 0.0, child: VideoPlayer(controller)),
      ),
    );
  }

  Size _resolvedControllerSize() {
    final size = controller.value.size;
    if (size.width > 0 && size.height > 0) {
      return size;
    }
    return displayOrientation.isPortrait
        ? const Size(9, 16)
        : const Size(16, 9);
  }
}
