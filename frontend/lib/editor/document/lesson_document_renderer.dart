import 'dart:async';
import 'dart:math' as math;

import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:url_launcher/url_launcher_string.dart';

import 'package:aveli/shared/media/aveli_lesson_image.dart';
import 'package:aveli/shared/media/aveli_lesson_media_player.dart';
import 'package:aveli/shared/theme/ui_consts.dart';
import 'package:aveli/shared/utils/lesson_video_display_orientation.dart';
import 'package:aveli/shared/utils/media_playback_identity.dart';
import 'package:aveli/shared/utils/media_pipeline_progress.dart';
import 'package:aveli/shared/widgets/glass_card.dart';

import 'lesson_document.dart';
import 'lesson_paper_paragraph.dart';

const double lessonHeadingScaleFactor = 1.6;
const _paperReadingTextColor = Color(0xFF151515);
const _paperReadingDefaultGlassFontSize = 14.0;
const _paperReadingContentPadding = EdgeInsets.fromLTRB(24, 24, 24, 24);

int normalizeLessonPaperScalePercent(int value) =>
    ((value.clamp(25, 200) / 25).round() * 25).clamp(25, 200).toInt();

TextStyle lessonHeadingPresentationStyle(
  ThemeData theme, {
  required int level,
  required Color color,
}) {
  final base = switch (level) {
    1 => theme.textTheme.headlineMedium,
    2 => theme.textTheme.headlineSmall,
    3 => theme.textTheme.titleLarge,
    _ => theme.textTheme.titleMedium,
  };
  final fallbackFontSize = switch (level) {
    1 || 2 => 24.0,
    _ => 20.0,
  };
  return (base ?? TextStyle(fontSize: fallbackFontSize)).copyWith(
    fontSize: (base?.fontSize ?? fallbackFontSize) * lessonHeadingScaleFactor,
    fontWeight: FontWeight.w700,
    height: 1.22,
    color: color,
  );
}

enum LessonDocumentReadingMode { glass, paper }

class LessonDocumentPaperScope extends InheritedWidget {
  const LessonDocumentPaperScope({
    super.key,
    required this.enabled,
    required super.child,
  });

  final bool enabled;

  static bool isEnabled(BuildContext context) =>
      context
          .dependOnInheritedWidgetOfExactType<LessonDocumentPaperScope>()
          ?.enabled ??
      false;

  @override
  bool updateShouldNotify(LessonDocumentPaperScope oldWidget) =>
      enabled != oldWidget.enabled;
}

class LessonDocumentPaperBackground extends StatelessWidget {
  const LessonDocumentPaperBackground({super.key, this.scrollOffset = 0});

  final double scrollOffset;

  @override
  Widget build(BuildContext context) => const ColoredBox(color: Colors.white);
}

class LessonDocumentPreviewMedia {
  const LessonDocumentPreviewMedia({
    String? lessonMediaId,
    String? exerciseMediaId,
    this.mediaAssetId,
    required this.mediaType,
    required this.state,
    this.label,
    this.resolvedUrl,
    this.playbackFormat,
    this.pipelineStage,
    this.displayOrientation,
  }) : assert(
         (lessonMediaId != null) != (exerciseMediaId != null),
         'Exactly one media placement id is required.',
       ),
       mediaTarget = exerciseMediaId == null
           ? LessonDocumentMediaTarget.lesson
           : LessonDocumentMediaTarget.exercise,
       mediaId = lessonMediaId ?? exerciseMediaId ?? '';

  final LessonDocumentMediaTarget mediaTarget;
  final String mediaId;
  final String? mediaAssetId;
  final String mediaType;
  final String state;
  final String? label;
  final String? resolvedUrl;
  final String? playbackFormat;
  final String? pipelineStage;
  final LessonVideoDisplayOrientation? displayOrientation;

  String get lessonMediaId =>
      mediaTarget == LessonDocumentMediaTarget.lesson ? mediaId : '';

  String get exerciseMediaId =>
      mediaTarget == LessonDocumentMediaTarget.exercise ? mediaId : '';

  String get lookupKey => '${mediaTarget.jsonKey}:$mediaId';

  String get stablePlaybackIdentity {
    final normalizedResolvedUrl = resolvedUrl?.trim();
    return stableCanonicalMediaIdentity(
      placementId: mediaId,
      mediaAssetId: mediaAssetId,
      assetState: state,
      mediaType: mediaType,
      resolved:
          state.trim().toLowerCase() == 'ready' &&
          normalizedResolvedUrl != null &&
          normalizedResolvedUrl.isNotEmpty,
      resolvedUrl: normalizedResolvedUrl,
      playbackFormat: playbackFormat,
      displayOrientation: displayOrientation?.wireValue,
    );
  }
}

class LessonDocumentReadingModeToggle extends StatelessWidget {
  const LessonDocumentReadingModeToggle({
    super.key,
    required this.value,
    required this.onChanged,
  });

