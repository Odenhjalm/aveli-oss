import 'package:flutter/material.dart';

class SpecialOfferImagePreview extends StatelessWidget {
  const SpecialOfferImagePreview({
    super.key,
    required this.resolvedUrl,
    required this.aspectRatio,
  });

  final String resolvedUrl;
  final double? aspectRatio;

  static double resolvedAspectRatio(double? aspectRatio) {
    final value = aspectRatio;
    if (value == null || !value.isFinite || value <= 0) {
      return 1;
    }
    return value;
  }

  @override
  Widget build(BuildContext context) {
    return AspectRatio(
      key: const ValueKey('special-offer-image-aspect-ratio'),
      aspectRatio: resolvedAspectRatio(aspectRatio),
      child: Image.network(
        resolvedUrl,
        key: const ValueKey('special-offer-backend-image'),
        fit: BoxFit.contain,
      ),
    );
  }
}
