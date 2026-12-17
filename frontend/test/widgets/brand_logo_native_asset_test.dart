import 'package:aveli/shared/data/app_render_inputs_repository.dart';
import 'package:aveli/shared/widgets/brand_logo_image.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  testWidgets(
    'native branding loads offline and follows light/dark appearance',
    (tester) async {
      var remoteReads = 0;
      Widget harness(Brightness brightness) => ProviderScope(
        overrides: [
          brandLogoRenderInputProvider.overrideWith((ref) {
            remoteReads++;
            throw StateError('No render endpoint available offline');
          }),
        ],
        child: MaterialApp(
          theme: ThemeData(brightness: brightness),
          home: const Scaffold(
            body: BrandLogoImage(height: 80, width: 80, semanticLabel: 'Aveli'),
          ),
        ),
      );

      final renderedAssets = <String>[];
      for (final brightness in [Brightness.light, Brightness.dark]) {
        await tester.pumpWidget(harness(brightness));
        await tester.pumpAndSettle();
        final image = tester.widget<Image>(find.byType(Image));
        var provider = image.image;
        if (provider is ResizeImage) provider = provider.imageProvider;
        expect(provider, isA<AssetImage>());
        renderedAssets.add((provider as AssetImage).assetName);
        expect(image.semanticLabel, 'Aveli');
        expect(tester.takeException(), isNull);
      }
      expect(renderedAssets.toSet(), hasLength(2));
      expect(remoteReads, 0);
    },
  );
}