  final LessonDocumentReadingMode value;
  final ValueChanged<LessonDocumentReadingMode> onChanged;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Wrap(
      spacing: 10,
      runSpacing: 8,
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [
        Text(
          'Läsläge',
          style: theme.textTheme.labelLarge?.copyWith(
            color: theme.colorScheme.onSurfaceVariant,
            fontWeight: FontWeight.w600,
          ),
        ),
        ToggleButtons(
          key: const ValueKey<String>('lesson_document_reading_mode_toggle'),
          borderRadius: BorderRadius.circular(999),
          constraints: const BoxConstraints(minHeight: 36, minWidth: 82),
          isSelected: [
            value == LessonDocumentReadingMode.glass,
            value == LessonDocumentReadingMode.paper,
          ],
          onPressed: (index) {
            onChanged(
              index == 0
                  ? LessonDocumentReadingMode.glass
                  : LessonDocumentReadingMode.paper,
            );
          },
          children: const [
            Padding(
              padding: EdgeInsets.symmetric(horizontal: 12),
              child: Text('Glas'),
            ),
            Padding(
              padding: EdgeInsets.symmetric(horizontal: 12),
              child: Text('Papper'),
            ),
          ],
        ),
      ],
    );
  }
}

class LessonDocumentPaperMetrics {
  const LessonDocumentPaperMetrics({
    required this.glassFontSize,
    required this.glassLineHeight,
    required this.paperFontSize,
    required this.paperLineHeight,
    required this.rowHeight,
    required this.contentPadding,
    required this.baseTextSpec,
    required this.scaleFactor,
  });

  factory LessonDocumentPaperMetrics.resolve(
    BuildContext context, {
    int paperScalePercent = 100,
  }) {
    final theme = Theme.of(context);
    final glassBaseStyle =
        theme.textTheme.bodyMedium ?? DefaultTextStyle.of(context).style;
    final glassFontSize =
        glassBaseStyle.fontSize ?? _paperReadingDefaultGlassFontSize;
    final glassLineHeight = _lineHeightPx(glassBaseStyle);
    final scaleFactor =
        normalizeLessonPaperScalePercent(paperScalePercent) / 100;
    final paperFontSize = (glassFontSize + 4) * scaleFactor;
    final paperLineHeight = math.max(
      paperFontSize * 1.5,
      (glassLineHeight + 4) * scaleFactor,
    );
    final textScaler = MediaQuery.textScalerOf(context);
    final paperBaseStyle = glassBaseStyle.copyWith(
      color: _paperReadingTextColor,
    );
    return LessonDocumentPaperMetrics(
      glassFontSize: glassFontSize,
      glassLineHeight: glassLineHeight,
      paperFontSize: paperFontSize,
      paperLineHeight: paperLineHeight,
      rowHeight:
          textScaler.scale(paperFontSize) * (paperLineHeight / paperFontSize),
      contentPadding: _paperReadingContentPadding,
      scaleFactor: scaleFactor,
      baseTextSpec: PaperTextSpec.fromGlassStyle(
        glassStyle: paperBaseStyle,
        rowHeight: paperLineHeight,
        color: _paperReadingTextColor,
        exactRequestedLineHeight: glassLineHeight + 4,
        scaleFactor: scaleFactor,
      ),
    );
  }

  final double glassFontSize;
  final double glassLineHeight;
  final double paperFontSize;
  final double paperLineHeight;
  final double rowHeight;
  final EdgeInsets contentPadding;
  final PaperTextSpec baseTextSpec;
  final double scaleFactor;

  TextStyle get textStyle => baseTextSpec.style;
  StrutStyle get strutStyle => baseTextSpec.strutStyle;

  PaperTextSpec headingSpec(ThemeData theme, int level) {
    final glassHeadingStyle = lessonHeadingPresentationStyle(
      theme,
      level: level,
      color: _paperReadingTextColor,
    );
    return PaperTextSpec.fromGlassStyle(
      glassStyle: glassHeadingStyle,
      rowHeight: rowHeight,
      color: _paperReadingTextColor,
      exactRequestedLineHeight: _lineHeightPx(glassHeadingStyle) + 4,
      scaleFactor: scaleFactor,
    );
  }

  PaperTextSpec markerSpec(Color color) {
    final markerStyle = textStyle.copyWith(
      fontWeight: FontWeight.w600,
      color: color,
    );
    return PaperTextSpec(
      style: markerStyle,
      strutStyle: StrutStyle.fromTextStyle(
        markerStyle,
        forceStrutHeight: false,
      ),
      lineHeightPx: baseTextSpec.lineHeightPx,
    );
  }

  double blockGapBetween(LessonBlock current, LessonBlock next) {
    return rowHeight;
  }

  double snapBlockHeight(double rawHeight, {int minRows = 1}) {
    final rows = math.max(minRows, (rawHeight / rowHeight).ceil());
    return rows * rowHeight;
  }
}

class LessonDocumentPreview extends StatefulWidget {
  const LessonDocumentPreview({
    super.key,
    required this.document,
    this.media = const <LessonDocumentPreviewMedia>[],
    this.onLaunchUrl,
    this.readingMode = LessonDocumentReadingMode.glass,
    this.imageWidthFactor = 1.0,
    this.paperScalePercent = 100,
  });

  final LessonDocument document;
  final List<LessonDocumentPreviewMedia> media;
  final ValueChanged<String>? onLaunchUrl;
  final LessonDocumentReadingMode readingMode;
  final double imageWidthFactor;
  final int paperScalePercent;

  @override
  State<LessonDocumentPreview> createState() => _LessonDocumentPreviewState();
}

class _LessonDocumentPreviewState extends State<LessonDocumentPreview> {
  final _blockListKey = GlobalKey();

