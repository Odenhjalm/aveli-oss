import 'package:flutter/widgets.dart';
import 'package:aveli/l10n/app_localizations.dart';
import 'package:aveli/l10n/app_localizations_sv.dart';

extension BuildContextL10n on BuildContext {
  AppLocalizations get l10n =>
      AppLocalizations.of(this) ?? AppLocalizationsSv();
}
