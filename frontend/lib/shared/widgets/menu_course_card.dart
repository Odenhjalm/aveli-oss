import 'package:flutter/material.dart';

import 'package:aveli/core/bootstrap/safe_media.dart';
import 'package:aveli/shared/theme/design_tokens.dart';
import 'package:aveli/shared/theme/ui_consts.dart';
import 'package:aveli/shared/widgets/course_owned_badge.dart';
import 'package:aveli/shared/widgets/effects_backdrop_filter.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';

class MenuCardGrid extends StatelessWidget {
  const MenuCardGrid({
    super.key,
    required this.itemCount,
    required this.itemBuilder,
  });

  static const double listBreakpoint = 560;
  static const double gap = 12;

  final int itemCount;

  final Widget Function(
    BuildContext context,
    int index, {
    required bool horizontal,
    required double width,
  })
  itemBuilder;

  static int columnsFor(double width) {
    if (width < listBreakpoint) return 1;
    if (width < 840) return 2;
    if (width < 1100) return 3;
    return 4;
  }

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final columns = columnsFor(constraints.maxWidth);
        final horizontal = columns == 1;
        final width = (constraints.maxWidth - gap * (columns - 1)) / columns;
        final rows = <Widget>[];
        for (var start = 0; start < itemCount; start += columns) {
          if (rows.isNotEmpty) rows.add(const SizedBox(height: gap));
          rows.add(
            IntrinsicHeight(
              child: Row(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  for (var column = 0; column < columns; column += 1) ...[
                    if (column > 0) const SizedBox(width: gap),
                    Expanded(
                      child: start + column < itemCount
                          ? itemBuilder(
                              context,
                              start + column,
                              horizontal: horizontal,
                              width: width,
                            )
                          : const SizedBox.shrink(),
                    ),
                  ],
                ],
              ),
            ),
          );
        }
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          mainAxisSize: MainAxisSize.min,
          children: rows,
        );
      },
    );
  }
}

class MenuCourseCard extends StatelessWidget {
  const MenuCourseCard({
    super.key,
    required this.courseId,
    required this.title,
    required this.width,
    required this.onTap,
    this.eyebrow,
    this.description,
    this.coverUrl,
    this.isOwned = false,
    this.actionLabel,
    this.horizontal = false,
  });

  static const double _horizontalImageWidth = 112;
  static const double _horizontalMinHeight = 104;
  static const double _coverAspectRatio = 16 / 10;

  final String courseId;
  final String title;

  final double width;
  final VoidCallback? onTap;
  final String? eyebrow;
  final String? description;
  final String? coverUrl;
  final bool isOwned;

  final String? actionLabel;
  final bool horizontal;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final radius = BorderRadius.circular(18);
    final eyebrowText = eyebrow?.trim() ?? '';
    final descriptionText = description?.trim() ?? '';

    final text = Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: [
        if (eyebrowText.isNotEmpty) ...[
          Text(
            eyebrowText,
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
            style: theme.textTheme.labelSmall?.copyWith(
              color: DesignTokens.bodyTextColor.withValues(alpha: 0.72),
              fontWeight: FontWeight.w700,
            ),
          ),
          const SizedBox(height: 4),
        ],
        Text(
          title,
          maxLines: 3,
          overflow: TextOverflow.ellipsis,
          style: theme.textTheme.titleMedium?.copyWith(
            color: DesignTokens.bodyTextColor,
            fontWeight: FontWeight.w800,
            height: 1.22,
          ),
        ),
        if (descriptionText.isNotEmpty) ...[
          const SizedBox(height: 6),
          Text(
            descriptionText,
            maxLines: horizontal ? 2 : 3,
            overflow: TextOverflow.ellipsis,
            style: theme.textTheme.bodySmall?.copyWith(
              color: DesignTokens.bodyTextColor,
              height: 1.3,
            ),
          ),
        ],
      ],
    );

    final Widget content;
    if (horizontal) {
      content = ConstrainedBox(
        constraints: const BoxConstraints(minHeight: _horizontalMinHeight),
        child: IntrinsicHeight(
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              SizedBox(
                width: _horizontalImageWidth,
                child: _cover(context, _horizontalImageWidth),
              ),
              Expanded(
                child: Padding(
                  padding: const EdgeInsets.fromLTRB(12, 12, 4, 12),
                  child: Align(alignment: Alignment.centerLeft, child: text),
                ),
              ),
              Padding(
                padding: const EdgeInsets.only(right: 8),
                child: Icon(
                  Icons.chevron_right_rounded,
                  color: DesignTokens.bodyTextColor.withValues(alpha: 0.56),
                ),
              ),
            ],
          ),
        ),
      );
    } else {
      final label = actionLabel;
      content = Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          AspectRatio(
            aspectRatio: _coverAspectRatio,
            child: _cover(context, width),
          ),
          Expanded(
            child: Padding(
              padding: const EdgeInsets.all(12),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  text,
                  if (label != null) ...[
                    const Spacer(),
                    const SizedBox(height: 10),
                    Align(
                      alignment: Alignment.centerRight,
                      child: GradientButton(
                        onPressed: onTap,
                        gradient: kBrandBluePurpleGradient,
                        padding: const EdgeInsets.symmetric(
                          horizontal: 14,
                          vertical: 8,
                        ),
                        borderRadius: BorderRadius.circular(12),
                        child: Text(
                          label,
                          style: const TextStyle(fontWeight: FontWeight.w800),
                        ),
                      ),
                    ),
                  ],
                ],
              ),
            ),
          ),
        ],
      );
    }

    final card = Material(
      color: Colors.transparent,
      borderRadius: radius,
      child: InkWell(
        onTap: onTap,
        borderRadius: radius,
        child: ClipRRect(
          borderRadius: radius,
          child: EffectsBackdropFilter(
            sigmaX: 12,
            sigmaY: 12,
            child: DecoratedBox(
              decoration: BoxDecoration(
                color: Colors.white.withValues(alpha: 0.18),
                borderRadius: radius,
                border: Border.all(color: Colors.white.withValues(alpha: 0.16)),
              ),
              child: content,
            ),
          ),
        ),
      ),
    );

    return CourseOwnedBadgeOverlay(
      isOwned: isOwned,
      courseId: courseId,
      badgeSize: horizontal ? 18 : 20,
      child: card,
    );
  }

  Widget _cover(BuildContext context, double logicalWidth) {
    if (SafeMedia.enabled) {
      SafeMedia.markThumbnails();
    }
    final url = coverUrl?.trim() ?? '';
    return DecoratedBox(
      decoration: BoxDecoration(color: Colors.white.withValues(alpha: 0.18)),
      child: Stack(
        fit: StackFit.expand,
        children: [
          if (url.isNotEmpty)
            Positioned.fill(
              child: Image.network(
                url,
                fit: BoxFit.cover,
                filterQuality: SafeMedia.filterQuality(
                  full: FilterQuality.high,
                ),
                cacheWidth: SafeMedia.cacheDimension(
                  context,
                  logicalWidth,
                  max: 800,
                ),
                gaplessPlayback: true,
                errorBuilder: (context, error, stackTrace) =>
                    const SizedBox.shrink(),
              ),
            ),
        ],
      ),
    );
  }
}