  @override
  Widget build(BuildContext context) {
    final document = widget.document;
    final media = widget.media;
    final onLaunchUrl = widget.onLaunchUrl;
    final readingMode = widget.readingMode;
    if (document.blocks.isEmpty) {
      return const Text('Lektionsinnehall saknas.');
    }
    final effectiveImageWidthFactor = _normalizedImageWidthFactor(
      widget.imageWidthFactor,
    );
    return switch (readingMode) {
      LessonDocumentReadingMode.glass => _LessonDocumentGlassSurface(
        child: _LessonDocumentViewport(
          child: _LessonDocumentBlockList(
            key: _blockListKey,
            document: document,
            media: media,
            onLaunchUrl: onLaunchUrl,
            readingMode: readingMode,
            imageWidthFactor: effectiveImageWidthFactor,
          ),
        ),
      ),
      LessonDocumentReadingMode.paper => _LessonDocumentPaperSurface(
        blockListKey: _blockListKey,
        document: document,
        media: media,
        onLaunchUrl: onLaunchUrl,
        imageWidthFactor: effectiveImageWidthFactor,
        paperScalePercent: widget.paperScalePercent,
      ),
    };
  }
}

double _normalizedImageWidthFactor(double value) {
  if (!value.isFinite || value <= 0) return 1.0;
  return math.min(value, 1.0);
}

class _LessonDocumentGlassSurface extends StatelessWidget {
  const _LessonDocumentGlassSurface({required this.child});

  final Widget child;

  @override
  Widget build(BuildContext context) {
    return GlassCard(
      padding: const EdgeInsets.all(16),
      opacity: 0.16,
      sigmaX: 10,
      sigmaY: 10,
      borderRadius: BorderRadius.circular(22),
      borderColor: Colors.white.withValues(alpha: 0.16),
      child: child,
    );
  }
}

class _LessonDocumentViewport extends StatelessWidget {
  const _LessonDocumentViewport({required this.child});

  final Widget child;

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        if (!constraints.hasBoundedHeight) {
          return child;
        }
        return SingleChildScrollView(
          primary: false,
          padding: EdgeInsets.zero,
          child: child,
        );
      },
    );
  }
}

class _LessonDocumentPaperSurface extends StatelessWidget {
  const _LessonDocumentPaperSurface({
    required this.blockListKey,
    required this.document,
    required this.media,
    required this.onLaunchUrl,
    required this.imageWidthFactor,
    required this.paperScalePercent,
  });

  final Key blockListKey;
  final LessonDocument document;
  final List<LessonDocumentPreviewMedia> media;
  final ValueChanged<String>? onLaunchUrl;
  final double imageWidthFactor;
  final int paperScalePercent;

  @override
  Widget build(BuildContext context) {
    final metrics = LessonDocumentPaperMetrics.resolve(
      context,
      paperScalePercent: paperScalePercent,
    );
    final sharedPaper = LessonDocumentPaperScope.isEnabled(context);
    final radius = sharedPaper ? BorderRadius.zero : BorderRadius.circular(18);
    final content = Padding(
      padding: metrics.contentPadding,
      child: DefaultTextStyle.merge(
        style: metrics.textStyle,
        child: LessonPaperRuling(
          rowHeight: metrics.rowHeight,
          child: _LessonDocumentBlockList(
            key: blockListKey,
            document: document,
            media: media,
            onLaunchUrl: onLaunchUrl,
            readingMode: LessonDocumentReadingMode.paper,
            paperMetrics: metrics,
            imageWidthFactor: imageWidthFactor,
          ),
        ),
      ),
    );
    return _LessonDocumentViewport(
      child: DecoratedBox(
        key: const ValueKey<String>('lesson_document_paper_reading_surface'),
        decoration: BoxDecoration(
          color: sharedPaper ? Colors.transparent : Colors.white,
          borderRadius: radius,
          border: sharedPaper
              ? null
              : Border.all(color: Colors.black.withValues(alpha: 0.08)),
          boxShadow: sharedPaper
              ? null
              : [
                  BoxShadow(
                    color: Colors.black.withValues(alpha: 0.08),
                    blurRadius: 24,
                    offset: const Offset(0, 12),
                  ),
                ],
        ),
        child: ClipRRect(borderRadius: radius, child: content),
      ),
    );
  }
}

class _LessonDocumentBlockList extends StatelessWidget {
  const _LessonDocumentBlockList({
    super.key,
    required this.document,
    required this.media,
    required this.onLaunchUrl,
    required this.readingMode,
    required this.imageWidthFactor,
    this.paperMetrics,
  });

  final LessonDocument document;
  final List<LessonDocumentPreviewMedia> media;
  final ValueChanged<String>? onLaunchUrl;
  final LessonDocumentReadingMode readingMode;
  final double imageWidthFactor;
  final LessonDocumentPaperMetrics? paperMetrics;

  @override
  Widget build(BuildContext context) {
    final mediaByPlacementKey = {
      for (final item in media) item.lookupKey: item,
    };
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        for (var index = 0; index < document.blocks.length; index += 1) ...[
          _LessonDocumentBlock(
            block: document.blocks[index],
            mediaByPlacementKey: mediaByPlacementKey,
            onLaunchUrl: onLaunchUrl,
            readingMode: readingMode,
            paperMetrics: paperMetrics,
            imageWidthFactor: imageWidthFactor,
          ),
          if (index < document.blocks.length - 1)
            SizedBox(
              height:
                  paperMetrics?.blockGapBetween(
                    document.blocks[index],
                    document.blocks[index + 1],
                  ) ??
                  12,
            ),
        ],
      ],
    );
  }
}

