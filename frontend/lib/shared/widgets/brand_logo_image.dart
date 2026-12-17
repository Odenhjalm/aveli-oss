import 'package:flutter/material.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import 'package:aveli/core/bootstrap/safe_media.dart';
import 'package:aveli/shared/data/app_render_inputs_repository.dart';

class BrandLogoImage extends ConsumerWidget {
  const BrandLogoImage({
    super.key,
    required this.height,
    this.width,
    this.fit = BoxFit.contain,
    this.opacity = 1.0,
    this.semanticLabel,
  });

  final double height;
  final double? width;
  final BoxFit fit;
  final double opacity;
  final String? semanticLabel;

  @override
  Widget build(BuildContext context, WidgetRef ref) {
    final reservedWidth = width ?? height;
    if (!kIsWeb) {
      final appearance = Theme.of(context).brightness == Brightness.dark
          ? 'dark'
          : 'light';
      final image = Image.asset(
        'assets/brand/aveli-logo-$appearance.png',
        width: width,
        height: height,
        fit: fit,
        alignment: Alignment.center,
        filterQuality: SafeMedia.filterQuality(full: FilterQuality.high),
        cacheWidth: SafeMedia.cacheDimension(context, reservedWidth, max: 900),
        cacheHeight: SafeMedia.cacheDimension(context, height, max: 500),
        gaplessPlayback: true,
        semanticLabel: semanticLabel,
        excludeFromSemantics: semanticLabel == null,
      );
      return opacity >= 1.0
          ? image
          : Opacity(opacity: opacity.clamp(0.0, 1.0), child: image);
    }
    final logo = ref.watch(brandLogoRenderInputProvider);
    return logo.when(
      data: (input) {
        final image = Image.network(
          input.resolvedUrl,
          width: width,
          height: height,
          fit: fit,
          alignment: Alignment.center,
          filterQuality: SafeMedia.filterQuality(full: FilterQuality.high),
          cacheWidth: SafeMedia.cacheDimension(
            context,
            reservedWidth,
            max: 900,
          ),
          cacheHeight: SafeMedia.cacheDimension(context, height, max: 500),
          gaplessPlayback: true,
          semanticLabel: semanticLabel,
          excludeFromSemantics: semanticLabel == null,
          errorBuilder: (context, error, stackTrace) {
            _logRenderInputFallback(
              'BrandLogoImage.network',
              error,
              stackTrace ?? StackTrace.empty,
            );
            return SizedBox(width: reservedWidth, height: height);
          },
        );
        if (opacity >= 1.0) {
          return image;
        }
        return Opacity(opacity: opacity.clamp(0.0, 1.0), child: image);
      },
      loading: () => SizedBox(width: reservedWidth, height: height),
      error: (error, stackTrace) {
        _logRenderInputFallback('BrandLogoImage', error, stackTrace);
        return SizedBox(width: reservedWidth, height: height);
      },
    );
  }
}

void _logRenderInputFallback(
  String surface,
  Object error,
  StackTrace stackTrace,
) {
  if (!kDebugMode) return;
  debugPrint(
    '[AveliFirstFrameDio] event=render_input_fallback '
    'surface=$surface error=${error.runtimeType}',
  );
  debugPrint(stackTrace.toString());
}
