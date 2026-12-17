import 'package:flutter/material.dart';

import 'package:aveli/core/bootstrap/effects_policy.dart';
import 'package:aveli/shared/theme/ui_consts.dart';
import 'package:aveli/shared/widgets/brand_logo_image.dart';

class BrandLogo extends StatelessWidget {
  const BrandLogo({super.key, required this.height});

  final double height;

  @override
  Widget build(BuildContext context) {
    return SizedBox(
      width: height,
      height: height,
      child: BrandLogoImage(height: height, width: height),
    );
  }
}

class BrandWordmark extends StatelessWidget {
  const BrandWordmark({super.key, this.style});

  final TextStyle? style;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final resolvedStyle = (style ?? theme.textTheme.titleMedium)?.copyWith(
      color: Colors.white,
      fontWeight: FontWeight.w900,
      letterSpacing: .25,
    );
    final wordmark = Text('Aveli', style: resolvedStyle);
    if (EffectsPolicyController.isSafe) {
      return Text('Aveli', style: resolvedStyle?.copyWith(color: kBrandAzure));
    }
    return ShaderMask(
      shaderCallback: (bounds) => kBrandBluePurpleGradient.createShader(bounds),
      blendMode: BlendMode.srcIn,
      child: wordmark,
    );
  }
}

class BrandHeaderTitle extends StatelessWidget {
  const BrandHeaderTitle({super.key, this.wordmarkStyle, this.actions});

  final TextStyle? wordmarkStyle;
  final Widget? actions;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(right: 16),
      child: Row(
        children: [
          BrandWordmark(style: wordmarkStyle),
          const SizedBox(width: 16),
          if (actions != null)
            Flexible(
              child: Align(alignment: Alignment.centerRight, child: actions),
            ),
        ],
      ),
    );
  }
}

const double kCompactChromeWidth = 600;

class BrandHeader extends StatelessWidget {
  const BrandHeader({
    super.key,
    required this.title,
    this.leading,
    this.actions,
    this.mainMenu,
    this.onBrandTap,
    this.logoHeight = 36,
  });

  final String title;
  final Widget? leading;
  final List<Widget>? actions;
  final Widget? mainMenu;
  final VoidCallback? onBrandTap;
  final double logoHeight;

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final isCompact = MediaQuery.sizeOf(context).width < kCompactChromeWidth;
    final dividerColor = theme.colorScheme.onSurface.withValues(alpha: 0.22);
    final titleStyle = theme.textTheme.titleMedium?.copyWith(
      fontWeight: FontWeight.w600,
    );
    final actionWidgets = actions;
    final hasActions = actionWidgets != null && actionWidgets.isNotEmpty;
    final showTitle = title.isNotEmpty && !isCompact;
    final logoOnly =
        mainMenu != null &&
        MediaQuery.sizeOf(context).width < 400 &&
        MediaQuery.textScalerOf(context).scale(16) >= 28;

    return SafeArea(
      bottom: false,
      child: Padding(
        padding: EdgeInsets.fromLTRB(
          isCompact ? 4 : 12,
          10,
          isCompact ? 4 : 12,
          10,
        ),
        child: Row(
          children: [
            if (leading != null) ...[
              leading!,
              if (!isCompact) const SizedBox(width: 8),
            ],
            Semantics(
              label: logoOnly ? 'Aveli' : null,
              child: InkWell(
                onTap: onBrandTap,
                borderRadius: BorderRadius.circular(10),
                child: Padding(
                  padding: EdgeInsets.fromLTRB(isCompact ? 2 : 16, 4, 4, 4),
                  child: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      BrandLogo(height: logoHeight),
                      if (!logoOnly) ...[
                        const SizedBox(width: 10),
                        BrandWordmark(style: titleStyle),
                      ],
                    ],
                  ),
                ),
              ),
            ),
            if (showTitle) ...[
              const SizedBox(width: 12),
              Container(width: 1, height: 18, color: dividerColor),
              const SizedBox(width: 12),
              Expanded(
                child: Text(
                  title,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: titleStyle,
                ),
              ),
            ] else if (!hasActions)
              const Spacer(),
            if (hasActions)
              if (isCompact && mainMenu != null)
                Expanded(
                  child: Align(
                    alignment: Alignment.centerRight,
                    child: SingleChildScrollView(
                      primary: false,
                      scrollDirection: Axis.horizontal,
                      child: Row(
                        mainAxisSize: MainAxisSize.min,
                        children: actionWidgets,
                      ),
                    ),
                  ),
                )
              else if (isCompact)
                Expanded(
                  child: IconButtonTheme(
                    data: IconButtonThemeData(
                      style: IconButton.styleFrom(
                        visualDensity: VisualDensity.compact,
                        tapTargetSize: MaterialTapTargetSize.shrinkWrap,
                      ),
                    ),
                    child: FittedBox(
                      fit: BoxFit.scaleDown,
                      alignment: Alignment.centerRight,
                      child: Row(
                        mainAxisSize: MainAxisSize.min,
                        crossAxisAlignment: CrossAxisAlignment.center,
                        children: actionWidgets,
                      ),
                    ),
                  ),
                )
              else if (!showTitle && actionWidgets.length == 1)
                Expanded(
                  child: Row(
                    mainAxisAlignment: MainAxisAlignment.end,
                    children: [Flexible(child: actionWidgets.single)],
                  ),
                )
              else
                Flexible(
                  child: Align(
                    alignment: Alignment.centerRight,
                    child: Wrap(
                      spacing: 8,
                      runSpacing: 8,
                      alignment: WrapAlignment.end,
                      crossAxisAlignment: WrapCrossAlignment.center,
                      children: actionWidgets,
                    ),
                  ),
                ),
            if (mainMenu != null) ...[
              SizedBox(width: isCompact ? 4 : 8),
              mainMenu!,
            ],
          ],
        ),
      ),
    );
  }
}