class _LessonDocumentBlock extends StatelessWidget {
  const _LessonDocumentBlock({
    required this.block,
    required this.mediaByPlacementKey,
    required this.onLaunchUrl,
    required this.readingMode,
    required this.paperMetrics,
    required this.imageWidthFactor,
  });

  final LessonBlock block;
  final Map<String, LessonDocumentPreviewMedia> mediaByPlacementKey;
  final ValueChanged<String>? onLaunchUrl;
  final LessonDocumentReadingMode readingMode;
  final LessonDocumentPaperMetrics? paperMetrics;
  final double imageWidthFactor;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isPaper = readingMode == LessonDocumentReadingMode.paper;
    if (block is LessonParagraphBlock) {
      return _DocumentInlineRunsView(
        children: (block as LessonParagraphBlock).children,
        onLaunchUrl: onLaunchUrl,
        paperSpec: paperMetrics?.baseTextSpec,
      );
    }
    if (block is LessonHeadingBlock) {
      final heading = block as LessonHeadingBlock;
      if (!isPaper) {
        return DefaultTextStyle.merge(
          style: lessonHeadingPresentationStyle(
            theme,
            level: heading.level,
            color: theme.colorScheme.onSurface,
          ),
          child: _DocumentInlineRunsView(
            children: heading.children,
            onLaunchUrl: onLaunchUrl,
          ),
        );
      }
      final headingSpec = paperMetrics!.headingSpec(theme, heading.level);
      return DefaultTextStyle.merge(
        style: headingSpec.style,
        child: _DocumentInlineRunsView(
          children: heading.children,
          onLaunchUrl: onLaunchUrl,
          paperSpec: headingSpec,
        ),
      );
    }
    if (block is LessonListBlock) {
      final list = block as LessonListBlock;
      final ordered = list.type == 'ordered_list';
      final markerSpec = paperMetrics?.markerSpec(
        theme.colorScheme.onSurfaceVariant,
      );
      final markerWidth = markerSpec == null
          ? 28.0
          : _paperListMarkerWidth(context, list, markerSpec);
      final scaledFontSize = isPaper
          ? MediaQuery.textScalerOf(context).scale(paperMetrics!.paperFontSize)
          : 0.0;
      final markerGap = scaledFontSize * 0.5;
      Widget buildList(bool inlineMarkers) => Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          for (var index = 0; index < list.items.length; index += 1)
            if (inlineMarkers)
              _DocumentInlineRunsView(
                leadingSpan: TextSpan(
                  text:
                      '${ordered ? '${index + (list.start ?? 1)}.' : '-'}\u00a0',
                  style: markerSpec!.style,
                ),
                children: list.items[index].children,
                onLaunchUrl: onLaunchUrl,
                paperSpec: paperMetrics?.baseTextSpec,
              )
            else
              Padding(
                padding: EdgeInsets.only(bottom: isPaper ? 0 : 6),
                child: Row(
                  crossAxisAlignment: isPaper
                      ? CrossAxisAlignment.baseline
                      : CrossAxisAlignment.start,
                  textBaseline: isPaper ? TextBaseline.alphabetic : null,
                  children: [
                    SizedBox(
                      width: markerWidth,
                      child: markerSpec == null
                          ? Text(
                              ordered ? '${index + (list.start ?? 1)}.' : '-',
                              style: DefaultTextStyle.of(context).style
                                  .copyWith(
                                    fontWeight: FontWeight.w600,
                                    color: theme.colorScheme.onSurfaceVariant,
                                  ),
                            )
                          : DefaultTextStyle.merge(
                              style: markerSpec.style,
                              child: _DocumentMeasuredSpanView(
                                text: TextSpan(
                                  style: markerSpec.style,
                                  text: ordered
                                      ? '${index + (list.start ?? 1)}.'
                                      : '-',
                                ),
                                paperSpec: markerSpec,
                                softWrap: false,
                                paintGuides: false,
                              ),
                            ),
                    ),
                    if (isPaper) SizedBox(width: markerGap),
                    Expanded(
                      child: _DocumentInlineRunsView(
                        children: list.items[index].children,
                        onLaunchUrl: onLaunchUrl,
                        paperSpec: paperMetrics?.baseTextSpec,
                      ),
                    ),
                  ],
                ),
              ),
        ],
      );
      if (!isPaper) return buildList(false);
      return LayoutBuilder(
        builder: (context, constraints) => buildList(
          constraints.maxWidth - markerWidth - markerGap < scaledFontSize * 2,
        ),
      );
    }
    if (block is LessonMediaBlock) {
      final mediaBlock = block as LessonMediaBlock;
      final media =
          mediaByPlacementKey['${mediaBlock.mediaTarget.jsonKey}:${mediaBlock.mediaId}'];
      return _LessonDocumentMediaBlock(
        block: mediaBlock,
        media: media,
        readingMode: readingMode,
        paperMetrics: paperMetrics,
        onLaunchUrl: onLaunchUrl,
        imageWidthFactor: imageWidthFactor,
      );
    }
    if (block is LessonCtaBlock) {
      final cta = block as LessonCtaBlock;
      final child = FilledButton(
        onPressed: () => _launchUrl(cta.targetUrl, onLaunchUrl),
        child: Text(cta.label),
      );
      if (!isPaper) {
        return child;
      }
      return _PaperSnapBlock(
        minRows: 2,
        metrics: paperMetrics!,
        child: Align(alignment: Alignment.centerLeft, child: child),
      );
    }
    return const SizedBox.shrink();
  }
}

