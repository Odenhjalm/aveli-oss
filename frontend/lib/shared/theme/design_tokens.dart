import 'package:flutter/material.dart';
import 'package:aveli/shared/theme/app_text_colors.dart';
import 'package:aveli/shared/theme/ui_consts.dart';

abstract class DesignTokens {
  DesignTokens._();


  static const Color headingTextColor = AppTextColor.body;
  static const Color nameTextColor = AppTextColor.body;
  static const Color bodyTextColor = AppTextColor.body;
  static const Color mutedTextColor = AppTextColor.body;
  static const Color buttonForegroundColor = Colors.white;
  static const Color filledButtonForegroundColor = buttonForegroundColor;
  static const Color heroTextColor = Colors.white;
  static const Color infoAccentTextColor = kBrandAzure;

  static bool isBrandedSurface(ThemeData theme) {
    return false;
  }
}
