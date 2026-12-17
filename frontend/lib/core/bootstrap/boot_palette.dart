import 'package:flutter/widgets.dart';

abstract final class BootPalette {
  static const light = Color(0xFFEDF0F5);
  static const dark = Color(0xFF090E19);
  static const logoSize = 180.0;

  static Color background(Brightness brightness) =>
      brightness == Brightness.dark ? dark : light;

  static String logoAsset(Brightness brightness) =>
      'assets/brand/aveli-logo-${brightness.name}.png';

  static String videoAsset(Brightness brightness) =>
      'assets/brand/aveli-boot-${brightness.name}.mp4';
}

class BootLogo extends StatelessWidget {
  const BootLogo({
    super.key,
    required this.brightness,
    this.size = BootPalette.logoSize,
  });

  final Brightness brightness;
  final double size;

  @override
  Widget build(BuildContext context) => Image.asset(
    BootPalette.logoAsset(brightness),
    width: size,
    height: size,
    fit: BoxFit.contain,
    filterQuality: FilterQuality.medium,
    semanticLabel: 'Aveli',
  );
}