class _LessonDocumentMediaBlock extends StatefulWidget {
  const _LessonDocumentMediaBlock({
    required this.block,
    required this.media,
    required this.readingMode,
    required this.paperMetrics,
    required this.onLaunchUrl,
    required this.imageWidthFactor,
  });

  final LessonMediaBlock block;
  final LessonDocumentPreviewMedia? media;
  final LessonDocumentReadingMode readingMode;
  final LessonDocumentPaperMetrics? paperMetrics;
  final ValueChanged<String>? onLaunchUrl;
  final double imageWidthFactor;

  @override
  State<_LessonDocumentMediaBlock> createState() =>
      _LessonDocumentMediaBlockState();
}

class _LessonDocumentMediaBlockState extends State<_LessonDocumentMediaBlock> {
  final _mediaKey = GlobalKey();

  @override
  Widget build(BuildContext context) {
    final block = widget.block;
    final media = widget.media;
    final readingMode = widget.readingMode;
    final paperMetrics = widget.paperMetrics;
    final onLaunchUrl = widget.onLaunchUrl;
    final imageWidthFactor = widget.imageWidthFactor;
    final resolved = media;
    final resolvedUrl = resolved?.resolvedUrl?.trim();
    final videoOrientation =
        resolved?.displayOrientation ?? LessonVideoDisplayOrientation.landscape;
    if (resolved == null ||
        resolved.mediaType != block.mediaType ||
        resolved.state != 'ready' ||
        resolvedUrl == null ||
        resolvedUrl.isEmpty) {
      if (resolved != null &&
          block.mediaType == 'audio' &&
          resolved.mediaType == block.mediaType &&
          resolved.state != 'ready') {
        final message =
            mediaPipelineProgressLabel(
              assetState: resolved.state,
              pipelineStage: resolved.pipelineStage,
            ) ??
            'Status okänd';
        return _AdaptiveMediaCardBlock(
          metrics: paperMetrics,
          readingMode: readingMode,
          minRows: readingMode == LessonDocumentReadingMode.paper ? 4 : 1,
          child: _LessonMediaPipelineState(
            message: message,
            failed:
                resolved.state == 'failed' ||
                resolved.pipelineStage == 'failed',
          ),
        );
      }
      return _LessonMediaErrorState(
        mediaType: block.mediaType,
        displayOrientation: videoOrientation,
      );
    }
    final label = switch (block.mediaType) {
      'image' => 'Bild',
      'audio' => 'Lektionsljud',
      'video' => 'Lektionsvideo',
      'document' => 'Lektionsfil',
      _ => 'Media',
    };
    final isPaper = readingMode == LessonDocumentReadingMode.paper;
    return switch (block.mediaType) {
      'image' =>
        isPaper
            ? _PaperAspectRatioBlock(
                metrics: paperMetrics!,
                aspectRatio: 4 / 3,
                minRows: 1,
                widthFactor: imageWidthFactor,
                child: AveliLessonImage(
                  key: _mediaKey,
                  src: resolvedUrl,
                  alt: label,
                ),
              )
            : _ScaledLessonImageBlock(
                widthFactor: imageWidthFactor,
                child: AveliLessonImage(
                  key: _mediaKey,
                  src: resolvedUrl,
                  alt: label,
                ),
              ),
      'audio' => _AdaptiveMediaCardBlock(
        metrics: paperMetrics,
        readingMode: readingMode,
        minRows: isPaper ? 4 : 1,
        child: AveliLessonMediaPlayer(
          key: _mediaKey,
          mediaUrl: resolvedUrl,
          title: label,
          kind: 'audio',
          preferLessonLayout: true,
        ),
      ),
      'video' =>
        isPaper
            ? _PaperAspectRatioBlock(
                metrics: paperMetrics!,
                aspectRatio: videoOrientation.aspectRatio,
                minRows: 1,
                maxWidth: videoOrientation.maxShellWidth,
                child: AveliLessonMediaPlayer(
                  key: _mediaKey,
                  mediaUrl: resolvedUrl,
                  title: label,
                  kind: 'video',
                  playbackIdentity: resolved.stablePlaybackIdentity,
                  preferLessonLayout: true,
                  displayOrientation: videoOrientation,
                ),
              )
            : _AdaptiveMediaCardBlock(
                metrics: paperMetrics,
                readingMode: readingMode,
                maxWidth: videoOrientation.maxShellWidth,
                child: AveliLessonMediaPlayer(
                  key: _mediaKey,
                  mediaUrl: resolvedUrl,
                  title: label,
                  kind: 'video',
                  playbackIdentity: resolved.stablePlaybackIdentity,
                  preferLessonLayout: true,
                  displayOrientation: videoOrientation,
                ).inLessonVideoPlacementShell(videoOrientation),
              ),
      'document' => _LessonDocumentDownloadCard(
        metrics: paperMetrics,
        readingMode: readingMode,
        fileName: label,
        onTap: () => _launchUrl(resolvedUrl, onLaunchUrl),
      ),
      _ => const SizedBox.shrink(),
    };
  }
}

