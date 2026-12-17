import 'package:flutter/material.dart';

import 'package:aveli/core/bootstrap/effects_policy.dart';
import 'package:aveli/shared/theme/ui_consts.dart';

class BrandProgressBar extends StatelessWidget {
  const BrandProgressBar({
    super.key,
    this.value,
    this.height = 2,
    this.trackOpacity = 0.16,
  });

  final double? value;
  final double height;
  final double trackOpacity;

  static const _gradient = LinearGradient(
    colors: [kBrandTurquoise, kBrandAzure, kBrandLilac],
    stops: [0.0, 0.55, 1.0],
    begin: Alignment.centerLeft,
    end: Alignment.centerRight,
  );

  @override
  Widget build(BuildContext context) {
    final bar = LinearProgressIndicator(
      value: value,
      minHeight: height,
      backgroundColor: Colors.transparent,
      valueColor: const AlwaysStoppedAnimation<Color>(kBrandLilac),
    );

    return SizedBox(
      height: height,
      child: ClipRRect(
        borderRadius: BorderRadius.circular(height / 2),
        child: Stack(
          fit: StackFit.expand,
          children: [
            DecoratedBox(
              decoration: BoxDecoration(
                gradient: LinearGradient(
                  colors: <Color>[
                    for (final color in _gradient.colors)
                      color.withValues(alpha: trackOpacity),
                  ],
                  stops: _gradient.stops,
                  begin: _gradient.begin,
                  end: _gradient.end,
                ),
              ),
            ),
            if (EffectsPolicyController.isSafe)
              bar
            else
              ShaderMask(
                blendMode: BlendMode.srcIn,
                shaderCallback: _gradient.createShader,
                child: bar,
              ),
          ],
        ),
      ),
    );
  }
}
