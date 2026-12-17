import 'package:flutter/material.dart';

import 'package:aveli/features/courses/navigation/course_navigation.dart';
import 'package:aveli/features/courses/data/courses_repository.dart';
import 'package:aveli/core/bootstrap/safe_media.dart';
import 'package:aveli/features/media/data/media_repository.dart';
import 'package:aveli/shared/utils/backend_assets.dart';
import 'package:aveli/shared/utils/course_cover_contract.dart';
import 'package:aveli/shared/utils/image_error_logger.dart';
import 'package:aveli/shared/utils/slug_validator.dart';
import 'package:aveli/shared/widgets/card_text.dart';
import 'package:aveli/shared/widgets/course_intro_badge.dart';
import 'package:aveli/shared/widgets/gradient_button.dart';

class CoursesGrid extends StatelessWidget {
  final List<CourseSummary> courses;
  final Map<String, double>? progress; // course_id -> 0..1
  final BackendAssetResolver assets;
  final MediaRepository mediaRepository;
  const CoursesGrid({
    super.key,
    required this.courses,
    required this.assets,
    required this.mediaRepository,
    this.progress,
  });

  @override
  Widget build(BuildContext context) {
    final t = Theme.of(context).textTheme;
    return LayoutBuilder(
      builder: (context, c) {
        final w = c.maxWidth;
        final cross = w >= 900 ? 3 : (w >= 600 ? 2 : 1);
        return GridView.builder(
          shrinkWrap: true,
          physics: const NeverScrollableScrollPhysics(),
          itemCount: courses.length,
          gridDelegate: SliverGridDelegateWithFixedCrossAxisCount(
            crossAxisCount: cross,
            crossAxisSpacing: 12,
            mainAxisSpacing: 12,
            childAspectRatio: 1.4,
          ),
          itemBuilder: (_, i) {
            final c = courses[i];
            final courseCoverImageUrlFuture = Future<String?>.value(
              courseCoverResolvedUrl(c.cover),
            );
            final title = c.title;
            final description = c.description?.trim() ?? '';
            final id = c.id;
            final pct = (progress?[id] ?? 0.0).clamp(0.0, 1.0);
            final slug = c.slug;
            return LayoutBuilder(
              builder: (context, tileConstraints) {
                if (SafeMedia.enabled) {
                  SafeMedia.markThumbnails();
                }
                final cacheWidth = SafeMedia.cacheDimension(
                  context,
                  tileConstraints.maxWidth,
                  max: 1200,
                );
                final cacheHeight = SafeMedia.cacheDimension(
                  context,
                  tileConstraints.maxHeight,
                  max: 900,
                );

                Widget gradientFallback() => Container(
                  decoration: BoxDecoration(
                    gradient: LinearGradient(
                      begin: Alignment.topLeft,
                      end: Alignment.bottomRight,
                      colors: [
                        Colors.white.withValues(alpha: .24),
                        Colors.white.withValues(alpha: .08),
                      ],
                    ),
                  ),
                );

                Widget buildCover(String? imageUrl) {
                  final placeholder = gradientFallback();
                  if (imageUrl != null && imageUrl.isNotEmpty) {
                    return Stack(
                      fit: StackFit.expand,
                      children: [
                        placeholder,
                        Image.network(
                          imageUrl,
                          fit: BoxFit.cover,
                          filterQuality: SafeMedia.filterQuality(
                            full: FilterQuality.high,
                          ),
                          cacheWidth: cacheWidth,
                          cacheHeight: cacheHeight,
                          gaplessPlayback: true,
                          errorBuilder: (_, err, stack) {
                            ImageErrorLogger.log(
                              source: 'CoursesGrid/CoverURL',
                              url: imageUrl,
                              error: err,
                              stackTrace: stack,
                            );
                            return const SizedBox.shrink();
                          },
                        ),
                      ],
                    );
                  }
                  return placeholder;
                }

                return ClipRRect(
                  borderRadius: BorderRadius.circular(18),
                  child: FutureBuilder<String?>(
                    future: courseCoverImageUrlFuture,
                    builder: (context, snapshot) {
                      return Stack(
                        fit: StackFit.expand,
                        children: [
                          buildCover(snapshot.data),
                          Padding(
                            padding: const EdgeInsets.all(14),
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                DecoratedBox(
                                  decoration: BoxDecoration(
                                    color: Colors.white.withValues(alpha: 0.78),
                                    borderRadius: BorderRadius.circular(14),
                                    border: Border.all(
                                      color: Colors.white.withValues(
                                        alpha: 0.45,
                                      ),
                                    ),
                                  ),
                                  child: Padding(
                                    padding: const EdgeInsets.symmetric(
                                      horizontal: 12,
                                      vertical: 10,
                                    ),
                                    child: Column(
                                      crossAxisAlignment:
                                          CrossAxisAlignment.start,
                                      mainAxisSize: MainAxisSize.min,
                                      children: [
                                        Text(
                                          title,
                                          maxLines: 2,
                                          overflow: TextOverflow.ellipsis,
                                          style: t.titleMedium?.copyWith(
                                            fontWeight: FontWeight.w800,
                                          ),
                                        ),
                                        if (description.isNotEmpty) ...[
                                          const SizedBox(height: 6),
                                          CourseDescriptionText(
                                            description,
                                            maxLines: 2,
                                            overflow: TextOverflow.ellipsis,
                                            baseStyle: t.bodySmall,
                                          ),
                                        ],
                                        if (c.isIntroCourse) ...[
                                          const SizedBox(height: 8),
                                          const CourseIntroBadge(
                                            label: 'Introduktion',
                                          ),
                                        ],
                                      ],
                                    ),
                                  ),
                                ),
                                const SizedBox(height: 6),
                                if (pct > 0)
                                  ClipRRect(
                                    borderRadius: BorderRadius.circular(999),
                                    child: LinearProgressIndicator(
                                      value: pct,
                                      backgroundColor: Colors.black.withValues(
                                        alpha: 0.12,
                                      ),
                                      color: Colors.black,
                                      minHeight: 6,
                                    ),
                                  ),
                                const Spacer(),
                                Align(
                                  alignment: Alignment.bottomRight,
                                  child: GradientButton(
                                    onPressed: () {
                                      if (!isValidSlug(slug)) {
                                        debugPrint(
                                          '[GRID_BLOCKED] Invalid slug: $slug',
                                        );
                                        return;
                                      }
                                      openCourseOverview(context, slug);
                                    },
                                    padding: const EdgeInsets.symmetric(
                                      horizontal: 14,
                                      vertical: 10,
                                    ),
                                    borderRadius: BorderRadius.circular(12),
                                    child: const Text(
                                      'Öppna',
                                      style: TextStyle(
                                        fontWeight: FontWeight.w800,
                                      ),
                                    ),
                                  ),
                                ),
                              ],
                            ),
                          ),
                        ],
                      );
                    },
                  ),
                );
              },
            );
          },
        );
      },
    );
  }
}