class _LessonDocumentDownloadCard extends StatelessWidget {
  const _LessonDocumentDownloadCard({
    required this.metrics,
    required this.readingMode,
    required this.fileName,
    required this.onTap,
  });

  final LessonDocumentPaperMetrics? metrics;
  final LessonDocumentReadingMode readingMode;
  final String fileName;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    const label = 'Ladda ner dokument';
    const accent = Icons.description_outlined;
    final card = Material(
      color: Colors.transparent,
      child: InkWell(
        borderRadius: br16,
        onTap: onTap,
        child: Padding(
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
          child: Row(
            children: [
              DecoratedBox(
                decoration: const BoxDecoration(
                  gradient: kBrandBluePurpleGradient,
                  borderRadius: br12,
                ),
                child: const Padding(
                  padding: EdgeInsets.all(10),
                  child: Icon(accent, color: Colors.white, size: 20),
                ),
              ),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      fileName,
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: theme.textTheme.titleSmall?.copyWith(
                        fontWeight: FontWeight.w700,
                      ),
                    ),
                    const SizedBox(height: 4),
                    Text(
                      label,
                      style:
                          theme.textTheme.bodySmall?.copyWith(
                            color: theme.colorScheme.primary,
                            fontWeight: FontWeight.w600,
                          ) ??
                          TextStyle(
                            color: theme.colorScheme.primary,
                            fontWeight: FontWeight.w600,
                          ),
                    ),
                  ],
                ),
              ),
              const SizedBox(width: 12),
              DecoratedBox(
                decoration: BoxDecoration(
                  gradient: kBrandBluePurpleGradient,
                  borderRadius: BorderRadius.circular(999),
                ),
                child: const Padding(
                  padding: EdgeInsets.all(8),
                  child: Icon(
                    Icons.arrow_downward_rounded,
                    color: Colors.white,
                    size: 18,
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
    return _AdaptiveMediaCardBlock(
      metrics: metrics,
      readingMode: readingMode,
      minRows: readingMode == LessonDocumentReadingMode.paper ? 4 : 1,
      child: card,
    );
  }
}

class _AdaptiveMediaCardBlock extends StatelessWidget {
  const _AdaptiveMediaCardBlock({
    required this.metrics,
    required this.readingMode,
    required this.child,
    this.minRows = 1,
    this.maxWidth,
  });

  final LessonDocumentPaperMetrics? metrics;
  final LessonDocumentReadingMode readingMode;
  final Widget child;
  final int minRows;
  final double? maxWidth;

  static const double _maxWidth = 860;

  @override
  Widget build(BuildContext context) {
    final surface = Align(
      alignment: Alignment.center,
      child: ConstrainedBox(
        constraints: BoxConstraints(maxWidth: maxWidth ?? _maxWidth),
        child: readingMode == LessonDocumentReadingMode.paper
            ? DecoratedBox(
                decoration: BoxDecoration(
                  color: Colors.white,
                  borderRadius: BorderRadius.circular(16),
                  border: Border.all(
                    color: Theme.of(context).colorScheme.outlineVariant,
                  ),
                ),
                child: child,
              )
            : GlassCard(
                padding: const EdgeInsets.all(8),
                borderRadius: BorderRadius.circular(16),
                borderColor: Colors.white.withValues(alpha: 0.16),
                child: child,
              ),
      ),
    );
    if (readingMode != LessonDocumentReadingMode.paper || metrics == null) {
      return surface;
    }
    return _PaperSnapBlock(metrics: metrics!, minRows: minRows, child: surface);
  }
}

class _ScaledLessonImageBlock extends StatelessWidget {
  const _ScaledLessonImageBlock({
    required this.widthFactor,
    required this.child,
  });

  final double widthFactor;
  final Widget child;

  @override
  Widget build(BuildContext context) {
    if (widthFactor >= 1.0) return child;
    return Align(
      alignment: Alignment.center,
      child: FractionallySizedBox(
        widthFactor: widthFactor,
        alignment: Alignment.center,
        child: child,
      ),
    );
  }
}

class _PaperAspectRatioBlock extends StatelessWidget {
  const _PaperAspectRatioBlock({
    required this.metrics,
    required this.aspectRatio,
    required this.child,
    this.minRows = 1,
    this.maxWidth,
    this.widthFactor = 1.0,
  });

  final LessonDocumentPaperMetrics metrics;
  final double aspectRatio;
  final Widget child;
  final int minRows;
  final double? maxWidth;
  final double widthFactor;

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final maxWidth = constraints.maxWidth.isFinite
            ? constraints.maxWidth
            : 0.0;
        if (maxWidth <= 0) {
          return child;
        }
        final effectiveWidth = this.maxWidth == null
            ? maxWidth
            : math.min(maxWidth, this.maxWidth!);
        final scaledWidth = effectiveWidth * widthFactor;
        final rawHeight = scaledWidth / aspectRatio;
        final snappedHeight = metrics.snapBlockHeight(
          rawHeight,
          minRows: minRows,
        );
        return SizedBox(
          height: snappedHeight,
          child: Center(
            child: ConstrainedBox(
              constraints: BoxConstraints(maxWidth: scaledWidth),
              child: AspectRatio(aspectRatio: aspectRatio, child: child),
            ),
          ),
        );
      },
    );
  }
}

