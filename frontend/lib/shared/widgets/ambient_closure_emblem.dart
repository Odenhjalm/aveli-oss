import 'package:flutter/material.dart';

import 'package:aveli/shared/widgets/brand_logo_image.dart';

const double _logoAspectRatio = 2.4;

class AmbientClosureEmblem extends StatelessWidget {
  const AmbientClosureEmblem({
    super.key,
    this.opacity = 0.62,
    this.minHeight = 72,
    this.maxHeight = 120,
    this.padding = const EdgeInsets.fromLTRB(0, 28, 0, 18),
  });

  final double opacity;
  final double minHeight;
  final double maxHeight;
  final EdgeInsetsGeometry padding;

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, constraints) {
        final fallbackWidth = MediaQuery.of(context).size.width;
        final maxWidth = constraints.maxWidth.isFinite
            ? constraints.maxWidth
            : fallbackWidth;
        final logoHeight = (maxWidth * 0.16)
            .clamp(minHeight, maxHeight)
            .toDouble();
        final idealWidth = logoHeight * _logoAspectRatio;
        final logoWidth = idealWidth > maxWidth ? maxWidth : idealWidth;
        final resolvedHeight = logoWidth / _logoAspectRatio;

        return Padding(
          padding: padding,
          child: Center(
            child: IgnorePointer(
              child: ExcludeSemantics(
                child: BrandLogoImage(
                  height: resolvedHeight,
                  width: logoWidth,
                  opacity: opacity,
                ),
              ),
            ),
          ),
        );
      },
    );
  }
}
