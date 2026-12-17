import 'package:flutter/material.dart';

import 'package:aveli/shared/utils/lesson_video_display_orientation.dart';

class LessonVideoOrientationToggle extends StatelessWidget {
  const LessonVideoOrientationToggle({
    super.key,
    required this.mediaType,
    required this.value,
    required this.onChanged,
    this.enabled = true,
    this.updating = false,
  });

  final String mediaType;
  final LessonVideoDisplayOrientation value;
  final ValueChanged<LessonVideoDisplayOrientation> onChanged;
  final bool enabled;
  final bool updating;

  @override
  Widget build(BuildContext context) {
    if (mediaType.trim().toLowerCase() != 'video') {
      return const SizedBox.shrink();
    }
    final canChange = enabled && !updating;
    return Row(
      mainAxisSize: MainAxisSize.min,
      children: [
        Flexible(
          child: ScrollConfiguration(
            behavior: ScrollConfiguration.of(
              context,
            ).copyWith(scrollbars: false),
            child: SingleChildScrollView(
              key: const ValueKey<String>(
                'lesson-video-orientation-toggle-viewport',
              ),
              scrollDirection: Axis.horizontal,
              child: SegmentedButton<LessonVideoDisplayOrientation>(
                key: const ValueKey<String>('lesson-video-orientation-toggle'),
                showSelectedIcon: false,
                style: const ButtonStyle(
                  visualDensity: VisualDensity.compact,
                  tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                ),
                segments: const [
                  ButtonSegment<LessonVideoDisplayOrientation>(
                    value: LessonVideoDisplayOrientation.landscape,
                    icon: Icon(Icons.crop_landscape_outlined),
                    label: Text(
                      'Liggande',
                      maxLines: 1,
                      overflow: TextOverflow.fade,
                      softWrap: false,
                    ),
                  ),
                  ButtonSegment<LessonVideoDisplayOrientation>(
                    value: LessonVideoDisplayOrientation.portrait,
                    icon: Icon(Icons.crop_portrait_outlined),
                    label: Text(
                      'Stående',
                      maxLines: 1,
                      overflow: TextOverflow.fade,
                      softWrap: false,
                    ),
                  ),
                ],
                selected: {value},
                onSelectionChanged: canChange
                    ? (selection) {
                        final next = selection.single;
                        if (next != value) {
                          onChanged(next);
                        }
                      }
                    : null,
              ),
            ),
          ),
        ),
        if (updating) ...[
          const SizedBox(width: 8),
          SizedBox.square(
            dimension: 16,
            child: CircularProgressIndicator(
              strokeWidth: 2,
              color: Theme.of(context).colorScheme.primary,
            ),
          ),
        ],
      ],
    );
  }
}