extension _LessonVideoPlacementShellExtension on Widget {
  Widget inLessonVideoPlacementShell(
    LessonVideoDisplayOrientation orientation,
  ) {
    return _LessonVideoPlacementShell(orientation: orientation, child: this);
  }
}

class _LessonVideoPlacementShell extends StatelessWidget {
  const _LessonVideoPlacementShell({
    required this.orientation,
    required this.child,
  });

  final LessonVideoDisplayOrientation orientation;
  final Widget child;

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final constrainedWidth = constraints.maxWidth.isFinite
            ? constraints.maxWidth
            : _AdaptiveMediaCardBlock._maxWidth;
        final maxShellWidth = orientation.maxShellWidth == null
            ? constrainedWidth
            : math.min(constrainedWidth, orientation.maxShellWidth!);
        return Align(
          alignment: Alignment.center,
          child: ConstrainedBox(
            constraints: BoxConstraints(maxWidth: maxShellWidth),
            child: AspectRatio(
              key: ValueKey<String>(
                'lesson_video_${orientation.wireValue}_shell',
              ),
              aspectRatio: orientation.aspectRatio,
              child: child,
            ),
          ),
        );
      },
    );
  }
}

class _PaperSnapBlock extends StatelessWidget {
  const _PaperSnapBlock({
    required this.metrics,
    required this.child,
    this.minRows = 1,
  });

  final LessonDocumentPaperMetrics metrics;
  final Widget child;
  final int minRows;

  @override
  Widget build(BuildContext context) {
    return ConstrainedBox(
      constraints: BoxConstraints(minHeight: metrics.rowHeight * minRows),
      child: Center(child: child),
    );
  }
}

class _LessonMediaPipelineState extends StatelessWidget {
  const _LessonMediaPipelineState({
    required this.message,
    required this.failed,
  });

  final String message;
  final bool failed;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final color = failed ? theme.colorScheme.error : theme.colorScheme.primary;
    return Padding(
      padding: const EdgeInsets.all(16),
      child: Row(
        mainAxisAlignment: MainAxisAlignment.center,
        mainAxisSize: MainAxisSize.min,
        children: [
          if (failed)
            Icon(Icons.error_outline, color: color)
          else
            SizedBox(
              width: 22,
              height: 22,
              child: CircularProgressIndicator(
                strokeWidth: 2.5,
                valueColor: AlwaysStoppedAnimation<Color>(color),
              ),
            ),
          const SizedBox(width: 12),
          Flexible(
            child: Text(
              message,
              textAlign: TextAlign.center,
              style: theme.textTheme.bodyMedium?.copyWith(
                color: color,
                fontWeight: FontWeight.w600,
              ),
            ),
          ),
        ],
      ),
    );
  }
}

class _LessonMediaErrorState extends StatelessWidget {
  const _LessonMediaErrorState({
    required this.mediaType,
    this.displayOrientation = LessonVideoDisplayOrientation.landscape,
  });

  final String mediaType;
  final LessonVideoDisplayOrientation displayOrientation;

  bool get _isImage => mediaType == 'image';
  bool get _isVideo => mediaType == 'video';

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final content = Padding(
      padding: const EdgeInsets.all(16),
      child: Column(
        mainAxisAlignment: MainAxisAlignment.center,
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(Icons.error_outline, color: theme.colorScheme.error),
          const SizedBox(height: 12),
          Text(
            'Lektionsmedia kunde inte laddas.',
            textAlign: TextAlign.center,
            style: theme.textTheme.bodyMedium?.copyWith(
              color: theme.colorScheme.error,
            ),
          ),
        ],
      ),
    );
    if (_isImage) {
      return AspectRatio(
        aspectRatio: 4 / 3,
        child: DecoratedBox(
          decoration: BoxDecoration(
            color: theme.colorScheme.surfaceContainerHighest,
            borderRadius: BorderRadius.circular(16),
            border: Border.all(color: theme.colorScheme.outlineVariant),
          ),
          child: content,
        ),
      );
    }
    if (_isVideo) {
      return _LessonVideoPlacementShell(
        orientation: displayOrientation,
        child: DecoratedBox(
          decoration: BoxDecoration(
            color: theme.colorScheme.surfaceContainerHighest,
            borderRadius: BorderRadius.circular(16),
            border: Border.all(color: theme.colorScheme.outlineVariant),
          ),
          child: content,
        ),
      );
    }
    return SizedBox(
      height: 160,
      child: Center(child: SingleChildScrollView(child: content)),
    );
  }
}

double _paperListMarkerWidth(
  BuildContext context,
  LessonListBlock list,
  PaperTextSpec spec,
) {
  final painter = TextPainter(
    textDirection: Directionality.of(context),
    textScaler: MediaQuery.textScalerOf(context),
    strutStyle: spec.strutStyle,
    locale: Localizations.maybeLocaleOf(context),
  );
  var width = 0.0;
  try {
    for (var index = 0; index < list.items.length; index++) {
      painter.text = TextSpan(
        text: list.start == null ? '-' : '${index + list.start!}.',
        style: spec.style,
      );
      painter.layout();
      width = math.max(width, painter.width);
    }
    return width.ceilToDouble();
  } finally {
    painter.dispose();
  }
}

