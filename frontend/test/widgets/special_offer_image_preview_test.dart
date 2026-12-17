import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

import 'package:aveli/features/studio/presentation/widgets/special_offer_image_preview.dart';

void _drainNetworkImageExceptions(WidgetTester tester) {
  Object? exception;
  while ((exception = tester.takeException()) != null) {
    if (exception is NetworkImageLoadException) {
      continue;
    }
    if (exception.toString().startsWith('Multiple exceptions')) {
      continue;
    }
    throw exception!;
  }
}

void main() {
  testWidgets(
    'renders a backend landscape image with backend aspect metadata',
    (tester) async {
      await tester.pumpWidget(
        const MaterialApp(
          home: Center(
            child: SpecialOfferImagePreview(
              resolvedUrl: 'https://cdn.test/offer-landscape.jpg',
              aspectRatio: 1.6,
            ),
          ),
        ),
      );

      final aspect = tester.widget<AspectRatio>(
        find.byKey(const ValueKey('special-offer-image-aspect-ratio')),
      );
      expect(aspect.aspectRatio, 1.6);

      final image = tester.widget<Image>(
        find.byKey(const ValueKey('special-offer-backend-image')),
      );
      expect(image.fit, BoxFit.contain);
      expect(
        (image.image as NetworkImage).url,
        'https://cdn.test/offer-landscape.jpg',
      );
      _drainNetworkImageExceptions(tester);
    },
  );

  testWidgets('falls back to legacy square when backend aspect is absent', (
    tester,
  ) async {
    await tester.pumpWidget(
      const MaterialApp(
        home: Center(
          child: SpecialOfferImagePreview(
            resolvedUrl: 'https://cdn.test/offer-square.jpg',
            aspectRatio: null,
          ),
        ),
      ),
    );

    final aspect = tester.widget<AspectRatio>(
      find.byKey(const ValueKey('special-offer-image-aspect-ratio')),
    );
    expect(aspect.aspectRatio, 1);

    final image = tester.widget<Image>(
      find.byKey(const ValueKey('special-offer-backend-image')),
    );
    expect(image.fit, BoxFit.contain);
    expect(
      (image.image as NetworkImage).url,
      'https://cdn.test/offer-square.jpg',
    );
    _drainNetworkImageExceptions(tester);
  });
}
