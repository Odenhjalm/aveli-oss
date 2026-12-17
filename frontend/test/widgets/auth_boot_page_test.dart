import 'package:aveli/core/bootstrap/auth_boot_page.dart';
import 'package:aveli/core/bootstrap/boot_palette.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  for (final brightness in Brightness.values) {
    testWidgets(
      'auth holding surface is entirely local in ${brightness.name}',
      (tester) async {
        await tester.pumpWidget(
          MaterialApp(
            theme: ThemeData(brightness: brightness),
            home: const AuthBootPage(),
          ),
        );
        await tester.pumpAndSettle();
        final scaffold = tester.widget<Scaffold>(find.byType(Scaffold));
        final image = tester.widget<Image>(find.byType(Image));
        expect(scaffold.backgroundColor, BootPalette.background(brightness));
        expect(
          (image.image as AssetImage).assetName,
          BootPalette.logoAsset(brightness),
        );
        expect(image.width, BootPalette.logoSize);
        expect(find.byType(CircularProgressIndicator), findsNothing);
        expect(find.byType(Text), findsNothing);
        expect(tester.takeException(), isNull);
      },
    );
  }
}