class _DocumentInlineRunsView extends StatefulWidget {
  const _DocumentInlineRunsView({
    required this.children,
    this.onLaunchUrl,
    this.paperSpec,
    this.leadingSpan,
  });

  final List<LessonTextRun> children;
  final ValueChanged<String>? onLaunchUrl;
  final PaperTextSpec? paperSpec;
  final TextSpan? leadingSpan;

  @override
  State<_DocumentInlineRunsView> createState() =>
      _DocumentInlineRunsViewState();
}

class _DocumentInlineRunsViewState extends State<_DocumentInlineRunsView> {
  final _linkRecognizers = <String, TapGestureRecognizer>{};

  @override
  void didUpdateWidget(_DocumentInlineRunsView oldWidget) {
    super.didUpdateWidget(oldWidget);
    final activeLinks = widget.onLaunchUrl == null
        ? <String>{}
        : widget.children
              .expand((run) => run.marks)
              .whereType<LessonLinkMark>()
              .map((mark) => mark.href)
              .toSet();
    for (final href in _linkRecognizers.keys.toList()) {
      if (!activeLinks.contains(href)) {
        _linkRecognizers.remove(href)!.dispose();
      }
    }
  }

  @override
  void dispose() {
    for (final recognizer in _linkRecognizers.values) {
      recognizer.dispose();
    }
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final defaultStyle = DefaultTextStyle.of(context).style;
    final text = TextSpan(
      style: defaultStyle,
      children: [
        if (widget.leadingSpan != null) widget.leadingSpan!,
        for (final run in widget.children)
          TextSpan(
            text: run.text,
            style: lessonTextRunStyle(defaultStyle, run),
            recognizer: _recognizerForRun(run),
          ),
      ],
    );
    if (widget.paperSpec == null) {
      return RichText(text: text);
    }
    return _DocumentMeasuredSpanView(text: text, paperSpec: widget.paperSpec!);
  }

  GestureRecognizer? _recognizerForRun(LessonTextRun run) {
    final launch = widget.onLaunchUrl;
    if (launch == null) return null;
    for (final mark in run.marks) {
      if (mark is LessonLinkMark) {
        return _linkRecognizers.putIfAbsent(mark.href, TapGestureRecognizer.new)
          ..onTap = () => launch(mark.href);
      }
    }
    return null;
  }
}

class _DocumentMeasuredSpanView extends StatelessWidget {
  const _DocumentMeasuredSpanView({
    required this.text,
    required this.paperSpec,
    this.paintGuides = true,
    this.softWrap = true,
  });

  final TextSpan text;
  final PaperTextSpec paperSpec;
  final bool paintGuides;
  final bool softWrap;

  @override
  Widget build(BuildContext context) {
    return LessonPaperParagraph(
      text: text,
      textDirection: Directionality.of(context),
      textScaler: MediaQuery.textScalerOf(context),
      locale: Localizations.maybeLocaleOf(context),
      strutStyle: paperSpec.strutStyle,
      paintGuides: paintGuides,
      softWrap: softWrap,
    );
  }
}

TextStyle lessonTextRunStyle(TextStyle base, LessonTextRun run) {
  var style = base;
  for (final mark in run.marks) {
    switch (mark.type) {
      case 'bold':
        style = style.copyWith(fontWeight: FontWeight.w700);
        break;
      case 'italic':
        style = style.copyWith(fontStyle: FontStyle.italic);
        break;
      case 'underline':
        style = style.copyWith(decoration: TextDecoration.underline);
        break;
      case 'link':
        style = style.copyWith(
          color: Colors.blueAccent,
          decoration: TextDecoration.underline,
        );
        break;
    }
  }
  return style;
}

class PaperTextSpec {
  const PaperTextSpec({
    required this.style,
    required this.strutStyle,
    required this.lineHeightPx,
  });

  factory PaperTextSpec.fromGlassStyle({
    required TextStyle glassStyle,
    required double rowHeight,
    required Color color,
    required double exactRequestedLineHeight,
    double scaleFactor = 1,
  }) {
    final glassFontSize =
        glassStyle.fontSize ?? _paperReadingDefaultGlassFontSize;
    final paperFontSize = (glassFontSize + 4) * scaleFactor;
    final lineHeightPx = math.max(
      exactRequestedLineHeight * scaleFactor,
      paperFontSize * 1.5,
    );
    final heightFactor = lineHeightPx / paperFontSize;
    final style = glassStyle.copyWith(
      fontSize: paperFontSize,
      height: heightFactor,
      leadingDistribution: TextLeadingDistribution.even,
      color: color,
    );
    return PaperTextSpec(
      style: style,
      strutStyle: StrutStyle.fromTextStyle(style, forceStrutHeight: false),
      lineHeightPx: lineHeightPx,
    );
  }

  final TextStyle style;
  final StrutStyle strutStyle;
  final double lineHeightPx;
}

double _lineHeightPx(TextStyle style) {
  final fontSize = style.fontSize ?? _paperReadingDefaultGlassFontSize;
  return fontSize * (style.height ?? 1);
}

void _launchUrl(String url, ValueChanged<String>? onLaunchUrl) {
  final handler = onLaunchUrl;
  if (handler != null) {
    handler(url);
    return;
  }
  unawaited(launchUrlString(url, mode: LaunchMode.externalApplication));
}
